import asyncio
import html
import json
import re
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.orm import Session

from .hostinfo import connector_alerts
from .models import ChecklistItem, Delivery, Host, Message, Thread, ThreadPin
from .render import plain, render, source

ONLINE_WINDOW = timedelta(seconds=45)
# reasoning effort per host: the main session stays fast, subagents do the real work
# max_agents: running subagents per assistant, enforced by the node's spawn hook
DEFAULT_EFFORT = {"main": "low", "agents": "xhigh", "max_agents": 6}
TITLE_MAX = 60
# every message is in a named thread (2026-11-05, the app has no All tab): one with no topic yet
# lands in the host's Inbox, a normal thread the assistant sorts from (like no thread before)
INBOX = "Inbox"
# the Inbox's note that the assistant sorted a message of the user into a thread (move_notice),
# and how much of the message it quotes
NOTICE = "notice"
NOTICE_SNIPPET = 80
# threads listed to the assistant with an unsorted message, and their title length there
SORT_THREADS = 10
SORT_TITLE = 30
# messages one move takes along (the message plus its reply chain)
MOVE_MAX = 500
# a thread's pins: at most PIN_COUNT, each at most PIN_MAX characters (a pinned message is cut
# to it) with an optional title of at most PIN_TITLE_MAX
PIN_MAX = 1000
PIN_TITLE_MAX = 80
PIN_COUNT = 12
# a thread's checklist: each item at most CHECK_MAX characters (one short line), at most
# CHECK_COUNT items not counting done ones; an add keeps only the newest CHECK_DONE_KEEP done
CHECK_MAX = 200
CHECK_COUNT = 100
CHECK_DONE_KEEP = 50
# an item's status: open; done (ticked by the assistant, hidden in the app); dismissed (put
# aside by the user, restorable); working (the user tapped Work on this, the assistant got a
# message and ticks it when done; it cannot be dismissed)
# the bold title an assistant message starts with (after an emoji): `📋 <b>Update</b> ...`
HEADING = re.compile(r"^[^\w<]*<b>(.*?)</b>", re.S | re.I)


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") + "Z" if dt else None


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class Broker:
    """Fan-out of events to browser SSE subscribers, plus wake-ups for node streams."""

    def __init__(self) -> None:
        self.subscribers: set[asyncio.Queue] = set()
        self.node_events: dict[str, asyncio.Event] = {}
        self.connected: dict[str, int] = {}
        # latest CPU and memory per node (memory only; the node sends it every ~30 s)
        self.system: dict[str, dict] = {}

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def publish(self, event: str, data: dict) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait((event, data))
            except asyncio.QueueFull:
                pass

    def node_event(self, name: str) -> asyncio.Event:
        return self.node_events.setdefault(name, asyncio.Event())

    def wake(self, name: str) -> None:
        self.node_event(name).set()


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def get_db(request: Request):
    with request.app.state.Session() as s:
        yield s


def get_host(s: Session, name: str, create: bool = False) -> Host:
    host = s.scalar(select(Host).where(Host.name == name))
    if host:
        return host
    if not create:
        raise HTTPException(404, f"unknown host {name}")
    host = Host(name=name, created_at=now(), agents={}, activity={}, commands=[], prefs={})
    s.add(host)
    s.commit()
    return host


def label(h: Host) -> str:
    """The name shown to people: the rename from the app, else the routing name."""
    return h.display_name or h.name


def host_json(s: Session, broker: Broker, h: Host) -> dict:
    unread = s.scalar(
        select(func.count(Message.id)).where(
            Message.host_id == h.id,
            Message.direction == "out",
            Message.kind != "peer",
            Message.id > h.last_read_id,
        )
    )
    online = broker.connected.get(h.name, 0) > 0 or bool(
        h.last_seen and now() - h.last_seen < ONLINE_WINDOW
    )
    return {
        "name": h.name,
        "display_name": h.display_name,
        "online": online,
        "last_seen": iso(h.last_seen),
        "master_state": h.master_state,
        "status_html": h.status_html,
        "status_at": iso(h.status_at),
        "status_waiting": waiting_json(s, h),
        "activity": h.activity or {},
        "agents": h.agents or {},
        "description": h.description or "",
        "commands": h.commands or [],
        "prefs": h.prefs or {},
        "muted": bool(h.muted),
        "capabilities": h.capabilities,
        "effort": get_effort(h),
        "main_run": main_run(h),
        "system": broker.system.get(h.name),
        "connector_alerts": connector_alerts(h.info),
        "unread": unread,
        "last_read_id": h.last_read_id,
        "actions": [msg_json(m, h.name) for m in open_actions(s, h)],
    }


