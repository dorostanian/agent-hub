"""Subagent model and effort from Settings on every Agent spawn: a PreToolUse hook.

The node keeps the host's Subagents setting in `<assistant dir>/subagent-settings.json`
(`{"model": "opus", "effort": "high"}`, model null for default) and installs this file as a
PreToolUse hook for the Agent tool in the agent CLI's settings.json. On each spawn the hook
rewrites the tool input (`updatedInput`): `effort` and `model` become the Subagents values, or a
scheduled job's own values from job-settings.json when the spawn is that job. A default model
removes `model`, so the subagent runs on the default. Fork spawns stay as they are (they always
run on the main session's model and effort).

The hook acts only in the assistant session: ASSISTANT_DIR is set in its tmux environment. Other
sessions on the host, and hosts without the files, are left alone. Any error leaves the spawn
unchanged. Only stdlib, so it runs without the node's environment.

`max_agents` in the same file limits running subagents: SubagentStart and SubagentStop events
keep `running-agents.json` ({agent id: start time}), and a spawn with `max_agents` or more running
is denied with a reason telling the session to queue it. Entries older than STALE count no more,
so a missed stop never blocks for long.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

FILE = "subagent-settings.json"
JOBS_FILE = "job-settings.json"
MODELS = ("haiku", "sonnet", "opus", "fable")
LEVELS = ("low", "medium", "high", "xhigh", "max")
TOOLS = ("Agent", "Task")
MATCHER = "Agent|Task"
SCRIPT = Path(__file__).resolve()
RUNNING_FILE = "running-agents.json"
STALE = 20 * 60  # seconds a running entry counts
MAX_AGENTS = (1, 10)
LIFECYCLE = ("SubagentStart", "SubagentStop")


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict, indent: int | None = None) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}.")
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=indent, ensure_ascii=False) + "\n")
    if path.exists():
        os.chmod(tmp, path.stat().st_mode & 0o777)
    os.replace(tmp, path)


def valid_max(value) -> bool:
    return type(value) is int and MAX_AGENTS[0] <= value <= MAX_AGENTS[1]


def save(
    directory: Path,
    model: str | None = None,
    level: str | None = None,
    max_agents: int | None = None,
) -> bool:
    """Store the Subagents setting. `model` is an alias or "default"; None or an unknown value
    keeps what is stored, as does an unknown level or max_agents. True when the file changed."""
    path = directory / FILE
    old = read_json(path)
    new = {"model": old.get("model"), "effort": old.get("effort")}
    if valid_max(old.get("max_agents")):
        new["max_agents"] = old["max_agents"]
    if model == "default" or model in MODELS:
        new["model"] = None if model == "default" else model
    if level in LEVELS:
        new["effort"] = level
    if valid_max(max_agents):
        new["max_agents"] = max_agents
    if new == old:
        return False
    write_json(path, new)
    return True


def job_pattern(prompt: str) -> re.Pattern:
    """`[scheduled] mail-watch` -> a pattern matching "mail-watch", "Mail watch", "mailwatch"."""
    name = prompt.removeprefix("[scheduled]").strip()
    parts = [re.escape(p) for p in re.split(r"[-\s]+", name) if p]
    return re.compile(r"[-\s]?".join(parts), re.IGNORECASE)


def job_settings(tool_input: dict, jobs: dict) -> dict | None:
    """The settings of the scheduled job this spawn runs: its name in the description or the
    prompt's first line. None for any other spawn."""
    description = str(tool_input.get("description") or "")
    first = str(tool_input.get("prompt") or "").lstrip().split("\n", 1)[0][:300]
    for prompt, conf in jobs.items():
        if not isinstance(conf, dict) or not str(prompt).startswith("[scheduled]"):
            continue
        pattern = job_pattern(str(prompt))
        if pattern.pattern and (pattern.search(description) or pattern.search(first)):
            return conf
    return None


def rewrite(tool_input: dict, subagents: dict, jobs: dict) -> dict | None:
    """The tool input with the enforced model and effort, or None when nothing changes."""
    if tool_input.get("subagent_type") == "fork":
        return None
    want = {"model": subagents.get("model"), "effort": subagents.get("effort")}
    have_subagents = bool(subagents)
    job = job_settings(tool_input, jobs)
    if job:
        for key in ("model", "effort"):
            if job.get(key):
                want[key] = job[key]
    elif not have_subagents:
        return None
    out = dict(tool_input)
    if want["effort"] in LEVELS:
        out["effort"] = want["effort"]
    if want["model"] in MODELS:
        out["model"] = want["model"]
    elif have_subagents:
        out.pop("model", None)  # default: the subagent runs on the default model
    return out if out != tool_input else None


