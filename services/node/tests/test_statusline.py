import json
import os
import shlex
import subprocess

from node import statusline


def test_install_without_status_line_runs_wrapper_alone(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"model": "opus"}')
    assert statusline.install(path)
    data = json.loads(path.read_text())
    assert data["model"] == "opus"
    assert data["statusLine"] == {
        "type": "command",
        "command": shlex.quote(str(statusline.SCRIPT)),
    }
    assert (tmp_path / "settings.json.agent-hub.bak").read_text() == '{"model": "opus"}'


def test_install_wraps_own_command_and_keeps_its_output(tmp_path):
    path = tmp_path / "settings.json"
    own = 'echo "line: $(cat | head -c 5)"'
    path.write_text(json.dumps({"statusLine": {"type": "command", "command": own, "padding": 0}}))
    assert statusline.install(path)
    line = json.loads(path.read_text())["statusLine"]
    assert line["padding"] == 0
    payload = {"rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 1}}}
    usage = tmp_path / "usage.json"
    r = subprocess.run(
        line["command"],
        shell=True,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={**os.environ, "USAGE_FILE": str(usage)},
    )
    assert r.stdout.strip() == 'line: {"rat'
    assert json.loads(usage.read_text())["five_hour"]["used_percentage"] == 12


def test_install_leaves_wrapped_and_unreadable_files_alone(tmp_path):
    path = tmp_path / "settings.json"
    wrapped = {"statusLine": {"type": "command", "command": "/x/bin/statusline-usage bash a.sh"}}
    path.write_text(json.dumps(wrapped))
    assert not statusline.install(path)
    assert json.loads(path.read_text()) == wrapped
    path.write_text("{not json")
    assert not statusline.install(path)
    assert path.read_text() == "{not json"
    assert not statusline.install(tmp_path / "missing" / "settings.json")


def test_install_twice_changes_once(tmp_path):
    path = tmp_path / "settings.json"
    assert statusline.install(path)
    assert not statusline.install(path)
