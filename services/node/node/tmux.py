"""tmux helpers: read the pane, detect the master state, inject text robustly."""

import re
import subprocess
import threading
import time

SPINNER = re.compile(r"^\s*[✻✶✳✢✽·]\s+\S[^\n]*…", re.M)
# The CLI's own compacting line; a chat line that only mentions compacting is not one.
COMPACTING = re.compile(r"^\s*(?:[✻✶✳✢✽·*]\s+)?Compacting conversation", re.M)
SPINNER_TEXT = re.compile(r"^\s*[✻✶✳✢✽·]\s+(\S[^\n]*?…)")
TOOL_CALL = re.compile(r"^⏺ ([A-Za-z][\w .:-]*?)\((.*?)\)?\s*$")
TOOL_SUMMARY = re.compile(
    r"^\s*((?:Ran|Running|Read|Reading|Searched|Searching|Wrote|Writing|Edited|Editing"
    r"|Updated|Updating|Listed|Listing|Fetched|Fetching) \d+ \w[^\n]*?)\s*(?:\(.*)?$"
)
ACTIVITY_MAX = 140
# footer of the agent CLI while background work runs, e.g. "⏵⏵ bypass permissions on · 1 shell"
BACKGROUND = re.compile(r"·\s*(\d+)\s+(?:shells?|background tasks?)\b")
# opencode: input box of ┃ lines above a ╹▀▀▀ border, status line below it
OC_BORDER = "╹▀▀▀"
OC_BUSY = re.compile(r"esc (?:again to )?interrupt")
OC_TOOL = re.compile(r"^\s+[→←✱%◇◈⚙] (.+)$")
OC_BASH = re.compile(r"^\s*┃  \$ (.+)$")
OC_BASH_RUNNING = re.compile(r"^\s*┃  [\u2800-\u28ff] (.+)$")
# hub CLI calls carry an HTML payload: the activity line names what they do instead
HUB_CALL = re.compile(r"^(?:cd [^&]*&&\s*)*(?:\S*/)?(hub-notify|hub-status|hub-send)\b")
HUB_LABEL = {
    "hub-notify": "Sending message",
    "hub-status": "Updating status",
    "hub-send": "Messaging peer",
}
# opencode shows no spinner verb while the model thinks: a finished hub call stays the
# newest tool line, and "Sending message" read as stuck (2026-11-02, BMW)
HUB_DONE = {
    "hub-notify": "Sent message",
    "hub-status": "Updated status",
    "hub-send": "Messaged peer",
}
TAG = re.compile(r"</?[a-zA-Z][^>]*>")
COPILOT_FOOTER = re.compile(r"Session: [\d.]+ AIC used|· / commands · \? help")


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", *args], capture_output=True, text=True, check=True).stdout


def capture(target: str) -> str:
    return tmux("capture-pane", "-p", "-t", target)


def is_opencode(pane: str) -> bool:
    """The last prompt box marker is opencode's border, not Claude's ❯."""
    marks = [m for line in pane.splitlines() if (m := line.lstrip()).startswith(("❯", OC_BORDER))]
    return bool(marks) and marks[-1].startswith(OC_BORDER)


def is_codex(pane: str) -> bool:
    """Codex's prompt starts with ›. Claude Code shows a subagent's message as "› Message from
    @...", but its own prompt is ❯."""
    lines = [line.lstrip() for line in pane.splitlines()]
    return any(x.startswith("›") for x in lines) and not any(x.startswith("❯") for x in lines)


def is_copilot(pane: str) -> bool:
    """Copilot's prompt box looks like Claude's (❯ between rules); its footer and status line
    do not: "Session: 0.18 AIC used", "· / commands · ? help"."""
    return bool(COPILOT_FOOTER.search(pane))


def provider(pane: str) -> str:
    if is_copilot(pane):
        return "copilot"
    return "opencode" if is_opencode(pane) else "codex" if is_codex(pane) else "claude"


def _oc_box(lines: list[str]) -> tuple[int, int]:
    """(first line, border line) of the opencode input box; the line above the border is
    the agent/model line. Above the box: a QUEUED message, the slash popup or the chat."""
    end = max(i for i, line in enumerate(lines) if line.lstrip().startswith(OC_BORDER))
    start = end
    while start > 0:
        line = lines[start - 1].strip()
        if not line.startswith("┃") or (line.endswith(("QUEUED", "┃")) and len(line) > 1):
            break
        start -= 1
    return start, end


def master_state(pane: str) -> str:
    if is_opencode(pane):
        lines = pane.rstrip().splitlines()
        if not OC_BUSY.search("\n".join(lines[_oc_box(lines)[1] :])):
            return "idle"
        footers = [line.strip() for line in lines if line.strip().startswith("▣")]
        return "compacting" if footers and "Compaction ·" in footers[-1] else "busy"
    bottom = "\n".join(pane.rstrip().splitlines()[-30:])
    if COMPACTING.search(bottom):
        return "compacting"
    if "esc to interrupt" in bottom.lower() or SPINNER.search(bottom):
        return "busy"
    return "idle"


def background_tasks(pane: str) -> int:
    """Background shells/tasks the CLI footer shows below the prompt box (0 if none)."""
    lines = pane.rstrip().splitlines()
    idx = [i for i, line in enumerate(lines) if line.lstrip().startswith(("❯", "›"))]
    footer = lines[idx[-1] + 1 :] if idx else lines[-8:]
    return sum(int(m.group(1)) for line in footer for m in BACKGROUND.finditer(line))


