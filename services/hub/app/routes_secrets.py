"""One-time secret links. The assistant asks for a credential (hub-secret request): the hub makes
a random token, keeps only its SHA-256, and the node prints the link /drop/<token>. The user opens
it, types the value into a masked box and submits once; the hub stores it encrypted (AES-GCM, key
SECRET_DROP_KEY or data/secret_drop.key) and tells the assistant `[secret NAME] received`. The
assistant takes it once (hub-secret use), which wipes it unless kept. The value never goes into
messages, deliveries or logs; the page and the take route are the only ways in and out.

The page needs no app session, only the token, and is behind the same Host and tailnet checks as
the app (Guard, Caddy tailscale_auth or tailscale serve)."""

import base64
import hashlib
import html
import json
import logging
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .auth import token_hash
from .core import NOTICE, get_db, inbox, iso, now, publish_msg
from .models import Delivery, Host, Message, SecretDrop, Thread
from .render import render
from .routes_node import node_host
from .security import split
from .vault import secret

log = logging.getLogger("agent-hub.secrets")
node_router = APIRouter(prefix="/api/nodes/{name}/secrets")
router = APIRouter()

NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
FIELDS_MAX = 20  # named fields per link
TTL_DEFAULT, TTL_MAX = 15, 24 * 60  # minutes the link stays open
KEEP_FOR = timedelta(hours=24)  # a filled value is wiped this long after the submit
PENDING_MAX = 10  # open links per host
VALUE_MAX = 8192
# public page: requests per client IP in RATE_WINDOW seconds
RATE_MAX, RATE_WINDOW = 30, 600
DROP_PATH = re.compile(r"/drop/[^\s\"'?]+")
ACTIVE = ("pending", "filled", "used")


# key and encryption


def load_key(data_dir: Path) -> bytes:
    """SECRET_DROP_KEY (urlsafe base64 of 32 bytes) from the hub env, else data/secret_drop.key,
    made on first start (owner-only)."""
    if value := secret("SECRET_DROP_KEY"):
        key = base64.urlsafe_b64decode(value)
    else:
        path = data_dir / "secret_drop.key"
        if not path.exists():
            path.write_bytes(base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)))
            path.chmod(0o600)
        key = base64.urlsafe_b64decode(path.read_bytes().strip())
    if len(key) != 32:
        raise RuntimeError("SECRET_DROP_KEY must be 32 bytes (urlsafe base64)")
    return key


def seal(key: bytes, drop_id: int, value: str) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, value.encode(), f"drop:{drop_id}".encode())


def unseal(key: bytes, drop_id: int, blob: bytes) -> str:
    return AESGCM(key).decrypt(blob[:12], blob[12:], f"drop:{drop_id}".encode()).decode()


# logging: the token is the only thing that ever shows in a path


