"""Subagent model and effort enforced on every Agent spawn (PreToolUse hook)."""

import asyncio
import json
import os
import subprocess
import sys

import httpx

from node import agent_hook
from node.config import Config
from node.formatting import format_inbound
from node.main import Node

JOBS = {"[scheduled] mail-watch": {"model": "sonnet", "effort": "medium"}}
SUB = {"model": "opus", "effort": "high"}


def spawn(**kw) -> dict:
    return {"description": "Fix login bug", "prompt": "Find the bug.", **kw}


def test_subagents_setting_replaces_what_the_assistant_passed():
    out = agent_hook.rewrite(spawn(model="haiku", effort="medium"), SUB, JOBS)
    assert out == spawn(model="opus", effort="high")
    assert agent_hook.rewrite(spawn(), SUB, {}) == spawn(model="opus", effort="high")
    # already right: nothing to rewrite
    assert agent_hook.rewrite(spawn(model="opus", effort="high"), SUB, {}) is None


def test_default_model_removes_the_model():
    out = agent_hook.rewrite(spawn(model="haiku"), {"model": None, "effort": "xhigh"}, {})
    assert out == spawn(effort="xhigh")


def test_scheduled_job_keeps_its_own_values():
    job = spawn(description="Scheduled mail-watch run", model="opus", effort="high")
    assert agent_hook.rewrite(job, SUB, JOBS) == {**job, "model": "sonnet", "effort": "medium"}
    first_line = spawn(description="Inbox scan", prompt="Mail watch for Amin.\nRead-only.")
    assert agent_hook.rewrite(first_line, SUB, JOBS)["model"] == "sonnet"
    # a job with only an effort tag: the Subagents model
    only = {"[scheduled] check-in": {"effort": "low"}}
    out = agent_hook.rewrite(spawn(description="Check-in scan"), SUB, only)
    assert (out["model"], out["effort"]) == ("opus", "low")
    # a job without settings gets the Subagents setting
    plain = agent_hook.rewrite(spawn(description="Scheduled check-in run"), SUB, JOBS)
    assert (plain["model"], plain["effort"]) == ("opus", "high")


def test_fork_and_unset_hosts_are_left_alone():
    assert agent_hook.rewrite(spawn(subagent_type="fork"), SUB, JOBS) is None
    assert agent_hook.rewrite(spawn(model="haiku"), {}, JOBS) is None


def test_sort_and_sweep_keep_their_light_settings():
    for description in ("Sort Inbox messages", "sweep: checklist", "SWEEP"):
        for model in ("haiku", "sonnet"):
            light = spawn(description=description, model=model, effort="medium")
            assert agent_hook.rewrite(light, SUB, JOBS) is None
    # the marker alone, another model or effort, or a word that only starts with it: enforced
    for kw in (
        {"description": "Sort Inbox"},
        {"description": "Sort Inbox", "model": "opus", "effort": "medium"},
        {"description": "Sort Inbox", "model": "haiku", "effort": "high"},
        {"description": "Sort Inbox", "model": "haiku"},
        {"description": "Sorting bug fix", "model": "haiku", "effort": "medium"},
        {"description": "Fix sort order", "model": "haiku", "effort": "medium"},
    ):
        assert agent_hook.rewrite(spawn(**kw), SUB, JOBS)["effort"] == "high"


def test_handle_only_rewrites_agent_calls(tmp_path):
    agent_hook.save(tmp_path, "opus", "high")
    event = {"tool_name": "Agent", "tool_input": spawn(effort="low")}
    out = agent_hook.handle(event, tmp_path)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["updatedInput"] == spawn(model="opus", effort="high")
    assert agent_hook.handle({"tool_name": "Bash", "tool_input": {}}, tmp_path) is None
    assert agent_hook.handle({"tool_name": "Agent", "tool_input": spawn()}, tmp_path / "x") is None


def test_save_keeps_known_values(tmp_path):
    assert agent_hook.save(tmp_path, "opus", "high") is True
    assert agent_hook.save(tmp_path, None, "high") is False
    assert agent_hook.save(tmp_path, "gpt-6", "turbo") is False
    assert agent_hook.save(tmp_path, "default", None) is True
    assert json.loads((tmp_path / agent_hook.FILE).read_text()) == {"model": None, "effort": "high"}


