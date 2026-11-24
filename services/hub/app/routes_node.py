"""Node-facing API: nodes register, stream their command queue, push state and messages."""

import asyncio
import re
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import auth, pickup
from .core import (
    INBOX,
    NOTICE,
    add_checks,
    add_pin,
    archive_messages,
    clear_checks,
    clear_pins,
    clip,
    close_action,
    delete_checks,
    delete_pin,
    edit_checks,
    edit_pin,
    enqueue,
    get_db,
    get_effort,
    get_host,
    host_json,
    in_inbox,
    inbox,
    iso,
    item_key,
    label,
    merge_thread,
    move_message,
    move_notice,
    msg_json,
    now,
    order_pins,
    own_thread,
    pin_json,
    publish_host,
    publish_msg,
    publish_threads,
    queue_effort,
    set_first_pin,
    sse,
    summary_json,
    thread_by_heading,
    thread_by_title,
    thread_checklist,
    thread_json,
    thread_pins,
    threads_json,
    title_taken,
)
from .hostinfo import clean_part, with_knowledge, with_local
from .hostremove import removed_hosts
from .models import Delivery, Host, Message, NodeToken, Thread
from .peers import allowed, blocked_detail, get_policy
from .render import plain, push_text, render
from .routes_auth import announce, who
from .routes_ui import MAX_FILES, read_file, rename_thread, save_file, save_media
from .schemas import (
    AckIn,
    ArchiveIn,
    AssignIn,
    CheckAddIn,
    CheckEditIn,
    Commands,
    InfoIn,
    MergeIn,
    NodeThreadIn,
    NoteIn,
    NotifyIn,
    PeerIn,
    PinAddIn,
    PinEditIn,
    PinIn,
    PinOrderIn,
    ProgressIn,
    ReactIn,
    RegisterIn,
    StateIn,
    StatusIn,
    SummaryIn,
    SystemIn,
    ThreadIn,
    TranscriptIn,
)
from .security import from_tailnet
from .tts import TTSError, get_voice

router = APIRouter(prefix="/api/nodes/{name}")
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
# thread context: characters kept per message (pasted and voice text stays short)
CONTEXT_TEXT = 200
# the scheduled jobs' fixed threads (assistant/rules.md), by letters and digits ignoring case:
# hub-thread rename leaves them alone, so the jobs keep landing in them
JOB_THREADS = {"morningbrief", "mailwatch", "checkin", "update", "monitoring"}


def node_host(s: Session, name: str):
    if not NAME.match(name):
        raise HTTPException(400, "invalid node name")
    if name in removed_hosts(s):
        raise HTTPException(410, f"{name} was removed from the hub: enroll again to rejoin")
    h = get_host(s, name, create=True)
    h.last_seen = now()
    return h


def own_message(s: Session, h, mid: int) -> Message:
    m = s.get(Message, mid)
    if not m or m.host_id != h.id:
        raise HTTPException(404, "message not found")
    return m


@router.post("/enroll")
async def enroll(name: str, request: Request, s: Session = Depends(get_db)):
    """Open without a token: the node sends the random token it keeps (Bearer). A new token
    becomes a "node" request to approve in the app or with `task device:approve`. Only from the
    tailnet or this machine, and not for a name that has a token until that one is revoked."""
    if not from_tailnet(request.headers):
        auth.log.warning("node enroll for %s refused (not tailnet) from %s", name, who(request))
        raise HTTPException(403, "enroll only from the tailnet")
    if not NAME.match(name):
        raise HTTPException(400, "invalid node name")
    token = auth.bearer(request.headers)
    if not token or len(token) < 32:
        raise HTTPException(400, "send a random token (32+ characters) as Authorization: Bearer")
    th = auth.token_hash(token)
    node = s.scalar(select(NodeToken).where(NodeToken.token_hash == th))
    if node:
        if node.name != name:
            raise HTTPException(403, "this token belongs to another node")
        return {"state": "approved"}
    if s.scalar(select(NodeToken.id).where(NodeToken.name == name)):
        auth.log.warning("node enroll for %s refused (has a token) from %s", name, who(request))
        raise HTTPException(409, f"{name} has an approved token: revoke it in the app first")
    req = auth.request_for(s, th)
    if req and req.name != name:
        raise HTTPException(403, "this token belongs to another node")
    if not req:
        where = auth.origin(request.headers, request.client)
        req = auth.open_request(s, th, name, where, kind="node")
        if not req:
            raise HTTPException(429, "too many nodes waiting for approval")
        auth.log.warning("node %s waits for approval (#%d) from %s", name, req.id, where)
        announce(request, s, req)
    return {"state": req.status, "id": req.id}