REF_ID = re.compile(r"#?w?(\d+)")
# recent --action messages whose item texts a waiting item is matched against
ACTION_TEXTS = 100


def waiting_json(s: Session, h: Host) -> list[dict]:
    """The "Waiting on you" items for the app. An item that repeats an --action ask (its ref
    is that message, or its text is one of that message's items) is hidden like a dismissed
    one, also once the action is done: the action message is the ask's card in the bell, so
    one ask never shows twice. Items keep their place, as the tap and reply endpoints expect."""
    items = h.status_waiting or []
    if not items:
        return []
    ref = {i: int(m[1]) for i, w in enumerate(items) if (m := REF_ID.fullmatch(w.get("ref") or ""))}
    actions = select(Message.id, Message.items).where(
        Message.host_id == h.id, Message.direction == "out", Message.action.is_(True)
    )
    ids = set(s.scalars(actions.with_only_columns(Message.id).where(Message.id.in_(ref.values()))))
    recent = s.execute(actions.order_by(Message.id.desc()).limit(ACTION_TEXTS))
    texts = {norm(i["text"]) for _, its in recent for i in its or []}

    def mirror(i: int, w: dict) -> bool:
        return ref.get(i) in ids or norm(w["text"]) in texts

    return [{**w, "dismissed": True} if mirror(i, w) else w for i, w in enumerate(items)]


def norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def item_key(item: dict) -> str:
    """Identity of a "Waiting on you" item across status updates: its ref, else its text."""
    return f"ref:{item['ref']}" if item.get("ref") else f"text:{item['text']}"


def open_actions(s: Session, h: Host) -> list[Message]:
    """Action messages still waiting on the user: not done and not past their deadline."""
    t = now()
    q = select(Message).where(
        Message.host_id == h.id,
        Message.action.is_(True),
        Message.done_at.is_(None),
        or_(Message.due.is_(None), Message.due > t),
    )
    return list(s.scalars(q.order_by(Message.id.desc()).limit(50)))


def close_action(request: Request, s: Session, m: Message, h: Host) -> None:
    """An action message leaves the bell: answered, replied to, opened or dismissed there."""
    if not m.action or m.done_at:
        return
    m.done_at = now()
    s.commit()
    publish_msg(request, m, h)
    publish_host(request, s, h)


def msg_json(m: Message, host_name: str) -> dict:
    return {
        "id": m.id,
        "host": host_name,
        "direction": m.direction,
        "kind": m.kind,
        "text": m.text,
        "html": m.html,
        "reply_to": m.reply_to,
        "buttons": m.buttons,
        "form": m.form,
        "select": m.select,
        "answer": m.answer,
        "items": m.items,
        "reactions": m.reactions or [],
        "audio_url": m.audio_url,
        "images": m.images,
        "files": m.files,
        "peer": m.peer,
        "peer_ref": m.peer_ref,
        "user": m.user,
        "created_at": iso(m.created_at),
        "delivered_at": iso(m.delivered_at),
        "seen_at": iso(m.seen_at),
        "action": bool(m.action),
        "due": iso(m.due),
        "done_at": iso(m.done_at),
        "thread_id": m.thread_id,
        "worker": m.worker,
    }


def publish_host(request: Request, s: Session, h: Host) -> None:
    broker: Broker = request.app.state.broker
    broker.publish("host", host_json(s, broker, h))


def publish_msg(request: Request, m: Message, h: Host) -> None:
    request.app.state.broker.publish("message", msg_json(m, h.name))


def enqueue(request: Request, s: Session, h: Host, payload: dict) -> Delivery:
    d = Delivery(host_id=h.id, payload=payload, created_at=now())
    s.add(d)
    s.commit()
    request.app.state.broker.wake(h.name)
    return d


def clean_title(title: str) -> str:
    """One line of at most 60 characters; [ ] become ( ) so the tags the assistant reads hold."""
    return " ".join(title.split()).replace("[", "(").replace("]", ")")[:TITLE_MAX].strip()


def own_thread(s: Session, h: Host, tid: int) -> Thread:
    t = s.get(Thread, tid)
    if not t or t.host_id != h.id:
        raise HTTPException(404, "thread not found")
    return t


def title_taken(s: Session, h: Host, title: str) -> Thread | None:
    """The host's thread with this title, ignoring case."""
    key = title.casefold()
    return next(
        (
            t
            for t in s.scalars(select(Thread).where(Thread.host_id == h.id))
            if t.title.casefold() == key
        ),
        None,
    )


