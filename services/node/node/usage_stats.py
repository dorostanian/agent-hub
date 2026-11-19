"""Usage stats from this machine's transcripts and compact log: daily cost estimate, compactions,
spawns per hour and tool calls per turn. The node reports them to the hub; the hub's local audit
(services/hub/app/audit.py --local) scores the same numbers."""

import json
from datetime import datetime, timedelta
from pathlib import Path

# USD per million tokens (input, output, cache write, cache read); list-price estimate
PRICES = {
    "opus": (5.0, 25.0, 6.25, 0.5),
    "sonnet": (3.0, 15.0, 3.75, 0.3),
    "haiku": (1.0, 5.0, 1.25, 0.1),
}
COMPACT_LOG = "Library/Logs/agent-hub-assistant/compact.err"


def p90(xs: list[float]) -> float:
    return sorted(xs)[int(0.9 * len(xs))] if xs else 0


def price(model: str, u: dict) -> float:
    p = next((v for k, v in PRICES.items() if k in (model or "")), PRICES["opus"])
    toks = (
        u.get("input_tokens", 0),
        u.get("output_tokens", 0),
        u.get("cache_creation_input_tokens", 0),
        u.get("cache_read_input_tokens", 0),
    )
    return sum(t * r for t, r in zip(toks, p, strict=True)) / 1e6


def scan_usage(
    projects: Path, now: datetime, days: int = 14
) -> tuple[dict[str, float], dict[str, int]]:
    """Estimated cost per local day (all transcripts, subagents too) and main-session Agent/Task
    spawns per local hour over the last day. Times are naive local, like `now`."""
    since = now - timedelta(days=days)
    cost: dict[str, float] = {}
    spawns: dict[str, int] = {}
    seen = set()
    for f in projects.glob("**/*.jsonl"):
        if datetime.fromtimestamp(f.stat().st_mtime) < since:
            continue
        sub = "subagents" in f.parts
        for line in f.open(errors="ignore"):
            if '"assistant"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            m = e.get("message") or {}
            if e.get("type") != "assistant" or not e.get("timestamp"):
                continue
            at = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00"))
            at = at.astimezone().replace(tzinfo=None)
            if at < since:
                continue
            if m.get("id") not in seen and m.get("usage"):
                seen.add(m.get("id"))
                key = str(at)[:10]
                cost[key] = cost.get(key, 0) + price(m.get("model", ""), m["usage"])
            if not sub and isinstance(m.get("content"), list):
                n = sum(
                    c.get("type") == "tool_use" and c.get("name") in ("Agent", "Task")
                    for c in m["content"]
                )
                if n and now - at < timedelta(days=1):
                    spawns[str(at)[:13]] = spawns.get(str(at)[:13], 0) + n
    return cost, spawns


def cost_today_median(cost: dict[str, float], now: datetime) -> tuple[float, float]:
    today = cost.get(str(now)[:10], 0)
    before = sorted(v for k, v in cost.items() if k < str(now)[:10])
    return today, before[len(before) // 2] if before else 0


def tool_counts(projects: Path, since: datetime) -> list[int]:
    """Tool calls the main session made per [web] turn (subagent transcripts skipped)."""
    counts = []
    for f in projects.glob("*/*.jsonl"):
        if datetime.fromtimestamp(f.stat().st_mtime) < since:
            continue
        n = None
        for line in f.open(errors="ignore"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            content = (e.get("message") or {}).get("content")
            if e.get("type") == "user":
                text = content if isinstance(content, str) else ""
                if isinstance(content, list):
                    text = " ".join(c.get("text", "") for c in content if c.get("type") == "text")
                if text:
                    if n is not None:
                        counts.append(n)
                    n = 0 if text.lstrip().startswith("[web]") else None
            elif e.get("type") == "assistant" and n is not None and isinstance(content, list):
                n += sum(c.get("type") == "tool_use" for c in content)
        if n is not None:
            counts.append(n)
    return counts


def compact_lines(log: Path) -> list[str]:
    """Timestamped lines of the compact log (last 2000), [] when there is no log."""
    if not log.exists():
        return []
    return [ln for ln in log.read_text(errors="ignore").splitlines()[-2000:] if ln[:4].isdigit()]


def compactions_day(lines: list[str], now: datetime) -> int:
    day = str(now - timedelta(days=1))[:19]
    return sum(" compacted: " in ln or " restarted: " in ln for ln in lines if ln[:19] > day)


def credits_since(history: Path | None, now: datetime) -> datetime | None:
    """When the running weekly window hit 100% (from sysstat's usage history): from then on the
    agent runs on usage credits. None while under the limit or without a history."""
    try:
        samples = json.loads(history.read_text())["samples"] if history else []
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not samples or samples[-1][2] <= now.timestamp() or samples[-1][1] < 100:
        return None
    window = [s for s in samples if s[2] == samples[-1][2]]
    return datetime.fromtimestamp(next(s[0] for s in window if s[1] >= 100))


def cost_since(projects: Path, since: datetime) -> float:
    """Estimated cost of every transcript message from `since` (naive local) on."""
    total, seen = 0.0, set()
    for f in projects.glob("**/*.jsonl"):
        if datetime.fromtimestamp(f.stat().st_mtime) < since:
            continue
        for line in f.open(errors="ignore"):
            if '"usage"' not in line:
                continue
            try:
                e = json.loads(line)
                m = e["message"]
                at = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00"))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if e.get("type") != "assistant" or not m.get("usage") or m.get("id") in seen:
                continue
            if at.astimezone().replace(tzinfo=None) >= since:
                seen.add(m.get("id"))
                total += price(m.get("model", ""), m["usage"])
    return total


def collect(
    home: Path, now: datetime | None = None, hours: int = 24, history: Path | None = None
) -> dict:
    """The stats the node reports to the hub. compactions_day is None without a compact log;
    credits_since/cost_credits are None while the weekly plan limit is not reached."""
    now = now or datetime.now().replace(microsecond=0)
    projects = home / ".claude/projects"
    cost, spawns = scan_usage(projects, now, max(14, now.day))
    recent = {k: v for k, v in cost.items() if k >= str(now - timedelta(days=14))[:10]}
    today, med = cost_today_median(recent, now)
    credit = credits_since(history, now)
    counts = tool_counts(projects, now - timedelta(hours=hours))
    log = home / COMPACT_LOG
    return {
        "cost_day": round(today, 2),
        "cost_median": round(med, 2),
        "cost_month": round(sum(v for k, v in cost.items() if k[:7] == str(now)[:7]), 2),
        "credits_since": credit.isoformat() if credit else None,
        "cost_credits": round(cost_since(projects, credit), 2) if credit else None,
        "compactions_day": compactions_day(compact_lines(log), now) if log.exists() else None,
        "spawns_hour_max": max(spawns.values(), default=0),
        "spawns_hour": spawns.get(str(now)[:13], 0),
        "tools_per_turn_p90": p90(counts),
        "turns": len(counts),
        "turns_over_6": sum(c > 6 for c in counts),
        "at": now.isoformat(),
    }
