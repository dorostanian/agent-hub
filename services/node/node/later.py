"""hub-later: one-off timed prompts the node keeps on disk, so they survive session and node
restarts (2026-11-10, w14500).

`hub-later 13:00 "<prompt>"` stores `{"id": "l3", "at": <local ISO time>, "prompt": ...}` in
later.json. The node checks it every watch loop round and types `[later] <prompt>` into the
session once the time came; an entry whose time passed more than LATE_AFTER ago (the node or the
session was down) is typed as `[later] (late, due 13:00) <prompt>`. An entry leaves the file only
after it was typed, so it fires once. Times are the node's local timezone. Only stdlib.
"""

import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .formatting import one_line

LATE_AFTER = timedelta(minutes=2)
MAX_PROMPT = 4000
CLOCK = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
OFFSET = re.compile(r"^\+(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?$")
_lock = threading.Lock()


def now_local() -> datetime:
    return datetime.now().astimezone()


def parse_when(when: str, now: datetime | None = None) -> datetime:
    """`HH:MM` (today, or tomorrow once passed), `YYYY-MM-DD HH:MM` or `+30m`/`+2h`/`+1h30m`/`+1d`
    as an aware time in the local zone. ValueError when it is none of these or lies in the past."""
    now = (now or now_local()).astimezone()
    text = " ".join(when.split())
    if m := OFFSET.match(text):
        if not any(m.groups()):
            raise ValueError(f"no amount in {when!r}")
        d, h, mins = (int(g or 0) for g in m.groups())
        return (now + timedelta(days=d, hours=h, minutes=mins)).replace(microsecond=0)
    day, _, clock = text.rpartition(" ")
    if (m := CLOCK.match(clock)) and (not day or DATE.match(day)):
        base = datetime.fromisoformat(day) if day else now.replace(tzinfo=None)
        naive = base.replace(hour=int(m[1]), minute=int(m[2]), second=0, microsecond=0)
        if not day and naive.astimezone() <= now:
            naive += timedelta(days=1)  # wall clock time tomorrow (astimezone handles DST)
        if (at := naive.astimezone()) <= now:
            raise ValueError(f"{text} is in the past")
        return at
    raise ValueError(f"not a time: {when!r} (use HH:MM, YYYY-MM-DD HH:MM or +30m)")


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {"next": 1, "items": []}
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"next": 1, "items": []}
    return data


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=1))
    temp.replace(path)


def add(path: Path, when: str, prompt: str, now: datetime | None = None) -> dict:
    prompt = one_line(prompt)
    if not prompt:
        raise ValueError("empty prompt")
    if len(prompt) > MAX_PROMPT:
        raise ValueError(f"prompt over {MAX_PROMPT} chars")
    at = parse_when(when, now)
    with _lock:
        data = load(path)
        n = int(data.get("next") or 1)
        item = {
            "id": f"l{n}",
            "at": at.isoformat(timespec="seconds"),
            "prompt": prompt,
            "created": (now or now_local()).isoformat(timespec="seconds"),
        }
        data["next"] = n + 1
        data["items"].append(item)
        save(path, data)
    return item


def listing(path: Path) -> list[dict]:
    return sorted(load(path)["items"], key=lambda i: datetime.fromisoformat(i["at"]))


def cancel(path: Path, lid: str) -> dict | None:
    with _lock:
        data = load(path)
        hit = next((i for i in data["items"] if i["id"] == lid), None)
        if hit:
            data["items"].remove(hit)
            save(path, data)
    return hit


def edit(path: Path, lid: str, when: str | None = None, prompt: str | None = None) -> dict | None:
    """New time and/or prompt for a waiting entry (same checks as add); None when it is gone."""
    at = parse_when(when).isoformat(timespec="seconds") if when else None
    if prompt is not None:
        prompt = one_line(prompt)
        if not prompt or len(prompt) > MAX_PROMPT:
            raise ValueError(f"prompt empty or over {MAX_PROMPT} chars")
    with _lock:
        data = load(path)
        hit = next((i for i in data["items"] if i["id"] == lid), None)
        if hit:
            hit.update({k: v for k, v in (("at", at), ("prompt", prompt)) if v})
            save(path, data)
    return hit


def due(path: Path, now: datetime | None = None) -> list[dict]:
    now = now or now_local()
    return [i for i in listing(path) if datetime.fromisoformat(i["at"]) <= now]


def line(item: dict, now: datetime | None = None) -> str:
    """`[later] <prompt>`, or `[later] (late, due 13:00) <prompt>` when it fires late."""
    now = now or now_local()
    at = datetime.fromisoformat(item["at"])
    if now - at <= LATE_AFTER:
        return f"[later] {item['prompt']}"
    when = at.astimezone(now.tzinfo)
    shown = when.strftime("%H:%M" if when.date() == now.date() else "%Y-%m-%d %H:%M")
    return f"[later] (late, due {shown}) {item['prompt']}"