def thread_by_title(s: Session, h: Host, title: str) -> tuple[Thread, bool]:
    """Find the host's thread with this title or create it; True when it is new."""
    title = clean_title(title)
    if not title:
        raise HTTPException(422, "empty title")
    if t := title_taken(s, h, title):
        return t, False
    t = Thread(host_id=h.id, title=title, created_at=now())
    s.add(t)
    s.flush()
    return t, True


def is_inbox(t: Thread | None) -> bool:
    return t is not None and t.title.casefold() == INBOX.casefold()


def inbox(request: Request, s: Session, h: Host) -> Thread:
    """The host's Inbox, created (and sent to every device) when it is missing."""
    t, new = thread_by_title(s, h, INBOX)
    if new:
        publish_threads(request, s, h)
    return t


def in_inbox(s: Session, m: Message) -> bool:
    """The message waits to be sorted: in the Inbox (or, from before Inbox, in no thread)."""
    return m.thread_id is None or is_inbox(s.get(Thread, m.thread_id))


def thread_by_heading(s: Session, h: Host, html_text: str) -> Thread | None:
    """The thread whose title starts the bold title a message opens with, ignoring case and at a
    word boundary; the longest such title wins (`📋 <b>Update</b>` -> Update, `⏰ <b>Check-in
    20:00</b>` -> Check-in). An assistant message without --thread and with nothing to follow
    lands there, so a proactive message that forgot --thread is still filed (2026-11-01)."""
    m = HEADING.match(html_text.strip())
    if not m:
        return None
    head = " ".join(plain(m.group(1)).split()).casefold()
    best = None
    for t in s.scalars(select(Thread).where(Thread.host_id == h.id)):
        title = t.title.casefold()
        rest = head[len(title) :]
        fits = head.startswith(title) and not (rest and rest[0].isalnum())
        if fits and (best is None or len(title) > len(best.title)):
            best = t
    return best


def threads_json(s: Session, h: Host) -> list[dict]:
    """The host's threads, latest message first (an empty one counts from its creation)."""
    q = (
        select(
            Thread,
            func.max(Message.id),
            func.max(case((Message.direction == "out", Message.id))),
            func.count(Message.id),
            func.max(Message.created_at),
        )
        .outerjoin(Message, Message.thread_id == Thread.id)
        .where(Thread.host_id == h.id)
        .group_by(Thread.id)
    )
    rows = sorted(s.execute(q), key=lambda r: (r[4] or r[0].created_at, r[0].id), reverse=True)
    pins: dict[int, list[dict]] = {}
    for p in s.scalars(pins_query([t.id for t, *_ in rows])):
        pins.setdefault(p.thread_id, []).append(pin_json(p))
    checks: dict[int, list[dict]] = {}
    for c in s.scalars(checklist_query([t.id for t, *_ in rows])):
        checks.setdefault(c.thread_id, []).append(check_json(c))
    return [
        {
            "id": t.id,
            "title": t.title,
            "created_at": iso(t.created_at),
            "last_at": iso(last_at or t.created_at),
            "last_id": last_id,
            "last_out_id": last_out_id,
            "count": count,
            "pins": pins.get(t.id, []),
            "checklist": checks.get(t.id, []),
            "summary": t.summary,
            "summary_at": iso(t.summary_at),
            "inbox": is_inbox(t),
            "muted": bool(t.muted),
        }
        for t, last_id, last_out_id, count, last_at in rows
    ]


def thread_json(s: Session, h: Host, t: Thread) -> dict:
    return next(r for r in threads_json(s, h) if r["id"] == t.id)


def publish_threads(request: Request, s: Session, h: Host) -> None:
    request.app.state.broker.publish("threads", {"host": h.name, "threads": threads_json(s, h)})


def merge_thread(request: Request, s: Session, h: Host, t: Thread, into: int) -> dict:
    """Merge thread `t` into thread `into` of the same host: all its messages move there and `t`
    is deleted. Returns the target thread with the number of moved messages."""
    if into == t.id:
        raise HTTPException(400, "cannot merge a thread into itself")
    target = own_thread(s, h, into)
    moved = list(s.scalars(select(Message).where(Message.thread_id == t.id)))
    for m in moved:
        m.thread_id = target.id
    # the merged thread's pins go after the target's; the target keeps its note, one without
    # takes the merged thread's
    after = max((p.pos for p in thread_pins(s, target)), default=-1) + 1
    for i, p in enumerate(thread_pins(s, t)):
        p.thread_id, p.pos = target.id, after + i
    for c in thread_checklist(s, t):
        c.thread_id = target.id
    if not target.note and t.note:
        target.note = t.note
    if not target.summary and t.summary:
        target.summary, target.summary_at = t.summary, t.summary_at
    s.flush()
    s.delete(t)
    s.commit()
    for m in moved:
        publish_msg(request, m, h)
    publish_threads(request, s, h)
    return {**thread_json(s, h, target), "moved": len(moved)}


