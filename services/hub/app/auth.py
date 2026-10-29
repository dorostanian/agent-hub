"""PIN lock for the browser: one hub-wide 4-digit PIN and a session per unlocked device.

The PIN is stored as a salted scrypt hash in settings ("pin"), never in plain text. Unlocking
sets an HttpOnly cookie with a random token; only its SHA-256 is stored (sessions table). A
session ends SESSION_TTL after its last use (sliding, written at most every TOUCH_EVERY).
Background requests (SSE stream, presence, read markers) do not count as use.
Wrong PINs count hub-wide: after FREE_TRIES, every further miss blocks attempts for the next
delay in DELAYS; a correct PIN resets the count. Reset: `task pin:reset` (app/pin_reset.py).

Open without a session: the static app shell, /healthz, the auth endpoints in OPEN, and for
non-browser clients the node API (/api/nodes/...) and /media (nodes download voice notes and
photos there). A browser always sends Sec-Fetch-Mode (scripts cannot remove it), so a browser
needs a session for those too. Everything else under /api/ and /media/ answers 401.
"""

import hashlib
import hmac
import logging
import math
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .core import iso, now
from .models import BrowserSession, Setting

log = logging.getLogger("agent-hub.auth")

COOKIE = "hub_session"
SESSION_TTL = timedelta(hours=24)
TOUCH_EVERY = timedelta(minutes=5)
FREE_TRIES = 5
DELAYS = (1, 5, 15, 60)  # minutes, then 60 for every further miss
SCRYPT = {"n": 2**14, "r": 8, "p": 1}
OPEN = {"/healthz", "/api/auth/status", "/api/auth/setup", "/api/auth/unlock", "/api/auth/lock"}
NON_BROWSER = ("/api/nodes/", "/media/")
DOCS = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
BACKGROUND = re.compile(r"^/api/(events|push/presence|hosts/[^/]+/read)$")


# PIN


def hash_pin(pin: str) -> dict:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(pin.encode(), salt=salt, **SCRYPT)
    return {"salt": salt.hex(), "hash": digest.hex(), **SCRYPT}


def pin_ok(stored: dict, pin: str) -> bool:
    params = {k: stored[k] for k in ("n", "r", "p")}
    digest = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(stored["salt"]), **params)
    return hmac.compare_digest(digest, bytes.fromhex(stored["hash"]))


def get_pin(s: Session) -> dict | None:
    row = s.get(Setting, "pin")
    return row.value if row else None


# lockout (hub-wide)


def retry_after(s: Session) -> int:
    """Seconds until PIN attempts are allowed again (0: allowed)."""
    row = s.get(Setting, "pin_lockout")
    until = row.value.get("until") if row else None
    if not until:
        return 0
    end = datetime.fromisoformat(until.removesuffix("Z"))
    return max(0, math.ceil((end - now()).total_seconds()))


def record_failure(s: Session) -> tuple[int, int]:
    """Count a wrong PIN; returns (misses in a row, seconds blocked now)."""
    row = s.get(Setting, "pin_lockout") or Setting(key="pin_lockout", value={})
    failures = row.value.get("failures", 0) + 1
    wait = 0
    if failures >= FREE_TRIES:
        wait = DELAYS[min(failures - FREE_TRIES, len(DELAYS) - 1)] * 60
    until = iso(now() + timedelta(seconds=wait)) if wait else None
    row.value = {"failures": failures, "until": until}
    s.add(row)
    s.commit()
    return failures, wait


def reset_failures(s: Session) -> None:
    row = s.get(Setting, "pin_lockout")
    if row:
        s.delete(row)
        s.commit()


# sessions


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(s: Session) -> str:
    """A new unlocked device; also drops expired sessions. Returns the cookie token."""
    s.execute(delete(BrowserSession).where(BrowserSession.last_used < now() - SESSION_TTL))
    token = secrets.token_urlsafe(32)
    s.add(BrowserSession(token_hash=token_hash(token), created_at=now(), last_used=now()))
    s.commit()
    return token


def check_session(s: Session, th: str | None, touch: bool = False) -> tuple[bool, bool]:
    """(valid, touched): touched when last_used was refreshed, so the cookie is renewed too."""
    if not th:
        return False, False
    row = s.scalar(select(BrowserSession).where(BrowserSession.token_hash == th))
    if not row:
        return False, False
    if now() - row.last_used >= SESSION_TTL:
        s.delete(row)
        s.commit()
        return False, False
    if touch and now() - row.last_used >= TOUCH_EVERY:
        row.last_used = now()
        s.commit()
        return True, True
    return True, False


def end_session(s: Session, th: str) -> None:
    s.execute(delete(BrowserSession).where(BrowserSession.token_hash == th))
    s.commit()


def end_sessions(s: Session, keep: str | None = None) -> int:
    """Sign out every device except `keep` (a token hash). Returns how many ended."""
    q = delete(BrowserSession)
    if keep:
        q = q.where(BrowserSession.token_hash != keep)
    n = s.execute(q).rowcount
    s.commit()
    return n


def is_https(scheme: str, headers: Headers) -> bool:
    """Secure cookie only over https (tailscale serve); plain http on 127.0.0.1 would drop it."""
    return scheme == "https" or headers.get("x-forwarded-proto") == "https"


def cookie_header(token: str, secure: bool, max_age: int | None = None) -> str:
    age = int(SESSION_TTL.total_seconds()) if max_age is None else max_age
    flags = "; Secure" if secure else ""
    return f"{COOKIE}={token}; Max-Age={age}; Path=/; HttpOnly; SameSite=Strict{flags}"


def needs_session(path: str, headers: Headers) -> bool:
    if path in OPEN:
        return False
    if path.startswith(NON_BROWSER):
        return "sec-fetch-mode" in headers
    return path.startswith(("/api/", "/media/")) or path in DOCS


def who(headers: Headers, client) -> str:
    login = headers.get("tailscale-user-login")
    ip = headers.get("x-forwarded-for") or (client[0] if client else "?")
    return f"{login or '-'} from {ip}"


class PinLock:
    """Pure ASGI middleware (SSE disconnect detection keeps working): 401 without a session."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, headers = scope["path"], Headers(scope=scope)
        if not needs_session(path, headers):
            return await self.app(scope, receive, send)
        cookies = {}
        for part in headers.get("cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            cookies[k] = v
        token = cookies.get(COOKIE)
        th = token_hash(token) if token else None
        touch = path.startswith("/api/") and not BACKGROUND.match(path)
        with scope["app"].state.Session() as s:
            ok, touched = check_session(s, th, touch)
        if not ok:
            resp = JSONResponse({"detail": "locked"}, 401, headers={"Cache-Control": "no-store"})
            return await resp(scope, receive, send)
        scope.setdefault("state", {})["session"] = th
        secure = is_https(scope.get("scheme", "http"), headers)
        cache = "private, no-cache" if path.startswith("/media/") else "no-store"

        async def send_private(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h.setdefault("Cache-Control", cache)
                # renew the cookie with the session, unless the route set it (sign out all)
                own = any(c.startswith(f"{COOKIE}=") for c in h.getlist("set-cookie"))
                if touched and not own:
                    h.append("Set-Cookie", cookie_header(token, secure))
            await send(message)

        await self.app(scope, receive, send_private)
