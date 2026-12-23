"""GitHub Copilot CLI (`copilot`, checked on 1.0.105) as an assistant provider: its own home,
launch flags, model settings, sessions and transcript.

The hub's Copilot runs with COPILOT_HOME=<assistant dir>/.copilot, so resume never picks the
user's own Copilot sessions. Each session lives in `session-state/<id>/` with `events.jsonl` (the
transcript) and `inuse.<pid>.lock` while a process has it open. The main model and effort are
launch flags (`--model`, `--reasoning-effort`); the subagent defaults sit in the home's
settings.json under `subagents.agents.<agent>` (`model`, `effortLevel`), read by the `task` tool.
"""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path

# model ids as Copilot names them (dots, unlike the Claude ids elsewhere in the hub)
MODELS = (
    "gpt-6.1-sol",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-6-astra",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "gpt-5.5",
    "gpt-5.4",
    "gpt-5.4-mini",
    "gpt-5.3-codex",
    "gpt-5-mini",
    "claude-sonnet-5.5",
    "claude-sonnet-5",
    "claude-fable-5.2",
    "claude-fable-5.1",
    "claude-fable-5",
    "claude-opus-5.6",
    "claude-opus-5.5",
    "claude-opus-5",
    "claude-opus-4.8",
    "claude-opus-4.8-fast",
    "claude-sonnet-4.6",
    "claude-haiku-5.5",
    "claude-haiku-4.5",
    "mai-code-1.1-flash",
    "gemini-4-argon",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "grok-4.7",
    "grok-4.6",
    "grok-4.5",
    "kimi-k3",
)
DEFAULTS = {
    "main_model": "claude-sonnet-5.5",
    "agents_model": "claude-opus-5.5",
    "main_effort": "low",
    "agents_effort": "xhigh",
}
# the built-in subagent the main session spawns for real work with the `task` tool
AGENTS = ("general-purpose",)
ROUTING = (
    "You run as GitHub Copilot CLI. Delegate substantial work to background subagents with the "
    "task tool (agent_type general-purpose, mode background); the node sets their default model "
    "and effort. "
)
# flags whose value is the session or the first prompt: dropped on a resume
DROP_VALUE = {"-i", "--interactive", "-p", "--prompt", "--session-id", "--connect"}
DROP = {"--continue"}
RESUME = {"-r", "--resume"}
# the main model flags the hub manages
MODEL_FLAGS = {"--model", "--reasoning-effort", "--effort"}
# flags that take a value (so the value is kept with its flag on a resume)
VALUE_FLAGS = MODEL_FLAGS | {
    "--context",
    "--auto-tier",
    "--agent",
    "-n",
    "--name",
    "-C",
    "--log-dir",
    "--log-level",
    "--stream",
    "--output-format",
    "--add-dir",
    "--disable-mcp-server",
    "--enable-mcp-server",
    "--additional-mcp-config",
    "--mcp-github-auth",
    "--max-autopilot-continues",
    "--mode",
    "--plugin-dir",
    "--max-ai-credits",
}
LOCK = re.compile(r"^inuse\.(\d+)\.lock$")
TAIL_BYTES = 512 * 1024


def home(directory: Path) -> Path:
    """The hub's own Copilot home. The first time it copies the login (config.json lists the
    signed-in users, the token stays in the keychain), MCP servers and settings of the user's."""
    path = directory / ".copilot"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    source = Path(os.environ.get("COPILOT_HOME") or Path.home() / ".copilot")
    if source.resolve() != path.resolve():
        for name in ("config.json", "mcp-config.json", "settings.json"):
            if not (path / name).exists() and (source / name).is_file():
                shutil.copyfile(source / name, path / name)
                (path / name).chmod(0o600)
    return path


def home_of(argv: list[str]) -> Path | None:
    """COPILOT_HOME from the env prefix of a command line."""
    for arg in argv:
        if arg.startswith("COPILOT_HOME="):
            return Path(os.path.expanduser(arg.split("=", 1)[1]))
    return None


def command(executable: str, directory: Path, prompt: str, settings: dict, bin_dir: Path) -> list:
    path = home(directory)
    write_settings(path, settings)
    argv = [
        "env",
        f"COPILOT_HOME={path}",
        # trusts the working directory: no "Confirm folder trust" dialog at start
        "COPILOT_ALLOW_ALL=true",
        f"PATH={bin_dir}:{Path(executable).parent}:{os.environ.get('PATH', '')}",
        executable,
        "--yolo",
        "--no-ask-user",
        "--no-auto-update",
        "-i",
        ROUTING + prompt,
    ]
    return options(argv, settings)


def options(argv: list[str], settings: dict) -> list[str]:
    """Replace only the hub-managed main model flags, right after the copilot binary."""
    values = {**DEFAULTS, **settings}
    at = binary_index(argv)
    head, rest, tail = argv[: at + 1], argv[at + 1 :], []
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg in MODEL_FLAGS:
            i += 2
            continue
        if arg.split("=", 1)[0] in MODEL_FLAGS and "=" in arg:
            i += 1
            continue
        tail.append(arg)
        i += 1
    flags = ["--model", values["main_model"], "--reasoning-effort", values["main_effort"]]
    return [*head, *flags, *tail]


