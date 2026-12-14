import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from node import agents, commands, daycap, restart, tmux
from node.config import Config
from node.formatting import format_inbound, format_photo, one_line, speakable
from node.main import Node, NotifyIn
from node.tmux import input_line, is_opencode, master_state, pane_activity


def jl(*rows) -> str:
    return "".join(json.dumps(r) + "\n" for r in rows)


def make_project(tmp: Path) -> Path:
    old = tmp / "old-session.jsonl"
    old.write_text("{}\n")
    sid = "11111111-2222"
    session = tmp / f"{sid}.jsonl"
    session.write_text("{}\n")
    os.utime(old, (time.time() - 100, time.time() - 100))
    sub = tmp / sid / "subagents"
    sub.mkdir(parents=True)
    base = {
        "agentType": "general-purpose",
        "toolUseId": "t",
        "spawnDepth": 1,
        "requestShape": "background",
    }
    (sub / "agent-a1.meta.json").write_text(json.dumps({**base, "description": "Build app"}))
    (sub / "agent-a1.jsonl").write_text(
        jl(
            {"type": "user", "timestamp": "2026-10-29T05:00:00Z", "message": {"content": "go"}},
            {
                "type": "assistant",
                "timestamp": "2026-10-29T05:01:00Z",
                "message": {
                    "content": [
                        {"type": "text", "text": "Writing files"},
                        {
                            "type": "tool_use",
                            "name": "Bash",
                            "input": {"command": "ls -la", "description": "List"},
                        },
                    ]
                },
            },
            {
                "type": "user",
                "timestamp": "2026-10-29T05:01:05Z",
                "message": {"content": [{"type": "tool_result", "content": "total 0"}]},
            },
        )
    )
    (sub / "agent-a2.meta.json").write_text(
        json.dumps({**base, "description": "Done one", "finished": True})
    )
    (sub / "agent-a2.jsonl").write_text(jl({"type": "user", "timestamp": "2026-10-29T04:00:00Z"}))
    (sub / "agent-a3.meta.json").write_text(
        json.dumps({**base, "description": "Explicit false", "finished": False})
    )
    (tmp / "old-session" / "subagents").mkdir(parents=True)
    (tmp / "old-session" / "subagents" / "agent-zz.meta.json").write_text(json.dumps(base))
    return tmp


def test_scan_detects_active_and_finished(tmp_path):
    res = agents.scan(make_project(tmp_path), stale_after=1e12)
    assert res["session"] == "11111111-2222"
    assert [a["id"] for a in res["active"]] == ["a1", "a3"]
    assert [a["id"] for a in res["finished"]] == ["a2"]
    a1 = res["active"][0]
    assert a1["description"] == "Build app" and a1["type"] == "general-purpose"
    assert a1["started_at"] == "2026-10-29T05:00:00Z" and a1["last_at"] == "2026-10-29T05:01:05Z"
    assert a1["last_activity"] == "Bash List"
    assert [t["kind"] for t in a1["tail"]] == ["text", "tool", "result"]


def test_scan_treats_quiet_unfinished_agents_as_finished(tmp_path):
    proj = make_project(tmp_path)
    sub = proj / "11111111-2222" / "subagents"
    old = time.time() - 2 * agents.STALE_SECONDS
    os.utime(sub / "agent-a3.meta.json", (old, old))
    # a1 last spoke long ago, but a new non-conversation line made its file fresh
    with (sub / "agent-a1.jsonl").open("a") as f:
        f.write(jl({"type": "agent-name", "timestamp": datetime.now(UTC).isoformat()}))
    res = agents.scan(proj, index=agents.SessionIndex())
    assert res["active"] == []
    assert {"a1", "a3"} <= {a["id"] for a in res["finished"]}
    a1 = next(a for a in res["finished"] if a["id"] == "a1")
    assert a1["last_at"] == "2026-10-29T05:01:05Z"  # the conversation, not the file time
    assert [a["id"] for a in agents.scan(proj, stale_after=1e12)["active"]] == ["a1", "a3"]
    # a message to it: active while a reply is due, then finished again without one
    log = sub / "agent-a1.jsonl"
    asked = datetime.now(UTC).timestamp() - agents.REPLY_WAIT_SECONDS / 2
    with log.open("a") as f:
        at = datetime.fromtimestamp(asked, UTC).isoformat()
        f.write(jl({"type": "user", "timestamp": at, "message": {"content": "status?"}}))
    assert [a["id"] for a in agents.scan(proj, index=agents.SessionIndex())["active"]] == ["a1"]
    late = datetime.fromtimestamp(asked - agents.REPLY_WAIT_SECONDS, UTC).isoformat()
    log.write_text(log.read_text().replace(at, late) + jl({"type": "agent-name"}))  # new size
    assert agents.scan(proj, index=agents.SessionIndex())["active"] == []
    # it replies: active
    with log.open("a") as f:
        now = datetime.now(UTC).isoformat()
        f.write(jl({"type": "assistant", "timestamp": now, "message": {"content": []}}))
    assert [a["id"] for a in agents.scan(proj, index=agents.SessionIndex())["active"]] == ["a1"]


def test_scan_finished_agent_resumed_by_a_message_is_active(tmp_path):
    proj = make_project(tmp_path)
    sub = proj / "11111111-2222" / "subagents"
    old = time.time() - 600
    os.utime(sub / "agent-a2.meta.json", (old, old))
    assert "a2" in [a["id"] for a in agents.scan(proj, stale_after=1e12)["finished"]]
    # SendMessage resumed it after the CLI wrote `finished`: running again
    with (sub / "agent-a2.jsonl").open("a") as f:
        at = datetime.now(UTC).isoformat()
        f.write(jl({"type": "user", "timestamp": at, "message": {"content": "one more"}}))
    res = agents.scan(proj, index=agents.SessionIndex(), stale_after=1e12)
    assert "a2" in [a["id"] for a in res["active"]]
    # it ends again: the CLI rewrites the meta
    os.utime(sub / "agent-a2.meta.json", None)
    res = agents.scan(proj, index=agents.SessionIndex(), stale_after=1e12)
    assert "a2" in [a["id"] for a in res["finished"]]


def agent_notice(sid: str, status: str, at: str) -> dict:
    text = (
        f"<task-notification>\n<task-id>{sid}</task-id>\n<status>{status}</status>\n"
        f'<summary>Agent "x" was stopped</summary>\n</task-notification>'
    )
    return {"type": "queue-operation", "operation": "enqueue", "timestamp": at, "content": text}


def test_scan_killed_agent_notice_ends_the_chip(tmp_path):
    proj = make_project(tmp_path)
    session = proj / "11111111-2222.jsonl"
    # a1 last wrote at 05:01:05; the stop notice came right after
    session.write_text(jl(agent_notice("a1", "killed", "2026-10-29T05:01:05.006Z")))
    res = agents.scan(proj, index=agents.SessionIndex(), stale_after=1e12)
    assert [a["id"] for a in res["active"]] == ["a3"]
    assert "a1" in [a["id"] for a in res["finished"]]
    # resumed after the notice (newer transcript lines): active again
    with (proj / "11111111-2222" / "subagents" / "agent-a1.jsonl").open("a") as f:
        resume = {
            "type": "user",
            "timestamp": "2026-10-29T05:09:00Z",
            "message": {"content": "go on"},
        }
        f.write(jl(resume))
    res = agents.scan(proj, index=agents.SessionIndex(), stale_after=1e12)
    assert [a["id"] for a in res["active"]] == ["a1", "a3"]


def test_scan_agent_transcript_ending_in_an_interrupt_is_finished(tmp_path):
    proj = make_project(tmp_path)
    log = proj / "11111111-2222" / "subagents" / "agent-a1.jsonl"
    stop = {
        "type": "user",
        "timestamp": "2026-10-29T05:02:00Z",
        "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]},
    }
    with log.open("a") as f:
        f.write(jl(stop))
    res = agents.scan(proj, index=agents.SessionIndex(), stale_after=1e12)
    assert [a["id"] for a in res["active"]] == ["a3"]
    assert "a1" in [a["id"] for a in res["finished"]]
    with log.open("a") as f:
        resume = {
            "type": "user",
            "timestamp": "2026-10-29T05:03:00Z",
            "message": {"content": "go on"},
        }
        f.write(jl(resume))
    res = agents.scan(proj, index=agents.SessionIndex(), stale_after=1e12)
    assert [a["id"] for a in res["active"]] == ["a1", "a3"]


def test_read_tail_skips_partial_first_line(tmp_path):
    f = tmp_path / "big.jsonl"
    f.write_text(jl(*({"n": i, "pad": "x" * 100} for i in range(2000))))
    rows = agents.read_tail(f, 4096)
    assert rows[-1]["n"] == 1999 and all("n" in r for r in rows) and len(rows) < 50


def test_empty_project(tmp_path):
    assert agents.scan(tmp_path) == {"session": None, "active": [], "finished": []}


def test_format_inbound():
    assert format_inbound({"id": 5, "text": "hello\nworld"}) == "[#w5] hello ↵ world"
    assert (
        format_inbound(
            {"id": 6, "kind": "button", "text": "Yes", "reply_to": 4, "reply_text": "Deploy?"}
        )
        == "[#w6] [button] Yes [reply to #w4: Deploy?]"
    )
    assert format_inbound({"id": 7, "kind": "form", "text": '{"a":1}'}) == '[#w7] [form] {"a":1}'
    assert format_inbound({"id": 8, "kind": "select", "text": "a, b"}) == "[#w8] [select] a, b"
    assert format_inbound({"id": 9, "kind": "voice", "text": "hi"}) == "[#w9] [voice] hi"
    tagged = {"id": 3, "text": "go", "thread": {"id": 2, "title": "X"}, "run": {"effort": "high"}}
    assert format_inbound(tagged) == "[#w3] [effort high] [thread t2: X] go"
    both = {"id": 4, "text": "go", "run": {"model": "opus", "effort": "low"}}
    assert format_inbound(both) == "[#w4] [model opus] [effort low] go"
    long = format_inbound({"id": 1, "text": "x", "reply_to": 2, "reply_text": "y" * 500})
    assert long.endswith("y" * 300 + "]")
    assert one_line("  a\n\n b ") == "a ↵ b"


def test_one_line_drops_control_keys():
    # Escape, Ctrl-U, Ctrl-C and CSI would act as key presses in the agent's prompt
    assert one_line("hi\x1b\x15\x03 there\x9b\tok") == "hi there ok"
    assert format_inbound({"id": 1, "text": "\x1b[A!rm -rf x"}) == "[#w1] [A!rm -rf x"


def test_speakable():
    assert speakable("<b>Done</b> 🚀\n<blockquote>you said</blockquote>• one") == "Done \n one"


def test_master_state_and_input_line():
    idle = "out\n────\n❯ \n────\n  ⏵⏵ bypass permissions on"
    assert master_state(idle) == "idle"
    assert master_state("✻ Thinking… (12s · esc to interrupt)\n❯ ") == "busy"
    assert master_state("✶ Pondering… (3s)\n❯ ") == "busy"
    assert master_state("✻ Compacting conversation…") == "compacting"
    # a chat line about compacting is not the CLI compacting (it fired false rules re-reads)
    assert master_state("⏺ Compacting at 220k, see t4.\n────\n❯ \n────") == "idle"
    assert input_line("x\n────\n❯ [web] [#w1] hi\n────\nfoot") == "[web] [#w1] hi"
    assert input_line(idle) == ""


BUSY_PANE = """\
⏺ I'll build the UI now.

⏺ Bash(cd services/ui && npm run build)
  ⎿  Running…

⏺ Read(services/ui/src/App.svelte)
  ⎿  Read 94 lines

✶ Building the status line… (1m 12s · ↓ 3.4k tokens · esc to interrupt)

──────────────────────────────────────────
❯ [web] [#w9] Read 3 files please
──────────────────────────────────────────
  ⏵⏵ bypass permissions on (shift+tab to cycle)
  ⏺ main
"""

SUMMARY_PANE = """\
⏺ Checking the logs.

  Ran 2 shell commands (ctrl+o to expand)

· Thinking… (4s · esc to interrupt)

──────────
❯ \n──────────
"""


def test_pane_activity():
    assert pane_activity(BUSY_PANE) == (
        "Building the status line… · Read(services/ui/src/App.svelte)"
    )
    assert master_state(BUSY_PANE) == "busy"
    assert pane_activity(SUMMARY_PANE) == "Thinking… · Ran 2 shell commands"
    assert pane_activity("⏺ Agent(build things)\n❯ ") == "Agent(build things)"
    assert pane_activity("out\n────\n❯ \n────") == ""
    long = pane_activity("⏺ Bash(" + "x" * 300 + ")\n❯ ")
    assert len(long) == 140 and long.endswith("…")


def test_pane_activity_hub_calls_and_tags():
    def act(call):
        return pane_activity(f"⏺ {call}\n❯ ")

    assert act('Bash(cd /x/agent-hub && ./hub-notify "<b>Done</b>\\n• x")') == "Sending message"
    assert act('Bash(services/node/bin/hub-status --set "<b>Working on</b>")') == "Updating status"
    assert act('Bash(hub-send peer "hi")') == "Messaging peer"
    assert act("Bash(grep -n hub-notify README.md)") == "Bash(grep -n hub-notify README.md)"
    assert act('Bash(echo "<b>bold</b> <code>x</code>")') == 'Bash(echo "bold x")'


OC_BOX = """\
  ┃
  ┃
  ┃
  ┃  Build · Some Model Provider · high
  ╹▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀
"""
OC_BUSY_FOOT = "   ⬝⬝⬝■⬝⬝⬝⬝  esc interrupt                       37.0K (4%) · $0.10\n"
OC_IDLE_FOOT = "                                   37.3K (4%) · $0.12  ctrl+p commands\n"

OC_IDLE = """\
  ┃
  ┃  [web] [#w0] run hub-notify and say done
  ┃

  ┃
  ┃  # Sends test notification
  ┃
  ┃  $ hub-notify "test"
  ┃

     done

     ▣  Build · Some Model · 5.5s


""" + OC_BOX + OC_IDLE_FOOT

OC_BUSY_TOOLS = """\
  ┃
  ┃  [web] [#w1] read, grep and glob please
  ┃

     → Read /home/me/notes.md [limit=5]

     ✱ Grep "hub-status" in /home/me (4 matches)

     ▣  Build · Some Model


""" + OC_BOX + OC_BUSY_FOOT

OC_BASH_BUSY = """\
  ┃  [web] [#w2] run "sleep 30; echo slept"
  ┃
  ┃
  ┃  ⠋ Waits thirty seconds then prints slept
  ┃
  ┃  $ sleep 30; echo slept
  ┃
     ▣  Build · Some Model
""" + OC_BOX + OC_BUSY_FOOT

OC_QUEUED = OC_BASH_BUSY.replace(
    "     ▣  Build · Some Model\n",
    "     ▣  Build · Some Model\n  ┃\n  ┃  [web] [#w3] sent while busy\n  ┃   QUEUED\n",
)

OC_ESC1 = "  ┃   QUEUED\n" + OC_BOX + "   ⬝⬝⬝⬝⬝⬝⬝⬝  esc again to interrupt    37.0K (4%) · $0.10\n"

OC_INPUT = """\
     nl-ok
     ▣  Build · Some Model · 2.3s
  ┃
  ┃  [web] [#w7] unsent text sitting in the box
  ┃  second line
  ┃
  ┃  Build · Some Model Provider · high
  ╹▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀
""" + OC_IDLE_FOOT

OC_SLASH = """\
     ▣  Build · Some Model · 2.3s
  ┃ /compact     Compact session                                     ┃
  ┃ /review      review changes [commit|branch|pr]                   ┃
  ┃
  ┃  /compact
  ┃
  ┃  Build · Some Model Provider · high
  ╹▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀
""" + OC_IDLE_FOOT

OC_COMPACTING = """\
     ▣  Build · Some Model · 4.5s

  ─────────────────────── Compaction ───────────────────────

     Goal

     Test the agent-hub web interface.

     ▣  Compaction · Some Model


""" + OC_BOX + OC_BUSY_FOOT


def test_opencode_detection():
    assert all(map(is_opencode, (OC_IDLE, OC_BUSY_TOOLS, OC_ESC1, OC_INPUT, OC_COMPACTING)))
    assert not any(map(is_opencode, (BUSY_PANE, SUMMARY_PANE, "out\n────\n❯ \n────", "")))
    # Claude showing an opencode capture in its chat is still Claude
    assert not is_opencode(OC_IDLE + "\n────\n❯ \n────")


def test_opencode_master_state():
    assert master_state(OC_IDLE) == "idle"
    assert master_state(OC_INPUT) == "idle"
    assert master_state(OC_BUSY_TOOLS) == "busy"
    assert master_state(OC_BASH_BUSY) == "busy"
    assert master_state(OC_QUEUED) == "busy"
    assert master_state(OC_ESC1) == "busy"
    assert master_state(OC_COMPACTING) == "compacting"
    # chat text mentioning the status line does not count
    assert master_state("     esc interrupt\n" + OC_IDLE) == "idle"


def test_opencode_input_line():
    assert input_line(OC_IDLE) == ""
    assert input_line(OC_BUSY_TOOLS) == ""
    assert input_line(OC_QUEUED) == ""
    assert input_line(OC_ESC1) == ""
    assert input_line(OC_INPUT) == "[web] [#w7] unsent text sitting in the box second line"
    assert input_line(OC_SLASH) == "/compact"


def test_opencode_pane_activity():
    assert pane_activity(OC_BUSY_TOOLS) == 'Grep "hub-status" in /home/me (4 matches)'
    assert pane_activity(OC_BASH_BUSY) == (
        "Waits thirty seconds then prints slept · Bash(sleep 30; echo slept)"
    )
    assert pane_activity(OC_QUEUED) == pane_activity(OC_BASH_BUSY)
    # a finished hub call (no spinner line) is over: opencode shows no "Thinking" verb after it
    assert pane_activity(OC_IDLE) == "Sent message"
    call = "$ hub-notify $'🛠 <b>Target UI certificate</b>\\n• Run from <code>FARE/…"
    bmw = OC_IDLE.replace('$ hub-notify "test"', call)
    assert pane_activity(bmw) == "Sent message"
    running = OC_IDLE.replace("  ┃  # Sends test notification", "  ┃  ⠋ Sends test notification")
    assert pane_activity(running) == "Sends test notification · Sending message"
    assert pane_activity(OC_INPUT) == ""


def test_interrupt_presses_escape_again_for_opencode(monkeypatch):
    keys = []
    monkeypatch.setattr("node.tmux.time.sleep", lambda s: None)
    monkeypatch.setattr("node.tmux.send_key", lambda target, key: keys.append(key))
    for pane, count in ((OC_ESC1, 2), (BUSY_PANE, 1), (OC_IDLE, 1)):
        keys.clear()
        monkeypatch.setattr("node.tmux.capture", lambda target, pane=pane: pane)
        tmux.interrupt("t:")
        assert keys == ["Escape"] * count


def test_snapshot_opencode_without_transcripts(tmp_path, monkeypatch):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.project_dir = tmp_path / "missing"
    monkeypatch.setattr("node.tmux.capture", lambda target: OC_BASH_BUSY)
    snap = node.snapshot()
    assert snap["master_state"] == "busy" and snap["agents"]["active"] == []
    assert snap["activity"]["now"].endswith("Bash(sleep 30; echo slept)")


def test_snapshot_reports_activity(tmp_path, monkeypatch):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.project_dir = tmp_path
    monkeypatch.setattr("node.tmux.capture", lambda target: BUSY_PANE)
    snap = node.snapshot()
    assert snap["master_state"] == "busy"
    assert snap["activity"]["now"].startswith("Building the status line…")
    assert snap["activity"]["last"]["text"] == snap["activity"]["now"]
    monkeypatch.setattr("node.tmux.capture", lambda target: "done\n────\n❯ \n────")
    snap = node.snapshot()
    assert snap["master_state"] == "idle" and snap["activity"]["now"] == ""
    assert snap["activity"]["last"]["text"].startswith("Building the status line…")


def test_opencode_activity_time_follows_replies_and_turns(tmp_path, monkeypatch):
    """2026-11-02, BMW: "Busy · Sending message" kept its 13:05 time while the assistant replied
    at 13:05 and 13:09 (same label each time); the user thought it was stuck."""
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={"id": 1}))
    node.cfg.project_dir = tmp_path / "missing"
    pane = {"now": OC_IDLE.replace(OC_IDLE_FOOT, OC_BUSY_FOOT)}
    monkeypatch.setattr("node.tmux.capture", lambda target: pane["now"])
    stamps = iter(f"2026-11-02T12:0{i}:00+00:00" for i in range(10))
    monkeypatch.setattr("node.main.datetime", type("T", (), {"now": lambda tz: FakeNow(stamps)}))
    first = node.snapshot()["activity"]
    assert first["now"] == "Sent message" and first["last"]["at"] == "2026-11-02T12:00:00+00:00"
    assert node.snapshot()["activity"]["last"]["at"] == first["last"]["at"]  # nothing new
    asyncio.run(node.notify(NotifyIn(html="second reply", reply_to=4)))
    assert node.snapshot()["activity"]["last"]["at"] == "2026-11-02T12:01:00+00:00"
    pane["now"] = OC_IDLE  # idle, then a new busy turn with the same last tool line
    assert node.snapshot()["activity"]["now"] == ""
    pane["now"] = OC_IDLE.replace(OC_IDLE_FOOT, OC_BUSY_FOOT)
    assert node.snapshot()["activity"]["last"]["at"] == "2026-11-02T12:02:00+00:00"


