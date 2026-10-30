"""Backup account: usage-limit detection in the pane and the switch between accounts A and B.
tmux is always mocked: nothing reaches a real session."""

import asyncio
import json
import os
import shlex
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from node import account, restart, tmux
from node.config import Config
from node.main import Node

# 14:00 local time on the node's machine
NOW = datetime(2026, 10, 30, 14, 0).astimezone()
BOOT = "\"claude --dangerously-skip-permissions 'Read rules.md and follow it.'\""
BOX = "\n────\n❯ \n────\n  ⏵⏵ bypass permissions on"


def at(hour: int, minute: int = 0, days: int = 0) -> datetime:
    return NOW.replace(hour=hour, minute=minute) + timedelta(days=days)


def test_limit_lines_as_the_cli_prints_them():
    ams = ZoneInfo("Europe/Amsterdam")
    cases = {
        # current CLI
        "⏺ You've hit your 5-hour limit · resets 6pm": at(18),
        "  ⎿  You've hit your 5-hour limit · resets 6:30pm · progress saved": at(18, 30),
        "You've hit your weekly limit · resets Nov 3, 9am (Europe/Amsterdam)": datetime(
            2026, 11, 3, 9, tzinfo=ams
        ),
        "You’ve hit your Opus limit · resets 7pm": at(19),
        "You've hit your session limit · resets 5pm": at(17),
        "You've hit your usage limit": None,
        "You've hit your limit · resets 1am": at(1, days=1),
        "Usage limit reached · continuing automatically at 6pm · esc to cancel": at(18),
        "Usage limit reached again · continuing automatically at 6pm · esc to cancel": at(18),
        "Usage limit reached · limit resets 9pm": at(21),
        "Usage limit reached": None,
        # older CLIs
        "5-hour limit reached ∙ resets 6pm": at(18),
        "Claude usage limit reached. Your limit will reset at 5pm (Europe/Amsterdam).": datetime(
            2026, 10, 30, 17, tzinfo=ams
        ),
        "Claude AI usage limit reached|1761843600": datetime.fromtimestamp(1761843600, UTC),
    }
    for line, reset in cases.items():
        found = account.find_limit(f"earlier output\n{line}{BOX}", NOW)
        assert found and found.text == line.strip(), line
        assert found.resets_at == reset, line
    for line in (
        "You've hit your monthly spend limit · resets Dec 1",
        "You've hit your team's shared budget. /model to switch models.",
        "You've hit your fast limit · resets in 3m",
        "Your usage limit has reset",
        "Usage limit approaching. Checkpoint now",
        "⏺ The 5-hour limit is fine, 40% used.",
    ):
        assert account.find_limit(f"{line}{BOX}", NOW) is None, line


def test_parse_reset():
    p = account.parse_reset
    assert p("6pm", NOW) == at(18) and p("2pm", NOW) == at(14)
    # a time that just passed still means today (the line is fresh), later ones mean tomorrow
    assert p("1:57pm", NOW) == at(13, 57) and p("1pm", NOW) == at(13, days=1)
    assert p("12am", NOW) == at(0, days=1) and p("12pm", NOW) == at(12, days=1)
    ny = ZoneInfo("America/New_York")
    assert p("Nov 3, 9am (America/New_York)", NOW) == datetime(2026, 11, 3, 9, tzinfo=ny)
    assert p("Jan 2, 2027, 9:15am", NOW) == datetime(2027, 1, 2, 9, 15).astimezone()
    # a date without a year that is long past is next year's
    assert p("Jan 2, 9am", NOW) == datetime(2027, 1, 2, 9).astimezone()
    assert p("6pm (Not/AZone)", NOW) == at(18)
    for bad in ("soon", "25pm", "6:75pm", "Foo 3, 9am", "Feb 30, 9am", "in 3h"):
        assert p(bad, NOW) is None, bad


