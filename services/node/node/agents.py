"""Subagent detection from the newest session transcript folder."""

import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from .effort import last_used

TAIL_BYTES = 64 * 1024
_cache: dict[Path, tuple[tuple[float, int], dict]] = {}
SCHEDULED_PROMPT = re.compile(r"^(?:\[web\] )?(?:\[#w\d+\] )?\[scheduled\]")
# long typed messages arrive wrapped as `<pasted_content id=..>...</pasted_content ...>`
PASTED = re.compile(r"<pasted_content[^>]*>\s*(.*?)\s*</pasted_content[^>]*>", re.S)
AGENT_CALL = re.compile(rb'"name":\s*"Agent"')
USER_LINE = re.compile(rb'"type":\s*"user"')
# a message typed while the master was busy and then taken into its running turn (the
# `enqueue` line comes earlier, while the old turn may still spawn agents, so it is not used)
QUEUED = re.compile(rb'"type":\s*"queued_command"')
NOTICE_TAGS = ("<task-notification", "<agent-message")
# background shells: Bash calls, their "running in background" results, stop calls, the
# end notices, and the list of still-running tasks the CLI writes after each compaction
SHELL_CALL = re.compile(rb'"name":\s*"(?:Bash|TaskStop|KillShell|KillBash)"')
SHELL_EVENT = re.compile(rb"<task-notification>|\"task_status\"|\"compact_boundary\"")
# "Command running in background with ID: x", "... moved to the background (ID: x)" after a
# timeout, "... manually backgrounded by user with ID: x"
SHELL_ID = re.compile(r"^Command\b[^\n]*?(?:\bwith |\()ID: ([\w-]+)")
SHELL_RESULT = re.compile(rb'backgroundTaskId|"Command [^"\n]{0,200}(?:with |\()ID: ')
NOTICE = re.compile(r"<task-id>([^<]+)</task-id>.*?<status>([^<]+)</status>", re.S)
STOP_GONE = re.compile(r"(?i)not running|not found|no (?:such )?(?:task|shell)")
STOP_TOOLS = ("TaskStop", "KillShell", "KillBash")
# the CLI's last line for an agent that was stopped (TaskStop, Esc) or whose tool use was rejected
INTERRUPTED = re.compile(r"\[Request interrupted by user")
RECENT_BASH = 64
ENDED_KEEP = 20
DEFAULT_SCHEDULED_PATTERN = r"(?i)mail-?watch|check-?in|morning brief|/update"
# tags the node puts around a message's text (`[web] [#w12] [thread t3: Tax] [context t3: ...]`,
# `[unsorted: t5 A | t3 B]`, `[peer host] [#p4]`, a `[reply to #w9: ...]` tail): thread titles and
# context must not match the pattern (2026-11-01: agents spawned in a "Morning brief" thread
# showed as scheduled)
LEAD_TAG = re.compile(r"web|#[wp]\d+|peer [^\]]*|unsorted(?::.*)?|(?:thread|context) t\d+:.*", re.S)
REPLY_TAIL = re.compile(r" \[reply to #[wp]\d+: .*", re.S)
# A subagent with no new conversation line for this long counts as finished. Older agent CLI
# versions never wrote `finished`, so their agents would otherwise stay active forever. The
# file time is not used: the CLI appends non-conversation lines to every old agent transcript
# (seen 2026-11-13, around a compaction), which made agents finished for days look fresh.
# Its time is the newest assistant line: a user line nobody answered (a message delivered to a
# long finished agent) keeps it active only for REPLY_WAIT_SECONDS.
STALE_SECONDS = 3600
REPLY_WAIT_SECONDS = 600


def _text(content) -> str:
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return content if isinstance(content, str) else ""


