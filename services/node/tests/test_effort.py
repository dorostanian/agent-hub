"""Reasoning effort on the node. tmux is always mocked: nothing reaches a real session."""

import asyncio
import json
import threading
import time

import httpx
import pytest

from node import agents, effort, tmux
from node.config import Config
from node.main import Node

SETTINGS = {
    "model": "opus",
    "effortLevel": "xhigh",
    "modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 400000}},
}


@pytest.fixture
def sent(monkeypatch):
    """Record tmux injections instead of running tmux."""
    out: list[tuple[str, str]] = []
    monkeypatch.setattr(tmux, "send_text", lambda target, text: out.append((target, text)))
    monkeypatch.setattr(tmux, "send_key", lambda target, key: out.append((target, f"<{key}>")))
    monkeypatch.setattr(tmux, "capture", lambda target: "out\n────\n❯ \n────")
    monkeypatch.setattr(tmux, "tmux", lambda *a: pytest.fail(f"real tmux call {a}"))
    return out


def make_node(tmp_path, settings=None, inbox=False) -> Node:
    cfg = Config(
        name="n1",
        hub_url="http://hub",
        tmux_target="effort-test:",
        commands_file=tmp_path / "commands.json",
        inbox_log=tmp_path / "inbox.log" if inbox else None,
        claude_settings=settings,
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"prefs": {}})),
        base_url="http://hub/api/nodes/n1",
    )
    return Node(cfg, client)


def test_effort_sets_main_and_tells_assistant(tmp_path, sent):
    node = make_node(tmp_path)
    asyncio.run(node.handle({"cmd": "effort", "main": "low", "agents": "xhigh"}))
    assert sent == [
        ("effort-test:", "/effort low"),
        ("effort-test:", "[web] [effort] main low"),
        ("effort-test:", "[web] [effort] agents xhigh"),
    ]


def test_effort_skips_slash_command_for_opencode(tmp_path, sent, monkeypatch):
    monkeypatch.setattr(tmux, "capture", lambda target: "  ┃\n  ┃  Build\n  ╹▀▀▀▀▀▀▀▀\n")
    node = make_node(tmp_path)
    asyncio.run(node.handle({"cmd": "effort", "main": "low", "agents": "xhigh"}))
    assert sent == [
        ("effort-test:", "[web] [effort] main low"),
        ("effort-test:", "[web] [effort] agents xhigh"),
    ]


def test_effort_ignores_unknown_levels(tmp_path, sent):
    node = make_node(tmp_path)
    asyncio.run(node.handle({"cmd": "effort", "main": "turbo; rm -rf /", "agents": "high"}))
    assert sent == [("effort-test:", "[web] [effort] agents high")]


def test_effort_with_inbox_log_only_logs(tmp_path, sent):
    node = make_node(tmp_path, inbox=True)
    asyncio.run(node.handle({"cmd": "effort", "main": "low", "agents": "xhigh"}))
    lines = [ln.split("\t")[1] for ln in (tmp_path / "inbox.log").read_text().splitlines()]
    assert lines == ["[effort] main low", "[effort] agents xhigh"] and sent == []


def test_effort_keeps_saved_default(tmp_path, monkeypatch):
    """The CLI saves `/effort low` as the default for new sessions; the node puts it back."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(SETTINGS, indent=2) + "\n")
    path.chmod(0o600)

    def fake_cli(target, text):  # what the agent CLI does on `/effort low`, a bit later
        def write():
            time.sleep(0.3)
            data = json.loads(path.read_text())
            data["modelSettings"]["claude-opus-5-5"]["effortLevel"] = "low"
            path.write_text(json.dumps(data, indent=2) + "\n")

        if text.startswith("/effort"):
            threading.Thread(target=write).start()

    monkeypatch.setattr(tmux, "send_text", fake_cli)
    monkeypatch.setattr(tmux, "capture", lambda target: "")
    node = make_node(tmp_path, settings=path)
    asyncio.run(node.handle({"cmd": "effort", "main": "low", "agents": "xhigh"}))
    assert json.loads(path.read_text()) == SETTINGS
    assert path.stat().st_mode & 0o777 == 0o600


def test_restore_puts_back_top_level_and_removes_added_keys(tmp_path):
    path = tmp_path / "settings.json"
    before = effort.saved_levels(SETTINGS)
    changed = {**SETTINGS, "effortLevel": "low", "modelSettings": {"x": {"effortLevel": "low"}}}
    path.write_text(json.dumps(changed))
    assert effort.restore(path, before) is True
    data = json.loads(path.read_text())
    assert data["effortLevel"] == "xhigh" and data["modelSettings"]["x"] == {}
    assert effort.restore(path, before) is False  # already equal
    assert effort.keep_default(path, before, wait=0.2, step=0.05) is False


def test_last_used_reads_transcript(tmp_path):
    t = tmp_path / "s.jsonl"
    blob = {"type": "api-request-blob", "message": {"tools": [], "output_config": {}}}
    rows = [
        {**blob, "message": {"output_config": {"effort": "low"}}},
        {"type": "user", "message": {"content": "hi"}},
        {**blob, "message": {"output_config": {"effort": "xhigh"}}},
    ]
    t.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows))
    assert effort.last_used(t) == "xhigh"
    assert effort.last_used(tmp_path / "missing.jsonl") is None


def test_scan_reports_main_and_agent_effort(tmp_path):
    sid = "s1"
    rec = '{"type":"api-request-blob","message":{"output_config":{"effort":"%s"}}}\n'
    (tmp_path / f"{sid}.jsonl").write_text(rec % "low")
    sub = tmp_path / sid / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-a1.meta.json").write_text(json.dumps({"description": "work"}))
    (sub / "agent-a1.jsonl").write_text(rec % "xhigh")
    scan = agents.scan(tmp_path, index=agents.SessionIndex())
    assert scan["effort"] == "low"
    assert [a["effort"] for a in scan["active"]] == ["xhigh"]


PANE = """\
⏺ hi
────────────────
❯ \n────────────────
  ⏵⏵ bypass permissions on · {n}
  ⏺ main
"""


def test_background_tasks_from_footer():
    assert tmux.background_tasks(PANE.format(n="1 shell")) == 1
    assert tmux.background_tasks(PANE.format(n="3 shells")) == 3
    assert tmux.background_tasks(PANE.format(n="2 background tasks")) == 2
    assert tmux.background_tasks(PANE.format(n="shift+tab to cycle")) == 0
    # chat text above the prompt box does not count
    assert tmux.background_tasks("I ran · 4 shells\n────\n❯ \n────\n  auto mode on") == 0


def test_snapshot_reports_background(tmp_path, monkeypatch):
    node = make_node(tmp_path)
    node.cfg.project_dir = tmp_path
    monkeypatch.setattr(tmux, "capture", lambda target: PANE.format(n="2 shells"))
    snap = node.snapshot()
    assert snap["master_state"] == "idle" and snap["agents"]["background"] == 2


def test_register_announces_effort_feature(tmp_path):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"prefs": {}})

    node = make_node(tmp_path)
    node.client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://hub")
    asyncio.run(node.register())
    assert seen[0]["features"] == ["effort", "info"]