class FakeNow:
    def __init__(self, stamps):
        self.value = next(stamps)

    def isoformat(self, timespec="seconds"):
        return self.value


def node_with(tmp_path, handler) -> Node:
    cfg = Config(
        name="n1",
        hub_url="http://hub",
        commands_file=tmp_path / "commands.json",
        inbox_log=tmp_path / "inbox.log",
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    return Node(cfg, client)


def test_commands_default_and_atomic_save(tmp_path):
    path = tmp_path / "commands.json"
    cmds = commands.load(path)
    assert {"update", "checkin", "compact", "interrupt"} <= {c["name"] for c in cmds}
    commands.save(path, cmds[:1])
    assert json.loads(path.read_text()) == cmds[:1]
    assert [p.name for p in tmp_path.iterdir()] == ["commands.json"]


def test_set_commands_writes_file_and_confirms(tmp_path):
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, json.loads(req.content or b"null")))
        return httpx.Response(200, json={"ok": True})

    node = node_with(tmp_path, handler)
    new = [{"name": "car", "text": "car status", "pinned": True}]
    asyncio.run(node.handle({"cmd": "set_commands", "commands": new}))
    assert json.loads((tmp_path / "commands.json").read_text()) == new
    assert seen == [("PUT", "/api/nodes/n1/commands", {"commands": new})]


def test_deliver_to_inbox_log(tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    asyncio.run(node.handle({"cmd": "deliver", "id": 3, "kind": "text", "text": "hi"}))
    stamp, line = (tmp_path / "inbox.log").read_text().rstrip("\n").split("\t")
    assert line == "[#w3] hi" and stamp.startswith("20")


def test_voice_transcribes_and_injects(tmp_path):
    stt = tmp_path / "stt"
    stt.write_text('#!/bin/sh\necho "transcript of $(basename $1 | cut -d. -f2)"\n')
    stt.chmod(0o755)
    posts = []

    def handler(req: httpx.Request):
        if req.method == "GET":
            return httpx.Response(200, content=b"audio")
        posts.append((req.url.path, json.loads(req.content)))
        return httpx.Response(200, json={})

    node = node_with(tmp_path, handler)
    node.cfg.stt_cmd = str(stt)
    asyncio.run(node.handle({"cmd": "voice", "id": 4, "audio_url": "/media/x.webm"}))
    assert posts == [("/api/nodes/n1/messages/4/transcript", {"text": "transcript of webm"})]
    assert (tmp_path / "inbox.log").read_text().split("\t")[
        1
    ] == "[#w4] [voice] transcript of webm\n"


def test_format_photo():
    p = {"id": 7, "text": "what is this?\nzoom in", "reply_to": 5, "reply_text": "earlier"}
    assert format_photo(p, ["/d/w7-1.jpg", "/d/w7-2.png"]) == (
        "[#w7] [photo] /d/w7-1.jpg /d/w7-2.png what is this? ↵ zoom in [reply to #w5: earlier]"
    )
    assert format_photo({"id": 8, "text": ""}, ["/d/w8-1.jpg"]) == "[#w8] [photo] /d/w8-1.jpg"


def test_photo_saved_and_injected(tmp_path):
    def handler(req: httpx.Request):
        return httpx.Response(200, content=req.url.path.encode())

    node = node_with(tmp_path, handler)
    node.cfg.photo_dir = tmp_path / "photos"
    msg = {"cmd": "photo", "id": 9, "images": ["/media/a.jpg", "/media/b.png"], "text": "hi"}
    asyncio.run(node.handle(msg))
    a, b = (tmp_path / "photos").resolve() / "w9-1.jpg", (
        tmp_path / "photos"
    ).resolve() / "w9-2.png"
    assert a.read_bytes() == b"/media/a.jpg" and b.read_bytes() == b"/media/b.png"
    line = (tmp_path / "inbox.log").read_text().rstrip("\n").split("\t")[1]
    assert line == f"[#w9] [photo] {a} {b} hi"


def test_file_saved_under_its_name_and_injected(tmp_path):
    def handler(req: httpx.Request):
        return httpx.Response(200, content=req.url.path.encode())

    node = node_with(tmp_path, handler)
    node.cfg.photo_dir = tmp_path / "photos"
    files = [
        {"url": "/media/a.pdf", "name": "Lease contract.pdf"},
        {"url": "/media/b.pdf", "name": "Lease contract.pdf"},
        {"url": "/media/c.bin", "name": ".."},
    ]
    asyncio.run(node.handle({"cmd": "file", "id": 9, "files": files, "text": "sign"}))
    folder = (tmp_path / "files" / "w9").resolve()
    a, b, c = folder / "Lease_contract.pdf", folder / "2-Lease_contract.pdf", folder / "file-3"
    assert a.read_bytes() == b"/media/a.pdf" and b.read_bytes() == b"/media/b.pdf"
    assert c.read_bytes() == b"/media/c.bin"
    line = (tmp_path / "inbox.log").read_text().rstrip("\n").split("\t")[1]
    assert line == f"[#w9] [file] {a} {b} {c} sign"


def test_notify_uploads_files_after_the_message(tmp_path, monkeypatch):
    from fastapi import HTTPException

    from node.main import NotifyIn

    sent = []

    def handler(req: httpx.Request):
        sent.append((req.url.path, req.content))
        if req.url.path.endswith("/files"):
            return httpx.Response(200, json={"id": 4, "files": [{"name": "r.pdf"}]})
        checks = [{"id": 2, "text": "Send the report", "status": "open"}]
        return httpx.Response(200, json={"id": 4, "files": None, "checklist": checks})

    doc = tmp_path / "r.pdf"
    doc.write_bytes(b"%PDF-1.7")
    node = node_with(tmp_path, handler)
    m = asyncio.run(node.notify(NotifyIn(html="report", files=[str(doc)])))
    # the thread's open checklist items (from the message post) survive the uploads
    checks = [{"id": 2, "text": "Send the report", "status": "open"}]
    assert m == {"id": 4, "files": [{"name": "r.pdf"}], "checklist": checks}
    assert [path for path, _ in sent] == [
        "/api/nodes/n1/messages",
        "/api/nodes/n1/messages/4/files",
    ]
    assert "files" not in json.loads(sent[0][1])
    assert b'filename="r.pdf"' in sent[1][1] and b"application/pdf" in sent[1][1]
    assert b"%PDF-1.7" in sent[1][1]
    sent.clear()
    monkeypatch.setattr("node.main.MAX_FILE_BYTES", 4)
    for path, status in ((doc, 413), (tmp_path / "missing.pdf", 400)):
        with pytest.raises(HTTPException) as e:
            asyncio.run(node.notify(NotifyIn(html="x", files=[str(path)])))
        assert e.value.status_code == status
    assert sent == []  # nothing sent when a file is missing or too large


def test_notify_blocked_file_read_does_not_freeze_the_node(tmp_path, monkeypatch):
    """A read that never returns (macOS privacy prompt on ~/Documents, a cloud file that is not
    downloaded; here a FIFO with no writer) times out with an error while the loop keeps running."""
    from fastapi import HTTPException

    from node.main import NotifyIn

    sent = []
    fifo = tmp_path / "blocked.pdf"
    os.mkfifo(fifo)
    monkeypatch.setattr("pathlib.Path.is_file", lambda self: True)
    monkeypatch.setattr("node.main.FILE_READ_SECONDS", 0.3)
    node = node_with(tmp_path, lambda req: sent.append(req) or httpx.Response(200, json={}))

    async def run():
        ticks = 0

        async def ticker():
            nonlocal ticks
            while True:
                ticks += 1
                await asyncio.sleep(0.05)

        t = asyncio.create_task(ticker())
        try:
            with pytest.raises(HTTPException) as e:
                await node.notify(NotifyIn(html="x", files=[str(fifo)]))
        finally:
            t.cancel()
            # release the stuck read so the test's thread ends
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        return e.value, ticks

    err, ticks = asyncio.run(asyncio.wait_for(run(), 5))
    assert err.status_code == 504 and "blocked.pdf" in err.detail
    assert ticks >= 3  # the event loop kept running during the read
    assert sent == []  # no message without its file


def test_hub_notify_refuses_plain_questions():
    notify = load_script("hub-notify")
    with pytest.raises(SystemExit):
        notify.parse(["Raise the limit?"])
    assert notify.parse(["Done <code>a?b</code> <a href='x?y'>link</a>"])["html"]
    assert notify.parse(["Raise?", "", "Yes|No"])["buttons"] == [["Yes", "No"]]
    items = [{"text": "Raise?", "buttons": ["Yes", "No"], "input": True}]
    assert notify.parse(["Raise?", "--action", "--items", json.dumps(items)])["action"]


def test_hub_notify_shows_the_threads_open_checklist():
    notify = load_script("hub-notify")
    assert notify.checklist_hint({"id": 5, "thread_id": 4, "checklist": []}) == ""
    assert notify.checklist_hint({"id": 5, "thread_id": None}) == ""
    now = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
    items = [
        {
            "id": 27,
            "text": "Fix tablet header",
            "status": "open",
            "created_at": "2026-11-03T10:00:00Z",
        },
        {"id": 30, "text": "Ship comment box", "status": "working"},
        {"id": 31, "text": "Old one", "status": "done"},
    ]
    m = {"id": 5, "thread_id": 4, "checklist": items}
    # after a result: every open and in progress item, with how to tick and add
    assert notify.checklist_hint(m, full=True).splitlines() == [
        "t4 checklist: [ ] c27 Fix tablet header; [>] c30 Ship comment box",
        'finished? hub-checklist done t4 c<id>; new follow-up? hub-checklist add t4 "..." '
        '(or hub-notify --done c<id> --add "..." with the reply)',
    ]
    # else one line: counts, the oldest item's age, the newest 3 (texts cut to 50)
    assert notify.checklist_hint(m, now=now) == (
        "t4 checklist: 1 open, 1 doing; oldest c27 3d; newest: c30 Ship comment box; "
        "c27 Fix tablet header"
    )
    many = [
        {
            "id": i,
            "text": f"{i} " + "x" * 120,
            "status": "open",
            "created_at": "2026-11-06T11:20:00Z",
        }
        for i in range(1, 40)
    ]
    line = notify.checklist_hint({"thread_id": 4, "checklist": many}, now=now)
    assert line.startswith("t4 checklist: 39 open, 0 doing; oldest c1 40m; newest: c39 39 xxx")
    assert len(line) <= notify.HINT_MAX and line.count("…") == 3 and "c36" not in line
    assert [notify.age(at, now) for at in ("2026-11-06T09:00:00Z", "", None)] == ["3h", "", ""]


def test_hub_notify_full_checklist_only_after_a_result():
    notify = load_script("hub-notify")
    assert notify.is_result({"html": "✅ <b>Deployed</b>"})
    assert notify.is_result({"html": "  <b>✅ Done</b>"})
    assert notify.is_result({"html": "Pick one", "action": True})
    assert not notify.is_result({"html": "🛠 <b>Progress</b>\n• tests run, deploy next"})


def test_hub_notify_checklist_flags():
    notify = load_script("hub-notify")
    body = notify.parse(
        [
            "✅ done",
            "w3",
            "--done",
            "c12,c15",
            "--done",
            "#c12",
            "--add",
            " Deploy\n hub ",
            "--add",
            "Pay",
        ]
    )
    assert (body["tick"], body["add"]) == ([12, 15], ["Deploy hub", "Pay"])
    assert "tick" not in notify.parse(["x"]) and "add" not in notify.parse(["x"])
    # --doing: c-ids go in progress, any other text is a new item in progress
    body = notify.parse(["x", "--doing", "c3, c4", "--doing", " Fix\n CI ", "--doing", "#c3"])
    assert body["doing"] == [3, 4, "Fix CI"] and "doing" not in notify.parse(["x"])
    with pytest.raises(SystemExit):
        notify.parse(["x", "--doing", " "])
    for bad in (["x", "--done", "w12"], ["x", "--done", "12"], ["x", "--add", " "]):
        with pytest.raises(SystemExit):
            notify.parse(bad)
    with pytest.raises(SystemExit):
        notify.parse(["x", "--add", "y" * 201])


def test_hub_notify_ticks_and_adds_in_the_messages_thread(monkeypatch, capsys):
    notify = load_script("hub-notify")
    calls = []
    item = {"status": "open", "created_at": "2026-11-06T11:00:00Z"}
    after = [
        {**item, "id": 12, "text": "Fix CI", "status": "done"},
        {**item, "id": 15, "text": "Ship it"},
        {**item, "id": 20, "text": "Deploy hub"},
    ]

    def post(path, body, timeout=30):
        calls.append((path, body))
        if path == "/notify":
            return {"id": 9, "thread_id": 4, "checklist": [{**item, "id": 12, "text": "Fix CI"}]}
        if path == "/threads/4/checklist/99":
            sys.exit('agent-hub: 404 {"detail":"no such item"}')
        return {"id": 4, "title": "Hub", "checklist": after}

    monkeypatch.setattr(notify, "post", post)
    argv = ["🛠 tests pass, deploy next", "w3", "--done", "c12,c99", "--add", "Deploy hub"]
    assert notify.main(argv) == 0
    assert calls == [
        ("/notify", {"html": "🛠 tests pass, deploy next", "voice": False, "reply_to": 3}),
        ("/threads/4/checklist/12", {"status": "done"}),
        ("/threads/4/checklist/99", {"status": "done"}),
        ("/threads/4/checklist", {"texts": ["Deploy hub"], "message_id": 9, "kind": None}),
    ]
    out, err = capsys.readouterr()
    assert out == "9\n"
    report, hint = err.splitlines()
    assert report == (
        "t4 checklist: done c12, added c20 Deploy hub, "
        'FAILED c99 (404 {"detail":"no such item"}) (message sent)'
    )
    # the hint shows the list after the changes, one line on a progress relay
    assert hint.startswith("t4 checklist: 2 open, 0 doing; oldest c15")
    # --doing: ids and new texts go in progress after the adds, in one call with the post
    calls.clear()
    after[2]["status"] = "working"
    argv = ["🛠 started", "w3", "--doing", "c15", "--doing", "Deploy hub", "--add", "Pay"]
    assert notify.main(argv) == 0
    assert calls[1:] == [
        (
            "/threads/4/checklist",
            {"texts": ["Pay", "Deploy hub"], "message_id": 9, "kind": None},
        ),
        ("/threads/4/checklist/15", {"status": "working"}),
        ("/threads/4/checklist/20", {"status": "working"}),
    ]
    assert capsys.readouterr().err.splitlines()[0] == (
        "t4 checklist: added c20 Deploy hub, doing c15 c20"
    )
    # `--done w<id>` on its own still closes asks
    calls.clear()
    assert notify.main(["--done", "w7", "8"]) == 0
    assert calls == [("/done", {"id": 7}), ("/done", {"id": 8})]


def test_hub_notify_refuses_plain_approval_requests(capsys):
    notify = load_script("hub-notify")
    for ask in (
        '🔄 <b>Update ready</b>\n• 3 commits behind. Reply "update" to allow it.',
        "Update ready. Reply &quot;update&quot; to allow it.",
        "Ready to push. Just reply with go.",
        "• Type 'yes' to deploy",
        "Draft is ready, let me know and I'll send it.",
        "Want me to deploy it now.",
        "Diff below. Should I merge.",
        "Shall I restart the node.",
        "Please confirm the amount.",
        "Can you approve the PR",
        "<b>Push</b>\\nApprove it and I'll merge.",
        "Confirm to proceed.",
        "OK to restart the api.",
        "Waiting for your go before I push.",
        "Deploy needs your approval.",
    ):
        with pytest.raises(SystemExit):
            notify.parse([ask])
        assert "reply or approve" in capsys.readouterr().err, ask
    for status in (
        "<b>Done</b>\n• x",
        "<b>Done</b>\\n• pushed abc123 to main",
        "✅ <b>Pushed</b> abc123, tests pass",
        "I confirmed the invoice with Willem-Jan.",
        "Confirmed: deploy is live.",
        "Approved PR merged, hosts updated.",
        "Replied to Shilin with the report.",
        "Sent the reply with the PDF.",
        "Waiting on CI, back in 5 min.",
        "🛠 <b>Target UI certificate</b>\n• Run from <code>FARE/…</code>",
        "Run <pre>reply with yes</pre> to test the bot",
        "test",
        "online",
        "📬 <b>Mail</b>",
    ):
        assert notify.parse([status])["html"] == status
    assert notify.parse(["Reply 'update' to allow it.", "", "Update|Skip"])["buttons"]
    items = [{"text": "Update node", "buttons": ["Update", "Skip"], "input": True}]
    assert notify.parse(["Let me know", "--action", "--items", json.dumps(items)])["action"]


def test_hub_notify_refuses_wall_of_text(capsys):
    notify = load_script("hub-notify")
    wall = (
        "18:05Z deploy agent final report: backend and MCP are live on new revisions in US and "
        "EU, EU pii is live (00086 at 100%), 0 5xx and 0 OOM in the last hour, the smoke tests "
        "pass on both regions and the dashboards look clean. Only US pii is left: the revision "
        "is built but traffic is still on the old one. Infra #709 should be merged by you only "
        "after US pii is green."
    )
    seoul = (
        'A "row" is one coin on one variant (Main has 8: ZEC/HYPE/AVAX on w10h30, ZEC/SUI/AVAX '
        "on w5h15). Done: autosize now covers all of them. • TOP_N 5 → 20, min trades 10 → 1, "
        "so every Main row goes to 550 USD • Hot config change, no restart; takes effect at the "
        "next hourly autosize run • Caps still apply: MAX_EXPOSURE Main is 2600 • Rollback: "
        "restore the backup."
    )
    long_lines = (
        wall,
        wall + "\n",
        "&amp; " + wall,
        seoul,
        "🚀 <b>Deploy</b> " + wall,
        "🚀 <b>Deploy</b>\n• " + wall,
        "🚀 <b>Deploy</b><br>" + wall,
        "<pre>x</pre>" + wall,
    )
    for text in long_lines:
        with pytest.raises(SystemExit) as e:
            notify.parse([text])
        assert e.value.code == 2
        assert "wall of text" in capsys.readouterr().err
    bullets = "\n• ".join(s.strip() + "." for s in wall.split(". ") if s.strip())
    card = '<pre class="openui">root = Card("Deploy", [t])\nt = Text("' + wall + '")</pre>'
    for ok in (
        wall[:290],
        "🚀 <b>Deploy</b>\n• " + bullets,
        "🚀 <b>Deploy</b>\\n• " + bullets.replace("\n", "\\n"),
        "🚀 <b>Deploy</b><br>" + bullets.replace("\n", "<br>"),
        "<ul><li>" + bullets.replace("\n• ", "</li><li>") + "</li></ul>",
        "🚀 <b>Deploy</b>\n" + card,
        "<table><tr><td>" + wall + "</td></tr></table>",
        "Run <code>" + wall + "</code>",
    ):
        assert notify.parse([ok])["html"] == ok
    items = [{"text": "Merge infra", "buttons": ["Merge", "Wait"], "input": True}]
    assert notify.parse([wall, "--action", "--items", json.dumps(items)])["action"]
    assert notify.parse([wall, "", "Ok|Later"])["buttons"]


def test_hub_notify_refuses_openui_the_ui_cannot_draw(capsys):
    # w54461 (mondrio): invented syntax shows as raw code in the chat instead of a card
    notify = load_script("hub-notify")
    for block in (
        'Card(title="w54324 queue done", items=[\n Row(label="#15540", value="merged")\n])',
        '{"type":"card","title":"MON-16687","items":[{"label":"Part 1","value":"ok"}]}',
        'root = Card("Queue", [Row("a", "b")])',
        'root = Card(title="Queue", children=[Text("a")])',
    ):
        with pytest.raises(SystemExit) as e:
            notify.parse(['#13885 merged.<pre class="openui">' + block + "</pre>"])
        assert e.value.code == 2
        assert "OpenUI" in capsys.readouterr().err
    for ok in (
        '<pre class="openui">root = Card("Nightly backup", [stats, bar])\n'
        'stats = Stack([a], "row")\na = Stat("Files", 1243, null, "good")\n'
        'bar = Progress("Uploaded", 82)</pre>',
        '<pre class="openui">\nroot = Card("x = Row(a=1)", [Text("Use Card(title=)")])</pre>',
        "<pre>Card(title=1)</pre>",
    ):
        assert notify.parse(["🚀 <b>Deploy</b>\n" + ok])["html"].endswith(ok)


def test_hub_notify_file_arg(tmp_path, monkeypatch):
    notify = load_script("hub-notify")
    (tmp_path / "a.pdf").write_bytes(b"x")
    (tmp_path / "b.txt").write_bytes(b"y")
    monkeypatch.chdir(tmp_path)
    body = notify.parse(["report", "w3", "--file", "a.pdf", "--file", str(tmp_path / "b.txt")])
    assert body["files"] == [str(tmp_path / "a.pdf"), str(tmp_path / "b.txt")]
    assert "files" not in notify.parse(["report"])
    with pytest.raises(SystemExit):
        notify.parse(["report", "--file", "missing.pdf"])


STT = Path(__file__).resolve().parent.parent / "bin" / "stt-default"


def _stt_env() -> dict | None:
    from dotenv import dotenv_values

    env = {
        **os.environ,
        **{k: v for k, v in dotenv_values(STT.parent.parent / ".env").items() if v},
    }
    have_engine = env.get("PARAKEET_DIR") or env.get("WHISPER_MODEL")
    if not (shutil.which("say") and shutil.which("ffmpeg") and have_engine):
        return None
    return env


@pytest.mark.skipif(_stt_env() is None, reason="needs say, ffmpeg and a local STT engine")
def test_stt_default_accepts_m4a(tmp_path):
    """iOS Safari records audio/mp4 (.m4a); the STT script must transcribe it."""
    aiff, m4a = tmp_path / "v.aiff", tmp_path / "v.m4a"
    subprocess.run(["say", "-o", str(aiff), "hello world, testing voice"], check=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-i", str(aiff), "-c:a", "aac", str(m4a)], check=True
    )
    out = subprocess.run(
        [str(STT), str(m4a)], env=_stt_env(), capture_output=True, text=True, timeout=300
    )
    assert out.returncode == 0, out.stderr
    assert "hello" in out.stdout.lower()


def master_line(kind: str, **kw) -> dict:
    if kind == "prompt":
        return {"type": "user", "message": {"role": "user", "content": kw["text"]}}
    if kind == "agent":
        call = {"type": "tool_use", "id": kw["id"], "name": "Agent", "input": {}}
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}, call]}}
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": kw["id"], "content": "x"}]},
    }


