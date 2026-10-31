"""PIN lock and device approval endpoints. status, setup, unlock and lock work without a session
(auth.OPEN); the rest need one. PIN values are never logged. A device without approval gets only
its own request state from status, no data."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import auth
from .core import get_db, iso
from .models import BrowserSession, DeviceRequest, Host, NodeToken, Setting, TrustedDevice
from .security import from_tailnet

router = APIRouter(prefix="/api/auth")
PIN = Field(pattern=r"^[0-9]{4}$")


class PinIn(BaseModel):
    pin: str = PIN


class ChangeIn(BaseModel):
    current: str = PIN
    pin: str = PIN


def who(request: Request) -> str:
    return auth.who(request.headers, request.client)


def this_session(request: Request) -> str | None:
    token = request.cookies.get(auth.COOKIE)
    return auth.token_hash(token) if token else None


def this_device(request: Request) -> str | None:
    token = request.cookies.get(auth.DEVICE_COOKIE)
    return auth.token_hash(token) if token else None


def lockout_key(request: Request, s: Session) -> str:
    return auth.lockout_key(s, this_device(request), request.headers, request.client)


def secure(request: Request) -> bool:
    return auth.is_https(request.url.scheme, request.headers)


def approval_json(req: DeviceRequest | None) -> dict | None:
    if not req:
        return None
    return {"id": req.id, "state": req.status, "expires_at": auth.request_json(req)["expires_at"]}


def status_json(
    request: Request, s: Session, unlocked: bool, req: DeviceRequest | None = None
) -> dict:
    pin = auth.get_pin(s) is not None
    return {
        "pin_set": pin,
        "unlocked": unlocked,
        "retry_after": auth.retry_after(s, lockout_key(request, s)) if pin else 0,
        "approval": approval_json(req),
    }


def unlock_device(request: Request, response: Response, s: Session, dev: TrustedDevice) -> dict:
    token = auth.create_session(s, dev.id)
    response.headers.append("Set-Cookie", auth.cookie_header(token, secure(request)))
    return status_json(request, s, True)


def device_token(request: Request, response: Response) -> str:
    """This browser's device token (a new one if it has none); the cookie is renewed for a year."""
    token = request.cookies.get(auth.DEVICE_COOKIE) or auth.new_token()
    response.headers.append("Set-Cookie", auth.device_cookie_header(token, secure(request)))
    return token


def publish_requests(request: Request, s: Session) -> None:
    """Live list for the approval banner on unlocked devices."""
    items = [auth.request_json(r) for r in auth.pending(s)]
    request.app.state.broker.publish("device_requests", {"requests": items})


def announce(request: Request, s: Session, req: DeviceRequest) -> None:
    """A new request: banner on open apps, push to the others."""
    publish_requests(request, s)
    what = "device" if req.kind == "device" else "assistant node"
    request.app.state.pusher.notify_all(
        f"New {what} wants access",
        f"{req.name} · #{req.id}. Open Agent Hub to approve or deny.",
        f"device:{req.id}",
    )


async def verify(request: Request, s: Session, pin: str) -> None:
    """Check the PIN (one check at a time); misses count per client (auth.lockout_key). Raises
    429 while this client is blocked, 403 if wrong."""
    key = lockout_key(request, s)
    async with request.app.state.pin_attempts:
        stored = auth.get_pin(s)
        if not stored:
            raise HTTPException(409, "no PIN set")
        wait = auth.retry_after(s, key)
        if wait:
            auth.log.warning("PIN attempt while blocked (%ds left) by %s", wait, who(request))
            raise HTTPException(429, {"error": "too many tries", "retry_after": wait})
        if await asyncio.to_thread(auth.pin_ok, stored, pin):
            auth.reset_failures(s, key)
            return
        failures, wait = auth.record_failure(s, key)
        auth.log.warning(
            "wrong PIN by %s: %d in a row%s",
            who(request),
            failures,
            f", attempts blocked for {wait // 60} min" if wait else "",
        )
        left = max(0, auth.FREE_TRIES - failures)
        raise HTTPException(403, {"error": "wrong PIN", "retry_after": wait, "tries_left": left})


