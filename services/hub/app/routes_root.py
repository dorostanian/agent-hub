"""Root helper approvals. The assistant asks to run one of its host's allowlisted root commands
(node route); every unlocked device shows the request; Approve needs the PIN. The hub then signs
the exact request (host, action, argv, a nonce, 5 min expiry) with its Ed25519 key and queues it
to the node, which hands it to the root helper; the helper checks the signature against the
hub's public key it was installed with, so nothing the assistant can write makes it run."""

import base64
import json
import logging
import secrets
import time
from datetime import timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import clip, get_db, iso, now
from .models import Delivery, Host, RootRequest
from .routes_auth import PIN, verify, who
from .routes_node import node_host

log = logging.getLogger("agent-hub.root")
node_router = APIRouter(prefix="/api/nodes/{name}")
router = APIRouter(prefix="/api/root")
# a request waits this long for an answer; an approval is good for APPROVAL_TTL seconds
PENDING_TTL = timedelta(minutes=10)
APPROVAL_TTL = 300
PENDING_MAX = 3
OUTPUT_MAX = 8000


def load_key(data_dir: Path) -> Ed25519PrivateKey:
    """The hub's signing key, made on first start (owner-only file in the data dir)."""
    path = data_dir / "root_signing.pem"
    if not path.exists():
        pem = Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        path.write_bytes(pem)
        path.chmod(0o600)
    return serialization.load_pem_private_key(path.read_bytes(), None)


def public_key(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes_raw()).decode()


def sign(key: Ed25519PrivateKey, payload: dict) -> dict:
    data = json.dumps(payload, separators=(",", ":"))
    return {"data": data, "sig": base64.b64encode(key.sign(data.encode())).decode()}


class RootIn(BaseModel):
    action: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    label: str = Field(default="", max_length=200)
    argv: list[str] = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=500)
    reply_to: int | None = None


class ResultIn(BaseModel):
    exit: int | None = None
    output: str = ""
    error: str | None = Field(default=None, max_length=500)


class ApproveIn(BaseModel):
    pin: str = PIN


def request_json(r: RootRequest, host: str) -> dict:
    return {
        "id": r.id,
        "host": host,
        "action": r.action,
        "label": r.label,
        "argv": r.argv,
        "reason": r.reason,
        "status": r.status,
        "created_at": iso(r.created_at),
        "expires_at": iso(r.created_at + PENDING_TTL),
    }


def expire(app, s: Session) -> None:
    """Pending requests past PENDING_TTL: expired, and the node tells the assistant."""
    q = select(RootRequest, Host).join(Host, Host.id == RootRequest.host_id)
    q = q.where(RootRequest.status == "pending", RootRequest.created_at < now() - PENDING_TTL)
    rows = s.execute(q).all()
    for r, h in rows:
        r.status, r.decided_at = "expired", now()
        tell(app, s, h, r)
    if rows:
        s.commit()
        publish(app, s)


def pending(app, s: Session) -> list[dict]:
    expire(app, s)
    q = select(RootRequest, Host.name).join(Host, Host.id == RootRequest.host_id)
    rows = s.execute(q.where(RootRequest.status == "pending").order_by(RootRequest.id)).all()
    return [request_json(r, name) for r, name in rows]


def publish(app, s: Session) -> None:
    app.state.broker.publish("root_requests", {"requests": pending(app, s)})


def tell(app, s: Session, h: Host, r: RootRequest, token: dict | None = None) -> None:
    payload = {"cmd": "root", "id": r.id, "state": r.status, "action": r.action}
    if r.reply_to:
        payload["reply_to"] = r.reply_to
    if token:
        payload["token"] = token
    s.add(Delivery(host_id=h.id, payload=payload, created_at=now()))
    s.commit()
    app.state.broker.wake(h.name)


def open_request(s: Session, h: Host, rid: int) -> RootRequest:
    r = s.get(RootRequest, rid)
    if not r or r.host_id != h.id:
        raise HTTPException(404, "no such root request")
    return r


@node_router.post("/root")
async def ask(name: str, body: RootIn, request: Request, s: Session = Depends(get_db)):
    """The assistant asks (hub-root run): the node sends the action's label and argv from the
    helper's allowlist. What runs is checked by the helper again, against its own list."""
    if not body.argv[0].startswith("/"):
        raise HTTPException(422, "argv[0] must be an absolute path")
    h = node_host(s, name)
    app = request.app
    waiting = [r for r in pending(app, s) if r["host"] == h.name]
    if len(waiting) >= PENDING_MAX:
        raise HTTPException(429, f"{PENDING_MAX} root requests already wait for an answer")
    r = RootRequest(
        host_id=h.id,
        action=body.action,
        label=clip(body.label.strip() or body.action, 200),
        argv=body.argv,
        reason=body.reason.strip(),
        reply_to=body.reply_to,
        status="pending",
        created_at=now(),
    )
    s.add(r)
    s.commit()
    log.warning("root request r%d from %s: %s %s", r.id, h.name, r.action, r.argv)
    publish(app, s)
    app.state.pusher.notify_all(
        f"{h.name} asks to run as root",
        f"{r.label} · r{r.id}. Open Agent Hub to answer.",
        f"root:{r.id}",
    )
    return request_json(r, h.name)


@node_router.post("/root/{rid}/result")
async def result(
    name: str, rid: int, body: ResultIn, request: Request, s: Session = Depends(get_db)
):
    h = node_host(s, name)
    r = open_request(s, h, rid)
    if r.status != "approved":
        raise HTTPException(409, f"r{rid} is {r.status}")
    r.status = "done" if body.exit == 0 and not body.error else "failed"
    r.result = {"exit": body.exit, "output": body.output[-OUTPUT_MAX:], "error": body.error}
    s.commit()
    log.warning("root request r%d on %s: %s (exit %s)", rid, h.name, r.status, body.exit)
    return {"id": r.id, "status": r.status}


# the app (needs a session)


@router.get("/requests")
async def requests(request: Request, s: Session = Depends(get_db)):
    return pending(request.app, s)


@router.get("/key")
async def key(request: Request):
    """The public key the root helper is installed with (Settings, Devices)."""
    return {"key": public_key(request.app.state.root_key)}


def waiting_request(request: Request, s: Session, rid: int) -> tuple[RootRequest, Host]:
    expire(request.app, s)
    r = s.get(RootRequest, rid)
    if not r or r.status != "pending":
        raise HTTPException(404, "no such request (expired or answered)")
    return r, s.get(Host, r.host_id)


@router.post("/requests/{rid}/approve")
async def approve(rid: int, body: ApproveIn, request: Request, s: Session = Depends(get_db)):
    r, h = waiting_request(request, s, rid)
    await verify(request, s, body.pin)
    payload = {
        "v": 1,
        "id": r.id,
        "host": h.name,
        "action": r.action,
        "argv": r.argv,
        "nonce": secrets.token_hex(16),
        "exp": int(time.time()) + APPROVAL_TTL,
    }
    r.status, r.decided_at = "approved", now()
    tell(request.app, s, h, r, sign(request.app.state.root_key, payload))
    log.warning("root request r%d (%s on %s) approved by %s", rid, r.action, h.name, who(request))
    publish(request.app, s)
    return request_json(r, h.name)


@router.post("/requests/{rid}/deny")
async def deny(rid: int, request: Request, s: Session = Depends(get_db)):
    r, h = waiting_request(request, s, rid)
    r.status, r.decided_at = "denied", now()
    tell(request.app, s, h, r)
    log.warning("root request r%d (%s on %s) denied by %s", rid, r.action, h.name, who(request))
    publish(request.app, s)
    return request_json(r, h.name)