def running(directory: Path, now: float) -> dict:
    """Running subagents {id: start time}, without stale entries."""
    data = read_json(directory / RUNNING_FILE)
    return {k: v for k, v in data.items() if isinstance(v, (int, float)) and now - v < STALE}


def track(event: dict, directory: Path, now: float) -> None:
    """Record a SubagentStart or SubagentStop event."""
    agent = str(event.get("agent_id") or "")
    if not agent:
        return
    data = running(directory, now)
    if event.get("hook_event_name") == "SubagentStart":
        data[agent] = now
    else:
        data.pop(agent, None)
    write_json(directory / RUNNING_FILE, data)


def deny(subagents: dict, directory: Path, now: float) -> dict | None:
    """A deny output when `max_agents` subagents already run, else None."""
    limit = subagents.get("max_agents")
    if not valid_max(limit) or len(running(directory, now)) < limit:
        return None
    reason = f"limit {limit} running workers reached: queue this and start it when one finishes"
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def handle(event: dict, directory: Path, now: float | None = None) -> dict | None:
    """The hook output for one PreToolUse event, or None to leave the spawn alone. Subagent
    start and stop events only update the running list."""
    now = time.time() if now is None else now
    if event.get("hook_event_name") in LIFECYCLE:
        track(event, directory, now)
        return None
    if event.get("tool_name") not in TOOLS or not isinstance(event.get("tool_input"), dict):
        return None
    subagents = read_json(directory / FILE)
    if blocked := deny(subagents, directory, now):
        return blocked
    out = rewrite(event["tool_input"], subagents, read_json(directory / JOBS_FILE))
    if out is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": out}}


def command(script: Path = SCRIPT) -> str:
    return f"python3 '{script}'"


def install(settings: Path, script: Path = SCRIPT) -> bool:
    """Add this hook to an agent CLI settings.json (other keys and hooks stay; an older entry
    of it is replaced). A file that does not parse is left alone; before a change the file is
    copied to `<name>.agent-hub.bak`. True when the file changed."""
    path = settings.resolve()
    if not path.parent.is_dir():
        return False
    data = read_json(path) if path.exists() else {}
    if path.exists() and not data:
        return False  # unreadable or mid-write: try again at the next start
    if not isinstance(data.get("hooks", {}), dict):
        return False
    hooks = data.setdefault("hooks", {})
    groups = hooks.get("PreToolUse") if isinstance(hooks.get("PreToolUse"), list) else []
    ours = {
        "matcher": MATCHER,
        "hooks": [{"type": "command", "command": command(script), "timeout": 10}],
    }

    def is_ours(group) -> bool:
        return isinstance(group, dict) and any(
            isinstance(h, dict) and SCRIPT.name in str(h.get("command", ""))
            for h in group.get("hooks") or []
        )

    changed = False
    for event in LIFECYCLE:
        old = hooks.get(event) if isinstance(hooks.get(event), list) else []
        mine = {"hooks": [{"type": "command", "command": command(script), "timeout": 10}]}
        want = [*[g for g in old if not is_ours(g)], mine]
        if want != old:
            hooks[event] = want
            changed = True
    kept = [g for g in groups if not is_ours(g)]
    new = [*kept, ours]
    if new == groups and not changed:
        return False
    hooks["PreToolUse"] = new
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".agent-hub.bak"))
    write_json(path, data, indent=2)
    return True


def status(settings: Path | None, directory: Path | None) -> dict:
    """What the hub shows on the Effort tab: whether this hook is in the CLI settings file and
    the model and effort it enforces."""
    groups = []
    if settings:
        hooks = read_json(settings).get("hooks")
        groups = hooks.get("PreToolUse") if isinstance(hooks, dict) else []
    installed = any(
        isinstance(g, dict)
        and any(
            isinstance(h, dict) and SCRIPT.name in str(h.get("command", ""))
            for h in g.get("hooks") or []
        )
        for g in groups or []
    )
    saved = read_json(directory / FILE) if directory else {}
    return {
        "installed": installed,
        "settings": str(settings) if settings else None,
        "model": saved.get("model") if saved.get("model") in MODELS else None,
        "effort": saved.get("effort") if saved.get("effort") in LEVELS else None,
        "max_agents": saved.get("max_agents") if valid_max(saved.get("max_agents")) else None,
    }


def main() -> None:
    directory = os.environ.get("ASSISTANT_DIR")
    if not directory:
        return
    try:
        out = handle(json.load(sys.stdin), Path(directory))
    except Exception:  # noqa: BLE001
        return
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()