def test_install_adds_once_and_keeps_other_hooks(tmp_path):
    path = tmp_path / "settings.json"
    other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo hi"}]}
    old = {
        "matcher": "Task",
        "hooks": [{"type": "command", "command": "python3 /old/agent_hook.py"}],
    }
    path.write_text(json.dumps({"model": "opus", "hooks": {"PreToolUse": [other, old]}}))
    before = path.read_text()
    assert agent_hook.install(path) is True
    assert (tmp_path / "settings.json.agent-hub.bak").read_text() == before
    data = json.loads(path.read_text())
    groups = data["hooks"]["PreToolUse"]
    assert data["model"] == "opus" and groups[0] == other and len(groups) == 2
    assert groups[1]["matcher"] == "*"
    assert "UserPromptSubmit" in data["hooks"]
    assert groups[1]["hooks"][0]["command"] == agent_hook.command()
    assert agent_hook.install(path) is False
    # a missing file is created, an unreadable one left alone
    assert agent_hook.install(tmp_path / "new.json") is True
    (tmp_path / "bad.json").write_text("{")
    assert agent_hook.install(tmp_path / "bad.json") is False
    assert (tmp_path / "bad.json").read_text() == "{"
    assert not (tmp_path / "bad.json.agent-hub.bak").exists()


def run_script(event: dict, env: dict) -> str:
    script = agent_hook.SCRIPT
    r = subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps(event),
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    return r.stdout


def test_script_acts_only_with_assistant_dir(tmp_path):
    agent_hook.save(tmp_path, "sonnet", "max")
    event = {"tool_name": "Agent", "tool_input": spawn()}
    env = {"PATH": os.environ["PATH"]}
    assert run_script(event, env) == ""
    out = json.loads(run_script(event, {**env, "ASSISTANT_DIR": str(tmp_path)}))
    assert out["hookSpecificOutput"]["updatedInput"] == spawn(model="sonnet", effort="max")
    assert run_script({"bad": 1}, {**env, "ASSISTANT_DIR": str(tmp_path)}) == ""


def make_node(tmp_path, register: dict | None = None) -> Node:
    cfg = Config(
        name="n1",
        hub_url="http://hub",
        tmux_target="hook-test:",
        commands_file=tmp_path / "commands.json",
        inbox_log=tmp_path / "inbox.log",
        assistant_dir=tmp_path,
        claude_settings=tmp_path / "settings.json",
    )
    reply = {"prefs": {}, **(register or {})}
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply)),
        base_url="http://hub/api/nodes/n1",
    )
    return Node(cfg, client)


def stored(tmp_path) -> dict:
    return json.loads((tmp_path / agent_hook.FILE).read_text())


def test_node_stores_the_subagents_setting(tmp_path):
    node = make_node(tmp_path)
    claude = {"main": "claude-haiku-5-5", "agents": "claude-opus-5-5"}
    asyncio.run(node.handle({"cmd": "effort", "main": "low", "agents": "high", "claude": claude}))
    assert stored(tmp_path) == {"model": "opus", "effort": "high"}
    asyncio.run(node.handle({"cmd": "effort", "main": "low", "agents": None}))
    assert stored(tmp_path) == {"model": "opus", "effort": "high"}
    asyncio.run(node.handle({"cmd": "effort", "agents": "max", "claude": {"agents": "default"}}))
    assert stored(tmp_path) == {"model": None, "effort": "max"}


def test_register_seeds_the_setting_and_start_installs_the_hook(tmp_path):
    levels = {"main": "low", "agents": "high", "claude": {"agents": "claude-sonnet-5-5"}}
    node = make_node(tmp_path, {"effort": levels})
    node.capabilities = lambda: {"agent": "claude"}
    asyncio.run(node.register())
    assert stored(tmp_path) == {"model": "sonnet", "effort": "high"}
    node.install_agent_hook()
    groups = json.loads((tmp_path / "settings.json").read_text())["hooks"]["PreToolUse"]
    assert groups[0]["hooks"][0]["command"] == agent_hook.command()


