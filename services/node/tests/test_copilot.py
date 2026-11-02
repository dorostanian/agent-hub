import asyncio
import json
import os
import shlex

import httpx

from node import copilot, info, providers, restart, tmux
from node.config import Config
from node.main import Node

# a Copilot CLI 1.0.105 pane, idle (captured from a tmux run, cwd shortened)
PANE = (
    " ● Hello! What can I help you with?\n"
    " /work                                                     Session: 0.18 AIC used\n"
    "────────────────────────────────────────\n"
    "❯ [web] hi\n"
    "────────────────────────────────────────\n"
    " ← open sidebar · Interactive · Allow All · / commands · ? help · tab next tab   Auto\n"
)


def node_for(tmp_path, handler=None):
    transport = httpx.MockTransport(handler or (lambda req: httpx.Response(200, json={})))
    return Node(
        Config(name="test", hub_url="http://hub", assistant_dir=tmp_path),
        httpx.AsyncClient(base_url="http://hub", transport=transport),
    )


def test_pane_detection_and_input():
    assert tmux.provider(PANE) == "copilot"
    assert tmux.input_line(PANE) == "[web] hi"
    assert tmux.provider("❯ \n────\n  ⏵⏵ bypass permissions on") == "claude"


def test_command_uses_own_home_and_hub_flags(tmp_path, monkeypatch):
    source = tmp_path / "user-copilot"
    source.mkdir()
    (source / "config.json").write_text('{"loggedInUsers": []}')
    (source / "mcp-config.json").write_text('{"mcpServers": {}}')
    (source / "session-state").mkdir()
    monkeypatch.setenv("COPILOT_HOME", str(source))
    monkeypatch.setattr(providers, "binary", lambda name: "/opt/bin/copilot")
    directory = tmp_path / "assistant"
    argv = providers.command("copilot", directory)
    home = directory / ".copilot"
    assert argv[:3] == ["env", f"COPILOT_HOME={home}", "COPILOT_ALLOW_ALL=true"]
    at = argv.index("/opt/bin/copilot")
    assert argv[at + 1 : at + 5] == ["--model", "claude-sonnet-5.5", "--reasoning-effort", "low"]
    assert {"--yolo", "--no-ask-user", "--no-auto-update"} <= set(argv)
    assert argv[-2] == "-i" and "rules.md" in argv[-1]
    assert (home / "config.json").read_text() == '{"loggedInUsers": []}'
    assert (home / "mcp-config.json").is_file()
    assert not (home / "session-state").exists()
    settings = json.loads((home / "settings.json").read_text())
    assert settings["subagents"]["agents"]["general-purpose"] == {
        "model": "claude-opus-5.5",
        "effortLevel": "xhigh",
    }


def test_options_replace_only_model_flags():
    argv = ["env", "COPILOT_HOME=/h", "/bin/copilot", "--model=gpt-6-luna", "--effort", "high"]
    argv += ["--yolo", "--add-dir", "/x", "-i", "boot"]
    got = copilot.options(argv, {"main_model": "claude-haiku-5.5", "main_effort": "medium"})
    assert got == [
        "env",
        "COPILOT_HOME=/h",
        "/bin/copilot",
        "--model",
        "claude-haiku-5.5",
        "--reasoning-effort",
        "medium",
        "--yolo",
        "--add-dir",
        "/x",
        "-i",
        "boot",
    ]
    assert copilot.flags(got) == ("claude-haiku-5.5", "medium")
    assert copilot.options(got, {"main_model": "claude-haiku-5.5", "main_effort": "medium"}) == got


def test_resume_drops_prompt_and_old_session():
    argv = ["env", "COPILOT_HOME=/h", "/bin/copilot", "--model", "gpt-6-luna", "--yolo"]
    argv += ["--resume=old", "--add-dir", "/x", "-i", "first boot"]
    got = restart.resume_argv(argv, "abc", "back")
    assert got == [
        "env",
        "COPILOT_HOME=/h",
        "/bin/copilot",
        "--model",
        "gpt-6-luna",
        "--yolo",
        "--add-dir",
        "/x",
        "--resume=abc",
        "-i",
        "back",
    ]
    again = restart.resume_argv(got, None, "again")
    assert again[-3:] == ["--continue", "-i", "again"] and "--resume=abc" not in again