def flags(argv: list[str]) -> tuple[str | None, str | None]:
    """(--model, --reasoning-effort) of a command line."""
    found: dict[str, str] = {}
    for i, arg in enumerate(argv):
        name, _, value = arg.partition("=")
        if name in MODEL_FLAGS:
            value = value or (argv[i + 1] if i + 1 < len(argv) else "")
            found["--model" if name == "--model" else "effort"] = value
    return found.get("--model"), found.get("effort")


def command_name(arg: str) -> str:
    """The agent name of one argv item. The npm install runs copilot as `node .../npm-loader.js`."""
    name = Path(arg).name
    return "copilot" if name in ("npm-loader.js", "index.js") and "copilot" in arg else name


def binary_index(argv: list[str]) -> int:
    """Where the copilot binary sits: after `env` and its K=v pairs."""
    named = [i for i, a in enumerate(argv) if "=" not in a and command_name(a) == "copilot"]
    if named:
        return named[0]
    return next(i for i, a in enumerate(argv) if a != "env" and "=" not in a)


def write_settings(path: Path, settings: dict) -> bool:
    """Set the subagent defaults in <home>/settings.json; other keys stay. True when changed.
    `auto` leaves the subagent model to Copilot (the key is removed)."""
    values = {**DEFAULTS, **settings}
    file = path / "settings.json"
    try:
        data = json.loads(file.read_text())
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    before = json.dumps(data, sort_keys=True)
    subagents = data.setdefault("subagents", {})
    agents = subagents.setdefault("agents", {})
    for name in AGENTS:
        conf = agents.setdefault(name, {})
        conf["effortLevel"] = values["agents_effort"]
        if values["agents_model"] == "auto":
            conf.pop("model", None)
        else:
            conf["model"] = values["agents_model"]
    if json.dumps(data, sort_keys=True) == before:
        return False
    fd, tmp = tempfile.mkstemp(dir=path, prefix=".settings.")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=2) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, file)
    return True


def resume(out: list[str], args: list[str], sid: str | None, prompt: str) -> list[str]:
    """The command line with its flags kept, the old prompt and session choice dropped, plus
    `--resume=<id>` (`--continue` without one) and `-i <prompt>`."""
    i = 0
    while i < len(args):
        arg = args[i]
        nxt = args[i + 1] if i + 1 < len(args) else None
        name = arg.split("=", 1)[0]
        if arg in DROP or (name in DROP_VALUE | RESUME and "=" in arg):
            pass
        elif arg in DROP_VALUE:
            i += 1
        elif arg in RESUME:
            # optional value: a session id, never a flag or a prompt
            if nxt and not nxt.startswith("-") and " " not in nxt:
                i += 1
        elif arg.startswith("-"):
            out.append(arg)
            if arg in VALUE_FLAGS and nxt is not None:
                out.append(nxt)
                i += 1
        # a positional is not part of copilot's interface: dropped
        i += 1
    return [*out, f"--resume={sid}" if sid else "--continue", "-i", prompt]


def session_id(path: Path | None, pids: list[int]) -> str | None:
    """The session a running copilot process holds (`inuse.<pid>.lock`), else the newest."""
    root = path / "session-state" if path else None
    if not root or not root.is_dir():
        return None
    dirs = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".")]
    for d in dirs:
        for f in d.iterdir():
            if (m := LOCK.match(f.name)) and int(m.group(1)) in pids:
                return d.name
    newest = max(
        (d for d in dirs if (d / "events.jsonl").is_file()),
        key=lambda d: (d / "events.jsonl").stat().st_mtime,
        default=None,
    )
    return newest.name if newest else None


def transcript(path: Path | None, pids: list[int]) -> Path | None:
    sid = session_id(path, pids)
    file = path / "session-state" / sid / "events.jsonl" if path and sid else None
    return file if file and file.is_file() else None


def events(path: Path | None, size: int = TAIL_BYTES) -> list[dict]:
    """The last events of a transcript (a partial first line is skipped)."""
    if not path:
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - size))
            chunk = f.read()
    except OSError:
        return []
    lines = chunk.split(b"\n")
    if end > size:
        lines = lines[1:]
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict):
            out.append(e)
    return out


def state(rows: list[dict]) -> str | None:
    """busy, compacting or idle from the transcript; None without events."""
    if not rows:
        return None
    current, compacting, final = "idle", False, False
    for e in rows:
        kind = e.get("type")
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if kind == "session.compaction_start":
            compacting = True
        elif kind == "session.compaction_complete":
            compacting = False
        elif kind in ("user.message", "assistant.turn_start", "tool.execution_start"):
            current, final = "busy", False
        elif kind == "assistant.message":
            final = not data.get("toolRequests")
        elif kind == "assistant.turn_end" and final:
            current = "idle"
        elif kind in (
            "session.idle",
            "assistant.idle",
            "agent.interrupted",
            "session.error",
            "session.shutdown",
        ):
            current = "idle"
    return "compacting" if compacting else current


def used(rows: list[dict]) -> tuple[str | None, str | None]:
    """(model, reasoning effort) of the newest request in the transcript."""
    model = effort = None
    for e in rows:
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        kind = e.get("type")
        if kind == "session.model_change":
            model = data.get("newModel") or model
            effort = data.get("reasoningEffort") or effort
        elif kind == "session.auto_mode_resolved":
            model = data.get("chosenModel") or model
        elif kind == "assistant.message" and data.get("model"):
            model = data["model"]
    return model, effort
