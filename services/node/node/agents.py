"""Subagent detection from the newest session transcript folder."""

import json
import re
import time
from pathlib import Path

from .effort import last_used

TAIL_BYTES = 64 * 1024
_cache: dict[Path, tuple[tuple[float, int], dict]] = {}
SCHEDULED_PROMPT = re.compile(r"^(?:\[web\] )?(?:\[#w\d+\] )?\[scheduled\]")
AGENT_CALL = re.compile(rb'"name":\s*"Agent"')
USER_LINE = re.compile(rb'"type":\s*"user"')
DEFAULT_SCHEDULED_PATTERN = r"(?i)mail-?watch|check-?in|morning brief|/update"
# A subagent whose files have not changed for this long counts as finished. Older agent CLI
# versions never wrote `finished`, so their agents would otherwise stay active forever.
STALE_SECONDS = 3600


class SessionIndex:
    """Reads the master session transcript incrementally and remembers, for every Agent
    tool call, the human prompt that preceded it."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.offset = 0
        self.last_prompt = ""
        self.spawned: dict[str, str] = {}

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
            if AGENT_CALL.search(line) or (USER_LINE.search(line) and b'"tool_result"' not in line):
                try:
                    self.feed(json.loads(line))
                except ValueError:
                    continue

    def feed(self, e: dict) -> None:
        content = (e.get("message") or {}).get("content")
        if e.get("type") == "user" and not e.get("isMeta"):
            if isinstance(content, list):
                content = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
            text = (content or "").strip() if isinstance(content, str) else ""
            if text and not text.startswith("<"):
                self.last_prompt = text[:300]
        elif e.get("type") == "assistant" and isinstance(content, list):
            for c in content:
                if c.get("type") == "tool_use" and c.get("name") == "Agent" and c.get("id"):
                    self.spawned[c["id"]] = self.last_prompt


INDEX = SessionIndex()


def is_scheduled(prompt: str, description: str = "", pattern: re.Pattern | None = None) -> bool:
    """`[scheduled]` prompts are background jobs; else try the pattern on prompt and description."""
    if SCHEDULED_PROMPT.match(prompt):
        return True
    return bool(pattern and (pattern.search(prompt) or pattern.search(description)))


def newest_session(project_dir: Path) -> Path | None:
    files = list(project_dir.glob("*.jsonl"))
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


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
    acts = activity(read_tail(jsonl)) if jsonl.exists() else []
    tail = read_tail(jsonl, 4096) if jsonl.exists() else []
    last = next((a for a in reversed(acts) if a["kind"] != "result"), None)
    info = {
        "id": meta_path.name.removeprefix("agent-").removesuffix(".meta.json"),
        "type": meta.get("agentType", ""),
        "description": meta.get("description", ""),
        "tool_use_id": meta.get("toolUseId"),
        "depth": meta.get("spawnDepth"),
        "shape": meta.get("requestShape"),
        "finished": bool(meta.get("finished")),
        "touched": max(meta_mtime, jsonl_stat.st_mtime if jsonl_stat else 0),
        "started_at": first_timestamp(jsonl) if jsonl.exists() else None,
        "last_at": next((e["timestamp"] for e in reversed(tail) if e.get("timestamp")), None),
        "last_activity": last["text"][:200] if last else "",
        # reasoning effort of its newest API request, as recorded by the agent CLI
        "effort": last_used(jsonl) if jsonl.exists() else None,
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
            stale = not info["finished"] and now - info["touched"] > stale_after
            infos.append(
                {
                    **info,
                    "kind": "scheduled" if scheduled else "work",
                    "finished": info["finished"] or stale,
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
