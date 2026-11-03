"""CPU, memory and battery of this machine for the hub's sidebar (macOS and Linux), plus the
plan usage the status line wrapper saved."""

import json
import os
from datetime import datetime
from pathlib import Path

import psutil

GB = 1024**3
DAY = 86400
WEEK = 7 * DAY
# usage history: one sample when the weekly % changed or every 5 min, kept for 8 days
SAMPLE_EVERY = 300
KEEP = 8 * DAY
# relative price of a token type: a day's share of the week's use is read off the transcripts
TOKEN_WEIGHT = {
    "input_tokens": 1.0,
    "output_tokens": 5.0,
    "cache_creation_input_tokens": 1.25,
    "cache_read_input_tokens": 0.1,
}


def battery() -> dict | None:
    """Charge %, plugged in, seconds left on battery (None when unknown or charging); None
    without a battery (desktops, servers)."""
    try:
        b = psutil.sensors_battery()
    except (AttributeError, NotImplementedError, OSError):
        return None
    if b is None:
        return None
    left = b.secsleft if isinstance(b.secsleft, int) and b.secsleft >= 0 else None
    return {"percent": round(b.percent), "plugged": bool(b.power_plugged), "secs_left": left}


def collect() -> dict:
    """CPU % since the previous call (the first call primes the counter and reports 0),
    memory % used (total minus available), load average, memory in GB and the battery (left
    out without one)."""
    mem = psutil.virtual_memory()
    out = {
        "cpu": round(psutil.cpu_percent(interval=None), 1),
        "mem": round(mem.percent, 1),
        "load": [round(x, 2) for x in os.getloadavg()],
        "cores": psutil.cpu_count() or 0,
        "mem_used_gb": round((mem.total - mem.available) / GB, 1),
        "mem_total_gb": round(mem.total / GB, 1),
    }
    if bat := battery():
        out["battery"] = bat
    return out


def plan_usage(path: Path) -> dict | None:
    """Used % and reset time (epoch s) of the 5-hour and weekly windows that bin/statusline-usage
    saved, with `at` (when the status line saw them); None without a readable file."""
    try:
        d = json.loads(path.read_text())
        out = {
            k: {
                "used_percentage": min(max(float(w["used_percentage"]), 0), 100),
                "resets_at": int(w["resets_at"]),
            }
            for k in ("five_hour", "seven_day")
            if isinstance(w := d.get(k), dict)
        }
        return {**out, "at": int(d["at"])} if out else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _load(path: Path) -> dict:
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)
    except OSError:
        pass


def record_usage(path: Path, usage_at: int, week: dict, now: float) -> list[tuple]:
    """Keep the weekly reading (`usage_at`, used %, reset time) in the history file `path` when it
    is newer than the last sample and either changed or 5 min on; samples older than 8 days go.
    Returns the samples, oldest first."""
    try:
        samples = [(int(a), float(u), int(r)) for a, u, r in _load(path).get("samples", [])]
    except (ValueError, TypeError):
        samples = []
    kept = [s for s in samples if s[0] >= now - KEEP]
    new = (usage_at, float(week["used_percentage"]), int(week["resets_at"]))
    last = kept[-1] if kept else None
    if last is None or (
        usage_at > last[0] and (new[1:] != last[1:] or usage_at - last[0] >= SAMPLE_EVERY)
    ):
        kept.append(new)
    if kept != samples:
        _save(path, {"samples": kept})
    return kept


def token_use(projects: Path, begun: float, midnight: float, until: float) -> tuple[float, float]:
    """Weighted tokens (TOKEN_WEIGHT) the agent CLI logged under `projects` (every session and
    subagent transcript) from `begun` to `until`, and the part of it since `midnight`. A message
    is logged once per content block, so the biggest record of each counts."""
    best: dict = {}
    try:
        files = [p for p in projects.rglob("*.jsonl") if p.stat().st_mtime >= begun]
    except OSError:
        return 0.0, 0.0
    for p in files:
        try:
            with p.open("rb") as f:
                for n, line in enumerate(f):
                    if b'"output_tokens"' not in line:
                        continue
                    try:
                        o = json.loads(line)
                        m, u = o["message"], o["message"]["usage"]
                        at = datetime.fromisoformat(o["timestamp"]).timestamp()
                        w = sum(k_w * (u.get(k) or 0) for k, k_w in TOKEN_WEIGHT.items())
                        key = (m["id"], o.get("requestId")) if m.get("id") else (str(p), n)
                    except (ValueError, TypeError, KeyError, AttributeError):
                        continue
                    if begun <= at < until and w > best.get(key, (0, -1))[1]:
                        best[key] = (at, w)
        except OSError:
            continue
    return sum(w for _, w in best.values()), sum(w for at, w in best.values() if at >= midnight)


