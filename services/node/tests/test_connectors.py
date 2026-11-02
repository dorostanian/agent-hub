"""Connector discovery and health. Every command is faked (the conftest guard blocks real ones)."""

import json

import pytest

from node import connectors

MCP_LIST = """Checking MCP server health…

claude.ai Slack: https://mcp.slack.example/mcp - ✔ Connected
{bunqer}
claude.ai Microsoft 365: https://m365.example/mcp - ! Needs authentication
plugin:data:snowflake:  (HTTP) - - Not configured
plugin:small-business:gmail: https://gmail.example/mcp (HTTP) - ✔ Connected
superhuman: https://mcp.mail.example.com/mcp (HTTP) - ! Needs authentication
tasks: http://127.0.0.1:8100/mcp (HTTP) - ✔ Connected
bunqer-local: https://laptop.tail123.ts.net/mcp (HTTP) - ✔ Connected
op: op-mcp --token sk-secret-1234567890abcdefghij  - ✗ Failed to connect
noisy: http://127.0.0.1:9/mcp (HTTP) - ✔ Connected
""".format(
    bunqer="claude.ai bunqer: https://bunqer.example/mcp - ✘ Failed to connect — HTTP 404: "
    'Error POSTing to endpoint: {"type":"error","request_id":"req_0123456789abcdefghijkl"}'
)
CLAUDE_JSON = {
    "claudeInChromeDefaultEnabled": True,
    "mcpServers": {
        "superhuman": {"type": "http", "url": "https://mcp.mail.example.com/mcp"},
        "tasks": {"type": "http", "url": "http://127.0.0.1:8100/mcp"},
        "bunqer-local": {"type": "http", "url": "https://laptop.tail123.ts.net/mcp"},
        "op": {"command": "op-mcp", "env": {"TOKEN": "secret-env"}},
        "gone": {"command": "uvx", "args": ["gone"]},
    },
}
GOG_OK = {"accounts": [{"email": "me@example.com", "valid": True, "services": ["gmail", "drive"]}]}


class Fake:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, args, cwd=None, timeout=15, **kw):
        self.calls.append({"args": args, "cwd": cwd, "timeout": timeout})
        line = " ".join(args)
        return next((a for k, a in self.answers.items() if k in line), (1, "", "boom"))


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cwd = tmp_path / "w"
    cwd.mkdir()
    data = {
        **CLAUDE_JSON,
        "projects": {
            str(cwd): {"disabledMcpServers": ["noisy"], "enabledMcpServers": ["computer-use"]}
        },
    }
    cj = tmp_path / "claude.json"
    cj.write_text(json.dumps(data))
    host = tmp_path / "hosts"
    host.mkdir()
    exe = tmp_path / "native-host"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    (host / connectors.CHROME_MANIFEST).write_text(json.dumps({"path": str(exe)}))
    monkeypatch.setattr(connectors, "CHROME_HOSTS", (host,))
    monkeypatch.setattr(connectors.shutil, "which", lambda b: f"/bin/{b}" if b == "gog" else None)

    def install(answers, config=None):
        f = Fake(answers)
        monkeypatch.setattr(connectors, "run", f)
        path = tmp_path / "connectors.local.json"
        if config is not None:
            path.write_text(config if isinstance(config, str) else json.dumps(config))
        return f, cj, cwd, path

    return install


def by_name(result):
    return {i["name"]: i for i in result["items"]}


def test_scrub_drops_json_urls_emails_and_tokens():
    s = connectors.scrub
    assert s('ok\nFailed — HTTP 404: Error at {"x": 1}') == "Failed: HTTP 404: Error at"
    assert s("see https://a.example/x?token=1 for me@example.com") == "see <url> for <email>"
    assert s("bad key sk-ant-0123456789abcdefghijklmnop") == "bad key …"
    assert s("") is None and s(None) is None
    assert len(s("x" * 10 + " y" * 200) or "") == 100


def test_local_or_cloud_by_url():
    for url in ("http://127.0.0.1:8/mcp", "http://localhost/x", "https://a.tail1.ts.net/m"):
        assert connectors.local_url(url), url
    assert connectors.local_url("http://100.101.1.2/mcp") and connectors.local_url(
        "http://10.0.0.2"
    )
    assert not connectors.local_url("https://mcp.example.com/mcp")


