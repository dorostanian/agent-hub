import os
import shutil
import subprocess
from pathlib import Path

FO = Path(__file__).resolve().parents[3] / "deploy" / "failover"


def sh(script: str, **env) -> subprocess.CompletedProcess:
    e = {**os.environ, "HUB_FAILOVER": "off", "FAILOVER_ALLOW": "", **env}
    e.pop("FAILOVER_DENY", None)
    return subprocess.run(["bash", "-c", script], env=e, capture_output=True, text=True)


def promotable(host: str, **env) -> bool:
    return sh(f'. "{FO}/lib.sh"; promotable {host}', **env).returncode == 0


def test_t_and_tokyo_never_promote():
    assert not promotable("t")
    assert not promotable("martingale-tokyo")
    assert promotable("mondrio") and promotable("some-linux-box")


def test_allow_list_limits_and_deny_wins():
    assert not promotable("mondrio", FAILOVER_ALLOW="bmw")
    assert promotable("bmw", FAILOVER_ALLOW="bmw")
    assert not promotable("t", FAILOVER_ALLOW="t")


def test_every_script_refuses_while_off(tmp_path):
    # a copy without failover.local.env: on a live hub that file says on, and the real
    # promote.sh would run
    fo = tmp_path / "deploy" / "failover"
    shutil.copytree(FO, fo, ignore=shutil.ignore_patterns("failover.local.env"))
    for name in ("promote.sh", "stepdown.sh", "replicate.sh", "watch.sh"):
        r = sh(f'"{fo}/{name}"')
        assert r.returncode == 1 and "HUB_FAILOVER is off" in r.stderr, name
