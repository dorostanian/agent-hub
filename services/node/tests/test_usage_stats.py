import asyncio
import json
from datetime import UTC, datetime, timedelta

import httpx

from node import usage_stats

from .test_node import node_with


def write_home(home, now):
    proj = home / ".claude/projects/x"
    (proj / "s1/subagents").mkdir(parents=True)

    def at(days):
        return (now - timedelta(days=days)).astimezone(UTC).isoformat().replace("+00:00", "Z")

    def msg(i, days, out, tools=0):
        content = [{"type": "tool_use", "name": "Agent"}] * tools
        m = {"id": f"m{i}", "model": "claude-opus-5-5", "usage": {"output_tokens": out}}
        return {"type": "assistant", "timestamp": at(days), "message": {**m, "content": content}}

    # $10/day before (400k output at $25/M), $50 today with 3 spawns in one [web] turn
    lines = [msg(d, d, 400_000) for d in range(1, 6)]
    lines += [{"type": "user", "message": {"content": "[web] hi"}}, msg(99, 0, 2_000_000, 3)]
    (proj / "s1.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
    (proj / "s1/subagents/a.jsonl").write_text(json.dumps(msg(100, 0, 0, tools=5)))
    log = home / usage_stats.COMPACT_LOG
    log.parent.mkdir(parents=True)
    log.write_text(f"{str(now - timedelta(hours=2))[:19]} compacted: context 200k\nnoise\n")


def test_collect(tmp_path):
    now = datetime.now().replace(microsecond=0)
    write_home(tmp_path, now)
    s = usage_stats.collect(tmp_path, now)
    assert (s["cost_day"], s["cost_median"]) == (50.0, 10.0)
    assert s["compactions_day"] == 1 and s["spawns_hour"] == 3 == s["spawns_hour_max"]
    assert (s["turns"], s["tools_per_turn_p90"], s["turns_over_6"]) == (1, 3, 0)


def test_collect_month_and_credits(tmp_path):
    now = datetime(2026, 11, 3, 12)
    write_home(tmp_path, now)
    hit = now - timedelta(hours=1)
    reset = (now + timedelta(days=2)).timestamp()
    history = tmp_path / "usage-history.json"
    samples = [[(now - timedelta(days=1)).timestamp(), 100, reset - 7 * 86400]]  # older window
    samples += [[(now - timedelta(days=1)).timestamp(), 97, reset], [hit.timestamp(), 100, reset]]
    history.write_text(json.dumps({"samples": samples}))
    s = usage_stats.collect(tmp_path, now, history=history)
    # Nov 1 and 2 at $10, today $50; the $50 message (now) is after the limit was hit
    assert s["cost_month"] == 70.0 and s["cost_credits"] == 50.0
    assert s["credits_since"] == hit.isoformat()
    samples[-1][1] = 99  # back under the limit: no credits
    history.write_text(json.dumps({"samples": samples}))
    s = usage_stats.collect(tmp_path, now, history=history)
    assert s["credits_since"] is None and s["cost_credits"] is None


def test_collect_empty_home(tmp_path):
    s = usage_stats.collect(tmp_path)
    assert s["cost_day"] == 0 and s["compactions_day"] is None and s["turns"] == 0


def test_push_system_sends_usage_stats(tmp_path, monkeypatch):
    now = datetime.now().replace(microsecond=0)
    write_home(tmp_path, now)
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    node = node_with(tmp_path, handler)
    monkeypatch.setattr(node, "provider", lambda: "claude")
    asyncio.run(node.push_system())  # no claude_projects: nothing scanned
    node.cfg.claude_projects = tmp_path / ".claude/projects"
    calls = []
    real = usage_stats.collect
    collect = lambda home, **kw: calls.append(home) or real(home, **kw)  # noqa: E731
    monkeypatch.setattr(usage_stats, "collect", collect)
    asyncio.run(node.push_system())
    asyncio.run(node.push_system())  # cached for 10 minutes
    assert "usage_stats" not in seen[0] and calls == [tmp_path]
    assert seen[1]["usage_stats"]["cost_day"] == 50.0 == seen[2]["usage_stats"]["cost_day"]
