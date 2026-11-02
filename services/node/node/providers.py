"""Installed CLI providers and persisted per-provider launch commands."""

import json
import os
import re
import shlex
import shutil
from pathlib import Path

try:
    from . import copilot
except ImportError:  # run as a script by assistant/bin/_env.sh
    import copilot  # type: ignore[no-redef]

NAMES = ("claude", "opencode", "codex", "copilot")
SHELLS = ("sh", "bash", "zsh")
CODEX_MODELS = ("gpt-6-luna", "gpt-6.1-sol", "gpt-6-astra")
CODEX_DEFAULTS = {
    "main_model": "gpt-6-luna",
    "agents_model": "gpt-6.1-sol",
    "main_effort": "low",
    "agents_effort": "xhigh",
}
CODEX_ROUTING = (
    "You are the main coordinator: handle short replies and routing yourself. "
    "Delegate substantial research, coding, and analysis to subagents, then verify and summarize "
    "their results. Use the configured subagent model and effort defaults; do not override them "
    "unless the user asks. "
)


def binary(name: str) -> str:
    if name not in NAMES:
        raise ValueError("Unsupported provider")
    override = os.getenv(f"{name.upper()}_BIN")
    if override:
        return os.path.expanduser(override)
    if found := shutil.which(name):
        return found
    candidates = list(Path.home().glob(f".nvm/versions/node/*/bin/{name}"))
    return str(max(candidates, key=lambda p: p.stat().st_mtime)) if candidates else ""


def installed() -> list[str]:
    return [name for name in NAMES if binary(name)]


def load(directory: Path) -> dict:
    try:
        data = json.loads((directory / "provider-state.json").read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(directory: Path, state: dict) -> None:
    path = directory / "provider-state.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state))
    temp.chmod(0o600)
    temp.replace(path)


def boot(directory: Path) -> str:
    return (
        f"Read {directory}/rules.md and {directory}/rules.local.md (if it exists) "
        'and follow them from now on. Then send a short "online" message with hub-notify.'
    )


def command(name: str, directory: Path) -> list[str]:
    executable = binary(name)
    if not executable:
        raise ValueError(f"{name} is not installed on this host")
    prompt = boot(directory)
    if name == "codex":
        home = codex_home(directory)
        argv = [
            "env",
            f"CODEX_HOME={home}",
            f"PATH={Path(__file__).resolve().parent.parent / 'bin'}:"
            f"{Path(executable).parent}:{os.environ.get('PATH', '')}",
            executable,
            "--no-daemon",
            "--no-alt-screen",
            "-a",
            "never",
            "-s",
            "workspace-write",
            "-c",
            "sandbox_workspace_write.network_access=true",
            CODEX_ROUTING + prompt,
        ]
        return codex_options(argv, load(directory).get("codex_settings", {}))
    if name == "copilot":
        bin_dir = Path(__file__).resolve().parent.parent / "bin"
        settings = load(directory).get("copilot_settings", {})
        return copilot.command(executable, directory, prompt, settings, bin_dir)
    if name == "opencode":
        return [executable, "--prompt", prompt]
    return [executable, "--dangerously-skip-permissions", prompt]


def command_provider(command: str) -> str | None:
    from .restart import start_argv

    try:
        argv = start_argv(command)
        # a shell wrapper (`zsh -ic 'exec claude ... "$0"' '<prompt>'`): the agent is in the script
        if len(argv) > 2 and Path(argv[0]).name in SHELLS and re.fullmatch(r"-\w*c\w*", argv[1]):
            argv = shlex.split(argv[2])
        return next(
            (Path(arg).name for arg in argv if "=" not in arg and Path(arg).name in NAMES),
            None,
        )
    except ValueError:
        return None


def codex_home(directory: Path) -> Path:
    """Keep the hub's conversations separate from the user's CLI and desktop threads."""
    home = directory / ".codex"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    source = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    config = home / "config.toml"
    if not config.exists() and (source / "config.toml").is_file():
        shutil.copyfile(source / "config.toml", config)
        config.chmod(0o600)
    auth = home / "auth.json"
    if not auth.exists() and not auth.is_symlink() and (source / "auth.json").is_file():
        auth.symlink_to(source / "auth.json")
    return home


def codex_options(argv: list[str], settings: dict) -> list[str]:
    """Replace only hub-managed model settings, retaining permissions, paths and session."""
    values = {**CODEX_DEFAULTS, **settings}
    config = {
        "model_reasoning_effort": values["main_effort"],
        "agents.default_subagent_model": values["agents_model"],
        "agents.default_subagent_reasoning_effort": values["agents_effort"],
        "agents.enabled": True,
    }
    at = next(i for i, arg in enumerate(argv) if "=" not in arg and Path(arg).name == "codex")
    head, tail = argv[: at + 1], []
    i = at + 1
    while i < len(argv):
        arg = argv[i]
        if arg in ("-m", "--model"):
            i += 2
            continue
        if arg.startswith("--model="):
            i += 1
            continue
        if arg in ("-c", "--config") and i + 1 < len(argv):
            if argv[i + 1].split("=", 1)[0] in config:
                i += 2
                continue
            tail.extend(argv[i : i + 2])
            i += 2
            continue
        tail.append(arg)
        i += 1
    flags = ["--model", values["main_model"]]
    for key, value in config.items():
        flags.extend(["-c", f"{key}={json.dumps(value)}"])
    return [*head, *flags, *tail]


if __name__ == "__main__":
    import sys

    print(shlex.join(command(sys.argv[1], Path(sys.argv[2]))[:-1]))
