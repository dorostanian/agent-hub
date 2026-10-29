"""Settings snapshot on the node. Commands (agent CLI, git, launchctl) and tmux are faked; the
conftest guard fails any real call."""

import asyncio
import json
import plistlib
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from node import info, tmux
from node.config import Config
from node.main import Node, expired

AUTH = {
    "loggedIn": True,
    "authMethod": "claude.ai",
    "apiProvider": "firstParty",
    "email": "me@example.com",
    "orgId": "org-1",
    "orgName": "Example",
    "subscriptionType": "team",
    "accessToken": "sk-ant-oat-secret",
}
CLAUDE_JSON = {
    "oauthAccount": {
        "displayName": "Me",
        "organizationName": "Example",
        "billingType": "stripe_subscription",
        "seatTier": "premium",
        "hasExtraUsageEnabled": True,
        "accountUuid": "uuid-secret",
        "emailAddress": "me@example.com",
    },
    "mcpServers": {
        "gist": {"type": "http", "url": "https://kb/mcp", "headersHelper": "op read x"},
        "op": {"command": "npx", "args": ["-y", "op-mcp"], "env": {"TOKEN": "secret-env"}},
    },
    "projects": {
        "/w": {
            "mcpServers": {"local1": {"type": "sse", "url": "http://x/sse"}},
            "enabledMcpServers": ["computer-use"],
            "disabledMcpServers": ["noisy"],
            "enabledMcpjsonServers": [],
            "disabledMcpjsonServers": ["proj2"],
        }
    },
}
USAGE_TEXT = """You are currently using your subscription to power your Claude Code usage

Current session: 46% used · resets Oct 29 at 11:30am (Europe/Amsterdam)
Current week (all models): 28% used · resets Nov 2 at 10pm (Europe/Amsterdam)
Current week (Fable): 0% used

What's contributing to your usage?
  99%  Give "general-purpose" subagents a cheaper model
"""
MCP_LIST = """Checking MCP server health...

gist: https://kb.example/mcp (HTTP) - ✓ Connected
op: npx -y op-mcp --token abc - ✗ Failed to connect
claude.ai Gmail: https://gmail.mcp.claude.com/mcp - ! Needs authentication
odd: cmd - weird https://leak.example/x
"""
LAUNCHCTL = """gui/501/com.agent-hub.assistant-brief = {
	active count = 0
	path = /Users/x/Library/LaunchAgents/com.agent-hub.assistant-brief.plist
	state = not running
	environment = {
		SECRET_TOKEN => abc
	}
	runs = 3
	last exit code = 0
}
"""


class Fake:
    """Records commands and answers by their first words."""

    def __init__(self, answers: dict[str, tuple[int, str]]):
        self.answers = answers
        self.calls: list[dict] = []

    def __call__(self, args, cwd=None, timeout=20, path_extra=""):
        self.calls.append({"args": args, "cwd": cwd, "timeout": timeout, "path_extra": path_extra})
        line = " ".join(args)
        for key, answer in self.answers.items():
            if key in line:
                return answer
        return 1, ""


@pytest.fixture
def fake(monkeypatch):
    def install(answers):
        f = Fake(answers)
        monkeypatch.setattr(info, "run", f)
        return f

    return install


def test_guard_blocks_real_commands():
    with pytest.raises(RuntimeError):
        info.run(["claude", "--version"])
    with pytest.raises(RuntimeError):
        tmux.capture("claude:")


def test_assistant_env_reads_only_needed_keys(tmp_path, monkeypatch):
    monkeypatch.delenv("ASSISTANT_CWD", raising=False)
    monkeypatch.delenv("COMPACT_AT", raising=False)
    monkeypatch.setenv("HOME", "/Users/x")
    env = tmp_path / "assistant.env"
    env.write_text(
        "# comment\n"
        'ASSISTANT_CWD="${ASSISTANT_CWD:-$HOME/work}"\n'
        "COMPACT_AT=150000  # rule\n"
        "AGENT_CMD='claude --secret'\n"
        '[ -n "$X" ] || AGENT_CMD=y\n'
    )
    assert info.assistant_env(env) == {"ASSISTANT_CWD": "/Users/x/work", "COMPACT_AT": "150000"}
    monkeypatch.setenv("COMPACT_AT", "90000")
    assert info.assistant_env(env)["COMPACT_AT"] == "90000"
    assert info.assistant_env(None)["COMPACT_AT"] == "90000"
    monkeypatch.delenv("COMPACT_AT")
    assert info.assistant_env(tmp_path / "missing")["COMPACT_AT"] == "120000"