def test_status_reports_install_and_the_enforced_setting(tmp_path):
    settings = tmp_path / "settings.json"
    assert agent_hook.status(settings, tmp_path) == {
        "installed": False,
        "settings": str(settings),
        "model": None,
        "effort": None,
        "max_agents": None,
        "main_overruns": 0,
    }
    agent_hook.install(settings)
    agent_hook.save(tmp_path, "opus", "high")
    state = agent_hook.status(settings, tmp_path)
    assert (state["installed"], state["model"], state["effort"]) == (True, "opus", "high")
    assert agent_hook.status(None, None)["installed"] is False


def test_hook_status_adds_the_session_env(tmp_path, monkeypatch):
    node = make_node(tmp_path)
    agent_hook.install(tmp_path / "settings.json")
    monkeypatch.setattr("node.main.tmux.pane_process", lambda t: (1, "/", "claude"))
    node.session_env = lambda start: {"ASSISTANT_DIR": str(tmp_path)}
    assert node.hook_status()["installed"] is True
    assert node.hook_status()["session_env"] is True
    node.session_env = lambda start: {}
    assert node.hook_status()["session_env"] is False

    def gone(target):
        raise RuntimeError("no tmux")

    monkeypatch.setattr("node.main.tmux.pane_process", gone)
    assert node.hook_status()["session_env"] is None
    node.cfg.claude_settings = None
    assert node.hook_status() is None


def test_restart_puts_assistant_dir_into_the_session_env(tmp_path, monkeypatch):
    """A session started without ASSISTANT_DIR gets it before a restart, so the hook acts."""
    node = make_node(tmp_path)
    env: dict[str, str] = {"PATH": "/bin"}
    sets = []
    monkeypatch.setattr("node.main.tmux.environment", lambda target: dict(env))

    def set_env(target, key, value):
        sets.append((target, key, value))
        env[key] = value

    monkeypatch.setattr("node.main.tmux.set_environment", set_env)
    node.ensure_assistant_env()
    assert sets == [("hook-test:", "ASSISTANT_DIR", str(tmp_path))]
    node.ensure_assistant_env()  # already there: nothing to do
    assert len(sets) == 1


def test_set_environment_targets_the_session(monkeypatch):
    calls = []
    monkeypatch.setattr("node.tmux.tmux", lambda *a: calls.append(a) or "")
    from node import tmux

    tmux.set_environment("claude:0.1", "ASSISTANT_DIR", "/a")
    assert calls == [("set-environment", "-t", "claude", "ASSISTANT_DIR", "/a")]


def test_max_agents_saved_and_kept(tmp_path):
    from node import agent_hook

    assert agent_hook.save(tmp_path, "opus", "high", 3)
    assert agent_hook.read_json(tmp_path / agent_hook.FILE)["max_agents"] == 3
    agent_hook.save(tmp_path, None, "low")
    assert agent_hook.read_json(tmp_path / agent_hook.FILE)["max_agents"] == 3
    agent_hook.save(tmp_path, None, None, 99)  # out of range: kept
    assert agent_hook.read_json(tmp_path / agent_hook.FILE)["max_agents"] == 3


def test_spawn_denied_over_limit_and_stale_expires(tmp_path):
    from node import agent_hook

    agent_hook.save(tmp_path, None, "high", 2)
    spawn = {"tool_name": "Agent", "tool_input": {"prompt": "x"}}
    for i in ("a", "b"):
        agent_hook.handle({"hook_event_name": "SubagentStart", "agent_id": i}, tmp_path, 1000)
    out = agent_hook.handle(spawn, tmp_path, 1001)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (
        "limit 2 running workers reached" in out["hookSpecificOutput"]["permissionDecisionReason"]
    )
    agent_hook.handle({"hook_event_name": "SubagentStop", "agent_id": "a"}, tmp_path, 1002)
    out = agent_hook.handle(spawn, tmp_path, 1003)
    assert out is None or "permissionDecision" not in out["hookSpecificOutput"]
    agent_hook.handle({"hook_event_name": "SubagentStart", "agent_id": "c"}, tmp_path, 1004)
    assert agent_hook.handle(spawn, tmp_path, 1005)["hookSpecificOutput"].get("permissionDecision")
    # entries older than STALE no longer count
    late = 1004 + agent_hook.STALE + 1
    out = agent_hook.handle(spawn, tmp_path, late)
    assert out is None or "permissionDecision" not in out["hookSpecificOutput"]


