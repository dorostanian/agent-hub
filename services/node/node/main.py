"""Node daemon: hub connection, pane/subagent watcher, and the localhost API for hub-* scripts."""

import asyncio
import json
import logging
import re
import shlex
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import agents, commands, config, effort, tmux
from .formatting import format_inbound, format_photo, one_line, speakable

log = logging.getLogger("agent-hub-node")
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class NotifyIn(BaseModel):
    html: str = ""
    reply_to: int | None = None
    buttons: list[list[str]] | None = None
    form: dict | None = None
    select: dict | None = None
    voice: bool = False


class ReactIn(BaseModel):
    id: int
    emoji: str


class StatusIn(BaseModel):
    html: str = ""
    waiting: list[dict] | None = None


class PeerIn(BaseModel):
    to: str
    text: str
    reply_to: int | None = None


async def run_cmd(cmd: str, *args: str, stdin: str | None = None, timeout: float = 180) -> str:
    proc = await asyncio.create_subprocess_exec(
        *shlex.split(cmd),
        *args,
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await asyncio.wait_for(proc.communicate(stdin.encode() if stdin else None), timeout)
    if proc.returncode:
        raise RuntimeError(f"{cmd} exited {proc.returncode}: {err.decode()[-300:]}")
    return out.decode().strip()


class Node:
    def __init__(self, cfg: config.Config, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self.client = client or httpx.AsyncClient(
            base_url=f"{cfg.hub_url}/api/nodes/{quote(cfg.name)}", timeout=30
        )
        self.prefs: dict = {}
        self.tasks: set[asyncio.Task] = set()
        self.last_activity: dict = {"text": "", "at": None}
        pat = cfg.scheduled_pattern
        self.scheduled_re = re.compile(pat) if pat else None

    # inbound: hub -> agent

    async def register(self) -> None:
        body = {"commands": commands.load(self.cfg.commands_file), "features": ["effort"]}
        if self.cfg.description:
            body["description"] = self.cfg.description
        r = await self.client.post("/register", json=body)
        r.raise_for_status()
        self.prefs = r.json()["prefs"]

    async def inject(self, line: str, prefix: str = "[web] ") -> None:
        if self.cfg.inbox_log:
            stamp = datetime.now(UTC).isoformat(timespec="seconds")
            with self.cfg.inbox_log.open("a") as f:
                f.write(f"{stamp}\t{line}\n")
        else:
            await asyncio.to_thread(tmux.send_text, self.cfg.tmux_target, f"{prefix}{line}")

    async def transcribe(self, audio_url: str) -> str:
        r = await self.client.get(f"{self.cfg.hub_url}{audio_url}")
        r.raise_for_status()
        with tempfile.NamedTemporaryFile(suffix=Path(audio_url).suffix) as f:
            f.write(r.content)
            f.flush()
            try:
                return await run_cmd(self.cfg.stt_cmd, f.name) or "(empty transcript)"
            except Exception as e:  # noqa: BLE001
                log.warning("stt failed: %s", e)
                return "(transcription failed)"

    async def save_photos(self, mid: int, urls: list[str]) -> list[str]:
        """Download the message's photos into PHOTO_DIR and return their absolute paths."""
        self.cfg.photo_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for i, url in enumerate(urls, 1):
            r = await self.client.get(f"{self.cfg.hub_url}{url}")
            r.raise_for_status()
            path = self.cfg.photo_dir.resolve() / f"w{mid}-{i}{Path(url).suffix}"
            path.write_bytes(r.content)
            paths.append(str(path))
        return paths

    async def handle(self, p: dict) -> None:
        cmd, target = p.get("cmd"), self.cfg.tmux_target
        if cmd == "deliver" and p.get("kind") == "peer":
            # another assistant: hub-built `[peer <host>] [#p<id>] ...`, no [web] (not the user)
            await self.inject(one_line(p["line"]), prefix="")
        elif cmd == "deliver":
            await self.inject(format_inbound(p))
        elif cmd == "voice":
            text = await self.transcribe(p["audio_url"])
            await self.client.post(f"/messages/{p['id']}/transcript", json={"text": text})
            await self.inject(format_inbound({**p, "kind": "voice", "text": text}))
        elif cmd == "photo":
            paths = await self.save_photos(p["id"], p.get("images") or [])
            await self.inject(format_photo(p, paths))
        elif cmd == "interrupt":
            await asyncio.to_thread(tmux.interrupt, target)
        elif cmd == "raw":
            await asyncio.to_thread(tmux.send_text, target, one_line(p["text"]))
        elif cmd == "set_commands":
            commands.save(self.cfg.commands_file, p["commands"])
            await self.client.put(
                "/commands", json={"commands": commands.load(self.cfg.commands_file)}
            )
        elif cmd == "prefs":
            self.prefs = p["prefs"]
        elif cmd == "effort":
            await self.apply_effort(p.get("main"), p.get("agents"))
        else:
            log.warning("unknown command %s", cmd)

    async def apply_effort(self, main: str | None, agents_level: str | None) -> None:
        """Main level: `/effort <level>` in the session. Both levels also go to the assistant
        as `[web] [effort] main|agents <level>`; it spawns subagents at the agents level."""
        if main in effort.LEVELS and not self.cfg.inbox_log:
            pane = await asyncio.to_thread(tmux.capture, self.cfg.tmux_target)
            if tmux.is_opencode(pane):
                log.info("opencode has no /effort, main effort %s not applied", main)
            else:
                path = self.cfg.claude_settings
                before = None
                if path and path.exists():
                    before = effort.saved_levels(effort.read_settings(path))
                await asyncio.to_thread(tmux.send_text, self.cfg.tmux_target, f"/effort {main}")
                if before is not None:
                    await asyncio.to_thread(effort.keep_default, path, before)
        for scope, level in (("main", main), ("agents", agents_level)):
            if level in effort.LEVELS:
                await self.inject(f"[effort] {scope} {level}")

    async def stream_loop(self) -> None:
        backoff = 1.0
        while True:
            try:
                await self.register()
                timeout = httpx.Timeout(30, read=60)
                async with self.client.stream("GET", "/stream", timeout=timeout) as r:
                    r.raise_for_status()
                    log.info("connected to %s as %s", self.cfg.hub_url, self.cfg.name)
                    backoff = 1.0
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        p = json.loads(line[5:])
                        try:
                            await self.handle(p)
                        except Exception:
                            log.exception("handling %s failed", p.get("cmd"))
                        await self.client.post("/ack", json={"ids": [p["delivery"]]})
            except Exception as e:  # noqa: BLE001
                log.warning("hub connection lost: %s (retry in %.0fs)", e, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)

    # state: agent -> hub

    def snapshot(self) -> dict:
        try:
            pane = tmux.capture(self.cfg.tmux_target)
            state = tmux.master_state(pane)
        except Exception:  # noqa: BLE001
            pane, state = "", "unknown"
        now = tmux.pane_activity(pane) if state in ("busy", "compacting") else ""
        if state == "compacting" and not now:
            now = "Compacting…"
        scan = agents.scan(self.cfg.project_dir, pattern=self.scheduled_re)
        scan["background"] = tmux.background_tasks(pane)
        prompt = agents.INDEX.last_prompt
        kind = "scheduled" if now and agents.is_scheduled(prompt, "", self.scheduled_re) else "work"
        if now and (now, kind) != (self.last_activity["text"], self.last_activity.get("kind")):
            stamp = datetime.now(UTC).isoformat(timespec="seconds")
            self.last_activity = {"text": now, "at": stamp, "kind": kind}
        return {
            "master_state": state,
            "activity": {"now": now, "kind": kind, "last": self.last_activity},
            "agents": scan,
        }

    async def watch_loop(self) -> None:
        last, last_post = None, 0.0
        while True:
            try:
                snap = await asyncio.to_thread(self.snapshot)
                if snap != last:
                    (await self.client.post("/state", json=snap)).raise_for_status()
                    last, last_post = snap, time.monotonic()
                elif time.monotonic() - last_post > 15:
                    await self.client.post("/heartbeat")
                    last_post = time.monotonic()
            except Exception as e:  # noqa: BLE001
                log.debug("state push failed: %s", e)
                last = None
            await asyncio.sleep(self.cfg.poll_seconds)

    # outbound: hub-* scripts -> hub

    async def notify(self, body: NotifyIn) -> dict:
        r = await self.client.post("/messages", json=body.model_dump(exclude={"voice"}))
        if r.is_error:
            raise HTTPException(r.status_code, r.text)
        m = r.json()
        if body.voice or self.prefs.get("voice_replies"):
            task = asyncio.create_task(self.speak(m["id"], body.html))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        return m

    async def speak(self, mid: int, html: str) -> None:
        text = speakable(html)
        if not text or not self.cfg.tts_cmd:
            return
        try:
            path = Path((await run_cmd(self.cfg.tts_cmd, stdin=text)).splitlines()[-1])
            with path.open("rb") as f:
                await self.client.post(
                    f"/messages/{mid}/audio", files={"file": (path.name, f, "audio/mp4")}
                )
            path.unlink(missing_ok=True)
        except Exception as e:  # noqa: BLE001
            log.warning("tts failed: %s", e)

    def local_api(self) -> FastAPI:
        api = FastAPI(title="agent-hub node")

        @api.middleware("http")
        async def local_only(request: Request, call_next):
            """Refuse other Host names (DNS rebinding from a web page) and cross-site posts."""
            host = request.headers.get("host", "").rsplit(":", 1)[0]
            site = request.headers.get("sec-fetch-site", "none")
            if host not in LOCAL_HOSTS or site not in ("none", "same-origin"):
                return PlainTextResponse("forbidden", 403)
            return await call_next(request)

        @api.get("/health")
        async def health():
            return {"name": self.cfg.name, "hub": self.cfg.hub_url, "prefs": self.prefs}

        @api.post("/notify")
        async def notify(body: NotifyIn):
            return await self.notify(body)

        async def forward(method: str, path: str, body: BaseModel) -> dict:
            r = await self.client.request(method, path, json=body.model_dump())
            if r.is_error:
                raise HTTPException(r.status_code, r.text)
            return r.json()

        @api.post("/react")
        async def react(body: ReactIn):
            return await forward("POST", "/react", body)

        @api.post("/status")
        async def status(body: StatusIn):
            return await forward("PUT", "/status", body)

        @api.post("/peer")
        async def peer(body: PeerIn):
            return await forward("POST", "/peer", body)

        @api.get("/hosts")
        async def hosts():
            r = await self.client.get(f"{self.cfg.hub_url}/api/hosts")
            if r.is_error:
                raise HTTPException(r.status_code, r.text)
            return r.json()

        return api

    async def run(self) -> None:
        server = uvicorn.Server(
            uvicorn.Config(
                self.local_api(), host="127.0.0.1", port=self.cfg.port, log_level="warning"
            )
        )
        await asyncio.gather(server.serve(), self.stream_loop(), self.watch_loop())


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(Node(config.load()).run())


if __name__ == "__main__":
    main()
