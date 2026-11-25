"""The user's message never waits unseen behind a busy main session: a receipt when it arrives
while the session is busy, and a watchdog that ends the turn when nobody picked it up."""

import html
import re
from datetime import timedelta

from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import NOTICE, ONLINE_WINDOW, iso, msg_json, now
from .models import Delivery, Host, Message
from .render import render

# what the user typed or recorded (taps and answers are not watched)
TYPED = ("text", "voice", "photo", "file")
# main session states that queue a message instead of reading it
QUEUING = ("busy", "compacting")
RECEIPT = "📥 Received, queued: the assistant is busy and takes this next"
PICKUP_WAIT = timedelta(seconds=60)
# older messages are left alone (a hub restart must not interrupt for old ones)
PICKUP_WINDOW = timedelta(minutes=15)
STUCK = "⏱ Not picked up in 60 s: the assistant's turn was ended so it takes this now"
# the node drops an unstick that waited longer than this (it came back late)
UNSTICK_TTL = 60
PROGRESS_MAX = 300
TITLE_MAX = 40  # a worker's derived name: at most this many characters
TITLE_WORDS = 6  # and words
BOLD = re.compile(r"<b>(.*?)</b>", re.S)
TAG = re.compile(r"<[^>]*>")
REF = re.compile(r"\[[^\]]*\]|\bw\d+\b")  # [tags] and w<request> ids
CLAUSE = re.compile(r"[.!?;:](?:\s|$)|\n")
ID_NAME = re.compile(r"(?:worker|agent|subagent)?\s*w?\d*", re.I)  # `worker w123`: no name


def notice(s: Session, h: Host, to: Message, text: str) -> Message:
    """A small hub line under the message `to`, in its thread (never delivered or sorted)."""
    n = Message(
        host_id=h.id,
        direction="out",
        kind=NOTICE,
        text=text,
        html=render(text),
        reply_to=to.id,
        reactions=[],
        created_at=now(),
        thread_id=to.thread_id,
    )
    s.add(n)
    s.flush()
    return n


def receipt(app: FastAPI, s: Session, h: Host, m: Message) -> Message | None:
    """The user's own message arrived while the main session is busy: say it is queued."""
    if m.kind not in TYPED or h.master_state not in QUEUING:
        return None
    n = notice(s, h, m, RECEIPT)
    s.commit()
    app.state.broker.publish("message", msg_json(n, h.name))
    return n


def title(text: str) -> str | None:
    """A short readable name from a message: its bold title, else its first clause, without
    tags, [tags], w<id> refs, leading emoji and trailing punctuation, cut at a word."""
    b = BOLD.search(text)
    t = re.sub(r"<br\s*/?>", "\n", b.group(1) if b else text)
    t = REF.sub(" ", html.unescape(TAG.sub(" ", t)))
    t = CLAUSE.split(t.strip(" \t"), maxsplit=1)[0]
    words = re.sub(r"^[^\w#]+", "", " ".join(t.split())).split()[:TITLE_WORDS]
    while words and len(" ".join(words)) > TITLE_MAX:
        words = words[:-1] if len(words) > 1 else [words[0][:TITLE_MAX]]
    t = " ".join(words).rstrip(" ,.;:!?-")
    return t if re.search(r"[^\W\d_]", t) else None


def worker_name(s: Session, m: Message) -> str | None:
    """A name for a progress line sent without one (e.g. from a worker's script): the named
    worker that last reported under its request, else the title of the first reply to the
    request (the main session's "on it" message), else of the request itself."""
    reply = s.scalars(
        select(Message.text)
        .where(Message.reply_to == m.id, Message.direction == "out", Message.kind != NOTICE)
        .order_by(Message.id)
        .limit(1)
    ).first()
    guesses = {(reply and title(reply)) or None, title(m.text or "")}
    named = s.scalars(
        select(Message.worker)
        .where(Message.reply_to == m.id, Message.kind == NOTICE, Message.worker.is_not(None))
        .order_by(Message.id.desc())
    )
    for w in named:
        if w not in guesses:
            return w
    return (reply and title(reply)) or title(m.text or "")


def progress(
    app: FastAPI, s: Session, h: Host, m: Message, text: str, name: str | None = None
) -> Message:
    """hub-progress: a worker's progress line under the request, without the main session.
    `name`: the worker (its subagent description), shown as a chip that jumps to the request."""
    line = " ".join(text.split())[:PROGRESS_MAX]
    n = notice(s, h, m, f"⏳ {html.escape(line)}")
    name = " ".join((name or "").split())[:100]
    n.worker = (None if ID_NAME.fullmatch(name) else name) or worker_name(s, m)
    s.commit()
    app.state.broker.publish("message", msg_json(n, h.name))
    return n


def is_progress(m: Message) -> bool:
    """A worker's progress line (the only rows the user can delete one by one)."""
    return m.kind == NOTICE and (m.text or "").startswith("⏳")


def progress_worker(m: Message) -> str:
    """The worker a progress row shows under, as the UI names it: its description, else
    `worker w<request>`."""
    return (m.worker or "").strip() or (f"worker w{m.reply_to}" if m.reply_to else "worker")


def picked_up(s: Session, m: Message) -> bool:
    """A reaction, a reply, a worker's progress line, or the watchdog already acted: anything
    under it but the receipt."""
    if m.reactions:
        return True
    q = select(Message).where(
        Message.host_id == m.host_id, Message.reply_to == m.id, Message.direction == "out"
    )
    return any(r.text != RECEIPT for r in s.scalars(q))


def online(app: FastAPI, h: Host) -> bool:
    return app.state.broker.connected.get(h.name, 0) > 0 or bool(
        h.last_seen and now() - h.last_seen < ONLINE_WINDOW
    )


def check(app: FastAPI, s: Session) -> list[int]:
    """Messages typed into a busy session 60+ s ago that nobody picked up: a notice under
    each and one `unstick` per host (the node ends the turn so they are read). Returns ids."""
    t = now()
    stuck = []
    for h in s.scalars(select(Host).where(Host.master_state == "busy")):
        if not online(app, h):
            continue
        q = select(Message).where(
            Message.host_id == h.id,
            Message.direction == "in",
            Message.kind.in_(TYPED),
            Message.created_at > t - PICKUP_WINDOW,
            Message.seen_at.is_not(None),
            Message.seen_at < t - PICKUP_WAIT,
        )
        waiting = [m for m in s.scalars(q.order_by(Message.id)) if not picked_up(s, m)]
        if not waiting:
            continue
        notes = [notice(s, h, m, STUCK) for m in waiting]
        ids = [m.id for m in waiting]
        payload = {"cmd": "unstick", "ids": ids, "ttl": UNSTICK_TTL, "at": iso(t)}
        s.add(Delivery(host_id=h.id, payload=payload, created_at=t))
        s.commit()
        for n in notes:
            app.state.broker.publish("message", msg_json(n, h.name))
        app.state.broker.wake(h.name)
        stuck += ids
    return stuck
