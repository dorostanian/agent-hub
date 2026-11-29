"""Web Push: VAPID keys, per-device/per-host rules, delivery with expired-subscription cleanup."""

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from datetime import time as dtime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid01, b64urlencode
from pywebpush import WebPushException, webpush
from sqlalchemy import func, select

from .models import Host, Message, PushSub, Thread

log = logging.getLogger("agent-hub.push")
EVENTS = ("message", "question", "agent", "alert")
DEFAULTS = {
    "enabled": True,
    "events": list(EVENTS),
    "muted_until": None,
    "quiet_start": None,
    "quiet_end": None,
}
PRESENCE_TTL = 45  # seconds a presence report stays valid (the UI reports every 30 s)
IN_APP_EVENTS = ("message", "question")  # shown in the open app instead of an OS push


def load_vapid(data_dir: Path) -> tuple[str, str]:
    """Return (private key pem path, public application server key). Generated on first start."""
    pem = data_dir / "vapid_private.pem"
    if not pem.exists():
        v = Vapid01()
        v.generate_keys()
        v.save_key(str(pem))
        pem.chmod(0o600)
    v = Vapid01.from_file(str(pem))
    raw = v.public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return str(pem), b64urlencode(raw)


def host_settings(sub: PushSub, host: str) -> dict:
    return {**DEFAULTS, **((sub.settings or {}).get(host) or {})}


def in_quiet(local: dtime, start: str | None, end: str | None) -> bool:
    if not start or not end or start == end:
        return False
    s, e = dtime.fromisoformat(start), dtime.fromisoformat(end)
    return s <= local < e if s < e else local >= s or local < e


def should_push(settings: dict, event: str, now: datetime, tz: str = "UTC") -> bool:
    """`now` is timezone-aware UTC."""
    s = {**DEFAULTS, **settings}
    if not s["enabled"] or event not in s["events"]:
        return False
    if s["muted_until"] and now < datetime.fromisoformat(s["muted_until"].replace("Z", "+00:00")):
        return False
    try:
        zone = ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        zone = ZoneInfo("UTC")
    return not in_quiet(now.astimezone(zone).time(), s["quiet_start"], s["quiet_end"])


def vapid_subject(value: str) -> str:
    """pywebpush rejects an https subject with a port or path, so keep only scheme + host."""
    if value.startswith("https://"):
        return "https://" + urlsplit(value).hostname
    return value or "mailto:agent-hub@example.com"


class Pusher:
    def __init__(self, app, data_dir: Path):
        self.app = app
        self.private_key, self.public_key = load_vapid(data_dir)
        self.claims = {"sub": vapid_subject(os.getenv("VAPID_SUBJECT", ""))}
        self.presence: dict[str, tuple[str | None, bool, float]] = {}
        self.tasks: set[asyncio.Task] = set()

    def suppressed(self, device_id: str, host: str, event: str) -> bool:
        """Skip the OS push while this device has the app visible: messages show in-app
        (toast for other hosts, the chat itself for the open one); other events only when
        that host is the one open."""
        if not self.visible(device_id):
            return False
        where = self.presence[device_id][0]
        return event in IN_APP_EVENTS or where == host

    def visible(self, device_id: str) -> bool:
        _, visible, at = self.presence.get(device_id, (None, False, 0.0))
        return visible and time.monotonic() - at < PRESENCE_TTL

    def send_one(self, sub: PushSub, payload: dict) -> bool:
        """Blocking send. Returns False when the subscription is gone (404/410)."""
        info = {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}
        try:
            webpush(
                info,
                json.dumps(payload),
                vapid_private_key=self.private_key,
                vapid_claims=dict(self.claims),
                ttl=3600,
                timeout=10,
            )
        except WebPushException as e:
            status = getattr(e.response, "status_code", None)
            if status in (404, 410):
                return False
            log.warning("push failed (%s): %s", status, e)
        return True

    def send_test(self, sub: PushSub, payload: dict) -> tuple[int | None, str]:
        """Blocking send that reports the push service's HTTP status and error text."""
        info = {"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}}
        try:
            r = webpush(
                info,
                json.dumps(payload),
                vapid_private_key=self.private_key,
                vapid_claims=dict(self.claims),
                ttl=600,
                timeout=10,
            )
            return getattr(r, "status_code", None), ""
        except WebPushException as e:
            resp = e.response
            text = (getattr(resp, "text", "") or str(e)).strip()
            return getattr(resp, "status_code", None), text[:300]

    def deliver(self, subs: list[PushSub], payload: dict) -> int:
        """Send to each subscription, delete expired ones. Returns how many were sent."""
        gone = [s.id for s in subs if not self.send_one(s, payload)]
        if gone:
            with self.app.state.Session() as s:
                for sid in gone:
                    if row := s.get(PushSub, sid):
                        s.delete(row)
                s.commit()
        return len(subs) - len(gone)

    def targets(self, host: str, event: str, message_id: int | None = None) -> list[PushSub]:
        now = datetime.now().astimezone()
        with self.app.state.Session() as s:
            if s.scalar(select(Host.muted).where(Host.name == host)):
                return []  # muted on every device
            if message_id and s.scalar(
                select(Thread.muted)
                .join(Message, Message.thread_id == Thread.id)
                .where(Message.id == message_id)
            ):
                return []  # the message's thread is muted on every device
            subs = list(s.scalars(select(PushSub)))
        return [
            sub
            for sub in subs
            if not self.suppressed(sub.device_id, host, event)
            and should_push(host_settings(sub, host), event, now, sub.tz)
        ]

    def badge(self) -> int:
        with self.app.state.Session() as s:
            total = 0
            for h in s.scalars(select(Host)):
                total += (
                    s.scalar(
                        select(func.count(Message.id)).where(
                            Message.host_id == h.id,
                            Message.direction == "out",
                            Message.kind != "peer",
                            Message.id > h.last_read_id,
                        )
                    )
                    or 0
                )
            return total

    def notify_all(self, title: str, body: str, tag: str):
        """Every subscribed device without the app open (device approval alerts)."""
        with self.app.state.Session() as s:
            subs = [p for p in s.scalars(select(PushSub)) if not self.visible(p.device_id)]
        if not subs:
            return None
        payload = {"title": title, "body": body, "event": "device", "url": "/", "tag": tag}
        return self.spawn(subs, payload)

    def notify(self, host: str, event: str, title: str, body: str, message_id: int | None = None):
        """Fire and forget: pick targets now, send in a worker thread."""
        subs = self.targets(host, event, message_id)
        if not subs:
            return None
        url = f"/?host={host}" + (f"#m{message_id}" if message_id else "")
        payload = {
            "title": title,
            "body": body[:180],
            "host": host,
            "event": event,
            "message_id": message_id,
            "url": url,
            "tag": f"{host}:{event}:{message_id or ''}",
            "badge": self.badge(),
        }
        return self.spawn(subs, payload)

    def spawn(self, subs: list[PushSub], payload: dict):
        task = asyncio.get_running_loop().create_task(
            asyncio.to_thread(self.deliver, subs, payload)
        )
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task
