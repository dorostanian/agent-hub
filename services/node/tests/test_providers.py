import asyncio
import json
import shlex

import httpx

from node import providers, restart, tmux
from node.config import Config
from node.main import Node


def test_codex_resume_preserves_config_and_drops_boot_prompt():
    args = restart.resume_argv(
        [
            "env",
            "CODEX_HOME=/tmp/codex",
            "/bin/codex",
            "-c",
            'model_reasoning_effort="high"',
            "-m",
            "custom-model",
            "--no-alt-screen",
            "original prompt",
        ],
        "claude-session-id",
        "back",
    )
    assert args == [
        "env",
        "CODEX_HOME=/tmp/codex",
        "/bin/codex",
        "-c",
        'model_reasoning_effort="high"',
        "-m",
        "custom-model",
        "--no-alt-screen",
        "resume",
        "--last",
        "back",
    ]
    resumed = restart.resume_argv(args, None, "again")
    assert resumed.count("resume") == 1 and resumed[-1] == "again"
    assert "back" not in resumed


def test_codex_pane_and_input():
    pane = (
        ">_ OpenAI Codex\n\n• Working (2s • esc to interrupt)\n\n"
        "› [web] hello\n\n  model medium · /work\n"
    )
    assert tmux.provider(pane) == "codex"
    assert tmux.master_state(pane) == "busy"
    assert tmux.input_line(pane) == "[web] hello"
    assert "[web]" not in "\n".join(tmux._chat_lines(pane))
    assert tmux.master_state("› Ask Codex to do anything\n\n  model · /work") == "idle"


