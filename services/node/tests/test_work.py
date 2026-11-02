import asyncio
import io
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from node import restart, work
from tests.test_node import load_script, node_with

# a fake `opencode` (OPENCODE_BIN): the prompt picks what it does, the events are the ones
# opencode 1.2.17 prints with --format json
FAKE = r"""#!PYTHON
import json, os, subprocess, sys, time
args = sys.argv[1:]
d = os.environ["FAKE_DIR"]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    keys = ("AGENT_HUB_WORKER", "OPENCODE_PERMISSION", "MARKER")
    row = {"argv": args, "cwd": os.getcwd(), **{k: os.environ.get(k) for k in keys}}
    f.write(json.dumps(row) + "\n")
if args[:2] == ["session", "list"]:
    print(os.environ.get("FAKE_SESSIONS", "[]"))
    sys.exit(0)
if args[:1] == ["models"]:
    print("anthropic/claude-x")
    print(json.dumps({"id": "claude-x", "variants": {"high": {}, "max": {}}}, indent=2))
    sys.exit(0)
prompt = args[-1]
def emit(kind, **data):
    row = {"type": kind, "timestamp": int(time.time() * 1000), "sessionID": "ses_1", **data}
    print(json.dumps(row), flush=True)
emit("step_start", part={"type": "step-start", "messageID": "m1"})
if "CRASH" in prompt:
    sys.exit(3)
if "FAIL" in prompt:
    emit("error", error={"name": "UnknownError", "data": {"message": "Token refresh failed: 429"}})
    sys.exit(0)
state = {"status": "completed", "input": {"command": "ls"}, "title": "List files"}
state["output"] = "a.txt"
emit("tool_use", part={"type": "tool", "tool": "bash", "messageID": "m1", "state": state})
if "SLEEP" in prompt:
    child = subprocess.Popen(["sleep", "60"])
    with open(os.path.join(d, "child.pid"), "w") as f:
        f.write(str(child.pid))
    time.sleep(60)
emit("text", part={"type": "text", "messageID": "m1", "text": "Looking."})
emit("text", part={"type": "text", "messageID": "m2", "text": "Found 3 flights. " + "x" * 400})
emit("step_finish", part={"type": "step-finish", "reason": "stop"})
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    path = tmp_path / "opencode"
    path.write_text(FAKE.replace("PYTHON", sys.executable))
    path.chmod(0o755)
    monkeypatch.setenv("OPENCODE_BIN", str(path))
    env = {
        **os.environ,
        "FAKE_DIR": str(tmp_path),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "MARKER": "main-session",
        "OPENCODE_PERMISSION": '{"*":"allow","read":{"*":"allow","*.env":"deny"}}',
    }
    cwd = tmp_path / "main dir"
    cwd.mkdir()
    jobs = work.Jobs(tmp_path / "work", lambda: (str(cwd), env))
    yield {"jobs": jobs, "dir": tmp_path, "cwd": cwd, "env": env, "bin": str(path)}
    for job in jobs.jobs:  # nothing outlives a test
        jobs.stop(job["id"])


def calls(tmp: Path) -> list[dict]:
    path = tmp / "calls.jsonl"
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def ended(jobs: work.Jobs, count: int = 1, timeout: float = 10) -> list[tuple[dict, str]]:
    out: list = []
    deadline = time.monotonic() + timeout
    while len(out) < count:
        assert time.monotonic() < deadline, f"jobs still running: {jobs.listing()}"
        out += jobs.tick()
        time.sleep(0.05)
    return out


def until(check, jobs: work.Jobs | None = None, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "timed out"
        if jobs:
            jobs.tick()
        time.sleep(0.05)


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_start_returns_at_once_and_the_job_ends_done(fake):
    jobs, tmp = fake["jobs"], fake["dir"]
    t = time.monotonic()
    job = jobs.start("Find flights", "SLEEP then answer", 12)
    jobs.tick()  # starts the process, never waits for it
    assert time.monotonic() - t < 1.5
    assert job["id"] == "j1" and job["state"] == "queued" and job["queued"] is False
    assert jobs.get("j1")["state"] == "running"
    jobs.stop("j1")

    jobs.start("Find flights", "find them", 12)
    [(done, line)] = ended(jobs)
    md = tmp / "work" / "j2.md"
    assert done["id"] == "j2" and done["state"] == "done"
    assert md.read_text() == "Found 3 flights. " + "x" * 400 + "\n"
    assert line.startswith("[work j2 done] [re #w12] Found 3 flights. xxx")
    assert line.endswith(f"… (full: {md})")
    assert len(line.split(" (full: ")[0]) == len("[work j2 done] [re #w12] ") + 300
    [call] = [c for c in calls(tmp) if c["argv"][0] == "run" and "find them" in c["argv"][-1]]
    assert call["argv"][:5] == ["run", "--format", "json", "--title", "[hub-work] j2 Find flights"]
    assert call["argv"][-1].startswith("[hub-work job j2] You are a background worker")
    assert call["argv"][-1].endswith("\n\nfind them")
    # the main session's directory and env, plus the worker flag and the hub-* denies
    assert call["cwd"] == str(fake["cwd"]) and call["MARKER"] == "main-session"
    assert call["AGENT_HUB_WORKER"] == "1"
    perm = json.loads(call["OPENCODE_PERMISSION"])
    assert perm["read"] == {"*": "allow", "*.env": "deny"}
    assert list(perm["bash"].items())[:2] == [("*", "allow"), ("*hub-notify*", "deny")]
    assert perm["bash"]["*hub-send*"] == perm["bash"]["*hub-status*"] == "deny"
    assert "-m" not in call["argv"] and "--variant" not in call["argv"]  # no model.json


def test_failed_jobs_type_the_failed_line(fake):
    jobs, tmp = fake["jobs"], fake["dir"]
    jobs.start("Check mail", "FAIL now", None)
    jobs.start("Check bank", "CRASH now", 7)
    lines = dict((j["id"], line) for j, line in ended(jobs, 2))
    assert lines["j1"] == (
        f"[work j1 failed] Failed: Token refresh failed: 429 (full: {tmp / 'work' / 'j1.md'})"
    )
    assert lines["j2"].startswith("[work j2 failed] [re #w7] Failed: opencode exited 3 (full: ")
    assert [j["state"] for j in jobs.listing()] == ["failed", "failed"]


def test_node_types_the_line_and_chips_show_the_job(fake, tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.project_dir = tmp_path / "missing"
    node.work = jobs = fake["jobs"]
    jobs.start("Book dentist", "SLEEP first", 5)
    until(lambda: jobs.chips()["active"] and jobs.chips()["active"][0]["tail"], jobs)
    [chip] = node.snapshot()["agents"]["active"]
    assert (
        chip["id"] == "j1" and chip["type"] == "hub-work" and chip["description"] == "Book dentist"
    )
    assert chip["finished"] is False and chip["kind"] == "work" and chip["started_at"]
    assert chip["last_activity"] == "bash List files"
    assert [a["kind"] for a in chip["tail"]] == ["tool", "result"]
    jobs.stop("j1")
    assert node.snapshot()["agents"]["finished"][0]["last_activity"] == "stopped"

    jobs.start("Mail check", "[scheduled] mail-watch", None)
    jobs.tick()
    jobs.procs["j2"].wait(timeout=10)

    async def tick():
        await node.work_tick()
        while node.tasks:
            await asyncio.gather(*node.tasks)

    asyncio.run(tick())
    typed = (tmp_path / "inbox.log").read_text().splitlines()
    assert typed[-1].split("\t")[1].startswith("[work j2 done] Found 3 flights.")
    finished = node.snapshot()["agents"]["finished"]
    assert [c["id"] for c in finished] == ["j2", "j1"]
    assert finished[0]["kind"] == "scheduled" and finished[0]["last_activity"] == "done"


def test_stop_kills_the_process_group(fake):
    jobs, tmp = fake["jobs"], fake["dir"]
    jobs.start("Long one", "SLEEP long", None)
    until(lambda: (tmp / "child.pid").exists(), jobs)
    pid, child = jobs.get("j1")["pid"], int((tmp / "child.pid").read_text())
    assert jobs.stop("j1")["state"] == "stopped"
    until(lambda: gone(pid) and gone(child))
    assert jobs.tick() == [] and not (tmp / "work" / "j1.md").exists()
    assert jobs.stop("j9") is None


def test_three_jobs_at_a_time_and_more_wait(fake):
    jobs = fake["jobs"]
    queued = [jobs.start(f"Job {i}", "SLEEP", None)["queued"] for i in range(4)]
    assert queued == [False, False, False, True]
    jobs.tick()
    assert [j["state"] for j in jobs.listing()] == ["running"] * 3 + ["queued"]
    chips = jobs.chips()["active"]
    assert len(chips) == 4 and chips[-1]["last_activity"] == "waiting for a free slot"
    jobs.stop("j2")
    jobs.tick()
    assert [j["state"] for j in jobs.listing()] == ["running", "stopped", "running", "running"]


def test_a_job_running_too_long_is_killed_and_failed(fake, monkeypatch):
    jobs, tmp = fake["jobs"], fake["dir"]
    jobs.start("Slow", "SLEEP", 3)
    until(lambda: (tmp / "child.pid").exists(), jobs)  # running, with its child, not yet late
    monkeypatch.setattr(work, "TIMEOUT", 0)  # now it is: the next tick kills it
    [(job, line)] = ended(jobs)
    assert job["state"] == "failed" and line.startswith(
        "[work j1 failed] [re #w3] Failed: timed out"
    )
    until(lambda: gone(job["pid"]) and gone(int((tmp / "child.pid").read_text())))


def test_jobs_are_picked_up_again_after_a_node_restart(fake, monkeypatch):
    jobs, tmp = fake["jobs"], fake["dir"]
    monkeypatch.setattr(work, "STOP_GRACE", 0.3)  # a zombie of this test looks alive
    context = jobs.context
    jobs.start("Long one", "SLEEP long", None)
    jobs.start("Quick one", "answer", 4)
    jobs.tick()
    until(lambda: (tmp / "child.pid").exists())
    jobs.procs["j2"].wait(timeout=10)  # j2 ends while the node is down
    # a job whose pid now belongs to another process (this test) is not adopted
    data = json.loads(jobs.path.read_text())
    data["jobs"].append({**data["jobs"][0], "id": "j3", "pid": os.getpid(), "title": "Reused"})
    data["jobs"].append({**data["jobs"][0], "id": "j4", "state": "queued", "title": "Next"})
    data["jobs"][-1].pop("pid")
    jobs.path.write_text(json.dumps(data))

    again = work.Jobs(tmp / "work", context)
    lines = dict((j["id"], line) for j, line in again.tick())
    assert lines["j2"].startswith("[work j2 done] [re #w4] Found 3 flights.")
    assert lines["j3"].startswith("[work j3 failed] Failed: ended without an answer")
    states = {j["id"]: j["state"] for j in again.listing()}
    assert states == {"j1": "running", "j2": "done", "j3": "failed", "j4": "running"}
    assert again.chips()["active"][0]["last_activity"] == "bash List files"  # log read again
    pid = again.get("j1")["pid"]
    again.stop("j1")
    again.stop("j4")
    jobs.procs["j1"].wait(timeout=10)  # this test is its parent: reap it
    until(lambda: gone(pid))
    jobs.procs.clear()  # the fixture stops what is left through `jobs`
    jobs.jobs = again.jobs


def test_variant_from_the_agents_effort_when_the_model_has_one(fake):
    jobs, tmp = fake["jobs"], fake["dir"]
    state = tmp / "state" / "opencode"
    state.mkdir(parents=True)
    recent = {"recent": [{"providerID": "anthropic", "modelID": "claude-x"}]}
    (state / "model.json").write_text(json.dumps(recent))
    jobs.set_effort("xhigh")
    jobs.start("Research", "answer", None)
    ended(jobs)
    run = next(c["argv"] for c in calls(tmp) if c["argv"][0] == "run")
    assert run[5:9] == ["-m", "anthropic/claude-x", "--variant", "high"]
    assert json.loads(jobs.path.read_text())["agents_effort"] == "xhigh"
    assert work.pick_variant("max", ["high", "max"]) == "max"
    assert work.pick_variant("low", ["high", "max"]) is None
    assert work.pick_variant("medium", []) is None
    assert work.pick_variant("bogus", ["high"]) is None


def test_node_keeps_the_agents_effort_for_jobs(fake, tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.work = fake["jobs"]
    asyncio.run(node.apply_effort(None, "medium"))
    assert node.work.agents_effort == "medium"


def test_guarded_permission_keeps_the_rest():
    perm = json.loads(work.guarded_permission('{"*":"allow","bash":"ask","question":"deny"}'))
    assert perm["question"] == "deny"
    assert perm["bash"] == {
        "*": "ask",
        "*hub-notify*": "deny",
        "*hub-send*": "deny",
        "*hub-status*": "deny",
        "*hub-react*": "deny",
    }
    again = json.loads(work.guarded_permission(json.dumps({"bash": {"*hub-send*": "allow"}})))
    assert list(again["bash"].values())[-1] == "deny" and again["bash"]["*hub-send*"] == "deny"
    assert json.loads(work.guarded_permission("not json"))["bash"]["*"] == "allow"


def test_local_api_starts_lists_and_stops_jobs(fake, tmp_path):
    from fastapi.testclient import TestClient

    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    api = TestClient(node.local_api(), base_url="http://127.0.0.1:8791")
    assert api.post("/work", json={"title": "x", "prompt": "y"}).status_code == 404
    node.work = fake["jobs"]
    r = api.post("/work", json={"title": "Find flights", "prompt": "SLEEP", "reply_to": 3})
    assert r.json()["id"] == "j1" and r.json()["reply_to"] == 3 and "prompt" not in r.json()
    assert api.post("/work", json={"title": "x", "prompt": " "}).status_code == 400
    assert [j["id"] for j in api.get("/work").json()] == ["j1"]
    assert api.post("/work/j1/stop").json()["state"] == "stopped"
    assert api.post("/work/j7/stop").status_code == 404


def test_hub_work_args(monkeypatch):
    hw = load_script("hub-work")
    assert hw.parse(["list"]) == ("list", {})
    assert hw.parse(["stop", "j3"]) == ("stop", {"id": "j3"})
    with pytest.raises(SystemExit):
        hw.parse(["stop", "w3"])
    monkeypatch.setattr("sys.stdin", io.StringIO("Find flights to Lisbon\nunder 200 EUR"))
    assert hw.parse(["Find flights", "-", "--reply-to", "w12"]) == (
        "start",
        {
            "title": "Find flights",
            "prompt": "Find flights to Lisbon\nunder 200 EUR",
            "reply_to": 12,
        },
    )
    assert hw.parse(["list", "check the list"])[1]["reply_to"] is None
    for bad in (["Find flights"], ["Find flights", "  "]):
        with pytest.raises(SystemExit):
            hw.parse(bad)
    rows = hw.rows(
        [
            {
                "id": "j3",
                "state": "done",
                "title": "Find flights",
                "started_at": "2026-11-02T10:00:00+00:00",
                "ended_at": "2026-11-02T10:12:00+00:00",
                "result": "/s/work/j3.md",
            }
        ]
    )
    assert rows == ["j3   done        12m  Find flights  /s/work/j3.md"]


def test_hub_scripts_refuse_to_message_from_a_job(monkeypatch):
    hub = load_script("_hub.py")
    monkeypatch.setattr(hub, "call", lambda req, timeout=30: {"ok": True})
    assert hub.post("/notify", {}) == {"ok": True}
    monkeypatch.setenv("AGENT_HUB_WORKER", "1")
    for path, name in (("/notify", "hub-notify"), ("/peer", "hub-send"), ("/status", "hub-status")):
        with pytest.raises(SystemExit, match=f"{name} is off in hub-work jobs"):
            hub.post(path, {})
    assert hub.post("/threads", {"title": "x"}) == {"ok": True}  # sorting is fine
    script = Path(__file__).resolve().parent.parent / "bin" / "hub-send"
    env = {**os.environ, "AGENT_HUB_WORKER": "1", "AGENT_HUB_NODE_URL": "http://127.0.0.1:9"}
    r = subprocess.run([sys.executable, script, "bmw", "hi"], env=env, capture_output=True)
    assert r.returncode == 1 and b"hub-send is off in hub-work jobs" in r.stderr


SESSIONS = [
    {"id": "ses_job", "title": "[hub-work] j3 Find", "updated": 300, "directory": "CWD"},
    {"id": "ses_child", "title": "sub", "parentID": "ses_main", "updated": 250, "directory": "CWD"},
    {"id": "ses_main", "title": "Main chat", "updated": 200, "directory": "CWD"},
    {"id": "ses_old", "title": "Older chat", "updated": 100, "directory": "CWD"},
    {"id": "ses_other", "title": "Elsewhere", "updated": 400, "directory": "/elsewhere"},
]


def test_opencode_restart_resumes_the_main_session_not_a_job(fake, tmp_path, monkeypatch):
    cwd = str(fake["cwd"])
    rows = json.dumps(SESSIONS).replace("CWD", cwd)
    env = {**fake["env"], "FAKE_SESSIONS": rows}
    assert restart.opencode_session(fake["bin"], cwd, env) == "ses_main"
    # no session in this directory: the newest one that is not a job
    assert restart.opencode_session(fake["bin"], str(tmp_path), env) == "ses_other"
    assert restart.opencode_session(fake["bin"], cwd, {**env, "FAKE_SESSIONS": "[]"}) is None
    assert restart.opencode_session(str(tmp_path / "missing"), cwd, env) is None

    calls_ = []
    start = "OPENCODE_DISABLE_AUTOUPDATE=1 opencode --prompt 'Read rules.md'"
    monkeypatch.setattr("node.tmux.pane_process", lambda t: (42, cwd, start))
    monkeypatch.setattr("node.tmux.children", lambda pid: [])
    monkeypatch.setattr("node.tmux.respawn", lambda *a: calls_.append(a))
    for key in ("FAKE_DIR", "FAKE_SESSIONS"):  # tmux is blocked: the node's own env is used
        monkeypatch.setenv(key, env[key])
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    node.cfg.inbox_log, node.cfg.tmux_target = None, "fake:"
    assert asyncio.run(node.restart())
    argv = shlex.split(calls_[-1][2])
    assert argv == ["OPENCODE_DISABLE_AUTOUPDATE=1", "opencode", "--session", "ses_main"]
    session_list = [c for c in calls(fake["dir"]) if c["argv"][:2] == ["session", "list"]][-1]
    assert session_list["cwd"] == cwd
    monkeypatch.setenv("FAKE_SESSIONS", "[]")
    assert asyncio.run(node.restart())
    assert shlex.split(calls_[-1][2])[-1] == "--continue"