class RedactDrop(logging.Filter):
    """/drop/<token> as /drop/<redacted> in access and guard logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                DROP_PATH.sub("/drop/<redacted>", a) if isinstance(a, str) else a
                for a in record.args
            )
        if isinstance(record.msg, str):
            record.msg = DROP_PATH.sub("/drop/<redacted>", record.msg)
        return True


def install_log_filter() -> None:
    for name in ("uvicorn.access", "agent-hub.security"):
        lg = logging.getLogger(name)
        if not any(isinstance(f, RedactDrop) for f in lg.filters):
            lg.addFilter(RedactDrop())


# state


def drop_json(d: SecretDrop) -> dict:
    return {
        "id": d.id,
        "name": d.name,
        "note": d.note,
        "status": d.status,
        "fields": d.fields,
        "thread_id": d.thread_id,
        "created_at": iso(d.created_at),
        "expires_at": iso(d.expires_at),
        "filled_at": iso(d.filled_at),
        "used_at": iso(d.used_at),
        "stored": d.ciphertext is not None,
    }


def tell(app, s: Session, d: SecretDrop, state: str) -> None:
    """`[secret NAME] <state>` for the assistant (never the value)."""
    h = s.get(Host, d.host_id)
    payload = {"cmd": "secret", "name": d.name, "state": state, "thread_id": d.thread_id}
    if d.fields:
        payload["fields"] = d.fields
    s.add(Delivery(host_id=h.id, payload=payload, created_at=now()))
    s.commit()
    app.state.broker.wake(h.name)


def sweep(app, s: Session) -> None:
    """Pending links past their expiry: expired (the assistant is told). Values filled more than
    KEEP_FOR ago: wiped. Finished rows older than a day: deleted."""
    t = now()
    for d in s.scalars(
        select(SecretDrop).where(SecretDrop.status == "pending", SecretDrop.expires_at < t)
    ):
        d.status = "expired"
        tell(app, s, d, "expired")
    for d in s.scalars(
        select(SecretDrop).where(
            SecretDrop.ciphertext.is_not(None), SecretDrop.filled_at < t - KEEP_FOR
        )
    ):
        d.ciphertext = None
        if d.status == "filled":
            d.status = "expired"
    s.execute(
        delete(SecretDrop).where(
            SecretDrop.status != "pending",
            SecretDrop.ciphertext.is_(None),
            SecretDrop.created_at < t - KEEP_FOR,
        )
    )
    s.commit()


def public_url(request: Request) -> str:
    """HUB_PUBLIC_URL, else https:// and the first plain name in HUB_ALLOWED_HOSTS that is not
    local (the hub's own domain), else the URL the node called."""
    if url := os.getenv("HUB_PUBLIC_URL", "").strip():
        return url.rstrip("/")
    for host in split(os.getenv("HUB_ALLOWED_HOSTS", "")):
        if "*" not in host and host not in ("localhost", "127.0.0.1"):
            return f"https://{host}"
    return str(request.base_url).rstrip("/")


def latest(s: Session, h: Host, name: str) -> SecretDrop:
    d = s.scalar(
        select(SecretDrop)
        .where(SecretDrop.host_id == h.id, SecretDrop.name == name)
        .order_by(SecretDrop.id.desc())
    )
    if not d:
        raise HTTPException(404, f"no secret {name} (hub-secret request {name} first)")
    return d


def check_name(name: str) -> str:
    name = name.upper()
    if not NAME.match(name):
        raise HTTPException(422, "a secret name is an env var style name, e.g. GITHUB_TOKEN")
    return name


def check_fields(fields: list[str] | None) -> list[str] | None:
    """Field names as given (A_B, not a_b), distinct, at most FIELDS_MAX; none = one value."""
    if not fields:
        return None
    if len(fields) > FIELDS_MAX:
        raise HTTPException(422, f"at most {FIELDS_MAX} fields")
    for f in fields:
        if not NAME.match(f):
            raise HTTPException(422, f"field {f!r}: env var style, e.g. CLIENT_ID")
    if len(set(fields)) != len(fields):
        raise HTTPException(422, "field names must be distinct")
    return fields


# node routes (hub-secret)


class DropIn(BaseModel):
    name: str
    note: str = Field(default="", max_length=500)
    ttl: int = Field(default=TTL_DEFAULT, ge=1, le=TTL_MAX)  # minutes
    thread_id: int | None = None
    fields: list[str] | None = None


class TakeIn(BaseModel):
    keep: bool = False


@node_router.post("")
async def create(name: str, body: DropIn, request: Request, s: Session = Depends(get_db)):
    """A new link for one secret; an older one of that name on this host is voided."""
    h = node_host(s, name)
    sweep(request.app, s)
    sname = check_name(body.name)
    fields = check_fields(body.fields)
    if body.thread_id is not None:
        t = s.get(Thread, body.thread_id)
        if not t or t.host_id != h.id:
            raise HTTPException(404, "thread not found")
    q = select(SecretDrop).where(SecretDrop.host_id == h.id, SecretDrop.status.in_(ACTIVE))
    rows = list(s.scalars(q))
    for d in rows:
        if d.name == sname:
            d.status, d.ciphertext = "expired", None
    if sum(d.status == "pending" for d in rows) >= PENDING_MAX:
        raise HTTPException(429, f"{PENDING_MAX} secret links are open already")
    token = secrets.token_urlsafe(32)
    d = SecretDrop(
        host_id=h.id,
        token_hash=token_hash(token),
        name=sname,
        note=body.note.strip(),
        fields=fields,
        thread_id=body.thread_id,
        status="pending",
        created_at=now(),
        expires_at=now() + timedelta(minutes=body.ttl),
    )
    s.add(d)
    s.commit()
    log.warning("secret link %s for %s opened (%d min)", sname, h.name, body.ttl)
    return {**drop_json(d), "url": f"{public_url(request)}/drop/{token}"}


@node_router.get("/{secret_name}")
async def status(name: str, secret_name: str, request: Request, s: Session = Depends(get_db)):
    h = node_host(s, name)
    sweep(request.app, s)
    return drop_json(latest(s, h, check_name(secret_name)))


@node_router.post("/{secret_name}/take")
async def take(
    name: str, secret_name: str, body: TakeIn, request: Request, s: Session = Depends(get_db)
):
    """The value (`fields`: {FIELD: value} for a secret with fields), once: used, and wiped
    unless `keep` (then it goes after KEEP_FOR)."""
    h = node_host(s, name)
    sweep(request.app, s)
    d = latest(s, h, check_name(secret_name))
    if d.status == "pending":
        raise HTTPException(409, f"{d.name} is not filled in yet (the link waits for the user)")
    if d.ciphertext is None:
        raise HTTPException(410, f"{d.name} is {d.status} and wiped; hub-secret request it again")
    value = unseal(request.app.state.drop_key, d.id, d.ciphertext)
    d.status, d.used_at = "used", now()
    if not body.keep:
        d.ciphertext = None
    s.commit()
    log.warning("secret %s of %s taken%s", d.name, h.name, " (kept)" if body.keep else "")
    if d.fields:
        return {"name": d.name, "fields": json.loads(value)}
    return {"name": d.name, "value": value}


# the public page


class RateLimit:
    """Requests per client IP in a sliding window, in memory."""

    def __init__(self, limit: int = RATE_MAX, window: float = RATE_WINDOW):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        t = time.monotonic()
        q = self.hits[key]
        while q and q[0] < t - self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(t)
        return True


def client_ip(request: Request) -> str:
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return ip or (request.client.host if request.client else "?")


# the only script: the show/hide eye on each input; pinned by its hash in the CSP
SCRIPT = (
    'document.querySelectorAll("button.eye").forEach(b=>b.addEventListener("click",()=>{'
    "const i=document.getElementById(b.dataset.for),show=i.type==='password';"
    "i.type=show?'text':'password';b.setAttribute('aria-pressed',show);"
    "b.setAttribute('aria-label',show?'Hide value':'Show value')}));"
    # Close on the done page: window.close() only works for script-opened tabs, else a hint
    'const c=document.querySelector("button.close");if(c)c.addEventListener("click",()=>{'
    "window.close();setTimeout(()=>{c.hidden=true;"
    'document.getElementById("closehint").hidden=false;'
    "setTimeout(()=>location.replace('/'),1500)},300)})"
)
SCRIPT_HASH = base64.b64encode(hashlib.sha256(SCRIPT.encode()).digest()).decode()

PAGE_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": (
        f"default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{SCRIPT_HASH}'; "
        "form-action 'self'; "
        "frame-ancestors 'none'; base-uri 'none'"
    ),
}

