import asyncio
import mimetypes
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from . import (
    lease,
    pickup,
    routes_auth,
    routes_hooks,
    routes_node,
    routes_push,
    routes_root,
    routes_secrets,
    routes_settings,
    routes_ui,
)
from .auth import PinLock, is_https
from .core import Broker, host_json, label
from .hostinfo import MemoryCache
from .models import Host
from .push import Pusher
from .security import Guard
from .tts import Speech

ROOT = Path(__file__).resolve().parent.parent
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("audio/webm", ".webm")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("image/heif", ".heif")
mimetypes.add_type("image/avif", ".avif")
INSTALL_SCRIPT = Path(__file__).resolve().parent / "install-node.sh"
# host[:port] only, so nothing from the Host header can break out of the script's quotes
SAFE_HOST = re.compile(r"^[A-Za-z0-9.-]+(:[0-9]{1,5})?$")


def install_script(scheme: str, host: str, https: bool) -> str:
    """The node installer with this hub's URL as HUB_URL default (the placeholder stays for an odd
    Host, and the script then asks for HUB_URL)."""
    text = INSTALL_SCRIPT.read_text()
    if SAFE_HOST.match(host):
        text = text.replace("__HUB_URL__", f"{'https' if https else scheme}://{host}", 1)
    return text


# a file opened on its own (new tab) runs no scripts: an SVG with <script> stays a picture
MEDIA_CSP = (
    "default-src 'none'; img-src 'self' data:; media-src 'self'; style-src 'unsafe-inline'; sandbox"
)


class MediaFiles(StaticFiles):
    """Uploads. A PDF shows inline and only the app may frame it (its viewer); a sandbox CSP
    would block the browser's PDF viewer. Everything else gets MEDIA_CSP."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        r = super().file_response(full_path, stat_result, scope, status_code)
        if str(full_path).endswith(".pdf"):
            r.headers["Content-Disposition"] = "inline"
            r.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
            r.headers["X-Frame-Options"] = "SAMEORIGIN"
        else:
            r.headers["Content-Security-Policy"] = MEDIA_CSP
        return r


class UIFiles(StaticFiles):
    """The app. Its HTML (and sw.js) is checked with the hub on every load, so a reload always
    gets the latest build; the hashed bundles under /assets can be cached as usual."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        r = super().file_response(full_path, stat_result, scope, status_code)
        if str(full_path).endswith((".html", "sw.js")):
            r.headers["Cache-Control"] = "no-cache"
        return r


def migrate(db_url: str) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


async def watchdog(app: FastAPI, every: float = 20) -> None:
    """Publish online/offline flips and push an alert when a node goes quiet; end a busy
    session's turn when the user's message waits unpicked (pickup.check)."""
    last: dict[str, bool] = {}
    while True:
        await asyncio.sleep(every)
        with app.state.Session() as s:
            routes_root.expire(app, s)
            routes_secrets.sweep(app, s)
            pickup.check(app, s)
            for h in s.scalars(select(Host)):
                info = host_json(s, app.state.broker, h)
                was = last.get(h.name)
                if was is not None and was != info["online"]:
                    app.state.broker.publish("host", info)
                    if not info["online"]:
                        app.state.pusher.notify(
                            h.name,
                            "alert",
                            f"{label(h)} went offline",
                            "The node stopped reporting.",
                        )
                last[h.name] = info["online"]


def create_app(
    data_dir: str | None = None, static_dir: str | None = None, lease_store=None
) -> FastAPI:
    load_dotenv(os.getenv("HUB_ENV_FILE") or None)
    data = Path(data_dir or os.getenv("HUB_DATA_DIR", ROOT / "data")).resolve()
    (data / "media").mkdir(parents=True, exist_ok=True)
    data.chmod(0o700)
    db_url = f"sqlite:///{data / 'hub.db'}"
    static = Path(static_dir or os.getenv("HUB_STATIC_DIR", ROOT / "static"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        migrate(db_url)
        task = asyncio.create_task(watchdog(app))
        renew = asyncio.create_task(lease.run(lease_state)) if lease_state else None
        yield
        task.cancel()
        if renew:
            renew.cancel()

    app = FastAPI(title="agent-hub", lifespan=lifespan)
    # failover (HUB_FAILOVER=on): writes only while this host holds the R2 lease
    lease_state = None
    if lease_store is not None or lease.enabled():
        lease_state = lease.LeaseState(lease_store or lease.S3Store(), lease.holder_name())
    app.state.lease = lease_state
    # Guard (added last) runs first: host and origin checks, then the PIN lock
    app.add_middleware(PinLock)
    app.add_middleware(Guard)
    if lease_state:  # outermost: a read-only hub says "moved" before any other check
        app.add_middleware(lease.LeaseGuard, state=lease_state)
    engine = create_engine(db_url, connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _):
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")

    app.state.Session = sessionmaker(engine, expire_on_commit=False)
    app.state.broker = Broker()
    app.state.local_rules = MemoryCache()
    # the assistant's knowledge per host, and Settings-tab changes until the node fetches them
    app.state.knowledge = MemoryCache()
    app.state.knowledge_changes = MemoryCache(ttl=routes_settings.COMMAND_TTL)
    app.state.media_dir = data / "media"
    app.state.speech = Speech(data)
    app.state.pusher = Pusher(app, data)
    app.state.root_key = routes_root.load_key(data)
    # one-time secret links: the value's encryption key, and the public page's rate limit
    app.state.drop_key = routes_secrets.load_key(data)
    app.state.drop_limit = routes_secrets.RateLimit()
    routes_secrets.install_log_filter()
    app.state.pin_attempts = asyncio.Lock()  # one PIN check at a time, hub-wide
    # off (grace): nodes without an approved token still get in, so they can enroll first
    app.state.require_node_token = os.getenv("HUB_REQUIRE_NODE_TOKEN", "").lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    app.include_router(routes_auth.router)
    app.include_router(routes_ui.router)
    app.include_router(routes_node.router)
    app.include_router(routes_push.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_root.node_router)
    app.include_router(routes_root.router)
    app.include_router(routes_secrets.node_router)
    app.include_router(routes_secrets.router)
    app.include_router(routes_hooks.router)
    app.mount("/media", MediaFiles(directory=data / "media"), name="media")

    # failover standby polls this every 10 s: ok only while the DB answers
    @app.get("/healthz")
    def healthz():
        try:
            with app.state.Session() as s:
                s.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"ok": False}, 503)
        if app.state.lease is not None:
            return {"ok": True, "writer": app.state.lease.held}
        return {"ok": True}

    # no session: the script holds no secrets, and Guard still limits it to the allowed hosts
    @app.get("/install.sh", response_class=PlainTextResponse)
    async def install_sh(request: Request):
        text = install_script(
            request.url.scheme,
            request.headers.get("host", ""),
            is_https(request.url.scheme, request.headers),
        )
        return PlainTextResponse(text, headers={"Cache-Control": "no-store"})

    if static.is_dir():
        app.mount("/", UIFiles(directory=static, html=True), name="ui")
    return app


app = create_app()