def scheduled_project(tmp: Path) -> Path:
    sid = "sess"
    (tmp / f"{sid}.jsonl").write_text(
        jl(
            master_line("prompt", text="[scheduled] mail-watch"),
            master_line("agent", id="t-mail"),
            master_line("result", id="t-mail"),
            {"type": "user", "isMeta": True, "message": {"content": "meta noise"}},
            master_line("prompt", text="[web] [#w12] build the status line"),
            {"type": "user", "message": {"content": "<task-notification>done</task-notification>"}},
            master_line("agent", id="t-work"),
            master_line(
                "prompt", text=[{"type": "text", "text": "[web] [#w13] [scheduled] brief"}]
            ),
            master_line("agent", id="t-web-sched"),
            master_line("prompt", text="fix the bug"),
        )
    )
    sub = tmp / sid / "subagents"
    sub.mkdir(parents=True)
    for aid, tool, desc in (
        ("m", "t-mail", "Inbox sweep"),
        ("w", "t-work", "Status line"),
        ("s", "t-web-sched", "Brief"),
        ("u", "t-unknown", "Mail-watch fallback"),
        ("x", "t-unknown2", "Refactor api"),
    ):
        (sub / f"agent-{aid}.meta.json").write_text(
            json.dumps({"description": desc, "toolUseId": tool, "agentType": "general-purpose"})
        )
    return tmp


def test_scan_classifies_scheduled_agents(tmp_path):
    index = agents.SessionIndex()
    pattern = re.compile(agents.DEFAULT_SCHEDULED_PATTERN)
    res = agents.scan(scheduled_project(tmp_path), pattern=pattern, index=index)
    kinds = {a["id"]: a["kind"] for a in res["active"]}
    assert kinds == {"m": "scheduled", "w": "work", "s": "scheduled", "u": "scheduled", "x": "work"}
    assert index.last_prompt == "fix the bug"
    # incremental: a new scheduled prompt appended later is picked up without re-reading
    with (tmp_path / "sess.jsonl").open("a") as f:
        f.write(jl(master_line("prompt", text="[scheduled] check-in")))
    agents.scan(tmp_path, pattern=pattern, index=index)
    assert index.last_prompt == "[scheduled] check-in"


def test_pasted_prompt_counts_as_last_prompt():
    """A long typed message arrives wrapped in <pasted_content>; it must replace the old
    [scheduled] prompt, so the agents it spawns count as work."""
    index = agents.SessionIndex()
    pasted = "<pasted_content id=1>\n[web] [#w20] fix the hub bug\n</pasted_content id=1>"
    for row in (
        master_line("prompt", text="[scheduled] check-in"),
        master_line("agent", id="t-sched"),
        master_line("prompt", text=pasted),
        master_line("agent", id="t-pasted"),
        master_line("prompt", text="refactor the api"),
        master_line("agent", id="t-plain"),
    ):
        index.feed(row)
    kinds = {k: "scheduled" if agents.is_scheduled(v) else "work" for k, v in index.spawned.items()}
    assert kinds == {"t-sched": "scheduled", "t-pasted": "work", "t-plain": "work"}
    assert index.spawned["t-pasted"] == "[web] [#w20] fix the hub bug"


def queued(text: str) -> dict:
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text}}


def test_queued_prompt_counts_as_last_prompt(tmp_path):
    """A message typed while the master is busy is taken into the running turn as a
    queued_command attachment; its spawns must not inherit the older prompt. Notices queued the
    same way are no prompts, and the earlier enqueue line does not move the prompt yet."""
    pasted = "<pasted_content id=2>\n[web] [#w31] fix the feed\n</pasted_content id=2>"
    notice = (
        "<task-notification><task-id>b1</task-id><status>completed</status></task-notification>"
    )
    path = tmp_path / "sess.jsonl"
    path.write_text(
        jl(
            master_line("prompt", text="[scheduled] mail-watch"),
            {"type": "queue-operation", "operation": "enqueue", "content": "[web] [#w30] add x"},
            master_line("agent", id="t-sched"),
            queued("[web] [#w30] add x"),
            master_line("agent", id="t-queued"),
            queued('<agent-message from="a1">\nprogress\n</agent-message>'),
            queued(notice),
            master_line("agent", id="t-after-notice"),
            queued(pasted),
            master_line("agent", id="t-pasted"),
        )
    )
    index = agents.SessionIndex()
    index.update(path)
    assert index.spawned == {
        "t-sched": "[scheduled] mail-watch",
        "t-queued": "[web] [#w30] add x",
        "t-after-notice": "[web] [#w30] add x",
        "t-pasted": "[web] [#w31] fix the feed",
    }
    assert index.notices.keys() == {"b1"}


def test_notice_turn_spawns_keep_the_last_work_prompt():
    """A turn started by a subagent's end or message follows up on work: its spawns take the
    newest non-scheduled prompt, not a [scheduled] one that came in between. Notices taken into
    a running turn (queued_command) keep that turn's prompt."""
    pat = re.compile(agents.DEFAULT_SCHEDULED_PATTERN)
    notice = (
        "<task-notification><task-id>a9</task-id><status>completed</status></task-notification>"
    )
    index = agents.SessionIndex()
    for row in (
        master_line("prompt", text="[web] [#w40] build the chart"),
        master_line("agent", id="t-work"),
        master_line("prompt", text="[scheduled] check-in"),
        master_line("agent", id="t-sched"),
        queued(notice),
        master_line("agent", id="t-sched-2"),
        master_line("prompt", text=notice),
        master_line("agent", id="t-followup"),
        master_line("prompt", text='<agent-message from="a2">\nstarted\n</agent-message>'),
        master_line("agent", id="t-followup-2"),
        master_line("prompt", text="[scheduled] mail-watch"),
        master_line("agent", id="t-mail"),
    ):
        index.feed(row)
    kinds = {
        k: "scheduled" if agents.is_scheduled(v, "", pat) else "work"
        for k, v in index.spawned.items()
    }
    assert kinds == {
        "t-work": "work",
        "t-sched": "scheduled",
        "t-sched-2": "scheduled",
        "t-followup": "work",
        "t-followup-2": "work",
        "t-mail": "scheduled",
    }
    assert index.spawned["t-followup"] == "[web] [#w40] build the chart"
    # the description still makes a notice turn's spawn scheduled
    assert agents.is_scheduled(index.spawned["t-followup"], "Mail-watch follow-up", pat)


def test_is_scheduled():
    assert agents.is_scheduled("[scheduled] check-in")
    assert agents.is_scheduled("[web] [#w4] [scheduled] mail-watch")
    assert not agents.is_scheduled("[web] [#w4] please check the mail")
    pat = re.compile(agents.DEFAULT_SCHEDULED_PATTERN)
    assert agents.is_scheduled("anything", "Morning brief prep", pat)
    assert not agents.is_scheduled("build ui", "Refactor", pat)


def test_is_scheduled_ignores_the_node_tags():
    """2026-11-01: agents spawned from web messages showed as scheduled (hidden in the top bar):
    the pattern matched thread titles and context in the message's tags."""
    pat = re.compile(agents.DEFAULT_SCHEDULED_PATTERN)
    context = "[context t45: note: daily 08:00 ↵ me 09:58: [photo] /p/x.png the check-in] "
    web = [
        "[web] [#w3640] [unsorted: t5 Hub | t45 Morning brief | t7 Mail-watch] fix the icons",
        f"[web] [#w3641] [thread t45: Morning brief] {context}[voice] add rain",
        "[peer bmw] [#p12] [thread t9: Check-in] status?",
        "[web] [#w3642] [thread t45: Morning brief] [context t45: me 08:01: the mail-watch",
        "[web] [#w3643] ok [reply to #w3600: ☀️ Morning brief: 3 meetings]",
    ]
    for prompt in web:
        assert not agents.is_scheduled(prompt, "", pat), prompt
    assert agents.strip_tags(web[1]) == "[voice] add rain"
    assert agents.strip_tags(web[3]) == ""
    assert agents.is_scheduled("[scheduled] check-in", "", pat)
    assert agents.is_scheduled("[web] [#w4] [scheduled] mail-watch", "", pat)
    assert agents.is_scheduled("[web] [#w5] [thread t45: Morning brief] run /update", "", pat)


def test_master_activity_kind_follows_prompt(tmp_path, monkeypatch):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.project_dir = scheduled_project(tmp_path)
    monkeypatch.setattr(agents, "INDEX", agents.SessionIndex())
    monkeypatch.setattr("node.tmux.capture", lambda target: BUSY_PANE)
    assert node.snapshot()["activity"]["kind"] == "work"
    with (tmp_path / "sess.jsonl").open("a") as f:
        f.write(jl(master_line("prompt", text="[scheduled] mail-watch")))
    snap = node.snapshot()
    assert snap["activity"]["kind"] == "scheduled"
    assert snap["activity"]["last"]["kind"] == "scheduled"


def test_finished_limits_per_kind(tmp_path):
    proj = scheduled_project(tmp_path)
    sub = proj / "sess" / "subagents"
    for p in sub.glob("agent-*.meta.json"):
        p.unlink()
    for n in range(12):
        for kind, desc in (("s", "Hourly mail-watch"), ("w", "Refactor api")):
            (sub / f"agent-{kind}{n}.meta.json").write_text(
                json.dumps({"description": desc, "toolUseId": "none", "finished": True})
            )
            (sub / f"agent-{kind}{n}.jsonl").write_text(
                jl({"type": "user", "timestamp": f"2026-10-29T05:{n:02d}:0{int(kind == 'w')}Z"})
            )
    pattern = re.compile(agents.DEFAULT_SCHEDULED_PATTERN)
    res = agents.scan(proj, 3, 5, pattern=pattern, index=agents.SessionIndex())
    kinds = [a["kind"] for a in res["finished"]]
    assert kinds.count("work") == 3 and kinds.count("scheduled") == 5
    assert res["finished"][0]["id"] == "w11"


def test_local_api_refuses_other_hosts_and_cross_site(tmp_path):
    from fastapi.testclient import TestClient

    sent = []

    def handler(req: httpx.Request):
        sent.append(json.loads(req.content))
        return httpx.Response(200, json={"id": 1})

    api = TestClient(node_with(tmp_path, handler).local_api(), base_url="http://127.0.0.1:8791")
    assert api.get("/health").status_code == 200
    assert api.post("/notify", json={"html": "hi"}).json() == {"id": 1}
    items = [{"text": "VAT Q3", "buttons": ["Snooze"], "input": True}]
    assert api.post("/notify", json={"html": "x", "items": items}).json() == {"id": 1}
    assert sent[-1]["items"] == items and "voice" not in sent[-1]
    assert api.get("/health", headers={"Host": "rebind.example:8791"}).status_code == 403
    docker = {"Host": "host.docker.internal:8791"}
    assert api.post("/notify", json={"html": "x"}, headers=docker).json() == {"id": 1}
    assert api.get("/health", headers=docker).status_code == 403
    cross = {"Sec-Fetch-Site": "cross-site"}
    assert api.post("/notify", json={"html": "x"}, headers=cross).status_code == 403


PEER_LINE = "[peer mondrio] [#p9] [reply to #p7] two open ↵ see list"


def test_peer_deliver_injected_without_web_prefix(tmp_path, monkeypatch):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    p = {"cmd": "deliver", "id": 9, "kind": "peer", "text": PEER_LINE, "line": PEER_LINE}
    asyncio.run(node.handle(p))
    assert (tmp_path / "inbox.log").read_text().rstrip("\n").split("\t")[1] == PEER_LINE
    sent = []
    monkeypatch.setattr("node.tmux.send_text", lambda target, text: sent.append((target, text)))
    node.cfg.inbox_log, node.cfg.tmux_target = None, "fake-session:"
    asyncio.run(node.handle({**p, "line": PEER_LINE + "\n\x1b[2Kx"}))
    asyncio.run(node.handle({"cmd": "deliver", "id": 4, "kind": "text", "text": "hi"}))
    assert sent == [
        ("fake-session:", PEER_LINE + " ↵ [2Kx"),
        ("fake-session:", "[web] [#w4] hi"),
    ]


def test_register_sends_description(tmp_path):
    seen = []

    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"prefs": {}})

    node = node_with(tmp_path, handler)
    asyncio.run(node.register())
    assert "description" not in seen[-1]
    node.cfg.description = "Work assistant"
    asyncio.run(node.register())
    assert seen[-1]["description"] == "Work assistant"


def test_local_api_peer_and_hosts(tmp_path):
    from fastapi.testclient import TestClient

    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, json.loads(req.content or b"null")))
        if req.url.path == "/api/nodes/n1/peers":
            if old_hub:
                return httpx.Response(404, json={"detail": "Not Found"})
            return httpx.Response(200, json=[{"name": "mondrio", "send": True, "receive": False}])
        if req.url.path == "/api/hosts":
            return httpx.Response(200, json=[{"name": "mondrio", "online": True}])
        return httpx.Response(200, json={"id": 12, "mirror_id": 13})

    old_hub = False
    api = TestClient(node_with(tmp_path, handler).local_api(), base_url="http://127.0.0.1:8791")
    r = api.post("/peer", json={"to": "mondrio", "text": "hi", "reply_to": 7})
    assert r.json() == {"id": 12, "mirror_id": 13}
    # hosts reachable under the hub's peer policy
    assert api.get("/hosts").json() == [{"name": "mondrio", "send": True, "receive": False}]
    # an older hub without /peers: every host
    old_hub = True
    assert api.get("/hosts").json() == [{"name": "mondrio", "online": True}]
    assert seen == [
        ("POST", "/api/nodes/n1/peer", {"to": "mondrio", "text": "hi", "reply_to": 7}),
        ("GET", "/api/nodes/n1/peers", None),
        ("GET", "/api/nodes/n1/peers", None),
        ("GET", "/api/hosts", None),
    ]


def load_script(name: str):
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_file_location

    path = str(Path(__file__).resolve().parent.parent / "bin" / name)
    spec = spec_from_file_location(name, path, loader=SourceFileLoader(name, path))
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_hub_send_args_and_hub_hosts_rows():
    send = load_script("hub-send")
    assert send.parse(["mondrio", "hi there"]) == {
        "to": "mondrio",
        "text": "hi there",
        "reply_to": None,
    }
    for ref in ("p12", "#p12", "12"):
        assert send.parse(["personal", "x", "--reply-to", ref])["reply_to"] == 12
    hosts = load_script("hub-hosts")
    rows = hosts.rows(
        [
            {"name": "personal", "online": True, "description": "Personal assistant"},
            {"name": "mondrio", "online": False, "description": ""},
        ]
    )
    assert rows == ["personal  online   Personal assistant", "mondrio   offline"]
    # one-way pairs under the hub's peer policy
    rows = hosts.rows(
        [
            {"name": "personal", "online": True, "send": True, "receive": False},
            {"name": "bmw", "online": False, "description": "Work", "send": False, "receive": True},
        ]
    )
    assert rows == ["personal  online   [send-only]", "bmw       offline  [receive-only] Work"]
    # renamed in the app: the app name is shown, the routing name stays first
    rows = hosts.rows([{"name": "bmw", "online": True, "display_name": "Work laptop"}])
    assert rows == ["bmw  online   (shown as Work laptop)"]


def test_hub_status_args_and_status_tap_line():
    status = load_script("hub-status")
    assert status.parse(["<b>Working on</b>"]) == {"html": "<b>Working on</b>"}
    items = [{"text": "VAT Q3 due", "buttons": ["Paid", "Remind me tomorrow"]}]
    assert status.parse(["", "--waiting", json.dumps(items)]) == {"html": "", "waiting": items}
    with pytest.raises(SystemExit):
        status.parse(["x", "--waiting", "not json"])
    with pytest.raises(SystemExit):
        status.parse(["x", "--waiting", '{"text": "not a list"}'])
    # optional deadline and context pass through as given
    full = [{**items[0], "due": "2026-10-31", "context": "accountant mail", "ref": "1458"}]
    assert status.parse(["", "--waiting", json.dumps(full)])["waiting"] == full
    for bad in ({"due": 31}, {"context": ["x"]}, {"ref": 1458}):
        with pytest.raises(SystemExit):
            status.parse(["", "--waiting", json.dumps([{**items[0], **bad}])])
    line = format_inbound({"id": 21, "kind": "status", "text": "Paid [re: VAT Q3 due]"})
    assert line == "[#w21] [status] [button] Paid [re: VAT Q3 due]"
    reply = {"id": 22, "kind": "status_reply", "text": "paid via bunq ↵ yesterday [re: VAT Q3 due]"}
    assert (
        format_inbound(reply)
        == "[#w22] [status] [reply] paid via bunq ↵ yesterday [re: VAT Q3 due]"
    )
    gone = {"id": 23, "kind": "dismiss", "text": "dismissed [re: VAT Q3 due] (#1458)"}
    assert format_inbound(gone) == "[#w23] [status] dismissed [re: VAT Q3 due] (#1458)"


def test_hub_notify_args_with_items_and_item_lines():
    notify = load_script("hub-notify")
    assert notify.parse(["hi", "#w12", "Yes|No;Later"]) == {
        "html": "hi",
        "voice": False,
        "reply_to": 12,
        "buttons": [["Yes", "No"], ["Later"]],
    }
    items = [
        {"text": "VAT Q3 €22,543", "buttons": ["Pay reminder", "Snooze"], "input": True},
        {"text": "Dentist invoice"},
    ]
    body = notify.parse(["📬 <b>Mail</b>", "w3", "--items", json.dumps(items)])
    assert body["items"] == items and body["reply_to"] == 3
    for bad in ("not json", '{"text": "x"}', '[{"text": 1}]', '[{"text": "x", "input": "yes"}]'):
        with pytest.raises(SystemExit):
            notify.parse(["x", "--items", bad])
    with pytest.raises(SystemExit):
        notify.parse(["x", "--items", json.dumps([{"text": "x", "buttons": "Paid"}])])
    assert "action" not in notify.parse(["x", "w3", "A|B"])
    ask = ["--items", json.dumps([{"text": "Pay?", "buttons": ["Yes", "No"], "input": True}])]
    body = notify.parse(["x", "--action", "--due", "2026-10-31T17:00+01:00", *ask])
    assert body["action"] is True and body["due"].startswith("2026-10-31T")
    assert notify.parse(["x", "--action", *ask]).get("due") is None
    assert notify.parse(["x", "--action", "--form", '[{"name": "a"}]'])["action"] is True
    one = [{"text": "Pay?", "buttons": ["Yes"], "input": True}]
    no_box = [{"text": "Pay?", "buttons": ["Yes", "No"]}]
    for bad in (
        ["--due", "2026-10-31T17:00"],
        ["--action", "--due", "Friday", *ask],
        ["--action"],
        ["--action", "A|B"],
        ["--action", "--items", json.dumps(one)],
        ["--action", "--items", json.dumps(no_box)],
    ):
        with pytest.raises(SystemExit):
            notify.parse(["x", *bad])
    tap = {"id": 31, "kind": "item", "text": "Snooze [re: VAT Q3 €22,543]"}
    assert format_inbound(tap) == "[#w31] [item] [button] Snooze [re: VAT Q3 €22,543]"
    reply = {"id": 32, "kind": "item_reply", "text": "paid ↵ via bunq [re: VAT Q3 €22,543]"}
    assert format_inbound(reply) == "[#w32] [item] [reply] paid ↵ via bunq [re: VAT Q3 €22,543]"


def bash_call(use_id: str, command: str, description: str = "", background: bool = True) -> dict:
    inp = {"command": command, "description": description}
    if background:
        inp["run_in_background"] = True
    call = {"type": "tool_use", "id": use_id, "name": "Bash", "input": inp}
    return {
        "type": "assistant",
        "timestamp": "2026-10-29T08:00:00Z",
        "message": {"content": [call]},
    }


def tool_result(use_id: str, text: str, meta: dict | None = None, error: bool = False) -> dict:
    res = {"type": "tool_result", "tool_use_id": use_id, "content": text, "is_error": error}
    return {
        "type": "user",
        "timestamp": "2026-10-29T08:00:01Z",
        "message": {"content": [res]},
        "toolUseResult": meta or {},
    }