STYLE = """
:root{--bg:#f4f3ef;--card:#fffdf9;--ink:#3b3a36;--mute:#8a877f;--line:#e2ded5;
--accent:#6f8f7f;--danger:#b2675e}
@media (prefers-color-scheme:dark){:root{--bg:#1d1e1f;--card:#26282a;--ink:#dcd9d2;
--mute:#8f8c85;--line:#3a3c3e;--accent:#8fb09f;--danger:#d08b82}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:13px/1.5 ui-sans-serif,system-ui,-apple-system,sans-serif;display:flex;min-height:100vh;
align-items:center;justify-content:center;padding:16px}
.card{width:100%;max-width:380px;background:var(--card);border:1px solid var(--line);
border-radius:14px;padding:20px}
h1{font-size:14px;margin:0 0 4px;display:flex;gap:8px;align-items:center}
h1 svg{color:var(--accent)}code{font-size:12px;background:var(--bg);padding:1px 5px;
border-radius:5px}p{margin:6px 0;color:var(--mute)}.note{color:var(--ink)}
label{display:block;margin:12px 0 4px;font-size:12px}label code{color:var(--ink)}
.box{position:relative;margin:12px 0 10px}label+.box{margin-top:0}
input{width:100%;padding:9px 38px 9px 11px;font:inherit;color:var(--ink);
background:var(--bg);border:1px solid var(--line);border-radius:9px;outline:none}
input:focus{border-color:var(--accent)}button{width:100%;padding:9px;font:inherit;
font-weight:600;color:#fff;background:var(--accent);border:0;border-radius:9px;cursor:pointer}
button.eye{position:absolute;right:4px;top:50%;transform:translateY(-50%);width:30px;
height:30px;padding:0;display:flex;align-items:center;justify-content:center;
background:none;color:var(--mute)}button.eye:hover{color:var(--ink)}
button.eye .off,button.eye[aria-pressed=true] .on{display:none}
button.eye[aria-pressed=true] .off{display:block}form>button[type=submit]{margin-top:4px}
.err{color:var(--danger)}.small{font-size:11px}
button.close{margin-top:12px;display:flex;gap:6px;align-items:center;justify-content:center;
color:var(--ink);background:var(--bg);border:1px solid var(--line)}button.close:hover{
border-color:var(--accent)}button.close[hidden],[hidden]{display:none}
"""

