import json
import sqlite3
from datetime import UTC, datetime, timedelta

from app import audit

NOW = datetime(2026, 11, 15, 12, 0, 0)


def fixture_db(tmp_path):
    path = tmp_path / "hub.db"
    db = sqlite3.connect(path)
    db.executescript("""
        create table hosts (id int, name text, last_seen text, effort json,
          effort_applied json, info json);
        create table messages (id int, host_id int, direction text, kind text, text text, html text,
          reply_to int, created_at text, thread_id int);
        create table threads (id int, host_id int, title text, note text, summary_at text);
        create table thread_pins (id int, thread_id int, updated_at text);
        create table thread_checklist (id int, thread_id int, text text, kind text, status text,
          created_at text);
        """)
    t = lambda m: str(NOW - timedelta(minutes=m))  # noqa: E731
    eff = json.dumps({"main": "medium", "claude": {"main": "claude-opus-5-5"}})
    info = {
        "host": {
            "agent": "claude",
            "model": "claude-opus-5-5",
            "effort": "medium",
            "context_tokens": 1000,
        },
        "rules": {"shared": {"sha": "abc1234"}},
        "knowledge": {"at": t(60)},
    }
    bad = dict(info, host=dict(info["host"], context_tokens=300_000, model="x"))
    db.executemany(
        "insert into hosts values (?,?,?,?,?,?)",
        [
            (1, "good", t(1), eff, eff, json.dumps(info)),
            (2, "bad", t(1), eff, eff, json.dumps(bad)),
        ],
    )
    db.executemany(
        "insert into threads values (?,?,?,?,?)",
        [(1, 1, "Inbox", "", t(0)), (2, 2, "Inbox", "", t(0)), (3, 2, "Work", "", t(0))],
    )
    card = '🛠 <b>Done</b>\n<pre class="openui">root = Card("x", [])</pre>'
    db.executemany(
        "insert into messages values (?,?,?,?,?,?,?,?,?)",
        [
            (1, 1, "in", "text", "hi", "", None, t(10), 1),
            (2, 1, "out", "text", card, "", 1, t(9.5), 1),
            (3, 2, "in", "text", "hi", "", None, t(120), 2),
            (4, 2, "out", "text", "done • a • b see #123", "", None, t(10), 3),
            (5, 2, "in", "text", "old", "", None, str(NOW - timedelta(days=2)), 2),
        ],
    )
    db.executemany("insert into thread_pins values (?,?,?)", [(i, 3, t(0)) for i in range(5)])
    db.executemany(
        "insert into thread_checklist values (?,?,?,?,?,?)",
        [
            (1, 3, "merge the PR", "robot", "open", t(0)),
            (2, 3, "old thing", "human", "open", str(NOW - timedelta(days=3))),
        ],
    )
    db.commit()
    return path


def by_name(checks):
    return {c["check"]: c["ok"] for c in checks}


def test_hub_audit(tmp_path):
    res = audit.hub_audit(fixture_db(tmp_path), 72, NOW, "abc1234ffff")
    assert all(by_name(res["good"]).values()), res["good"]
    bad = by_name(res["bad"])
    for name in (
        "openui_rate",
        "title_ok",
        "bare_ref",
        "unanswered",
        "effort_model",
        "context",
        "inbox_old",
        "pins_many",
        "checklist_old",
        "robot_needs_human",
    ):
        assert not bad[name], name
    assert audit.main(["--db", str(tmp_path / "hub.db")]) == 1


def test_bare_ref_ignores_code_and_w():
    ms = [
        {
            "id": 1,
            "direction": "out",
            "kind": "text",
            "html": "",
            "text": "🛠 <b>x</b> #w123 `#456` repo#789",
            "reply_to": None,
            "created_at": str(NOW),
        }
    ]
    assert by_name(audit.message_checks(ms, NOW))["bare_ref"]


def test_notify_only_new(tmp_path, monkeypatch):
    state = tmp_path / "s.json"
    res = {"h": [{"check": "a", "ok": False, "value": "1"}]}
    sent = []
    monkeypatch.setattr(audit.subprocess, "run", lambda cmd, check: sent.append(cmd))
    assert "openui" in audit.notify(res, state, dry_run=False)
    assert sent[0][-2:] == ["--thread", "Monitoring"]
    assert audit.notify(res, state, dry_run=False) is None
    assert len(sent) == 1