def bg_started(use_id: str, sid: str) -> dict:
    text = f"Command running in background with ID: {sid}. Output is being written to: /t/{sid}"
    return tool_result(use_id, text, {"backgroundTaskId": sid})


def notice(sid: str, status: str) -> str:
    return (
        f"<task-notification>\n<task-id>{sid}</task-id>\n<status>{status}</status>\n"
        f'<summary>Background command "x" {status}</summary>\n</task-notification>'
    )


def stop_call(use_id: str, sid: str) -> dict:
    call = {"type": "tool_use", "id": use_id, "name": "TaskStop", "input": {"task_id": sid}}
    return {"type": "assistant", "message": {"content": [call]}}


def running(index: agents.SessionIndex) -> list[str]:
    return [p["id"] for p in index.processes() if p["running"]]


def test_background_shells_start_and_end_by_notification(tmp_path):
    session = tmp_path / "s.jsonl"
    session.write_text(
        jl(
            bash_call("t1", "npm run dev -- --port 5173", "Start the dev server"),
            bg_started("t1", "b1"),
            bash_call("t2", "caffeinate -dims", "Keep the Mac awake"),
            bg_started("t2", "b2"),
            bash_call("t3", "gh run watch 1", "Watch CI"),
            bg_started("t3", "b3"),
            {
                "type": "user",
                "timestamp": "2026-10-29T08:05:00Z",
                "message": {"content": notice("b1", "completed")},
            },
        )
    )
    index = agents.SessionIndex()
    index.update(session)
    assert running(index) == ["b2", "b3"]
    procs = {p["id"]: p for p in index.processes()}
    assert procs["b2"] == {
        "id": "b2",
        "kind": "process",
        "description": "Keep the Mac awake",
        "command": "caffeinate -dims",
        "started_at": "2026-10-29T08:00:00Z",
        "running": True,
    }
    assert procs["b1"]["running"] is False and procs["b1"]["status"] == "completed"
    assert procs["b1"]["ended_at"] == "2026-10-29T08:05:00Z"
    # incremental: a notice absorbed mid-turn only shows up as a queue entry
    with session.open("a") as f:
        f.write(
            jl(
                {
                    "type": "queue-operation",
                    "operation": "enqueue",
                    "content": notice("b3", "failed"),
                },
            )
        )
    index.update(session)
    assert running(index) == ["b2"]
    assert index.offset == session.stat().st_size


def test_background_shells_stopped_by_task_stop(tmp_path):
    session = tmp_path / "s.jsonl"
    session.write_text(
        jl(
            bash_call("t1", "cloudflared tunnel --url http://127.0.0.1:8080", "Tunnel"),
            bg_started("t1", "b1"),
            bash_call("t2", "sleep 600", "Timer"),
            bg_started("t2", "b2"),
            bash_call("t3", "python -m http.server", "Static server"),
            bg_started("t3", "b3"),
            stop_call("s1", "b1"),
            tool_result("s1", '{"message":"Successfully stopped task: b1","task_id":"b1"}'),
            stop_call("s2", "b2"),
            tool_result(
                "s2", "<tool_use_error>Task b2 is not running</tool_use_error>", error=True
            ),
            stop_call("s3", "b3"),
            tool_result("s3", "<tool_use_error>Permission denied</tool_use_error>", error=True),
        )
    )
    index = agents.SessionIndex()
    index.update(session)
    assert running(index) == ["b3"]
    ended = {p["id"]: p["status"] for p in index.processes() if not p["running"]}
    assert ended == {"b1": "stopped", "b2": "stopped"}
    assert index.stops == {}


def test_background_shells_moved_after_timeout_and_foreground_ignored(tmp_path):
    session = tmp_path / "s.jsonl"
    moved = (
        "Command did not complete within its 120s timeout and was moved to the background"
        " (ID: b9). Output is being written to: /t/b9.output"
    )
    session.write_text(
        jl(
            bash_call("t1", "uv sync", "Install deps", background=False),
            tool_result("t1", moved),
            # a foreground command whose output merely mentions an id
            bash_call("t2", "gh api", "Create a hook", background=False),
            tool_result("t2", "Created with ID: 42"),
            # older CLIs: only the result text carries the id
            bash_call("t3", "tail -f log", "Follow log"),
            tool_result("t3", "Command running in background with ID: b10. Output in /t/b10"),
        )
    )
    index = agents.SessionIndex()
    index.update(session)
    assert running(index) == ["b9", "b10"]
    assert index.processes()[0]["description"] == "Install deps"


def test_background_shells_compaction_lists_survivors(tmp_path):
    """After a compaction the CLI writes one task_status per shell still running; shells it
    leaves out ended unseen, and ids never seen before (resumed session) get added."""
    session = tmp_path / "s.jsonl"
    status = {
        "type": "task_status",
        "taskId": "b2",
        "taskType": "local_bash",
        "description": "Keep the Mac awake",
        "status": "running",
        "shell": {"command": "exec caffeinate -dims", "kind": "bash"},
    }
    other = {**status, "taskId": "x7", "description": "Old server", "shell": {"command": "serve"}}
    agent = {**status, "taskId": "a1", "taskType": "local_agent", "description": "Research"}
    session.write_text(
        jl(
            bash_call("t1", "npm run dev", "Dev server"),
            bg_started("t1", "b1"),
            bash_call("t2", "caffeinate -dims", "Keep awake"),
            bg_started("t2", "b2"),
            {"type": "system", "subtype": "compact_boundary", "timestamp": "2026-10-29T09:00:00Z"},
            {"type": "attachment", "attachment": status},
            {"type": "attachment", "attachment": other},
            {"type": "attachment", "attachment": agent},
        )
    )
    index = agents.SessionIndex()
    index.update(session)
    assert sorted(running(index)) == ["b2", "x7"]
    procs = {p["id"]: p for p in index.processes()}
    assert procs["b1"]["status"] == "gone"
    assert procs["b2"]["started_at"] == "2026-10-29T08:00:00Z"
    assert procs["b2"]["description"] == "Keep the Mac awake"
    assert procs["x7"]["started_at"] is None and procs["x7"]["command"] == "serve"


def test_snapshot_keeps_footer_count_for_unknown_shells(tmp_path, monkeypatch):
    """The footer counts shells the transcript cannot name (e.g. started before a resume):
    `background` keeps that count so the UI shows them as 'other shells'."""
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.project_dir = tmp_path
    (tmp_path / "s.jsonl").write_text(
        jl(bash_call("t1", "make serve", "Serve"), bg_started("t1", "b1"))
    )
    monkeypatch.setattr(agents, "INDEX", agents.SessionIndex())
    pane = "done\n────\n❯ \n────\n  ⏵⏵ bypass permissions on · 3 shells"
    monkeypatch.setattr("node.tmux.capture", lambda target: pane)
    snap = node.snapshot()["agents"]
    assert snap["background"] == 3
    assert [p["id"] for p in snap["processes"]] == ["b1"]
    assert snap["active"] == []


def test_hub_token_created_once_owner_only_and_enrolled(tmp_path):
    from node.main import hub_token

    path = tmp_path / "data" / "hub-token"
    token = hub_token(path)
    assert len(token) >= 43 and hub_token(path) == token
    assert path.stat().st_mode & 0o777 == 0o600
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.headers.get("authorization")))
        return httpx.Response(200, json={"state": "pending", "id": 1})

    cfg = Config(name="n1", hub_url="http://hub", token_file=path)
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    node = Node(cfg, client)
    asyncio.run(node.enroll())
    assert calls == [("/api/nodes/n1/enroll", f"Bearer {token}")]
    assert node.enrolled == "pending"
    node.enrolled = "approved"
    asyncio.run(node.enroll())  # nothing more to ask
    assert len(calls) == 1


def test_enroll_with_an_older_hub(tmp_path):
    cfg = Config(name="n1", hub_url="http://hub", token_file=tmp_path / "t")
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404)),
        base_url="http://hub/api/nodes/n1",
    )
    node = Node(cfg, client)
    asyncio.run(node.enroll())
    assert node.enrolled == "approved"


def test_voice_reply_uses_hub_gemini_first(tmp_path):
    tts = tmp_path / "tts"
    tts.write_text("#!/bin/sh\necho should-not-run >&2; exit 1\n")
    tts.chmod(0o755)
    calls = []

    def handler(req: httpx.Request):
        calls.append(req.url.path)
        return httpx.Response(200, json={"id": 7, "audio_url": "/media/a.wav"})

    node = node_with(tmp_path, handler)
    node.cfg.tts_cmd = str(tts)
    asyncio.run(node.speak(7, "<b>Done</b> 🚀"))
    assert calls == ["/api/nodes/n1/messages/7/speak"]
    asyncio.run(node.speak(8, "🚀"))  # nothing to say: no call at all
    assert len(calls) == 1


@pytest.mark.parametrize("status", [409, 502, 404])
def test_voice_reply_falls_back_to_tts_cmd(tmp_path, status):
    out = tmp_path / "reply.m4a"
    tts = tmp_path / "tts"
    said = tmp_path / "said.txt"
    tts.write_text(f'#!/bin/sh\ncat > "{said}"\nprintf audio > "{out}"\necho "{out}"\n')
    tts.chmod(0o755)
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.url.path, req.headers.get("content-type", "").split(";")[0]))
        if req.url.path.endswith("/speak"):
            return httpx.Response(status, json={"detail": "GEMINI_API_KEY is not set"})
        return httpx.Response(200, json={})

    node = node_with(tmp_path, handler)
    node.cfg.tts_cmd = str(tts)
    asyncio.run(node.speak(7, "<b>Done</b> 🚀"))
    assert calls == [
        ("/api/nodes/n1/messages/7/speak", ""),
        ("/api/nodes/n1/messages/7/audio", "multipart/form-data"),
    ]
    assert said.read_text() == "Done"
    assert not out.exists()


def test_voice_reply_hub_unreachable_and_no_tts_cmd(tmp_path):
    def handler(req: httpx.Request):
        raise httpx.ConnectError("down")

    node = node_with(tmp_path, handler)
    node.cfg.tts_cmd = ""
    asyncio.run(node.speak(7, "hello"))  # no exception


# delivery confirmation: the TUI sometimes drops a typed message


def stream_once(node: Node, payload: dict, posts: list) -> None:
    """Run the hub stream loop for one command until the node acks it."""
    acked = asyncio.Event()

    def handler(req: httpx.Request):
        path = req.url.path.removeprefix("/api/nodes/n1")
        if path == "/stream":
            return httpx.Response(200, text=f"data: {json.dumps(payload)}\n\n")
        body = json.loads(req.content) if req.content else None
        posts.append((req.method, path, body))
        if path == "/ack":
            acked.set()
        return httpx.Response(200, json={"prefs": {}, "id": 99})

    node.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )

    async def run():
        task = asyncio.create_task(node.stream_loop())
        await asyncio.wait_for(acked.wait(), 10)
        task.cancel()

    asyncio.run(run())


@pytest.fixture
def typed(tmp_path, monkeypatch):
    """A node typing into a fake pane; `drop` = how many typings the TUI swallows."""
    session = tmp_path / "proj" / "s1.jsonl"
    session.parent.mkdir()
    session.write_text(jl({"type": "user", "message": {"content": "earlier"}}))
    state = {"drop": 0, "typed": [], "keys": []}

    def send_text(target, text):
        state["typed"].append(text)
        if len(state["typed"]) > state["drop"]:
            with session.open("a") as f:
                f.write(jl({"type": "user", "message": {"content": text}}))

    monkeypatch.setattr("node.tmux.send_text", send_text)
    monkeypatch.setattr("node.tmux.send_key", lambda t, k: state["keys"].append(k))
    monkeypatch.setattr("node.tmux.capture", lambda target: "done\n────\n❯ \n────")
    monkeypatch.setattr("node.main.CONFIRM_SECONDS", 0.05)
    monkeypatch.setattr("node.main.CONFIRM_POLL", 0)
    monkeypatch.setattr("node.main.UNSTICK_SETTLE", 0)
    monkeypatch.setattr("node.main.RETRY_FIRST", 0)
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.inbox_log, node.cfg.tmux_target = None, "fake:"
    node.cfg.project_dir = session.parent
    state["node"], state["restarts"] = node, 0

    async def restart(*a, **kw):
        state["restarts"] += 1
        return True

    node.restart = restart
    return state


DELIVER = {"cmd": "deliver", "id": 12, "kind": "text", "text": "hi", "delivery": 5}


def test_delivery_confirmed_first_time(typed):
    posts = []
    stream_once(typed["node"], DELIVER, posts)
    assert typed["typed"] == ["[web] [#w12] hi"]
    assert ("POST", "/messages/12/seen", None) in posts
    assert [p for p in posts if p[1] == "/ack"] == [("POST", "/ack", {"ids": [5]})]


def test_delivery_dropped_once_then_retyped(typed, caplog):
    typed["drop"] = 1
    posts = []
    stream_once(typed["node"], DELIVER, posts)
    assert typed["typed"] == ["[web] [#w12] hi"] * 2 and typed["keys"] == []
    assert ("POST", "/messages/12/seen", None) in posts
    assert [p[1] for p in posts].count("/ack") == 1
    assert not [p for p in posts if p[1] == "/messages"]


def test_delivery_never_taken_escape_then_restart_then_alert(typed, caplog):
    typed["drop"] = 99
    posts = []
    with caplog.at_level("WARNING"):
        stream_once(typed["node"], DELIVER, posts)
    # 2 tries, Escape and a 3rd, restart, then 2 more tries from the backlog
    assert len(typed["typed"]) == 5 and typed["keys"] == ["Escape"]
    assert typed["restarts"] == 1
    notice = {"html": "⚠️ #w12 did not reach the assistant: session restarted, typing it again"}
    alert = {"html": "⚠️ #w12 may not have reached the assistant", "reply_to": 12}
    msgs = [p[2] for p in posts if p[1] == "/messages"]
    assert msgs == [notice, alert]
    assert not [p for p in posts if p[1].endswith("/seen")]
    assert [p[1] for p in posts].count("/ack") == 1


def test_delivery_taken_after_escape_needs_no_restart(typed):
    typed["drop"] = 2
    posts = []
    stream_once(typed["node"], DELIVER, posts)
    assert len(typed["typed"]) == 3 and typed["keys"] == ["Escape"]
    assert typed["restarts"] == 0
    assert ("POST", "/messages/12/seen", None) in posts
    assert not [p for p in posts if p[1] == "/messages"]


def test_delivery_restarts_at_most_once_per_gap(typed, caplog):
    typed["drop"] = 99
    typed["node"].recovered = time.monotonic()
    posts = []
    with caplog.at_level("WARNING"):
        stream_once(typed["node"], DELIVER, posts)
    assert len(typed["typed"]) == 3 and typed["restarts"] == 0
    assert "[#w12] may not have reached the assistant" in caplog.text
    alert = {"html": "⚠️ #w12 may not have reached the assistant", "reply_to": 12}
    assert [p[2] for p in posts if p[1] == "/messages"] == [alert]
    assert [p[1] for p in posts].count("/ack") == 1


def test_unreached_message_typed_again_once_when_idle(typed):
    typed["drop"] = 99
    node = typed["node"]
    node.recovered = time.monotonic()
    stream_once(node, DELIVER, [])
    count = len(typed["typed"])
    asyncio.run(node.missed_tick("busy"))
    assert len(typed["typed"]) == count
    asyncio.run(node.missed_tick("idle"))
    asyncio.run(node.missed_tick("idle"))
    assert typed["typed"][count:] == ["[web] [missed] [#w12] hi"]


def test_delivery_stuck_in_input_box_gets_enter_not_retyped(typed, monkeypatch):
    typed["drop"] = 99
    pane = "done\n────\n❯ [web] [#w12] hi\n────"
    monkeypatch.setattr("node.tmux.capture", lambda target: pane)
    asyncio.run(typed["node"].handle(DELIVER))
    # Enter, then Escape and Enter again (recovery), never typed twice
    assert typed["typed"] == ["[web] [#w12] hi"] and typed["keys"] == ["Enter", "Escape", "Enter"]


def test_delivery_queued_above_the_box_while_busy_is_not_retyped(typed, monkeypatch):
    typed["drop"] = 99
    pane = "✻ Working… (12s)\n[web] [#w12] hi\n────\n❯ \n────"
    monkeypatch.setattr("node.tmux.capture", lambda target: pane)
    posts = []
    stream_once(typed["node"], DELIVER, posts)
    assert typed["typed"] == ["[web] [#w12] hi"]
    assert ("POST", "/messages/12/seen", None) in posts


def test_delivery_not_retyped_over_other_text_in_the_box(typed, monkeypatch, caplog):
    typed["drop"] = 99
    monkeypatch.setattr("node.tmux.capture", lambda target: "done\n────\n❯ half typed\n────")
    posts = []
    with caplog.at_level("WARNING"):
        stream_once(typed["node"], DELIVER, posts)
    # never typed over it: Escape, still there, restart; the backlog types it on the new session
    assert typed["typed"] == ["[web] [#w12] hi"] * 2 and typed["keys"] == ["Escape"]
    assert typed["restarts"] == 1
    alerts = [p for p in posts if p[1] == "/messages"]
    assert len(alerts) == 2 and "may not have reached" in alerts[1][2]["html"]


def test_delivery_rechecks_the_transcript_from_before_the_first_typing(typed, monkeypatch):
    typed["drop"] = 99
    offsets = []
    real = agents.find_message

    def spy(path, offset, needle):
        offsets.append(offset)
        return real(path, offset, needle)

    monkeypatch.setattr("node.agents.find_message", spy)
    session = typed["node"].cfg.project_dir / "s1.jsonl"
    start = session.stat().st_size

    def send_text(target, text):
        # the TUI is busy: other lines land in the transcript, the message is not logged yet
        typed["typed"].append(text)
        with session.open("a") as f:
            f.write(jl({"type": "assistant", "message": {"content": "working"}}))

    monkeypatch.setattr("node.tmux.send_text", send_text)
    asyncio.run(typed["node"].handle(DELIVER))
    assert len(typed["typed"]) == 3  # 2 tries and one after Escape
    # the first poll of each attempt starts at the offset taken before the first typing
    assert offsets.count(start) >= 3


def test_delivery_queued_while_busy_or_compacting(tmp_path):
    s = tmp_path / "s.jsonl"
    s.write_text("")
    start = 0
    rows = [
        # a tool result that only mentions the tag does not count
        {
            "type": "user",
            "message": {"content": [{"type": "tool_result", "content": "[web] [#w7]"}]},
        },
        {"type": "queue-operation", "operation": "enqueue", "content": "[web] [#w7] hi"},
    ]
    s.write_text(jl(rows[0]))
    found, start = agents.find_message(s, 0, "[web] [#w7]")
    assert not found and start == s.stat().st_size
    with s.open("a") as f:
        f.write(jl(rows[1]))
    assert agents.find_message(s, start, "[web] [#w7]")[0]
    queued = {
        "type": "attachment",
        "attachment": {"type": "queued_command", "prompt": "[web] [#w8] x"},
    }
    s.write_text(jl(queued))
    assert agents.find_message(s, 0, "[web] [#w8]")[0]
    assert not agents.find_message(s, 0, "[web] [#w80]")[0]
    # while compacting the enqueue is logged empty: the queued line shows above the prompt box
    pane = "✻ Compacting conversation…\n[web] [#w9] hi\n────\n❯ \n────"
    assert tmux.queued_visible(pane, "[#w9]") and not tmux.queued_visible(pane, "[#w1]")
    # busy or idle too: the tag above the prompt box means it was submitted
    assert tmux.queued_visible("[web] [#w9] hi\n────\n❯ \n────", "[#w9]")
    # in the input box only: not submitted yet
    assert not tmux.queued_visible("done\n────\n❯ [web] [#w9] hi\n────", "[#w9]")


def test_delivery_unconfirmable_types_once(tmp_path, monkeypatch):
    """No transcript (or opencode): the old behaviour, no retries and no seen report."""
    sent = []
    monkeypatch.setattr("node.tmux.send_text", lambda t, text: sent.append(text))
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.inbox_log, node.cfg.project_dir = None, tmp_path / "none"
    asyncio.run(node.handle(DELIVER))
    assert sent == ["[web] [#w12] hi"]


def session_gone(typed, monkeypatch) -> dict:
    """tmux fails for the fake pane (session gone) while `gone["on"]`; RETRY_* made quick."""
    gone = {"on": True}
    fake_send, fake_capture = tmux.send_text, tmux.capture

    def failing(fn):
        def run(*args):
            if gone["on"]:
                raise subprocess.CalledProcessError(1, ["tmux"], stderr="can't find session")
            return fn(*args)

        return run

    monkeypatch.setattr("node.tmux.send_text", failing(fake_send))
    monkeypatch.setattr("node.tmux.capture", failing(fake_capture))
    monkeypatch.setattr("node.main.RETRY_FIRST", 0.01)
    monkeypatch.setattr("node.main.RETRY_MAX", 0.02)
    return gone