def pin_text(text: str) -> str:
    """Trimmed lines, at most one empty line in a row."""
    lines = "\n".join(x.rstrip() for x in text.strip().splitlines())
    return re.sub(r"\n{3,}", "\n\n", lines)


def pins_query(thread_ids: list[int]):
    return (
        select(ThreadPin)
        .where(ThreadPin.thread_id.in_(thread_ids))
        .order_by(ThreadPin.pos, ThreadPin.id)
    )


def thread_pins(s: Session, t: Thread) -> list[ThreadPin]:
    return list(s.scalars(pins_query([t.id])))


def pin_json(p: ThreadPin) -> dict:
    """A pin with its text rendered like a message (`html`); `text` is the source to edit."""
    return {
        "id": p.id,
        "title": p.title,
        "text": p.text,
        "html": render(p.text),
        "by": p.by,
        "message_id": p.message_id,
        "created_at": iso(p.created_at),
        "updated_at": iso(p.updated_at),
    }


def summary_json(t: Thread) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "summary": t.summary,
        "summary_at": iso(t.summary_at),
    }


def drop_pins(s: Session, t: Thread) -> None:
    """A thread's pins go before the thread itself (they point at it)."""
    s.execute(delete(ThreadPin).where(ThreadPin.thread_id == t.id))


def checklist_query(thread_ids: list[int]):
    return (
        select(ChecklistItem)
        .where(ChecklistItem.thread_id.in_(thread_ids))
        .order_by(ChecklistItem.id)
    )


def thread_checklist(s: Session, t: Thread) -> list[ChecklistItem]:
    return list(s.scalars(checklist_query([t.id])))


def check_json(c: ChecklistItem) -> dict:
    return {
        "id": c.id,
        "text": c.text,
        "status": c.status,
        # older nodes' hub-checklist read `done`
        "done": c.status == "done",
        "by": c.by,
        "message_id": c.message_id,
        "created_at": iso(c.created_at),
        "done_at": iso(c.done_at),
        "blocked": c.blocked,
        "kind": c.kind or "robot",
    }


def drop_checklist(s: Session, t: Thread) -> None:
    """A thread's checklist goes before the thread itself (it points at it)."""
    s.execute(delete(ChecklistItem).where(ChecklistItem.thread_id == t.id))


def check_text(text: str) -> str:
    return " ".join(text.split())


CHECK_KINDS = ("human", "robot")


def check_kind(kind: str) -> None:
    """human: needs the user; robot: an agent can do it alone. Anything else is a 400."""
    if kind not in CHECK_KINDS:
        raise HTTPException(400, f"a checklist item kind is human or robot, not {kind!r}")


HUMAN_HINT = re.compile(
    r"^(amin|user)\b|^(ask|tell|send|approve|merge|decide|confirm|pay|log ?in|sign|install|enable|"
    r"reply|wait|later)\b|\b(via drop|needs amin|amin sends|waits on|user step|on amin|"
    r"amin'?s (tap|ok|word)|tap|approval)\b",
    re.I,
)


def guess_kind(text: str) -> str:
    """human when the text reads as a step for the user (an ask, an approval, a send)."""
    return "human" if HUMAN_HINT.search(text) else "robot"


