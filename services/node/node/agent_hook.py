"""Subagent model and effort from Settings on every Agent spawn: a PreToolUse hook.

The node keeps the host's Subagents setting in `<assistant dir>/subagent-settings.json`
(`{"model": "opus", "effort": "high"}`, model null for default) and installs this file as a
PreToolUse hook for the Agent tool in the agent CLI's settings.json. On each spawn the hook
rewrites the tool input (`updatedInput`): `effort` and `model` become the Subagents values, or a
scheduled job's own values from job-settings.json when the spawn is that job. A default model
removes `model`, so the subagent runs on the default. Fork spawns stay as they are (they always
run on the main session's model and effort), as do the Inbox sort and checklist sweep spawns
(description starting with "sort" or "sweep", model haiku or sonnet, effort medium).
A typed message's own `[model X] [effort Y]` tags (the composer's picks) win over both for the
main session's spawns until its next prompt: UserPromptSubmit stores them in `request-run.json`.

The hook acts only in the assistant session: ASSISTANT_DIR is set in its tmux environment. Other
sessions on the host, and hosts without the files, are left alone. Any error leaves the spawn
unchanged. Only stdlib, so it runs without the node's environment.

`max_agents` in the same file limits running subagents: SubagentStart and SubagentStop events
keep `running-agents.json` ({agent id: start time}), and a spawn with `max_agents` or more running
is denied with a reason telling the session to queue it. Entries older than STALE count no more,
so a missed stop never blocks for long.

The main session itself (no `agent_id`: subagent calls carry one) may make MAIN_LIMIT counted tool
calls per user prompt; UserPromptSubmit resets the count, a further call is denied with a reason to
hand the work to a background subagent. Spawning and messaging tools, Bash calls that only run
hub-* scripts (quoted heredoc bodies allowed: `hub-notify "$(cat <<'EOF' ... EOF)" 12`) and
Reads of rules.md / rules.local.md (boot, re-read) are not counted; Edit, Write and NotebookEdit
are always denied there. Denials add up in `main-calls.json` (overruns), which the hub sees in the
hook status. A `claude` started from inside the session inherits ASSISTANT_DIR, so the limit
applies only when the hook's agent process is the tmux pane's own.

A subagent's Bash call that runs hub-progress gets `export AGENT_HUB_WORKER_NAME=<its
description>;` in front, so its progress lines show which worker wrote them. The description
comes from the subagent's meta.json next to the transcript, else from the spawn's result in the
main transcript; `agent-names.json` caches it per agent id.
"""

import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FILE = "subagent-settings.json"
JOBS_FILE = "job-settings.json"
MODELS = ("haiku", "sonnet", "opus", "fable")
LEVELS = ("low", "medium", "high", "xhigh", "max")
TOOLS = ("Agent", "Task")
LIGHT_JOBS = ("sort", "sweep")  # description's first word: Background sort, checklist Sweep
LIGHT_MODELS = ("haiku", "sonnet")
MATCHER = "*"
SCRIPT = Path(__file__).resolve()
RUNNING_FILE = "running-agents.json"
STALE = 20 * 60  # seconds a running entry counts
MAX_AGENTS = (1, 10)
LIFECYCLE = ("SubagentStart", "SubagentStop")
EVENTS = (*LIFECYCLE, "UserPromptSubmit")
MAIN_FILE = "main-calls.json"
MAIN_LIMIT = 2
EXEMPT = ("Agent", "Task", "SendMessage", "TaskStop", "ToolSearch")
NO_EDIT = ("Edit", "Write", "NotebookEdit")
RULES = ("rules.md", "rules.local.md")
HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n((?:.*?\n)?)[ \t]*\2[ \t]*(?=\n|$)", re.S)
CAT_HEREDOC = re.compile(r"\"\$\(\s*cat\s+\x00\s*\)\"")
REQUEST_FILE = "request-run.json"
LEAD_TAG = re.compile(r"\s*\[([^\[\]]*)\]")
SPAWNS_FILE = "spawns.jsonl"  # one line per Agent spawn: model and effort before and after
SPAWNS_KEEP = 2000
SPAWNS_BYTES = 600_000  # trim only past this size, so most spawns only append
NAME_ENV = "AGENT_HUB_WORKER_NAME"
NAMES_FILE = "agent-names.json"  # {agent id: description}, for hub-progress lines
NAMES_KEEP = 200
AGENT_ID = re.compile(r"[\w-]{1,64}")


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