def test_no_limit_or_unreadable_state_fails_open(tmp_path):
    from node import agent_hook

    spawn = {"tool_name": "Agent", "tool_input": {"prompt": "x"}}
    agent_hook.save(tmp_path, None, "high", 1)
    (tmp_path / agent_hook.RUNNING_FILE).write_text("garbage")
    out = agent_hook.handle(spawn, tmp_path, 1)
    assert out is None or "permissionDecision" not in out["hookSpecificOutput"]


def test_install_adds_lifecycle_hooks(tmp_path):
    from node import agent_hook

    settings = tmp_path / "settings.json"
    settings.write_text('{"theme": "dark"}')
    assert agent_hook.install(settings)
    hooks = agent_hook.read_json(settings)["hooks"]
    assert {"PreToolUse", "SubagentStart", "SubagentStop"} <= set(hooks)
    assert not agent_hook.install(settings)


def call(tool: str, agent_id: str | None = None, **tool_input) -> dict:
    event = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}
    return {**event, "agent_id": agent_id} if agent_id else event


def reason(out: dict | None) -> str | None:
    return out["hookSpecificOutput"]["permissionDecisionReason"] if out else None


def test_main_session_gets_two_counted_calls_per_prompt(tmp_path):
    def run(event):
        return agent_hook.handle(event, tmp_path, main=True)

    assert run(call("Read", file_path="/x")) is None
    assert run(call("Bash", command="ls")) is None
    assert "main limit: 2 tool calls" in reason(run(call("Grep", pattern="x")))
    assert run(call("Read")) is not None  # still over
    # exempt tools pass and are not counted
    for tool in ("Agent", "SendMessage", "TaskStop", "ToolSearch"):
        assert run(call(tool, description="d", prompt="p")) is None
    assert run(call("Bash", command='hub-notify "<b>hi; there</b>" 12')) is None
    # a new prompt resets the count
    assert run({"hook_event_name": "UserPromptSubmit", "prompt": "hi"}) is None
    assert run(call("Read")) is None
    assert run(call("Read")) is None
    assert run(call("Read")) is not None
    assert agent_hook.status(None, tmp_path)["main_overruns"] == 3


def test_edit_tools_always_denied_in_main(tmp_path):
    for tool in ("Edit", "Write", "NotebookEdit"):
        out = agent_hook.handle(call(tool, file_path="/x"), tmp_path, main=True)
        assert "no " + tool in reason(out)
    # denied edits do not use up the two calls
    assert agent_hook.handle(call("Read"), tmp_path, main=True) is None


def test_subagent_and_other_sessions_pass_through(tmp_path):
    for _ in range(5):
        assert agent_hook.handle(call("Edit", agent_id="a1"), tmp_path, main=True) is None
        assert agent_hook.handle(call("Read", agent_id="a1"), tmp_path, main=True) is None
        assert agent_hook.handle(call("Write"), tmp_path) is None  # not the main session
    assert not (tmp_path / agent_hook.MAIN_FILE).exists()


def test_hub_only_bash():
    yes = [
        "hub-notify '<b>x</b>' 5",
        'export PATH="/a/bin:$PATH"; hub-status "working" && hub-react 5 ok',
        "/a/bin/hub-send t 'run task node:update'\nhub-thread 4",
    ]
    no = [
        "ls",
        "hub-notify x | tee y",
        "hub-notify x; rm -rf y",
        "hub-notify $(cat y)",
        "hub-notify x > out",
        "export PATH=/a; ls",
        "export PATH=/a",
        "hub-notify 'unclosed",
    ]
    assert all(agent_hook.hub_only(c) for c in yes)
    assert not any(agent_hook.hub_only(c) for c in no)


