"""Put bin/statusline-usage in front of the agent CLI's status line, so every host saves its plan
usage for the hub's usage chips without a manual settings.json edit.

A status line command that already runs statusline-usage is left alone. Another command is
wrapped (`statusline-usage sh -c '<command>'`), so it still shows as before; without one the
wrapper runs alone and prints nothing."""

import shlex
import shutil
from pathlib import Path

from .agent_hook import read_json, write_json
from .config import ROOT

SCRIPT = ROOT / "bin" / "statusline-usage"


def install(settings: Path, script: Path = SCRIPT) -> bool:
    """Wrap the status line in `settings` with `script` (other keys stay). A file that does not
    parse is left alone; before a change the file is copied to `<name>.agent-hub.bak`. True when
    the file changed."""
    path = settings.resolve()
    if not path.parent.is_dir():
        return False
    data = read_json(path) if path.exists() else {}
    if path.exists() and not data:
        return False  # unreadable or mid-write: try again at the next start
    line = data.get("statusLine")
    if line is not None and not isinstance(line, dict):
        return False
    line = line or {}
    old = str(line.get("command") or "").strip()
    if script.name in old:
        return False
    ours = shlex.quote(str(script))
    command = f"{ours} sh -c {shlex.quote(old)}" if old else ours
    data["statusLine"] = {**line, "type": "command", "command": command}
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".agent-hub.bak"))
    write_json(path, data, indent=2)
    return True
