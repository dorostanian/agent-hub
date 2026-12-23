"""Reasoning effort and model: apply them to the running agent CLI session, and read the level
it used.

`/effort <level>` and `/model <id>` change the running session, and the CLI also saves the value
as the default for new sessions in its settings file. `keep_default` puts the saved effortLevel
and model keys back, so the user's own sessions keep their defaults. The running session keeps
the new values.
"""

import json
import os
import re
import tempfile
import time
from pathlib import Path

LEVELS = ("low", "medium", "high", "xhigh", "max")
# Claude models the hub can pick, with the alias the Agent tool's `model` parameter takes
# (it accepts no full IDs); "default" in the hub means: leave the model alone
CLAUDE_MODELS = {
    "claude-haiku-5-5": "haiku",
    "claude-sonnet-5-5": "sonnet",
    "claude-opus-5-6": "opus",
    "claude-opus-5-5": "opus",
    "claude-fable-5-2": "fable",
    "claude-fable-5-1": "fable",
}
# each API request is logged in the transcript with `"output_config":{"effort":"<level>"}`
USED = re.compile(rb'"output_config":\{"effort":"([a-z]+)"')
TAIL_BYTES = 512 * 1024


def read_settings(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def saved_levels(data: dict | None) -> dict:
    """The effortLevel keys of a settings file (top level and per model) and its model."""
    data = data or {}
    models = data.get("modelSettings") if isinstance(data.get("modelSettings"), dict) else {}
    models = {m: v for m, v in models.items() if isinstance(v, dict) and "effortLevel" in v}
    return {
        "model": data.get("model"),
        "effortLevel": data.get("effortLevel"),
        "models": {m: v["effortLevel"] for m, v in models.items()},
    }


def restore(path: Path, before: dict) -> bool:
    """Put the effortLevel and model keys back to `before` (from saved_levels). Other keys
    stay."""
    data = read_settings(path)
    if data is None or saved_levels(data) == before:
        return False

    def put(d: dict, value, key: str = "effortLevel") -> None:
        if value is None:
            d.pop(key, None)
        else:
            d[key] = value

    put(data, before.get("model"), "model")
    put(data, before["effortLevel"])
    models = data.get("modelSettings") or {}
    for model, conf in list(models.items()):
        if isinstance(conf, dict):
            added = "effortLevel" in conf and model not in before["models"]
            put(conf, before["models"].get(model))
            if added and not conf:  # an entry the CLI made for a model switched to
                del models[model]
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings.")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, path.stat().st_mode & 0o777)
    os.replace(tmp, path)
    return True


def keep_default(path: Path, before: dict, wait: float = 5.0, step: float = 0.25) -> bool:
    """Wait for the CLI to save the new value, then restore the previous saved values."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        data = read_settings(path)  # None while the CLI is mid-write
        if data is not None and saved_levels(data) != before:
            return restore(path, before)
        time.sleep(step)
    return False


def last_used(path: Path | None, size: int = TAIL_BYTES) -> str | None:
    """Effort of the newest API request recorded in a transcript (main session or subagent)."""
    if not path:
        return None
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - size))
            chunk = f.read()
    except OSError:
        return None
    found = USED.findall(chunk)
    return found[-1].decode() if found else None