def test_account_allowlists_and_detects_login(tmp_path, fake):
    cj = tmp_path / "claude.json"
    cj.write_text(json.dumps(CLAUDE_JSON))
    f = fake({"auth status": (0, json.dumps(AUTH))})
    got = info.account("/bin/claude", cj, "❯ ")
    assert f.calls[0]["args"] == ["/bin/claude", "auth", "status", "--json"]
    assert got == {
        "loggedIn": True,
        "authMethod": "claude.ai",
        "apiProvider": "firstParty",
        "email": "me@example.com",
        "orgName": "Example",
        "subscriptionType": "team",
        "oauth": {
            "displayName": "Me",
            "organizationName": "Example",
            "billingType": "stripe_subscription",
            "seatTier": "premium",
            "hasExtraUsageEnabled": True,
        },
        "needs_login": False,
    }
    assert "secret" not in json.dumps(got)
    pane = "API Error: 401 · OAuth token has expired. Please run /login\n❯ "
    assert info.account("/bin/claude", cj, pane)["needs_login"] is True
    fake({"auth status": (1, json.dumps({"loggedIn": False}))})
    assert info.account("/bin/claude", cj, "")["needs_login"] is True
    fake({})
    broken = info.account("/bin/claude", None, "")
    assert broken == {"error": "claude auth status failed", "needs_login": False}


def test_parse_usage():
    got = info.parse_usage(USAGE_TEXT)
    assert got["plan"].startswith("You are currently using your subscription")
    assert got["limits"] == [
        {"label": "Current session", "pct": 46, "resets": "Oct 29 at 11:30am (Europe/Amsterdam)"},
        {
            "label": "Current week (all models)",
            "pct": 28,
            "resets": "Nov 2 at 10pm (Europe/Amsterdam)",
        },
        {"label": "Current week (Fable)", "pct": 0, "resets": None},
    ]


def test_usage_probe_runs_from_probe_dir_at_most_every_15_min(tmp_path, fake):
    f = fake({"/usage": (0, json.dumps({"type": "result", "result": USAGE_TEXT}))})
    probe = info.UsageProbe()
    first = probe.get("/bin/claude", tmp_path / "probe")
    second = probe.get("/bin/claude", tmp_path / "probe")
    assert first == second and first["limits"][0]["pct"] == 46 and first["measured_at"]
    [call] = f.calls
    assert call["cwd"] == tmp_path / "probe" and (tmp_path / "probe").is_dir()
    assert call["args"] == [
        "/bin/claude",
        "-p",
        "/usage",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--output-format",
        "json",
    ]
    probe.every = 0
    probe.get("/bin/claude", tmp_path / "probe")
    assert len(f.calls) == 2
    fake({})
    assert info.UsageProbe().get("/bin/claude", tmp_path / "probe")["error"]


def test_connectors_names_and_types_only(tmp_path):
    cj = tmp_path / "claude.json"
    cj.write_text(
        json.dumps({**CLAUDE_JSON, "projects": {str(tmp_path): CLAUDE_JSON["projects"]["/w"]}})
    )
    (tmp_path / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"proj1": {"command": "uvx", "args": ["x"]}, "proj2": {}}})
    )
    got = info.connectors(cj, tmp_path)
    assert got["servers"] == [
        {"name": "gist", "scope": "user", "type": "http"},
        {"name": "op", "scope": "user", "type": "stdio"},
        {"name": "local1", "scope": "local", "type": "sse"},
        {"name": "proj1", "scope": "project", "type": "stdio"},
        {"name": "proj2", "scope": "project", "type": "unknown"},
    ]
    assert got["enabled"] == ["computer-use"] and got["disabled"] == ["noisy"]
    assert got["disabled_mcpjson"] == ["proj2"] and got["enabled_mcpjson"] == []
    text = json.dumps(got)
    for leak in ("https://", "npx", "op read", "secret-env", "uvx"):
        assert leak not in text
    assert info.connectors(None, tmp_path / "none")["servers"] == []


