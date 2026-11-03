"""Model and effort per scheduled job: kept per prompt, added to the `[scheduled]` line."""

import asyncio
import json
import plistlib
import subprocess
import sys
from pathlib import Path

import httpx

from node import info, job_settings
from node.config import Config
from node.main import Node

SCRIPT = Path(job_settings.__file__)
PROMPT = ["/bin/bash", "/r/assistant/bin/assistant-prompt"]
HUB = {"mailwatch": {"model": "sonnet", "effort": "medium"}, "checkin": {"effort": "high"}}


def launch_agents(tmp_path) -> Path:
    la = tmp_path / "LaunchAgents"
    la.mkdir()
    jobs = {
        "brief": "[scheduled] morning brief",
        "checkin": "[scheduled] check-in",
        "mailwatch": "[scheduled] mail-watch",
        "compact": "/compact",  # not a [scheduled] prompt
    }
    for job, prompt in jobs.items():
        label = f"com.agent-hub.assistant-{job}"
        data = {"Label": label, "ProgramArguments": [*PROMPT, prompt]}
        (la / f"{label}.plist").write_bytes(plistlib.dumps(data))
    session = {"Label": "com.agent-hub.assistant-session", "StartInterval": 300}
    (la / "com.agent-hub.assistant-session.plist").write_bytes(plistlib.dumps(session))
    return la


def make_node(tmp_path, handler=None) -> Node:
    (tmp_path / "assistant").mkdir(exist_ok=True)
    cfg = Config(
        name="n1",
        hub_url="http://hub",
        commands_file=tmp_path / "commands.json",
        inbox_log=tmp_path / "inbox.log",
        assistant_dir=tmp_path / "assistant",
        launch_agents=launch_agents(tmp_path),
    )
    transport = httpx.MockTransport(handler or (lambda r: httpx.Response(200, json={})))
    return Node(cfg, httpx.AsyncClient(transport=transport, base_url="http://hub/api/nodes/n1"))


def test_tagged_adds_model_and_effort_to_a_job_prompt():
    s = {"[scheduled] mail-watch": {"model": "sonnet", "effort": "medium"}}
    assert job_settings.tagged("[scheduled] mail-watch", s) == (
        "[scheduled] mail-watch [model sonnet] [effort medium]"
    )
    only = {"[scheduled] check-in": {"effort": "high"}}
    assert job_settings.tagged("[scheduled] check-in", only) == "[scheduled] check-in [effort high]"
    # no settings, other prompts and other text stay exactly as they are
    assert job_settings.tagged("[scheduled] morning brief", s) == "[scheduled] morning brief"
    assert job_settings.tagged("hello", {"hello": {"model": "opus"}}) == "hello"
    assert job_settings.tagged("[scheduled] mail-watch", {}) == "[scheduled] mail-watch"


def test_by_prompt_keeps_known_values_of_known_jobs():
    prompts = {"mailwatch": "[scheduled] mail-watch", "checkin": "[scheduled] check-in"}
    hub = {
        "mailwatch": {"model": "opus", "effort": "ultra"},
        "checkin": {"model": "gpt-6"},
        "brief": {"model": "haiku"},
        "x": "bad",
    }
    assert job_settings.by_prompt(hub, prompts) == {"[scheduled] mail-watch": {"model": "opus"}}


def test_job_prompts_are_the_allowlisted_scheduled_ones(tmp_path):
    assert info.job_prompts(launch_agents(tmp_path)) == {
        "brief": "[scheduled] morning brief",
        "checkin": "[scheduled] check-in",
        "mailwatch": "[scheduled] mail-watch",
    }


def test_jobs_command_saves_per_prompt_and_register_applies(tmp_path):
    node = make_node(tmp_path, lambda r: httpx.Response(200, json={"prefs": {}, "jobs": HUB}))
    asyncio.run(node.register())
    saved = json.loads((tmp_path / "assistant" / "job-settings.json").read_text())
    assert saved == {
        "[scheduled] mail-watch": {"model": "sonnet", "effort": "medium"},
        "[scheduled] check-in": {"effort": "high"},
    }
    asyncio.run(node.handle({"cmd": "jobs", "jobs": {"brief": {"model": "fable"}}}))
    saved = json.loads((tmp_path / "assistant" / "job-settings.json").read_text())
    assert saved == {"[scheduled] morning brief": {"model": "fable"}}
    # an older hub sends nothing: the saved settings stay
    asyncio.run(node.apply_jobs(None))
    assert json.loads((tmp_path / "assistant" / "job-settings.json").read_text()) == saved


def test_prompt_from_the_app_carries_them(tmp_path):
    node = make_node(tmp_path)
    asyncio.run(node.handle({"cmd": "jobs", "jobs": HUB}))

    def typed(text, kind="text"):
        (tmp_path / "inbox.log").unlink(missing_ok=True)
        asyncio.run(node.handle({"cmd": "deliver", "id": 3, "kind": kind, "text": text}))
        return (tmp_path / "inbox.log").read_text().rstrip("\n").split("\t")[1]

    assert typed("[scheduled] mail-watch") == (
        "[#w3] [scheduled] mail-watch [model sonnet] [effort medium]"
    )
    assert typed("[scheduled] check-in") == "[#w3] [scheduled] check-in [effort high]"
    assert typed("[scheduled] morning brief") == "[#w3] [scheduled] morning brief"
    assert typed("[scheduled] mail-watch", kind="button") == "[#w3] [button] [scheduled] mail-watch"


def run_script(directory, text) -> str:
    cmd = [sys.executable, str(SCRIPT), str(directory), text]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout.rstrip("\n")


def test_script_for_assistant_prompt(tmp_path):
    # no file yet: the text comes back unchanged
    assert run_script(tmp_path, "[scheduled] mail-watch") == "[scheduled] mail-watch"
    job_settings.save(tmp_path, {"[scheduled] mail-watch": {"model": "haiku", "effort": "low"}})
    assert run_script(tmp_path, "[scheduled] mail-watch") == (
        "[scheduled] mail-watch [model haiku] [effort low]"
    )
    assert run_script(tmp_path, "[scheduled] check-in") == "[scheduled] check-in"
    (tmp_path / "job-settings.json").write_text("not json")
    assert run_script(tmp_path, "[scheduled] mail-watch") == "[scheduled] mail-watch"