def test_limit_only_at_the_bottom_and_not_before_a_restart():
    line = "You've hit your 5-hour limit · resets 6pm"
    assert account.find_limit(f"{line}\n" + "output\n" * 30 + BOX, NOW) is None
    # our own (re)start prompt below it: the line is from before the switch
    for tag in ("[web] [account] The node moved this session", "[web] [restart] The user"):
        assert account.find_limit(f"{line}\n> {tag} ...{BOX}", NOW) is None
        fresh = account.find_limit(f"{line}\n> {tag} ...\n{line} · progress saved{BOX}", NOW)
        assert fresh and fresh.text.endswith("progress saved")
    # the switch prompt itself never reads as a limit, wrapped or not
    words = account.prompt("B").split()
    for i in range(len(words)):
        assert account.find_limit(" ".join(words[i:]), NOW) is None


def test_active_account_and_config_dir_in_the_command(tmp_path):
    b = tmp_path / ".claude-b"
    assert account.active(BOOT, b) == "A" and account.active("", b) == "A"
    argv = restart.start_argv(BOOT)
    on_b = account.with_config_dir(argv, b)
    assert on_b == ["env", f"CLAUDE_CONFIG_DIR={b}", *argv]
    assert account.active(shlex.join(on_b), b) == "B"
    assert account.active(f'"{shlex.join(on_b)}"', b) == "B"  # tmux quotes it as one string
    assert account.active(f"env CLAUDE_CONFIG_DIR={tmp_path}/other claude", b) == "A"
    # switching again replaces the value, back to A drops it and keeps other env
    with_env = ["env", "X=1", f"CLAUDE_CONFIG_DIR={tmp_path}/old", "claude", "-c"]
    assert account.with_config_dir(with_env, b) == [
        "env",
        f"CLAUDE_CONFIG_DIR={b}",
        "X=1",
        "claude",
        "-c",
    ]
    assert account.with_config_dir(with_env, None) == ["env", "X=1", "claude", "-c"]
    assert account.with_config_dir(["X=1", "claude"], b) == [
        "env",
        f"CLAUDE_CONFIG_DIR={b}",
        "X=1",
        "claude",
    ]
    assert account.with_config_dir(on_b, None) == argv


def ready_b(tmp_path) -> tuple[Path, Path]:
    a, b = tmp_path / ".claude", tmp_path / ".claude-b"
    (a / "projects").mkdir(parents=True)
    b.mkdir()
    (b / "projects").symlink_to(a / "projects")
    (b / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "b@x"}}))
    return a, b


def test_readiness_without_reading_credentials(tmp_path):
    a, b = tmp_path / ".claude", tmp_path / ".claude-b"
    assert account.problems(b, a) == [f"{b} does not exist"]
    b.mkdir()
    (b / ".claude.json").write_text('{"numStartups": 1}')
    assert account.problems(b, a) == [
        "not logged in",
        "projects not shared (the chat could not resume)",
    ]
    a, b = ready_b(tmp_path / "ok")
    # a credentials file is never opened (unreadable here) and does not count
    (b / ".credentials.json").write_text("secret")
    (b / ".credentials.json").chmod(0)
    assert account.problems(b, a) == [] and account.logged_in(b)


def limit(hour: int | None) -> account.Limit:
    reset = at(hour) if hour is not None else None
    return account.Limit(f"You've hit your 5-hour limit · resets {hour}", reset)


def test_decide_switches_once_per_limit_and_back_at_reset():
    st, t = account.State(), NOW.timestamp()
    assert account.decide(st, "A", None, [], t) == (None, None)
    to, msg = account.decide(st, "A", limit(18), [], t)
    assert to == "B" and msg == "🔁 Switched to account B (A resets 18:00)"
    assert st.resets == {"A": at(18).timestamp()} and st.switched_at == t
    # within 5 min nothing switches, not even the old line while the chat redraws
    assert account.decide(st, "B", limit(18), [], t + 60) == (None, None)
    assert account.decide(st, "B", None, [], t + 3600) == (None, None)
    to, msg = account.decide(st, "B", None, [], at(18).timestamp())
    assert to == "A" and msg == "🔁 Switched back to account A (its limit has reset)"
    assert st.resets == {}


