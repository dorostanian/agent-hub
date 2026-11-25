"""Settings snapshot on the node. Commands (agent CLI, git, launchctl) and tmux are faked; the
conftest guard fails any real call."""

import asyncio
import json
import plistlib
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from node import connectors, info, later, tmux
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


def test_schedules_compact_outcome_from_its_log(tmp_path, fake):
    la = tmp_path / "LaunchAgents"
    la.mkdir()
    log = tmp_path / "compact.err"
    log.write_text(
        "2026-11-03 18:20:01 compacted: context 124k/120k\n"
        "2026-11-03 18:25:01 skipped: no new activity\n"
        "Traceback (most recent call last): noise\n"
        "2026-11-03 18:30:01 skipped: context 95k/120k below threshold\n"
    )
    plist(
        la / "com.agent-hub.assistant-compact.plist",
        "com.agent-hub.assistant-compact",
        StartInterval=300,
        StandardErrorPath=str(log),
    )
    plist(
        la / "com.agent-hub.assistant-caffeinate.plist",
        "com.agent-hub.assistant-caffeinate",
        StandardErrorPath=str(tmp_path / "missing.err"),
    )
    fake({})
    jobs = {j["job"]: j for j in info.schedules(la)["jobs"]}
    assert jobs["compact"]["last_result"] == {
        "at": "2026-11-03 18:30:01",
        "status": "skipped",
        "reason": "context 95k/120k below threshold",
    }
    assert jobs["compact"]["last_acted"]["status"] == "compacted"
    assert jobs["compact"]["last_acted"]["reason"] == "context 124k/120k"
    assert "last_result" not in jobs["caffeinate"]
    log.write_text("2026-11-03 18:35:01 skipped: not idle\n")
    [j] = [j for j in info.schedules(la)["jobs"] if j["job"] == "compact"]
    assert j["last_result"]["reason"] == "not idle" and "last_acted" not in j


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


def test_capabilities_and_register(tmp_path, fake, pane, monkeypatch):
    monkeypatch.setattr("node.providers.installed", lambda: ["claude", "codex"])
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"prefs": {}})

    fake({"--version": (0, "2.1.312 (Claude Code)\n")})
    node = make_node(tmp_path, handler, **full_setup(tmp_path))
    asyncio.run(node.register())
    assert seen[0]["capabilities"] == {
        "agent": "claude",
        "providers": ["claude", "codex"],
        "version": "2.1.312",
        "account": True,
        "mcp": True,
        "model": True,
        "compact": True,
        "schedules": "launchd",
        "job_settings": True,
        "job_schedule": True,
        "later": False,
        "rules": True,
        "knowledge": True,
        "agent_hook": None,
    }
    # a bare host (tests' default config): nothing beyond the transcripts
    bare = make_node(tmp_path, handler)
    caps = bare.capabilities()
    assert caps["account"] is False and caps["schedules"] is None and caps["rules"] is False
    assert (
        caps["knowledge"] is False
        and caps["job_settings"] is False
        and caps["job_schedule"] is False
    )
    assert caps["version"] is None


def test_info_command_collects_and_pushes_with_req(tmp_path, fake, pane, monkeypatch):
    puts = []

    def handler(req):
        if req.method == "PUT":
            puts.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    fake(
        {
            "auth status": (0, json.dumps(AUTH)),
            "/usage": (0, json.dumps({"result": USAGE_TEXT})),
        }
    )
    mcp_list = "gist: https://kb.example/mcp (HTTP) - ✔ Connected\n"
    monkeypatch.setattr(connectors, "run", lambda args, **kw: (0, mcp_list, ""))
    monkeypatch.setattr(connectors.shutil, "which", lambda b: None)
    monkeypatch.setattr(connectors, "CHROME_HOSTS", ())
    node = make_node(tmp_path, handler, **full_setup(tmp_path))
    node.caps = node.capabilities()
    at = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()

    async def go():
        await node.handle(
            {
                "cmd": "info",
                "parts": ["account", "connectors", "usage", "bogus"],
                "req": "r1",
                "ttl": 120,
                "at": at,
            }
        )
        await asyncio.gather(*node.tasks)

    asyncio.run(go())
    assert [sorted(p["parts"]) for p in puts] == [["account"], ["connectors", "usage"]]
    assert {p["req"] for p in puts} == {"r1"}
    assert puts[0]["parts"]["account"]["email"] == "me@example.com"
    assert puts[1]["parts"]["usage"]["limits"][1]["pct"] == 28
    items = {i["name"]: i for i in puts[1]["parts"]["connectors"]["items"]}
    assert (items["gist"]["kind"], items["gist"]["health"]) == ("cloud-mcp", "ok")
    assert items["op"]["health"] == "unknown"  # configured, not in the list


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
    for part in ("account", "usage", "connectors", "schedules", "rules", "knowledge"):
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