def test_collect_lists_every_connector_with_kind_health_and_order(setup):
    config = {
        "connectors": [
            {"name": "Telegram bot", "kind": "api-token", "check": ["/bin/check-bot"]},
            {"name": "1Password SA", "kind": "service-account", "check": "/bin/op-check --quiet"},
            {"name": "No check", "kind": "api-token", "category": " Home & car "},
            {"name": "bad kind", "kind": "magic", "check": ["x"]},
        ]
    }
    f, cj, cwd, path = setup(
        {
            "mcp list": (0, MCP_LIST, ""),
            "gog auth list": (0, json.dumps(GOG_OK), ""),
            "check-bot": (1, "", "curl: (22) The requested URL returned error: 401"),
            "op-check": (0, "", ""),
        },
        config,
    )
    got = connectors.collect("/opt/nvm/bin/claude", cj, cwd, path)
    items = by_name(got)
    kinds = [i["kind"] for i in got["items"]]
    assert kinds == sorted(kinds, key=connectors.KINDS.index)  # tokens first, cloud MCP last
    assert got["config"] == str(path) and "1 entries skipped" in got["config_error"]

    def h(name):
        return items[name]["kind"], items[name]["health"], items[name]["error"]

    assert h("Telegram bot") == (
        "api-token",
        "failing",
        "curl: (22) The requested URL returned error: 401",
    )
    assert h("1Password SA") == ("service-account", "ok", None)
    assert h("No check") == ("api-token", "unknown", "no check command")
    assert h("Google (gog)") == ("cli-oauth", "ok", None)
    assert items["Google (gog)"]["detail"] == "drive, gmail"
    assert h("claude.ai Slack") == ("cloud-mcp", "ok", None)
    assert h("claude.ai bunqer") == (
        "cloud-mcp",
        "failing",
        "Failed to connect: HTTP 404: Error POSTing to endpoint",
    )
    # never signed in here (claude.ai or plugin): listed, not an alert
    assert h("claude.ai Microsoft 365") == ("cloud-mcp", "off", "not signed in")
    assert h("plugin:data:snowflake") == ("cloud-mcp", "off", "not configured")
    assert h("plugin:small-business:gmail")[:2] == ("cloud-mcp", "ok")
    # added by the user: a lost login is a failure
    assert h("superhuman") == ("cloud-mcp", "failing", "needs login")
    assert h("tasks")[:2] == ("local-mcp", "ok") and h("bunqer-local")[:2] == ("local-mcp", "ok")
    assert h("op") == ("local-mcp", "failing", "Failed to connect")
    assert h("noisy") == ("local-mcp", "off", "disabled")
    assert h("gone") == ("local-mcp", "unknown", "not in claude mcp list")
    assert h("claude-in-chrome") == ("local-mcp", "ok", None)
    assert h("computer-use") == ("local-mcp", "ok", None)
    assert items["computer-use"]["detail"] == "enabled, not probed"
    assert "GitHub (gh)" not in items and "bad kind" not in items
    # category from the name, or the file's own
    cats = {n: i["category"] for n, i in items.items()}
    assert cats["Google (gog)"] == cats["superhuman"] == "Mail & calendar"
    assert cats["claude.ai Slack"] == cats["Telegram bot"] == "Messaging"
    assert cats["tasks"] == "Tasks & docs" and cats["claude.ai bunqer"] == "Finance"
    assert cats["1Password SA"] == "Secrets" and cats["No check"] == "Home & car"
    assert cats["claude-in-chrome"] == cats["computer-use"] == "Browser & desktop"
    assert cats["noisy"] == "Other"
    assert {i["scope"] for i in got["items"]} >= {"claude.ai", "plugin", "user", "cli", "config"}
    assert all(i["checked_at"].endswith("Z") for i in got["items"])
    text = json.dumps(got)
    for leak in ("https://", "http://", "sk-secret", "secret-env", "uvx", "me@example.com", "req_"):
        assert leak not in text
    mcp_call = next(c for c in f.calls if "mcp" in c["args"])
    assert mcp_call["cwd"] == cwd and mcp_call["timeout"] == 60
    assert next(c for c in f.calls if "op-check" in c["args"][0])["args"] == [
        "/bin/op-check",
        "--quiet",
    ]


def test_check_that_cannot_run_is_unknown_and_mcp_list_failure_marks_servers(setup):
    _, cj, cwd, path = setup(
        {"mcp list": (124, "", "timed out"), "gog auth list": (127, "", "not found")},
        {"connectors": [{"name": "Slow", "kind": "api-token", "check": ["/bin/slow"]}]},
    )
    items = by_name(connectors.collect("/bin/claude", cj, cwd, path))
    assert items["Google (gog)"]["health"] == "unknown"
    assert items["superhuman"]["health"] == "unknown"
    assert items["superhuman"]["error"] == "claude mcp list failed or timed out"
    assert items["Slow"]["health"] == "failing" and items["Slow"]["error"] == "boom"


def test_gog_accounts_must_all_be_valid():
    r = connectors.gog_result
    bad = {"accounts": [GOG_OK["accounts"][0], {"valid": False, "services": ["gmail"]}]}
    assert r(0, json.dumps(bad), "")[:2] == ("failing", "1 of 2 accounts need login")
    assert r(0, json.dumps({"accounts": []}), "")[:2] == ("failing", "no account signed in")
    assert r(0, "not json", "")[0] == "failing"


def test_without_claude_or_file_only_clis_and_chrome(setup, tmp_path):
    _, cj, cwd, _ = setup({"gog auth list": (0, json.dumps(GOG_OK), "")})
    got = connectors.collect("", cj, cwd, tmp_path / "missing.json")
    assert sorted(by_name(got)) == ["Google (gog)", "claude-in-chrome"]
    assert got["config"] is None and got["config_error"] is None