@router.get("/status")
async def status(request: Request, response: Response, s: Session = Depends(get_db)):
    """Also how a waiting device learns about its approval: approved gives it its session."""
    ok, _ = auth.check_session(s, this_session(request))
    if ok:
        return status_json(request, s, True)
    req = auth.request_for(s, this_device(request))
    if req and req.status == "approved" and (dev := auth.trusted(s, req.token_hash)):
        s.delete(req)
        s.commit()
        auth.log.warning("approved device %s signed in from %s", dev.name, who(request))
        publish_requests(request, s)
        return unlock_device(request, response, s, dev)
    return status_json(request, s, False, req)


@router.post("/setup")
async def setup(body: PinIn, request: Request, response: Response, s: Session = Depends(get_db)):
    """First open only: the insert fails when a PIN exists, also for two racing devices. Only
    from the tailnet or this machine; `task pin:reset` sets a new PIN itself."""
    if not from_tailnet(request.headers):
        auth.log.warning("PIN setup refused (not tailnet) from %s", who(request))
        raise HTTPException(403, "PIN setup only from the tailnet")
    try:
        s.add(Setting(key="pin", value=auth.hash_pin(body.pin)))
        s.commit()
    except IntegrityError:
        s.rollback()
        raise HTTPException(409, "a PIN is already set") from None
    auth.log.warning("PIN set by %s", who(request))
    name = auth.ua_short(request.headers.get("user-agent", ""))
    dev = auth.trust(s, auth.token_hash(device_token(request, response)), name)
    return unlock_device(request, response, s, dev)


@router.post("/unlock")
async def unlock(body: PinIn, request: Request, response: Response, s: Session = Depends(get_db)):
    """The right PIN unlocks a trusted device; a new one gets a request to approve instead."""
    await verify(request, s, body.pin)
    dh = auth.token_hash(device_token(request, response))
    if dev := auth.trusted(s, dh):
        auth.log.warning("unlocked by %s (%s)", who(request), dev.name)
        dev.last_seen = auth.now()
        if req := auth.request_for(s, dh):  # approved but not picked up: never again
            s.delete(req)
        s.commit()
        return unlock_device(request, response, s, dev)
    req = auth.request_for(s, dh)
    if not req:
        name = auth.ua_short(request.headers.get("user-agent", ""))
        req = auth.open_request(s, dh, name, auth.origin(request.headers, request.client))
        if not req:
            auth.log.warning("device request refused (too many open) from %s", who(request))
            raise HTTPException(429, {"error": "too many devices waiting", "retry_after": 0})
        auth.log.warning("new device %s waits for approval (#%d), %s", name, req.id, who(request))
        announce(request, s, req)
    return status_json(request, s, False, req)


@router.post("/lock")
async def lock(request: Request, response: Response, s: Session = Depends(get_db)):
    """End this device's session (no-op without one)."""
    th = this_session(request)
    if th:
        auth.end_session(s, th)
    secure = auth.is_https(request.url.scheme, request.headers)
    response.headers.append("Set-Cookie", auth.cookie_header("", secure, max_age=0))
    return {"ok": True}


@router.post("/change")
async def change(body: ChangeIn, request: Request, s: Session = Depends(get_db)):
    """New PIN (the current one counts toward the lockout); signs out every other device."""
    await verify(request, s, body.current)
    row = s.get(Setting, "pin")
    row.value = auth.hash_pin(body.pin)
    s.commit()
    n = auth.end_sessions(s, keep=this_session(request))
    auth.log.warning("PIN changed by %s, %d other device(s) signed out", who(request), n)
    return {"ok": True, "signed_out": n}