def _short(text: str, size: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= size else text[: size - 1] + "…"


class SessionIndex:
    """Reads the master session transcript incrementally and remembers, for every Agent
    tool call, the human prompt that preceded it, plus the session's background shells."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.offset = 0
        self.last_prompt = ""
        # the newest prompt that is not [scheduled], and whether the master's current turn was
        # started by a notice (a subagent's end or message), not by a prompt
        self.work_prompt = ""
        self.notice_turn = False
        self.spawned: dict[str, str] = {}
        # background shells by task id: running until an end notice or a stop call
        self.shells: dict[str, dict] = {}
        self.bash_calls: dict[str, dict] = {}  # recent Bash tool_use id -> call
        self.stops: dict[str, str] = {}  # stop tool_use id -> task id
        # task id -> when its newest end notice came (killed, completed, failed): the CLI never
        # writes `finished` into the meta of an agent it killed
        self.notices: dict[str, str] = {}
        # when the newest compaction happened: the CLI then lists every shell still running
        self.compacted_at: str | None = None

    def update(self, path: Path) -> None:
        if path != self.path:
            self.__init__()
            self.path = path
        try:
            with path.open("rb") as f:
                f.seek(self.offset)
                chunk = f.read()
        except OSError:
            return
        end = chunk.rfind(b"\n") + 1
        self.offset += end
        for line in chunk[:end].split(b"\n"):
            if self.wanted(line):
                try:
                    self.feed(json.loads(line))
                except ValueError:
                    continue

    def wanted(self, line: bytes) -> bool:
        """Cheap byte checks so only the few relevant lines of a huge transcript are parsed."""
        if AGENT_CALL.search(line) or SHELL_CALL.search(line):
            return True
        if b'"tool_result"' in line:
            # only results that started a background shell or answer a stop call
            return bool(SHELL_RESULT.search(line)) or any(k.encode() in line for k in self.stops)
        return bool(USER_LINE.search(line) or SHELL_EVENT.search(line) or QUEUED.search(line))

    def feed(self, e: dict) -> None:
        content = (e.get("message") or {}).get("content")
        kind = e.get("type")
        if kind == "user" and not e.get("isMeta"):
            if isinstance(content, list):
                self.shell_results(e, content)
                content = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
            text = (content or "").strip() if isinstance(content, str) else ""
            if not self.prompt(text, turn=True) and "<task-notification>" in text:
                self.shell_notices(text, e.get("timestamp"))
        elif kind == "assistant" and isinstance(content, list):
            for c in content:
                if c.get("type") != "tool_use" or not c.get("id"):
                    continue
                name, inp = c.get("name"), c.get("input") or {}
                if name == "Agent":
                    # a notice turn's spawns follow up on work, not on an older [scheduled]
                    # prompt; the description pattern still applies
                    prompt = self.work_prompt if self.notice_turn else self.last_prompt
                    self.spawned[c["id"]] = prompt
                elif name == "Bash":
                    self.bash_calls[c["id"]] = {**inp, "at": e.get("timestamp")}
                    if len(self.bash_calls) > RECENT_BASH:
                        self.bash_calls.pop(next(iter(self.bash_calls)))
                elif name in STOP_TOOLS and (tid := inp.get("task_id") or inp.get("shell_id")):
                    self.stops[c["id"]] = tid
        elif kind == "queue-operation" and e.get("operation") == "enqueue":
            self.shell_notices(_text(e.get("content")), e.get("timestamp"))
        elif kind == "attachment":
            a = e.get("attachment") or {}
            if a.get("type") == "queued_command":
                # a message typed while the master was busy, taken into the running turn
                text = _text(a.get("prompt")).strip()
                if not self.prompt(text, turn=False):
                    self.shell_notices(text, e.get("timestamp"))
            elif a.get("type") == "task_status":
                self.shell_status(a)
        elif kind == "system" and e.get("subtype") == "compact_boundary":
            # the CLI lists every shell still running right after this (task_status), so
            # whatever it leaves out ended unseen (e.g. absorbed while the CLI restarted)
            self.compacted_at = e.get("timestamp")
            for s in self.shells.values():
                if s["running"]:
                    s.update(running=False, status="gone", ended_at=e.get("timestamp"))

    def prompt(self, text: str, turn: bool) -> bool:
        """Remember a human prompt (unwrapping <pasted_content>); False for anything else.
        A notice that starts a turn (`turn`) marks it as a notice turn."""
        text = PASTED.sub(r"\1", text).strip()
        if not text:
            return False
        if text.startswith("<"):
            if turn and text.startswith(NOTICE_TAGS):
                self.notice_turn = True
            return False
        self.last_prompt = text[:300]
        self.notice_turn = False
        if not SCHEDULED_PROMPT.match(self.last_prompt):
            self.work_prompt = self.last_prompt
        return True

    # background shells

    def shell_results(self, e: dict, content: list) -> None:
        """Tool results: a Bash call that went to the background, or a stop call's answer."""
        meta = e.get("toolUseResult") if isinstance(e.get("toolUseResult"), dict) else {}
        for c in content:
            if not isinstance(c, dict) or c.get("type") != "tool_result":
                continue
            use_id, body = c.get("tool_use_id"), _text(c.get("content"))
            if use_id in self.bash_calls:
                m = SHELL_ID.search(body)
                sid = meta.get("backgroundTaskId") or (m.group(1) if m else None)
                if sid:
                    call = self.bash_calls.pop(use_id)
                    self.shells[sid] = {
                        "id": sid,
                        "kind": "process",
                        "description": _short(call.get("description") or call.get("command"), 120),
                        "command": _short(call.get("command") or "", 200),
                        "started_at": call.get("at"),
                        "running": True,
                    }
            elif use_id in self.stops:
                sid = self.stops.pop(use_id)
                if not c.get("is_error") or STOP_GONE.search(body):
                    self.shell_ended(sid, "stopped", e.get("timestamp"))

    def shell_notices(self, text: str, at: str | None) -> None:
        for block in text.split("<task-notification>")[1:]:
            if (m := NOTICE.search(block)) and m.group(2).strip() != "running":
                sid, status = m.group(1).strip(), m.group(2).strip()
                self.notices[sid] = at or datetime.now(UTC).isoformat()
                self.shell_ended(sid, status, at)

    def shell_status(self, a: dict) -> None:
        sid, shell = a.get("taskId"), a.get("shell") or {}
        if not sid or a.get("status") != "running" or a.get("taskType") not in (None, "local_bash"):
            return
        old = self.shells.get(sid) or {}
        command = shell.get("command") or old.get("command") or ""
        self.shells[sid] = {
            "id": sid,
            "kind": "process",
            "description": _short(a.get("description") or command, 120),
            "command": _short(command, 200),
            "started_at": old.get("started_at"),
            "running": True,
        }

    def shell_ended(self, sid: str, status: str, at: str | None) -> None:
        s = self.shells.get(sid)
        if not s or not s["running"]:
            return
        s.update(running=False, status=status, ended_at=at or datetime.now(UTC).isoformat())
        ended = [k for k, v in self.shells.items() if not v["running"]]
        for k in ended[: max(0, len(ended) - ENDED_KEEP)]:
            del self.shells[k]

    def processes(self, ended_limit: int = 5) -> list[dict]:
        """Running background shells, oldest first, then the few that ended last."""
        running = [s for s in self.shells.values() if s["running"]]
        running.sort(key=lambda s: s["started_at"] or "")
        ended = [s for s in self.shells.values() if not s["running"]]
        ended.sort(key=lambda s: s.get("ended_at") or "", reverse=True)
        return [dict(s) for s in running + ended[:ended_limit]]


INDEX = SessionIndex()
# per subagent transcript: the background shells that subagent started
_agent_shells: dict[Path, SessionIndex] = {}


def agent_shells(jsonl: Path, master: SessionIndex) -> int:
    """Background shells this subagent started that still run. They end by a notice in its own
    transcript or in the master's (it comes there once the agent is done), a stop call, or by
    missing from the list of running shells the master writes after a compaction."""
    idx = _agent_shells.setdefault(jsonl, SessionIndex())
    idx.update(jsonl)
    n = 0
    for s in idx.shells.values():
        if not s["running"] or s["id"] in master.notices:
            continue
        listed = master.shells.get(s["id"])
        if master.compacted_at and (s["started_at"] or "") < master.compacted_at:
            if not (listed and listed["running"]):
                continue
        n += 1
    return n


def strip_tags(prompt: str) -> str:
    """The user's text without the node's tags (see LEAD_TAG). Tags nest (`[context t3: me 09:58:
    [photo] ...]`); one cut off by the 300-character prompt limit takes the rest."""
    rest = prompt
    while rest.startswith("["):
        depth, end = 0, None
        for i, ch in enumerate(rest):
            depth += (ch == "[") - (ch == "]")
            if not depth:
                end = i
                break
        if not LEAD_TAG.fullmatch(rest[1:end]):
            break
        rest = "" if end is None else rest[end + 1 :].lstrip()
    return REPLY_TAIL.sub("", rest)


def is_scheduled(prompt: str, description: str = "", pattern: re.Pattern | None = None) -> bool:
    """`[scheduled]` prompts are background jobs; else try the pattern on the prompt's own text
    and the description."""
    if SCHEDULED_PROMPT.match(prompt):
        return True
    return bool(pattern and (pattern.search(strip_tags(prompt)) or pattern.search(description)))


def newest_session(project_dir: Path) -> Path | None:
    files = list(project_dir.glob("*.jsonl"))
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def took(e: dict, needle: str) -> bool:
    """The agent CLI took a typed message: a user prompt, or one it queued while busy (tool
    results that merely mention the text do not count)."""
    kind = e.get("type")
    if kind == "user" and not e.get("isMeta"):
        content = (e.get("message") or {}).get("content")
        if isinstance(content, list):
            content = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
        return isinstance(content, str) and needle in content
    if kind == "queue-operation" and e.get("operation") == "enqueue":
        return needle in _text(e.get("content"))
    if kind == "attachment":
        a = e.get("attachment") or {}
        return a.get("type") == "queued_command" and needle in _text(a.get("prompt"))
    return False


def find_message(path: Path, offset: int, needle: str) -> tuple[bool, int]:
    """Whether the transcript lines written after `offset` show the message starting with
    `needle` as taken; and the offset after the last complete line read."""
    try:
        with path.open("rb") as f:
            f.seek(offset)
            chunk = f.read()
    except OSError:
        return False, offset
    end = chunk.rfind(b"\n") + 1
    raw = needle.encode()
    for line in chunk[:end].split(b"\n"):
        if raw in line:
            try:
                if took(json.loads(line), needle):
                    return True, offset + end
            except ValueError:
                continue
    return False, offset + end


def first_timestamp(path: Path) -> str | None:
    try:
        with path.open("rb") as f:
            return json.loads(f.readline()).get("timestamp")
    except (OSError, ValueError):
        return None


def read_tail(path: Path, size: int = TAIL_BYTES) -> list[dict]:
    """Parse the last `size` bytes of a jsonl file without reading the whole file."""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - size))
            chunk = f.read()
    except OSError:
        return []
    lines = chunk.split(b"\n")
    if end > size:
        lines = lines[1:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def interrupted(entries: list[dict]) -> bool:
    """The newest conversation line of an agent transcript is the CLI's interrupt marker."""
    for e in reversed(entries):
        if e.get("type") in ("user", "assistant"):
            return bool(INTERRUPTED.match(_text((e.get("message") or {}).get("content")).lstrip()))
    return False


def last_said(entries: list[dict], kinds=("user", "assistant")) -> str | None:
    """Timestamp of the newest line of these kinds: when the agent last did something."""
    return next(
        (
            e["timestamp"]
            for e in reversed(entries)
            if e.get("type") in kinds and e.get("timestamp")
        ),
        None,
    )


def epoch(at: str | None) -> float | None:
    try:
        return datetime.fromisoformat(at).timestamp() if at else None
    except ValueError:
        return None


def ended_by_notice(last_at: str | None, notice_at: str | None) -> bool:
    """An end notice came after the agent's last transcript line. A stopped agent can be resumed,
    which writes newer lines and makes it run again."""
    if not notice_at:
        return False
    try:
        notice = datetime.fromisoformat(notice_at)
        return not last_at or notice >= datetime.fromisoformat(last_at)
    except ValueError:
        return False


def summarize_input(inp: dict) -> str:
    for key in ("description", "command", "file_path", "pattern", "url", "query", "prompt"):
        if isinstance(inp.get(key), str):
            return " ".join(inp[key].split())[:120]
    return ""


def activity(entries: list[dict]) -> list[dict]:
    """Assistant text, tool calls and short tool results, oldest first."""
    out = []
    for e in entries:
        content = (e.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        ts = e.get("timestamp")
        for c in content:
            kind = c.get("type")
            if e.get("type") == "assistant" and kind == "text" and c.get("text", "").strip():
                out.append({"at": ts, "kind": "text", "text": c["text"].strip()[:600]})
            elif kind == "tool_use":
                text = f"{c.get('name')} {summarize_input(c.get('input') or {})}".strip()
                out.append({"at": ts, "kind": "tool", "text": text})
            elif kind == "tool_result":
                body = c.get("content")
                if isinstance(body, list):
                    body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                if isinstance(body, str) and body.strip():
                    out.append({"at": ts, "kind": "result", "text": body.strip()[:300]})
    return out


def last_model(entries: list[dict]) -> str | None:
    """Model of the newest assistant reply (`claude-opus-5-5`), skipping the CLI's `<synthetic>`."""
    for e in reversed(entries):
        model = (e.get("message") or {}).get("model") if e.get("type") == "assistant" else None
        if isinstance(model, str) and model and not model.startswith("<"):
            return model
    return None


def agent_info(meta_path: Path) -> dict | None:
    jsonl = meta_path.with_name(meta_path.name.replace(".meta.json", ".jsonl"))
    try:
        meta_mtime = meta_path.stat().st_mtime
        jsonl_stat = jsonl.stat() if jsonl.exists() else None
    except OSError:
        return None
    stamp = (meta_mtime, jsonl_stat.st_size if jsonl_stat else 0)
    cached = _cache.get(meta_path)
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return None
    entries = read_tail(jsonl) if jsonl.exists() else []
    acts = activity(entries)
    tail = read_tail(jsonl, 4096) if jsonl.exists() else []
    last = next((a for a in reversed(acts) if a["kind"] != "result"), None)
    said = last_said(tail) or last_said(entries)
    replied = last_said(tail, ("assistant",)) or last_said(entries, ("assistant",))
    files_at = max(meta_mtime, jsonl_stat.st_mtime if jsonl_stat else 0)
    info = {
        "id": meta_path.name.removeprefix("agent-").removesuffix(".meta.json"),
        "type": meta.get("agentType", ""),
        "description": meta.get("description", ""),
        "tool_use_id": meta.get("toolUseId"),
        "depth": meta.get("spawnDepth"),
        "shape": meta.get("requestShape"),
        # the CLI writes `finished` when it ends; a conversation line after that (SendMessage
        # resumed it) makes it run again until it ends and writes the meta again
        "finished": bool(meta.get("finished")) and (epoch(said) or 0) <= meta_mtime + 2,
        "interrupted": interrupted(tail),
        # when it last replied; the file time only when no conversation line is known
        "touched": epoch(replied) or epoch(said) or files_at,
        # an unanswered user line after its last reply
        "asked": epoch(said) if replied and said and said > replied else None,
        "started_at": first_timestamp(jsonl) if jsonl.exists() else None,
        "last_at": said,
        "last_activity": last["text"][:200] if last else "",
        # reasoning effort of its newest API request, as recorded by the agent CLI
        "effort": last_used(jsonl) if jsonl.exists() else None,
        "model": last_model(entries) or meta.get("model"),
        "tail": acts[-30:],
    }
    _cache[meta_path] = (stamp, info)
    return info


def scan(
    project_dir: Path,
    finished_limit: int = 8,
    scheduled_limit: int = 16,
    pattern: re.Pattern | None = None,
    index: SessionIndex | None = None,
    stale_after: float = STALE_SECONDS,
) -> dict:
    session = newest_session(project_dir)
    if not session:
        return {"session": None, "active": [], "finished": []}
    index = index or INDEX
    index.update(session)
    sub = project_dir / session.stem / "subagents"
    infos = []
    now = time.time()
    for p in sub.glob("agent-*.meta.json"):
        if info := agent_info(p):
            prompt = index.spawned.get(info["tool_use_id"] or "", "")
            scheduled = is_scheduled(prompt, info["description"], pattern)
            waiting = info["asked"] and now - info["asked"] <= REPLY_WAIT_SECONDS
            stale = not info["finished"] and now - info["touched"] > stale_after and not waiting
            stopped = info["interrupted"] or ended_by_notice(
                info["last_at"], index.notices.get(info["id"])
            )
            # an agent whose background shell still runs counts as busy, even after its turn
            shells = agent_shells(p.with_name(p.name.replace(".meta.json", ".jsonl")), index)
            infos.append(
                {
                    **info,
                    "kind": "scheduled" if scheduled else "work",
                    "finished": (info["finished"] or stale or stopped) and not shells,
                    "shells": shells,
                }
            )
    active = sorted((i for i in infos if not i["finished"]), key=lambda i: i["started_at"] or "9")
    done = sorted((i for i in infos if i["finished"]), key=lambda i: i["last_at"] or "")
    done = done[::-1]
    work = [i for i in done if i["kind"] == "work"][:finished_limit]
    sched = [i for i in done if i["kind"] == "scheduled"][:scheduled_limit]
    finished = sorted(work + sched, key=lambda i: i["last_at"] or "", reverse=True)
    return {
        "session": session.stem,
        "active": active,
        "finished": finished,
        "effort": main_effort(session),
        # background shells of the master session (dev servers, tunnels, watchers): not work
        "processes": index.processes(),
    }


_main_effort: dict[Path, tuple[int, str | None]] = {}


def main_effort(session: Path) -> str | None:
    """Effort the master session used last, re-read only when the transcript grew."""
    try:
        size = session.stat().st_size
    except OSError:
        return None
    cached = _main_effort.get(session)
    if cached and cached[0] == size:
        return cached[1]
    level = last_used(session)
    _main_effort.clear()
    _main_effort[session] = (size, level)
    return level