def add_checks(
    request: Request,
    s: Session,
    h: Host,
    t: Thread,
    texts: list[str],
    message_id: int | None,
    by: str,
    kind: str | None = None,
) -> dict:
    """New open items at the end of the checklist. A text the thread already has open, in
    progress or dismissed (ignoring case and spacing) is skipped, so adding the same to-do
    twice keeps one and a dismissed one does not come back. Done items do not count toward
    CHECK_COUNT; the oldest of them go so that only the newest CHECK_DONE_KEEP stay."""
    if kind is not None:
        check_kind(kind)
    items = thread_checklist(s, t)
    open_texts = {c.text.casefold() for c in items if c.status != "done"}
    new = []
    for raw in texts:
        text = check_text(raw)
        if not text:
            raise HTTPException(400, "empty checklist item")
        if len(text) > CHECK_MAX:
            raise HTTPException(400, f"a checklist item has at most {CHECK_MAX} chars")
        if text.casefold() not in open_texts:
            open_texts.add(text.casefold())
            new.append(text)
    guessed = {x: kind or guess_kind(x) for x in new}
    done = [c for c in items if c.status == "done"]
    if len(items) - len(done) + len(new) > CHECK_COUNT:
        raise HTTPException(
            400,
            f"a checklist holds at most {CHECK_COUNT} open, in progress or dismissed items; "
            "tick, remove or clear some",
        )
    done.sort(key=lambda c: (c.done_at or c.created_at, c.id), reverse=True)
    for c in done[CHECK_DONE_KEEP:]:
        s.delete(c)
    at = now()
    for text in new:
        s.add(
            ChecklistItem(
                thread_id=t.id,
                text=text,
                status="open",
                by=by,
                message_id=message_id,
                created_at=at,
                kind=guessed[text],
            )
        )
    return pins_changed(request, s, h, t)


def own_check(s: Session, t: Thread, cid: int) -> ChecklistItem:
    c = s.get(ChecklistItem, cid)
    if not c or c.thread_id != t.id:
        raise HTTPException(404, "checklist item not found")
    return c


def edit_checks(
    request: Request,
    s: Session,
    h: Host,
    t: Thread,
    ids: list[int],
    text: str | None,
    status: str | None,
    blocked: str | None = None,
    kind: str | None = None,
) -> dict:
    """Give items a new status (done ticks, open unticks or restores, dismissed puts aside)
    and/or a new text (None leaves it). An item in progress cannot be dismissed (409): the
    assistant finishes it with done. `blocked` flags an open item as waiting on something with
    that reason (an item in progress goes back to open), "" unflags; a status other than open
    unflags too (work started on a flagged item clears the flag)."""
    items = [own_check(s, t, cid) for cid in ids]
    if kind is not None:
        check_kind(kind)
    if blocked is not None:
        blocked = check_text(blocked)
        if len(blocked) > CHECK_MAX:
            raise HTTPException(400, f"a flag reason has at most {CHECK_MAX} chars")
        for c in items:
            if blocked and (status or c.status) not in ("open", "working"):
                raise HTTPException(409, f"checklist item c{c.id} is {c.status}, cannot be flagged")
    if text is not None:
        text = check_text(text)
        if not text:
            raise HTTPException(400, "empty checklist item; delete it instead")
        if len(text) > CHECK_MAX:
            raise HTTPException(400, f"a checklist item has at most {CHECK_MAX} chars")
    if status == "dismissed":
        for c in items:
            if c.status == "working":
                raise HTTPException(
                    409,
                    f"checklist item c{c.id} is in progress and cannot be dismissed; "
                    "the assistant finishes it with hub-checklist done",
                )
    for c in items:
        if text is not None:
            c.text = text
        if status is not None and status != c.status:
            c.status, c.done_at = status, now() if status == "done" else None
            if status != "open":
                c.blocked = None
        if kind is not None:
            c.kind = kind
        if blocked is not None:
            c.blocked = blocked or None
            if blocked and c.status == "working":
                c.status = "open"
    return pins_changed(request, s, h, t)


def work_on_check(
    request: Request, s: Session, h: Host, t: Thread, cid: int, comment: str = ""
) -> dict:
    """Work on this: the open item goes in progress and the assistant gets it as a message the
    user sent in the thread, `[checklist] work on: <text> (c<id>, from #w<id>)`, with the user's
    optional comment (one line) on a second line `comment: <comment>`."""
    c = own_check(s, t, cid)
    if c.status != "open":
        raise HTTPException(409, f"checklist item is {c.status}, not open")
    c.status, c.done_at, c.blocked = "working", None, None
    source = f", from #w{c.message_id}" if c.message_id else ""
    line = f"[checklist] work on: {c.text} (c{c.id}{source})"
    shown = f"Work on: {c.text}"
    if comment := " ".join(comment.split()):
        line += f"\ncomment: {comment}"
        shown += f"\nComment: {comment}"
    user_message(request, s, h, "checklist", shown, thread_id=t.id, deliver=line)
    return pins_changed(request, s, h, t)


def clear_summarize(request: Request, s: Session, h: Host, t: Thread) -> dict:
    """Clear + summarize: the host's assistant gets `[threads] clear-summarize t<id>`, writes a
    summary pin, then archives the messages before this request (hub-thread archive)."""
    line = (
        f"[threads] clear-summarize t{t.id}: write a summary pin (hub-thread pin t{t.id} -"
        f' --title "Summary <date>"), then run hub-thread archive t{t.id} --before w{{mid}}'
    )
    user_message(request, s, h, "threads", "Clear + summarize", thread_id=t.id, deliver=line)
    return thread_json(s, h, t)