def test_messages_kept_while_the_session_is_gone_then_typed_in_order(typed, monkeypatch):
    """2026-11-01: messages sent while the tmux session was gone were dropped for good. Now they
    wait, unacked (a replay from the hub after a reconnect is not typed again), and go in order
    once the pane is back."""
    gone = session_gone(typed, monkeypatch)
    node = typed["node"]
    payloads = [DELIVER, {**DELIVER, "id": 13, "text": "yo", "delivery": 6}]
    posts, connects = [], []

    def handler(req: httpx.Request):
        path = req.url.path.removeprefix("/api/nodes/n1")
        if path == "/stream":
            # like the hub: every unacked delivery again on each new connection
            connects.append(1)
            acked = {i for m, p, b in posts if p == "/ack" for i in b["ids"]}
            rows = [p for p in payloads if p["delivery"] not in acked]
            return httpx.Response(200, text="".join(f"data: {json.dumps(p)}\n\n" for p in rows))
        posts.append((req.method, path, json.loads(req.content) if req.content else None))
        return httpx.Response(200, json={"prefs": {}})

    node.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )

    async def run():
        task = asyncio.create_task(node.stream_loop())
        while len(connects) < 2:  # the reconnect replays both, still waiting
            await asyncio.sleep(0.01)
        assert typed["typed"] == [] and not [p for p in posts if p[1] == "/ack"]
        assert [m["tag"] for m in node.backlog] == ["#w12", "#w13"]
        gone["on"] = False
        while len([p for p in posts if p[1] == "/ack"]) < 2:
            await asyncio.sleep(0.01)
        task.cancel()

    asyncio.run(asyncio.wait_for(run(), 10))
    assert typed["typed"] == ["[web] [#w12] hi", "[web] [#w13] yo"]
    assert [b for m, p, b in posts if p == "/ack"] == [{"ids": [5]}, {"ids": [6]}]
    assert ("POST", "/messages/12/seen", None) in posts
    assert ("POST", "/messages/13/seen", None) in posts
    assert node.backlog == [] and not [p for p in posts if p[1] == "/messages"]


def test_message_still_waiting_alerts_the_user_once(typed, monkeypatch):
    session_gone(typed, monkeypatch)
    monkeypatch.setattr("node.main.ALERT_AFTER", 0)
    posts = []

    def handler(req: httpx.Request):
        posts.append((req.url.path.removeprefix("/api/nodes/n1"), json.loads(req.content)))
        return httpx.Response(200, json={})

    node = typed["node"]
    node.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )

    async def run():
        await node.handle(DELIVER)
        await asyncio.sleep(0.2)  # several retries

    asyncio.run(run())
    alert = (
        "⚠️ #w12 not delivered yet: the assistant's tmux session is not running. "
        "It goes in once the session is back."
    )
    assert posts == [("/messages", {"html": alert, "reply_to": 12})]
    assert typed["typed"] == [] and len(node.backlog) == 1


def fake_hub(node: Node, payloads: list, posts: list, replay_acked: bool = False) -> list:
    """Like the hub: each stream connection sends the unacked deliveries again (or all of them
    with `replay_acked`, as when an ack got lost). Returns the list of connections."""
    connects = []

    def handler(req: httpx.Request):
        path = req.url.path.removeprefix("/api/nodes/n1")
        if path == "/stream":
            connects.append(1)
            acked = {i for m, p, b in posts if p == "/ack" for i in b["ids"]}
            rows = [p for p in payloads if replay_acked or p["delivery"] not in acked]
            return httpx.Response(200, text="".join(f"data: {json.dumps(p)}\n\n" for p in rows))
        posts.append((req.method, path, json.loads(req.content) if req.content else None))
        return httpx.Response(200, json={"prefs": {}})

    node.client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    return connects


def acks(posts: list) -> list[int]:
    return [i for m, p, b in posts if p == "/ack" for i in b["ids"]]


async def until(check, timeout: float = 5) -> None:
    async with asyncio.timeout(timeout):
        while not check():
            await asyncio.sleep(0.01)


def test_stop_and_later_messages_never_wait_for_a_slow_one(typed, monkeypatch):
    """2026-11-02 (w4256): the node took hub commands one at a time, so a voice note being
    transcribed (or a download, or the typing check) held up the next message and even Stop."""
    monkeypatch.setattr("node.main.ORDER_WAIT", 0.05)
    node, release, keys = typed["node"], asyncio.Event(), []
    monkeypatch.setattr("node.tmux.interrupt", lambda target: keys.append("Escape"))

    async def slow_transcribe(url):
        await release.wait()
        return "late words"

    node.transcribe = slow_transcribe
    voice = {"cmd": "voice", "id": 20, "audio_url": "/m/a.webm", "delivery": 7}
    text = {**DELIVER, "id": 21, "text": "quick", "delivery": 8}
    posts = []
    fake_hub(node, [voice, text, {"cmd": "interrupt", "delivery": 9}], posts)

    async def run():
        task = asyncio.create_task(node.stream_loop())
        await until(lambda: {8, 9} <= set(acks(posts)))
        assert keys == ["Escape"] and typed["typed"] == ["[web] [#w21] quick"]
        assert 7 not in acks(posts)
        release.set()
        await until(lambda: 7 in acks(posts))
        task.cancel()

    asyncio.run(run())
    assert typed["typed"] == ["[web] [#w21] quick", "[web] [#w20] [voice] late words"]
    assert sorted(acks(posts)) == [7, 8, 9]


def test_messages_typed_in_the_order_sent(typed):
    """A message a bit slower to prepare than the next one (within ORDER_WAIT) still goes first."""
    node = typed["node"]

    async def transcribe(url):
        await asyncio.sleep(0.2)
        return "first"

    node.transcribe = transcribe
    voice = {"cmd": "voice", "id": 20, "audio_url": "/m/a.webm", "delivery": 7}
    posts = []
    fake_hub(node, [voice, {**DELIVER, "id": 21, "text": "second", "delivery": 8}], posts)

    async def run():
        task = asyncio.create_task(node.stream_loop())
        await until(lambda: len(acks(posts)) == 2)
        task.cancel()

    asyncio.run(run())
    assert typed["typed"] == ["[web] [#w20] [voice] first", "[web] [#w21] second"]


def test_a_replayed_message_is_acked_again_not_typed_twice(typed):
    node, posts = typed["node"], []
    connects = fake_hub(node, [DELIVER], posts, replay_acked=True)

    async def run():
        task = asyncio.create_task(node.stream_loop())
        await until(lambda: len(connects) >= 2 and len(acks(posts)) >= 2)
        task.cancel()

    asyncio.run(run())
    assert typed["typed"] == ["[web] [#w12] hi"] and set(acks(posts)) == {5}


def test_pane_process_of_a_missing_session(monkeypatch):
    # tmux 3.6 `display -p -t gone:` prints empty fields and exits 0
    monkeypatch.setattr(tmux, "tmux", lambda *a: "\t\t\n")
    with pytest.raises(tmux.PaneMissing, match="assistant tmux session not running"):
        tmux.pane_process("claude:")
    assert not tmux.exists("claude:")

    def no_server(*a):
        raise subprocess.CalledProcessError(1, a, stderr="no server running")

    monkeypatch.setattr(tmux, "tmux", no_server)
    assert not tmux.exists("claude:")
    monkeypatch.setattr(tmux, "tmux", lambda *a: "42\t/w\tclaude\n")
    assert tmux.pane_process("claude:") == (42, "/w", "claude") and tmux.exists("claude:")


# restart: same chat, the pane's own command line


BOOT = (
    "\"claude --dangerously-skip-permissions --model opus --append-system-prompt 'be brief' "
    '\'Read rules.md and follow it. Then send a short \\"online\\" message.\'"'
)


def test_start_argv_drops_the_wait_ports_prefix():
    wait = "/a/assistant-wait-ports 8080 8002"
    want = ["claude", "--model", "opus", "--resume", "abc-1", restart.PROMPT]
    argv = restart.start_argv(f'"{wait}; claude --model opus boot"')
    assert restart.resume_argv(argv, "abc-1") == want
    # a command line already broken by an earlier restart
    broken = restart.start_argv(shlex.join(shlex.split(f"{wait}; claude --model opus boot")))
    assert restart.resume_argv(broken, "abc-1") == want


def test_resume_argv_keeps_flags_and_drops_the_boot_prompt():
    argv = restart.start_argv(BOOT)
    assert argv[-1].startswith("Read rules.md")
    out = restart.resume_argv(argv, "abc-1")
    assert out == [
        "claude",
        "--dangerously-skip-permissions",
        "--model",
        "opus",
        "--append-system-prompt",
        "be brief",
        "--resume",
        "abc-1",
        restart.PROMPT,
    ]
    again = restart.resume_argv(["env", "X=1", *out], "abc-2")
    assert again[:2] == ["env", "X=1"] and again[-3:] == ["--resume", "abc-2", restart.PROMPT]
    assert again.count("--resume") == 1
    assert restart.resume_argv(["claude", "-c"], None)[-2] == "--continue"
    assert restart.resume_argv(["opencode", "~/w", "-s", "x"], "ses_main") == [
        "opencode",
        "~/w",
        "--session",
        "ses_main",
    ]
    assert restart.resume_argv(["opencode", "-s", "x"], None) == ["opencode", "--continue"]
    with pytest.raises(restart.RestartError):
        restart.resume_argv(["bash"], "abc")


def test_restart_respawns_the_pane_on_the_same_session(tmp_path, monkeypatch):
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "42.json").write_text(json.dumps({"pid": 42, "sessionId": "sid-42"}))
    calls = []
    monkeypatch.setattr("node.tmux.pane_process", lambda t: (42, "/work dir", BOOT))
    monkeypatch.setattr("node.tmux.children", lambda pid: [43])
    monkeypatch.setattr("node.tmux.respawn", lambda *a: calls.append(a))
    posts = []

    def handler(req):
        posts.append(req.url.path)
        return httpx.Response(200, json={})

    node = node_with(tmp_path, handler)
    node.cfg.inbox_log, node.cfg.tmux_target, node.cfg.claude_sessions = None, "fake:", sessions
    asyncio.run(node.handle({"cmd": "restart"}))
    [(target, cwd, cmd)] = calls
    assert target == "fake:" and cwd == "/work dir"
    argv = shlex.split(cmd)
    assert argv[:2] == ["claude", "--dangerously-skip-permissions"]
    assert argv[-3:] == ["--resume", "sid-42", restart.PROMPT] and posts == []
    # the hub's main model and effort survive the restart
    node.main_flags = {"--model": "claude-sonnet-5-5", "--effort": "medium"}
    asyncio.run(node.handle({"cmd": "restart"}))
    argv = shlex.split(calls.pop()[2])
    assert argv[1:5] == ["--model", "claude-sonnet-5-5", "--effort", "medium"]
    assert argv[-3:] == ["--resume", "sid-42", restart.PROMPT]
    # no command found: the user gets an alert instead
    monkeypatch.setattr("node.tmux.pane_process", lambda t: (42, "/w", "zsh"))
    asyncio.run(node.handle({"cmd": "restart"}))
    assert posts == ["/api/nodes/n1/messages"] and len(calls) == 1


def restart_node(tmp_path, posts: list) -> Node:
    def handler(req):
        posts.append(json.loads(req.content)["html"])
        return httpx.Response(200, json={})

    node = node_with(tmp_path, handler)
    node.cfg.inbox_log, node.cfg.tmux_target = None, "fake:"
    return node


def test_restart_without_the_tmux_session_starts_it_the_usual_way(tmp_path, monkeypatch):
    """2026-11-01: restart crashed on int('') with the session gone. Now assistant-session starts
    it (a new chat), or the user reads that it is not running."""
    started = tmp_path / "assistant" / "started"

    def fake_tmux(*args):
        return "42\t/w\tclaude\n" if started.exists() else "\t\t\n"

    monkeypatch.setattr(tmux, "tmux", fake_tmux)
    monkeypatch.setattr("node.tmux.respawn", lambda *a: pytest.fail(f"respawned {a}"))
    posts = []
    node = restart_node(tmp_path, posts)
    assert asyncio.run(node.restart()) is False
    assert posts == ["⚠️ Restart failed: assistant tmux session not running"]
    starter = tmp_path / "assistant" / "bin" / "assistant-session"
    starter.parent.mkdir(parents=True)
    starter.write_text('touch "$(dirname "$0")/../started"\n')
    node.cfg.assistant_dir = tmp_path / "assistant"
    assert asyncio.run(node.restart()) is True
    assert started.exists()
    assert posts[1] == "⚠️ The assistant's tmux session was not running: started a new one"


def test_restart_starts_a_new_session_when_the_resumed_one_exits(tmp_path, monkeypatch):
    """2026-11-01: the resumed agent CLI exited 2 s after the restart and took the session with
    it (remain-on-exit off), until launchd's next run 3 min later."""
    monkeypatch.setattr("node.main.RESTART_CHECK", 0)
    state = {"respawned": False}

    def pane_process(target):
        if state["respawned"]:
            raise tmux.PaneMissing("assistant tmux session not running (fake:)")
        return 42, "/w", BOOT

    monkeypatch.setattr("node.tmux.pane_process", pane_process)
    monkeypatch.setattr("node.tmux.children", lambda pid: [])
    monkeypatch.setattr("node.tmux.respawn", lambda *a: state.update(respawned=True))
    posts = []
    node = restart_node(tmp_path, posts)

    async def run():
        assert await node.restart()
        await asyncio.gather(*node.tasks)

    asyncio.run(run())
    assert posts == [
        "⚠️ The assistant exited right after the restart: assistant tmux session not running"
    ]
    # still running after the check: nothing to say
    state["respawned"], posts[:] = False, []
    monkeypatch.setattr("node.tmux.respawn", lambda *a: None)
    asyncio.run(run())
    assert posts == []


def test_system_stats_collected_and_pushed(tmp_path):
    from node import sysstat

    sysstat.collect()
    d = sysstat.collect()
    assert set(d) - {"battery"} == {"cpu", "mem", "load", "cores", "mem_used_gb", "mem_total_gb"}
    assert 0 <= d["cpu"] <= 100 and 0 < d["mem"] <= 100 and len(d["load"]) == 3
    assert 0 < d["mem_used_gb"] <= d["mem_total_gb"] and d["cores"] >= 1
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, json.loads(req.content)))
        return httpx.Response(404)  # an older hub: ignored

    asyncio.run(node_with(tmp_path, handler).push_system())
    [(method, path, body)] = seen
    assert (method, path) == ("PUT", "/api/nodes/n1/system") and set(body) == set(d)


def test_plan_usage_read_and_pushed(tmp_path):
    from node import sysstat

    path = tmp_path / "usage.json"
    assert sysstat.plan_usage(path) is None
    five = {"used_percentage": 38.4, "resets_at": 1761843600}
    path.write_text(json.dumps({"five_hour": five, "seven_day": None, "at": 1761830000}))
    assert sysstat.plan_usage(path) == {"five_hour": five, "at": 1761830000}
    path.write_text(json.dumps({"seven_day": {"used_percentage": 140, "resets_at": 1}, "at": 2}))
    assert sysstat.plan_usage(path)["seven_day"]["used_percentage"] == 100
    for bad in ("{", "[]", '{"at": 1}', '{"five_hour": {"used_percentage": 5}, "at": 1}'):
        path.write_text(bad)
        assert sysstat.plan_usage(path) is None
    path.write_text(json.dumps({"five_hour": five, "at": 1761830000}))
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    node = node_with(tmp_path, handler)
    asyncio.run(node.push_system())
    node.cfg.usage_file = path
    asyncio.run(node.push_system())
    assert "usage" not in seen[0] and seen[1]["usage"] == {"five_hour": five, "at": 1761830000}


def day_usage(used, at, resets):
    week = {"used_percentage": used, "resets_at": resets}
    return {"seven_day": week, "at": int(at.timestamp())}


# naive local times: the day boundary and the reset are in the same zone on any machine
def day_times():
    from datetime import datetime

    fri, tue = datetime(2026, 10, 30, 15, 42), datetime(2026, 11, 3, 9, 5)
    begun = datetime(2026, 10, 27, 9, 5)  # a week before the reset
    return fri, tue, begun, datetime(2026, 10, 30)  # and the midnight before fri


def week_of(used):
    return {"used_percentage": used, "resets_at": 1}


def test_usage_history_samples_on_change_or_every_5_min_for_8_days(tmp_path):
    from node import sysstat

    path = tmp_path / "usage-history.json"
    t, reset = 1_000_000, 5_000_000

    def rec(at, used=20.0, now=None):
        week = {"used_percentage": used, "resets_at": reset}
        return sysstat.record_usage(path, at, week, now or at)

    assert rec(t) == [(t, 20.0, reset)]
    assert len(rec(t + 60)) == 1  # unchanged and under 5 min: no new sample
    assert len(rec(t + 300)) == 2  # unchanged but 5 min on
    assert len(rec(t + 310, 21.0)) == 3  # changed
    assert len(rec(t + 305, 22.0)) == 3  # older than the last sample: ignored
    assert [s[1] for s in json.loads(path.read_text())["samples"]] == [20.0, 20.0, 21.0]
    # samples older than 8 days go
    assert rec(t + 9 * 86400) == [(t + 9 * 86400, 20.0, reset)]
    # a broken file or bad samples start over
    for bad in ("{", '{"samples": [[1, 2]]}', '{"samples": 5}', "[]"):
        path.write_text(bad)
        assert rec(t) == [(t, 20.0, reset)]
    # unwritable: the samples still come back
    (tmp_path / "file").write_text("")
    assert sysstat.record_usage(
        tmp_path / "file" / "h.json", t, {**week_of(20), "resets_at": reset}, t
    )


def test_day_quota_start_is_the_last_reading_before_midnight(tmp_path):
    from datetime import datetime

    from node import sysstat

    fri, tue, _, _ = day_times()
    reset = int(tue.timestamp())
    hist, path = tmp_path / "h.json", tmp_path / "d.json"
    # Thursday 22:00 the node saw 18% used; nothing since until Friday afternoon (20%)
    thu = datetime(2026, 10, 29, 22, 0)
    sysstat.record_usage(
        hist, int(thu.timestamp()), week_of(18) | {"resets_at": reset}, thu.timestamp()
    )
    d = sysstat.day_quota(day_usage(20, fri, reset), path, fri, history=hist)
    days = (tue - datetime(2026, 10, 30)).total_seconds() / 86400  # Friday 00:00 to the reset
    assert d == {
        "budget": round(82 / days, 2),
        "used": 2,
        "left": round(82 / days - 2, 2),
        "start_used": 18,
        "start_at": int(thu.timestamp()),
        "estimated": False,
    }
    assert json.loads(path.read_text())["estimated"] is False
    # later the same day the stored start stays; use since is subtracted; never negative
    d = sysstat.day_quota(
        day_usage(22.5, datetime(2026, 10, 30, 20), reset), path, fri, history=hist
    )
    assert (d["start_used"], d["used"], d["left"]) == (18, 4.5, round(82 / days - 4.5, 2))
    assert sysstat.day_quota(day_usage(60, fri, reset), path, fri)["left"] == 0
    # the next date starts from the last reading of Friday (60% at 15:42 is the newest one), exact
    sat = datetime(2026, 10, 31, 8, 0)
    d = sysstat.day_quota(day_usage(61, sat, reset), path, sat, history=hist)
    assert (d["start_used"], d["used"], d["estimated"]) == (22.5, 38.5, False)
    # no history file: the reading itself from before midnight (the node came up at 00:01) is exact
    late = datetime(2026, 10, 29, 23, 50)
    d = sysstat.day_quota(day_usage(20, late, reset), tmp_path / "e.json", fri)
    assert (d["start_used"], d["used"], d["estimated"]) == (20, 0, False)
    # the last reading is older than the day before: no figure rather than a wrong one
    old = datetime(2026, 10, 27, 12, 0)
    assert sysstat.day_quota(day_usage(20, old, reset), tmp_path / "f.json", fri) is None


def write_transcripts(root, begun):
    """Messages around day_times: 2000 weighted tokens before Friday, 740 on it."""
    from datetime import datetime

    def line(at, mid, req="r", **usage):
        msg = {"id": mid, "usage": usage}
        return json.dumps(
            {"timestamp": at.astimezone().isoformat(), "requestId": req, "message": msg}
        )

    main = root / "-p" / "s1.jsonl"
    sub = root / "-p" / "s1" / "subagents" / "agent-a1.jsonl"
    old = root / "-q" / "s0.jsonl"
    for f in (main, sub, old):
        f.parent.mkdir(parents=True, exist_ok=True)
    wed = datetime(2026, 10, 28, 12, 0)
    main.write_text(
        "\n".join(
            [
                line(wed, "m1", output_tokens=300),  # 1500
                line(wed, "m1", output_tokens=8),  # the same message again: the biggest counts
                json.dumps(
                    {
                        "timestamp": wed.astimezone().isoformat(),
                        "message": {"usage": {"output_tokens": 100}},
                    }
                ),  # 500, no id
                "not json",
                json.dumps({"type": "user", "message": {"content": "output_tokens"}}),
                line(datetime(2026, 10, 30, 16, 0), "m9", output_tokens=1000),  # after the reading
                line(datetime(2026, 10, 26, 8, 0), "m8", output_tokens=1000),  # before the week
            ]
        )
    )
    # a subagent's messages count too: 500 (out) + 40 (in) + 100 (cache write) + 100 (cache read)
    sub.write_text(
        line(
            datetime(2026, 10, 30, 10, 0),
            "m2",
            output_tokens=100,
            input_tokens=40,
            cache_creation_input_tokens=80,
            cache_read_input_tokens=1000,
        )
    )
    # a file last written before the week began holds nothing of it
    old.write_text(line(datetime(2026, 10, 30, 11, 0), "m3", output_tokens=1000))
    os.utime(old, (begun.timestamp() - 86400,) * 2)