def light_job(tool_input: dict) -> bool:
    """True for the Inbox sort and checklist sweep spawns the rules run light: the description
    starts with "sort" or "sweep" and the spawn passes model haiku or sonnet and effort medium."""
    first = str(tool_input.get("description") or "").strip().split(maxsplit=1)
    return (
        bool(first)
        and first[0].lower().rstrip(":") in LIGHT_JOBS
        and tool_input.get("model") in LIGHT_MODELS
        and tool_input.get("effort") == "medium"
    )


def request_run(prompt: str) -> dict:
    """The composer's `[model X] [effort Y]` tags of a typed `[web] [#w<id>] ...` message,
    among its leading tags: `{"model": "opus", "effort": "high"}`, empty without them."""
    if not prompt.startswith("[web] [#w"):
        return {}
    run, pos = {}, 0
    while m := LEAD_TAG.match(prompt, pos):
        key, _, value = m.group(1).partition(" ")
        if (key == "model" and value in MODELS) or (key == "effort" and value in LEVELS):
            run[key] = value
        pos = m.end()
    return run


def rewrite(
    tool_input: dict, subagents: dict, jobs: dict, request: dict | None = None
) -> dict | None:
    """The tool input with the enforced model and effort, or None when nothing changes.
    `request`: the current message's own model and effort tags, which win like a job's."""
    if tool_input.get("subagent_type") == "fork" or light_job(tool_input):
        return None
    want = {"model": subagents.get("model"), "effort": subagents.get("effort")}
    have_subagents = bool(subagents)
    job = job_settings(tool_input, jobs) or {}
    for key in ("model", "effort"):
        if (request or {}).get(key):
            job = {**job, key: request[key]}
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


def log_spawn(
    directory: Path, tool_input: dict, out: dict | None, jobs: dict, request: dict, now: float
) -> None:
    """Append one line per spawn to SPAWNS_FILE (trimmed to the last SPAWNS_KEEP lines once it
    passes SPAWNS_BYTES). A write error never touches the spawn."""
    after = tool_input if out is None else out
    if tool_input.get("subagent_type") == "fork" or light_job(tool_input):
        source = "light"
    elif request.get("model") or request.get("effort"):
        source = "request"
    elif job_settings(tool_input, jobs):
        source = "job"
    else:
        source = "settings"
    words = str(tool_input.get("description") or "").split(maxsplit=1)
    line = {
        "ts": int(now),
        "word": words[0] if words else "",
        "model": tool_input.get("model"),
        "effort": tool_input.get("effort"),
        "new_model": after.get("model"),
        "new_effort": after.get("effort"),
        "source": source,
    }
    path = directory / SPAWNS_FILE
    try:
        with path.open("a") as f:
            f.write(json.dumps(line) + "\n")
        if path.stat().st_size > SPAWNS_BYTES:
            lines = path.read_text().splitlines(keepends=True)[-SPAWNS_KEEP:]
            path.write_text("".join(lines))
    except Exception:  # noqa: BLE001
        pass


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
    return denied(
        f"limit {limit} running workers reached: queue this and start it when one finishes"
    )