def session(home, sid, pid=None, events=()):
    d = home / "session-state" / sid
    d.mkdir(parents=True)
    (d / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    if pid:
        (d / f"inuse.{pid}.lock").write_text("")
    return d


def test_session_id_by_process_lock_else_newest(tmp_path):
    held = session(tmp_path, "held", pid=42)
    newer = session(tmp_path, "newer")
    # mtimes can tie on fast filesystems (CI): make "newer" clearly the latest
    os.utime(newer / "events.jsonl", (2_000_000_000, 2_000_000_000))
    assert copilot.session_id(tmp_path, [7, 42]) == "held"
    assert copilot.session_id(tmp_path, [7]) == "newer"
    assert copilot.transcript(tmp_path, [42]) == held / "events.jsonl"
    assert copilot.session_id(tmp_path / "none", [42]) is None
    assert newer.is_dir()


def ev(kind, **data):
    return {"type": kind, "data": data}


def test_state_and_used_from_events():
    start = [ev("session.model_change", newModel="claude-haiku-5.5", reasoningEffort="low")]
    turn = [*start, ev("user.message", content="[web] [#w1] hi"), ev("assistant.turn_start")]
    assert copilot.state([]) is None
    assert copilot.state(start) == "idle"
    assert copilot.state(turn) == "busy"
    tools = [*turn, ev("assistant.message", toolRequests=[{"name": "bash"}])]
    assert copilot.state([*tools, ev("assistant.turn_end")]) == "busy"
    done = [*tools, ev("assistant.message", model="claude-haiku-5.5", content="ok")]
    assert copilot.state([*done, ev("assistant.turn_end")]) == "idle"
    assert copilot.state([*done, ev("session.compaction_start")]) == "compacting"
    assert copilot.used(done) == ("claude-haiku-5.5", "low")
    auto = [ev("session.model_change", newModel="auto", reasoningEffort="high")]
    auto.append(ev("session.auto_mode_resolved", chosenModel="gpt-6-luna"))
    assert copilot.used(auto) == ("gpt-6-luna", "high")


def test_version(monkeypatch):
    monkeypatch.setattr(info, "run", lambda *a, **k: (0, "GitHub Copilot CLI 1.0.105.\n"))
    assert info.cli_version("/bin/copilot") == "1.0.105"


def fake_pane(monkeypatch, start):
    calls = []
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/work", start["command"]))
    monkeypatch.setattr(tmux, "children", lambda pid: [])
    monkeypatch.setattr(tmux, "capture", lambda target: PANE)

    def respawn(target, cwd, command):
        calls.append(shlex.split(command))
        start["command"] = command

    monkeypatch.setattr(tmux, "respawn", respawn)
    return calls


def test_switch_to_copilot_and_back(tmp_path, monkeypatch):
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / "source"))
    start = {"command": 'claude --model opus "boot prompt"'}
    calls = fake_pane(monkeypatch, start)
    monkeypatch.setattr(providers, "binary", lambda name: "/bin/" + name)
    monkeypatch.setattr(restart, "session_id", lambda *args: "claude-id")
    monkeypatch.setattr("node.info.cli_version", lambda binary: "test")
    node = node_for(tmp_path, lambda req: httpx.Response(200, json={"prefs": {}}))
    monkeypatch.setattr(node, "spawn", lambda coro: coro.close())
    asyncio.run(node.handle({"cmd": "provider", "provider": "copilot"}))
    home = tmp_path / ".copilot"
    assert calls[-1][1] == f"COPILOT_HOME={home}" and "/bin/copilot" in calls[-1]
    assert node.provider() == "copilot"
    assert node.capabilities()["agent"] == "copilot"
    assert node.session_file() is None  # typed once, never retyped
    session(home, "cop-id", pid=42)
    asyncio.run(node.handle({"cmd": "provider", "provider": "claude"}))
    assert calls[-1][-3:-1] == ["--resume", "claude-id"]
    saved = providers.load(tmp_path)["commands"]["copilot"]
    assert saved[-3:-1] == ["--resume=cop-id", "-i"]
    asyncio.run(node.handle({"cmd": "provider", "provider": "copilot"}))
    assert "--resume=cop-id" in calls[-1]


