import json
import os
import stat

import pytest
from dotenv import dotenv_values

from app import vault

SECRET = "sk-fake-'quoted\" $value#1"


@pytest.fixture
def files(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    names = tmp_path / "secrets.list"
    names.write_text("# comment\nGEMINI_API_KEY\n\nOTHER_TOKEN  # trailing note\nGEMINI_API_KEY\n")
    monkeypatch.setenv("HUB_ENV_FILE", str(env))
    monkeypatch.setenv("HUB_SECRETS_LIST", str(names))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OTHER_TOKEN", raising=False)
    return env, names


@pytest.fixture
def fake_op(tmp_path, monkeypatch):
    """An `op` on PATH that logs its argv and prints a value per field from a fixture file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    store = tmp_path / "op-store.json"
    log = tmp_path / "op-argv.log"
    op = bin_dir / "op"
    op.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"store = json.load(open({str(store)!r}))\n"
        "ref = sys.argv[-1]\n"
        "if ref not in store:\n"
        "    sys.stderr.write(f'[ERROR] could not read secret {ref}: field not found\\n')\n"
        "    sys.exit(1)\n"
        "sys.stdout.write(store[ref])\n"
    )
    op.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return store, log


def test_declared_names_from_the_list(files):
    assert vault.declared() == ["GEMINI_API_KEY", "OTHER_TOKEN"]
    files[1].write_text("lower_case\n")
    with pytest.raises(vault.SyncError):
        vault.declared()


def test_sync_upserts_keeps_other_lines_and_is_owner_only(files):
    env, _ = files
    env.write_text(
        "VAPID_SUBJECT=mailto:a@b.c\nexport GEMINI_API_KEY=old\n# note\nGEMINI_API_KEY=dup\n"
    )
    env.chmod(0o644)
    result = vault.sync(read=lambda ref: SECRET if ref.endswith("/GEMINI_API_KEY") else "tok")
    assert result["synced"] == ["GEMINI_API_KEY", "OTHER_TOKEN"] and result["failed"] == {}
    assert SECRET not in json.dumps(result)
    values = dotenv_values(env)
    assert values["GEMINI_API_KEY"] == SECRET and values["OTHER_TOKEN"] == "tok"
    assert values["VAPID_SUBJECT"] == "mailto:a@b.c"
    assert values["SECRETS_SYNCED_AT"] == result["at"] and result["at"].endswith("Z")
    lines = env.read_text().splitlines()
    assert lines[0] == "VAPID_SUBJECT=mailto:a@b.c" and "# note" in lines
    assert sum(line.startswith(("GEMINI_API_KEY=", "export GEMINI")) for line in lines) == 1
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert not list(env.parent.glob(".env.*.tmp"))


def test_failed_reads_are_reported_and_nothing_read_keeps_the_file(files):
    env, _ = files
    env.write_text("A=1\n")

    def read(ref):
        if ref.endswith("OTHER_TOKEN"):
            raise vault.SyncError(f"{ref}: not found")
        return "k"

    result = vault.sync(read=read)
    assert result["synced"] == ["GEMINI_API_KEY"] and "OTHER_TOKEN" in result["failed"]
    stamp = dotenv_values(env)["SECRETS_SYNCED_AT"]

    def fail(ref):
        raise vault.SyncError("signed out")

    assert vault.sync(read=fail)["at"] is None
    assert dotenv_values(env)["SECRETS_SYNCED_AT"] == stamp


def test_status_never_returns_values(files, monkeypatch):
    env, _ = files
    assert vault.status() == {
        "vault": "assistant",
        "item": "agent-hub",
        "synced_at": None,
        "items": [
            {
                "env": "GEMINI_API_KEY",
                "ref": "op://assistant/agent-hub/GEMINI_API_KEY",
                "set": False,
            },
            {"env": "OTHER_TOKEN", "ref": "op://assistant/agent-hub/OTHER_TOKEN", "set": False},
        ],
    }
    vault.upsert(env, {"GEMINI_API_KEY": SECRET, "SECRETS_SYNCED_AT": "2026-10-29T10:00:00Z"})
    monkeypatch.setenv("OTHER_TOKEN", "from-process")
    out = vault.status()
    assert [i["set"] for i in out["items"]] == [True, True]
    assert out["synced_at"] == "2026-10-29T10:00:00Z"
    assert SECRET not in json.dumps(out) and "from-process" not in json.dumps(out)
    # the file wins over the process env, so a sync works without a restart
    monkeypatch.setenv("GEMINI_API_KEY", "stale")
    assert vault.secret("GEMINI_API_KEY") == SECRET


def test_secrets_endpoint(app, client, anon, files):
    vault.upsert(files[0], {"GEMINI_API_KEY": SECRET})
    r = client.get("/api/settings/secrets")
    assert r.status_code == 200 and SECRET not in r.text
    assert r.json()["items"][0] == {
        "env": "GEMINI_API_KEY",
        "ref": "op://assistant/agent-hub/GEMINI_API_KEY",
        "set": True,
    }
    assert anon.get("/api/settings/secrets").status_code == 401


def test_main_reads_with_op_value_never_on_argv_or_printed(files, fake_op, capsys):
    store, log = fake_op
    store.write_text(json.dumps({"op://assistant/agent-hub/GEMINI_API_KEY": SECRET}))
    assert vault.main() == 1  # OTHER_TOKEN is missing in 1Password
    out = capsys.readouterr()
    assert "ok      GEMINI_API_KEY" in out.out and "failed  OTHER_TOKEN" in out.err
    assert "field not found" in out.err
    assert SECRET not in out.out + out.err
    argv = [json.loads(line) for line in log.read_text().splitlines()]
    assert argv[0] == ["read", "--no-newline", "op://assistant/agent-hub/GEMINI_API_KEY"]
    assert all(SECRET not in " ".join(a) for a in argv)
    assert dotenv_values(files[0])["GEMINI_API_KEY"] == SECRET


def test_op_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(vault.SyncError, match="not installed"):
        vault.op_read("op://assistant/agent-hub/X")
