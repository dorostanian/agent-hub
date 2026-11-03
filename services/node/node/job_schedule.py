"""When a scheduled job runs: the hub's schedule per job applied to the job's launchd plist.

A schedule is one of `{"off": true}`, `{"every": 30, "from": "08:00", "to": "22:00"}` (minutes,
window optional) or `{"at": ["08:00", "12:30"]}`, each with optional `"days": [1, 2, 3, 4, 5]`
(0 = Sunday, like launchd's Weekday). It becomes the plist's StartCalendarInterval. No schedule
(None) restores the one in assistant/launchd's template. Only stdlib plus info.run.
"""

import json
import os
import plistlib
import re
from pathlib import Path

from . import info

CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
MIN_EVERY, MAX_EVERY = 15, 720


def minutes(value) -> int | None:
    m = CLOCK.match(value) if isinstance(value, str) else None
    return int(m[1]) * 60 + int(m[2]) if m else None


def normalize(spec) -> dict | None:
    """The schedule in its stored shape, or None when it is not a valid one."""
    if not isinstance(spec, dict):
        return None
    days = spec.get("days")
    if days is not None:
        if not isinstance(days, list) or not all(type(d) is int and 0 <= d <= 6 for d in days):
            return None
        days = sorted(set(days))
        days = None if len(days) in (0, 7) else days
    out: dict = {}
    if spec.get("off") is True:
        return {"off": True}
    if (every := spec.get("every")) is not None:
        if type(every) is not int or not MIN_EVERY <= every <= MAX_EVERY:
            return None
        start, end = minutes(spec.get("from") or "00:00"), minutes(spec.get("to") or "23:59")
        if start is None or end is None or end < start:
            return None
        out = {"every": every, "from": spec.get("from") or "00:00", "to": spec.get("to") or "23:59"}
    elif isinstance(at := spec.get("at"), list):
        if not at or len(at) > 24 or any(minutes(t) is None for t in at):
            return None
        out = {"at": sorted(set(at))}
    else:
        return None
    if days:
        out["days"] = days
    return out


def clock_times(spec: dict) -> list[int]:
    if "at" in spec:
        return sorted({minutes(t) for t in spec["at"]})
    return list(range(minutes(spec["from"]), minutes(spec["to"]) + 1, spec["every"]))


def intervals(spec: dict) -> list[dict]:
    """StartCalendarInterval entries of a normalized schedule; none for off."""
    if spec.get("off"):
        return []
    out = []
    for day in spec.get("days") or [None]:
        for t in clock_times(spec):
            entry = {"Hour": t // 60, "Minute": t % 60}
            out.append({"Weekday": day, **entry} if day is not None else entry)
    return out


def as_list(cal) -> list[dict]:
    return [dict(e) for e in cal] if isinstance(cal, list) else [dict(cal)] if cal else []


def key(entry: dict) -> tuple:
    return (entry.get("Weekday", -1), entry.get("Hour", -1), entry.get("Minute", -1))


def template_calendar(assistant_dir: Path, label: str) -> list[dict]:
    try:
        plist = plistlib.loads((assistant_dir / "launchd" / f"{label}.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return []
    return as_list(plist.get("StartCalendarInterval"))


def apply(launch_agents: Path, assistant_dir: Path, job: str, spec) -> bool:
    """Write the schedule into the job's plist and reload the job; True when it changed.
    `spec` None = the template's schedule. An invalid schedule or a missing plist changes nothing.
    """
    label = f"{info.LABEL_PREFIX}{job}"
    path = launch_agents / f"{label}.plist"
    if job not in info.RUN_JOBS:
        return False
    given = spec is not None
    spec = normalize(spec)
    if given and spec is None:
        return False
    try:
        plist = plistlib.loads(path.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return False
    want = intervals(spec) if spec else template_calendar(assistant_dir, label)
    want.sort(key=key)
    if sorted(as_list(plist.get("StartCalendarInterval")), key=key) == want:
        return False
    if want:
        plist["StartCalendarInterval"] = want[0] if len(want) == 1 else want
    else:
        plist.pop("StartCalendarInterval", None)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(plistlib.dumps(plist))
    temp.replace(path)
    domain = f"gui/{os.getuid()}"
    info.run(["launchctl", "bootout", f"{domain}/{label}"], timeout=10)
    info.run(["launchctl", "bootstrap", domain, str(path)], timeout=10)
    return True


APPLIED = "job-schedules.json"


def sync(launch_agents: Path, assistant_dir: Path, settings: dict) -> bool:
    """Apply the hub's schedules (`settings[job]["schedule"]`). A job whose schedule was removed
    gets the template's back; a job the app never scheduled keeps whatever its plist says (it may
    be edited on the host). True when a plist changed."""
    path = assistant_dir / APPLIED
    try:
        applied = set(json.loads(path.read_text()))
    except (OSError, ValueError, TypeError):
        applied = set()
    changed = False
    for job in info.RUN_JOBS:
        conf = settings.get(job)
        spec = normalize(conf.get("schedule")) if isinstance(conf, dict) else None
        if spec is None and job not in applied:
            continue
        changed = apply(launch_agents, assistant_dir, job, spec) or changed
        applied.add(job) if spec else applied.discard(job)
    path.write_text(json.dumps(sorted(applied)))
    return changed