def denied(reason: str) -> dict:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def strip_heredocs(cmd: str) -> str:
    """The command without heredoc bodies: `"$(cat <<'EOF' ... EOF)"` becomes one plain word,
    a `<<'EOF' ... EOF` stdin heredoc goes away."""

    def body(m: re.Match) -> str:
        if not m.group(1) and ("$" in m.group(4) or "`" in m.group(4)):
            return m.group(0)  # an unquoted delimiter expands the body: left as it is
        return "\x00" + m.group(3)

    cmd = HEREDOC.sub(body, cmd)
    return CAT_HEREDOC.sub('"heredoc"', cmd).replace("\x00", "")


def hub_only(cmd: str) -> bool:
    """True when a Bash command only runs hub-* scripts (after an optional `export PATH=...`),
    joined by `;`, `&&` or newlines. Heredoc bodies are fine; other pipes, redirects and
    substitutions do not count."""
    cmd = strip_heredocs(cmd)
    if "$(" in cmd or "`" in cmd:
        return False
    try:
        lex = shlex.shlex(cmd.replace("\n", ";"), posix=True, punctuation_chars=";&|<>()")
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return False
    segments, current = [], []
    for tok in [*tokens, ";"]:
        if tok in (";", "&&"):
            if current:
                segments.append(current)
            current = []
        elif set(tok) <= set(";&|<>()"):
            return False
        else:
            current.append(tok)
    hub = False
    for seg in segments:
        if seg[0] == "export" and len(seg) > 1 and all(t.startswith("PATH=") for t in seg[1:]):
            continue
        if not seg[0].rsplit("/", 1)[-1].startswith("hub-"):
            return False
        hub = True
    return hub