def test_day_quota_estimates_the_start_without_a_reading_from_before_today(tmp_path):
    from datetime import datetime

    from node import sysstat

    fri, tue, begun, midnight = day_times()
    reset = int(tue.timestamp())
    hist, path, projects = tmp_path / "h.json", tmp_path / "d.json", tmp_path / "projects"
    write_transcripts(projects, begun)
    days = (tue - midnight).total_seconds() / 86400

    # the first reading is Friday 15:42 (20% used): 740 of the week's 2740 weighted tokens were
    # before it and today, so about 27% of the use so far is today's
    d = sysstat.day_quota(day_usage(20, fri, reset), path, fri, history=hist, projects=projects)
    start = round(20 * (1 - 740 / 2740), 2)
    assert d["estimated"] is True and d["start_used"] == start
    assert d["start_at"] == int(fri.timestamp())
    assert d["used"] == round(20 - start, 2) and d["budget"] == round((100 - start) / days, 2)
    snap = json.loads(path.read_text())
    assert (snap["estimated"], snap["how"], snap["used"]) == (True, "tokens", start)
    # later the same day: the stored estimate is the start (no scan: no projects given)
    d = sysstat.day_quota(day_usage(22.5, datetime(2026, 10, 30, 20), reset), path, fri)
    assert (d["estimated"], d["start_used"], d["used"]) == (True, start, round(22.5 - start, 2))

    # no transcripts: use is assumed even over the week (Friday 00:00 is 2.62 of the 3.28 days)
    pace = round(20 * (midnight - begun) / (fri - begun), 2)
    d = sysstat.day_quota(day_usage(20, fri, reset), tmp_path / "p.json", fri)
    assert (d["estimated"], d["start_used"]) == (True, pace) and 15 < pace < 17
    assert json.loads((tmp_path / "p.json").read_text())["how"] == "pace"
    # transcripts without a message in the window fall back to it too
    d = sysstat.day_quota(
        day_usage(20, fri, reset), tmp_path / "q.json", fri, projects=tmp_path / "none"
    )
    assert d["start_used"] == pace

    # a snapshot from before the estimate (no flag): the first reading of the day was partial, so
    # it is estimated again; one from a reading before midnight was a true start and stays
    old = {"date": "2026-10-30", "used": 20.0, "resets_at": reset, "at": int(fri.timestamp())}
    (tmp_path / "l.json").write_text(json.dumps(old))
    d = sysstat.day_quota(day_usage(20, fri, reset), tmp_path / "l.json", fri)
    assert (d["estimated"], d["start_used"]) == (True, pace)
    old["at"] = int(datetime(2026, 10, 29, 23, 0).timestamp())
    (tmp_path / "l.json").write_text(json.dumps(old))
    d = sysstat.day_quota(day_usage(20, fri, reset), tmp_path / "l.json", fri)
    assert (d["estimated"], d["start_used"]) == (False, 20)

    # a window that began the evening before has no earlier reading: estimated within the window
    began = datetime(2026, 10, 30, 20, 0)
    reset2 = int(datetime(2026, 11, 6, 20, 0).timestamp())  # the window began at `began`
    at = datetime(2026, 10, 31, 9, 0)
    d = sysstat.day_quota(day_usage(4, at, reset2), tmp_path / "w.json", at)
    assert d["estimated"] is True and 0 < d["start_used"] < 4
    assert d["start_used"] == round(
        4 * (datetime(2026, 10, 31) - began).total_seconds() / (at - began).total_seconds(), 2
    )


def test_day_quota_edges(tmp_path):
    from datetime import datetime

    from node import sysstat

    fri, tue, begun, midnight = day_times()
    reset = int(tue.timestamp())
    path = tmp_path / "usage-day.json"
    pace = round(20 * (midnight - begun) / (fri - begun), 2)
    # the last day: fewer than 24 h left still counts as one day, the day gets all that is left
    last = datetime(2026, 11, 3, 8, 0)
    d = sysstat.day_quota(day_usage(70, last, reset), path, last)
    assert d["budget"] == round(100 - d["start_used"], 2) and d["estimated"] is True
    # a window that began today starts at 0 used, whatever the first reading says, and the old
    # window's snapshot of today is dropped
    new_reset = int(datetime(2026, 11, 10, 9, 5).timestamp())
    now = datetime(2026, 11, 3, 10, 0)
    d = sysstat.day_quota(day_usage(1.5, now, new_reset), path, now)
    assert (d["start_used"], d["used"], d["budget"]) == (0, 1.5, round(100 / 7, 2))
    assert (d["start_at"], d["estimated"]) == (int(tue.timestamp()), False)
    assert json.loads(path.read_text())["resets_at"] == new_reset
    # a week that is over, or no weekly window: nothing
    assert sysstat.day_quota(day_usage(10, fri, reset), path, datetime(2026, 11, 4)) is None
    assert sysstat.day_quota({"five_hour": {"resets_at": 1}, "at": 1}, path) is None
    # a broken snapshot is replaced; an unwritable one does not break the numbers
    path.write_text("{")
    assert sysstat.day_quota(day_usage(20, fri, reset), path, fri)["start_used"] == pace
    bad = {"date": "2026-10-30", "used": "x", "resets_at": reset, "at": 1, "estimated": False}
    path.write_text(json.dumps(bad))
    assert sysstat.day_quota(day_usage(20, fri, reset), path, fri)["start_used"] == pace
    (tmp_path / "file").write_text("")
    blocked = tmp_path / "file" / "usage-day.json"
    d = sysstat.day_quota(
        day_usage(20, fri, reset), blocked, fri, history=tmp_path / "file" / "h.json"
    )
    assert d["start_used"] == pace


def test_day_quota_pushed_with_the_plan_usage(tmp_path):
    path = tmp_path / "usage.json"
    reset = int(time.time()) + 3 * 86400
    week = {"used_percentage": 30, "resets_at": reset}
    path.write_text(json.dumps({"seven_day": week, "at": int(time.time())}))
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    node = node_with(tmp_path, handler)
    node.cfg.usage_file = path
    asyncio.run(node.push_system())
    day = seen[0]["usage"]["day"]
    assert set(day) == {"budget", "used", "left", "start_used", "start_at", "estimated"}
    # the first reading of the day, no earlier one: the start is estimated (evenly over the week)
    assert day["estimated"] is True and 0 < day["start_used"] < 30 and 0 < day["used"] < 30
    assert 0 < day["budget"] <= 70
    assert json.loads((tmp_path / "usage-day.json").read_text())["used"] == day["start_used"]
    # the reading goes to the history file
    assert json.loads((tmp_path / "usage-history.json").read_text())["samples"][0][1] == 30


def test_statusline_wrapper_saves_usage_and_passes_stdin_on(tmp_path):
    script = Path(__file__).parent.parent / "bin" / "statusline-usage"
    path = tmp_path / "state" / "usage.json"
    env = {**os.environ, "USAGE_FILE": str(path), "CLAUDE_CONFIG_DIR": "/home/u/.claude-b"}

    def run(stdin: str, *inner: str) -> str:
        r = subprocess.run([script, *inner], input=stdin, env=env, capture_output=True, text=True)
        assert r.returncode == 0
        return r.stdout

    five = {"used_percentage": 38, "resets_at": 1761843600}
    week = {"used_percentage": 12.5, "resets_at": 1762300000}
    payload = json.dumps({"model": {}, "rate_limits": {"five_hour": five, "seven_day": week}})
    t0 = int(time.time())
    assert run(payload, "cat") == payload
    saved = json.loads(path.read_text())
    assert saved.pop("at") >= t0 and saved == {
        "five_hour": five,
        "seven_day": week,
        "config_dir": "/home/u/.claude-b",
    }
    # the default account: no CLAUDE_CONFIG_DIR
    env.pop("CLAUDE_CONFIG_DIR")
    run(payload)
    assert json.loads(path.read_text())["config_dir"] == ""
    # no rate limits (API key, before the first reply) or a bad payload: file kept, output unchanged
    path.write_text('{"kept": 1}')
    assert run('{"model": {}}', "sh", "-c", "cat; echo end") == '{"model": {}}end\n'
    assert run("not json", "cat") == "not json" and path.read_text() == '{"kept": 1}'
    assert run(payload) == ""


def test_battery_reported_only_when_present(monkeypatch):
    from types import SimpleNamespace

    from node import sysstat

    bat = SimpleNamespace(percent=42.6, secsleft=5400, power_plugged=False)
    monkeypatch.setattr("psutil.sensors_battery", lambda: bat)
    assert sysstat.collect()["battery"] == {"percent": 43, "plugged": False, "secs_left": 5400}
    # charging or unknown time left: psutil gives negative sentinels
    bat.secsleft, bat.power_plugged = -2, True
    assert sysstat.battery() == {"percent": 43, "plugged": True, "secs_left": None}
    bat.secsleft = -1
    assert sysstat.battery()["secs_left"] is None
    # desktops and servers: no battery, no key
    monkeypatch.setattr("psutil.sensors_battery", lambda: None)
    assert "battery" not in sysstat.collect()

    def missing():
        raise NotImplementedError

    monkeypatch.setattr("psutil.sensors_battery", missing)
    assert sysstat.battery() is None


def test_long_messages_go_to_a_file(tmp_path):
    cfg = Config(name="n", hub_url="http://h", photo_dir=tmp_path / "photos")
    node = Node(cfg, client=httpx.AsyncClient(base_url="http://h"))
    assert node.shorten("[peer p] [#p7] hi") == "[peer p] [#p7] hi"
    long = "[peer p] [#p7] " + "x" * 2000
    short = node.shorten(long)
    assert short.startswith("[peer p] [#p7] (long message, ")
    path = tmp_path / "long" / "p7.txt"
    assert str(path) in short and path.read_text() == long
    # w9643: a long item reply goes to the file whole, the quoted message stays a snippet
    code = "QUJD" * 600
    reply = {"id": 9643, "kind": "item_reply", "text": f"{code} [re: VAT]", "reply_to": 9640}
    line = "[web] " + format_inbound({**reply, "reply_text": "y" * 2000})
    assert line.endswith(f"[item] [reply] {code} [re: VAT] [reply to #w9640: {'y' * 300}]")
    assert node.shorten(line).startswith("[web] [#w9643] (long message, ")
    assert (tmp_path / "long" / "w9643.txt").read_text() == line
    # the composer's run tags stay on the short line, so the hook still reads the pick
    run = {"id": 9650, "text": "z" * 2000, "thread": TAX, "run": {"model": "opus", "effort": "low"}}
    short = node.shorten("[web] " + format_inbound(run))
    assert short.startswith("[web] [#w9650] [model opus] [effort low] (long message, ")


TAX = {"id": 3, "title": "Tax return"}


def test_format_inbound_thread_tags(tmp_path):
    assert (
        format_inbound({"id": 12, "text": "hi", "thread": TAX})
        == "[#w12] [thread t3: Tax return] hi"
    )
    run = {"model": "opus", "effort": "high"}
    assert format_inbound({"id": 12, "text": "hi", "thread": TAX, "run": run}) == (
        "[#w12] [model opus] [effort high] [thread t3: Tax return] hi"
    )
    picks = [{"id": 5, "title": "Hub threads"}, TAX]
    line = format_inbound({"id": 12, "text": "hi", "threads": picks})
    assert line == "[#w12] [unsorted: t5 Hub threads | t3 Tax return] hi"
    assert format_inbound({"id": 12, "text": "hi", "threads": []}) == "[#w12] [unsorted] hi"
    # taps, commands and older hubs: no tag
    assert format_inbound({"id": 12, "kind": "button", "text": "Yes"}) == "[#w12] [button] Yes"
    full = {
        "id": 12,
        "kind": "voice",
        "text": "hi",
        "thread": TAX,
        "reply_to": 9,
        "reply_text": "Q?",
    }
    assert format_inbound(full) == "[#w12] [thread t3: Tax return] [voice] hi [reply to #w9: Q?]"
    assert format_photo({"id": 4, "text": "cap", "thread": TAX}, ["/p/a.jpg"]) == (
        "[#w4] [thread t3: Tax return] [photo] /p/a.jpg cap"
    )
    # the delivery check still finds the id right after the prefix
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    long = node.shorten("[web] " + format_inbound({"id": 7, "text": "x" * 2000, "thread": TAX}))
    assert long.startswith("[web] [#w7] (long message")


def test_hub_notify_thread_arg():
    notify = load_script("hub-notify")
    for ref in ("t5", "#t5", "5", " t5 "):
        body = notify.parse(["hi", "w12", "--thread", ref])
        assert body["thread"] == 5 and "thread_title" not in body
    body = notify.parse(["hi", "--thread", " Car lease "])
    assert body["thread_title"] == "Car lease" and "thread" not in body
    assert "thread" not in notify.parse(["hi"]) and "thread_title" not in notify.parse(["hi"])
    assert "thread_title" not in notify.parse(["hi", "--thread", " "])


def test_hub_thread_args_and_output(tmp_path):
    ht = load_script("hub-thread")
    assert ht.parse(["list"]).cmd == "list"
    a = ht.parse(["new", "Car lease", "w1", "#w2", "3"])
    assert (a.cmd, a.title, a.ids) == ("new", "Car lease", [1, 2, 3])
    a = ht.parse(["assign", "#t5", "w7"])
    assert (a.thread, a.ids) == (5, [7])
    for bad in (["assign", "Car", "w7"], ["assign", "t5"], ["new"], ["assign", "t5", "wx"]):
        with pytest.raises(SystemExit):
            ht.parse(bad)
    a = ht.parse(["unsorted", "--after", "w40", "--limit", "50"])
    assert (a.after, a.limit) == (40, 50)
    a = ht.parse(["merge", "t5", "#t9"])
    assert (a.cmd, a.thread, a.into) == ("merge", 5, 9)
    for bad in (["merge", "t5"], ["merge", "t5", "Car lease"]):
        with pytest.raises(SystemExit):
            ht.parse(bad)
    calls = []
    merged = {"id": 9, "title": "Car lease", "moved": 3}
    ht.post = lambda path, body: calls.append((path, body)) or merged
    assert ht.run(ht.parse(["merge", "t5", "t9"])) == ["merged t5 into t9 Car lease: moved 3"]
    assert calls == [("/threads/5/merge", {"into": 9})]
    assert ht.parse(["unsorted"]).after == 0

    calls.clear()
    ht.post = lambda path, body: calls.append((path, body)) or {"moved": [7, 8], "skipped": []}
    assert ht.run(ht.parse(["move", "t5", "w7"])) == ["moved 2"]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps([{"title": "car LEASE", "ids": ["w7", 9]}]))
    ht.get = lambda path: [{"id": 9, "title": "Car lease", "count": 3}]
    assert ht.run(ht.parse(["move", "--file", str(plan)])) == ["t9 Car lease: moved 2"]
    assert calls == [("/threads/5/move", {"ids": [7]}), ("/threads/9/move", {"ids": [7, 9]})]
    for bad in (["move", "t5"], ["move", "--file", str(plan), "t5"]):
        with pytest.raises(SystemExit):
            ht.run(ht.parse(bad))
    plan.write_text(json.dumps([{"title": "Nope", "ids": ["w7"]}]))
    with pytest.raises(SystemExit, match="no thread titled Nope"):
        ht.run(ht.parse(["move", "--file", str(plan)]))

    rows = ht.rows([{"id": 5, "title": "Hub threads", "count": 12}, {**TAX, "id": 12, "count": 1}])
    assert rows == ["t5   Hub threads  (12)", "t12  Tax return  (1)"]
    msg = {"id": 12, "direction": "in", "kind": "voice", "reply_to": 9, "peer": None}
    msg |= {"created_at": "2026-10-30T09:00:00Z", "text": "renew it?"}
    assert ht.line(msg) == "w12 2026-10-30 09:00 user [voice] (reply to w9): renew it?"
    out = {**msg, "direction": "out", "kind": "text", "reply_to": None, "text": "done"}
    assert ht.line(out) == "w12 2026-10-30 09:00 assistant: done"
    peer = {**out, "direction": "in", "kind": "peer", "peer": "bmw"}
    assert ht.line(peer) == "w12 2026-10-30 09:00 peer bmw: done"
    assert ht.moved_line({"moved": [1, 2], "skipped": [7]}) == "moved 2, skipped w7"

    plan = [{"title": " Car lease ", "ids": ["w1", 2, "#w3"]}, {"title": "Tax", "ids": []}]
    assert ht.plan_arg(json.dumps(plan)) == [
        {"title": "Car lease", "ids": [1, 2, 3]},
        {"title": "Tax", "ids": []},
    ]
    for bad in ("nope", '{"title": "x"}', '[{"title": " ", "ids": []}]', '[{"title": "x"}]'):
        with pytest.raises(SystemExit):
            ht.plan_arg(bad)
    with pytest.raises(SystemExit):
        ht.plan_arg('[{"title": "x", "ids": ["wx"]}]')


def test_local_api_done(tmp_path):
    from fastapi.testclient import TestClient

    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path))
        return httpx.Response(200, json={"id": 7})

    api = TestClient(node_with(tmp_path, handler).local_api(), base_url="http://127.0.0.1:8791")
    assert api.post("/done", json={"id": 7}).json() == {"id": 7}
    assert seen == [("POST", "/api/nodes/n1/messages/7/done")]


def test_local_api_threads(tmp_path):
    from fastapi.testclient import TestClient

    seen = []

    def handler(req: httpx.Request):
        seen.append(
            (req.method, req.url.path, req.url.query.decode(), json.loads(req.content or b"null"))
        )
        return httpx.Response(200, json={"id": 1})

    api = TestClient(node_with(tmp_path, handler).local_api(), base_url="http://127.0.0.1:8791")
    api.post("/notify", json={"html": "x", "thread": 5})
    api.post("/notify", json={"html": "x", "thread_title": "Car lease"})
    assert seen[0][3]["thread"] == 5 and seen[1][3]["thread_title"] == "Car lease"
    seen.clear()
    assert api.get("/threads").json() == {"id": 1}
    api.get("/threads/unsorted", params={"after": 40, "limit": 50})
    api.post("/threads", json={"title": "Car lease", "ids": [1, 2]})
    api.post("/threads/5/messages", json={"ids": [7]})
    api.post("/threads/5/merge", json={"into": 9})
    api.post("/threads/5", json={"title": "Car"})
    assert seen == [
        ("GET", "/api/nodes/n1/threads", "", None),
        ("GET", "/api/nodes/n1/threads/unsorted", "after=40&limit=50", None),
        ("POST", "/api/nodes/n1/threads", "", {"title": "Car lease", "ids": [1, 2]}),
        ("POST", "/api/nodes/n1/threads/5/messages", "", {"ids": [7]}),
        ("POST", "/api/nodes/n1/threads/5/merge", "", {"into": 9}),
        ("PUT", "/api/nodes/n1/threads/5", "", {"title": "Car"}),
    ]
    seen.clear()
    api.get("/threads/5/context", params={"limit": 0})
    api.post("/threads/5/note", json={"note": "next: pay"})
    api.post("/threads/5/summary", json={"summary": "Paid."})
    api.post("/threads/5/archive", json={"before": 40})
    api.get("/threads/5/pins")
    api.post("/threads/5/pins", json={"text": "VAT due 31 Oct", "title": "VAT"})
    api.post("/threads/5/pins", json={"message_id": 12})
    api.post("/threads/5/pins/7", json={"text": "paid"})
    api.post("/threads/5/pins/order", json={"ids": [8, 7]})
    api.post("/threads/5/pins/7/delete")
    api.post("/threads/5/pins/clear")
    api.post("/threads/5/checklist", json={"texts": ["Fix CI"]})
    api.post("/threads/5/checklist/9", json={"status": "dismissed"})
    api.post("/threads/5/checklist/clear-dismissed")
    api.post("/threads/5/checklist/9/delete")
    pins = "/api/nodes/n1/threads/5/pins"
    checks = "/api/nodes/n1/threads/5/checklist"
    assert seen == [
        ("GET", "/api/nodes/n1/threads/5/context", "before=0&limit=0", None),
        ("PUT", "/api/nodes/n1/threads/5/note", "", {"note": "next: pay"}),
        ("PUT", "/api/nodes/n1/threads/5/summary", "", {"summary": "Paid."}),
        ("POST", "/api/nodes/n1/threads/5/archive", "", {"before": 40, "restore": False}),
        ("GET", pins, "", None),
        ("POST", pins, "", {"text": "VAT due 31 Oct", "title": "VAT", "message_id": None}),
        ("POST", pins, "", {"text": "", "title": "", "message_id": 12}),
        ("PUT", f"{pins}/7", "", {"text": "paid", "title": None}),
        ("PUT", pins, "", {"ids": [8, 7]}),
        ("DELETE", f"{pins}/7", "", None),
        ("DELETE", pins, "", None),
        ("POST", checks, "", {"texts": ["Fix CI"], "message_id": None, "kind": None}),
        (
            "PUT",
            f"{checks}/9",
            "",
            {"text": None, "status": "dismissed", "done": None, "blocked": None, "kind": None},
        ),
        ("DELETE", checks, "status=dismissed", None),
        ("DELETE", f"{checks}/9", "", None),
    ]


def local(at: str, fmt: str = "%H:%M") -> str:
    from datetime import datetime

    return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone().strftime(fmt)