def archive_messages(
    request: Request, s: Session, h: Host, t: Thread, before: int = 0, restore: bool = False
) -> dict:
    """Archive the thread's messages (those before message `before`, 0: all), or restore its
    archived ones. Every device reloads the thread."""
    q = update(Message).where(Message.thread_id == t.id)
    if restore:
        q = q.where(Message.archived_at.is_not(None)).values(archived_at=None)
    else:
        q = q.where(Message.archived_at.is_(None)).values(archived_at=now())
        if before:
            q = q.where(Message.id < before)
    n = s.execute(q).rowcount
    s.commit()
    request.app.state.broker.publish("archived", {"host": h.name, "thread": t.id})
    publish_threads(request, s, h)
    return {"id": t.id, "title": t.title, "count": n}


def clear_checks(request: Request, s: Session, h: Host, t: Thread, status: str) -> dict:
    """Clear dismissed: every item of the thread with this status goes."""
    s.execute(
        delete(ChecklistItem).where(ChecklistItem.thread_id == t.id, ChecklistItem.status == status)
    )
    return pins_changed(request, s, h, t)


def delete_checks(request: Request, s: Session, h: Host, t: Thread, ids: list[int]) -> dict:
    for c in [own_check(s, t, cid) for cid in ids]:
        s.delete(c)
    return pins_changed(request, s, h, t)


def pin_title(title: str) -> str:
    return clip(" ".join(title.split()), PIN_TITLE_MAX)


def message_pin(s: Session, t: Thread, message_id: int) -> str:
    """Pin text from message `message_id` (one of the thread's), formatting kept, cut to
    PIN_MAX (a cut one as plain text, so no markup is left half open)."""
    m = s.get(Message, message_id)
    if not m or m.thread_id != t.id:
        raise HTTPException(400, "the message is not in this thread")
    text = pin_text(source(m.html) if m.html else m.text)
    if len(text) > PIN_MAX:
        text = clip(pin_text(plain(m.html) or m.text), PIN_MAX)
    if not text:
        raise HTTPException(400, "the message has no text to pin")
    return text


def pins_changed(request: Request, s: Session, h: Host, t: Thread) -> dict:
    """Commit, give every device the new thread list, return the thread."""
    s.commit()
    publish_threads(request, s, h)
    return thread_json(s, h, t)


def add_pin(
    request: Request,
    s: Session,
    h: Host,
    t: Thread,
    text: str,
    title: str,
    message_id: int | None,
    by: str,
) -> dict:
    """A new last pin: the text of message `message_id`, else `text`. `by`: "user" or
    "assistant"."""
    pins = thread_pins(s, t)
    if len(pins) >= PIN_COUNT:
        raise HTTPException(400, f"a thread holds at most {PIN_COUNT} pins; edit or remove one")
    text = message_pin(s, t, message_id) if message_id is not None else pin_text(text)
    if not text:
        raise HTTPException(400, "empty pin")
    at = now()
    pos = max((p.pos for p in pins), default=-1) + 1
    s.add(
        ThreadPin(
            thread_id=t.id,
            pos=pos,
            title=pin_title(title),
            text=text,
            by=by,
            message_id=message_id,
            created_at=at,
            updated_at=at,
        )
    )
    return pins_changed(request, s, h, t)


def own_pin(s: Session, t: Thread, pid: int) -> ThreadPin:
    p = s.get(ThreadPin, pid)
    if not p or p.thread_id != t.id:
        raise HTTPException(404, "pin not found")
    return p


def edit_pin(
    request: Request,
    s: Session,
    h: Host,
    t: Thread,
    pid: int,
    text: str | None,
    title: str | None,
    by: str,
) -> dict:
    """New text and/or title for one pin (None leaves it); it keeps the message it came from."""
    p = own_pin(s, t, pid)
    if text is not None:
        if not pin_text(text):
            raise HTTPException(400, "empty pin; delete it instead")
        p.text = pin_text(text)
    if title is not None:
        p.title = pin_title(title)
    p.by, p.updated_at = by, now()
    return pins_changed(request, s, h, t)


def delete_pin(request: Request, s: Session, h: Host, t: Thread, pid: int) -> dict:
    s.delete(own_pin(s, t, pid))
    return pins_changed(request, s, h, t)