def test_local_tool_calls(tmp_path):
    proj = tmp_path / ".claude/projects/x"
    proj.mkdir(parents=True)
    use = {"type": "assistant", "message": {"content": [{"type": "tool_use"}]}}
    lines = [
        {"type": "user", "message": {"content": "[web] hi"}},
        use,
        use,
        use,
        {"type": "user", "message": {"content": "[web] again"}},
        use,
    ]
    (proj / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
    c = audit.tool_calls_check(tmp_path / ".claude/projects", NOW - timedelta(days=9999))
    assert "turns=2" in c["value"] and not c["ok"]


def test_origin_sha_grace():
    ct = int(NOW.replace(tzinfo=UTC).timestamp())
    assert audit.origin_sha(f"abc {ct - 3600}\n", NOW) is None
    assert audit.origin_sha(f"abc {ct - 3 * 3600}\n", NOW) == "abc"
    assert audit.origin_sha("", NOW) is None


def test_notify_failed_send_retries(tmp_path, monkeypatch):
    state = tmp_path / "s.json"
    res = {"h": [{"check": "a", "ok": False, "value": "1"}]}

    def boom(cmd, check):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(audit.subprocess, "run", boom)
    try:
        audit.notify(res, state, dry_run=False)
    except FileNotFoundError:
        pass
    assert not state.exists()
    sent = []
    monkeypatch.setattr(audit.subprocess, "run", lambda cmd, check: sent.append(cmd))
    assert audit.notify(res, state, dry_run=False)
    assert sent[0][0].endswith("services/node/bin/hub-notify")


def test_usage_checks(tmp_path):
    proj = tmp_path / "p"
    (proj / "x/s1/subagents").mkdir(parents=True)
    now = datetime.now().replace(microsecond=0)

    def at(days):
        return (now - timedelta(days=days)).astimezone(UTC).isoformat().replace("+00:00", "Z")

    def msg(i, days, out, tools=0):
        content = [{"type": "tool_use", "name": "Agent"}] * tools
        usage = {"input_tokens": 0, "output_tokens": out}
        m = {"id": f"m{i}", "model": "claude-opus-5-5", "usage": usage, "content": content}
        return {"type": "assistant", "timestamp": at(days), "message": m}

    # $10/day on prior days (400k output tokens at $25/M), $50 today, 16 spawns now
    lines = [msg(d, d, 400_000) for d in range(1, 6)] + [msg(99, 0, 2_000_000, tools=16)]
    lines.append(lines[-1])  # streamed duplicate counted once
    (proj / "x/s1.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
    sub = [msg(100, 0, 0, tools=5)]
    (proj / "x/s1/subagents/a.jsonl").write_text(json.dumps(sub[0]))
    by = {c["check"]: c for c in audit.usage_checks(proj, now)}
    assert not by["cost_day"]["ok"] and "$50 today, median $10" in by["cost_day"]["value"]
    assert not by["spawns_hour"]["ok"]


def test_compactions_day(tmp_path):
    log = tmp_path / "Library/Logs/agent-hub-assistant/compact.err"
    log.parent.mkdir(parents=True)
    now = datetime(2026, 11, 15, 12, 0, 0)
    rows = [f"2026-11-15 0{i}:00:00 compacted: context 200k" for i in range(6)]
    log.write_text("\n".join(rows))
    (tmp_path / ".claude/projects").mkdir(parents=True)
    by = {c["check"]: c for c in audit.local_audit(tmp_path, now, 24)["local"]}
    assert not by["compactions_day"]["ok"] and by["compactions_day"]["value"] == "6"


def test_ui_monitor_uses_audit_limits():
    """The Monitor tab repeats the audit limits in TypeScript; keep them equal."""
    import re

    ts = (audit.REPO / "services/ui/src/lib/monitor.ts").read_text()
    consts = dict(re.findall(r"export const (\w+) = ([\d.]+);", ts))
    assert float(consts["COMPACTS_PER_DAY"]) == audit.COMPACTS_PER_DAY
    assert float(consts["SPAWNS_PER_HOUR"]) == audit.SPAWNS_PER_HOUR
    assert float(consts["COST_DAY_MIN"]) == audit.COST_DAY_MIN
