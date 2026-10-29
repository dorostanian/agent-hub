import asyncio
import json
import os
import time
from pathlib import Path

import httpx

from node import agents, commands
from node.config import Config
from node.formatting import format_inbound, one_line, speakable
from node.main import Node
from node.tmux import input_line, master_state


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
    res = agents.scan(make_project(tmp_path))
    assert res["session"] == "11111111-2222"
    assert [a["id"] for a in res["active"]] == ["a1", "a3"]
    assert [a["id"] for a in res["finished"]] == ["a2"]
    a1 = res["active"][0]
    assert a1["description"] == "Build app" and a1["type"] == "general-purpose"
    assert a1["started_at"] == "2026-10-29T05:00:00Z" and a1["last_at"] == "2026-10-29T05:01:05Z"
    assert a1["last_activity"] == "Bash List"
    assert [t["kind"] for t in a1["tail"]] == ["text", "tool", "result"]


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
    long = format_inbound({"id": 1, "text": "x", "reply_to": 2, "reply_text": "y" * 500})
    assert long.endswith("y" * 300 + "]")
    assert one_line("  a\n\n b ") == "a ↵ b"


def test_speakable():
    assert speakable("<b>Done</b> 🚀\n<blockquote>you said</blockquote>• one") == "Done \n one"


def test_master_state_and_input_line():
    idle = "out\n────\n❯ \n────\n  ⏵⏵ bypass permissions on"
    assert master_state(idle) == "idle"
    assert master_state("✻ Thinking… (12s · esc to interrupt)\n❯ ") == "busy"
    assert master_state("✶ Pondering… (3s)\n❯ ") == "busy"
    assert master_state("✻ Compacting conversation…") == "compacting"
    assert input_line("x\n────\n❯ [web] [#w1] hi\n────\nfoot") == "[web] [#w1] hi"
    assert input_line(idle) == ""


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
