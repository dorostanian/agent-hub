"""Node daemon: hub connection, pane/subagent watcher, and the localhost API for hub-* scripts."""

import asyncio
import html
import json
import logging
import mimetypes
import os
import re
import secrets
import shlex
import subprocess
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from . import (
    account,
    agent_hook,
    agents,
    commands,
    config,
    connectors,
    copilot,
    daycap,
    effort,
    info,
    job_schedule,
    job_settings,
    knowledge,
    later,
    providers,
    restart,
    root_helper,
    statusline,
    sysstat,
    tmux,
    usage_stats,
    watchdog,
    work,
)
from .formatting import (
    COMPACT_HINT,
    context_lines,
    context_tag,
    format_inbound,
    format_photo,
    one_line,
    speakable,
)

log = logging.getLogger("agent-hub-node")
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
# docker containers (the task app's reminders) reach the node by this name, for /notify only
DOCKER_HOST = "host.docker.internal"
# seconds the hub keeps a knowledge listing (and this node keeps it current)
KNOWLEDGE_WATCH = 600
# a typed message counts as taken once its tag shows in the transcript (or above the prompt box)
# within this time; the TUI sometimes drops one, so it is typed again, at most DELIVERY_RETRIES
# times and only when the input box is empty (2026-11-15: queued messages were typed 3 times)
CONFIRM_SECONDS = 4.0
CONFIRM_POLL = 0.25
DELIVERY_RETRIES = 1
TAG = re.compile(r"\[#[wp]\d+\]")
RUN_TAG = re.compile(r"\s*\[(?:model|effort) [^\[\]]*\]")
# Longer messages go to a file and the pane gets one short line pointing at it: the agent CLI
# folds a long typed message into a paste, and the delivery check then never finds it.
LONG_CHARS = 1000
# CPU and memory of this machine go to the hub this often
SYSTEM_SECONDS = 30
USAGE_STATS_SECONDS = 600  # transcript scan for usage_stats, reused between pushes
# hub-notify --file: the hub's limit, checked here before anything is sent
MAX_FILE_BYTES = 25 * 1024 * 1024
# a --file read that takes longer gives up: it runs off the event loop, since a read can hang
# (macOS privacy prompt on ~/Documents, a cloud file not downloaded) and froze the node
FILE_READ_SECONDS = 60
# the pane is checked for a usage limit (backup account switch) this often
ACCOUNT_SECONDS = 10
# connector health (MCP servers, CLIs, connectors file) is checked and sent this often
CONNECTORS_SECONDS = 30 * 60
# thread context (2026-10-30): a user message in a thread gets the thread's note and latest
# messages when the one before it went to another thread (or none since the node started), or
# when this thread was quiet for CONTEXT_GAP seconds
CONTEXT_GAP = 30 * 60
CONTEXT_MESSAGES = 6
# background sorting (2026-11-01; 2026-11-05: the hub files a message with no topic in the
# host's Inbox thread, the app has no All tab). Every SORT_SECONDS, while the
# session is idle, the node looks for messages still in the Inbox SORT_GRACE after they arrived
# (the assistant sorts a typed one with its reply before that) and asks the assistant to file
# them with `[web] [threads] sort ...`. Each message is asked about once per node run.
SORT_SECONDS = 15 * 60
SORT_GRACE = 10 * 60
# a message the pane cannot take (tmux session gone, send-keys failed) is kept, with the ones
# after it, and typed in order once the agent's prompt box is back: tried every RETRY_FIRST
# seconds, doubling up to RETRY_MAX. Its hub delivery is acked only then, so a node restart loses
# nothing. The user gets one alert per message still waiting after ALERT_AFTER (2026-11-01: three
# messages were dropped while the session was down after a restart).
RETRY_FIRST = 2.0
RETRY_MAX = 30.0
ALERT_AFTER = 120
# user and peer messages are each taken in their own task, so Stop and other commands never wait
# for a voice transcript, a download or the typing check (2026-11-02, w4256). They still go into
# the pane in the order sent, but one waits at most ORDER_WAIT seconds for the one before it.
MESSAGE_CMDS = ("deliver", "voice", "photo", "file")
ORDER_WAIT = 5.0
# seconds after a restart to check that the resumed agent CLI is still running
RESTART_CHECK = 15
# unstick: time for the CLI to end the turn after Escape before reading the input box
UNSTICK_SETTLE = 1.5
# a message still not taken after the retries: Escape ends a stuck turn and it goes in once more;
# still not taken, the session restarts (same chat) and it is typed again from the backlog, at
# most one such restart per RECOVER_GAP seconds (2026-11-24 w33802/w33805: the idle pane took no
# input, both were lost)
RECOVER_GAP = 15 * 60
# user [web] messages typed into the session and not yet replied to by id: /notify returns them
# so hub-notify warns on a post without a reply id (w57946); older ones count no more
OPEN_TTL = 60 * 60


class Unconfirmed(Exception):
    """deliver(recover=True): the message is not in the transcript after the Escape step."""

    def __init__(self, tag: str) -> None:
        super().__init__(tag)
        self.tag = tag


class RestartIn(BaseModel):
    fresh: bool = False
    check: bool = False


class NotifyIn(BaseModel):
    html: str = ""
    reply_to: int | None = None
    buttons: list[list[str]] | None = None
    form: dict | None = None
    select: dict | None = None
    items: list[dict] | None = None
    voice: bool = False
    # an action for the user (hub-notify --action), with an optional ISO deadline
    action: bool = False
    due: str | None = None
    # hub-notify --thread: a thread id, or a title the hub finds or creates
    thread: int | None = None
    thread_title: str | None = None
    # hub-notify --file: absolute paths on this machine, uploaded to the message
    files: list[str] = []


class ReactIn(BaseModel):
    id: int
    emoji: str


class DoneIn(BaseModel):
    id: int


class ProgressIn(BaseModel):
    id: int
    text: str
    name: str | None = None


class StatusIn(BaseModel):
    html: str = ""
    waiting: list[dict] | None = None


class PeerIn(BaseModel):
    to: str
    text: str
    reply_to: int | None = None


class ThreadIn(BaseModel):
    title: str
    ids: list[int] = []


class TitleIn(BaseModel):
    title: str


class IdsIn(BaseModel):
    ids: list[int]


class MergeIn(BaseModel):
    into: int


class WorkIn(BaseModel):
    title: str
    prompt: str
    reply_to: int | None = None


class LaterIn(BaseModel):
    when: str
    prompt: str


class FactIn(BaseModel):
    """hub-knowledge set: fields left out keep their current value."""

    file: str
    name: str | None = None
    description: str | None = None
    type: str | None = None
    title: str | None = None
    hook: str | None = None
    section: str | None = None
    body: str | None = None


class FileIn(BaseModel):
    file: str


class NoteIn(BaseModel):
    note: str


class SummaryIn(BaseModel):
    summary: str


class ArchiveIn(BaseModel):
    before: int = 0
    restore: bool = False


class PinIn(BaseModel):
    text: str = ""
    title: str = ""
    message_id: int | None = None


class PinEditIn(BaseModel):
    text: str | None = None
    title: str | None = None


class RootIn(BaseModel):
    action: str
    reason: str = ""
    reply_to: int | None = None


def secret_line(p: dict) -> str:
    """The hub's word on a secret link (never the value): `[secret NAME] received ...`."""
    name, state = str(p.get("name")), str(p.get("state"))
    where = f" (t{p['thread_id']})" if p.get("thread_id") else ""
    if state == "received":
        if fields := p.get("fields"):
            names = ", ".join(map(str, fields))
            return (
                f"[secret {name}] received{where}: fields {names}; continue with "
                f"hub-secret use {name} -- <cmd> (each field is its own env var)"
            )
        return f"[secret {name}] received{where}: continue with hub-secret use {name} -- <cmd>"
    return f"[secret {name}] {state}{where}: the link closed unused; hub-secret request again"


class SecretAskIn(BaseModel):
    name: str
    note: str = ""
    ttl: int = 15
    thread_id: int | None = None
    fields: list[str] | None = None


class SecretTakeIn(BaseModel):
    keep: bool = False


class CheckAddIn(BaseModel):
    texts: list[str]
    message_id: int | None = None
    kind: str | None = None


class CheckEditIn(BaseModel):
    text: str | None = None
    status: str | None = None
    done: bool | None = None
    blocked: str | None = None
    kind: str | None = None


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


def expired(p: dict, now: datetime | None = None) -> bool:
    """A command with `ttl` seconds from `at` (hub time) that is too old to act on."""
    ttl, at = p.get("ttl"), p.get("at")
    if not ttl or not isinstance(at, str):
        return False
    try:
        sent = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if sent.tzinfo is None:
        sent = sent.replace(tzinfo=UTC)
    return (now or datetime.now(UTC)) - sent > timedelta(seconds=ttl)


def read_upload(path: Path) -> bytes:
    """A hub-notify --file, checked and read whole; blocking, so run it in a thread."""
    if not path.is_file():
        raise HTTPException(400, f"not a file: {path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise HTTPException(413, f"{path.name} is larger than 25 MB")
    return path.read_bytes()


async def sse_lines(r: httpx.Response):
    """Stream lines split on \\n only: aiter_lines also splits on U+2028 and the like, which
    the hub's JSON can carry raw inside a message text."""
    buf = ""
    async for chunk in r.aiter_text():
        *lines, buf = (buf + chunk).split("\n")
        for line in lines:
            yield line.rstrip("\r")


def hub_token(path: Path) -> str:
    """This node's random hub token: read, or created on first start (owner-only file). The hub
    keeps only its hash, once approved in the app."""
    if path.exists():
        return path.read_text().strip()
    path.parent.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token + "\n")
    return token