def test_mcp_list_keeps_name_and_status_only(tmp_path, fake):
    assert info.parse_mcp_list(MCP_LIST) == [
        {"name": "gist", "status": "connected", "label": "Connected"},
        {"name": "op", "status": "failed", "label": "Failed to connect"},
        {"name": "claude.ai Gmail", "status": "needs_auth", "label": "! Needs authentication"},
        {"name": "odd", "status": "unknown", "label": "unknown"},
    ]
    f = fake({"mcp list": (0, MCP_LIST)})
    got = info.mcp_live("/opt/nvm/bin/claude", tmp_path)
    assert [s["name"] for s in got["servers"]] == ["gist", "op", "claude.ai Gmail", "odd"]
    [call] = f.calls
    assert call["cwd"] == tmp_path and call["timeout"] == 60
    assert call["path_extra"] == "/opt/nvm/bin"
    assert "https://" not in json.dumps(got) and "abc" not in json.dumps(got)
    fake({"mcp list": (127, "")})
    assert info.mcp_live("claude", tmp_path)["error"]


def write_session(tmp_path, rows):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "s1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_host_reads_model_context_and_compact(tmp_path):
    usage = {
        "input_tokens": 10,
        "cache_creation_input_tokens": 200,
        "cache_read_input_tokens": 5000,
    }
    write_session(
        tmp_path / "proj",
        [
            {"type": "assistant", "message": {"model": "claude-opus-5-5", "usage": usage}},
            {"type": "assistant", "message": {"model": "<synthetic>"}},
            {"type": "assistant", "message": {"usage": usage, "output_config": {}}},
            {"type": "user", "isCompactSummary": True, "message": {"content": "summary"}},
        ],
    )
    env = {"ASSISTANT_CWD": "/w", "COMPACT_AT": "120000"}
    got = info.host(tmp_path / "proj", env, "Personal", "claude:", "❯ ")
    assert got == {
        "description": "Personal",
        "agent": "claude",
        "tmux_target": "claude:",
        "cwd": "/w",
        "model": "claude-opus-5-5",
        "context_tokens": 0,
        "compact_at": 120000,
        "effort": None,
    }
    write_session(
        tmp_path / "proj",
        [{"type": "assistant", "message": {"model": "m2", "usage": usage}}],
    )
    assert info.host(tmp_path / "proj", env, "", "c:", "")["context_tokens"] == 5210
    assert info.host(tmp_path / "nope", {}, "", "c:", "")["model"] is None


def plist(path, label, **extra):
    path.write_bytes(plistlib.dumps({"Label": label, **extra}))


def test_schedules_from_plists_and_launchctl(tmp_path, fake):
    la = tmp_path / "LaunchAgents"
    la.mkdir()
    prompt = ["/bin/bash", "/r/assistant/bin/assistant-prompt"]
    plist(
        la / "com.agent-hub.assistant-brief.plist",
        "com.agent-hub.assistant-brief",
        ProgramArguments=[*prompt, "[scheduled] morning brief"],
        StartCalendarInterval={"Hour": 8, "Minute": 0},
    )
    plist(
        la / "com.agent-hub.assistant-checkin.plist",
        "com.agent-hub.assistant-checkin",
        ProgramArguments=[*prompt, "[scheduled] check-in"],
        StartCalendarInterval=[{"Hour": 11, "Minute": 0}, {"Hour": 14, "Minute": 5, "Weekday": 1}],
    )
    plist(
        la / "com.agent-hub.assistant-mailwatch.plist",
        "com.agent-hub.assistant-mailwatch",
        StartCalendarInterval={"Minute": 30},
    )
    plist(
        la / "com.agent-hub.assistant-session.plist",
        "com.agent-hub.assistant-session",
        StartInterval=300,
    )
    plist(la / "com.agent-hub.node.plist", "com.agent-hub.node")
    (la / "com.agent-hub.assistant-broken.plist").write_text("not a plist")
    f = fake({"assistant-brief": (0, LAUNCHCTL)})
    jobs = {j["job"]: j for j in info.schedules(la)["jobs"]}
    assert set(jobs) == {"brief", "checkin", "mailwatch", "session"}
    assert jobs["brief"] == {
        "job": "brief",
        "label": "com.agent-hub.assistant-brief",
        "times": ["08:00"],
        "interval": None,
        "keep_alive": False,
        "prompt": "[scheduled] morning brief",
        "runnable": True,
        "loaded": True,
        "state": "not running",
        "runs": 3,
        "last_exit": "0",
    }
    assert jobs["checkin"]["times"] == ["11:00", "Mon 14:05"]
    assert jobs["mailwatch"]["times"] == ["hourly :30"] and jobs["mailwatch"]["prompt"] is None
    assert jobs["session"]["interval"] == 300 and jobs["session"]["runnable"] is False
    assert jobs["session"]["loaded"] is False
    assert "SECRET" not in json.dumps(jobs)
    assert all(c["args"][:2] == ["launchctl", "print"] for c in f.calls)