KEY_ICON = (
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="7.5" cy="15.5" '
    'r="4.5"/><path d="m10.7 12.3 9.3-9.3"/><path d="m16 7 3 3"/><path d="m19 4 2 2"/></svg>'
)

CLOSE_ICON = (
    '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 6 6 18"/>'
    '<path d="m6 6 12 12"/></svg>'
)


EYE = (
    '<svg class="on" width="16" height="16" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'
    '</svg><svg class="off" width="16" height="16" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M10.6 5.1A10 10 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-2.2 3.1"/>'
    '<path d="M6.6 6.6C3.8 8.4 2 12 2 12s3.6 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/>'
    '<path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/><path d="m2 2 20 20"/></svg>'
)


def secret_input(name: str, ident: str, label: str, focus: bool) -> str:
    """A masked input with a show/hide eye (the eye needs the page script; masked without)."""
    return (
        f'<div class="box"><input type="password" id="{ident}" name="{name}" required'
        f'{" autofocus" if focus else ""} autocomplete="off" autocapitalize="off" '
        'autocorrect="off" spellcheck="false" data-1p-ignore data-lpignore="true" data-bwignore '
        f'aria-label="{label}" placeholder="Paste or type">'
        f'<button type="button" class="eye" data-for="{ident}" aria-pressed="false" '
        f'aria-label="Show value">{EYE}</button></div>'
    )


def page(body: str, status: int = 200) -> HTMLResponse:
    text = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer"><meta name="robots" content="noindex">'
        f"<title>Secret link</title><style>{STYLE}</style></head>"
        f'<body><main class="card">{body}</main><script>{SCRIPT}</script></body></html>'
    )
    return HTMLResponse(text, status, headers=PAGE_HEADERS)