def test_decide_both_limited_waits_then_takes_the_first_free():
    st, t = account.State(), NOW.timestamp()
    assert account.decide(st, "A", limit(18), [], t)[0] == "B"
    t += 600
    b_line = account.Limit("You've hit your weekly limit · resets Nov 3, 9am", at(20))
    to, msg = account.decide(st, "B", b_line, [], t)
    assert (
        to is None
        and msg == "⏸️ Both accounts hit their usage limit. Account A resets 18:00, B 20:00."
    )
    assert account.decide(st, "B", b_line, [], t + 60) == (None, None)  # told once
    to, msg = account.decide(st, "B", b_line, [], at(18).timestamp())
    assert to == "A" and msg == "🔁 Switched back to account A (B hit its limit, B resets 20:00)"
    # A at its limit again before B reset: wait for B
    t2 = at(18, 10).timestamp()
    to, msg = account.decide(st, "A", limit(23), [], t2)
    assert to is None and msg.startswith("⏸️ Both accounts")
    assert account.decide(st, "A", limit(23), [], at(20).timestamp())[0] == "B"


def test_decide_missing_b_tells_once_and_switches_once_ready():
    st, t = account.State(), NOW.timestamp()
    to, msg = account.decide(st, "A", limit(18), ["not logged in"], t)
    assert to is None and msg == (
        "⚠️ Account A hit its usage limit (resets 18:00). Account B is not ready "
        "(not logged in): run <code>setup-account-b</code> on this host."
    )
    for later in (10, 20, 600):
        assert account.decide(st, "A", limit(18), ["not logged in"], t + later) == (None, None)
    assert account.decide(st, "A", limit(18), [], t + 700)[0] == "B"


def test_decide_stale_line_and_unknown_reset():
    st, t = account.State(), NOW.timestamp()
    # the reset in the line passed: A is free again, the line is old output
    st.line, st.line_resets = "You've hit your 5-hour limit · resets 13", at(13).timestamp()
    assert account.decide(st, "A", limit(13), [], t) == (None, None)
    # the same text keeps its first reading ("1pm" is not re-read as tomorrow)
    assert account.decide(st, "A", limit(13), [], t + 600) == (None, None)
    # no reset time in the line: try A again after the 5-hour window
    st = account.State()
    to, msg = account.decide(st, "A", limit(None), [], t)
    assert (
        to == "B" and msg == "🔁 Switched to account B (A reset time unknown, trying A again 19:00)"
    )
    assert account.decide(st, "B", None, [], t + account.FALLBACK)[0] == "A"


def test_usage_limit_only_for_the_active_account_and_fresh_data(tmp_path, monkeypatch):
    a, b = tmp_path / ".claude", tmp_path / ".claude-b"
    monkeypatch.setattr(account, "A_DIR", a)
    path, t = tmp_path / "usage.json", NOW.timestamp()
    five, week = int(at(18).timestamp()), int(at(9, days=4).timestamp())

    def check(current="A", since=0.0, **saved):
        d = {
            "five_hour": {"used_percentage": 100, "resets_at": five},
            "seven_day": {"used_percentage": 61, "resets_at": week},
            "at": int(t) - 60,
            "config_dir": "",
        }
        path.write_text(json.dumps({**d, **saved}))
        return account.usage_limit(path, current, b, since, t)

    found = check()
    assert found == account.Limit(f"A 5-hour usage at 100% until {five}", at(18))
    assert check(config_dir=str(a)) == found
    assert check("B", config_dir=str(b)).text == f"B 5-hour usage at 100% until {five}"
    # both windows full: free again at the later reset
    full_week = {"used_percentage": 100, "resets_at": week}
    assert check(seven_day=full_week).resets_at == datetime.fromtimestamp(week, UTC)
    assert check(five_hour={"used_percentage": 20, "resets_at": five}, seven_day=full_week)
    # not a limit: below 100%, the other account's numbers, another config dir, saved before
    # the last switch, a window that has reset
    assert check(five_hour={"used_percentage": 99.6, "resets_at": five}) is None
    assert check("B") is None and check(config_dir=str(b)) is None
    assert check(config_dir=str(tmp_path / ".claude-c")) is None
    assert check(since=t - 60) is None and check(since=t - 61) == found
    assert check(five_hour={"used_percentage": 100, "resets_at": int(t)}) is None
    # an older wrapper (no config dir), a missing or bad file
    path.write_text(json.dumps({"five_hour": {"used_percentage": 100, "resets_at": five}, "at": 1}))
    assert account.usage_limit(path, "A", b, 0, t) is None
    for bad in ("{", "[]", '{"config_dir": "", "at": 1, "five_hour": {"used_percentage": 100}}'):
        path.write_text(bad)
        assert account.usage_limit(path, "A", b, 0, t) is None
    assert account.usage_limit(tmp_path / "none.json", "A", b, 0, t) is None


