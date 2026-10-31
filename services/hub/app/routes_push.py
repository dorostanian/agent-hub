"""Web Push subscription, per-host settings, host mutes, test sends, and presence reports."""

import asyncio
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import get_db, iso, now, publish_host
from .models import Host, PushSub
from .push import DEFAULTS, host_settings

router = APIRouter(prefix="/api/push")


class Keys(BaseModel):
    p256dh: str
    auth: str


class Subscription(BaseModel):
    endpoint: str
    keys: Keys


class SubscribeIn(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    subscription: Subscription
    tz: str = "UTC"
    label: str = ""


class DeviceIn(BaseModel):
    device_id: str


class HostSettings(BaseModel):
    enabled: bool = True
    events: list[Literal["message", "question", "agent", "alert"]] = list(DEFAULTS["events"])
    muted_until: str | None = None
    quiet_start: str | None = Field(None, pattern=r"^\d{2}:\d{2}$")
    quiet_end: str | None = Field(None, pattern=r"^\d{2}:\d{2}$")


class SettingsIn(BaseModel):
    device_id: str
    host: str
    settings: HostSettings


class MuteIn(BaseModel):
    device_id: str | None = Field(None, max_length=64)  # ignored: mutes apply to every device
    host: str = Field(min_length=1, max_length=100)
    muted: bool


class PresenceIn(BaseModel):
    device_id: str
    host: str | None = None
    visible: bool | None = None  # app visible on this device; defaults to "host is set"


def device(s: Session, device_id: str) -> PushSub:
    sub = s.scalar(select(PushSub).where(PushSub.device_id == device_id))
    if not sub:
        raise HTTPException(404, "device not subscribed")
    return sub


@router.get("/key")
async def key(request: Request):
    return {"public_key": request.app.state.pusher.public_key}


@router.post("/subscribe")
async def subscribe(body: SubscribeIn, s: Session = Depends(get_db)):
    sub = s.scalar(select(PushSub).where(PushSub.device_id == body.device_id))
    if not sub:
        sub = PushSub(device_id=body.device_id, settings={}, created_at=now())
        s.add(sub)
    sub.endpoint = body.subscription.endpoint
    sub.p256dh = body.subscription.keys.p256dh
    sub.auth = body.subscription.keys.auth
    sub.tz, sub.label = body.tz, body.label
    s.commit()
    return {"ok": True}


@router.post("/unsubscribe")
async def unsubscribe(body: DeviceIn, s: Session = Depends(get_db)):
    sub = s.scalar(select(PushSub).where(PushSub.device_id == body.device_id))
    if sub:
        s.delete(sub)
        s.commit()
    return {"ok": True}


@router.get("/settings")
async def get_settings(device_id: str, host: str, s: Session = Depends(get_db)):
    sub = s.scalar(select(PushSub).where(PushSub.device_id == device_id))
    return {"subscribed": bool(sub), "settings": host_settings(sub, host) if sub else DEFAULTS}


@router.put("/settings")
async def put_settings(body: SettingsIn, s: Session = Depends(get_db)):
    sub = device(s, body.device_id)
    sub.settings = {**(sub.settings or {}), body.host: body.settings.model_dump()}
    s.commit()
    return host_settings(sub, body.host)


def muted_hosts(s: Session) -> list[str]:
    return sorted(s.scalars(select(Host.name).where(Host.muted.is_(True))))


@router.get("/mutes")
async def get_mutes(s: Session = Depends(get_db)):
    """Muted hosts. A mute applies to every device: no push, toast or sound anywhere."""
    return muted_hosts(s)


@router.put("/mutes")
async def put_mute(body: MuteIn, request: Request, s: Session = Depends(get_db)):
    h = s.scalar(select(Host).where(Host.name == body.host))
    if not h:
        raise HTTPException(404, f"unknown host {body.host}")
    h.muted = body.muted
    s.commit()
    hosts = muted_hosts(s)
    request.app.state.broker.publish("mutes", {"hosts": hosts})
    publish_host(request, s, h)
    return hosts


@router.post("/test")
async def test(body: DeviceIn, request: Request, s: Session = Depends(get_db)):
    sub = device(s, body.device_id)
    payload = {
        "title": "Agent Hub",
        "body": "Test notification. Push works on this device.",
        "url": "/",
        "tag": "test",
        "event": "test",
    }
    status, error = await asyncio.to_thread(request.app.state.pusher.send_test, sub, payload)
    if status in (404, 410):
        s.delete(sub)
        s.commit()
        raise HTTPException(410, f"push service {status}: subscription expired, enable again")
    if error:
        raise HTTPException(502, f"push service {status}: {error}")
    return {"ok": True, "status": status}


@router.get("/devices")
async def devices(s: Session = Depends(get_db)):
    """Registered devices: label (user agent), push service host and creation date."""
    rows = s.scalars(select(PushSub).order_by(PushSub.created_at))
    return [
        {
            "device_id": p.device_id,
            "label": p.label,
            "service": urlsplit(p.endpoint).hostname,
            "created_at": iso(p.created_at),
        }
        for p in rows
    ]


@router.post("/presence")
async def presence(body: PresenceIn, request: Request):
    visible = body.visible if body.visible is not None else body.host is not None
    request.app.state.pusher.presence[body.device_id] = (body.host, visible, time.monotonic())
    return {"ok": True}


@router.post("/seen")
async def seen(body: dict):
    """A device's service worker got a push.

    The access log line tells delivery from display problems.
    """
    return {"ok": True}