def test_kickstart_only_allowlisted_jobs(fake):
    f = fake({"kickstart": (0, "")})
    assert info.kickstart("brief") is True
    for job in ("session", "compact", "caffeinate", "brief; rm -rf ~", "../node"):
        assert info.kickstart(job) is False
    [call] = f.calls
    assert call["args"][:2] == ["launchctl", "kickstart"]
    assert call["args"][2].endswith("/com.agent-hub.assistant-brief")


def test_rules_with_git_state(tmp_path, fake):
    (tmp_path / "rules.md").write_text("# Always-on assistant\n")
    (tmp_path / "rules.local.md").write_text("people: x\n")
    f = fake(
        {
            "rev-parse": (0, "ec05264\n"),
            "status --porcelain": (0, " M rules.md\n"),
            "rev-list": (0, "1\t2\n"),
        }
    )
    got = info.rules(tmp_path)
    assert got == {
        "shared": {
            "text": "# Always-on assistant\n",
            "sha": "ec05264",
            "dirty": True,
            "ahead": 1,
            "behind": 2,
        },
        "local": {"exists": True, "bytes": 10},
        "local_text": "people: x\n",
    }
    assert all(c["args"][:3] == ["git", "-C", str(tmp_path)] for c in f.calls)
    (tmp_path / "rules.local.md").unlink()
    fake({"rev-parse": (0, "abc\n"), "status --porcelain": (0, "")})
    got = info.rules(tmp_path)
    assert got["shared"]["dirty"] is False and got["shared"]["ahead"] is None
    assert got["local"] == {"exists": False, "bytes": 0} and got["local_text"] is None


def test_expired():
    now = datetime(2026, 10, 29, 10, 0, tzinfo=UTC)
    fresh = {"cmd": "info", "ttl": 120, "at": "2026-10-29T09:59:00Z"}
    assert not expired(fresh, now)
    assert expired({**fresh, "at": "2026-10-29T09:57:59Z"}, now)
    assert not expired({"cmd": "deliver"}, now) and not expired({**fresh, "at": "bad"}, now)


# Node integration


def make_node(tmp_path, handler, **cfg) -> Node:
    c = Config(name="n1", hub_url="http://hub", tmux_target="info-test:", **cfg)
    c.commands_file = tmp_path / "commands.json"
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    return Node(c, client)


@pytest.fixture
def pane(monkeypatch):
    monkeypatch.setattr(tmux, "capture", lambda target: "out\n────\n❯ \n────")


def full_setup(tmp_path):
    assistant = tmp_path / "assistant"
    assistant.mkdir()
    (assistant / "rules.md").write_text("# rules\n")
    la = tmp_path / "LaunchAgents"
    la.mkdir()
    plist(la / "com.agent-hub.assistant-brief.plist", "com.agent-hub.assistant-brief")
    cj = tmp_path / "claude.json"
    cj.write_text(json.dumps(CLAUDE_JSON))
    (tmp_path / "memory").mkdir()
    return {
        "claude_bin": "/bin/claude",
        "claude_json": cj,
        "assistant_dir": assistant,
        "launch_agents": la,
        "probe_dir": tmp_path / "probe",
        "project_dir": tmp_path,
        "memory_dir": tmp_path / "memory",
        "knowledge_dir": tmp_path / "proposals",
    }


def test_capabilities_and_register(tmp_path, fake, pane):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"prefs": {}})

    fake({"--version": (0, "2.1.312 (Claude Code)\n")})
    node = make_node(tmp_path, handler, **full_setup(tmp_path))
    asyncio.run(node.register())
    assert seen[0]["capabilities"] == {
        "agent": "claude",
        "version": "2.1.312",
        "account": True,
        "mcp": True,
        "model": True,
        "compact": True,
        "schedules": "launchd",
        "rules": True,
        "knowledge": True,
    }
    # a bare host (tests' default config): nothing beyond the transcripts
    bare = make_node(tmp_path, handler)
    caps = bare.capabilities()
    assert caps["account"] is False and caps["schedules"] is None and caps["rules"] is False
    assert caps["knowledge"] is False
    assert caps["version"] is None