def test_state_survives_a_node_restart(tmp_path):
    path = tmp_path / "data" / "account.json"
    assert account.load(path) == account.State()
    st = account.State(resets={"A": 5.0}, switched_at=3.0, line="x", line_resets=5.0, told="both")
    account.save(path, st)
    assert account.load(path) == st
    path.write_text("[1]")
    assert account.load(path) == account.State()


def test_node_switches_to_b_on_a_limit(tmp_path, monkeypatch):
    a, b = ready_b(tmp_path)
    monkeypatch.setattr(account, "A_DIR", a)
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    (sessions / "42.json").write_text(json.dumps({"sessionId": "sid-42"}))
    pane = {"text": f"⏺ Working\n⏺ You've hit your 5-hour limit · resets 6pm{BOX}"}
    start = {"cmd": BOOT}
    respawned = []

    def respawn(target, cwd, cmd):
        respawned.append(cmd)
        start["cmd"] = cmd
        pane["text"] = f"> {account.prompt('B')}\n⏺ Continuing{BOX}"

    monkeypatch.setattr(tmux, "capture", lambda target: pane["text"])
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/w", start["cmd"]))
    monkeypatch.setattr(tmux, "children", lambda pid: [])
    monkeypatch.setattr(tmux, "respawn", respawn)
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, json.loads(req.content or b"null")))
        return httpx.Response(200, json={})

    cfg = Config(
        name="n1",
        hub_url="http://hub",
        tmux_target="fake:",
        commands_file=tmp_path / "commands.json",
        claude_sessions=sessions,
        account_b=b,
        account_state=tmp_path / "account.json",
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    node = Node(cfg, client)
    t = NOW.timestamp()
    asyncio.run(node.check_account(t))
    [cmd] = respawned
    argv = shlex.split(cmd)
    assert argv[:2] == ["env", f"CLAUDE_CONFIG_DIR={b}"]
    assert argv[-3:] == ["--resume", "sid-42", account.prompt("B")]
    posts = [body for method, path, body in seen if path.endswith("/messages")]
    assert posts == [{"html": "🔁 Switched to account B (A resets 18:00)"}]
    [system] = [body for method, path, body in seen if path.endswith("/system")]
    assert system["account"] == {"active": "B", "a_resets": at(18).timestamp()}
    assert account.load(cfg.account_state).resets == {"A": at(18).timestamp()}
    # later checks: on B and working, nothing new until A resets; then back to A
    seen.clear()
    asyncio.run(node.check_account(t + 400))
    assert respawned == [cmd] and seen == []
    asyncio.run(node.check_account(at(18, 1).timestamp()))
    back = shlex.split(respawned[-1])
    assert "CLAUDE_CONFIG_DIR" not in " ".join(back) and back[0] == "claude"
    assert back[-1] == account.prompt("A")
    assert {"html": "🔁 Switched back to account A (its limit has reset)"} in [
        body for method, path, body in seen if path.endswith("/messages")
    ]


def test_node_switches_on_full_usage_without_flip_flopping(tmp_path, monkeypatch):
    a, b = ready_b(tmp_path)
    monkeypatch.setattr(account, "A_DIR", a)
    usage, t = tmp_path / "usage.json", NOW.timestamp()

    def saved(config_dir, used: float, resets: datetime, seen: float) -> None:
        five = {"used_percentage": used, "resets_at": int(resets.timestamp())}
        d = {"five_hour": five, "at": int(seen), "config_dir": str(config_dir)}
        usage.write_text(json.dumps(d))

    start = {"cmd": BOOT}

    def respawn(target, cwd, cmd):
        start["cmd"] = cmd

    monkeypatch.setattr(tmux, "capture", lambda target: f"⏺ Working{BOX}")
    monkeypatch.setattr(tmux, "pane_process", lambda target: (42, "/w", start["cmd"]))
    monkeypatch.setattr(tmux, "children", lambda pid: [])
    monkeypatch.setattr(tmux, "respawn", respawn)
    posts = []

    def handler(req):
        if req.url.path.endswith("/messages"):
            posts.append(json.loads(req.content)["html"])
        return httpx.Response(200, json={})

    cfg = Config(
        name="n1",
        hub_url="http://hub",
        tmux_target="fake:",
        commands_file=tmp_path / "commands.json",
        usage_file=usage,
        account_b=b,
        account_state=tmp_path / "account.json",
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    node = Node(cfg, client)

    def check(when: float) -> str:
        asyncio.run(node.check_account(when))
        return account.active(start["cmd"], b)

    # A's 5-hour window full, no limit line in the pane: on to B until A resets
    saved("", 100, at(18), t - 30)
    assert check(t) == "B" and posts == ["🔁 Switched to account B (A resets 18:00)"]
    # A's numbers stay in the file until B draws its status line, then B's own
    assert check(t + 400) == "B"
    saved(b, 40, at(19), t + 500)
    assert check(t + 800) == "B" and len(posts) == 1
    # back to A at its reset; B's numbers left in the file never count for A
    saved(b, 100, at(19), at(17).timestamp())
    assert check(at(18, 1).timestamp()) == "A"
    assert posts[-1] == "🔁 Switched back to account A (B hit its limit, B resets 19:00)"
    assert check(at(18, 7).timestamp()) == "A"
    saved("", 100, at(18), t - 30)  # A's old numbers, reset passed
    assert check(at(18, 8).timestamp()) == "A" and len(posts) == 2


def test_node_without_b_tells_once_and_never_restarts(tmp_path, monkeypatch):
    monkeypatch.setattr(tmux, "capture", lambda t: f"You've hit your weekly limit{BOX}")
    monkeypatch.setattr(tmux, "pane_process", lambda t: (42, "/w", BOOT))
    monkeypatch.setattr(tmux, "respawn", lambda *a: (_ for _ in ()).throw(AssertionError(a)))
    seen = []

    def handler(req):
        seen.append(req.url.path)
        return httpx.Response(200, json={})

    cfg = Config(
        name="n1",
        hub_url="http://hub",
        tmux_target="fake:",
        commands_file=tmp_path / "commands.json",
        account_b=tmp_path / "missing",
        account_state=tmp_path / "account.json",
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    node = Node(cfg, client)
    for i in range(5):
        asyncio.run(node.check_account(NOW.timestamp() + i * 400))
    assert seen == ["/api/nodes/n1/messages"] and node.account_info is None
    # off when there is no backup dir configured or messages go to an inbox log
    node.cfg.account_b = None
    asyncio.run(node.check_account())
    assert seen == ["/api/nodes/n1/messages"]


def test_setup_account_b_links_shared_items_and_checks(tmp_path):
    script = Path(__file__).parent.parent / "bin" / "setup-account-b"
    a, b = tmp_path / ".claude", tmp_path / ".claude-b"
    for d in ("projects/x/memory", "skills", "plugins", "sessions"):
        (a / d).mkdir(parents=True)
    (a / "CLAUDE.md").write_text("rules")
    (a / "settings.json").write_text("{}")
    (a / ".credentials.json").write_text("secret")
    env = {**os.environ, "HOME": str(tmp_path), "ACCOUNT_B_DIR": ""}

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([script, *args], env=env, capture_output=True, text=True)

    assert run("--check").returncode == 1
    b.mkdir()
    (b / "skills").mkdir()  # empty: replaced by the link
    (b / "settings.json").write_text('{"own": 1}')  # a real file is never replaced
    r = run()
    assert r.returncode == 0 and "CLAUDE_CONFIG_DIR=" in r.stdout and "/login" in r.stdout
    for name in ("CLAUDE.md", "skills", "plugins", "projects", "sessions"):
        assert (b / name).is_symlink() and (b / name).resolve() == (a / name).resolve(), name
    assert (b / "settings.json").read_text() == '{"own": 1}' and "left alone" in r.stdout
    assert not (b / ".credentials.json").exists() and not (b / ".claude.json").exists()
    assert run().stdout.count("linked (new)") == 0  # idempotent
    r = run("--check")
    assert r.returncode == 1 and "not ready: not logged in" in r.stdout
    (b / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": "b@x"}}))
    r = run("--check")
    assert r.returncode == 0 and r.stdout.strip().endswith("ready")
    assert "settings.json     not shared" in r.stdout
