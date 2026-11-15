"""assistant/install.sh on Linux renders the systemd user units and enables the compact timer."""

import os
import subprocess
from pathlib import Path

import pytest

ASSISTANT = Path(__file__).resolve().parents[3] / "assistant"


@pytest.fixture
def install(tmp_path):
    """run(*args) -> (stdout, systemctl calls, units dir), with fake systemctl/loginctl."""
    fake = tmp_path / "fakebin"
    fake.mkdir()
    calls = tmp_path / "calls.txt"
    enabled = tmp_path / "enabled"
    # is-enabled answers from a marker file, enable creates it, disable removes it
    (fake / "systemctl").write_text(
        f'#!/bin/bash\necho "systemctl $*" >>"{calls}"\n'
        f'case "$*" in *is-enabled*) [ -f "{enabled}" ] ;; *" enable "*) touch "{enabled}" ;;'
        f' *disable*) rm -f "{enabled}" ;; esac\n'
    )
    (fake / "loginctl").write_text(f'#!/bin/bash\necho "loginctl $*" >>"{calls}"\n')
    for f in fake.iterdir():
        f.chmod(0o755)
    units = tmp_path / "units"
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "PATH": f"{fake}:{os.environ['PATH']}",
        "ASSISTANT_INSTALL_OS": "Linux",
        "ASSISTANT_SYSTEMD_DIR": str(units),
        "USER": "tester",
    }

    def run(*args):
        calls.write_text("")
        r = subprocess.run(
            ["bash", str(ASSISTANT / "install.sh"), *args],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        return r.stdout, calls.read_text().splitlines(), units

    return run


def test_linux_install_renders_and_enables_the_compact_timer(install, tmp_path):
    out, calls, units = install()
    assert "loaded     agent-hub-assistant-compact" in out
    service = (units / "agent-hub-assistant-compact.service").read_text()
    timer = (units / "agent-hub-assistant-compact.timer").read_text()
    repo = ASSISTANT.parent
    assert f"ExecStart=/bin/bash {repo}/assistant/bin/assistant-compact" in service
    assert f"append:{tmp_path}/.local/state/agent-hub-assistant/compact.err" in service
    assert "__" not in service + timer
    assert "OnUnitActiveSec=5min" in timer
    assert "systemctl --user daemon-reload" in calls
    assert "systemctl --user enable -q --now agent-hub-assistant-compact.timer" in calls
    assert "loginctl enable-linger tester" in calls
    # no launchd on Linux
    assert not (tmp_path / "Library").exists()


def test_linux_install_is_idempotent(install):
    install("compact")
    out, calls, _ = install("compact")
    assert "unchanged  agent-hub-assistant-compact" in out
    assert not any("enable -q" in c or "daemon-reload" in c for c in calls)


def test_linux_remove_disables_the_timer_and_deletes_the_units(install):
    install()
    out, calls, units = install("--remove", "compact")
    assert "removed    agent-hub-assistant-compact" in out
    assert "systemctl --user disable --now agent-hub-assistant-compact.timer" in calls
    assert not list(units.glob("agent-hub-assistant-compact.*"))


def test_linux_install_refuses_a_job_without_a_unit(install):
    with pytest.raises(subprocess.CalledProcessError) as e:
        install("brief")
    assert "no Linux unit for brief" in e.value.stderr