def test_connector_switch_writes_config_and_reports_restart(tmp_path, pane, monkeypatch):
    puts, posts = [], []

    def handler(req):
        (puts if req.method == "PUT" else posts).append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setenv("ASSISTANT_CWD", "/w")
    mcp_list = "gist: https://kb.example/mcp (HTTP) - ✔ Connected\n"
    monkeypatch.setattr(connectors, "run", lambda args, **kw: (0, mcp_list, ""))
    monkeypatch.setattr(connectors.shutil, "which", lambda b: None)
    monkeypatch.setattr(connectors, "CHROME_HOSTS", ())
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    started = sessions / "43.json"
    started.write_text(json.dumps({"startedAt": int(time.time() * 1000) - 60_000}))
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/w", "claude"))
    monkeypatch.setattr(tmux, "children", lambda pid: [43])
    # account B set up too: its config gets the same switch
    b = tmp_path / "b"
    b.mkdir()
    (b / ".claude.json").write_text(json.dumps({"projects": {}}))
    node = make_node(
        tmp_path, handler, **full_setup(tmp_path), claude_sessions=sessions, account_b=b
    )
    node.caps = {"agent": "claude", "mcp": True}
    now = datetime.now(UTC).isoformat()

    async def go(p):
        await node.handle({**p, "ttl": 120, "at": now})
        await asyncio.gather(*node.tasks)

    asyncio.run(go({"cmd": "connector", "name": "gist", "enabled": False, "req": "r9"}))
    cj = json.loads((tmp_path / "claude.json").read_text())
    assert cj["projects"]["/w"]["disabledMcpServers"] == ["noisy", "gist"]
    assert cj["mcpServers"] == CLAUDE_JSON["mcpServers"]
    assert json.loads((b / ".claude.json").read_text())["projects"]["/w"] == {
        "disabledMcpServers": ["gist"]
    }
    [put] = puts
    assert put["req"] == "r9" and put["parts"]["connectors"]["restart"] == ["gist"]
    items = {i["name"]: i for i in put["parts"]["connectors"]["items"]}
    assert (items["gist"]["health"], items["gist"]["disabled"]) == ("off", True)

    # switched back: the running session already has that, nothing to apply
    asyncio.run(go({"cmd": "connector", "name": "gist", "enabled": True, "req": "r10"}))
    assert puts[-1]["parts"]["connectors"]["restart"] == [] and node.connector_changes == {}
    asyncio.run(go({"cmd": "connector", "name": "gist", "enabled": False, "req": "r10"}))
    assert puts[-1]["parts"]["connectors"]["restart"] == ["gist"]

    # the session restarted after the switch: nothing left to apply
    started.write_text(json.dumps({"startedAt": int(time.time() * 1000) + 1000}))
    assert node.collect("connectors", "")["restart"] == [] and node.connector_changes == {}

    # bad input is ignored; a broken config is reported in chat, the list still sent
    count = len(puts)
    asyncio.run(go({"cmd": "connector", "name": ["gist"], "enabled": True, "req": "r12"}))
    assert len(puts) == count
    (tmp_path / "claude.json").write_text("{nope")
    asyncio.run(go({"cmd": "connector", "name": "gist", "enabled": True, "req": "r11"}))
    assert "Could not switch gist" in posts[-1]["html"] and puts[-1]["req"] == "r11"
    assert node.connector_changes == {}