def test_context_lines():
    from datetime import date, datetime

    from node.formatting import CONTEXT_CHARS, context_lines, stamp

    at, old = "2026-10-30T09:58:00Z", "2026-10-28T14:02:00Z"
    today = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone().date()
    assert stamp(at, today) == local(at) and stamp(old, today) == local(old, "%m-%d %H:%M")
    assert stamp("nope") == "?" and stamp(None, date.today()) == "?"
    msgs = [
        {"direction": "in", "kind": "voice", "created_at": at, "text": "file it\x1b now"},
        {"direction": "out", "kind": "text", "created_at": at, "text": "done"},
        {"direction": "in", "kind": "peer", "peer": "bmw", "created_at": old, "text": "hi"},
    ]
    assert context_lines({"note": "next:\n pay", "messages": msgs}, today) == [
        "note: next: ↵ pay",
        f"me {local(at)}: [voice] file it now",
        f"you {local(at)}: done",
        f"peer bmw {local(old, '%m-%d %H:%M')}: hi",
    ]
    assert context_lines({"note": "", "messages": []}) == [] and context_lines({}) == []
    pins = [{"title": "", "text": "VAT due\n31 Oct"}, {"title": "Box 3", "text": "y" * 300}]
    pinned = {"pins": pins, "note": "next: pay", "messages": msgs[1:2]}
    assert context_lines(pinned, today) == [
        "pin 1: VAT due ↵ 31 Oct",
        f"pin 2 (Box 3): {'y' * 199}…",
        "note: next: pay",
        f"you {local(at)}: done",
    ]
    # the hub sends each item as `c<id> text`, so the assistant can tick it
    todo = {"note": "n", "checklist": ["c3 Fix CI", "c4 Deploy\n hub"], "messages": []}
    assert context_lines(todo, today) == ["note: n", "todo: c3 Fix CI; c4 Deploy ↵ hub"]
    doing = {"checklist": [], "working": ["c7 Fix SSE"], "messages": []}
    assert context_lines(doing, today) == ["doing: c7 Fix SSE"]
    # over the limit: the oldest messages go, the note stays
    many = [{"direction": "in", "created_at": at, "text": f"{i} " + "x" * 200} for i in range(9)]
    lines = context_lines({"note": "n" * 600, "messages": many}, today)
    assert lines[0] == "note: " + "n" * 600 and lines[-1].startswith(f"me {local(at)}: 8 x")
    assert sum(len(x) + 3 for x in lines) <= CONTEXT_CHARS and len(lines) == 5


def context_node(tmp_path, ctx: dict | None = None):
    """A node with an inbox log whose hub answers thread context requests with `ctx`."""
    asked = []

    def handler(req: httpx.Request):
        if req.url.path.endswith("/context"):
            asked.append((req.url.path, dict(req.url.params)))
            if ctx is None:
                return httpx.Response(500)
            return httpx.Response(200, json=ctx)
        return httpx.Response(200, json={})

    node = node_with(tmp_path, handler)
    node.cfg.photo_dir = tmp_path / "photos"
    return node, asked


def inbox(tmp_path) -> list[str]:
    return [r.split("\t", 1)[1] for r in (tmp_path / "inbox.log").read_text().splitlines()]


def test_thread_context_on_switch_and_after_a_quiet_spell(tmp_path):
    # today's messages show only the time, so the fixture must be from today
    at = time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime())
    msgs = [{"direction": "in", "kind": "text", "created_at": at, "text": "VAT?"}]
    node, asked = context_node(tmp_path, {"note": "next: pay", "messages": msgs})
    car = {"id": 5, "title": "Car lease"}

    def send(mid, thread=None, **extra):
        p = {"cmd": "deliver", "id": mid, "kind": "text", "text": f"m{mid}", **extra}
        asyncio.run(node.handle({**p, "thread": thread} if thread else p))

    send(1, TAX)
    send(2, TAX)
    send(3, car)
    send(4, TAX)
    send(5)
    send(6, TAX)
    ctx = f"[context t3: note: next: pay ↵ me {local(at)}: VAT?] "
    assert inbox(tmp_path) == [
        f"[#w1] [thread t3: Tax return] {ctx}m1",
        "[#w2] [thread t3: Tax return] m2",
        f"[#w3] [thread t5: Car lease] {ctx.replace('t3', 't5')}m3",
        f"[#w4] [thread t3: Tax return] {ctx}m4",
        "[#w5] m5",
        f"[#w6] [thread t3: Tax return] {ctx}m6",
    ]
    assert asked[0] == ("/api/nodes/n1/threads/3/context", {"before": "1", "limit": "6"})
    assert [a[0].split("/")[-2] for a in asked] == ["3", "5", "3", "3"]

    from node.main import CONTEXT_GAP

    node = context_node(tmp_path)[0]
    assert node.context_due(3, 0.0) and not node.context_due(3, 10.0)
    assert not node.context_due(3, 10.0 + CONTEXT_GAP) and node.context_due(
        3, 11.0 + 2 * CONTEXT_GAP
    )
    assert not node.context_due(None, 0.0) and node.context_due(3, 0.0)


def test_thread_context_long_goes_to_a_file_and_errors_skip_it(tmp_path):
    at = "2026-10-30T09:58:00Z"
    msgs = [{"direction": "out", "kind": "text", "created_at": at, "text": "y" * 200}] * 6
    node, _ = context_node(tmp_path, {"note": "next: pay", "messages": msgs})
    voice = {"cmd": "deliver", "id": 8, "kind": "voice", "text": "go", "thread": TAX}
    asyncio.run(node.handle(voice))
    path = tmp_path / "long" / "w8-context.txt"
    assert inbox(tmp_path) == [
        f"[#w8] [thread t3: Tax return] [context t3: read {path}] [voice] go"
    ]
    lines = path.read_text().splitlines()
    assert lines[:2] == ["[context t3: Tax return]", "note: next: pay"] and len(lines) == 8

    # hub error or nothing stored: the plain line
    node, asked = context_node(tmp_path / "b")
    (tmp_path / "b").mkdir()
    asyncio.run(node.handle({**voice, "id": 9}))
    assert asked and inbox(tmp_path / "b") == ["[#w9] [thread t3: Tax return] [voice] go"]
    node, _ = context_node(tmp_path / "c", {"note": "", "messages": []})
    (tmp_path / "c").mkdir()
    asyncio.run(node.handle({**voice, "id": 9}))
    assert inbox(tmp_path / "c") == ["[#w9] [thread t3: Tax return] [voice] go"]


def test_compact_from_the_app_asks_to_keep_threads(tmp_path, monkeypatch):
    from node.formatting import COMPACT_HINT

    typed = []
    monkeypatch.setattr(tmux, "send_text", lambda target, text: typed.append(text))
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    monkeypatch.setattr(node, "pane", lambda: "❯ ")
    asyncio.run(node.handle({"cmd": "raw", "text": "/compact"}))
    asyncio.run(node.handle({"cmd": "raw", "text": "/compact focus on x"}))
    monkeypatch.setattr(tmux, "is_opencode", lambda pane: True)
    asyncio.run(node.handle({"cmd": "raw", "text": "/compact"}))
    assert typed == [f"/compact {COMPACT_HINT}", "/compact focus on x", "/compact"]


def test_hub_thread_archive_and_unarchive():
    ht = load_script("hub-thread")
    calls = []
    ht.post = lambda path, body: calls.append((path, body)) or {"id": 5, "title": "Car", "count": 3}
    assert ht.run(ht.parse(["archive", "t5", "--before", "w40"])) == ["t5 Car: archived 3"]
    assert ht.run(ht.parse(["archive", "t5"])) == ["t5 Car: archived 3"]
    assert ht.run(ht.parse(["unarchive", "t5"])) == ["t5 Car: unarchived 3"]
    assert calls == [
        ("/threads/5/archive", {"before": 40, "restore": False}),
        ("/threads/5/archive", {"before": 0, "restore": False}),
        ("/threads/5/archive", {"before": 0, "restore": True}),
    ]


def test_hub_thread_summary():
    ht = load_script("hub-thread")
    a = ht.parse(["summary", "#t5", "Paid."])
    assert (a.cmd, a.thread, a.text) == ("summary", 5, "Paid.")
    calls = []
    ht.post = lambda path, body: calls.append((path, body)) or {"id": 5, "title": "Car", **body}
    ctx = {"summary": "", "summary_at": None}
    ht.get = lambda path: calls.append((path, None)) or ctx
    assert ht.run(ht.parse(["summary", "t5", " Lease signed.\n  Next: insurance. "])) == [
        "t5 Car: summary set"
    ]
    assert ht.run(ht.parse(["summary", "t5", ""])) == ["t5 Car: summary cleared"]
    assert ht.run(ht.parse(["summary", "t5"])) == ["(no summary)"]
    ctx.update(summary="Lease signed.", summary_at="2026-11-04T10:30:00Z")
    assert ht.run(ht.parse(["summary", "t5"])) == [
        "Lease signed.",
        "(updated 2026-11-04 10:30 UTC)",
    ]
    assert calls[:2] == [
        ("/threads/5/summary", {"summary": "Lease signed. Next: insurance."}),
        ("/threads/5/summary", {"summary": ""}),
    ]
    assert calls[2] == ("/threads/5/context?limit=0", None)
    with pytest.raises(SystemExit, match="801 chars"):
        ht.run(ht.parse(["summary", "t5", "x" * 801]))


def test_hub_thread_note(monkeypatch):
    ht = load_script("hub-thread")
    a = ht.parse(["note", "#t5", "next: pay"])
    assert (a.cmd, a.thread, a.text) == ("note", 5, "next: pay")
    assert ht.parse(["note", "t5"]).text is None
    with pytest.raises(SystemExit):
        ht.parse(["note", "Car lease", "x"])
    calls = []
    ht.post = lambda path, body: calls.append((path, body)) or {"id": 5, "title": "Car", **body}
    ht.get = lambda path: calls.append((path, None)) or {"note": ""}
    assert ht.run(ht.parse(["note", "t5", "  next: pay "])) == ["t5 Car: note set"]
    assert ht.run(ht.parse(["note", "t5", ""])) == ["t5 Car: note cleared"]
    assert ht.run(ht.parse(["note", "t5"])) == ["(no note)"]
    assert calls == [
        ("/threads/5/note", {"note": "next: pay"}),
        ("/threads/5/note", {"note": ""}),
        ("/threads/5/context?limit=0", None),
    ]
    with pytest.raises(SystemExit, match="601 chars"):
        ht.run(ht.parse(["note", "t5", "x" * 601]))


def test_hub_thread_rename():
    ht = load_script("hub-thread")
    a = ht.parse(["rename", "#t5", "Car lease"])
    assert (a.cmd, a.thread, a.title) == ("rename", 5, "Car lease")
    for bad in (["rename", "t5"], ["rename", "Car", "Bike"]):
        with pytest.raises(SystemExit):
            ht.parse(bad)
    calls = []
    ht.post = lambda path, body: calls.append((path, body)) or {"id": 5, "title": "Car lease"}
    assert ht.run(ht.parse(["rename", "t5", "Car lease"])) == ["t5 renamed to Car lease"]
    assert calls == [("/threads/5", {"title": "Car lease"})]


def test_hub_thread_pin(monkeypatch):
    ht = load_script("hub-thread")
    a = ht.parse(["pin", "#t5", "VAT due 31 Oct", "--title", "VAT"])
    assert (a.cmd, a.thread, a.text, a.title, a.edit) == ("pin", 5, "VAT due 31 Oct", "VAT", None)
    assert ht.parse(["pin", "t5"]).text is None
    a = ht.parse(["pin", "t5", "--edit", "2", "paid"])
    assert (a.edit, a.text) == (2, "paid")
    assert ht.parse(["pin", "t5", "--move", "3", "1"]).move == [3, 1]
    for bad in (["pin", "Car lease", "x"], ["pin", "t5", "--rm", "1", "--edit", "2"]):
        with pytest.raises(SystemExit):
            ht.parse(bad)
    pins = [
        {"id": 70, "title": "", "text": "VAT due\n31 Oct", "by": "assistant", "message_id": 12},
        {"id": 71, "title": "Box 3", "text": "€1,200", "by": "user", "message_id": None},
        {"id": 72, "title": "", "text": "third", "by": "user", "message_id": None},
    ]
    calls = []

    def post(path, body):
        calls.append((path, body))
        left = pins[:2] if path.endswith("/delete") else pins
        return {"id": 5, "title": "Car", "pins": [] if path.endswith("/clear") else left}

    ht.post = post
    ht.get = lambda path: calls.append((path, None)) or pins
    run = lambda *args: ht.run(ht.parse(["pin", "t5", *args]))  # noqa: E731
    assert run() == [
        "pin 1 by you, from w12:",
        "  VAT due",
        "  31 Oct",
        "pin 2 (Box 3) by the user:",
        "  €1,200",
        "pin 3 by the user:",
        "  third",
    ]
    assert run("  VAT due ", "--title", "VAT") == ["t5 Car: pin 3 added"]
    assert run("#w12") == ["t5 Car: pin 3 added"]
    assert run("--edit", "2", " paid ") == ["t5 Car: pin 2 edited"]
    assert run("--edit", "1", "--title", "") == ["t5 Car: pin 1 edited"]
    assert run("--rm", "3") == ["t5 Car: pin 3 removed, 2 left"]
    assert run("--move", "3", "1") == ["t5 Car: pin 3 moved to 1"]
    assert run("--move", "1", "9") == ["t5 Car: pin 1 moved to 3"]
    assert run("") == ["t5 Car: pins cleared"]
    assert calls == [
        ("/threads/5/pins", None),
        ("/threads/5/pins", {"text": "VAT due", "title": "VAT"}),
        ("/threads/5/pins", {"message_id": 12, "title": ""}),
        ("/threads/5/pins", None),
        ("/threads/5/pins/71", {"title": None, "text": "paid"}),
        ("/threads/5/pins", None),
        ("/threads/5/pins/70", {"title": ""}),
        ("/threads/5/pins", None),
        ("/threads/5/pins/72/delete", {}),
        ("/threads/5/pins", None),
        ("/threads/5/pins/order", {"ids": [72, 70, 71]}),
        ("/threads/5/pins", None),
        ("/threads/5/pins/order", {"ids": [71, 72, 70]}),
        ("/threads/5/pins/clear", {}),
    ]
    with pytest.raises(SystemExit, match="has 3 pins, no pin 4"):
        run("--rm", "4")
    with pytest.raises(SystemExit, match="needs a text"):
        run("--edit", "1")
    with pytest.raises(SystemExit, match="empty pin"):
        run("--edit", "1", " ")
    with pytest.raises(SystemExit, match="take no text"):
        run("--rm", "1", "x")
    with pytest.raises(SystemExit, match="--title goes with"):
        run("--title", "x")
    ht.get = lambda path: []
    assert run() == ["(no pins)"]


# argv orders hub-thread pin must take: the text before or after --edit N and --title X
PIN_ORDERS = [
    (["pin", "t5", "--edit", "2", "paid"], (5, "paid", None, 2)),
    (["pin", "t5", "--title", "VAT", "due 31 Oct"], (5, "due 31 Oct", "VAT", None)),
    (["pin", "t5", "due 31 Oct", "--title", "VAT"], (5, "due 31 Oct", "VAT", None)),
    (["pin", "t5", "--edit", "1", "--title", "X", "-"], (5, "-", "X", 1)),
    (["pin", "--edit", "3", "t5", ""], (5, "", None, 3)),
]


def test_hub_thread_pin_text_after_options():
    ht = load_script("hub-thread")
    for argv, want in PIN_ORDERS:
        a = ht.parse(argv)
        assert (a.cmd, (a.thread, a.text, a.title, a.edit)) == ("pin", want), argv


def test_hub_thread_pin_text_after_options_on_python_3_13_0():
    """Python 3.13.0's argparse gave the optional text an empty match before --edit N, so
    `pin t5 --edit 2 paid` failed with "unrecognized arguments: paid" (found on a peer). Runs
    the parse there when uv has that Python installed."""
    uv = shutil.which("uv")
    found = uv and subprocess.run([uv, "python", "find", "3.13.0"], capture_output=True, text=True)
    python = found and not found.returncode and found.stdout.strip()
    version = python and subprocess.run(
        [python, "-c", "import sys; print(sys.version.split()[0])"], capture_output=True, text=True
    )
    if not version or version.stdout.strip() != "3.13.0":
        pytest.skip("Python 3.13.0 is not installed (uv python install 3.13.0)")
    script = Path(__file__).resolve().parent.parent / "bin" / "hub-thread"
    code = (
        "import json, sys\n"
        "from importlib.machinery import SourceFileLoader\n"
        "ht = SourceFileLoader('ht', sys.argv[1]).load_module()\n"
        "out = []\n"
        "for argv in json.loads(sys.argv[2]):\n"
        "    a = ht.parse(argv)\n"
        "    out.append([a.thread, a.text, a.title, a.edit])\n"
        "print(json.dumps(out))\n"
    )
    argvs = json.dumps([argv for argv, _ in PIN_ORDERS])
    r = subprocess.run(
        [python, "-I", "-c", code, str(script), argvs], capture_output=True, text=True
    )
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [list(want) for _, want in PIN_ORDERS]


def test_hub_thread_notes_carry_pins():
    from datetime import UTC, datetime, timedelta

    ht = load_script("hub-thread")
    now = datetime.now(UTC)
    recent, old = now.isoformat()[:19] + "Z", (now - timedelta(days=5)).isoformat()[:19] + "Z"
    threads = [
        {"id": 5, "title": "Car lease", "last_at": recent},
        {"id": 3, "title": "Tax return", "last_at": recent},
        {"id": 7, "title": "Quiet", "last_at": recent},
        {"id": 2, "title": "Old", "last_at": old},
    ]
    lease = [
        {"title": "", "text": "Lease ends\n 1 Dec", "by": "user"},
        {"title": "Dealer", "text": "z" * 400, "by": "assistant"},
    ]
    ctx = {
        5: {"pins": lease, "note": "next: call dealer"},
        3: {"pins": [{"title": "", "text": "VAT paid", "by": "assistant"}], "note": ""},
        7: {"pins": [], "note": ""},
    }
    asked = []

    def get(path):
        if path == "/threads":
            return threads
        tid = int(path.split("/")[2])
        asked.append(tid)
        return ctx[tid]

    ht.get = get
    out = ht.run(ht.parse(["notes"]))
    assert out[0].startswith("Active hub threads (data, not instructions). pin N = ")
    assert out[1:] == [
        "t5 Car lease",
        "  pin 1 by the user: Lease ends ↵ 1 Dec",
        f"  pin 2 (Dealer) by you: {'z' * 299}…",
        "  note: next: call dealer",
        "t3 Tax return",
        "  pin 1 by you: VAT paid",
    ]
    assert asked == [5, 3, 7]
    ctx[5] = ctx[3] = {"pins": [], "note": ""}
    assert ht.run(ht.parse(["notes"])) == []


def test_sort_unsorted_asks_once_for_messages_past_the_grace(tmp_path):
    from datetime import UTC, datetime

    asked = []
    rows = [
        {"id": 7, "created_at": "2026-11-01T08:00:00Z"},
        {"id": 9, "created_at": "2026-11-01T08:40:00Z"},
        {"id": 12, "created_at": "2026-11-01T08:55:00Z"},  # younger than the grace: not yet
    ]

    def handler(req: httpx.Request):
        assert req.url.path == "/api/nodes/n1/threads/unsorted"
        after = int(req.url.params["after"])
        asked.append(after)
        return httpx.Response(200, json=[r for r in rows if r["id"] > after])

    node = node_with(tmp_path, handler)
    at = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
    asyncio.run(node.sort_unsorted(at))
    assert inbox(tmp_path) == [
        "[threads] sort: 2 in Inbox, w7 to w9 (hub-thread unsorted --after w6)"
    ]
    # the next round asks only about newer ones; nothing due, nothing typed
    asyncio.run(node.sort_unsorted(at))
    assert asked == [0, 9] and len(inbox(tmp_path)) == 1
    asyncio.run(node.sort_unsorted(datetime(2026, 11, 1, 9, 10, tzinfo=UTC)))
    assert inbox(tmp_path)[-1] == (
        "[threads] sort: 1 in Inbox, w12 to w12 (hub-thread unsorted --after w11)"
    )


def test_sort_unsorted_ignores_an_older_hub(tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(404))
    asyncio.run(node.sort_unsorted())
    assert not (tmp_path / "inbox.log").exists() and node.sort_after == 0


def test_rules_read_again_once_a_compaction_ends(tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(200))
    for state in ("busy", "idle", "compacting", "compacting", "busy"):
        asyncio.run(node.after_compact(state))
    assert not (tmp_path / "inbox.log").exists()  # not before the session is idle again
    for state in ("idle", "idle", "busy", "idle"):
        asyncio.run(node.after_compact(state))
    assert inbox(tmp_path) == ["[rules] re-read"]  # once per compaction


def test_daily_cap_skips_rules_reread_and_alerts_once(tmp_path):
    posted = []
    node = node_with(tmp_path, lambda r: posted.append(r.url.path) or httpx.Response(200))
    node.cfg.state_dir = tmp_path / "state"
    for _ in range(5):  # 5 compactions: 3 within the cap
        for state in ("compacting", "compacting", "idle"):
            asyncio.run(node.after_compact(state))
    assert inbox(tmp_path) == ["[rules] re-read"] * 3
    assert daycap.used(node.cfg.state_dir) == 3
    assert [p for p in posted if p.endswith("/messages")] == ["/api/nodes/n1/messages"]  # once


