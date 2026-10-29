"""tmux helpers: read the pane, detect the master state, inject text robustly."""

import re
import subprocess
import time

SPINNER = re.compile(r"^\s*[✻✶✳✢✽·]\s+\S[^\n]*…", re.M)


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", *args], capture_output=True, text=True, check=True).stdout


def capture(target: str) -> str:
    return tmux("capture-pane", "-p", "-t", target)


def master_state(pane: str) -> str:
    bottom = "\n".join(pane.rstrip().splitlines()[-30:])
    if "Compacting" in bottom:
        return "compacting"
    if "esc to interrupt" in bottom.lower() or SPINNER.search(bottom):
        return "busy"
    return "idle"


def input_line(pane: str) -> str:
    """Text in the prompt box: from the last line starting with ❯ to the box border."""
    lines = pane.splitlines()
    idx = [i for i, line in enumerate(lines) if line.lstrip().startswith("❯")]
    if not idx:
        return ""
    out = []
    for line in lines[idx[-1] :]:
        if out and line.lstrip().startswith("─"):
            break
        out.append(line.strip().lstrip("❯").strip())
    return " ".join(out)


def send_text(target: str, text: str, retries: int = 3) -> None:
    tmux("send-keys", "-t", target, "-l", "--", text)
    time.sleep(0.3)
    tmux("send-keys", "-t", target, "Enter")
    probe = text[:40]
    for _ in range(retries):
        time.sleep(0.5)
        if probe and probe in input_line(capture(target)):
            tmux("send-keys", "-t", target, "Enter")
        else:
            break


def send_key(target: str, key: str) -> None:
    tmux("send-keys", "-t", target, key)