def test_first_connector_check_right_after_register(tmp_path, monkeypatch):
    """After a restart (an update) the hub still shows the list the previous node checked,
    maybe without switches: the new node checks as soon as it is registered."""
    node = make_node(tmp_path, lambda req: httpx.Response(200, json={}), poll_seconds=0.01)
    node.enrolled = "approved"
    pushed = []

    async def push_info(parts, req=None):
        pushed.append(parts)

    async def noop(*a, **kw):
        return None

    monkeypatch.setattr(node, "push_info", push_info)
    for name in ("push_system", "watch_knowledge", "check_account", "sort_unsorted"):
        monkeypatch.setattr(node, name, noop)
    monkeypatch.setattr(node, "snapshot", lambda: {"master_state": "busy"})

    async def run():
        task = asyncio.create_task(node.watch_loop())
        await asyncio.sleep(0.1)
        assert pushed == []  # not registered yet
        node.info_pushed = time.monotonic()
        await asyncio.sleep(0.1)
        task.cancel()

    asyncio.run(run())
    assert pushed == [["connectors"]]  # once, the next one 30 min later


def test_schedules_lists_waiting_hub_later_prompts(tmp_path, fake):
    la = tmp_path / "LaunchAgents"
    la.mkdir()
    fake({})
    path = tmp_path / "later.json"
    assert "later" not in info.schedules(la)
    assert info.schedules(la, path)["later"] == []
    later.add(path, "+2h", "check the leanline build")
    later.add(path, "+1h", "ping the accountant")
    items = info.schedules(la, path)["later"]
    assert [i["prompt"] for i in items] == ["ping the accountant", "check the leanline build"]
    assert set(items[0]) == {"id", "at", "prompt"}
    later.add(path, "+3h", "x" * 300)
    cut = info.schedules(la, path)["later"][-1]["prompt"]
    assert len(cut) == 200 and cut.endswith("…")


def test_later_edit_run_delete_from_the_app(tmp_path, fake, pane, monkeypatch):
    puts, typed = [], []

    def handler(req):
        if req.method == "PUT":
            puts.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    fake({"launchctl print": (0, LAUNCHCTL)})
    path = tmp_path / "later.json"
    node = make_node(tmp_path, handler, **full_setup(tmp_path), later_file=path)
    node.caps = node.capabilities()
    assert node.caps["later"] is True

    async def inject(line, prefix="[web] "):
        typed.append(prefix + line)

    monkeypatch.setattr(node, "inject", inject)
    item = later.add(path, "+2h", "check the build")

    def go(**p):
        puts.clear()
        new = datetime.now(UTC).isoformat()

        async def run():
            await node.handle({"cmd": "later", "req": "r1", "ttl": 120, "at": new, **p})
            await asyncio.gather(*node.tasks)

        asyncio.run(run())
        [put] = puts
        assert put["req"] == "r1"
        return put["parts"]["schedules"]

    sch = go(action="edit", id=item["id"], when="+3h", prompt="check the leanline build")
    assert sch["later_done"]["ok"] is True
    [got] = sch["later"]
    assert got["prompt"] == "check the leanline build" and got["at"] > item["at"]
    sch = go(action="edit", id=item["id"], when="nope")
    assert sch["later_done"]["ok"] is False and "not a time" in sch["later_done"]["error"]
    sch = go(action="run", id=item["id"])
    assert typed == ["[later] check the leanline build"] and len(sch["later"]) == 1
    sch = go(action="delete", id=item["id"])
    assert sch["later"] == [] and sch["later_done"]["ok"] is True
    assert go(action="run", id=item["id"])["later_done"]["error"] == "gone"
    assert typed == ["[later] check the leanline build"]