def test_request_tags_win_until_the_next_prompt(tmp_path):
    (tmp_path / agent_hook.FILE).write_text(json.dumps(SUB))

    def run(event):
        return agent_hook.handle(event, tmp_path, main=True)

    line = "[web] [#w7] [thread t3: Tax] [model fable] [effort low] fix [effort max] it"
    assert agent_hook.request_run(line) == {"model": "fable", "effort": "low"}
    assert agent_hook.request_run("[web] [#w7] say [model opus]") == {}
    assert agent_hook.request_run("[scheduled] x [model opus]") == {}
    # the node puts the run tags first: a bracketed thread title or context cannot hide them
    msg = {"id": 7, "text": "go", "thread": {"id": 3, "title": "Fix [x]"}, "run": {"model": "opus"}}
    msg["context"] = "[context t3: note: see [w5] ↵ me 09:58: [link] here] "
    msg["run"]["effort"] = "high"
    bracketed = "[web] " + format_inbound(msg)
    assert bracketed.startswith("[web] [#w7] [model opus] [effort high] [thread t3: Fix [x]]")
    assert agent_hook.request_run(bracketed) == {"model": "opus", "effort": "high"}
    run({"hook_event_name": "UserPromptSubmit", "prompt": line})
    out = run(call("Agent", **spawn(model="opus", effort="high")))
    assert out["hookSpecificOutput"]["updatedInput"] == spawn(model="fable", effort="low")
    # only effort tagged: the model stays the Subagents one
    run({"hook_event_name": "UserPromptSubmit", "prompt": "[web] [#w8] [effort medium] go"})
    out = run(call("Agent", **spawn()))
    assert out["hookSpecificOutput"]["updatedInput"] == spawn(model="opus", effort="medium")
    # the next untagged message: back to the Subagents setting
    run({"hook_event_name": "UserPromptSubmit", "prompt": "[web] [#w9] go"})
    out = run(call("Agent", **spawn(model="fable", effort="low")))
    assert out["hookSpecificOutput"]["updatedInput"] == spawn(model="opus", effort="high")


def test_hub_only_allows_quoted_heredocs():
    cat = "hub-notify \"$(cat <<'EOF'\n<b>hi</b> $x; a | b\nEOF\n)\" 12"
    assert agent_hook.hub_only(cat)
    assert agent_hook.hub_only("hub-notify --file - 12 <<'EOF'\na | b\nEOF")
    assert agent_hook.hub_only("hub-react 1 x; " + cat + " --done c3")
    # an unquoted delimiter expands the body; anything after the heredoc still counts
    assert not agent_hook.hub_only('hub-notify "$(cat <<EOF\n$(rm x)\nEOF\n)" 12')
    assert not agent_hook.hub_only(cat + "; rm -rf /tmp/x")
    assert not agent_hook.hub_only("cat <<'EOF'\nx\nEOF")


def test_rules_reads_are_not_counted(tmp_path):
    def run(event):
        return agent_hook.handle(event, tmp_path, main=True)

    for name in ("/a/assistant/rules.md", "/a/assistant/rules.local.md"):
        assert run(call("Read", file_path=name, offset=200)) is None
    assert run(call("Read", file_path="/x")) is None
    assert run(call("Read", file_path="/y")) is None
    assert run(call("Read", file_path="/a/assistant/rules.md")) is None  # still free
    assert run(call("Read", file_path="/z")) is not None


def spawns(directory) -> list[dict]:
    path = directory / agent_hook.SPAWNS_FILE
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_each_spawn_logs_one_line(tmp_path, monkeypatch):
    agent_hook.save(tmp_path, "opus", "high")
    agent_hook.handle(call("Agent", **spawn(model="haiku", effort="low")), tmp_path, 50)
    agent_hook.handle(call("Bash", command="ls"), tmp_path)
    agent_hook.handle(call("Agent", **spawn(model="opus", effort="high")), tmp_path, 60)
    assert spawns(tmp_path) == [
        {"ts": 50, "word": "Fix", "model": "haiku", "effort": "low", "new_model": "opus"}
        | {"new_effort": "high", "source": "settings"},
        {"ts": 60, "word": "Fix", "model": "opus", "effort": "high", "new_model": "opus"}
        | {"new_effort": "high", "source": "settings"},
    ]
    # past the size limit only the last lines stay
    monkeypatch.setattr(agent_hook, "SPAWNS_BYTES", 10)
    monkeypatch.setattr(agent_hook, "SPAWNS_KEEP", 2)
    agent_hook.handle(call("Agent", **spawn()), tmp_path, 70)
    assert [s["ts"] for s in spawns(tmp_path)] == [60, 70]


