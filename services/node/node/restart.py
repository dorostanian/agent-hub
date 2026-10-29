"""Restart the agent CLI in its tmux pane and resume the same chat, with the pane's own flags."""

import json
import shlex
from pathlib import Path

AGENTS = ("claude", "claude.exe", "opencode")
# claude flags that take a value (so the value is not mistaken for the boot prompt)
VALUE_FLAGS = {
    "--add-dir",
    "--agent",
    "--agents",
    "--allowedTools",
    "--allowed-tools",
    "--append-system-prompt",
    "--disallowedTools",
    "--disallowed-tools",
    "--fallback-model",
    "--input-format",
    "--mcp-config",
    "--model",
    "--name",
    "--output-format",
    "--permission-mode",
    "--plugin-dir",
    "--setting-sources",
    "--settings",
    "--system-prompt",
    "--tools",
}
# the previous session choice; replaced by --resume <id>
DROP = {"-c", "--continue", "--fork-session"}
RESUME = {"-r", "--resume"}
# opencode: these take a value and pick the session or the first prompt
OC_DROP_VALUE = {"-s", "--session", "--prompt"}
PROMPT = (
    "[web] [restart] The user restarted this session from the app. "
    'Send a short "back online" message with hub-notify.'
)


class RestartError(Exception):
    pass


def start_argv(command: str) -> list[str]:
    """tmux shows the start command quoted as one string (`"claude ... 'prompt'"`)."""
    parts = shlex.split(command)
    if len(parts) == 1 and " " in parts[0]:
        parts = shlex.split(parts[0])
    return parts


def session_id(sessions_dir: Path | None, pids: list[int]) -> str | None:
    """The chat a running agent CLI process writes to (`<sessions_dir>/<pid>.json`)."""
    for pid in pids if sessions_dir else []:
        try:
            sid = json.loads((sessions_dir / f"{pid}.json").read_text()).get("sessionId")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(sid, str) and sid:
            return sid
    return None


def resume_argv(argv: list[str], sid: str | None, prompt: str = PROMPT) -> list[str]:
    """The pane's command line with its flags and env prefix kept, the boot prompt and any old
    session choice dropped, plus `--resume <id>` (`--continue` without an id or for opencode)."""
    at = next((i for i, a in enumerate(argv) if Path(a).name in AGENTS), None)
    if at is None:
        raise RestartError("no claude or opencode command found in the pane")
    out, args = argv[: at + 1], argv[at + 1 :]
    opencode = Path(argv[at]).name == "opencode"
    i = 0
    while i < len(args):
        a = args[i]
        nxt = args[i + 1] if i + 1 < len(args) else None
        if a in DROP:
            pass
        elif opencode and a in OC_DROP_VALUE:
            i += 1
        elif a in RESUME:
            # optional value: a session id, never a flag or a prompt
            if nxt and not nxt.startswith("-") and " " not in nxt:
                i += 1
        elif a == "--session-id":
            i += 1
        elif a.startswith("-"):
            out.append(a)
            if a in VALUE_FLAGS and nxt is not None:
                out.append(nxt)
                i += 1
        elif opencode:
            out.append(a)  # opencode's positional is the project dir
        # claude's positional is the boot prompt: dropped
        i += 1
    if opencode:
        return [*out, "--continue"]
    return [*out, *(["--resume", sid] if sid else ["--continue"]), prompt]