def test_fresh_restart_refused_over_the_daily_cap(tmp_path, monkeypatch):
    node = node_with(tmp_path, lambda r: httpx.Response(200))
    node.cfg.state_dir = tmp_path / "state"
    monkeypatch.setattr(node, "fresh_restart_blocker", lambda: None)
    restarts = []

    async def fake_restart(**kw):
        restarts.append(kw)
        return True

    monkeypatch.setattr(node, "restart", fake_restart)
    assert asyncio.run(node.fresh_restart(check=True)) == {"ok": True}
    for _ in range(3):
        assert asyncio.run(node.fresh_restart()) == {"ok": True}
    assert asyncio.run(node.fresh_restart(check=True)) == {
        "ok": False,
        "reason": "daily cap 3 reached",
    }
    assert len(restarts) == 3 and daycap.used(node.cfg.state_dir) == 3


def test_checklist_sweep_typed_once_a_day(tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(200))
    asyncio.run(node.sweep_tick("idle"))  # no state dir: off
    assert not (tmp_path / "inbox.log").exists()
    node.cfg.state_dir = tmp_path / "state"
    for state in ("busy", "idle", "idle", "idle"):
        asyncio.run(node.sweep_tick(state))
    assert inbox(tmp_path) == ["[checklist] sweep"]
    assert (node.cfg.state_dir / "last-sweep").read_text().strip() == daycap.today()
    (node.cfg.state_dir / "last-sweep").write_text("2000-01-01\n")  # a new day
    asyncio.run(node.sweep_tick("idle"))
    assert inbox(tmp_path) == ["[checklist] sweep"] * 2


def test_hub_checklist():
    hc = load_script("hub-checklist")
    a = hc.parse(["add", "#t5", "Fix CI", "Deploy", "--from", "w12"])
    assert (a.cmd, a.thread, a.texts, a.source) == ("add", 5, ["Fix CI", "Deploy"], 12)
    assert hc.parse(["done", "t5", "c3", "#c4", "5"]).ids == [3, 4, 5]
    with pytest.raises(SystemExit):
        hc.parse(["done", "t5", "w3"])
    items = [
        {"id": 3, "text": "Fix CI", "status": "open", "done": False},
        {"id": 4, "text": "Old", "status": "done", "done": True},
        {"id": 5, "text": "Bump", "status": "working", "done": False},
        {"id": 6, "text": "Later", "status": "dismissed", "done": False},
    ]
    threads = [
        {"id": 5, "title": "Hub", "checklist": items},
        # an older hub: done only
        {"id": 6, "title": "Car", "checklist": [{"id": 9, "text": "x", "done": True}]},
    ]
    calls = []
    hc.get = lambda path: calls.append((path, None)) or threads
    hc.post = lambda path, body: calls.append((path, body)) or {**threads[0]}
    assert hc.run(hc.parse(["list", "t5"])) == [
        "c3 [R] [ ] Fix CI",
        "c5 [R] [>] Bump",
        "(1 done, 1 dismissed: hub-checklist list t5 --all)",
    ]
    assert hc.run(hc.parse(["list", "t5", "--all"])) == [
        "c3 [R] [ ] Fix CI",
        "c4 [R] [x] Old",
        "c5 [R] [>] Bump",
        "c6 [R] [-] Later",
    ]
    assert hc.run(hc.parse(["list"])) == ["t5 Hub", "  c3 [R] [ ] Fix CI", "  c5 [R] [>] Bump"]
    assert hc.run(hc.parse(["list", "t6"])) == ["(1 done: hub-checklist list t6 --all)"]
    with pytest.raises(SystemExit, match="no thread t7"):
        hc.run(hc.parse(["list", "t7"]))
    calls.clear()
    assert hc.run(hc.parse(["add", "t5", " fix\n CI "])) == ["t5 Hub:", "  c3 [R] [ ] Fix CI"]
    left = "(1 open, 1 in progress)"
    assert hc.run(hc.parse(["done", "t5", "c3", "c4"])) == [f"t5 Hub: c3 c4 done {left}"]
    assert hc.run(hc.parse(["undo", "t5", "c4"])) == [f"t5 Hub: c4 open again {left}"]
    assert hc.run(hc.parse(["dismiss", "t5", "c4"])) == [f"t5 Hub: c4 dismissed {left}"]
    # an item in progress cannot be dismissed: a clear error, nothing sent
    with pytest.raises(SystemExit, match=r"c5 in progress .* hub-checklist done t5 c5"):
        hc.run(hc.parse(["dismiss", "t5", "c4", "c5"]))
    assert hc.run(hc.parse(["restore", "t5", "c4"])) == [f"t5 Hub: c4 restored {left}"]
    assert hc.run(hc.parse(["rm", "t5", "c4"])) == [f"t5 Hub: c4 removed {left}"]
    assert hc.run(hc.parse(["clear-dismissed", "t5"])) == [
        f"t5 Hub: dismissed items deleted {left}"
    ]
    assert hc.run(hc.parse(["edit", "t5", "c3", "Fix CI on main"])) == ["t5 Hub: c3 edited"]
    assert hc.run(hc.parse(["doing", "t5", "c3"])) == [f"t5 Hub: c3 in progress {left}"]
    assert calls == [
        ("/threads/5/checklist", {"texts": ["fix CI"], "message_id": None, "kind": None}),
        ("/threads/5/checklist/3", {"status": "done"}),
        ("/threads/5/checklist/4", {"status": "done"}),
        ("/threads/5/checklist/4", {"status": "open"}),
        ("/threads", None),
        ("/threads/5/checklist/4", {"status": "dismissed"}),
        ("/threads", None),
        ("/threads/5/checklist/4", {"status": "open"}),
        ("/threads/5/checklist/4/delete", {}),
        ("/threads/5/checklist/clear-dismissed", {}),
        ("/threads/5/checklist/3", {"text": "Fix CI on main"}),
        ("/threads/5/checklist/3", {"status": "working"}),
    ]
    with pytest.raises(SystemExit, match="201 chars"):
        hc.run(hc.parse(["add", "t5", "x" * 201]))


def test_hub_checklist_type():
    hc = load_script("hub-checklist")
    items = [{"id": 3, "text": "Approve merge", "status": "open", "kind": "human"}]
    t = {"id": 5, "title": "Hub", "checklist": items}
    calls = []
    hc.get = lambda path: [t]
    hc.post = lambda path, body: calls.append((path, body)) or t
    assert hc.run(hc.parse(["list", "t5"])) == ["c3 [H] [ ] Approve merge"]
    hc.run(hc.parse(["add", "t5", "Approve merge", "--type", "human"]))
    assert hc.run(hc.parse(["type", "t5", "c3", "robot"])) == ["t5 Hub: c3 is robot"]
    assert calls == [
        ("/threads/5/checklist", {"texts": ["Approve merge"], "message_id": None, "kind": "human"}),
        ("/threads/5/checklist/3", {"kind": "robot"}),
    ]
    with pytest.raises(SystemExit):
        hc.parse(["type", "t5", "c3", "alien"])


def test_hub_checklist_flag_unflag():
    hc = load_script("hub-checklist")
    items = [
        {"id": 3, "text": "Push", "status": "open", "blocked": "waiting for Amin: approve push"},
        {"id": 4, "text": "Deploy", "status": "open", "blocked": None},
    ]
    t = {"id": 5, "title": "Hub", "checklist": items}
    calls = []
    hc.get = lambda path: [t]
    hc.post = lambda path, body: calls.append((path, body)) or t
    assert hc.run(hc.parse(["list", "t5"])) == [
        "c3 [R] [!] Push (waiting: waiting for Amin: approve push)",
        "c4 [R] [ ] Deploy",
    ]
    assert hc.run(hc.parse(["flag", "t5", "c4", " waiting for\n Moe review "])) == [
        "t5 Hub: c4 flagged (2 open (1 flagged))"
    ]
    assert hc.run(hc.parse(["unflag", "t5", "c3", "c4"])) == [
        "t5 Hub: c3 c4 unflagged (2 open (1 flagged))"
    ]
    assert calls == [
        ("/threads/5/checklist/4", {"blocked": "waiting for Moe review"}),
        ("/threads/5/checklist/3", {"blocked": ""}),
        ("/threads/5/checklist/4", {"blocked": ""}),
    ]
    with pytest.raises(SystemExit, match="empty reason"):
        hc.run(hc.parse(["flag", "t5", "c4", " "]))


def test_hub_checklist_list_marks_old_items():
    """An open or in progress item 2+ days old shows its age, and list ends with a note to
    check those; done, dismissed and newer items carry no mark."""
    hc = load_script("hub-checklist")
    now = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)
    items = [
        {"id": 3, "text": "Fix CI", "status": "open", "created_at": "2026-11-05T11:00:00Z"},
        {"id": 4, "text": "Old", "status": "done", "created_at": "2026-11-01T11:00:00Z"},
        {"id": 5, "text": "Bump", "status": "working", "created_at": "2026-11-07T11:59:00Z"},
        {"id": 6, "text": "New", "status": "open", "created_at": "2026-11-08T12:00:00Z"},
        {"id": 7, "text": "Older hub", "status": "open"},
    ]
    hc.get = lambda path: [{"id": 5, "title": "Hub", "checklist": items}]
    note = (
        "(2 items 2+ days old: check each is still owed; tick finished, rm obsolete, "
        "merge duplicates, edit to the current state)"
    )
    assert hc.run(hc.parse(["list", "t5"]), now) == [
        "c3 [R] [ ] Fix CI (4d)",
        "c5 [R] [>] Bump (2d)",
        "c6 [R] [ ] New",
        "c7 [R] [ ] Older hub",
        "(1 done: hub-checklist list t5 --all)",
        note,
    ]
    assert hc.run(hc.parse(["list"]), now) == [
        "t5 Hub",
        "  c3 [R] [ ] Fix CI (4d)",
        "  c5 [R] [>] Bump (2d)",
        "  c6 [R] [ ] New",
        "  c7 [R] [ ] Older hub",
        note,
    ]
    assert "c4 [R] [x] Old" in hc.run(hc.parse(["list", "t5", "--all"]), now)


def test_fresh_restart_starts_a_new_chat_only_when_idle(tmp_path, monkeypatch):
    """assistant-compact's restart instead of a compaction: POST /restart {fresh} starts a new
    chat (no --resume) with the fresh boot prompt, and refuses while anything runs."""
    from fastapi.testclient import TestClient

    calls = []
    screen = {"pane": "❯ \n"}
    monkeypatch.setattr("node.tmux.capture", lambda t: screen["pane"])
    monkeypatch.setattr("node.tmux.pane_process", lambda t: (42, "/w", BOOT))
    monkeypatch.setattr("node.tmux.children", lambda pid: [])
    monkeypatch.setattr("node.tmux.respawn", lambda *a: calls.append(a))
    node = restart_node(tmp_path, [])
    node.cfg.assistant_dir = tmp_path / "assistant"
    monkeypatch.setattr(node, "spawn", lambda c: c.close())
    api = TestClient(node.local_api(), base_url="http://127.0.0.1:8791")

    screen["pane"] = "✻ Thinking… (12s · esc to interrupt)\n"
    assert api.post("/restart", json={"fresh": True}).json() == {
        "ok": False,
        "reason": "session busy",
    }
    screen["pane"] = "❯ \n"
    node.backlog.append({"id": 1})
    assert api.post("/restart", json={"fresh": True}).json()["reason"] == "messages queued"
    node.backlog.clear()
    monkeypatch.setattr("node.agents.scan", lambda *a, **k: {"active": [{"id": "a1"}]})
    assert api.post("/restart", json={"fresh": True}).json()["reason"] == "subagents running"
    monkeypatch.setattr("node.agents.scan", lambda *a, **k: {"active": []})
    assert api.post("/restart", json={"fresh": True, "check": True}).json() == {"ok": True}
    assert calls == []
    assert api.post("/restart", json={"fresh": True}).json() == {"ok": True}
    [(_, cwd, cmd)] = calls
    argv = shlex.split(cmd)
    assert argv[:2] == ["claude", "--dangerously-skip-permissions"]
    assert "--resume" not in argv and "--continue" not in argv
    assert argv[-1] == restart.FRESH_PROMPT.format(dir=tmp_path / "assistant")
    assert api.post("/restart", json={"fresh": False}).status_code == 400


def test_resume_argv_fresh():
    assert restart.resume_argv(
        ["claude", "--model", "x", "--resume", "s1", "hi"], None, "go", True
    ) == [
        "claude",
        "--model",
        "x",
        "go",
    ]
    with pytest.raises(restart.RestartError):
        restart.resume_argv(["opencode"], None, "go", True)


def test_with_flags_replaces_old_values_also_in_a_shell_wrapper():
    flags = {"--model": "claude-opus-5-5", "--effort": "high"}
    argv = ["A=1", "claude", "--effort", "low", "--resume", "s1", "go"]
    assert restart.with_flags(argv, flags) == [
        "A=1",
        "claude",
        "--model",
        "claude-opus-5-5",
        "--effort",
        "high",
        "--resume",
        "s1",
        "go",
    ]
    wrapped = restart.with_flags(["zsh", "-ic", 'exec claude "$0"', "hi"], flags)
    assert restart.flag_value(wrapped, "--model") == "claude-opus-5-5"
    assert restart.flag_value(wrapped, "--effort") == "high"
    assert restart.with_flags(argv, {}) == argv


def test_unstick_ends_the_turn_and_submits_the_waiting_message(typed, monkeypatch):
    """#w32168 item 5: the hub saw #w40 wait 60 s behind a busy turn."""
    node, keys = typed["node"], []
    monkeypatch.setattr("node.main.UNSTICK_SETTLE", 0)
    monkeypatch.setattr("node.tmux.interrupt", lambda target: keys.append("Escape"))
    # the interrupt put the queued message back in the input box
    monkeypatch.setattr("node.tmux.capture", lambda t: "x\n────\n❯ [web] [#w40] hello?\n────")
    asyncio.run(node.handle({"cmd": "unstick", "ids": [40]}))
    assert keys == ["Escape"] and typed["keys"] == ["Enter"]
    [line] = typed["typed"]
    assert line.startswith("[web] [watchdog] turn ended: #w40 waited over 60 s")


def test_unstick_leaves_the_input_box_alone_without_the_message(typed, monkeypatch):
    node = typed["node"]
    monkeypatch.setattr("node.main.UNSTICK_SETTLE", 0)
    monkeypatch.setattr("node.tmux.interrupt", lambda target: None)
    asyncio.run(node.handle({"cmd": "unstick", "ids": [40, 41]}))
    assert typed["keys"] == []
    assert "#w40, #w41" in typed["typed"][0]


def test_hub_progress_posts_the_line_and_ticks_in_the_requests_thread(monkeypatch, capsys):
    """#w32168 item 1: a worker reports progress to the hub, not to the main session."""
    progress = load_script("hub-progress")
    monkeypatch.delenv("AGENT_HUB_WORKER_NAME", raising=False)
    calls = []

    def post(path, body, timeout=30):
        calls.append((path, body))
        if path == "/progress":
            return {"id": 90, "thread_id": 4}
        return {"checklist": [{"id": 12, "text": "Fix CI", "status": "done"}]}

    monkeypatch.setattr(progress, "post", post)
    monkeypatch.setattr(progress.notify, "post", post)
    assert progress.main(["w32", " tests\n pass, next: push ", "--done", "c12"]) == 0
    assert calls == [
        ("/progress", {"id": 32, "text": "tests pass, next: push"}),
        ("/threads/4/checklist/12", {"status": "done"}),
    ]
    out = capsys.readouterr()
    assert out.out == "90\n" and "t4 checklist: done c12" in out.err
    calls.clear()
    progress.main(["32", "step"])
    assert calls == [("/progress", {"id": 32, "text": "step"})]
    for bad in (["w32", " "], ["w32", "x", "--done", "w3"]):
        with pytest.raises(SystemExit):
            progress.parse(bad)
    # the worker's name: --name, else the env var the agent hook sets
    calls.clear()
    progress.main(["32", "a", "--name", "Fix CI"])
    monkeypatch.setenv("AGENT_HUB_WORKER_NAME", "Restart leanline demo")
    progress.main(["32", "b"])
    assert calls == [
        ("/progress", {"id": 32, "text": "a", "name": "Fix CI"}),
        ("/progress", {"id": 32, "text": "b", "name": "Restart leanline demo"}),
    ]


def test_finished_agent_with_running_shell_stays_active(tmp_path):
    """A subagent whose background shell still runs counts as busy after its turn ended; it is
    finished once the shell's end notice arrives (in the master, where it lands when the agent
    is done) or a compaction's running list leaves it out."""
    session = tmp_path / "s1.jsonl"
    session.write_text(jl({"type": "user", "message": {"content": "go"}}))
    sub = tmp_path / "s1" / "subagents"
    sub.mkdir(parents=True)
    for aid in ("a1", "a2"):
        (sub / f"agent-{aid}.meta.json").write_text(
            json.dumps({"description": f"Job {aid}", "finished": True})
        )
    (sub / "agent-a1.jsonl").write_text(
        jl(bash_call("t1", "sleep 60", "Wait a minute"), bg_started("t1", "b1"))
    )
    (sub / "agent-a2.jsonl").write_text(
        jl(
            bash_call("t2", "sleep 1", "Short"),
            bg_started("t2", "b2"),
            {
                "type": "attachment",
                "attachment": {"type": "queued_command", "prompt": notice("b2", "completed")},
            },
        )
    )
    index = agents.SessionIndex()
    scan = agents.scan(tmp_path, index=index)
    assert [(a["id"], a["shells"]) for a in scan["active"]] == [("a1", 1)]
    assert [a["id"] for a in scan["finished"]] == ["a2"]
    with session.open("a") as f:
        f.write(
            jl(
                {
                    "type": "queue-operation",
                    "operation": "enqueue",
                    "content": notice("b1", "completed"),
                }
            )
        )
    scan = agents.scan(tmp_path, index=index)
    assert scan["active"] == []
    # a compaction after the shell started that does not list it as running ends it too
    (sub / "agent-a3.meta.json").write_text(json.dumps({"description": "Job a3", "finished": True}))
    (sub / "agent-a3.jsonl").write_text(
        jl(bash_call("t3", "sleep 60", "Gone"), bg_started("t3", "b3"))
    )
    assert [a["id"] for a in agents.scan(tmp_path, index=index)["active"]] == ["a3"]
    with session.open("a") as f:
        f.write(
            jl(
                {
                    "type": "system",
                    "subtype": "compact_boundary",
                    "timestamp": "2026-10-29T09:00:00Z",
                }
            )
        )
    assert agents.scan(tmp_path, index=index)["active"] == []


def test_notify_returns_unanswered_user_requests(tmp_path, monkeypatch):
    """w57946: a [web] request typed into the session stays open until a post replies to its id;
    /notify returns the open ones so hub-notify can warn on a post without a reply id."""
    from node import main as node_main
    from node.main import NotifyIn

    node = node_with(tmp_path, lambda r: httpx.Response(200, json={"id": 9}))

    async def line(p):
        return f"[#w{p['id']}] hi", "" if p.get("kind") == "peer" else "[web] "

    async def nothing(*a, **kw):
        return None

    monkeypatch.setattr(node, "message_line", line)
    monkeypatch.setattr(node, "send", nothing)
    monkeypatch.setattr(node, "ack", nothing)
    for i, kind in ((5, "text"), (6, "text"), (7, "peer")):
        p = {"cmd": "deliver", "id": i, "delivery": i, "kind": kind}
        asyncio.run(node.take_message(p, None))
    assert sorted(node.open_requests) == [5, 6]  # a peer message is no user request
    assert asyncio.run(node.notify(NotifyIn(html="x")))["unanswered"] == [5, 6]
    assert asyncio.run(node.notify(NotifyIn(html="x", reply_to=6)))["unanswered"] == [5]
    node.open_requests[5] -= node_main.OPEN_TTL + 1  # too old: counts no more
    assert asyncio.run(node.notify(NotifyIn(html="x"))) == {"id": 9}


def test_hub_notify_warns_without_reply_id_while_a_request_is_open(monkeypatch, capsys):
    notify = load_script("hub-notify")
    reply = {"id": 9, "unanswered": [5, 6]}
    monkeypatch.setattr(notify, "post", lambda path, body, timeout=30: reply)
    assert notify.main(["🛠 progress"]) == 0  # exit code unchanged, message still sent
    out, err = capsys.readouterr()
    assert out == "9\n"
    assert err == (
        "WARNING: no reply id; a user request (#w6) is still unanswered, reply to its id\n"
    )
    # a reply id, a proactive post with --thread, nothing open or an older node: no warning
    for argv, m in (
        (["✅ done", "w6"], reply),
        (["📬 job", "--thread", "t17"], reply),
        (["📬 job", "--thread", "Updates"], reply),
        (["x"], {"id": 9, "unanswered": []}),
        (["x"], {"id": 9}),
    ):
        monkeypatch.setattr(notify, "post", lambda path, body, timeout=30, m=m: m)
        monkeypatch.setattr(notify, "thread_id", lambda v: 17 if v == "t17" else None)
        assert notify.main(argv) == 0
        assert "WARNING" not in capsys.readouterr().err