def _day_start(
    readings: list[tuple[int, float]], begun: float, midnight: float, projects: Path | None
) -> tuple[float, int, bool, str] | None:
    """Weekly used % at the start of today as (used, reading time, estimated, how); None without
    a reading from today or the day before. `readings` are (time, used %) of this window, oldest
    first. A window that began today starts at 0, the last reading of the day before is the start,
    else the first reading of today is later than the start and the use before it is estimated:
    the week's used % times the share of the week's tokens before midnight, or without
    transcripts, even use over the week."""
    if begun >= midnight:
        return 0.0, int(begun), False, "window"
    if prior := [r for r in readings if midnight - DAY <= r[0] < midnight]:
        return prior[-1][1], prior[-1][0], False, "reading"
    if not (today := [r for r in readings if r[0] >= midnight]):
        return None
    at, used = today[0]
    if projects:
        week_w, today_w = token_use(projects, begun, midnight, at)
        if week_w > 0:
            return used * (1 - today_w / week_w), at, True, "tokens"
    return used * (midnight - begun) / (at - begun), at, True, "pace"


def day_quota(
    usage: dict,
    path: Path,
    now: datetime | None = None,
    *,
    history: Path | None = None,
    projects: Path | None = None,
) -> dict | None:
    """Today's share of the weekly quota, in % of the week: the weekly % left at the start of
    today (local time) divided by the days to the weekly reset (counting today, fractional, at
    least 1), and what is left of it after the use since. `path` keeps one snapshot of the start
    per local date and window (`_day_start`; `estimated` while no reading from before the day
    exists); `history` keeps the readings (`record_usage`) that give the next days an exact
    start; `projects` holds the transcripts for the estimate. None without a running weekly
    window, or when the last reading is older than the day before."""
    week = usage.get("seven_day")
    now = now or datetime.now()
    if not week or week["resets_at"] <= now.timestamp():
        return None
    today = now.date().isoformat()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    begun = week["resets_at"] - WEEK
    samples = record_usage(history, usage["at"], week, now.timestamp()) if history else []
    try:
        snap = _load(path)
        ok = snap["date"] == today and abs(snap["resets_at"] - week["resets_at"]) < 3600
        # a snapshot without the flag is from before the estimate: kept only when it was a
        # reading from before midnight, else it was the first reading of the day and partial
        ok = ok and ("estimated" in snap or snap["at"] < midnight)
        snap = (
            {
                **snap,
                "used": float(snap["used"]),
                "at": int(snap["at"]),
                "estimated": bool(snap.get("estimated")),
            }
            if ok
            else None
        )
    except (ValueError, TypeError, KeyError):
        snap = None
    if snap is None:
        window = {(a, u) for a, u, r in samples if abs(r - week["resets_at"]) < 3600}
        readings = sorted(window | {(usage["at"], week["used_percentage"])})
        if not (start := _day_start(readings, begun, midnight, projects)):
            return None
        used, at, estimated, how = start
        snap = {
            "date": today,
            "used": round(used, 2),
            "resets_at": week["resets_at"],
            "at": at,
            "estimated": estimated,
            "how": how,
        }
        _save(path, snap)
    days = max(1.0, (week["resets_at"] - max(midnight, begun)) / 86400)
    budget = max(0.0, 100 - snap["used"]) / days
    spent = max(0.0, week["used_percentage"] - snap["used"])
    return {
        "budget": round(budget, 2),
        "used": round(spent, 2),
        "left": round(min(budget, max(0.0, budget - spent)), 2),
        "start_used": round(snap["used"], 2),
        "start_at": snap["at"],
        "estimated": snap["estimated"],
    }