def _chat_lines(pane: str) -> list[str]:
    """Pane lines above the prompt box (drops the input and footer)."""
    lines = pane.rstrip().splitlines()
    if is_opencode(pane):
        return lines[: _oc_box(lines)[0]]
    idx = [i for i, line in enumerate(lines) if line.lstrip().startswith(("❯", "›"))]
    if idx:
        lines = lines[: idx[-1]]
        while lines and (not lines[-1].strip() or lines[-1].lstrip().startswith("─")):
            lines.pop()
    return lines


def _tool(name: str, args: str, done: bool = False) -> str:
    if name == "Bash" and (m := HUB_CALL.match(args)):
        return (HUB_DONE if done else HUB_LABEL)[m.group(1)]
    return f"{name}({args})" if args else name


def pane_activity(pane: str) -> str:
    """Short 'what is happening now' text: spinner verb plus the latest tool call."""
    lines = _chat_lines(pane)
    oc = is_opencode(pane)
    spinner, tool = "", ""
    for line in lines[-30:]:
        if m := (OC_BASH_RUNNING if oc else SPINNER_TEXT).match(line):
            spinner = m.group(1).strip()
    for line in reversed(lines):
        if oc:
            if m := OC_TOOL.match(line):
                tool = m.group(1).strip()
                break
            if m := OC_BASH.match(line):
                # no running bash (its spinner line): the call is over
                tool = _tool("Bash", m.group(1).strip(), done=not spinner)
                break
            continue
        if m := TOOL_CALL.match(line):
            args = " ".join(m.group(2).split())
            tool = _tool(m.group(1).strip(), args)
            break
        if m := TOOL_SUMMARY.match(line):
            tool = m.group(1).strip()
            break
    text = TAG.sub("", " · ".join(t for t in (spinner, tool) if t))
    return text if len(text) <= ACTIVITY_MAX else text[: ACTIVITY_MAX - 1] + "…"


def input_line(pane: str) -> str:
    """Text in the prompt box: from the last line starting with ❯ to the box border."""
    lines = pane.splitlines()
    if is_opencode(pane):
        start, end = _oc_box(lines)
        return " ".join(t for line in lines[start : end - 1] if (t := line.strip(" ┃")))
    idx = [i for i, line in enumerate(lines) if line.lstrip().startswith(("❯", "›"))]
    if not idx:
        return ""
    out = []
    for line in lines[idx[-1] :]:
        if out and (line.lstrip().startswith("─") or (is_codex(pane) and not line.strip())):
            break
        out.append(line.strip().lstrip("❯›").strip())
    return " ".join(out)


# one line at a time: the node types messages and commands from several tasks
_typing = threading.Lock()


def send_text(target: str, text: str, retries: int = 3) -> None:
    with _typing:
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


def queued_visible(pane: str, tag: str) -> bool:
    """The message shows above the prompt box: queued while busy or compacting (the CLI may log
    it late or with empty content), or already taken. Tags are unique per message, so seeing
    one there means it was submitted (2026-11-15: queued messages were typed up to 3 times)."""
    return tag in "\n".join(_chat_lines(pane))


class PaneMissing(Exception):
    """The tmux session (or pane) of the target is not there."""


def pane_process(target: str) -> tuple[int, str, str]:
    """(pid, current dir, start command) of the pane; the start command is empty when the pane
    was started with the default shell."""
    fmt = "#{pane_pid}\t#{pane_current_path}\t#{pane_start_command}"
    try:
        out = tmux("display", "-p", "-t", target, fmt).rstrip("\n")
    except subprocess.CalledProcessError as e:
        raise PaneMissing(f"assistant tmux session not running ({e.stderr.strip()})") from None
    pid, cwd, cmd = (out.split("\t", 2) + ["", ""])[:3]
    if not pid:
        # tmux 3.6 prints empty fields (exit 0) for a session that is gone
        raise PaneMissing(f"assistant tmux session not running ({target})")
    return int(pid), cwd, cmd


def environment(target: str) -> dict:
    """The env a new process in the target's session gets: tmux's global env, then the
    session's (a `-NAME` line removes NAME)."""
    env: dict[str, str] = {}
    for scope in (["-g"], ["-t", target]):
        for line in tmux("show-environment", *scope).splitlines():
            if line.startswith("-"):
                env.pop(line[1:], None)
            elif "=" in line:
                key, value = line.split("=", 1)
                env[key] = value
    return env


def exists(target: str) -> bool:
    try:
        pane_process(target)
    except PaneMissing:
        return False
    return True


def children(pid: int) -> list[int]:
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def process_args(pid: int) -> str:
    ps = ["ps", "-o", "args=", "-p", str(pid)]
    return subprocess.run(ps, capture_output=True, text=True).stdout.strip()


def set_environment(target: str, key: str, value: str) -> None:
    """Set `key` in the target's session env: processes started in it later get it."""
    tmux("set-environment", "-t", target.split(":", 1)[0], key, value)


def respawn(target: str, cwd: str, command: str) -> None:
    """Kill the pane's process and run `command` in the same pane (the session's env stays)."""
    tmux("respawn-pane", "-k", "-t", target, "-c", cwd, command)


def send_key(target: str, key: str) -> None:
    tmux("send-keys", "-t", target, key)


def confirm_model_switch(target: str, wait: float = 2.0, step: float = 0.25) -> bool:
    """`/model` asks "Switch model?" while the prompt cache is warm; Enter picks the first
    option, "Yes, switch to <model>". False when no such prompt showed up within `wait`."""
    deadline = time.monotonic() + wait
    while True:
        pane = capture(target)
        if "Switch model?" in pane and "Yes, switch to" in pane:
            send_key(target, "Enter")
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(step)


def interrupt(target: str) -> None:
    """Escape; opencode only interrupts on a second one ("esc again to interrupt")."""
    send_key(target, "Escape")
    time.sleep(0.3)
    if "esc again to interrupt" in "\n".join(capture(target).rstrip().splitlines()[-3:]):
        send_key(target, "Escape")
