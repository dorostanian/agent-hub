"""Subagent detection from the newest session transcript folder."""

import json
from pathlib import Path

TAIL_BYTES = 64 * 1024
_cache: dict[Path, tuple[tuple[float, int], dict]] = {}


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
        stamp = (meta_path.stat().st_mtime, jsonl.stat().st_size if jsonl.exists() else 0)
    except OSError:
        return None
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
        "depth": meta.get("spawnDepth"),
        "shape": meta.get("requestShape"),
        "finished": bool(meta.get("finished")),
        "started_at": first_timestamp(jsonl) if jsonl.exists() else None,
        "last_at": next((e["timestamp"] for e in reversed(tail) if e.get("timestamp")), None),
        "last_activity": last["text"][:200] if last else "",
        "tail": acts[-30:],
    }
    _cache[meta_path] = (stamp, info)
    return info


def scan(project_dir: Path, finished_limit: int = 8) -> dict:
    session = newest_session(project_dir)
    if not session:
        return {"session": None, "active": [], "finished": []}
    sub = project_dir / session.stem / "subagents"
    infos = [i for p in sub.glob("agent-*.meta.json") if (i := agent_info(p))]
    active = sorted((i for i in infos if not i["finished"]), key=lambda i: i["started_at"] or "9")
    done = sorted((i for i in infos if i["finished"]), key=lambda i: i["last_at"] or "")
    return {"session": session.stem, "active": active, "finished": done[::-1][:finished_limit]}
