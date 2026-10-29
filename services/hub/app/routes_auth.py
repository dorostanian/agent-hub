"""PIN lock endpoints. status, setup, unlock and lock work without a session (auth.OPEN);
change and signout-all need one. PIN values are never logged."""

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import auth
from .core import get_db
from .models import Setting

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


def status_json(s: Session, unlocked: bool) -> dict:
    pin = auth.get_pin(s) is not None
    return {"pin_set": pin, "unlocked": unlocked, "retry_after": auth.retry_after(s) if pin else 0}


def unlock_device(request: Request, response: Response, s: Session) -> dict:
    token = auth.create_session(s)
    secure = auth.is_https(request.url.scheme, request.headers)
    response.headers.append("Set-Cookie", auth.cookie_header(token, secure))
    return status_json(s, True)


async def verify(request: Request, s: Session, pin: str) -> None:
    """Check the PIN under the hub-wide attempt lock; raises 429 while blocked, 403 if wrong."""
    async with request.app.state.pin_attempts:
        stored = auth.get_pin(s)
        if not stored:
            raise HTTPException(409, "no PIN set")
        wait = auth.retry_after(s)
        if wait:
            auth.log.warning("PIN attempt while blocked (%ds left) by %s", wait, who(request))
            raise HTTPException(429, {"error": "too many tries", "retry_after": wait})
        if await asyncio.to_thread(auth.pin_ok, stored, pin):
            auth.reset_failures(s)
            return
        failures, wait = auth.record_failure(s)
        auth.log.warning(
            "wrong PIN by %s: %d in a row%s",
            who(request),
            failures,
            f", attempts blocked for {wait // 60} min" if wait else "",
        )
        left = max(0, auth.FREE_TRIES - failures)
        raise HTTPException(403, {"error": "wrong PIN", "retry_after": wait, "tries_left": left})


@router.get("/status")
async def status(request: Request, s: Session = Depends(get_db)):
    ok, _ = auth.check_session(s, this_session(request))
    return status_json(s, ok)


@router.post("/setup")
async def setup(body: PinIn, request: Request, response: Response, s: Session = Depends(get_db)):
    """First open only: the insert fails when a PIN exists, also for two racing devices."""
    try:
        s.add(Setting(key="pin", value=auth.hash_pin(body.pin)))
        s.commit()
    except IntegrityError:
        s.rollback()
        raise HTTPException(409, "a PIN is already set") from None
    auth.log.warning("PIN set by %s", who(request))
    return unlock_device(request, response, s)


@router.post("/unlock")
async def unlock(body: PinIn, request: Request, response: Response, s: Session = Depends(get_db)):
    await verify(request, s, body.pin)
    auth.log.warning("unlocked by %s", who(request))
    return unlock_device(request, response, s)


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