def clear_pins(request: Request, s: Session, h: Host, t: Thread) -> dict:
    drop_pins(s, t)
    return pins_changed(request, s, h, t)


def order_pins(request: Request, s: Session, h: Host, t: Thread, ids: list[int]) -> dict:
    """The thread's pins in this order: `ids` must name each of them once."""
    pins = {p.id: p for p in thread_pins(s, t)}
    if sorted(ids) != sorted(pins):
        raise HTTPException(400, "the order must list each pin of the thread once")
    for i, pid in enumerate(ids):
        pins[pid].pos = i
    return pins_changed(request, s, h, t)


def set_first_pin(
    request: Request, s: Session, h: Host, t: Thread, text: str, message_id: int | None, by: str
) -> dict:
    """The single-pin call of older nodes (PUT .../pin): replaces pin 1 (adds it when there is
    none), "" removes every pin. Returns the thread with the old `pin` and `pin_msg` fields."""
    pins = thread_pins(s, t)
    text = message_pin(s, t, message_id) if message_id is not None else pin_text(text)
    if text and pins:
        first = pins[0]
        first.text, first.by, first.message_id, first.updated_at = text, by, message_id, now()
        out = pins_changed(request, s, h, t)
    elif text:
        out = add_pin(request, s, h, t, text, "", message_id, by)
    else:
        out = clear_pins(request, s, h, t)
    return {**out, "pin": text, "pin_msg": message_id if text else None}


def move_message(s: Session, m: Message, thread_id: int) -> list[Message]:
    """Move a message into a thread with its reply chain: replies to it, replies
    to those, and so on, as far as they were in the same thread as the message. A question
    takes its answers and taps along. Returns the moved messages (none when already there)."""
    old = m.thread_id
    if old == thread_id:
        return []
    m.thread_id = thread_id
    moved, ids = [m], [m.id]
    same = Message.thread_id.is_(None) if old is None else Message.thread_id == old
    while ids and len(moved) < MOVE_MAX:
        q = select(Message).where(Message.host_id == m.host_id, Message.reply_to.in_(ids), same)
        replies = list(s.scalars(q.order_by(Message.id).limit(MOVE_MAX - len(moved))))
        for r in replies:
            r.thread_id = thread_id
        moved += replies
        ids = [r.id for r in replies]
    return moved


def move_notice(
    request: Request,
    s: Session,
    h: Host,
    thread: Thread,
    moved: list[Message],
    reply: Message | None = None,
) -> Message | None:
    """When the assistant sorts the user's own messages out of the Inbox (hub-notify --thread,
    hub-thread assign/apply), a notice stays in the Inbox: which thread they went to and where
    the response is (`reply`, else the reply that moved along, else the moved message itself).
    Kind "notice": never sorted, never delivered. None when no message of the user moved."""
    mine = [x for x in moved if x.direction == "in" and x.kind not in ("peer", NOTICE)]
    if not mine or is_inbox(thread):
        return None
    first = mine[0]
    ids = {x.id for x in mine}
    reply = reply or next((x for x in moved if x.direction == "out" and x.reply_to in ids), None)
    where = f"reply #w{reply.id}" if reply else f"#w{first.id}"
    snippet = clip(" ".join((plain(first.html) or first.text).split()), NOTICE_SNIPPET)
    more = f" (+{len(mine) - 1} more)" if len(mine) > 1 else ""
    text = (
        f"Moved to t{thread.id} <b>{html.escape(thread.title)}</b> · {where}\n"
        f"<i>“{html.escape(snippet or first.kind)}”</i>{more}"
    )
    n = Message(
        host_id=h.id,
        direction="out",
        kind=NOTICE,
        text=text,
        html=render(text),
        reactions=[],
        created_at=now(),
        thread_id=inbox(request, s, h).id,
    )
    s.add(n)
    s.flush()
    return n


def thread_context(s: Session, h: Host, thread: Thread, sort: bool) -> dict:
    """Delivery fields: the thread the message is in, or for one in the Inbox the assistant
    should sort, the most recently active other threads to pick from."""
    if sort and is_inbox(thread):
        recent = [t for t in threads_json(s, h) if not t["inbox"]][:SORT_THREADS]
        return {"threads": [{"id": t["id"], "title": t["title"][:SORT_TITLE]} for t in recent]}
    return {"thread": {"id": thread.id, "title": thread.title}}


