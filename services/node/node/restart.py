"""Restart the agent CLI in its tmux pane and resume the same chat, with the pane's own flags."""

import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from . import copilot

AGENTS = ("claude", "claude.exe", "opencode", "codex", "copilot")
SHELLS = ("sh", "bash", "zsh")
# how a resumed shell-wrapped start runs its agent: the argv follows as $0 "$@"
REWRAP = 'exec "$0" "$@"'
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
    "--effort",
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
# a fresh chat instead of a compaction (assistant-compact, ASSISTANT_RESTART_INSTEAD_OF_COMPACT)
FRESH_PROMPT = (
    "[restart] Fresh session instead of a compaction. Read {dir}/rules.md and "
    "{dir}/rules.local.md (if it exists) and follow them from now on. Rebuild the pinned status "
    "and waiting items from `hub-thread list`, `hub-thread note` and `hub-checklist list`. "
    'Then send one short "back online" message with hub-notify, nothing else.'
)


class RestartError(Exception):
    pass


def start_argv(command: str) -> list[str]:
    """tmux shows the start command quoted as one string (`"claude ... 'prompt'"`)."""
    parts = shlex.split(command)
    if len(parts) == 1 and " " in parts[0]:
        parts = shlex.split(parts[0])
    if parts and Path(parts[0]).name == "assistant-wait-ports":
        # `assistant-wait-ports 8080 8002; claude ...` (assistant-session): shlex.join would quote
        # the `;` and make the agent's command line arguments of the wait script
        end = next((i for i, p in enumerate(parts) if p.endswith(";")), -1)
        parts = parts[end + 1 :]
    return parts


def shell_wrapper(argv: list[str]) -> tuple[list[str], list[str]] | None:
    """A launcher that runs the agent inside a shell (`zsh -ic 'exec claude ... "$0"' '<prompt>'`,
    to load the shell's rc files): (the shell and its -c flags, the agent's own argv with $0..$9
    and "$@" filled in). None for any other command line."""
    if len(argv) < 3 or Path(argv[0]).name not in SHELLS or not re.fullmatch(r"-\w*c\w*", argv[1]):
        return None
    params, inner = argv[3:], []
    try:
        words = shlex.split(argv[2])
    except ValueError:
        return None
    for word in words[1:] if words[:1] == ["exec"] else words:
        if word == "$@":
            inner += params[1:]
        elif re.fullmatch(r"\$\d", word):
            inner += params[int(word[1]) : int(word[1]) + 1]
        else:
            inner.append(word)
    return (argv[:2], inner) if agent_at(inner) is not None else None


def agent_argv(argv: list[str]) -> list[str]:
    """The agent's own command line: the one inside a shell wrapper, else `argv` itself."""
    wrapped = shell_wrapper(argv)
    return wrapped[1] if wrapped else argv


def agent_at(argv: list[str]) -> int | None:
    """Where the agent CLI sits in a command line (after an env prefix)."""
    return next(
        (i for i, a in enumerate(argv) if "=" not in a and copilot.command_name(a) in AGENTS), None
    )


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


def agent_name(argv: list[str]) -> str | None:
    """The agent CLI the command line runs (claude, opencode, ...)."""
    at = agent_at(argv := agent_argv(argv))
    return None if at is None else copilot.command_name(argv[at])


def opencode_session(binary: str, cwd: str, env: dict | None = None) -> str | None:
    """The main OpenCode chat (2026-11-02): the newest top-level session that is not a hub-work
    job (title `[hub-work] ...`), one in `cwd` first. `--continue` would pick the newest session,
    often a job's."""
    try:
        out = subprocess.run(
            [binary, "session", "list", "--format", "json"],
            cwd=cwd or None,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
        rows = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    rows = [
        r
        for r in (rows if isinstance(rows, list) else [])
        if isinstance(r, dict)
        and isinstance(r.get("id"), str)
        and not (r.get("parentID") or r.get("parentId"))
        and not str(r.get("title") or "").startswith("[hub-work]")
    ]
    here = [r for r in rows if os.path.realpath(str(r.get("directory"))) == os.path.realpath(cwd)]
    best = max(here or rows, key=lambda r: r.get("updated") or 0, default=None)
    return best["id"] if best else None


def with_flags(argv: list[str], flags: dict[str, str]) -> list[str]:
    """The command line with each flag in `flags` set to its value, right after the agent CLI
    (any old value dropped), so a restart keeps the hub's main model and effort."""
    if wrapped := shell_wrapper(argv):
        return [*wrapped[0], REWRAP, *with_flags(wrapped[1], flags)]
    at = agent_at(argv)
    if at is None or not flags:
        return argv
    args, rest, i = argv[at + 1 :], [], 0
    while i < len(args):
        if args[i] in flags:
            i += 2
            continue
        rest.append(args[i])
        i += 1
    added = [x for flag, value in flags.items() for x in (flag, value)]
    return [*argv[: at + 1], *added, *rest]


def flag_value(argv: list[str], flag: str) -> str | None:
    """The value a flag has in the agent's command line (None: not set)."""
    args = agent_argv(argv)
    return next((args[i + 1] for i in range(len(args) - 1) if args[i] == flag), None)


def resume_argv(
    argv: list[str], sid: str | None, prompt: str = PROMPT, fresh: bool = False
) -> list[str]:
    """The pane's command line with its flags and env prefix kept, the boot prompt and any old
    session choice dropped, plus `--resume <id>` (opencode: `--session <id>`, copilot:
    `--resume=<id> -i <prompt>`), `--continue` without an id. A shell-wrapped start stays in its
    shell: `zsh -ic 'exec "$0" "$@"' claude ... --resume <id> <prompt>`. `fresh` (Claude only):
    a new chat, no resume flag at all."""
    if wrapped := shell_wrapper(argv):
        return [*wrapped[0], REWRAP, *resume_argv(wrapped[1], sid, prompt, fresh)]
    at = agent_at(argv)
    if at is None:
        raise RestartError("no supported agent command found in the pane")
    out, args = argv[: at + 1], argv[at + 1 :]
    if fresh and Path(argv[at]).name != "claude":
        raise RestartError("a fresh restart is only supported for claude")
    if Path(argv[at]).name == "codex":
        return codex_resume(out, args, prompt)
    if copilot.command_name(argv[at]) == "copilot":
        return copilot.resume(out, args, sid, prompt)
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
        return [*out, *(["--session", sid] if sid else ["--continue"])]
    if fresh:
        return [*out, prompt]
    return [*out, *(["--resume", sid] if sid else ["--continue"]), prompt]


def codex_resume(out: list[str], args: list[str], prompt: str) -> list[str]:
    """Codex uses a resume subcommand; -c is config, not Claude's continue flag."""
    value_flags = {
        "-c",
        "--config",
        "-m",
        "--model",
        "-p",
        "--profile",
        "-s",
        "--sandbox",
        "-a",
        "--ask-for-approval",
        "-C",
        "--cd",
        "--add-dir",
        "--enable",
        "--disable",
        "--remote",
        "--remote-auth-token-env",
        "--local-provider",
    }
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in value_flags:
            if i + 1 >= len(args):
                raise RestartError(f"Missing value for {arg}")
            out.extend(args[i : i + 2])
            i += 2
            continue
        if arg.startswith("-") and arg not in {"--last", "--all", "--include-non-interactive"}:
            out.append(arg)
        i += 1
    return [*out, "resume", "--last", prompt]