def test_info_command_collects_and_pushes_with_req(tmp_path, fake, pane):
    puts = []

    def handler(req):
        if req.method == "PUT":
            puts.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    fake(
        {
            "auth status": (0, json.dumps(AUTH)),
            "/usage": (0, json.dumps({"result": USAGE_TEXT})),
            "mcp list": (0, MCP_LIST),
        }
    )
    node = make_node(tmp_path, handler, **full_setup(tmp_path))
    node.caps = node.capabilities()
    at = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()

    async def go():
        await node.handle(
            {
                "cmd": "info",
                "parts": ["account", "mcp_live", "usage", "bogus"],
                "req": "r1",
                "ttl": 120,
                "at": at,
            }
        )
        await asyncio.gather(*node.tasks)

    asyncio.run(go())
    assert [sorted(p["parts"]) for p in puts] == [["account"], ["mcp_live", "usage"]]
    assert {p["req"] for p in puts} == {"r1"}
    assert puts[0]["parts"]["account"]["email"] == "me@example.com"
    assert puts[1]["parts"]["usage"]["limits"][1]["pct"] == 28


def test_expired_kickstart_ignored_fresh_one_runs(tmp_path, fake, pane):
    puts = []

    def handler(req):
        if req.method == "PUT":
            puts.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    f = fake({"kickstart": (0, ""), "launchctl print": (0, LAUNCHCTL)})
    node = make_node(tmp_path, handler, **full_setup(tmp_path))
    node.caps = node.capabilities()
    f.calls.clear()
    old = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    new = datetime.now(UTC).isoformat()

    async def go(p):
        await node.handle(p)
        await asyncio.gather(*node.tasks)

    asyncio.run(go({"cmd": "kickstart", "job": "brief", "req": "r0", "ttl": 120, "at": old}))
    assert f.calls == [] and puts == []
    asyncio.run(go({"cmd": "kickstart", "job": "brief", "req": "r2", "ttl": 120, "at": new}))
    assert [c["args"][1] for c in f.calls] == ["kickstart", "print"]
    [put] = puts
    assert put["req"] == "r2" and put["parts"]["schedules"]["kicked"]["ok"] is True
    assert put["parts"]["schedules"]["jobs"][0]["job"] == "brief"


def test_collect_skips_sections_the_host_does_not_report(tmp_path, pane):
    node = make_node(tmp_path, lambda r: httpx.Response(200, json={}))
    node.caps = node.capabilities()
    for part in ("account", "usage", "connectors", "mcp_live", "schedules", "rules", "knowledge"):
        assert node.collect(part, "") is None
    assert node.collect("host", "")["tmux_target"] == "info-test:"


@pytest.mark.skipif(sys.platform != "darwin", reason="launchd paths")
def test_config_load_points_at_real_sources(monkeypatch):
    from node import config

    monkeypatch.setattr(config, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("NODE_NAME", "x")
    monkeypatch.setenv("HUB_URL", "http://hub")
    monkeypatch.setenv("CLAUDE_BIN", "/opt/claude")
    monkeypatch.setenv("ASSISTANT_CWD", "/Users/x/my.work")
    monkeypatch.delenv("MEMORY_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.delenv("KNOWLEDGE_STATE_DIR", raising=False)
    c = config.load()
    assert c.claude_bin == "/opt/claude" and c.claude_json.name == ".claude.json"
    assert c.assistant_dir.name == "assistant" and c.launch_agents.name == "LaunchAgents"
    assert c.probe_dir.parts[-2:] == ("data", "usage-probe")
    # the agent CLI's memory dir for the session's cwd, unless MEMORY_DIR names one
    assert c.memory_dir.parts[-3:] == ("projects", "-Users-x-my-work", "memory")
    assert c.knowledge_dir.parts[-2:] == ("data", "knowledge")
    # a session started elsewhere names its transcript folder; memory sits next to them
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "~/.claude/projects/-Users-x-other")
    assert config.load().memory_dir == Path.home() / ".claude/projects/-Users-x-other/memory"
    monkeypatch.setenv("MEMORY_DIR", "~/facts")
    assert config.load().memory_dir == Path.home() / "facts"