def test_broken_connectors_file_is_reported(setup):
    *_, path = setup({}, "{nope")
    assert connectors.declared(path) == ([], "not valid JSON")
    path.write_text("[]")
    assert connectors.declared(path)[1] == 'expected {"connectors": [...]}'


def test_chrome_turned_off_or_missing_host(setup, tmp_path, monkeypatch):
    _, cj, _, _ = setup({})
    cj.write_text(json.dumps({"claudeInChromeDefaultEnabled": False}))
    assert connectors.chrome(cj)[0]["health"] == "off"
    monkeypatch.setattr(connectors, "CHROME_HOSTS", (tmp_path / "none",))
    cj.write_text(json.dumps({"claudeInChromeDefaultEnabled": True}))
    assert connectors.chrome(cj)[0]["error"] == "native host missing"
    cj.write_text("{}")
    assert connectors.chrome(cj) == []


def test_mcp_servers_can_be_switched_others_not(setup):
    disabled = "claude.ai Kiwi: https://kiwi.example/mcp - ⊘ Disabled for this project (re-enable)"
    _, cj, cwd, path = setup(
        {"mcp list": (0, MCP_LIST + disabled + "\n", ""), "gog": (0, json.dumps(GOG_OK), "")}
    )
    items = by_name(connectors.collect("/bin/claude", cj, cwd, path))

    def flags(name):
        return items[name].get("toggle"), items[name].get("disabled")

    for name in ("claude.ai Slack", "plugin:small-business:gmail", "superhuman", "gone"):
        assert flags(name) == (True, False), name
    assert flags("noisy") == (True, True) and items["noisy"]["error"] == "disabled"
    assert flags("claude.ai Kiwi") == (True, True)
    assert (items["claude.ai Kiwi"]["health"], items["claude.ai Kiwi"]["error"]) == (
        "off",
        "disabled",
    )
    assert flags("claude-in-chrome") == (True, False)
    # built-in, CLI login and connectors-file entries: never switched from the app
    for name in ("computer-use", "Google (gog)"):
        assert flags(name) == (None, None), name


def test_chrome_disabled_for_the_project_or_without_claude(setup):
    _, cj, cwd, _ = setup({})
    on = connectors.chrome(cj)[0]
    assert "toggle" not in on and on["health"] == "ok"  # no claude: nothing to switch
    off = connectors.chrome(cj, {"claude-in-chrome"})[0]
    assert (off["health"], off["error"], off["toggle"], off["disabled"]) == (
        "off",
        "disabled",
        True,
        True,
    )
    cj.write_text(json.dumps({"claudeInChromeDefaultEnabled": False}))
    assert "toggle" not in connectors.chrome(cj, set())[0]  # off for every project


def test_set_enabled_writes_only_the_project_list(setup):
    _, cj, cwd, _ = setup({})
    data = json.loads(cj.read_text())
    data["projects"]["/other"] = {"disabledMcpServers": ["x"]}
    data["projects"][str(cwd)]["disabledMcpjsonServers"] = ["proj"]
    data["note"] = "naïve ✔"
    cj.write_text(json.dumps(data))
    cj.chmod(0o600)

    assert connectors.set_enabled(cj, cwd, "claude.ai Slack", False) is False  # was on
    assert connectors.set_enabled(cj, cwd, "claude.ai Slack", False) is True  # listed once
    got = json.loads(cj.read_text())
    project = got["projects"][str(cwd)]
    assert project["disabledMcpServers"] == ["noisy", "claude.ai Slack"]
    assert project["enabledMcpServers"] == ["computer-use"]
    assert got["projects"]["/other"] == {"disabledMcpServers": ["x"]}
    assert got["mcpServers"] == CLAUDE_JSON["mcpServers"] and got["note"] == "naïve ✔"
    assert "naïve ✔" in cj.read_text()  # written as is, like claude does
    assert cj.stat().st_mode & 0o777 == 0o600
    assert sorted(p.name for p in cj.parent.iterdir() if p.name.startswith(".")) == []

    assert connectors.set_enabled(cj, cwd, "noisy", True) is True
    assert connectors.set_enabled(cj, cwd, "proj", True) is True  # rejected .mcp.json: approved
    project = json.loads(cj.read_text())["projects"][str(cwd)]
    assert project["disabledMcpServers"] == ["claude.ai Slack"]
    assert project["disabledMcpjsonServers"] == [] and project["enabledMcpjsonServers"] == ["proj"]

    connectors.set_enabled(cj, cwd / "new", "gist", False)  # a project claude never opened
    assert json.loads(cj.read_text())["projects"][str(cwd / "new")] == {
        "disabledMcpServers": ["gist"]
    }
    cj.write_text("{nope")
    with pytest.raises(connectors.ToggleError):
        connectors.set_enabled(cj, cwd, "gist", False)


def test_session_started_from_the_sessions_file(tmp_path):
    (tmp_path / "12.json").write_text(json.dumps({"sessionId": "s", "startedAt": 1700000000500}))
    (tmp_path / "11.json").write_text("{bad")
    assert connectors.session_started(tmp_path, [11, 12]) == 1700000000.5
    assert connectors.session_started(tmp_path, [13]) is None
    assert connectors.session_started(None, [12]) is None
