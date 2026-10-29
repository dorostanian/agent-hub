"""Node-facing API: nodes register, stream their command queue, push state and messages."""

import asyncio
import re

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import get_db, get_host, msg_json, now, publish_host, publish_msg, sse
from .models import Delivery, Message
from .render import plain, render
from .routes_ui import save_media
from .schemas import AckIn, Commands, NotifyIn, ReactIn, RegisterIn, StateIn, StatusIn, TranscriptIn

router = APIRouter(prefix="/api/nodes/{name}")
NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def node_host(s: Session, name: str):
    if not NAME.match(name):
        raise HTTPException(400, "invalid node name")
    h = get_host(s, name, create=True)
    h.last_seen = now()
    return h


def own_message(s: Session, h, mid: int) -> Message:
    m = s.get(Message, mid)
    if not m or m.host_id != h.id:
        raise HTTPException(404, "message not found")
    return m


@router.post("/register")
async def register(name: str, body: RegisterIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    if body.commands is not None:
        h.commands = [c.model_dump() for c in body.commands]
    s.commit()
    publish_host(request, s, h)
    return {"prefs": h.prefs or {}}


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
                publish_host(request, s, get_host(s, name))

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/ack")
async def ack(name: str, body: AckIn, s: Session = Depends(get_db)):
    h = node_host(s, name)
    for d in s.scalars(select(Delivery).where(Delivery.host_id == h.id, Delivery.id.in_(body.ids))):
        d.acked_at = now()
    s.commit()
    return {"ok": True}


@router.post("/heartbeat")
async def heartbeat(name: str, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    s.commit()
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
                f"{h.name}: assistant not found",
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
                    h.name, "agent", f"{h.name}: agent finished", a.get("description") or a["id"]
                )
        h.agents = body.agents
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}


@router.post("/messages")
async def notify(name: str, body: NotifyIn, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    if body.reply_to:
        own_message(s, h, body.reply_to)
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
        reactions=[],
        created_at=now(),
    )
    s.add(m)
    s.commit()
    publish_msg(request, m, h)
    publish_host(request, s, h)
    question = bool(m.buttons or m.form or m.select)
    body_text = " ".join(plain(m.html).split()) or "New message"
    request.app.state.pusher.notify(
        h.name,
        "question" if question else "message",
        f"{h.name}: waiting on you" if question else h.name,
        body_text,
        m.id,
    )
    return msg_json(m, h.name)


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
    h.status_at = now()
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}


@router.put("/commands")
async def commands(name: str, body: Commands, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    h.commands = [c.model_dump() for c in body.commands]
    s.commit()
    publish_host(request, s, h)
    return {"ok": True}