def main_limit(event: dict, directory: Path) -> dict | None:
    """Count a main-session tool call; a deny output past MAIN_LIMIT or for an edit tool. A
    UserPromptSubmit resets the count."""
    tool = event.get("tool_name")
    prompt = event.get("hook_event_name") == "UserPromptSubmit"
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if not prompt and (
        tool in EXEMPT
        or (tool == "Bash" and hub_only(str(tool_input.get("command") or "")))
        or (tool == "Read" and Path(str(tool_input.get("file_path") or "")).name in RULES)
    ):
        return None
    path = directory / MAIN_FILE
    with open(directory / f".{MAIN_FILE}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # parallel calls of one message
        data = read_json(path)
        count = 0 if prompt else int(data.get("count") or 0) + (tool not in NO_EDIT)
        over = not prompt and (tool in NO_EDIT or count > MAIN_LIMIT)
        overruns = int(data.get("overruns") or 0) + over
        write_json(path, {"count": count, "overruns": overruns})
    if not over:
        return None
    if tool in NO_EDIT:
        return denied(f"main session: no {tool}; hand this to a background subagent")
    return denied(
        f"main limit: {MAIN_LIMIT} tool calls per message; hand this to a background subagent"
    )


def in_pane() -> bool:
    """True when the agent process running this hook is the tmux pane's own (or the pane
    shell's child), not a `claude` started from inside the session."""
    try:
        pane = os.environ.get("TMUX_PANE")
        if not pane:
            return False
        out = subprocess.run(
            ["tmux", "display", "-p", "-t", pane, "#{pane_pid}"],
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
        pane_pid = int(out.strip())
        table = {}
        ps = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid=,comm="], capture_output=True, text=True, timeout=3
        ).stdout
        for line in ps.splitlines():
            parts = line.split(None, 2)
            if len(parts) == 3:
                table[int(parts[0])] = (int(parts[1]), parts[2])
        pid, agents = os.getppid(), 0
        for _ in range(30):
            ppid, comm = table[pid]
            agents += "claude" in comm.rsplit("/", 1)[-1].lower()
            if pid == pane_pid:
                return agents == 1
            pid = ppid
    except Exception:  # noqa: BLE001
        return False
    return False


def spawn_description(event: dict, agent: str) -> str | None:
    """The description the subagent `agent` was spawned with: its meta.json under the main
    session's transcript folder, else the Agent call's result in the main transcript."""
    path = Path(str(event.get("transcript_path") or ""))
    if not path.name:
        return None
    if path.parent.name == "subagents":  # a subagent's own transcript: up to the main one
        path = path.parent.parent.with_suffix(".jsonl")
    meta = read_json(path.with_suffix("") / "subagents" / f"agent-{agent}.meta.json")
    if meta.get("description"):
        return str(meta["description"])
    try:
        data = path.read_bytes()
    except OSError:
        return None
    key = f'"agentId":"{agent}"'.encode()
    i = data.rfind(key)
    while i >= 0:
        start = data.rfind(b"\n", 0, i) + 1
        end = data.find(b"\n", i)
        try:
            line = json.loads(data[start : end if end >= 0 else len(data)])
        except ValueError:
            line = None
        r = line.get("toolUseResult") if isinstance(line, dict) else None
        if isinstance(r, dict) and r.get("agentId") == agent and r.get("description"):
            return str(r["description"])
        i = data.rfind(key, 0, start)
    return None


def name_progress(event: dict, directory: Path) -> dict | None:
    """A subagent's hub-progress call: the same command with its description in NAME_ENV."""
    agent = str(event.get("agent_id") or "")
    tool_input = event.get("tool_input")
    if event.get("tool_name") != "Bash" or not AGENT_ID.fullmatch(agent):
        return None
    cmd = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(cmd, str) or "hub-progress" not in cmd or NAME_ENV in cmd or "--name" in cmd:
        return None
    names = read_json(directory / NAMES_FILE)
    name = names.get(agent) or spawn_description(event, agent)
    if not name:
        return None
    if agent not in names:
        names[agent] = name
        write_json(directory / NAMES_FILE, dict(list(names.items())[-NAMES_KEEP:]))
    out = {**tool_input, "command": f"export {NAME_ENV}={shlex.quote(str(name))}; {cmd}"}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": out}}


def handle(
    event: dict, directory: Path, now: float | None = None, main: bool = False
) -> dict | None:
    """The hook output for one PreToolUse event, or None to leave the call alone. Subagent
    start and stop events only update the running list. `main`: the event is from the main
    assistant session, where the tool-call limit applies (never with an `agent_id`)."""
    now = time.time() if now is None else now
    if event.get("hook_event_name") in LIFECYCLE:
        track(event, directory, now)
        return None
    if main and not event.get("agent_id"):
        if blocked := main_limit(event, directory):
            return blocked
    if event.get("hook_event_name") == "UserPromptSubmit":
        if main:  # this request's own model and effort, until the next prompt
            write_json(directory / REQUEST_FILE, request_run(str(event.get("prompt") or "")))
        return None
    if event.get("tool_name") == "Bash":
        return name_progress(event, directory)
    if event.get("tool_name") not in TOOLS or not isinstance(event.get("tool_input"), dict):
        return None
    subagents = read_json(directory / FILE)
    if blocked := deny(subagents, directory, now):
        return blocked
    request = read_json(directory / REQUEST_FILE) if main else {}
    jobs = read_json(directory / JOBS_FILE)
    out = rewrite(event["tool_input"], subagents, jobs, request)
    log_spawn(directory, event["tool_input"], out, jobs, request, now)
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
    for event in EVENTS:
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
        "main_overruns": (
            int(read_json(directory / MAIN_FILE).get("overruns") or 0) if directory else 0
        ),
    }


def main() -> None:
    directory = os.environ.get("ASSISTANT_DIR")
    if not directory:
        return
    try:
        event = json.load(sys.stdin)
        main = (
            event.get("hook_event_name") in ("PreToolUse", "UserPromptSubmit")
            and not event.get("agent_id")
            and in_pane()
        )
        out = handle(event, Path(directory), main=main)
    except Exception:  # noqa: BLE001
        return
    if out:
        print(json.dumps(out))


if __name__ == "__main__":
    main()