def reply_context(s: Session, h: Host, reply_to: int | None) -> dict:
    if not reply_to:
        return {"reply_to": None, "reply_text": None}
    m = s.get(Message, reply_to)
    if not m or m.host_id != h.id:
        raise HTTPException(400, "reply_to not found")
    text = plain(m.html) or m.text
    return {"reply_to": m.id, "reply_text": " ".join(text.split())[:300]}


def user_message(
    request: Request,
    s: Session,
    h: Host,
    kind: str,
    text: str,
    reply_to: int | None = None,
    audio_url: str | None = None,
    images: list[str] | None = None,
    thread_id: int | None = None,
    sort: bool = False,
    files: list[dict] | None = None,
    deliver: str | None = None,
    run: dict | None = None,
    worker: str | None = None,
) -> Message:
    """Store a user-to-agent message and queue it for the node. Its thread: the one given,
    else the one of the message it replies to, else the Inbox. `sort`: a message in the Inbox
    asks the assistant to sort it (typed, voice, photo and file messages only).
    `deliver`: the text the assistant gets when it needs more than the bubble shows.
    `run`: the composer's model and effort picks for this request (`{"model": "opus"}`).
    `worker`: the agent this message was typed to (shown under that agent's filter)."""
    ctx = reply_context(s, h, reply_to)
    target = s.get(Message, ctx["reply_to"]) if ctx["reply_to"] else None
    if thread_id is not None:
        thread = own_thread(s, h, thread_id)
    elif target and target.thread_id:
        thread = s.get(Thread, target.thread_id)
    else:
        thread = None
    thread = thread or inbox(request, s, h)
    m = Message(
        host_id=h.id,
        direction="in",
        kind=kind,
        text=text,
        html=render(text) if text else "",
        reply_to=ctx["reply_to"],
        reactions=[],
        audio_url=audio_url,
        images=images,
        files=files,
        user=request.headers.get("tailscale-user-login"),
        created_at=now(),
        thread_id=thread.id,
        worker=worker,
    )
    s.add(m)
    s.commit()
    publish_msg(request, m, h)
    ctx |= thread_context(s, h, thread, sort)
    if run := {k: v for k, v in (run or {}).items() if v}:
        ctx["run"] = run
    # an item answer closes the message once every item is answered (close_when_all_answered)
    if target and target.direction == "out" and kind not in ("item", "item_reply"):
        close_action(request, s, target, h)
    if kind == "voice":
        enqueue(request, s, h, {"cmd": "voice", "id": m.id, "audio_url": audio_url, **ctx})
    elif kind == "photo":
        payload = {"cmd": "photo", "id": m.id, "images": images, "text": text, **ctx}
        enqueue(request, s, h, payload)
    elif kind == "file":
        payload = {"cmd": "file", "id": m.id, "files": files, "text": text, **ctx}
        enqueue(request, s, h, payload)
    else:
        # `{mid}` in `deliver`: this message's own w<id>
        line = (deliver or text).replace("{mid}", str(m.id))
        payload = {"cmd": "deliver", "id": m.id, "kind": kind, "text": line, **ctx}
        enqueue(request, s, h, payload)
    from .pickup import receipt  # pickup imports core

    receipt(request.app, s, h, m)
    return m


def main_run(h: Host) -> dict:
    """Model and effort the main session actually runs, as the node last read them."""
    info = (h.info or {}).get("host") or {}
    return {
        "model": info.get("model"),
        "effort": (h.agents or {}).get("effort") or info.get("effort"),
    }


def runs_other(h: Host, levels: dict) -> bool:
    """The main session runs another Claude model or effort than `levels` asks for."""
    run, model = main_run(h), (levels.get("claude") or {}).get("main")
    other_model = str(run["model"] or "").startswith("claude-") and model and run["model"] != model
    return bool(other_model or (run["effort"] and run["effort"] != levels["main"]))


def get_effort(h: Host) -> dict:
    """The host's levels plus `saved`: defaults only reach its session once someone saves them."""
    return {**DEFAULT_EFFORT, **(h.effort or {}), "saved": h.effort is not None}


def queue_effort(request: Request, s: Session, h: Host, effort: dict, drift: bool = False) -> bool:
    """Queue the levels for the host's node unless it already got exactly these. `drift`
    (Save in Settings): queue them again when the session runs another main model or effort."""
    levels = {"main": effort["main"], "agents": effort["agents"]}
    for key in ("max_agents", "codex", "claude", "copilot"):
        if effort.get(key):
            levels[key] = effort[key]
    if h.effort_applied == levels and not (drift and runs_other(h, levels)):
        return False
    h.effort_applied = levels
    enqueue(request, s, h, {"cmd": "effort", **levels})
    return True