def form_page(d: SecretDrop, host: str, error: str = "") -> HTMLResponse:
    note = f'<p class="note">{html.escape(d.note)}</p>' if d.note else ""
    err = f'<p class="err">{html.escape(error)}</p>' if error else ""
    left = max(1, int((d.expires_at - now()).total_seconds() // 60))
    if d.fields:  # names are NAME-checked, safe in attributes
        inputs = "".join(
            f'<label for="f{i}"><code>{f}</code> =</label>' + secret_input(f, f"f{i}", f, i == 0)
            for i, f in enumerate(d.fields)
        )
        what = "The values are"
    else:
        inputs, what = secret_input("value", "v", "Secret value", True), "The value is"
    return page(
        f"<h1>{KEY_ICON}<span><code>{html.escape(d.name)}</code> for "
        f"{html.escape(host)}</span></h1>{note}"
        f'<form method="post" autocomplete="off">{inputs}'
        f'{err}<button type="submit">Send to the assistant</button></form>'
        f'<p class="small">Works once, closes in {left} min. {what} stored encrypted, '
        "never shown in the chat, and wiped after use.</p>"
    )


GONE = page(
    "<h1>Link not valid</h1><p>This link was used already, has expired or does not exist. "
    "Ask the assistant for a new one.</p>",
    404,
)


def open_drop(request: Request, s: Session, token: str) -> SecretDrop | None:
    if not request.app.state.drop_limit.allow(client_ip(request)):
        raise HTTPException(429, "too many attempts, try again later")
    sweep(request.app, s)
    d = s.scalar(select(SecretDrop).where(SecretDrop.token_hash == token_hash(token)))
    return d if d and d.status == "pending" else None


@router.get("/drop/{token}", response_class=HTMLResponse)
async def drop_page(token: str, request: Request, s: Session = Depends(get_db)):
    d = open_drop(request, s, token)
    if not d:
        return GONE
    return form_page(d, s.get(Host, d.host_id).name)


@router.post("/drop/{token}", response_class=HTMLResponse)
async def drop_submit(token: str, request: Request, s: Session = Depends(get_db)):
    # values are checked here, not by a form model: a 422 would echo them back
    d = open_drop(request, s, token)
    if not d:
        return GONE
    h = s.get(Host, d.host_id)
    form = await request.form()
    if d.fields:
        values = {f: v if isinstance(v := form.get(f), str) else "" for f in d.fields}
        if missing := [f for f, v in values.items() if not v]:
            return form_page(d, h.name, f"Fill in every field (missing: {', '.join(missing)}).")
        if any(len(v) > VALUE_MAX for v in values.values()):
            return form_page(d, h.name, f"Too long (max {VALUE_MAX} characters per field).")
        value = json.dumps(values)
    else:
        value = v if isinstance(v := form.get("value"), str) else ""
        if not value:
            return form_page(d, h.name, "Type the value first.")
        if len(value) > VALUE_MAX:
            return form_page(d, h.name, f"Too long (max {VALUE_MAX} characters).")
    d.ciphertext = seal(request.app.state.drop_key, d.id, value)
    d.status, d.filled_at = "filled", now()
    thread = s.get(Thread, d.thread_id) if d.thread_id else None
    if not thread or thread.host_id != h.id:
        thread = inbox(request, s, h)
    text = f"🔑 Secret <b>{html.escape(d.name)}</b> received"
    if d.fields:
        text += " (" + ", ".join(f"<code>{f}</code>" for f in d.fields) + ")"
    m = Message(
        host_id=h.id,
        direction="out",
        kind=NOTICE,
        text=text,
        html=render(text),
        reactions=[],
        created_at=now(),
        thread_id=thread.id,
    )
    s.add(m)
    tell(request.app, s, d, "received")
    publish_msg(request, m, h)
    log.warning("secret %s for %s received", d.name, h.name)
    return page(
        f"<h1>{KEY_ICON}<span>Received</span></h1><p><code>{html.escape(d.name)}</code> "
        "is with the assistant.</p>"
        f'<button type="button" class="close">{CLOSE_ICON}Close</button>'
        '<p id="closehint" class="small" hidden>You can close this tab now.</p>'
    )