def test_restart_resumes_the_held_session(tmp_path, monkeypatch):
    home = tmp_path / ".copilot"
    start = {"command": f'env COPILOT_HOME={home} /bin/copilot --yolo -i "boot"'}
    calls = fake_pane(monkeypatch, start)
    session(home, "main-id", pid=42)
    node = node_for(tmp_path)
    monkeypatch.setattr(node, "spawn", lambda coro: coro.close())
    assert asyncio.run(node.restart())
    assert calls[-1][-3:] == ["--resume=main-id", "-i", restart.PROMPT]
    assert "boot" not in calls[-1]


def test_effort_and_models(tmp_path, monkeypatch):
    home = tmp_path / ".copilot"
    home.mkdir()
    (home / "settings.json").write_text('{"theme": "dim"}')
    start = {
        "command": f"env COPILOT_HOME={home} /bin/copilot --model claude-sonnet-5.5 "
        '--reasoning-effort low --yolo -i "boot"'
    }
    calls = fake_pane(monkeypatch, start)
    session(home, "main-id", pid=42)
    node = node_for(tmp_path)
    typed = []
    monkeypatch.setattr(node, "spawn", lambda coro: coro.close())
    monkeypatch.setattr(tmux, "send_text", lambda target, text: typed.append(text))
    # subagent changes only: settings.json and a line to the assistant, no restart
    payload = {"cmd": "effort", "main": "low", "agents": "high"}
    payload["copilot"] = {"main": "claude-sonnet-5.5", "agents": "gpt-6.1-sol"}
    asyncio.run(node.handle(payload))
    assert calls == []
    settings = json.loads((home / "settings.json").read_text())
    assert settings["theme"] == "dim"
    assert settings["subagents"]["agents"]["general-purpose"] == {
        "model": "gpt-6.1-sol",
        "effortLevel": "high",
    }
    assert typed == ["[web] [effort] agents high", "[web] [model] agents gpt-6.1-sol"]
    asyncio.run(node.handle(payload))  # the hub sends it again after a reconnect
    assert calls == [] and len(typed) == 2
    # a new main model: the session resumes with the new flags
    payload["copilot"] = {"main": "claude-opus-5.5", "agents": "gpt-6.1-sol"}
    asyncio.run(node.handle({**payload, "main": "medium"}))
    assert len(calls) == 1
    assert copilot.flags(calls[0]) == ("claude-opus-5.5", "medium")
    assert "--resume=main-id" in calls[0] and "boot" not in calls[0]
    assert "gpt-6.1-sol" in calls[0][-1]
    assert providers.load(tmp_path)["copilot_settings"]["main_model"] == "claude-opus-5.5"


def test_snapshot_state_from_transcript(tmp_path, monkeypatch):
    home = tmp_path / ".copilot"
    start = {"command": f"env COPILOT_HOME={home} /bin/copilot --yolo"}
    fake_pane(monkeypatch, start)
    events = [ev("user.message", content="[web] hi"), ev("assistant.turn_start")]
    session(home, "main-id", pid=42, events=events)
    node = node_for(tmp_path)
    assert node.snapshot()["master_state"] == "busy"


def test_npm_install_runs_copilot_as_node_script():
    """`copilot` from npm is `node .../@github/copilot/npm-loader.js`: still the copilot agent."""
    from node import copilot, restart

    argv = ["node", "/opt/homebrew/lib/node_modules/@github/copilot/npm-loader.js", "--yolo"]
    assert copilot.command_name(argv[1]) == "copilot"
    assert restart.agent_name(argv) == "copilot"
    assert restart.resume_argv(argv, "sid1", "boot")[0:2] == argv[0:2]