def test_spawn_log_sources(tmp_path):
    agent_hook.save(tmp_path, "opus", "high")
    agent_hook.write_json(tmp_path / agent_hook.JOBS_FILE, JOBS)
    job = spawn(description="mail-watch run", model="opus", effort="high")
    agent_hook.handle(call("Agent", **job), tmp_path)
    light = spawn(description="Sort Inbox", model="haiku", effort="medium")
    agent_hook.handle(call("Agent", **light), tmp_path)
    prompt = {"hook_event_name": "UserPromptSubmit", "prompt": "[web] [#w1] [model fable] x"}
    agent_hook.handle(prompt, tmp_path, main=True)
    agent_hook.handle(call("Agent", **spawn()), tmp_path, main=True)
    got = [(s["word"], s["new_model"], s["new_effort"], s["source"]) for s in spawns(tmp_path)]
    assert got == [
        ("mail-watch", "sonnet", "medium", "job"),
        ("Sort", "haiku", "medium", "light"),
        ("Fix", "fable", "high", "request"),
    ]


def test_denied_spawn_logs_nothing(tmp_path):
    agent_hook.save(tmp_path, None, "high", 1)
    agent_hook.handle({"hook_event_name": "SubagentStart", "agent_id": "a"}, tmp_path, 1000)
    out = agent_hook.handle(call("Agent", **spawn()), tmp_path, 1001)
    assert out and out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert spawns(tmp_path) == []


def test_spawn_log_error_keeps_the_spawn(tmp_path):
    agent_hook.save(tmp_path, "opus", "high")
    (tmp_path / agent_hook.SPAWNS_FILE).mkdir()  # opening it to append fails
    out = agent_hook.handle(call("Agent", **spawn(effort="low")), tmp_path)
    assert out and out["hookSpecificOutput"]["updatedInput"] == spawn(model="opus", effort="high")


def test_hub_progress_gets_the_subagent_description(tmp_path):
    main = tmp_path / "sess.jsonl"
    spawn = {"toolUseResult": {"agentId": "a1", "description": "Restart leanline demo"}}
    main.write_text('{"x": 1}\n' + json.dumps(spawn, separators=(",", ":")) + "\n{}\n")
    ev = {
        "hook_event_name": "PreToolUse",
        "tool_name": "Bash",
        "agent_id": "a1",
        "transcript_path": str(main),
        "tool_input": {"command": 'hub-progress w5 "built; next: x"', "description": "d"},
    }
    out = agent_hook.handle(ev, tmp_path)["hookSpecificOutput"]["updatedInput"]
    assert out == {
        "command": "export AGENT_HUB_WORKER_NAME='Restart leanline demo'; "
        'hub-progress w5 "built; next: x"',
        "description": "d",
    }
    # cached per agent id, and meta.json wins when present
    assert json.loads((tmp_path / "agent-names.json").read_text()) == {
        "a1": "Restart leanline demo"
    }
    (tmp_path / "sess" / "subagents").mkdir(parents=True)
    (tmp_path / "sess" / "subagents" / "agent-a2.meta.json").write_text('{"description": "Fix it"}')
    out = agent_hook.handle({**ev, "agent_id": "a2"}, tmp_path)["hookSpecificOutput"]
    assert out["updatedInput"]["command"].startswith("export AGENT_HUB_WORKER_NAME='Fix it'; ")
    # left alone: other commands, an explicit name, the main session, an unknown agent
    assert agent_hook.handle({**ev, "tool_input": {"command": "ls"}}, tmp_path) is None
    named = {"command": 'hub-progress w5 "x" --name me'}
    assert agent_hook.handle({**ev, "tool_input": named}, tmp_path) is None
    assert agent_hook.handle({**ev, "agent_id": None}, tmp_path) is None
    assert agent_hook.handle({**ev, "agent_id": "zz"}, tmp_path) is None
