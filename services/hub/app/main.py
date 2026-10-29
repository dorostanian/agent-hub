import asyncio
import mimetypes
import os
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from . import routes_auth, routes_node, routes_push, routes_settings, routes_ui
from .auth import PinLock
from .core import Broker, host_json
from .hostinfo import MemoryCache
from .models import Host
from .push import Pusher
from .security import Guard
from .tts import Speech

ROOT = Path(__file__).resolve().parent.parent
mimetypes.add_type("audio/mp4", ".m4a")
mimetypes.add_type("audio/webm", ".webm")


def migrate(db_url: str) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


async def watchdog(app: FastAPI, every: float = 20) -> None:
    """Publish online/offline flips and push an alert when a node goes quiet."""
    last: dict[str, bool] = {}
    while True:
        await asyncio.sleep(every)
        with app.state.Session() as s:
            for h in s.scalars(select(Host)):
                info = host_json(s, app.state.broker, h)
                was = last.get(h.name)
                if was is not None and was != info["online"]:
                    app.state.broker.publish("host", info)
                    if not info["online"]:
                        app.state.pusher.notify(
                            h.name, "alert", f"{h.name} went offline", "The node stopped reporting."
                        )
                last[h.name] = info["online"]


def create_app(data_dir: str | None = None, static_dir: str | None = None) -> FastAPI:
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
        yield
        task.cancel()

    app = FastAPI(title="agent-hub", lifespan=lifespan)
    # Guard (added last) runs first: host and origin checks, then the PIN lock
    app.add_middleware(PinLock)
    app.add_middleware(Guard)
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
    app.mount("/media", StaticFiles(directory=data / "media"), name="media")

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True), name="ui")
    return app


app = create_app()
