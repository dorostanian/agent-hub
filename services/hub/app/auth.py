"""PIN lock for the browser: one hub-wide 4-digit PIN and a session per unlocked device.

The PIN is stored as a salted scrypt hash in settings ("pin"), never in plain text. Unlocking
sets an HttpOnly cookie with a random token; only its SHA-256 is stored (sessions table). A
session ends SESSION_TTL after its last use (sliding, written at most every TOUCH_EVERY).
Background requests (SSE stream, presence, read markers) do not count as use.
Wrong PINs count per client (lockout_key): a trusted device by its device cookie, anything else
by IP, so misses elsewhere never block a trusted device. After FREE_TRIES, every further miss
blocks that client for the next delay in DELAYS; a correct PIN resets its count. A new PIN on the
hub machine: `task pin:reset` (app/pin_reset.py).

Device approval: each browser also gets a long-lived device cookie (DEVICE_COOKIE, only its
SHA-256 is stored). The right PIN unlocks a trusted device; on a new device it opens a request
that a trusted device (or `task device:approve`, app/device_approve.py) approves once. The new
device asks /api/auth/status until then and gets its session there, nothing before.

Nodes: each node sends its own random token (Authorization: Bearer). An unknown token opens a
"node" request at /api/nodes/<name>/enroll, approved the same way; only its hash is stored, tied
to that node name. A node token works only for its own /api/nodes/<name>/ routes, plus /media.
Until HUB_REQUIRE_NODE_TOKEN is on (grace), non-browser clients still get in without one.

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
from datetime import timedelta
from urllib.parse import unquote

from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from .core import iso, now
from .hostremove import set_removed
from .models import BrowserSession, DeviceRequest, NodeToken, PinLockout, Setting, TrustedDevice

log = logging.getLogger("agent-hub.auth")

COOKIE = "hub_session"
DEVICE_COOKIE = "hub_device"
SESSION_TTL = timedelta(hours=24)
DEVICE_TTL = timedelta(days=365)
REQUEST_TTL = {"device": timedelta(minutes=10), "node": timedelta(hours=24)}
MAX_PENDING = 3  # open requests per kind, hub-wide
TOUCH_EVERY = timedelta(minutes=5)
FREE_TRIES = 5
DELAYS = (1, 5, 15, 60, 240, 1440)  # minutes, then 24 h for every further miss
SCRYPT = {"n": 2**14, "r": 8, "p": 1}
OPEN = {"/healthz", "/api/auth/status", "/api/auth/setup", "/api/auth/unlock", "/api/auth/lock"}
NON_BROWSER = ("/api/nodes/", "/media/")
NODE_PATH = re.compile(r"^/api/nodes/([^/]+)/(.*)$")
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


# lockout (per client)


def lockout_key(s: Session, dh: str | None, headers: Headers, client) -> str:
    """Whose wrong PINs count together: a trusted device by its cookie hash, anyone else by IP
    (the first X-Forwarded-For hop, set by tailscale serve, else the socket peer)."""
    if trusted(s, dh):
        return f"device:{dh}"
    ip = headers.get("x-forwarded-for", "").split(",")[0].strip()
    return f"ip:{ip or (client[0] if client else '?')}"[:100]


def retry_after(s: Session, key: str) -> int:
    """Seconds until this client may try a PIN again (0: allowed)."""
    row = s.get(PinLockout, key)
    if not row or not row.until:
        return 0
    return max(0, math.ceil((row.until - now()).total_seconds()))


def record_failure(s: Session, key: str) -> tuple[int, int]:
    """Count a wrong PIN; returns (misses in a row, seconds blocked now)."""
    row = s.get(PinLockout, key) or PinLockout(key=key, failures=0)
    row.failures += 1
    wait = 0
    if row.failures >= FREE_TRIES:
        wait = DELAYS[min(row.failures - FREE_TRIES, len(DELAYS) - 1)] * 60
    row.until = now() + timedelta(seconds=wait) if wait else None
    s.add(row)
    s.commit()
    return row.failures, wait


def reset_failures(s: Session, key: str) -> None:
    s.execute(delete(PinLockout).where(PinLockout.key == key))
    s.commit()


# sessions


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def create_session(s: Session, device_id: int | None = None) -> str:
    """A new unlocked device; also drops expired sessions. Returns the cookie token."""
    s.execute(delete(BrowserSession).where(BrowserSession.last_used < now() - SESSION_TTL))
    token = new_token()
    s.add(
        BrowserSession(
            token_hash=token_hash(token), created_at=now(), last_used=now(), device_id=device_id
        )
    )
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
        if row.device_id and (dev := s.get(TrustedDevice, row.device_id)):
            dev.last_seen = now()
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


# devices


BROWSERS = (("Edg/", "Edge"), ("Firefox/", "Firefox"), ("FxiOS", "Firefox"), ("Chrome/", "Chrome"))
BROWSERS += (("CriOS", "Chrome"), ("Safari/", "Safari"))
SYSTEMS = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mac OS X", "Mac"))
SYSTEMS += (("Macintosh", "Mac"), ("Windows", "Windows"), ("Linux", "Linux"))


def ua_short(ua: str) -> str:
    """Short device name from a user agent: "Chrome · Mac" (same rules as the UI's uaShort)."""
    if not ua:
        return "Unknown device"
    browser = next((name for key, name in BROWSERS if key in ua), "Browser")
    system = next((name for key, name in SYSTEMS if key in ua), "")
    return f"{browser} · {system}" if system else browser


def trusted(s: Session, dh: str | None) -> TrustedDevice | None:
    if not dh:
        return None
    return s.scalar(select(TrustedDevice).where(TrustedDevice.token_hash == dh))


def trust(s: Session, dh: str, name: str) -> TrustedDevice:
    dev = trusted(s, dh)
    if not dev:
        dev = TrustedDevice(token_hash=dh, name=name[:100], created_at=now(), last_seen=now())
        s.add(dev)
    dev.last_seen = now()
    s.commit()
    return dev


def revoke(s: Session, device_id: int) -> int:
    """Untrust a device and end its sessions. Returns how many sessions ended."""
    n = s.execute(delete(BrowserSession).where(BrowserSession.device_id == device_id)).rowcount
    s.execute(delete(TrustedDevice).where(TrustedDevice.id == device_id))
    s.commit()
    return n


def live_requests(s: Session):
    """Requests younger than their REQUEST_TTL; older ones are dropped."""
    for kind, ttl in REQUEST_TTL.items():
        q = delete(DeviceRequest).where(DeviceRequest.kind == kind)
        s.execute(q.where(DeviceRequest.created_at < now() - ttl))
    s.commit()
    return select(DeviceRequest).order_by(DeviceRequest.id)


def pending(s: Session, kind: str | None = None) -> list[DeviceRequest]:
    q = live_requests(s).where(DeviceRequest.status == "pending")
    return list(s.scalars(q.where(DeviceRequest.kind == kind) if kind else q))


def request_for(s: Session, dh: str | None) -> DeviceRequest | None:
    if not dh:
        return None
    return s.scalar(live_requests(s).where(DeviceRequest.token_hash == dh))


def open_request(
    s: Session, dh: str, name: str, origin: str, kind: str = "device"
) -> DeviceRequest | None:
    """A new pending request, or None when MAX_PENDING of this kind are open already."""
    if len(pending(s, kind)) >= MAX_PENDING:
        return None
    req = DeviceRequest(
        kind=kind,
        token_hash=dh,
        name=name[:100],
        origin=origin[:200],
        status="pending",
        created_at=now(),
    )
    s.add(req)
    s.commit()
    return req


def approve(s: Session, req: DeviceRequest) -> TrustedDevice | NodeToken:
    """A device is trusted and picks up its session on its next status check. A node's token
    replaces any earlier one of that name."""
    req.status = "approved"
    if req.kind == "node":
        s.execute(delete(NodeToken).where(NodeToken.name == req.name))
        node = NodeToken(
            name=req.name, token_hash=req.token_hash, created_at=now(), last_seen=now()
        )
        s.add(node)
        set_removed(s, req.name, False)
        s.delete(req)
        s.commit()
        return node
    return trust(s, req.token_hash, req.name)


def check_node(s: Session, th: str) -> NodeToken | None:
    node = s.scalar(select(NodeToken).where(NodeToken.token_hash == th))
    if node and now() - node.last_seen >= TOUCH_EVERY:
        node.last_seen = now()
        s.commit()
    return node


def request_json(req: DeviceRequest) -> dict:
    return {
        "id": req.id,
        "kind": req.kind,
        "name": req.name,
        "origin": req.origin,
        "status": req.status,
        "created_at": iso(req.created_at),
        "expires_at": iso(req.created_at + REQUEST_TTL[req.kind]),
    }


def is_https(scheme: str, headers: Headers) -> bool:
    """Secure cookie only over https (tailscale serve); plain http on 127.0.0.1 would drop it."""
    return scheme == "https" or headers.get("x-forwarded-proto") == "https"


def cookie_header(token: str, secure: bool, max_age: int | None = None) -> str:
    age = int(SESSION_TTL.total_seconds()) if max_age is None else max_age
    flags = "; Secure" if secure else ""
    return f"{COOKIE}={token}; Max-Age={age}; Path=/; HttpOnly; SameSite=Strict{flags}"


def device_cookie_header(token: str, secure: bool, max_age: int | None = None) -> str:
    age = int(DEVICE_TTL.total_seconds()) if max_age is None else max_age
    flags = "; Secure" if secure else ""
    return f"{DEVICE_COOKIE}={token}; Max-Age={age}; Path=/; HttpOnly; SameSite=Strict{flags}"


def parse_cookies(headers: Headers) -> dict[str, str]:
    cookies = {}
    for part in headers.get("cookie", "").split(";"):
        k, _, v = part.strip().partition("=")
        cookies[k] = v
    return cookies


def claim_device(s: Session, th: str, ua: str) -> bool:
    """A device signed in before device approval has no device cookie yet: its session token
    hash is its device hash (migration 0012). True when it should get the cookie now."""
    dev = trusted(s, th)
    if not dev:
        return False
    dev.name = ua_short(ua)
    s.commit()
    return True


def needs_session(path: str, headers: Headers) -> bool:
    if path in OPEN:
        return False
    return path.startswith(("/api/", "/media/")) or path in DOCS


def bearer(headers: Headers) -> str | None:
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def node_verdict(s: Session, path: str, headers: Headers, required: bool) -> str | None:
    """For /api/nodes/... and /media/: "allow", "other" (a token of another node), or None
    (needs a session). Browsers always need a session."""
    m = NODE_PATH.match(path)
    if m and m.group(2) == "enroll":
        return "allow"
    if "sec-fetch-mode" in headers:
        return None
    token = bearer(headers)
    node = check_node(s, token_hash(token)) if token else None
    if node and m and unquote(m.group(1)) != node.name:
        return "other"
    if node or not required:
        return "allow"
    return None


def origin(headers: Headers, client) -> str:
    """Where a request comes from, for the approval card: tailnet login and IP."""
    login = headers.get("tailscale-user-login")
    ip = headers.get("x-forwarded-for") or (client[0] if client else "?")
    return f"{login} · {ip}" if login else ip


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
        if path.startswith(NON_BROWSER):
            state = scope["app"].state
            with state.Session() as s:
                verdict = node_verdict(s, path, headers, state.require_node_token)
            if verdict == "allow":
                return await self.app(scope, receive, send)
            if verdict == "other":
                resp = JSONResponse({"detail": "this token belongs to another node"}, 403)
                return await resp(scope, receive, send)
        elif not needs_session(path, headers):
            return await self.app(scope, receive, send)
        cookies = parse_cookies(headers)
        token = cookies.get(COOKIE)
        th = token_hash(token) if token else None
        touch = path.startswith("/api/") and not BACKGROUND.match(path)
        claim = False
        with scope["app"].state.Session() as s:
            ok, touched = check_session(s, th, touch)
            if ok and not cookies.get(DEVICE_COOKIE):
                claim = claim_device(s, th, headers.get("user-agent", ""))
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
                own = h.getlist("set-cookie")
                if touched and not any(c.startswith(f"{COOKIE}=") for c in own):
                    h.append("Set-Cookie", cookie_header(token, secure))
                if claim and not any(c.startswith(f"{DEVICE_COOKIE}=") for c in own):
                    h.append("Set-Cookie", device_cookie_header(token, secure))
            await send(message)

        await self.app(scope, receive, send_private)