@router.post("/signout-all")
async def signout_all(request: Request, response: Response, s: Session = Depends(get_db)):
    """Every device, this one too."""
    n = auth.end_sessions(s)
    auth.log.warning("all devices signed out (%d) by %s", n, who(request))
    secure = auth.is_https(request.url.scheme, request.headers)
    response.headers.append("Set-Cookie", auth.cookie_header("", secure, max_age=0))
    return {"ok": True, "signed_out": n}


# device approval (needs a session)


@router.get("/requests")
async def requests(s: Session = Depends(get_db)):
    return [auth.request_json(r) for r in auth.pending(s)]


def pending_request(s: Session, rid: int) -> DeviceRequest:
    req = next((r for r in auth.pending(s) if r.id == rid), None)
    if not req:
        raise HTTPException(404, "no such request (expired or answered)")
    return req


@router.post("/requests/{rid}/approve")
async def approve(rid: int, request: Request, s: Session = Depends(get_db)):
    req = pending_request(s, rid)
    out = {**auth.request_json(req), "status": "approved"}
    auth.approve(s, req)
    auth.log.warning("%s %s (#%d) approved by %s", out["kind"], out["name"], rid, who(request))
    publish_requests(request, s)
    return out


@router.post("/requests/{rid}/deny")
async def deny(rid: int, request: Request, s: Session = Depends(get_db)):
    """The device (or node) sees "denied" and cannot ask again until the request expires."""
    req = pending_request(s, rid)
    req.status = "denied"
    s.commit()
    auth.log.warning("%s %s (#%d) denied by %s", req.kind, req.name, rid, who(request))
    publish_requests(request, s)
    return auth.request_json(req)


def my_device(request: Request, s: Session) -> int | None:
    th = this_session(request)
    return s.scalar(select(BrowserSession.device_id).where(BrowserSession.token_hash == th))


@router.get("/devices")
async def devices(request: Request, s: Session = Depends(get_db)):
    mine = my_device(request, s)
    rows = s.scalars(select(TrustedDevice).order_by(TrustedDevice.last_seen.desc()))
    return [
        {
            "id": d.id,
            "name": d.name,
            "created_at": iso(d.created_at),
            "last_seen": iso(d.last_seen),
            "current": d.id == mine,
        }
        for d in rows
    ]


@router.delete("/devices/{did}")
async def revoke(did: int, request: Request, response: Response, s: Session = Depends(get_db)):
    """Untrust a device and end its sessions; it needs the PIN and a new approval."""
    dev = s.get(TrustedDevice, did)
    if not dev:
        raise HTTPException(404, "unknown device")
    mine = my_device(request, s)
    n = auth.revoke(s, did)
    auth.log.warning("device %s revoked by %s, %d session(s) ended", dev.name, who(request), n)
    if did == mine:
        response.headers.append("Set-Cookie", auth.cookie_header("", secure(request), max_age=0))
    return {"ok": True, "signed_out": n}


@router.get("/nodes")
async def nodes(request: Request, s: Session = Depends(get_db)):
    """Every assistant node with its token state, so you can see when all have enrolled."""
    tokens = {n.name: n for n in s.scalars(select(NodeToken))}
    names = sorted(set(tokens) | set(s.scalars(select(Host.name))))
    return {
        "required": request.app.state.require_node_token,
        "nodes": [
            {
                "name": name,
                "id": tokens[name].id if name in tokens else None,
                "enrolled_at": iso(tokens[name].created_at) if name in tokens else None,
                "last_seen": iso(tokens[name].last_seen) if name in tokens else None,
            }
            for name in names
        ],
    }


@router.delete("/nodes/{nid}")
async def revoke_node(nid: int, request: Request, s: Session = Depends(get_db)):
    """The node's token stops working (once required); it asks for approval again."""
    node = s.get(NodeToken, nid)
    if not node:
        raise HTTPException(404, "unknown node token")
    s.delete(node)
    s.commit()
    auth.log.warning("node token of %s revoked by %s", node.name, who(request))
    return {"ok": True}
