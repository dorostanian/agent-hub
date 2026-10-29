"""Per-node shortcut commands, stored in a JSON file next to the assistant."""

import json
import os
import shutil
import tempfile
from pathlib import Path

DEFAULTS = Path(__file__).resolve().parent.parent / "commands.default.json"


def load(path: Path) -> list[dict]:
    if not path.exists():
        shutil.copyfile(DEFAULTS, path)
    return json.loads(path.read_text())


def save(path: Path, commands: list[dict]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".commands-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(commands, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)