class Node:
    def __init__(self, cfg: config.Config, client: httpx.AsyncClient | None = None):
        self.cfg = cfg
        self.client = client or httpx.AsyncClient(
            base_url=f"{cfg.hub_url}/api/nodes/{quote(cfg.name)}", timeout=30
        )
        # sent on every hub request (also media downloads); "approved" once the app said yes
        self.enrolled: str | None = None
        self.enroll_at = 0.0
        if cfg.token_file:
            self.client.headers["Authorization"] = f"Bearer {hub_token(cfg.token_file)}"
        self.prefs: dict = {}
        # `--model`/`--effort` the hub's Settings want for the Claude main session: every restart
        # starts claude with them, a typed `/model` or `/effort` only lasts until the next one
        self.main_flags: dict[str, str] = {}
        self.tasks: set[asyncio.Task] = set()
        self.last_activity: dict = {"text": "", "at": None}
        pat = cfg.scheduled_pattern
        self.scheduled_re = re.compile(pat) if pat else None
        self.caps: dict = {}
        self.usage = info.UsageProbe()
        self.collecting: set[str] = set()
        self.info_pushed = 0.0
        # connectors switched from the app: name -> (when, off before); applied on session restart
        self.connector_changes: dict[str, tuple[float, bool]] = {}
        # the listing is re-sent on file changes while the app looked at it lately
        self.knowledge_until = 0.0
        self.knowledge_sig: tuple | None = None
        # backup account: switch state (kept across node restarts) and what goes to the hub
        self.account = account.load(cfg.account_state)
        self.account_info: dict | None = None
        self.stats: dict | None = None
        self.usage_stats_at = float("-inf")
        # thread context: the thread of the last user message typed, and when each got one
        self.last_thread: int | None = None
        self.thread_at: dict[int, float] = {}
        # background sorting: the newest message id the assistant was asked to file
        self.sort_after = 0
        # a compaction was seen: the rules are read again once it ends (see after_compact)
        self.compacted = False
        # that compaction was over the daily cap: no rules re-read after it
        self.capped = False
        # messages waiting for the pane, oldest first (see RETRY_FIRST), and the message
        # deliveries taken (id -> acked): the hub sends unacked ones again on reconnect, never
        # type them twice; an acked one is only acked again (that ack may have been lost)
        self.backlog: list[dict] = []
        self.watchdog = watchdog.Watchdog()
        self.taken: dict[int, bool] = {}
        self.draining = False
        # when deliver() last restarted the session for a message it could not get in
        self.recovered: float | None = None
        # (line, prefix) of messages alerted as maybe not reached, typed again by missed_tick
        self.missed: list[tuple[str, str]] = []
        # the task of the message taken last (see ORDER_WAIT)
        self.last_message: asyncio.Task | None = None
        # what changes the master's last activity even when its text stays the same: each
        # reply and each new busy turn (opencode shows the same tool line for minutes)
        self.activity_mark = 0
        # {message id: time typed} of user [web] messages not yet replied to (see OPEN_TTL)
        self.open_requests: dict[int, float] = {}
        self.activity_key: tuple | None = None
        self.last_state = ""
        # hub-work jobs (opencode run processes), off without a work dir
        self.work = work.Jobs(cfg.work_dir, self.job_context) if cfg.work_dir else None
        # root helper answers handled this run (the hub resends unacked ones on reconnect)
        self.root_seen: set[int] = set()

    def spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    # inbound: hub -> agent

    async def enroll(self) -> None:
        """Ask the hub to approve this node's token (once; a no-op when approved). Older hubs
        (404) and errors are only logged: until the hub requires tokens, the node works without."""
        if not self.cfg.token_file or self.enrolled == "approved":
            return
        self.enroll_at = time.monotonic()
        try:
            r = await self.client.post("/enroll")
        except httpx.HTTPError as e:
            log.warning("enroll failed: %s", e)
            return
        if r.status_code == 404:
            self.enrolled = "approved"  # hub without node tokens
            return
        state = r.json().get("state") if r.is_success else f"error {r.status_code}"
        if state != self.enrolled:
            hint = " (approve it in the app or with `task device:approve` on the hub)"
            log.warning("hub token: %s%s", state, hint if state == "pending" else "")
        self.enrolled = state

    async def register(self) -> None:
        body = {"commands": commands.load(self.cfg.commands_file), "features": ["effort", "info"]}
        if self.cfg.description:
            body["description"] = self.cfg.description
        self.caps = await asyncio.to_thread(self.capabilities)
        if self.caps["agent"] not in ("claude", "codex", "copilot"):
            body["features"] = ["info"]
        body["capabilities"] = self.caps
        r = await self.client.post("/register", json=body)
        r.raise_for_status()
        self.prefs = r.json()["prefs"]
        await self.apply_jobs(r.json().get("jobs"))
        levels = r.json().get("effort")  # an older hub sends none
        if isinstance(levels, dict):
            await self.apply_effort(
                levels.get("main"),
                levels.get("agents"),
                levels.get("codex"),
                levels.get("claude"),
                levels.get("copilot"),
                levels.get("max_agents"),
                announce=False,
            )

    def shorten(self, text: str) -> str:
        """The text itself, or for a long one: its tag line plus the file holding the full text."""
        if len(text) <= LONG_CHARS:
            return text
        m = TAG.search(text)
        head = text[: m.end()] if m else text[:60]
        if m:  # keep the composer's leading run tags: the hook reads them from this line
            while r := RUN_TAG.match(text, len(head)):
                head = text[: r.end()].rstrip()
        name = m.group(0)[2:-1] if m else datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
        path = self.cfg.photo_dir.parent / "long" / f"{name}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return f"{head} (long message, {len(text)} chars: read {path})"

    def context_due(self, tid: int | None, now: float) -> bool:
        """Whether a user message in thread `tid` (None: no thread) gets the thread's context;
        it becomes the last one typed either way."""
        due = tid is not None and (
            tid != self.last_thread or now - self.thread_at[tid] > CONTEXT_GAP
        )
        self.last_thread = tid
        if tid is not None:
            self.thread_at[tid] = now
        return due

    async def thread_line(self, p: dict, build) -> str:
        """build(p), with the thread's context tag when due (see CONTEXT_GAP). A tag that would
        make the line long goes to long/w<id>-context.txt and the line points at it."""
        t = p.get("thread")
        tid = t.get("id") if isinstance(t, dict) else None
        if not self.context_due(tid, time.monotonic()):
            return build(p)
        try:
            params = {"before": p["id"], "limit": CONTEXT_MESSAGES}
            r = await self.client.get(f"/threads/{tid}/context", params=params, timeout=5)
            r.raise_for_status()
            lines = context_lines(r.json())
        except Exception as e:  # noqa: BLE001
            log.warning("context of t%s failed: %s", tid, e)
            return build(p)
        if not lines:
            return build(p)
        line = build({**p, "context": context_tag(tid, " ↵ ".join(lines))})
        if len(line) + len("[web] ") <= LONG_CHARS:
            return line
        path = self.cfg.photo_dir.parent / "long" / f"w{p['id']}-context.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join([f"[context t{tid}: {one_line(t.get('title') or '')}]", *lines]))
        return build({**p, "context": context_tag(tid, f"read {path}")})

    async def sort_unsorted(self, now: datetime | None = None) -> None:
        """Ask the assistant to file the messages still in the Inbox SORT_GRACE after they
        arrived, the ones it was not asked about yet (see SORT_SECONDS)."""
        params = {"after": self.sort_after, "limit": 500}
        r = await self.client.get("/threads/unsorted", params=params, timeout=10)
        if r.status_code == 404:  # older hub
            return
        r.raise_for_status()
        cutoff = (now or datetime.now(UTC)) - timedelta(seconds=SORT_GRACE)
        due = [m for m in r.json() if datetime.fromisoformat(m["created_at"]) <= cutoff]
        if not due:
            return
        first, self.sort_after = due[0]["id"], due[-1]["id"]
        await self.inject(
            f"[threads] sort: {len(due)} in Inbox, w{first} to w{self.sort_after} "
            f"(hub-thread unsorted --after w{first - 1})"
        )

    async def after_compact(self, state: str) -> None:
        """A compaction summarizes the rules read at boot away (relaying subagent progress, ...):
        once it ends and the session is idle, it is asked to read them again, like the app's
        Reload rules."""
        if state == "compacting":
            if not self.compacted:
                self.compacted = True
                self.capped = not await self.take_daily("compaction")
        elif self.compacted and state == "idle":
            self.compacted = False
            if self.capped:
                log.warning("daily cap: rules re-read after a compaction skipped")
            else:
                await self.inject("[rules] re-read")

    async def take_daily(self, kind: str) -> bool:
        """Count a compaction or fresh restart against the daily cap (daycap); over it, log and
        alert the user once a day. True when within the cap (or no state dir)."""
        d = self.cfg.state_dir
        if not d or await asyncio.to_thread(daycap.take, d, kind):
            return True
        log.warning("daily cap: %s over %d/day", kind, daycap.LIMIT)
        if await asyncio.to_thread(daycap.alert_due, d):
            msg = (
                f"⚠️ <b>Compact cap reached</b>\n• {daycap.LIMIT} compactions/restarts today\n"
                "• No more restarts, /compact or rules re-reads until tomorrow"
            )
            await self.report("post", "/messages", json={"html": msg})
        return False

    async def sweep_tick(self, state: str) -> None:
        """The checklist sweep, typed by the node at most once a day (last-sweep), when idle."""
        d = self.cfg.state_dir
        if not d or self.backlog or (state != "idle" and not self.cfg.inbox_log):
            return
        if await asyncio.to_thread(daycap.sweep_due, d):
            await self.inject("[checklist] sweep")

    async def inject(self, line: str, prefix: str = "[web] ") -> None:
        if self.cfg.inbox_log:
            stamp = datetime.now(UTC).isoformat(timespec="seconds")
            with self.cfg.inbox_log.open("a") as f:
                f.write(f"{stamp}\t{line}\n")
        else:
            text = self.shorten(f"{prefix}{line}")
            await asyncio.to_thread(tmux.send_text, self.cfg.tmux_target, text)

    def provider(self, pane: str | None = None) -> str:
        if pane is not None and not self.cfg.assistant_dir:
            return tmux.provider(pane)
        try:
            start = tmux.pane_process(self.cfg.tmux_target)[2]
            if name := providers.command_provider(start):
                return name
        except Exception:
            pass
        return tmux.provider(self.pane() if pane is None else pane)

    async def switch_provider(self, name: str) -> None:
        directory = self.cfg.assistant_dir
        try:
            if not directory or self.cfg.inbox_log:
                raise ValueError("Provider switching requires a local assistant session")
            fresh = providers.command(name, directory)
            pid, cwd, start = await asyncio.to_thread(tmux.pane_process, self.cfg.tmux_target)
            current = self.provider()
            if current == name:
                return
            state = providers.load(directory)
            saved = state.setdefault("commands", {})
            if current == "opencode":  # its main chat, never a hub-work job's session
                env = self.session_env(start)
                sid = await asyncio.to_thread(
                    restart.opencode_session, work.opencode_bin(), cwd, env
                )
            elif current == "copilot":
                sid = self.copilot_sid(restart.start_argv(start), [pid, *tmux.children(pid)])
            else:
                sid = restart.session_id(self.cfg.claude_sessions, [pid, *tmux.children(pid)])
            saved[current] = restart.resume_argv(restart.start_argv(start), sid)
            argv = saved.get(name) or fresh
            if name == "claude":
                argv = restart.with_flags(argv, self.main_flags)
            if name == "codex":
                argv = providers.codex_options(argv, state.get("codex_settings", {}))
            if name == "copilot":
                settings = state.get("copilot_settings", {})
                argv = copilot.options(argv, settings)
                home = copilot.home_of(argv) or copilot.home(directory)
                await asyncio.to_thread(copilot.write_settings, home, settings)
            await asyncio.to_thread(tmux.respawn, self.cfg.tmux_target, cwd, shlex.join(argv))
            state.update(active=name, command=shlex.join(argv))
            providers.save(directory, state)
            self.account_info = None
            await self.register()
            await self.push_info(["host"])
            self.spawn(self.check_restarted())
        except Exception as e:
            await self.report(
                "post",
                "/messages",
                json={"html": f"⚠️ Provider switch failed: {html.escape(str(e)[:200])}"},
            )

    def copilot_home(self, argv: list[str] | None = None) -> Path:
        """The COPILOT_HOME of the pane's copilot: its env prefix, else the hub's own home."""
        if argv is None:
            try:
                argv = restart.start_argv(tmux.pane_process(self.cfg.tmux_target)[2])
            except Exception:  # noqa: BLE001
                argv = []
        if found := copilot.home_of(restart.agent_argv(argv)):
            return found
        if self.cfg.assistant_dir:
            return self.cfg.assistant_dir / ".copilot"
        return Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot")

    def copilot_sid(self, argv: list[str], pids: list[int]) -> str | None:
        return copilot.session_id(self.copilot_home(argv), pids)

    def copilot_events(self) -> list[dict]:
        """The newest events of the pane's Copilot session transcript."""
        try:
            pid, _, start = tmux.pane_process(self.cfg.tmux_target)
            pids = [pid, *tmux.children(pid)]
            home = self.copilot_home(restart.start_argv(start))
        except Exception:  # noqa: BLE001
            return []
        return copilot.events(copilot.transcript(home, pids))

    def session_env(self, start: str = "") -> dict:
        """The environment the agent CLI in the pane got: tmux's global and session env, then
        the `K=v` prefix of the pane's start command."""
        try:
            env = tmux.environment(self.cfg.tmux_target)
        except Exception:  # noqa: BLE001
            env = dict(os.environ)
        try:
            argv = restart.start_argv(start) if start else []
        except ValueError:
            argv = []
        for a in restart.agent_argv(argv):
            if restart.agent_name([a]):
                break
            if "=" in a and not a.startswith("-"):
                key, value = a.split("=", 1)
                env[key] = value
        return env

    def job_context(self) -> tuple[str, dict]:
        """(cwd, env) of the main session, for a hub-work job."""
        cwd, start = "", ""
        try:
            _, cwd, start = tmux.pane_process(self.cfg.tmux_target)
        except Exception:  # noqa: BLE001
            pass
        cwd = cwd or os.path.expanduser(self.assistant_env()["ASSISTANT_CWD"])
        return cwd, self.session_env(start)

    async def work_tick(self) -> None:
        """hub-work progress; a job that ended done or failed is typed into the session through
        send(), like a user message (order, retries)."""
        if not self.work:
            return
        for job, line in await asyncio.to_thread(self.work.tick):
            self.spawn(self.send({"id": job.get("reply_to"), "delivery": None}, line, ""))

    async def later_tick(self, state: str) -> None:
        """Type the hub-later prompts whose time came, oldest first; each leaves later.json only
        once typed, so one the pane could not take (no session, messages still waiting) is
        typed on a later round, after a node restart too."""
        path = self.cfg.later_file
        if not path or self.backlog or (state == "unknown" and not self.cfg.inbox_log):
            return
        for item in await asyncio.to_thread(later.due, path):
            await self.inject(later.line(item), "")
            await asyncio.to_thread(later.cancel, path, item["id"])

    async def idle_tick(self, state: str) -> None:
        """The idle watchdog (see watchdog.py): one nudge when main sits idle with work pending."""
        if self.backlog or not self.cfg.assistant_dir:
            return
        line = await asyncio.to_thread(
            self.watchdog.due, state, time.monotonic(), self.pending_work
        )
        if line:
            await self.inject(line)

    def pending_work(self) -> list[str]:
        running = len(agent_hook.running(self.cfg.assistant_dir, time.time()))
        path = self.session_file()
        entries = agents.read_tail(path) if path else []
        return watchdog.reasons(entries, running)

    def session_file(self) -> Path | None:
        """The transcript of the pane's agent CLI process, else the newest one."""
        if self.provider() != "claude":
            return None
        sid = None
        if self.cfg.claude_sessions:
            try:
                pid = tmux.pane_process(self.cfg.tmux_target)[0]
                sid = restart.session_id(self.cfg.claude_sessions, [pid, *tmux.children(pid)])
            except Exception:  # noqa: BLE001
                sid = None
        if sid and (path := self.cfg.project_dir / f"{sid}.jsonl").exists():
            return path
        return agents.newest_session(self.cfg.project_dir)

    def watch_point(self) -> tuple[Path, int] | None:
        """Where new transcript lines will start, or None when a message cannot be confirmed
        (no Claude transcript, opencode)."""
        path = self.session_file()
        if not path:
            return None
        try:
            if tmux.is_opencode(tmux.capture(self.cfg.tmux_target)):
                return None
            return path, path.stat().st_size
        except Exception:  # noqa: BLE001
            return None

    async def confirmed(self, path: Path, offset: int, needle: str, tag: str) -> tuple[bool, str]:
        """Poll the transcript and the pane (queued above the prompt box) for the message.
        Returns (taken, text in the input box)."""
        deadline = time.monotonic() + CONFIRM_SECONDS
        while True:
            await asyncio.sleep(CONFIRM_POLL)
            found, offset = await asyncio.to_thread(agents.find_message, path, offset, needle)
            pane = await asyncio.to_thread(self.pane)
            if found or tmux.queued_visible(pane, tag):
                return True, ""
            if time.monotonic() >= deadline:
                return False, tmux.input_line(pane)

    async def deliver(
        self, mid: int, line: str, prefix: str = "[web] ", recover: bool = False
    ) -> None:
        """Type a tagged message, confirm the agent CLI took it (retype if it was dropped) and
        tell the hub: seen, or an alert to the user when it never arrived. `recover`: one more
        attempt after Escape (see RECOVER_GAP), then Unconfirmed instead of the alert."""
        text = self.shorten(f"{prefix}{line}")
        m = TAG.search(text)
        point = None if self.cfg.inbox_log or not m else await asyncio.to_thread(self.watch_point)
        if not point:
            await self.inject(line, prefix)
            return
        tag = m.group(0)
        needle = text[: m.end()]
        target, box = self.cfg.tmux_target, ""
        tries = DELIVERY_RETRIES + 1 + recover
        for attempt in range(tries):
            if recover and attempt == tries - 1:
                log.info("%s not taken: Escape, then once more", tag)
                await asyncio.to_thread(tmux.interrupt, target)
                await asyncio.sleep(UNSTICK_SETTLE)
                box = tmux.input_line(await asyncio.to_thread(self.pane))
            if tag in box:
                # still in the input box: only Enter, typing again would double it
                await asyncio.to_thread(tmux.send_key, target, "Enter")
            elif attempt and box.strip():
                # something else in the box: uncertain, never type over it
                log.info("%s input box not empty, not typed again", tag)
                if recover and attempt < tries - 1:
                    continue
                break
            else:
                await asyncio.to_thread(tmux.send_text, target, text)
            # every check reads the transcript from where it was before the first typing, so a
            # late logged (queued) message still counts; a new transcript (restart) from its end
            ok, box = await self.confirmed(*point, needle, tag)
            if ok:
                await self.report("post", f"/messages/{mid}/seen")
                return
            log.info("%s not in the transcript yet (attempt %d)", tag, attempt + 1)
            now = await asyncio.to_thread(self.watch_point)
            if now and now[0] != point[0]:
                point = now
        if recover:
            raise Unconfirmed(tag)
        await self.unreached(mid, tag, line, prefix)

    async def unreached(self, mid: int, tag: str, line: str, prefix: str) -> None:
        """Alert the user that the message may not have reached the assistant, and keep it so
        missed_tick types it again once the session is idle (2026-11-29 w49022: the user had to
        type "pick up the unhandled messages")."""
        log.warning("%s may not have reached the assistant", tag)
        alert = f"⚠️ {html.escape(tag[1:-1])} may not have reached the assistant"
        await self.report("post", "/messages", json={"html": alert, "reply_to": mid})
        self.missed.append((line, prefix))

    async def missed_tick(self, state: str) -> None:
        """Type the messages unreached() kept, once each, as `[missed]`, when the session is idle
        and nothing else waits for the pane."""
        if not self.missed or self.backlog or state != "idle":
            return
        missed, self.missed = self.missed, []
        for line, prefix in missed:
            await self.inject(f"[missed] {line}", prefix)

    async def send(self, p: dict, line: str, prefix: str = "[web] ") -> None:
        """deliver() a user or peer message, or keep it for later (see RETRY_FIRST) when the pane
        cannot take it or older ones still wait. Not taken even after Escape: restart the session
        and type it again from the backlog (see RECOVER_GAP)."""
        lost = None
        if not self.backlog:
            try:
                await self.deliver(p["id"], line, prefix, recover=True)
                return
            except subprocess.CalledProcessError as e:
                log.warning("message %s not typed, kept: %s", p["id"], (e.stderr or "").strip())
            except Unconfirmed as e:
                ref = html.escape(e.tag[1:-1])
                gap = self.recovered is not None and time.monotonic() - self.recovered < RECOVER_GAP
                if gap:
                    await self.unreached(p["id"], e.tag, line, prefix)
                    return
                lost = ref
        m = TAG.search(f"{prefix}{line}")
        tag = m.group(0)[1:-1] if m else f"message {p['id']}"
        self.backlog.append(
            {
                "delivery": p.get("delivery"),
                "id": p["id"],
                "tag": tag,
                "line": line,
                "prefix": prefix,
                "since": time.monotonic(),
                "alerted": False,
            }
        )
        if lost:
            # kept first, so later messages wait behind it and drain() types it once (no recover)
            self.recovered = time.monotonic()
            log.warning("%s not taken after Escape: restarting the session", lost)
            notice = f"⚠️ {lost} did not reach the assistant: session restarted, typing it again"
            await self.report("post", "/messages", json={"html": notice})
            await self.restart()
        if not self.draining:
            self.draining = True
            self.spawn(self.drain())

    async def drain(self) -> None:
        """Type the kept messages in order once the agent's prompt box is back, ack each hub
        delivery when typed, and alert the user once about each that waited ALERT_AFTER."""
        delay = RETRY_FIRST
        try:
            while self.backlog:
                await asyncio.sleep(delay)
                delay = min(delay * 2, RETRY_MAX)
                pane = await asyncio.to_thread(self.pane)
                while self.backlog and (
                    "❯" in pane or tmux.is_codex(pane) or tmux.is_opencode(pane)
                ):
                    m = self.backlog[0]
                    try:
                        await self.deliver(m["id"], m["line"], m["prefix"])
                    except Exception as e:  # noqa: BLE001
                        log.info("%s still not typed: %s", m["tag"], e)
                        break
                    self.backlog.pop(0)
                    delay = RETRY_FIRST
                    if m["delivery"] is not None:
                        await self.ack(m["delivery"])
                for m in self.backlog:
                    if not m["alerted"] and time.monotonic() - m["since"] >= ALERT_AFTER:
                        m["alerted"] = True
                        alert = (
                            f"⚠️ {html.escape(m['tag'])} not delivered yet: the assistant's tmux "
                            "session is not running. It goes in once the session is back."
                        )
                        await self.report(
                            "post", "/messages", json={"html": alert, "reply_to": m["id"]}
                        )
        finally:
            self.draining = False

    async def ack(self, d: int) -> None:
        self.taken[d] = True
        await self.report("post", "/ack", json={"ids": [d]})

    async def take_message(self, p: dict, before: asyncio.Task | None) -> None:
        """A message delivery in its own task (see ORDER_WAIT): prepared at once, typed after
        the one before it, acked unless it waits for the pane."""
        try:
            line, prefix = await self.message_line(p)
            if prefix == "[web] " and p.get("id"):
                self.open_requests[p["id"]] = time.time()
            if before:
                await asyncio.wait([before], timeout=ORDER_WAIT)
            await self.send(p, line, prefix)
        except Exception:
            log.exception("handling %s failed", p.get("cmd"))
        if not any(m["delivery"] == p["delivery"] for m in self.backlog):
            await self.ack(p["delivery"])

    async def message_line(self, p: dict) -> tuple[str, str]:
        """The line and prefix a user or peer message is typed as: a voice note transcribed,
        photos and files downloaded, the thread's context added when due."""
        cmd = p.get("cmd")
        if cmd == "deliver" and p.get("kind") == "peer":
            # another assistant: hub-built `[peer <host>] [#p<id>] ...`, no [web] (not the user)
            return one_line(p["line"]), ""
        if cmd == "voice":
            text = await self.transcribe(p["audio_url"])
            await self.client.post(f"/messages/{p['id']}/transcript", json={"text": text})
            p = {**p, "kind": "voice", "text": text}
        if cmd == "photo":
            paths = await self.save_photos(p["id"], p.get("images") or [])
            return await self.thread_line(p, lambda q: format_photo(q, paths)), "[web] "
        if cmd == "file":
            paths = await self.save_files(p["id"], p.get("files") or [])
            line = await self.thread_line(p, lambda q: format_photo(q, paths, kind="file"))
            return line, "[web] "
        if cmd == "deliver" and p.get("kind", "text") == "text":
            # a scheduled job started from the app carries its model and effort like a launchd one
            p = {
                **p,
                "text": job_settings.tagged(
                    p.get("text") or "", job_settings.load(self.cfg.assistant_dir)
                ),
            }
        return await self.thread_line(p, format_inbound), "[web] "

    async def report(self, method: str, path: str, **kw) -> None:
        try:
            r = await self.client.request(method, path, **kw)
            if r.is_error and r.status_code != 404:  # 404: an older hub
                log.warning("%s %s: %s", method.upper(), path, r.status_code)
        except httpx.HTTPError as e:
            log.warning("%s %s failed: %s", method.upper(), path, e)

    async def restart(
        self, to: str | None = None, prompt: str = restart.PROMPT, fresh: bool = False
    ) -> bool:
        """Kill the agent CLI in its pane and start it again on the same chat: the pane's own
        command line (flags, env prefix), its directory and the tmux session env stay. `to`
        picks the account: B sets CLAUDE_CONFIG_DIR to the backup's dir, A drops it. `fresh`
        starts a new chat instead (Claude only, assistant-compact's restart instead of a
        compaction)."""
        if self.cfg.inbox_log:
            return False
        target = self.cfg.tmux_target
        try:
            try:
                pid, cwd, start = await asyncio.to_thread(tmux.pane_process, target)
            except tmux.PaneMissing as e:
                log.warning("restart: %s", e)
                started = await self.start_session()
                msg = (
                    "⚠️ The assistant's tmux session was not running: started a new one"
                    if started
                    else "⚠️ Restart failed: assistant tmux session not running"
                )
                await self.report("post", "/messages", json={"html": msg})
                return started
            pids = [pid, *await asyncio.to_thread(tmux.children, pid)]
            if start:
                argv = restart.start_argv(start)
            else:
                # started from a shell: the agent's args from ps (values with spaces split)
                args = [a.split() for p in pids if (a := tmux.process_args(p))]
                argv = next((a for a in args if restart.agent_name(a)), [])
            if fresh:
                sid = None
            elif restart.agent_name(argv) == "opencode":
                # the main chat, never a hub-work job's session (--continue picks those)
                env = self.session_env(start)
                sid = await asyncio.to_thread(
                    restart.opencode_session, work.opencode_bin(), cwd, env
                )
            elif restart.agent_name(argv) == "copilot":
                sid = self.copilot_sid(argv, pids)
            else:
                sid = restart.session_id(self.cfg.claude_sessions, pids)
                if not sid and (newest := agents.newest_session(self.cfg.project_dir)):
                    sid = newest.stem
            argv = restart.resume_argv(argv, sid, prompt, fresh)
            if restart.agent_name(argv) == "claude":
                argv = restart.with_flags(argv, self.main_flags)
            await asyncio.to_thread(self.ensure_assistant_env)
            if to:
                argv = account.with_config_dir(argv, self.cfg.account_b if to == "B" else None)
            await asyncio.to_thread(tmux.respawn, target, cwd, shlex.join(argv))
            log.info("restarted %s (session %s)", target, "new" if fresh else sid or "latest")
            self.spawn(self.check_restarted())
            return True
        except Exception as e:  # noqa: BLE001
            log.warning("restart failed: %s", e)
            msg = f"⚠️ Restart failed: {html.escape(str(e)[:200])}"
            await self.report("post", "/messages", json={"html": msg})
            return False

    def fresh_restart_blocker(self) -> str | None:
        """Why a fresh restart must wait (None when it may go): only an idle Claude pane with
        no running subagents or hub-work jobs, no background tasks and no kept messages."""
        if self.cfg.inbox_log:
            return "no local session"
        try:
            pane = tmux.capture(self.cfg.tmux_target)
        except Exception:  # noqa: BLE001
            return "no session"
        if self.provider(pane) != "claude":
            return "provider is not claude"
        if (state := tmux.master_state(pane)) != "idle":
            return f"session {state}"
        if self.backlog:
            return "messages queued"
        if tmux.background_tasks(pane):
            return "background tasks running"
        active = agents.scan(self.cfg.project_dir, pattern=self.scheduled_re)["active"]
        if active or (self.work and self.work.chips(self.scheduled_re)["active"]):
            return "subagents running"
        return None

    async def fresh_restart(self, check: bool = False) -> dict:
        """POST /restart from assistant-compact: a new chat instead of a compaction."""
        if reason := await asyncio.to_thread(self.fresh_restart_blocker):
            return {"ok": False, "reason": reason}
        d = self.cfg.state_dir
        if d and await asyncio.to_thread(daycap.used, d) >= daycap.LIMIT:
            await self.take_daily("restart")  # logs and alerts once
            return {"ok": False, "reason": f"daily cap {daycap.LIMIT} reached"}
        if check:
            return {"ok": True}
        await self.take_daily("restart")
        prompt = restart.FRESH_PROMPT.format(dir=self.cfg.assistant_dir or "assistant")
        if not await self.restart(prompt=prompt, fresh=True):
            return {"ok": False, "reason": "restart failed"}
        return {"ok": True}

    async def check_restarted(self) -> None:
        """The resumed agent CLI can exit right away, and with it the tmux session (remain-on-exit
        is off; 2026-11-01 it closed 2 s after a restart and was gone until launchd's next run):
        start a new session then and tell the user."""
        await asyncio.sleep(RESTART_CHECK)
        if await asyncio.to_thread(tmux.exists, self.cfg.tmux_target):
            if self.connector_changes:  # applied now: the app drops its restart hint
                await self.push_info(["connectors"])
            return
        log.warning("%s exited after the restart", self.cfg.tmux_target)
        started = await self.start_session()
        note = "started a new session" if started else "assistant tmux session not running"
        msg = f"⚠️ The assistant exited right after the restart: {note}"
        await self.report("post", "/messages", json={"html": msg})

    async def start_session(self) -> bool:
        """Start the assistant's tmux session the usual way, assistant/bin/assistant-session (a
        new chat with the boot prompt; launchd runs it every 5 min too). True once it runs."""
        d = self.cfg.assistant_dir
        starter = d / "bin" / "assistant-session" if d else None
        if starter and starter.is_file():
            try:
                await run_cmd("/bin/bash", str(starter), timeout=30)
            except Exception as e:  # noqa: BLE001
                log.warning("assistant-session failed: %s", e)
        started = await asyncio.to_thread(tmux.exists, self.cfg.tmux_target)
        if started and self.main_flags:  # its claude starts on settings.json's model and effort
            self.spawn(self.reapply_main())
        return started

    async def reapply_main(self) -> None:
        """Type the hub's main model and effort into a session started without them, once it
        is up."""
        await asyncio.sleep(RESTART_CHECK)
        flags = self.main_flags
        await self.apply_effort(
            flags.get("--effort"), None, claude={"main": flags.get("--model")}, announce=False
        )

    async def check_account(self, now: float | None = None) -> None:
        """A plan usage limit at the bottom of the pane, or in the status line's usage file:
        resume the same chat on the other account (see account.decide), post what happened, keep
        the state for node restarts."""
        b = self.cfg.account_b
        if not b or self.cfg.inbox_log:
            return
        pane = await asyncio.to_thread(self.pane)
        if not pane or self.provider(pane) != "claude":
            return
        try:
            start = (await asyncio.to_thread(tmux.pane_process, self.cfg.tmux_target))[2]
        except Exception:  # noqa: BLE001
            return
        now = time.time() if now is None else now
        current = account.active(start, b)
        missing = await asyncio.to_thread(account.problems, b)
        limit = account.find_limit(pane, datetime.fromtimestamp(now).astimezone())
        if not limit and self.cfg.usage_file:
            limit = account.usage_limit(
                self.cfg.usage_file, current, b, self.account.switched_at, now
            )
        before = repr(self.account)
        to, notice = account.decide(self.account, current, limit, missing, now)
        if to:
            log.info("usage limit on account %s, switching to %s", current, to)
            if await self.restart(to, account.prompt(to)):
                current = to
            else:
                notice = None
        if notice:
            await self.report("post", "/messages", json={"html": notice})
        if repr(self.account) != before:
            await asyncio.to_thread(account.save, self.cfg.account_state, self.account)
        pill = None
        if current == "B" or not missing:
            a_resets = self.account.resets.get("A")
            pill = {"active": current, "a_resets": int(a_resets) if a_resets else None}
        if pill != self.account_info:
            self.account_info = pill
            await self.push_system()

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

    async def save_files(self, mid: int, files: list[dict]) -> list[str]:
        """Download the message's files into files/w<id>/ next to PHOTO_DIR under their own
        names (spaces become _, so each path stays one word) and return the absolute paths."""
        folder = (self.cfg.photo_dir.parent / "files" / f"w{mid}").resolve()
        folder.mkdir(parents=True, exist_ok=True)
        paths: list[str] = []
        for i, f in enumerate(files, 1):
            r = await self.client.get(f"{self.cfg.hub_url}{f['url']}", timeout=120)
            r.raise_for_status()
            name = "_".join(Path(f.get("name") or "").name.split()).lstrip(".") or f"file-{i}"
            path = folder / name
            if str(path) in paths:
                path = folder / f"{i}-{name}"
            path.write_bytes(r.content)
            paths.append(str(path))
        return paths

    async def handle(self, p: dict) -> None:
        cmd, target = p.get("cmd"), self.cfg.tmux_target
        if expired(p):
            log.info("ignoring expired %s (req %s)", cmd, p.get("req"))
        elif cmd in MESSAGE_CMDS:
            await self.send(p, *await self.message_line(p))
        elif cmd == "interrupt":
            await asyncio.to_thread(tmux.interrupt, target)
        elif cmd == "unstick":
            await self.unstick([int(i) for i in p.get("ids") or []])
        elif cmd == "provider":
            await self.switch_provider(p.get("provider", ""))
        elif cmd == "restart":
            await self.restart()
        elif cmd == "raw":
            text = one_line(p["text"])
            if text == "/compact" and self.provider(await asyncio.to_thread(self.pane)) == "claude":
                text = f"/compact {COMPACT_HINT}"
            await asyncio.to_thread(tmux.send_text, target, text)
        elif cmd == "set_commands":
            commands.save(self.cfg.commands_file, p["commands"])
            await self.client.put(
                "/commands", json={"commands": commands.load(self.cfg.commands_file)}
            )
        elif cmd == "prefs":
            self.prefs = p["prefs"]
        elif cmd == "effort":
            await self.apply_effort(
                p.get("main"),
                p.get("agents"),
                p.get("codex"),
                p.get("claude"),
                p.get("copilot"),
                p.get("max_agents"),
            )
        elif cmd == "jobs":
            await self.apply_jobs(p.get("jobs"))
        elif cmd == "info":
            self.spawn(self.push_info(p.get("parts") or [], p.get("req")))
        elif cmd == "kickstart":
            self.spawn(self.run_job(str(p.get("job")), p.get("req")))
        elif cmd == "later":
            self.spawn(self.later_action(p))
        elif cmd == "knowledge":
            self.spawn(self.knowledge_change(p.get("req")))
        elif cmd == "connector":
            self.spawn(self.toggle_connector(p.get("name"), p.get("enabled"), p.get("req")))
        elif cmd == "root":
            self.spawn(self.root_answer(p))
        elif cmd == "secret":
            self.spawn(self.send({"id": None, "delivery": None}, secret_line(p)))
        else:
            log.warning("unknown command %s", cmd)

    async def unstick(self, ids: list[int]) -> None:
        """The hub's pickup watchdog: the user's message waited 60 s+ behind a busy turn that
        never picked it up. End the turn (Escape), submit the message when the interrupt put it
        back in the input box, and tell the session why, so it answers first and then resumes."""
        refs = ", ".join(f"#w{i}" for i in ids)
        if not self.cfg.inbox_log:
            target = self.cfg.tmux_target
            await asyncio.to_thread(tmux.interrupt, target)
            await asyncio.sleep(UNSTICK_SETTLE)
            box = tmux.input_line(await asyncio.to_thread(self.pane))
            if any(f"[#w{i}]" in box for i in ids):
                await asyncio.to_thread(tmux.send_key, target, "Enter")
        log.info("unstick: turn ended for %s", refs)
        await self.inject(
            f"[watchdog] turn ended: {refs} waited over 60 s unanswered. "
            "Answer it now, then resume the work you were on."
        )

    # root helper (hub-root): allowlisted root commands, each approved in the app

    async def root_call(self, request: dict) -> dict:
        """One request to the root helper on this host; 503 when none is installed."""
        sock = self.cfg.root_socket
        if not sock or not sock.exists():
            raise HTTPException(503, f"no root helper on this host ({sock} missing)")
        try:
            return await asyncio.to_thread(root_helper.call, request, str(sock))
        except (OSError, ValueError) as e:
            raise HTTPException(503, f"root helper not reachable: {e}") from None

    async def root_ask(self, body: RootIn) -> dict:
        """Ask the user to approve one allowlisted action; the label and argv come from the
        helper, so the app shows what it will run."""
        listing = await self.root_call({"op": "list"})
        action = next((a for a in listing.get("actions", []) if a["name"] == body.action), None)
        if not action:
            names = ", ".join(a["name"] for a in listing.get("actions", [])) or "none"
            raise HTTPException(404, f"{body.action} is not in the allowlist (allowed: {names})")
        ask = {"action": body.action, "label": action["label"], "argv": action["argv"]}
        r = await self.client.post(
            "/root", json={**ask, "reason": body.reason, "reply_to": body.reply_to}
        )
        if r.is_error:
            raise HTTPException(r.status_code, r.text)
        return r.json()

    async def root_answer(self, p: dict) -> None:
        """The user's answer: approved runs it through the helper and reports the result; every
        answer is typed into the session as `[root r<id> <state>] ...`."""
        rid, action, state = p.get("id"), p.get("action"), p.get("state")
        if rid in self.root_seen:  # sent again after a reconnect: the helper used it already
            return
        self.root_seen.add(rid)
        head = f"[root r{rid} {action}]" + (f" [re #w{p['reply_to']}]" if p.get("reply_to") else "")
        if state != "approved" or not p.get("token"):
            line = f"{head} {state} by the user" if state == "denied" else f"{head} {state}"
        else:
            try:
                out = await self.root_call({"op": "run", "token": p["token"]})
            except HTTPException as e:
                out = {"ok": False, "error": e.detail}
            body = {"exit": out.get("exit"), "output": out.get("output", ""), "error": None}
            if not out.get("ok"):
                body["error"] = str(out.get("error"))[:500]
            await self.report("post", f"/root/{rid}/result", json=body)
            if body["error"]:
                line = f"{head} refused: {body['error']}"
            else:
                path = self.cfg.photo_dir.parent / "long" / f"r{rid}-output.txt"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body["output"])
                tail = one_line(body["output"])[-300:]
                line = f"{head} exit {body['exit']}: {tail} (full: {path})"
        self.spawn(self.send({"id": p.get("reply_to"), "delivery": None}, line))

    async def apply_codex_settings(self, main, agents_level, models) -> None:
        directory = self.cfg.assistant_dir
        state = providers.load(directory)
        settings = {**providers.CODEX_DEFAULTS, **state.get("codex_settings", {})}
        if main in effort.LEVELS:
            settings["main_effort"] = main
        if agents_level in effort.LEVELS:
            settings["agents_effort"] = agents_level
        for role in ("main", "agents"):
            if models and models.get(role) in providers.CODEX_MODELS:
                settings[f"{role}_model"] = models[role]
        if state.get("codex_applied") == settings:
            return
        _, cwd, start = await asyncio.to_thread(tmux.pane_process, self.cfg.tmux_target)
        argv = restart.resume_argv(
            restart.start_argv(start),
            None,
            providers.CODEX_ROUTING + " Settings updated; continue following the assistant rules.",
        )
        argv = providers.codex_options(argv, settings)
        state.update(codex_settings=settings, command=shlex.join(argv))
        providers.save(directory, state)
        await asyncio.to_thread(tmux.respawn, self.cfg.tmux_target, cwd, shlex.join(argv))
        state["codex_applied"] = settings
        providers.save(directory, state)
        self.spawn(self.check_restarted())

    async def apply_copilot_settings(self, main, agents_level, models) -> None:
        """Subagent model and effort go to the Copilot home's settings.json (the task tool reads
        them at each spawn) and to the assistant as `[web] [model|effort] agents ...`. A new
        main model or effort resumes the session with the new launch flags."""
        directory = self.cfg.assistant_dir
        state = providers.load(directory)
        settings = {**copilot.DEFAULTS, **state.get("copilot_settings", {})}
        if main in effort.LEVELS:
            settings["main_effort"] = main
        if agents_level in effort.LEVELS:
            settings["agents_effort"] = agents_level
        for role in ("main", "agents"):
            if models and models.get(role) in copilot.MODELS:
                settings[f"{role}_model"] = models[role]
        applied = state.get("copilot_applied") or {}
        pid, cwd, start = await asyncio.to_thread(tmux.pane_process, self.cfg.tmux_target)
        argv = restart.start_argv(start)
        home = self.copilot_home(argv)
        await asyncio.to_thread(copilot.write_settings, home, settings)
        state["copilot_settings"] = settings
        agents_line = (
            f"subagents (task tool) default to {settings['agents_model']} at "
            f"{settings['agents_effort']} effort"
        )
        main_flags = (settings["main_model"], settings["main_effort"])
        if copilot.flags(restart.agent_argv(argv)) != main_flags:
            pids = [pid, *await asyncio.to_thread(tmux.children, pid)]
            prompt = (
                f"[web] [effort] Settings updated: this session runs on {settings['main_model']} "
                f"at {settings['main_effort']} effort, {agents_line}. No reply needed; continue "
                "following the assistant rules."
            )
            argv = copilot.options(
                restart.resume_argv(argv, copilot.session_id(home, pids), prompt), settings
            )
            state.update(copilot_applied=settings, command=shlex.join(argv))
            providers.save(directory, state)
            await asyncio.to_thread(tmux.respawn, self.cfg.tmux_target, cwd, shlex.join(argv))
            self.spawn(self.check_restarted())
            return
        state["copilot_applied"] = settings
        providers.save(directory, state)
        if applied.get("agents_effort") != settings["agents_effort"]:
            await self.inject(f"[effort] agents {settings['agents_effort']}")
        if applied.get("agents_model") != settings["agents_model"]:
            await self.inject(f"[model] agents {settings['agents_model']}")

    def save_subagents(
        self, level: str | None, claude: dict | None, max_agents: int | None = None
    ) -> None:
        """The Subagents model and effort for the Agent spawn hook (agent_hook.py)."""
        if not self.cfg.assistant_dir:
            return
        model = (claude or {}).get("agents") if isinstance(claude, dict) else None
        alias = "default" if model == "default" else effort.CLAUDE_MODELS.get(model or "")
        try:
            agent_hook.save(self.cfg.assistant_dir, alias, level, max_agents)
        except OSError as e:
            log.warning("subagent settings not saved: %s", e)

    def install_agent_hook(self) -> None:
        """Put the Agent spawn hook into the agent CLI's settings.json (once per start)."""
        if not self.cfg.claude_settings or not self.cfg.assistant_dir:
            return
        try:
            if agent_hook.install(self.cfg.claude_settings):
                log.info("agent spawn hook installed in %s", self.cfg.claude_settings)
        except OSError as e:
            log.warning("agent spawn hook not installed: %s", e)

    def ensure_assistant_env(self) -> None:
        """A tmux session started without ASSISTANT_DIR (by hand, or before the Agent spawn
        hook existed) keeps lacking it over restarts, so the hook does nothing there: put it
        into the session env, which the restarted CLI gets."""
        directory = self.cfg.assistant_dir
        if not directory:
            return
        try:
            env = tmux.environment(self.cfg.tmux_target)
            if env.get("ASSISTANT_DIR") != str(directory):
                tmux.set_environment(self.cfg.tmux_target, "ASSISTANT_DIR", str(directory))
                log.info("ASSISTANT_DIR set in the assistant tmux session")
        except Exception as e:  # noqa: BLE001
            log.warning("ASSISTANT_DIR not set in the tmux session: %s", e)

    def hook_status(self) -> dict | None:
        """The Agent spawn hook's state for the Effort tab: installed, the subagent settings it
        enforces, and whether the assistant session has ASSISTANT_DIR (None: unknown)."""
        if not self.cfg.claude_settings or not self.cfg.assistant_dir:
            return None
        state = agent_hook.status(self.cfg.claude_settings, self.cfg.assistant_dir)
        try:
            start = tmux.pane_process(self.cfg.tmux_target)[2]
            state["session_env"] = "ASSISTANT_DIR" in self.session_env(start)
        except Exception:  # noqa: BLE001
            state["session_env"] = None
        return state

    def install_statusline(self) -> None:
        """Put bin/statusline-usage in front of the agent CLI's status line (once per start), so
        the plan usage reaches the hub on every host."""
        if not self.cfg.claude_settings or not self.cfg.usage_file:
            return
        try:
            if statusline.install(self.cfg.claude_settings):
                log.info("status line usage wrapper installed in %s", self.cfg.claude_settings)
        except OSError as e:
            log.warning("status line usage wrapper not installed: %s", e)

    async def apply_effort(
        self,
        main: str | None,
        agents_level: str | None,
        models: dict | None = None,
        claude: dict | None = None,
        copilot_models: dict | None = None,
        max_agents: int | None = None,
        announce: bool = True,
    ) -> None:
        """Main level: `/effort <level>` in the session, after `/model <id>` when a Claude main
        model is picked (both kept for restarts; not typed when the pane's command line already
        has them). `announce`: both levels also go to the assistant as `[web] [effort]
        main|agents <level>`, the Claude subagent model as `[web] [model] agents
        <alias|default>`; it spawns subagents with those."""
        if self.work and agents_level in effort.LEVELS:
            self.work.set_effort(agents_level)
        await asyncio.to_thread(self.save_subagents, agents_level, claude, max_agents)
        if self.cfg.assistant_dir and not self.cfg.inbox_log and self.provider() == "codex":
            await self.apply_codex_settings(main, agents_level, models)
            return
        if self.cfg.assistant_dir and not self.cfg.inbox_log and self.provider() == "copilot":
            await self.apply_copilot_settings(main, agents_level, copilot_models)
            return
        model = (claude or {}).get("main")
        model = model if model in effort.CLAUDE_MODELS else None
        flags = {"--model": model} if model else {}
        if main in effort.LEVELS:
            flags["--effort"] = main
        self.main_flags = flags
        if self.cfg.assistant_dir:  # assistant-session (launchd) starts claude with them too
            await asyncio.to_thread(self.save_main_flags, flags)
        if flags and not self.cfg.inbox_log:
            pane = await asyncio.to_thread(tmux.capture, self.cfg.tmux_target)
            if self.provider(pane) != "claude":
                log.info("Provider has no Claude /effort or /model command; skipping")
            elif not announce and await asyncio.to_thread(self.pane_has_flags, flags):
                pass
            else:
                target, path = self.cfg.tmux_target, self.cfg.claude_settings
                before = None
                if path and path.exists():
                    before = effort.saved_levels(effort.read_settings(path))
                if model:
                    await asyncio.to_thread(tmux.send_text, target, f"/model {model}")
                    await asyncio.to_thread(tmux.confirm_model_switch, target)
                    if before is not None:
                        await asyncio.to_thread(effort.keep_default, path, before)
                if main in effort.LEVELS:
                    await asyncio.to_thread(tmux.send_text, target, f"/effort {main}")
                    if before is not None:
                        await asyncio.to_thread(effort.keep_default, path, before)
        if not announce:
            return
        for scope, level in (("main", main), ("agents", agents_level)):
            if level in effort.LEVELS:
                await self.inject(f"[effort] {scope} {level}")
        agents_model = (claude or {}).get("agents")
        if agents_model == "default" or agents_model in effort.CLAUDE_MODELS:
            await self.inject(f"[model] agents {effort.CLAUDE_MODELS.get(agents_model, 'default')}")

    def save_main_flags(self, flags: dict[str, str]) -> None:
        """Keep the main `--model`/`--effort` in provider-state.json as `claude_flags`."""
        state = providers.load(self.cfg.assistant_dir)
        if state.get("claude_flags") != flags:
            providers.save(self.cfg.assistant_dir, {**state, "claude_flags": flags})

    def pane_has_flags(self, flags: dict[str, str]) -> bool:
        """The pane's claude was started with these flag values."""
        try:
            argv = restart.start_argv(tmux.pane_process(self.cfg.tmux_target)[2])
        except Exception:  # noqa: BLE001
            return False
        return all(restart.flag_value(argv, k) == v for k, v in flags.items())

    async def stream_loop(self) -> None:
        backoff = 1.0
        while True:
            try:
                await self.enroll()
                await self.register()
                if time.monotonic() - self.info_pushed > 60 or not self.info_pushed:
                    self.info_pushed = time.monotonic()
                    self.spawn(self.push_info(info.CHEAP))
                timeout = httpx.Timeout(30, read=60)
                async with self.client.stream("GET", "/stream", timeout=timeout) as r:
                    r.raise_for_status()
                    log.info("connected to %s as %s", self.cfg.hub_url, self.cfg.name)
                    backoff = 1.0
                    async for line in sse_lines(r):
                        if not line.startswith("data:"):
                            continue
                        p = json.loads(line[5:])
                        d = p["delivery"]
                        if p.get("cmd") in MESSAGE_CMDS:
                            # acked once typed (see take_message and drain); the hub sends it
                            # again after a reconnect until then
                            if d not in self.taken:
                                self.taken[d] = False
                                before = self.last_message
                                self.last_message = self.spawn(self.take_message(p, before))
                            elif self.taken[d]:
                                await self.ack(d)
                            continue
                        try:
                            await self.handle(p)
                        except Exception:
                            log.exception("handling %s failed", p.get("cmd"))
                        await self.client.post("/ack", json={"ids": [d]})
            except Exception as e:  # noqa: BLE001
                log.warning("hub connection lost: %s (retry in %.0fs)", e, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)

    # settings snapshot: agent setup -> hub (read only)

    def pane(self) -> str:
        try:
            return tmux.capture(self.cfg.tmux_target)
        except Exception:  # noqa: BLE001
            return ""

    def assistant_env(self) -> dict:
        d = self.cfg.assistant_dir
        return info.assistant_env(d / "assistant.env" if d else None)

    def capabilities(self) -> dict:
        cfg = self.cfg
        agent = self.provider()
        claude = agent == "claude" and bool(cfg.claude_bin) and cfg.claude_json is not None
        binary = cfg.claude_bin if agent == "claude" else providers.binary(agent)
        agents_dir = cfg.launch_agents
        launchd = bool(agents_dir and any(agents_dir.glob(f"{info.LABEL_PREFIX}*.plist")))
        return {
            "agent": agent,
            "providers": providers.installed() if cfg.assistant_dir else [],
            "version": info.cli_version(binary),
            "account": claude,
            "mcp": claude,
            "model": agent == "claude" and cfg.project_dir.is_dir(),
            "compact": bool(cfg.assistant_dir and cfg.assistant_dir.is_dir()),
            "schedules": "launchd" if launchd else None,
            "job_settings": bool(cfg.assistant_dir and launchd),
            "job_schedule": bool(cfg.assistant_dir and launchd),
            "later": bool(launchd and cfg.later_file),
            "rules": bool(cfg.assistant_dir and (cfg.assistant_dir / "rules.md").is_file()),
            "knowledge": bool(cfg.memory_dir and cfg.memory_dir.is_dir() and cfg.knowledge_dir),
            "agent_hook": self.hook_status() if agent == "claude" else None,
        }

    def collect(self, part: str, pane: str) -> dict | None:
        """One section, or None when this host does not report it."""
        cfg, caps = self.cfg, self.caps
        cwd = Path(os.path.expanduser(self.assistant_env()["ASSISTANT_CWD"]))
        if part == "account" and caps.get("account"):
            return info.account(cfg.claude_bin, cfg.claude_json, pane)
        if part == "usage" and caps.get("account") and cfg.probe_dir:
            return self.usage.get(cfg.claude_bin, cfg.probe_dir)
        if part == "connectors" and (caps.get("mcp") or cfg.connectors_file):
            claude = cfg.claude_bin if caps.get("mcp") else ""
            found = connectors.collect(claude, cfg.claude_json, cwd, cfg.connectors_file)
            return {**found, "restart": self.connectors_to_apply()}
        if part == "host":
            env = self.assistant_env()
            result = info.host(cfg.project_dir, env, cfg.description, cfg.tmux_target, pane)
            result["agent"] = self.provider(pane)
            if result["agent"] != "claude":
                result.update(model=None, context_tokens=None, compact_at=None, effort=None)
            if result["agent"] == "copilot":
                model, used = copilot.used(self.copilot_events())
                result.update(model=model, effort=used)
            return result
        if part == "schedules" and caps.get("schedules") and cfg.launch_agents:
            return info.schedules(cfg.launch_agents, cfg.later_file)
        if part == "rules" and caps.get("rules") and cfg.assistant_dir:
            return info.rules(cfg.assistant_dir)
        if part == "knowledge" and caps.get("knowledge"):
            return self.knowledge_listing()
        return None

    async def push_info(self, parts, req: str | None = None) -> None:
        """Collect and send the sections: the quick ones first, then usage and connectors
        (slow), each batch as soon as it is ready. A section already being collected is
        skipped; that run pushes it."""
        wanted = [p for p in dict.fromkeys(parts) if p in info.PARTS]
        quick = [p for p in wanted if p not in info.SLOW]
        for group in (quick, [p for p in wanted if p in info.SLOW]):
            group = [p for p in group if p not in self.collecting]
            if not group:
                continue
            self.collecting.update(group)
            try:
                pane = await asyncio.to_thread(self.pane)
                data = {}
                for part in group:
                    try:
                        found = await asyncio.to_thread(self.collect, part, pane)
                    except Exception:
                        log.exception("collecting %s failed", part)
                        continue
                    if found is not None:
                        data[part] = found
                if data:
                    r = await self.client.put("/info", json={"parts": data, "req": req})
                    r.raise_for_status()
            except Exception as e:  # noqa: BLE001
                log.warning("info push failed: %s", e)
            finally:
                self.collecting.difference_update(group)

    async def apply_jobs(self, settings) -> None:
        """Model, effort and schedule per scheduled job, from the hub. Model and effort are kept
        per job prompt for the `[scheduled]` lines typed by the app and by launchd's
        assistant-prompt (job_settings.py); schedules go into the job's plist (job_schedule.py)."""
        cfg = self.cfg
        if not isinstance(settings, dict) or not cfg.assistant_dir or not cfg.launch_agents:
            return
        prompts = await asyncio.to_thread(info.job_prompts, cfg.launch_agents)
        by_prompt = job_settings.by_prompt(settings, prompts)
        await asyncio.to_thread(job_settings.save, cfg.assistant_dir, by_prompt)
        if await asyncio.to_thread(
            job_schedule.sync, cfg.launch_agents, cfg.assistant_dir, settings
        ):
            data = await asyncio.to_thread(info.schedules, cfg.launch_agents, cfg.later_file)
            try:
                await self.client.put("/info", json={"parts": {"schedules": data}})
            except Exception as e:  # noqa: BLE001
                log.warning("info push failed: %s", e)

    async def run_job(self, job: str, req: str | None = None) -> None:
        """ "Run now" from the app: kickstart an allowlisted launchd job, report the result."""
        if not self.caps.get("schedules") or not self.cfg.launch_agents:
            return
        ok = await asyncio.to_thread(info.kickstart, job)
        data = await asyncio.to_thread(info.schedules, self.cfg.launch_agents, self.cfg.later_file)
        data["kicked"] = {"job": job, "ok": ok, "at": info.stamp()}
        try:
            await self.client.put("/info", json={"parts": {"schedules": data}, "req": req})
        except Exception as e:  # noqa: BLE001
            log.warning("info push failed: %s", e)

    async def later_action(self, p: dict) -> None:
        """Edit, run now (typed once, the entry keeps waiting) or delete a hub-later prompt from
        the app; the schedules section goes back with the req and `later_done`."""
        path, lid, action = self.cfg.later_file, str(p.get("id")), p.get("action")
        if not path:
            return
        error = None
        try:
            if action == "edit":
                item = await asyncio.to_thread(
                    later.edit, path, lid, p.get("when"), p.get("prompt")
                )
            elif action == "delete":
                item = await asyncio.to_thread(later.cancel, path, lid)
            else:
                item = next((i for i in later.listing(path) if i["id"] == lid), None)
                if item and action == "run":
                    await self.inject(f"[later] {item['prompt']}", "")
            if not item:
                error = "gone"
        except ValueError as e:
            error = str(e)
        data = await asyncio.to_thread(info.schedules, self.cfg.launch_agents, path)
        data["later_done"] = {"id": lid, "action": action, "ok": not error, "error": error}
        try:
            await self.client.put("/info", json={"parts": {"schedules": data}, "req": p.get("req")})
        except Exception as e:  # noqa: BLE001
            log.warning("info push failed: %s", e)

    # connectors: MCP servers on or off for the assistant's project

    async def toggle_connector(self, name, enabled, req: str | None = None) -> None:
        """A switch in the app's Connectors tab: written to the Claude config of the assistant's
        project (and account B's, when set up), applied when the session restarts. The list is
        checked again and sent with the req."""
        cfg = self.cfg
        if not self.caps.get("mcp") or not isinstance(name, str) or not isinstance(enabled, bool):
            return
        cwd = Path(os.path.expanduser(self.assistant_env()["ASSISTANT_CWD"]))
        b = cfg.account_b / ".claude.json" if cfg.account_b else None
        files = [f for f in (cfg.claude_json, b) if f and f.is_file()]
        try:
            if not files:
                raise connectors.ToggleError("no Claude config (~/.claude.json) on this host")
            await asyncio.to_thread(self.connectors_to_apply)  # forget what a restart applied
            was = [
                await asyncio.to_thread(connectors.set_enabled, f, cwd, name, enabled)
                for f in files
            ]
            before = self.connector_changes.get(name, (0.0, was[0]))[1]
            if before == (not enabled):  # back to what the running session has
                self.connector_changes.pop(name, None)
            else:
                self.connector_changes[name] = (time.time(), before)
        except (connectors.ToggleError, OSError) as e:
            log.warning("switching connector %s failed: %s", name, e)
            msg = f"⚠️ Could not switch {html.escape(name)}: {html.escape(str(e)[:200])}"
            await self.report("post", "/messages", json={"html": msg})
        while "connectors" in self.collecting:  # a check already running read the old config
            await asyncio.sleep(1)
        await self.push_info(["connectors"], req)

    def connectors_to_apply(self) -> list[str]:
        """Connectors switched after the running session started: they apply on its restart.
        With no session the next start reads them; when its start is unknown they stay listed."""
        if not self.connector_changes:
            return []
        try:
            pid = tmux.pane_process(self.cfg.tmux_target)[0]
            pids = [pid, *tmux.children(pid)]
        except tmux.PaneMissing:
            self.connector_changes = {}
            return []
        except Exception:  # noqa: BLE001
            pids = []
        started = connectors.session_started(self.cfg.claude_sessions, pids)
        if started is not None:
            changes = self.connector_changes.items()
            self.connector_changes = {n: c for n, c in changes if c[0] > started}
        return sorted(self.connector_changes)

    # knowledge: the memory dir, read and written only here

    def knowledge_listing(self) -> dict:
        d, pdir = self.cfg.memory_dir, self.cfg.knowledge_dir
        self.knowledge_until = time.monotonic() + KNOWLEDGE_WATCH
        self.knowledge_sig = knowledge.signature(d, pdir)
        return knowledge.listing(d, pdir)

    async def push_knowledge(self, req: str | None = None, rejected: str | None = None) -> None:
        try:
            data = await asyncio.to_thread(self.knowledge_listing)
            if rejected:
                data["rejected"] = rejected
            r = await self.client.put("/info", json={"parts": {"knowledge": data}, "req": req})
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            log.warning("knowledge push failed: %s", e)

    async def knowledge_change(self, req: str | None) -> None:
        """A change from the app's Settings tab. Its text waits in hub memory (never the hub
        DB): fetch it, keep it here as a proposal, and have the assistant ask the user."""
        if not self.caps.get("knowledge") or not req:
            return
        r = await self.client.get(f"/knowledge/{quote(req)}")
        if r.status_code == 404:
            log.info("knowledge change %s expired on the hub", req)
            return
        r.raise_for_status()
        d, pdir = self.cfg.memory_dir, self.cfg.knowledge_dir
        try:
            p = await asyncio.to_thread(knowledge.propose, d, pdir, r.json())
        except knowledge.KnowledgeError as e:
            await self.push_knowledge(req, rejected=str(e))
            return
        await self.inject(
            one_line(f"[knowledge] proposal {p['id']}: {p['op']} {p['file']}: {p['summary']}")
        )
        await self.push_knowledge(req)

    async def knowledge_do(self, fn, *args, push: bool = False):
        """Run a hub-knowledge action; after a change send the new listing to the hub."""
        if not self.caps.get("knowledge"):
            raise HTTPException(404, "no memory directory on this host (set MEMORY_DIR)")
        try:
            out = await asyncio.to_thread(fn, *args)
        except knowledge.KnowledgeError as e:
            raise HTTPException(400, str(e)) from None
        if push:
            self.spawn(self.push_knowledge())
        return out

    async def watch_knowledge(self) -> None:
        """Files changed outside hub-knowledge (the agent CLI writes memory itself): re-send
        the listing while the app looked at it in the last minutes."""
        if time.monotonic() > self.knowledge_until or not self.caps.get("knowledge"):
            return
        sig = await asyncio.to_thread(
            knowledge.signature, self.cfg.memory_dir, self.cfg.knowledge_dir
        )
        if sig != self.knowledge_sig:
            await self.push_knowledge()

    # state: agent -> hub

    def snapshot(self) -> dict:
        try:
            pane = tmux.capture(self.cfg.tmux_target)
            state = tmux.master_state(pane)
        except Exception:  # noqa: BLE001
            pane, state = "", "unknown"
        if pane and self.provider(pane) == "copilot":
            # its busy line is not Claude's: the transcript tells turn start and end
            state = copilot.state(self.copilot_events()) or state
        now = tmux.pane_activity(pane) if state in ("busy", "compacting") else ""
        if state == "compacting" and not now:
            now = "Compacting…"
        scan = (
            agents.scan(self.cfg.project_dir, pattern=self.scheduled_re)
            if self.provider(pane) == "claude"
            else {"session": None, "active": [], "finished": []}
        )
        scan["background"] = tmux.background_tasks(pane)
        if self.work:  # hub-work jobs as chips, the same shape as subagents
            jobs = self.work.chips(self.scheduled_re)
            scan["active"] = [*scan["active"], *jobs["active"]]
            scan["finished"] = [*scan["finished"], *jobs["finished"]]
        prompt = agents.INDEX.last_prompt
        kind = "scheduled" if now and agents.is_scheduled(prompt, "", self.scheduled_re) else "work"
        if state == "busy" and self.last_state != "busy":
            self.activity_mark += 1  # a new turn
        self.last_state = state
        if now and (now, kind, self.activity_mark) != self.activity_key:
            self.activity_key = (now, kind, self.activity_mark)
            stamp = datetime.now(UTC).isoformat(timespec="seconds")
            self.last_activity = {"text": now, "at": stamp, "kind": kind}
        return {
            "master_state": state,
            "activity": {"now": now, "kind": kind, "last": self.last_activity},
            "agents": scan,
        }

    async def collect_usage_stats(self) -> dict | None:
        """Cost, compactions, spawns and tool calls per turn, rescanned every 10 minutes."""
        projects = self.cfg.claude_projects
        if projects and time.monotonic() - self.usage_stats_at >= USAGE_STATS_SECONDS:
            self.usage_stats_at = time.monotonic()
            try:
                usage = self.cfg.usage_file
                history = usage and usage.with_name("usage-history.json")
                self.stats = await asyncio.to_thread(
                    usage_stats.collect, projects.parent.parent, history=history
                )
            except Exception as e:  # a bad transcript must not stop the system push
                log.warning("usage stats: %s", e)
        return self.stats

    async def push_system(self) -> None:
        """CPU, memory and plan usage for the hub; an older hub (404) is ignored."""
        data = await asyncio.to_thread(sysstat.collect)
        if (
            self.provider() == "claude"
            and self.cfg.usage_file
            and (usage := sysstat.plan_usage(self.cfg.usage_file))
        ):
            data["usage"] = usage
            # reads and writes files, and scans the transcripts once a day when it must estimate
            day = await asyncio.to_thread(
                sysstat.day_quota,
                usage,
                self.cfg.usage_file.with_name("usage-day.json"),
                history=self.cfg.usage_file.with_name("usage-history.json"),
                projects=self.cfg.claude_projects,
            )
            if day:
                usage["day"] = day
        if self.account_info:
            data["account"] = self.account_info
        if self.provider() == "claude" and (stats := await self.collect_usage_stats()):
            data["usage_stats"] = stats
        if self.provider() == "claude" and (hook := await asyncio.to_thread(self.hook_status)):
            data["agent_hook"] = hook  # fresh after a Subagents change
        r = await self.client.put("/system", json=data)
        if r.is_error and r.status_code != 404:
            log.debug("system push: %s", r.status_code)

    async def watch_loop(self) -> None:
        last, last_post, system_at, account_at = None, 0.0, 0.0, 0.0
        sort_at = time.monotonic()
        # the first connector check as soon as the node is registered (info_pushed): until then
        # the hub shows the list the previous node checked, maybe without switches
        connectors_at: float | None = None
        await asyncio.to_thread(sysstat.collect)  # prime the CPU counter
        while True:
            try:
                if time.monotonic() - system_at >= SYSTEM_SECONDS:
                    system_at = time.monotonic()
                    await self.push_system()
                await self.work_tick()
                snap = await asyncio.to_thread(self.snapshot)
                if snap != last:
                    (await self.client.post("/state", json=snap)).raise_for_status()
                    last, last_post = snap, time.monotonic()
                elif time.monotonic() - last_post > 15:
                    await self.client.post("/heartbeat")
                    last_post = time.monotonic()
                await self.after_compact(snap["master_state"])
                await self.sweep_tick(snap["master_state"])
                await self.later_tick(snap["master_state"])
                await self.idle_tick(snap["master_state"])
                await self.missed_tick(snap["master_state"])
                if self.enrolled != "approved" and time.monotonic() - self.enroll_at > 300:
                    await self.enroll()
                await self.watch_knowledge()
                if time.monotonic() - account_at >= ACCOUNT_SECONDS:
                    account_at = time.monotonic()
                    await self.check_account()
                if self.info_pushed and (
                    connectors_at is None or time.monotonic() - connectors_at >= CONNECTORS_SECONDS
                ):
                    connectors_at = time.monotonic()
                    self.spawn(self.push_info(["connectors"]))
                if snap["master_state"] == "idle" and time.monotonic() - sort_at >= SORT_SECONDS:
                    sort_at = time.monotonic()
                    await self.sort_unsorted()
            except Exception as e:  # noqa: BLE001
                log.debug("state push failed: %s", e)
                last = None
            await asyncio.sleep(self.cfg.poll_seconds)

    # outbound: hub-* scripts -> hub

    async def notify(self, body: NotifyIn) -> dict:
        paths = [Path(f) for f in body.files]
        datas = []
        for path in paths:
            try:
                datas.append(
                    await asyncio.wait_for(asyncio.to_thread(read_upload, path), FILE_READ_SECONDS)
                )
            except TimeoutError:
                raise HTTPException(
                    504,
                    f"{path.name}: no read in {FILE_READ_SECONDS:g} s (macOS privacy for its "
                    "folder, or a cloud file not downloaded?); copy it to /tmp and send that",
                ) from None
            except OSError as e:
                raise HTTPException(400, f"{path.name}: cannot read: {e}") from None
        r = await self.client.post("/messages", json=body.model_dump(exclude={"voice", "files"}))
        if r.is_error:
            raise HTTPException(r.status_code, r.text)
        m = r.json()
        checklist = m.get("checklist", [])
        for path, data in zip(paths, datas, strict=True):
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            r = await self.client.post(
                f"/messages/{m['id']}/files", files={"file": (path.name, data, ctype)}, timeout=120
            )
            if r.is_error:
                raise HTTPException(r.status_code, r.text)
            m = {**r.json(), "checklist": checklist}
        self.activity_mark += 1  # a reply: the activity line is current again
        if body.voice or self.prefs.get("voice_replies"):
            self.spawn(self.speak(m["id"], body.html))
        if body.reply_to:
            self.open_requests.pop(body.reply_to, None)
        cutoff = time.time() - OPEN_TTL
        self.open_requests = {i: t for i, t in self.open_requests.items() if t > cutoff}
        if self.open_requests:
            m = {**m, "unanswered": sorted(self.open_requests)}
        return m

    async def speak(self, mid: int, html: str) -> None:
        """Gemini TTS on the hub first (the key stays there); TTS_CMD when the hub cannot
        (no key, Gemini error, older hub)."""
        text = speakable(html)
        if not text:
            return
        try:
            r = await self.client.post(f"/messages/{mid}/speak", timeout=150)
            if r.is_success:
                return
            log.info("hub tts unavailable (%s), using TTS_CMD", r.status_code)
        except httpx.HTTPError as e:
            log.info("hub tts failed (%s), using TTS_CMD", type(e).__name__)
        if not self.cfg.tts_cmd:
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
            notify = request.method == "POST" and request.url.path == "/notify"
            allowed = host in LOCAL_HOSTS or (notify and host == DOCKER_HOST)
            if not allowed or site not in ("none", "same-origin"):
                return PlainTextResponse("forbidden", 403)
            return await call_next(request)

        @api.get("/health")
        async def health():
            return {"name": self.cfg.name, "hub": self.cfg.hub_url, "prefs": self.prefs}

        @api.post("/restart")
        async def fresh_restart(body: RestartIn):
            if not body.fresh:
                raise HTTPException(400, "only fresh restarts here")
            return await self.fresh_restart(body.check)

        @api.post("/notify")
        async def notify(body: NotifyIn):
            return await self.notify(body)

        async def forward(method: str, path: str, body: BaseModel | None = None) -> dict:
            r = await self.client.request(method, path, json=body and body.model_dump())
            if r.is_error:
                raise HTTPException(r.status_code, r.text)
            return r.json()

        @api.post("/react")
        async def react(body: ReactIn):
            return await forward("POST", "/react", body)

        @api.post("/done")
        async def done(body: DoneIn):
            return await forward("POST", f"/messages/{body.id}/done")

        @api.post("/progress")
        async def progress(body: ProgressIn):
            return await forward("POST", f"/messages/{body.id}/progress", body)

        @api.post("/status")
        async def status(body: StatusIn):
            return await forward("PUT", "/status", body)

        @api.post("/peer")
        async def peer(body: PeerIn):
            return await forward("POST", "/peer", body)

        async def fetch(path: str, **params):
            r = await self.client.get(path, params=params)
            if r.is_error:
                raise HTTPException(r.status_code, r.text)
            return r.json()

        @api.get("/threads")
        async def threads():
            return await fetch("/threads")

        @api.get("/threads/unsorted")
        async def threads_unsorted(after: int = 0, limit: int = 200):
            return await fetch("/threads/unsorted", after=after, limit=limit)

        @api.post("/threads")
        async def thread_new(body: ThreadIn):
            return await forward("POST", "/threads", body)

        @api.post("/threads/{tid}/messages")
        async def thread_assign(tid: int, body: IdsIn):
            return await forward("POST", f"/threads/{tid}/messages", body)

        @api.post("/threads/{tid}/move")
        async def thread_move(tid: int, body: IdsIn):
            return await forward("POST", f"/threads/{tid}/move", body)

        @api.post("/threads/{tid}")
        async def thread_rename(tid: int, body: TitleIn):
            return await forward("PUT", f"/threads/{tid}", body)

        @api.post("/threads/{tid}/merge")
        async def thread_merge(tid: int, body: MergeIn):
            return await forward("POST", f"/threads/{tid}/merge", body)

        @api.get("/threads/{tid}/context")
        async def thread_context(tid: int, before: int = 0, limit: int = CONTEXT_MESSAGES):
            return await fetch(f"/threads/{tid}/context", before=before, limit=limit)

        @api.post("/threads/{tid}/note")
        async def thread_note(tid: int, body: NoteIn):
            return await forward("PUT", f"/threads/{tid}/note", body)

        @api.post("/threads/{tid}/summary")
        async def thread_summary(tid: int, body: SummaryIn):
            return await forward("PUT", f"/threads/{tid}/summary", body)

        @api.post("/threads/{tid}/archive")
        async def thread_archive(tid: int, body: ArchiveIn):
            return await forward("POST", f"/threads/{tid}/archive", body)

        # hub-thread pin: the local API takes POST only, the hub gets the real method
        @api.get("/threads/{tid}/pins")
        async def thread_pins(tid: int):
            return await fetch(f"/threads/{tid}/pins")

        @api.post("/threads/{tid}/pins")
        async def thread_pin_add(tid: int, body: PinIn):
            return await forward("POST", f"/threads/{tid}/pins", body)

        @api.post("/threads/{tid}/pins/order")
        async def thread_pin_order(tid: int, body: IdsIn):
            return await forward("PUT", f"/threads/{tid}/pins", body)

        @api.post("/threads/{tid}/pins/clear")
        async def thread_pin_clear(tid: int):
            return await forward("DELETE", f"/threads/{tid}/pins")

        @api.post("/threads/{tid}/pins/{pid}")
        async def thread_pin_edit(tid: int, pid: int, body: PinEditIn):
            return await forward("PUT", f"/threads/{tid}/pins/{pid}", body)

        @api.post("/threads/{tid}/pins/{pid}/delete")
        async def thread_pin_delete(tid: int, pid: int):
            return await forward("DELETE", f"/threads/{tid}/pins/{pid}")

        # hub-checklist: the local API takes POST only, the hub gets the real method
        @api.post("/threads/{tid}/checklist")
        async def thread_check_add(tid: int, body: CheckAddIn):
            return await forward("POST", f"/threads/{tid}/checklist", body)

        # before /{cid}, which would take "clear-dismissed" as an item id
        @api.post("/threads/{tid}/checklist/clear-dismissed")
        async def thread_check_clear(tid: int):
            return await forward("DELETE", f"/threads/{tid}/checklist?status=dismissed")

        @api.post("/threads/{tid}/checklist/{cid}")
        async def thread_check_edit(tid: int, cid: int, body: CheckEditIn):
            return await forward("PUT", f"/threads/{tid}/checklist/{cid}", body)

        @api.post("/threads/{tid}/checklist/{cid}/delete")
        async def thread_check_delete(tid: int, cid: int):
            return await forward("DELETE", f"/threads/{tid}/checklist/{cid}")

        @api.get("/root")
        async def root_list():
            return await self.root_call({"op": "list"})

        @api.post("/root")
        async def root_ask(body: RootIn):
            return await self.root_ask(body)

        # hub-secret: one-time secret links; the value only ever goes back to the script
        @api.post("/secrets")
        async def secret_ask(body: SecretAskIn):
            return await forward("POST", "/secrets", body)

        @api.get("/secrets/{sname}")
        async def secret_status(sname: str):
            return await fetch(f"/secrets/{quote(sname)}")

        @api.post("/secrets/{sname}/take")
        async def secret_take(sname: str, body: SecretTakeIn):
            return await forward("POST", f"/secrets/{quote(sname)}/take", body)

        def jobs() -> work.Jobs:
            if not self.work:
                raise HTTPException(404, "hub-work is off on this node (no work dir)")
            return self.work

        @api.get("/work")
        async def work_list():
            return await asyncio.to_thread(jobs().listing)

        @api.post("/work")
        async def work_start(body: WorkIn):
            if not body.prompt.strip():
                raise HTTPException(400, "empty prompt")
            job = await asyncio.to_thread(jobs().start, body.title, body.prompt, body.reply_to)
            self.spawn(self.work_tick())  # start it now, not on the next watch loop round
            return job

        @api.post("/work/{jid}/stop")
        async def work_stop(jid: str):
            job = await asyncio.to_thread(jobs().stop, jid)
            if job is None:
                raise HTTPException(404, f"no job {jid}")
            return job

        def later_file() -> Path:
            if not self.cfg.later_file:
                raise HTTPException(404, "hub-later is off on this node")
            return self.cfg.later_file

        @api.get("/later")
        async def later_list():
            return await asyncio.to_thread(later.listing, later_file())

        @api.post("/later")
        async def later_add(body: LaterIn):
            try:
                return await asyncio.to_thread(later.add, later_file(), body.when, body.prompt)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None

        @api.post("/later/{lid}/cancel")
        async def later_cancel(lid: str):
            item = await asyncio.to_thread(later.cancel, later_file(), lid)
            if item is None:
                raise HTTPException(404, f"no timed prompt {lid}")
            return item

        k, d = knowledge, lambda: (self.cfg.memory_dir, self.cfg.knowledge_dir)

        @api.get("/knowledge")
        async def knowledge_list():
            return await self.knowledge_do(k.listing, *d())

        @api.get("/knowledge/facts/{file}")
        async def knowledge_fact(file: str):
            path = await self.knowledge_do(k.fact_path, d()[0], file)
            text = k.read(path)
            if text is None:
                raise HTTPException(404, f"no fact {file}")
            return {"file": file, "text": text}

        @api.post("/knowledge/set")
        async def knowledge_set(body: FactIn):
            change = {"op": "set", **body.model_dump(exclude_none=True)}
            return {"done": await self.knowledge_do(k.apply, d()[0], change, push=True)}

        @api.post("/knowledge/rm")
        async def knowledge_rm(body: FileIn):
            change = {"op": "delete", "file": body.file}
            return {"done": await self.knowledge_do(k.apply, d()[0], change, push=True)}

        @api.get("/knowledge/proposals/{pid}")
        async def knowledge_show(pid: str):
            return await self.knowledge_do(k.show, *d(), pid)

        @api.post("/knowledge/proposals/{pid}/apply")
        async def knowledge_apply(pid: str):
            return {"done": await self.knowledge_do(k.apply_proposal, *d(), pid, push=True)}

        @api.post("/knowledge/proposals/{pid}/discard")
        async def knowledge_discard(pid: str):
            return {"done": await self.knowledge_do(k.discard, d()[1], pid, push=True)}

        @api.get("/hosts")
        async def hosts():
            """Hosts this one can reach under the hub's peer policy (older hub: all hosts)."""
            r = await self.client.get("/peers")
            if r.status_code == 404:
                r = await self.client.get(f"{self.cfg.hub_url}/api/hosts")
            if r.is_error:
                raise HTTPException(r.status_code, r.text)
            return r.json()

        return api

    async def run(self) -> None:
        await asyncio.to_thread(self.install_agent_hook)
        await asyncio.to_thread(self.install_statusline)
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