@router.post("/register")
async def register(name: str, body: RegisterIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    if body.commands is not None:
        h.commands = [c.model_dump() for c in body.commands]
    if body.description is not None:
        h.description = body.description.strip()
    # an older node reports nothing: the UI shows "update node" for its settings
    h.capabilities = body.capabilities.model_dump() if body.capabilities else None
    s.commit()
    effort = get_effort(h)
    if "effort" not in (body.features or []):
        # an older node ignores effort commands: forget what was sent so it gets them after
        # an update
        h.effort_applied = None
        s.commit()
    elif effort["saved"]:
        queue_effort(request, s, h, effort)
    publish_host(request, s, h)
    # effort: the node keeps the Subagents setting for its Agent spawn hook
    return {"prefs": h.prefs or {}, "jobs": h.jobs or {}, "effort": effort}


def pending(s: Session, host_id: int, after: int = 0) -> list[Delivery]:
    q = select(Delivery).where(
        Delivery.host_id == host_id, Delivery.acked_at.is_(None), Delivery.id > after
    )
    return list(s.scalars(q.order_by(Delivery.id)))


@router.get("/pending")
async def get_pending(name: str, s: Session = Depends(get_db)):
    h = get_host(s, name)
    return [{**d.payload, "delivery": d.id} for d in pending(s, h.id)]


@router.get("/stream")
async def stream(name: str, request: Request):
    app = request.app
    broker = app.state.broker
    with app.state.Session() as s:
        host_id = node_host(s, name).id
        s.commit()

    async def gen():
        broker.connected[name] = broker.connected.get(name, 0) + 1
        with app.state.Session() as s:
            publish_host(request, s, get_host(s, name))
        last = 0
        ev = broker.node_event(name)
        try:
            while not await request.is_disconnected():
                ev.clear()
                with app.state.Session() as s:
                    if not s.get(Host, host_id):
                        break  # removed from the hub
                    items = pending(s, host_id, last)
                for d in items:
                    last = d.id
                    yield sse("cmd", {**d.payload, "delivery": d.id})
                try:
                    await asyncio.wait_for(ev.wait(), timeout=15)
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            broker.connected[name] -= 1
            with app.state.Session() as s:
                h = s.scalar(select(Host).where(Host.name == name))
                if h:
                    publish_host(request, s, h)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


MESSAGE_CMDS = ("deliver", "voice", "photo", "file")


@router.post("/ack")
async def ack(name: str, body: AckIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    delivered = []
    for d in s.scalars(select(Delivery).where(Delivery.host_id == h.id, Delivery.id.in_(body.ids))):
        d.acked_at = now()
        if d.payload.get("cmd") in MESSAGE_CMDS and (m := s.get(Message, d.payload.get("id"))):
            if m.host_id == h.id and not m.delivered_at:
                m.delivered_at = d.acked_at
                delivered.append(m)
    s.commit()
    for m in delivered:
        publish_msg(request, m, h)
    return {"ok": True}


@router.post("/messages/{mid}/seen")
async def seen(name: str, mid: int, request: Request, s: Session = Depends(get_db)):
    """The node found the message in the agent CLI's transcript (read receipt 👀)."""
    h = node_host(s, name)
    m = own_message(s, h, mid)
    if not m.seen_at:
        m.seen_at = now()
        m.delivered_at = m.delivered_at or m.seen_at
    s.commit()
    publish_msg(request, m, h)
    return msg_json(m, h.name)


@router.post("/messages/{mid}/progress")
async def progress(
    name: str, mid: int, body: ProgressIn, request: Request, s: Session = Depends(get_db)
):
    """hub-progress: a worker's one-line progress under the request it works on, posted
    without waking the main session (a muted notice in the request's thread)."""
    h = node_host(s, name)
    m = own_message(s, h, mid)
    return msg_json(pickup.progress(request.app, s, h, m, body.text, body.name), h.name)


@router.post("/messages/{mid}/done")
async def action_done(name: str, mid: int, request: Request, s: Session = Depends(get_db)):
    """hub-notify --done: the assistant closes its own action message (answered in a typed
    message, or obsolete); it leaves the "Needs you" bell like a dismiss there."""
    h = node_host(s, name)
    m = own_message(s, h, mid)
    if m.direction != "out" or not m.action:
        raise HTTPException(404, "action not found")
    close_action(request, s, m, h)
    return msg_json(m, h.name)


@router.post("/heartbeat")
async def heartbeat(name: str, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}


@router.put("/system")
async def system(name: str, body: SystemIn, request: Request, s: Session = Depends(get_db)):
    """Latest CPU, memory and plan usage of the node, kept in memory and sent with the host."""
    h = node_host(s, name)
    hook = body.agent_hook.model_dump() if body.agent_hook else None
    if hook and h.capabilities and h.capabilities.get("agent_hook") != hook:
        h.capabilities = {**h.capabilities, "agent_hook": hook}
    s.commit()
    data = body.model_dump(exclude={"agent_hook"})
    request.app.state.broker.system[h.name] = {**data, "at": iso(now())}
    publish_host(request, s, h)
    return {"ok": True}


@router.post("/state")
async def state(name: str, body: StateIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    pusher = request.app.state.pusher
    if body.master_state is not None:
        if body.master_state == "unknown" and h.master_state not in ("unknown",):
            pusher.notify(
                h.name,
                "alert",
                f"{label(h)}: assistant not found",
                "The tmux session is gone or not readable.",
            )
        h.master_state = body.master_state
    if body.activity is not None:
        h.activity = body.activity
    if body.agents is not None:
        was_active = {a["id"] for a in (h.agents or {}).get("active", [])}
        for a in body.agents.get("finished", []):
            if a.get("id") in was_active:
                pusher.notify(
                    h.name, "agent", f"{label(h)}: agent finished", a.get("description") or a["id"]
                )
        h.agents = body.agents
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}


def utc(dt: datetime | None) -> datetime | None:
    """A deadline as naive UTC, like every stored time (no offset given = already UTC)."""
    if dt and dt.tzinfo:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


@router.post("/messages")
async def notify(name: str, body: NotifyIn, request: Request, s: Session = Depends(get_db)):
    """Its thread: `thread_title` (found or created), else `thread`, else the one of the message
    it replies to, else the thread its bold title names (see thread_by_heading), else the Inbox.
    A thread chosen here also sorts the message it replies to when that one is in the Inbox."""
    h = node_host(s, name)
    target = own_message(s, h, body.reply_to) if body.reply_to else None
    waiting = target is not None and in_inbox(s, target)
    new_thread, moved = False, []
    if body.thread_title:
        thread, new_thread = thread_by_title(s, h, body.thread_title)
    elif body.thread:
        thread = own_thread(s, h, body.thread)
    elif target and target.thread_id and not waiting:
        thread = s.get(Thread, target.thread_id)
    else:
        thread = thread_by_heading(s, h, body.html)
    thread = thread or inbox(request, s, h)
    if waiting and target.thread_id != thread.id:
        moved = move_message(s, target, thread.id)
    m = Message(
        host_id=h.id,
        direction="out",
        kind="text",
        text=body.html,
        html=render(body.html),
        reply_to=body.reply_to,
        buttons=body.buttons or None,
        form=body.form,
        select=body.select,
        items=[
            {
                "text": " ".join(i.text.split()),
                "html": render(" ".join(i.text.split())),
                "buttons": i.buttons,
                "input": i.input,
                "answer": None,
                "reply": None,
            }
            for i in body.items or []
        ]
        or None,
        reactions=[],
        created_at=now(),
        action=body.action,
        due=utc(body.due) if body.action else None,
        thread_id=thread.id,
    )
    s.add(m)
    s.flush()
    # the user's message left the Inbox: a notice there names the thread and this reply
    notice = move_notice(request, s, h, thread, moved, m)
    s.commit()
    for x in [*moved, m, *([notice] if notice else [])]:
        publish_msg(request, x, h)
    if new_thread or moved:
        publish_threads(request, s, h)
    publish_host(request, s, h)
    question = bool(m.action or m.buttons or m.form or m.select or m.items)
    body_text = push_text(m.html) or "New message"
    # the reply's push is the notice's too: its title names the thread it moved to
    request.app.state.pusher.notify(
        h.name,
        "question" if question else "message",
        (
            f"{label(h)}: waiting on you"
            if question
            else f"{label(h)} · {thread.title}" if notice else label(h)
        ),
        body_text,
        m.id,
    )
    # the thread's open and in progress checklist items: hub-notify shows them after the reply,
    # so the assistant ticks what the reply finished and adds new follow-ups
    checks = [
        {"id": c.id, "text": c.text, "status": c.status, "created_at": iso(c.created_at)}
        for c in thread_checklist(s, thread)
        if c.status in ("open", "working")
    ]
    return {**msg_json(m, h.name), "checklist": checks}


@router.get("/threads")
async def threads(name: str, s: Session = Depends(get_db)):
    h = node_host(s, name)
    s.commit()
    return threads_json(s, h)


def assign(request: Request, s: Session, h, thread: Thread, ids: list[int]) -> dict:
    """Sort messages in the Inbox into a thread, each with its reply chain. Messages already in
    another thread (sorted by the user or before) and unknown ids are skipped."""
    moved: list[Message] = []
    skipped = []
    for mid in ids:
        m = s.get(Message, mid)
        ok = m and m.host_id == h.id and m.kind != NOTICE and m.thread_id != thread.id
        if ok and in_inbox(s, m):
            moved += move_message(s, m, thread.id)
        elif not (m and m in moved):
            skipped.append(mid)
    # the user's messages left the Inbox: a notice there says where they went, with a push
    notice = move_notice(request, s, h, thread, moved)
    s.commit()
    for m in [*moved, *([notice] if notice else [])]:
        publish_msg(request, m, h)
    publish_threads(request, s, h)
    if notice:  # a tap opens the moved message in its thread
        title, body = f"{label(h)}: moved to {thread.title}", push_text(notice.html)
        request.app.state.pusher.notify(h.name, "message", title, body, moved[0].id)
    return {"moved": [m.id for m in moved], "skipped": skipped}


@router.post("/threads")
async def node_thread(
    name: str, body: NodeThreadIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread new/apply: find or create the thread by title, then sort `ids` into it."""
    h = node_host(s, name)
    t, _ = thread_by_title(s, h, body.title)
    result = assign(request, s, h, t, body.ids)
    return {**thread_json(s, h, t), **result}


@router.post("/threads/{tid}/messages")
async def node_assign(
    name: str, tid: int, body: AssignIn, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    return assign(request, s, h, own_thread(s, h, tid), body.ids)


@router.post("/threads/{tid}/move")
async def node_move(
    name: str, tid: int, body: AssignIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread move: the app's move for messages already in a thread (or the Inbox), each
    with its reply chain. Unknown ids, notices and messages already there are skipped."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    moved: list[Message] = []
    skipped = []
    for mid in body.ids:
        m = s.get(Message, mid)
        if m and m.host_id == h.id and m.kind != NOTICE and m.thread_id != t.id:
            moved += move_message(s, m, t.id)
        elif not (m and m in moved):
            skipped.append(mid)
    s.commit()
    for m in moved:
        publish_msg(request, m, h)
    publish_threads(request, s, h)
    return {"moved": [m.id for m in moved], "skipped": skipped}


@router.post("/threads/{tid}/merge")
async def node_merge(
    name: str, tid: int, body: MergeIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread merge: every message of the thread moves to thread `into`; the thread goes."""
    h = node_host(s, name)
    return merge_thread(request, s, h, own_thread(s, h, tid), body.into)


@router.put("/threads/{tid}")
async def node_rename(
    name: str, tid: int, body: ThreadIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread rename: the app's rename (same id, messages and pins; 409 on a taken title),
    except for a scheduled job's fixed thread."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    if re.sub(r"[^0-9a-z]", "", t.title.casefold()) in JOB_THREADS:
        raise HTTPException(409, f"{t.title} is a scheduled job's thread, it keeps its title")
    return await rename_thread(tid, body, request, s)


@router.put("/threads/{tid}/note")
async def node_note(name: str, tid: int, body: NoteIn, s: Session = Depends(get_db)):
    """hub-thread note: replace the thread's note ("" clears it)."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    t.note = body.note.strip()
    s.commit()
    return {"id": t.id, "title": t.title, "note": t.note}


@router.put("/threads/{tid}/summary")
async def node_summary(
    name: str, tid: int, body: SummaryIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread summary: replace the thread's summary ("" clears it); every device gets it
    with the thread list."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    t.summary = " ".join(body.summary.split())
    t.summary_at = now() if t.summary else None
    s.commit()
    publish_threads(request, s, h)
    return summary_json(t)


@router.post("/threads/{tid}/archive")
async def node_archive(
    name: str, tid: int, body: ArchiveIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread archive / unarchive: hide the thread's messages before w<before> (0: all)
    from its view, or show the archived ones again (`restore`)."""
    h = node_host(s, name)
    return archive_messages(request, s, h, own_thread(s, h, tid), body.before, body.restore)


@router.put("/threads/{tid}/pin")
async def node_pin(
    name: str, tid: int, body: PinIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread pin of older nodes (one pin per thread): sets pin 1, "" removes every pin."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    return set_first_pin(request, s, h, t, body.text, body.message_id, "assistant")


@router.get("/threads/{tid}/pins")
async def node_pins(name: str, tid: int, s: Session = Depends(get_db)):
    """hub-thread pin t<id>: the thread's pins, in order."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    s.commit()
    return [pin_json(p) for p in thread_pins(s, t)]


@router.post("/threads/{tid}/pins")
async def node_pin_add(
    name: str, tid: int, body: PinAddIn, request: Request, s: Session = Depends(get_db)
):
    """hub-thread pin: the assistant adds a pin (a text, or a message of the thread); the user
    sees it at the top of the thread."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    return add_pin(request, s, h, t, body.text, body.title, body.message_id, "assistant")


@router.put("/threads/{tid}/pins")
async def node_pin_order(
    name: str, tid: int, body: PinOrderIn, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    return order_pins(request, s, h, own_thread(s, h, tid), body.ids)


@router.delete("/threads/{tid}/pins")
async def node_pin_clear(name: str, tid: int, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    return clear_pins(request, s, h, own_thread(s, h, tid))


@router.put("/threads/{tid}/pins/{pid}")
async def node_pin_edit(
    name: str, tid: int, pid: int, body: PinEditIn, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    return edit_pin(request, s, h, t, pid, body.text, body.title, "assistant")


@router.delete("/threads/{tid}/pins/{pid}")
async def node_pin_delete(
    name: str, tid: int, pid: int, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    return delete_pin(request, s, h, own_thread(s, h, tid), pid)


@router.post("/threads/{tid}/checklist")
async def node_check_add(
    name: str, tid: int, body: CheckAddIn, request: Request, s: Session = Depends(get_db)
):
    """hub-checklist add: the assistant adds remaining work to the thread's checklist (an open
    item with the same text is kept once)."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    return add_checks(request, s, h, t, body.texts, body.message_id, "assistant", body.kind)


@router.put("/threads/{tid}/checklist/{cid}")
async def node_check_edit(
    name: str, tid: int, cid: int, body: CheckEditIn, request: Request, s: Session = Depends(get_db)
):
    """hub-checklist done|undo|dismiss|restore|edit: a new status or text for an item."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    return edit_checks(
        request, s, h, t, [cid], body.text, body.new_status(), body.blocked, body.kind
    )


@router.delete("/threads/{tid}/checklist")
async def node_check_clear(
    name: str,
    tid: int,
    request: Request,
    status: Literal["dismissed"] = Query(),
    s: Session = Depends(get_db),
):
    """hub-checklist clear-dismissed: every dismissed item of the thread goes."""
    h = node_host(s, name)
    return clear_checks(request, s, h, own_thread(s, h, tid), status)


@router.delete("/threads/{tid}/checklist/{cid}")
async def node_check_delete(
    name: str, tid: int, cid: int, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    return delete_checks(request, s, h, own_thread(s, h, tid), [cid])


@router.get("/threads/{tid}/context")
async def node_context(
    name: str, tid: int, before: int = 0, limit: int = 6, s: Session = Depends(get_db)
):
    """The thread's pins, note and its latest `limit` messages before message `before` (0: up
    to the newest), oldest first, as short plain text. The node puts them in front of a
    message when the assistant comes back to the thread (2026-10-30)."""
    h = node_host(s, name)
    t = own_thread(s, h, tid)
    s.commit()
    q = select(Message).where(Message.thread_id == t.id, Message.archived_at.is_(None))
    if before:
        q = q.where(Message.id < before)
    rows = list(s.scalars(q.order_by(Message.id.desc()).limit(max(0, min(limit, 50)))))
    pins = [
        {"title": p.title, "text": plain(render(p.text)).strip(), "by": p.by}
        for p in thread_pins(s, t)
    ]
    items = thread_checklist(s, t)
    return {
        "id": t.id,
        "title": t.title,
        "note": t.note,
        "summary": t.summary,
        "summary_at": iso(t.summary_at),
        "pins": pins,
        # the open checklist items and the ones in progress (Work on this), oldest first, each
        # `c<id> text` so the assistant can tick it (also on older nodes)
        # (a flagged one ends with its reason: `(waiting: ...)`)
        "checklist": [
            f"c{c.id} {c.text}" + (f" (waiting: {c.blocked})" if c.blocked else "")
            for c in items
            if c.status == "open"
        ],
        "working": [f"c{c.id} {c.text}" for c in items if c.status == "working"],
        # older nodes read one pin
        "pin": "\n".join(p["text"] for p in pins),
        "pin_by": pins[0]["by"] if pins else "",
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "kind": m.kind,
                "peer": m.peer,
                "created_at": iso(m.created_at),
                "text": clip(" ".join((plain(m.html) or m.text).split()), CONTEXT_TEXT),
            }
            for m in reversed(rows)
        ],
    }


@router.get("/threads/unsorted")
async def unsorted(name: str, after: int = 0, limit: int = 200, s: Session = Depends(get_db)):
    """The messages in the Inbox (or in no thread), oldest first, as plain text (the
    background sort reads these)."""
    h = node_host(s, name)
    s.commit()
    box = title_taken(s, h, INBOX)
    tray = Message.thread_id.is_(None)
    if box:
        tray = or_(tray, Message.thread_id == box.id)
    q = select(Message).where(
        Message.host_id == h.id, tray, Message.kind != NOTICE, Message.id > after
    )
    rows = s.scalars(q.order_by(Message.id).limit(max(1, min(limit, 500))))
    return [
        {
            "id": m.id,
            "direction": m.direction,
            "kind": m.kind,
            "reply_to": m.reply_to,
            "peer": m.peer,
            "created_at": iso(m.created_at),
            "text": " ".join((plain(m.html) or m.text).split())[:300],
        }
        for m in rows
    ]


@router.post("/messages/{mid}/transcript")
async def transcript(
    name: str, mid: int, body: TranscriptIn, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    m = own_message(s, h, mid)
    m.text = body.text
    m.html = render(body.text)
    s.commit()
    publish_msg(request, m, h)
    return msg_json(m, h.name)


@router.post("/messages/{mid}/audio")
async def audio(
    name: str,
    mid: int,
    request: Request,
    file: UploadFile = File(...),
    s: Session = Depends(get_db),
):
    h = node_host(s, name)
    m = own_message(s, h, mid)
    m.audio_url = save_media(request, file)
    s.commit()
    publish_msg(request, m, h)
    return msg_json(m, h.name)


@router.post("/messages/{mid}/files")
async def attach_file(
    name: str,
    mid: int,
    request: Request,
    file: UploadFile = File(...),
    s: Session = Depends(get_db),
):
    """hub-notify --file: one more file on the node's own message."""
    h = node_host(s, name)
    m = own_message(s, h, mid)
    if len(m.files or []) >= MAX_FILES:
        raise HTTPException(400, f"at most {MAX_FILES} files per message")
    m.files = [*(m.files or []), save_file(request, file, read_file(file))]
    s.commit()
    publish_msg(request, m, h)
    return msg_json(m, h.name)


@router.post("/messages/{mid}/speak")
async def speak(name: str, mid: int, request: Request, s: Session = Depends(get_db)):
    """hub-notify --voice: attach Gemini speech of the node's own message. On an error (no
    key: 409) the node falls back to its own TTS_CMD."""
    h = node_host(s, name)
    m = own_message(s, h, mid)
    s.commit()
    try:
        path = await request.app.state.speech.audio(m.id, m.html or m.text, get_voice(s))
    except TTSError as e:
        raise HTTPException(e.status, e.detail) from None
    media: Path = request.app.state.media_dir
    target = f"{uuid.uuid4().hex}.wav"
    await asyncio.to_thread(shutil.copyfile, path, media / target)
    m.audio_url = f"/media/{target}"
    s.commit()
    publish_msg(request, m, h)
    return msg_json(m, h.name)


@router.post("/react")
async def react(name: str, body: ReactIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    m = own_message(s, h, body.id)
    if body.emoji not in (m.reactions or []):
        m.reactions = [*(m.reactions or []), body.emoji]
    s.commit()
    publish_msg(request, m, h)
    return msg_json(m, h.name)


@router.put("/status")
async def status(name: str, body: StatusIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    h.status_html = render(body.html)
    # every hub-status replaces the whole card: HTML only clears the structured items
    # an item resent with the same text keeps its answer: a tap or reply the assistant has not
    # handled yet must not unlock it again (that delivered one button twice)
    done = {w["text"]: w for w in h.status_waiting or [] if w.get("answer") or w.get("reply")}
    # a dismissed item stays dismissed while the assistant keeps resending it (by ref, else text)
    gone = {item_key(w) for w in h.status_waiting or [] if w.get("dismissed")}
    h.status_waiting = [
        {
            "text": (text := w.text.strip()),
            "buttons": w.buttons,
            "due": " ".join((w.due or "").split()) or None,
            "context": " ".join((w.context or "").split()) or None,
            "answer": done.get(text, {}).get("answer"),
            "reply": done.get(text, {}).get("reply"),
            "ref": (ref := " ".join((w.ref or "").split()) or None),
            "dismissed": item_key({"text": text, "ref": ref}) in gone,
        }
        for w in body.waiting or []
    ] or None
    h.status_at = now()
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}


@router.put("/info")
async def info(name: str, body: InfoIn, request: Request, s: Session = Depends(get_db)):
    """Settings snapshot, partial: only the sections the node collected, each stamped now."""
    h = node_host(s, name)
    stored = dict(h.info or {})
    parts = {}
    for part, data in body.parts.items():
        clean, local = clean_part(part, data)
        stored[part] = {**clean, "at": iso(now())}
        parts[part] = stored[part]
        if part == "rules":
            request.app.state.local_rules.put(h.name, local)
            parts[part] = with_local(stored[part], local)
        elif part == "knowledge":
            request.app.state.knowledge.put(h.name, local)
            parts[part] = with_knowledge(stored[part], local)
    h.info = stored
    s.commit()
    request.app.state.broker.publish("host_info", {"host": h.name, "parts": parts, "req": body.req})
    if "connectors" in parts:  # the top bar's connector warning
        publish_host(request, s, h)
    return {"ok": True}


@router.get("/knowledge/{req}")
async def knowledge_change(name: str, req: str, request: Request):
    """A Settings-tab change for this node, once (it was only ever in memory)."""
    item = request.app.state.knowledge_changes.get(req)
    if not item or item["host"] != name:
        raise HTTPException(404, "change expired or unknown")
    request.app.state.knowledge_changes.pop(req)
    return item["change"]


@router.get("/peers")
async def peers(name: str, request: Request, s: Session = Depends(get_db)):
    """Hosts this node can reach under the peer policy: send, receive or both."""
    h = node_host(s, name)
    s.commit()
    policy = get_policy(s)
    out = []
    for o in s.scalars(select(Host).where(Host.id != h.id).order_by(Host.name)):
        send, receive = allowed(policy, h.name, o.name), allowed(policy, o.name, h.name)
        if send or receive:
            j = host_json(s, request.app.state.broker, o)
            out.append(
                {
                    "name": o.name,
                    "display_name": o.display_name,
                    "online": j["online"],
                    "description": j["description"],
                    "send": send,
                    "receive": receive,
                }
            )
    return out


@router.put("/commands")
async def commands(name: str, body: Commands, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    h.commands = [c.model_dump() for c in body.commands]
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}


CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")


def peer_line(sender: str, pid: int, text: str, reply_to: int | None) -> str:
    """`[peer <from>] [#p<id>] [reply to #p<orig>] <text>` on one line, control chars dropped."""
    lines = (CONTROL.sub("", ln.replace("\t", " ")).strip() for ln in text.splitlines())
    body = " ↵ ".join(ln for ln in lines if ln)
    reply = f"[reply to #p{reply_to}] " if reply_to else ""
    return f"[peer {sender}] [#p{pid}] {reply}{body}"


@router.post("/peer")
async def peer(name: str, body: PeerIn, request: Request, s: Session = Depends(get_db)):
    """One assistant messages another. The sender is the node in the URL (the same identity
    every node call uses), never the user: no Tailscale login is recorded and the message is
    stored as kind "peer". The target gets it in its chat and its tmux; the sender's chat gets a
    mirror. No push, no unread count. A reply lands in the thread of the message it answers, on
    each side."""
    sender = node_host(s, name)
    target = s.scalar(select(Host).where(Host.name == body.to))
    if not target:
        raise HTTPException(404, f"unknown host {body.to}")
    if target.id == sender.id:
        raise HTTPException(400, "cannot message yourself")
    if not allowed(get_policy(s), sender.name, target.name):
        raise HTTPException(403, blocked_detail(sender.name, target.name))
    orig = quoted = None
    if body.reply_to:
        orig = s.get(Message, body.reply_to)
        # only a peer message that this sender received from that target can be answered
        ok = (
            orig
            and orig.kind == "peer"
            and orig.host_id == sender.id
            and orig.direction == "in"
            and orig.peer == target.name
        )
        if not ok:
            raise HTTPException(400, f"#p{body.reply_to} is not a message from {target.name}")
        quoted = s.scalar(
            select(Message).where(Message.host_id == target.id, Message.peer_ref == orig.peer_ref)
        )
    text = body.text.strip()
    m = Message(
        host_id=target.id,
        direction="in",
        kind="peer",
        text=text,
        html=render(text),
        peer=sender.name,
        reply_to=quoted.id if quoted else None,
        reactions=[],
        created_at=now(),
        thread_id=(quoted and quoted.thread_id) or inbox(request, s, target).id,
    )
    s.add(m)
    s.flush()
    m.peer_ref = m.id
    mirror = Message(
        host_id=sender.id,
        direction="out",
        kind="peer",
        text=text,
        html=render(text),
        peer=target.name,
        peer_ref=m.id,
        reply_to=orig.id if orig else None,
        reactions=[],
        created_at=now(),
        thread_id=(orig and orig.thread_id) or inbox(request, s, sender).id,
    )
    s.add(mirror)
    s.commit()
    publish_msg(request, m, target)
    publish_msg(request, mirror, sender)
    line = peer_line(sender.name, m.id, text, orig.peer_ref if orig else None)
    # kind "peer" + the full line as text: old nodes inject "[web] [#w<id>] <line>", new ones <line>
    enqueue(
        request,
        s,
        target,
        {"cmd": "deliver", "id": m.id, "kind": "peer", "text": line, "line": line},
    )
    return {"id": m.id, "mirror_id": mirror.id}
