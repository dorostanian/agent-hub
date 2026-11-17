"""Daily limits for the main session, kept in the assistant's state dir (local date).

- daily-cap.json: compactions the node saw plus fresh restarts, at most LIMIT a day; past it the
  node skips the rules re-read after a compaction and refuses fresh restarts, and
  assistant-compact reads the same file before typing /compact (13-15 Nov 2026: 608 compactions,
  each followed by a re-read and a checklist sweep).
- last-sweep: the date of the last `[checklist] sweep` the node typed, at most one a day.
"""

import json
from datetime import date
from pathlib import Path

LIMIT = 3
CAP_FILE = "daily-cap.json"
SWEEP_FILE = "last-sweep"


def today() -> str:
    return date.today().isoformat()


def load(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / CAP_FILE).read_text())
    except (OSError, ValueError):
        data = {}
    if data.get("date") != today():
        data = {"date": today(), "events": [], "alerted": False}
    data["limit"] = LIMIT
    return data


def save(state_dir: Path, data: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp = state_dir / f"{CAP_FILE}.tmp"
    tmp.write_text(json.dumps(data))
    tmp.replace(state_dir / CAP_FILE)


def used(state_dir: Path) -> int:
    return len(load(state_dir)["events"])


def take(state_dir: Path, kind: str) -> bool:
    """Count one compaction or restart; False (not counted) once today's LIMIT is used."""
    data = load(state_dir)
    if len(data["events"]) >= LIMIT:
        return False
    data["events"].append(kind)
    save(state_dir, data)
    return True


def alert_due(state_dir: Path) -> bool:
    """True once a day: the first time the cap is hit."""
    data = load(state_dir)
    if data["alerted"]:
        return False
    data["alerted"] = True
    save(state_dir, data)
    return True


def sweep_due(state_dir: Path) -> bool:
    """True (and today written to last-sweep) when no sweep ran today."""
    path = state_dir / SWEEP_FILE
    try:
        if path.read_text().strip() == today():
            return False
    except OSError:
        pass
    state_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(today() + "\n")
    return True
