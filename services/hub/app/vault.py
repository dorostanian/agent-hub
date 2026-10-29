"""Secrets from 1Password into the hub's .env, and their status for the Settings panel.

Every name in `secrets.list` is read from op://assistant/agent-hub/<NAME> with `op read` and
written into services/hub/.env (mode 0600) as NAME=value, plus a SECRETS_SYNCED_AT line.
Values travel only through the `op` stdout pipe into the file: never on argv, never printed.
The hub reads them from the file when used, so a sync needs no restart.

    uv run python -m app.vault        (or: task secrets:sync)
"""

import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
VAULT = "assistant"
ITEM = "agent-hub"
SYNCED_AT = "SECRETS_SYNCED_AT"
NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
PLAIN = re.compile(r"^[A-Za-z0-9_./:+=@-]*$")


class SyncError(Exception):
    pass


def env_file() -> Path:
    return Path(os.getenv("HUB_ENV_FILE") or ROOT / ".env")


def list_file() -> Path:
    return Path(os.getenv("HUB_SECRETS_LIST") or ROOT / "secrets.list")


def declared(path: Path | None = None) -> list[str]:
    """Env var names from secrets.list (comments and blank lines skipped)."""
    path = path or list_file()
    if not path.is_file():
        return []
    names = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if not NAME.match(line):
            raise SyncError(f"{path.name}: invalid env var name {line!r}")
        if line not in names:
            names.append(line)
    return names


def ref(name: str) -> str:
    return f"op://{VAULT}/{ITEM}/{name}"


def env_values(path: Path | None = None) -> dict[str, str | None]:
    path = path or env_file()
    return dotenv_values(path) if path.is_file() else {}


def secret(name: str) -> str | None:
    """The current value: the .env file first (a sync takes effect at once), then the process."""
    return env_values().get(name) or os.environ.get(name) or None


def status() -> dict:
    """What Settings shows: names, refs, set or missing, last sync. Never a value."""
    values = env_values()
    return {
        "vault": VAULT,
        "item": ITEM,
        "synced_at": values.get(SYNCED_AT) or None,
        "items": [
            {"env": n, "ref": ref(n), "set": bool(values.get(n) or os.environ.get(n))}
            for n in declared()
        ],
    }


def quote(value: str) -> str:
    if PLAIN.match(value):
        return value
    if "'" not in value and "\n" not in value:
        return f"'{value}'"  # literal in dotenv: no escapes, no ${VAR} expansion
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def upsert(path: Path, values: dict[str, str]) -> None:
    """Replace or append NAME=value lines, keep every other line, write atomically as 0600."""
    lines = path.read_text().splitlines() if path.is_file() else []
    todo = dict(values)
    out = []
    for line in lines:
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if m and m.group(1) in values:
            if m.group(1) in todo:
                out.append(f"{m.group(1)}={quote(todo.pop(m.group(1)))}")
            continue  # a duplicate line of a synced name is dropped
        out.append(line)
    out += [f"{k}={quote(v)}" for k, v in todo.items()]
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(out) + "\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    path.chmod(0o600)


def op_read(reference: str) -> str:
    """One field from 1Password; the value comes back over the stdout pipe only."""
    try:
        r = subprocess.run(
            ["op", "read", "--no-newline", reference],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError:
        raise SyncError("the 1Password CLI (op) is not installed") from None
    except subprocess.TimeoutExpired:
        raise SyncError(f"{reference}: op read timed out (sign in with `op signin`?)") from None
    if r.returncode != 0 or not r.stdout:
        reason = (r.stderr.strip().splitlines() or ["empty value"])[-1][:200]
        raise SyncError(f"{reference}: {reason}")
    return r.stdout


def sync(path: Path | None = None, names: list[str] | None = None, read=op_read) -> dict:
    """Read every declared name and upsert the ones found. Returns names only, no values."""
    path = path or env_file()
    names = declared() if names is None else names
    got: dict[str, str] = {}
    failed: dict[str, str] = {}
    for n in names:
        try:
            got[n] = read(ref(n))
        except SyncError as e:
            failed[n] = str(e)
    stamp = None
    if got:  # nothing read (op signed out): leave the file and the last sync time alone
        stamp = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        upsert(path, {**got, SYNCED_AT: stamp})
    return {"synced": list(got), "failed": failed, "at": stamp, "file": str(path)}


def main() -> int:
    try:
        names = declared()
    except SyncError as e:
        print(e, file=sys.stderr)
        return 1
    if not names:
        print(f"no names in {list_file()}")
        return 0
    result = sync(names=names)
    for n in result["synced"]:
        print(f"ok      {n}  <- {ref(n)}")
    for n, why in result["failed"].items():
        print(f"failed  {n}  {why}", file=sys.stderr)
    if result["at"]:
        print(f"wrote {result['file']} (0600) at {result['at']}")
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