def test_switch_and_restore_provider(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "source"))
    calls, requests = [], []
    start = {"command": 'claude --model opus "boot prompt"'}
    monkeypatch.setattr(providers, "binary", lambda name: "/bin/" + name)
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/work", start["command"]))
    monkeypatch.setattr(tmux, "children", lambda pid: [])
    monkeypatch.setattr(tmux, "capture", lambda target: "")
    monkeypatch.setattr(restart, "session_id", lambda *args: "claude-id")

    def respawn(target, cwd, command):
        calls.append(shlex.split(command))
        start["command"] = command

    monkeypatch.setattr(tmux, "respawn", respawn)

    def handler(req):
        requests.append(req)
        return httpx.Response(200, json={"prefs": {}})

    node = Node(
        Config(name="test", hub_url="http://hub", assistant_dir=tmp_path),
        httpx.AsyncClient(base_url="http://hub", transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(node, "spawn", lambda coro: coro.close())
    monkeypatch.setattr("node.info.cli_version", lambda binary: "test")
    asyncio.run(node.handle({"cmd": "provider", "provider": "codex"}))
    assert "/bin/codex" in calls[-1]
    assert f"CODEX_HOME={tmp_path / ".codex"}" in calls[-1]
    assert "--no-daemon" in calls[-1]
    assert providers.load(tmp_path)["active"] == "codex"
    assert node.capabilities()["agent"] == "codex"
    assert not node.capabilities()["account"]
    assert node.session_file() is None
    asyncio.run(node.handle({"cmd": "provider", "provider": "claude"}))
    assert calls[-1][:3] == ["claude", "--model", "opus"]
    assert calls[-1][-3:-1] == ["--resume", "claude-id"]
    assert providers.load(tmp_path)["active"] == "claude"


def test_missing_provider_does_not_stop_session(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "binary", lambda name: "")
    messages = []

    def handler(req):
        messages.append(json.loads(req.content))
        return httpx.Response(200)

    node = Node(
        Config(name="test", hub_url="http://hub", assistant_dir=tmp_path),
        httpx.AsyncClient(base_url="http://hub", transport=httpx.MockTransport(handler)),
    )
    asyncio.run(node.switch_provider("codex"))
    assert "not installed" in messages[0]["html"]
    assert not (tmp_path / "provider-state.json").exists()


def test_codex_home_shares_login_but_not_conversation_history(tmp_path, monkeypatch):
    source = tmp_path / "user-codex"
    source.mkdir()
    (source / "config.toml").write_text('model = "custom-model"\n')
    (source / "auth.json").write_text("{}")
    (source / "sessions").mkdir()
    (source / "sessions" / "unrelated.jsonl").write_text("unrelated")
    monkeypatch.setenv("CODEX_HOME", str(source))
    monkeypatch.setattr(providers, "binary", lambda name: "/opt/bin/codex")
    directory = tmp_path / "assistant"
    args = providers.command("codex", directory)
    home = directory / ".codex"
    assert f"CODEX_HOME={home}" in args
    assert "--no-daemon" in args
    assert (home / "auth.json").is_symlink()
    assert (home / "config.toml").read_text() == (source / "config.toml").read_text()
    assert not (home / "config.toml").is_symlink()
    assert not (home / "sessions").exists()
    (home / "config.toml").write_text('model = "other-model"\n')
    providers.command("codex", directory)
    assert "other-model" in (home / "config.toml").read_text()
    assert "custom-model" in (source / "config.toml").read_text()
    resumed = restart.resume_argv(args, None)
    assert f"CODEX_HOME={home}" in resumed and "--no-daemon" in resumed


def test_codex_model_settings_replace_flags_and_preserve_isolation():
    argv = [
        "env",
        "CODEX_HOME=/hub/.codex",
        "/bin/codex",
        "--no-daemon",
        "--model",
        "old-model",
        "-c",
        'model_reasoning_effort="medium"',
        "-c",
        "sandbox_workspace_write.network_access=true",
        "resume",
        "--last",
        "hello",
    ]
    got = providers.codex_options(argv, providers.CODEX_DEFAULTS)
    assert got[:3] == argv[:3]
    assert got[-3:] == ["resume", "--last", "hello"]
    assert "--no-daemon" in got
    assert "sandbox_workspace_write.network_access=true" in got
    assert "old-model" not in got
    assert 'model_reasoning_effort="medium"' not in got
    assert got[got.index("--model") + 1] == "gpt-6-luna"
    assert 'agents.default_subagent_model="gpt-6.1-sol"' in got
    assert 'agents.default_subagent_reasoning_effort="xhigh"' in got
    assert providers.codex_options(got, providers.CODEX_DEFAULTS) == got


def test_codex_effort_and_models_apply_together(tmp_path, monkeypatch):
    start = 'env CODEX_HOME=/isolated /bin/codex --no-daemon "boot"'
    calls = []
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/work", start))
    monkeypatch.setattr(tmux, "respawn", lambda *args: calls.append(shlex.split(args[-1])))
    node = Node(Config(name="test", hub_url="http://hub", assistant_dir=tmp_path))
    monkeypatch.setattr(node, "spawn", lambda coro: coro.close())
    payload = {
        "cmd": "effort",
        "main": "low",
        "agents": "high",
        "codex": {"main": "gpt-6-luna", "agents": "gpt-6-astra"},
    }
    asyncio.run(node.handle(payload))
    assert len(calls) == 1
    assert 'agents.default_subagent_model="gpt-6-astra"' in calls[0]
    assert 'agents.default_subagent_reasoning_effort="high"' in calls[0]
    assert 'model_reasoning_effort="low"' in calls[0]
    assert "CODEX_HOME=/isolated" in calls[0]
    state = providers.load(tmp_path)
    assert state["codex_applied"]["main_model"] == "gpt-6-luna"
    assert state["codex_applied"]["agents_model"] == "gpt-6-astra"
    asyncio.run(node.handle(payload))
    assert len(calls) == 1


# the BMW launcher's start command as tmux shows it (quoted as one string)
WRAPPED = (
    r""""zsh -ic 'exec claude --dangerously-skip-permissions  \"$0\"' 'Read ~/.bmw/"""
    r'''assistant.md. Then send a short \"online\" message with hub-notify.'"'''
)


def test_command_provider_sees_through_a_shell_wrapper():
    assert providers.command_provider(WRAPPED) == "claude"
    opencode = "zsh -ic 'exec opencode -m model --prompt \"$0\"' 'boot'"
    assert providers.command_provider(opencode) == "opencode"
    assert providers.command_provider("bash -lc 'exec /bin/copilot --yolo'") == "copilot"
    assert providers.command_provider('env CODEX_HOME=/x /bin/codex "boot"') == "codex"
    assert providers.command_provider("zsh") is None


def test_wrapped_claude_is_not_read_as_codex(tmp_path, monkeypatch):
    # Claude Code shows a subagent's message as "› Message from @...", Codex's prompt marker
    pane = "› Message from @general-purpose (ctrl+o to expand)\n────\n❯ \n────"
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/work", WRAPPED))
    monkeypatch.setattr(tmux, "capture", lambda target: pane)
    node = Node(Config(name="test", hub_url="http://hub", assistant_dir=tmp_path))
    assert tmux.provider(pane) == "claude"
    assert node.provider() == "claude"
    assert tmux.provider("› Message from @x\n\n  gpt-6-luna medium · /work") == "codex"


def test_resume_keeps_a_shell_wrapped_start_in_its_shell():
    argv = restart.start_argv(WRAPPED)
    assert restart.agent_name(argv) == "claude"
    assert restart.agent_argv(argv)[:2] == ["claude", "--dangerously-skip-permissions"]
    resumed = restart.resume_argv(argv, "sid")
    assert resumed == [
        "zsh",
        "-ic",
        'exec "$0" "$@"',
        "claude",
        "--dangerously-skip-permissions",
        "--resume",
        "sid",
        restart.PROMPT,
    ]
    # the rewrapped command resumes the same way again
    again = restart.start_argv(shlex.join(resumed))
    assert restart.agent_argv(again) == resumed[3:]
    assert restart.resume_argv(again, "sid") == resumed
    assert restart.shell_wrapper(["zsh"]) is None
    assert restart.shell_wrapper(["bash", "-lc", "echo hi"]) is None


def test_switch_from_a_shell_wrapped_claude_to_copilot_and_back(tmp_path, monkeypatch):
    calls, messages = [], []
    start = {"command": WRAPPED}
    monkeypatch.setattr(providers, "binary", lambda name: "/bin/" + name)
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/work", start["command"]))
    monkeypatch.setattr(tmux, "children", lambda pid: [])
    monkeypatch.setattr(tmux, "capture", lambda target: "")
    monkeypatch.setattr(restart, "session_id", lambda *args: "claude-id")
    monkeypatch.setattr("node.info.cli_version", lambda binary: "test")

    def respawn(target, cwd, command):
        calls.append(shlex.split(command))
        start["command"] = command

    def handler(req):
        if req.url.path == "/messages":
            messages.append(json.loads(req.content)["html"])
        return httpx.Response(200, json={"prefs": {}})

    monkeypatch.setattr(tmux, "respawn", respawn)
    node = Node(
        Config(name="test", hub_url="http://hub", assistant_dir=tmp_path),
        httpx.AsyncClient(base_url="http://hub", transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(node, "spawn", lambda coro: coro.close())
    asyncio.run(node.switch_provider("copilot"))
    assert messages == []
    assert "/bin/copilot" in calls[-1]
    assert providers.load(tmp_path)["active"] == "copilot"
    asyncio.run(node.switch_provider("claude"))
    assert messages == []
    assert calls[-1][:4] == ["zsh", "-ic", 'exec "$0" "$@"', "claude"]
    assert calls[-1][-3:-1] == ["--resume", "claude-id"]


def test_knowledge_for_any_provider_with_a_memory_dir(tmp_path, monkeypatch):
    """The facts are plain .md files: every provider uses them through hub-knowledge."""
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/work", "/bin/copilot"))
    monkeypatch.setattr(providers, "binary", lambda name: "/bin/" + name)
    monkeypatch.setattr("node.info.cli_version", lambda binary: "test")
    memory = tmp_path / "memory"
    cfg = Config(
        name="test",
        hub_url="http://hub",
        assistant_dir=tmp_path,
        memory_dir=memory,
        knowledge_dir=tmp_path / "proposals",
    )
    node = Node(cfg)
    assert node.capabilities()["knowledge"] is False  # no memory dir on this host
    memory.mkdir()
    caps = node.capabilities()
    assert caps["agent"] == "copilot" and caps["knowledge"] is True
