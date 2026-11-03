"""CPU, memory and battery of this machine for the hub's sidebar (macOS and Linux), plus the
plan usage the status line wrapper saved."""

import json
import os
from datetime import datetime
from pathlib import Path

import psutil

GB = 1024**3
WEEK = 7 * 86400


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


def day_quota(usage: dict, path: Path, now: datetime | None = None) -> dict | None:
    """Today's share of the weekly quota, in % of the week: the weekly % left at the start of
    today (local time) divided by the days to the weekly reset (counting today, fractional, at
    least 1), and what is left of it after the use since. `path` keeps one snapshot of the weekly
    used % per local date and window: the first reading of the day (the earliest one today when
    there is none yet), or 0 when the window began today. None without a running weekly window."""
    week = usage.get("seven_day")
    now = now or datetime.now()
    if not week or week["resets_at"] <= now.timestamp():
        return None
    today = now.date().isoformat()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    begun = week["resets_at"] - WEEK
    try:
        snap = json.loads(path.read_text())
        ok = snap["date"] == today and abs(snap["resets_at"] - week["resets_at"]) < 3600
        snap = {**snap, "used": float(snap["used"]), "at": int(snap["at"])} if ok else None
    except (OSError, ValueError, TypeError, KeyError):
        snap = None
    if snap is None:
        fresh = begun >= midnight  # a new window starts at 0 used
        snap = {
            "date": today,
            "used": 0.0 if fresh else week["used_percentage"],
            "resets_at": week["resets_at"],
            "at": int(begun) if fresh else usage["at"],
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f"{path.name}.tmp")
            tmp.write_text(json.dumps(snap))
            os.replace(tmp, path)
        except OSError:
            pass
    days = max(1.0, (week["resets_at"] - max(midnight, begun)) / 86400)
    budget = max(0.0, 100 - snap["used"]) / days
    spent = max(0.0, week["used_percentage"] - snap["used"])
    return {
        "budget": round(budget, 2),
        "used": round(spent, 2),
        "left": round(min(budget, max(0.0, budget - spent)), 2),
        "start_used": round(snap["used"], 2),
        "start_at": snap["at"],
    }
