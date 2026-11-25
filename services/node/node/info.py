"""Settings snapshot for the hub: how this assistant is set up (read only).

Sections: account, usage, connectors (see connectors.py), host, schedules, rules (and knowledge,
see knowledge.py). Each collector returns a small dict for PUT /info. Nothing here reads the
Keychain or sends tokens, env values, headersHelper commands, MCP commands or URLs: only
allowlisted fields and names.
"""

import json
import os
import plistlib
import re
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from . import agents, later, tmux

PARTS = ("account", "usage", "connectors", "host", "schedules", "rules", "knowledge")
# collected on every connect; usage and knowledge only when the app asks, connectors also on a
# timer (the node's watch loop)
CHEAP = ("account", "host", "schedules", "rules")
SLOW = ("usage", "connectors")
LABEL_PREFIX = "com.agent-hub.assistant-"
RUN_JOBS = ("brief", "checkin", "mailwatch")
AUTH_KEYS = ("loggedIn", "authMethod", "apiProvider", "email", "orgName", "subscriptionType")
OAUTH_KEYS = (
    "displayName",
    "organizationName",
    "billingType",
    "organizationRateLimitTier",
    "userRateLimitTier",
    "seatTier",
    "hasExtraUsageEnabled",
)
USAGE_EVERY = 15 * 60
MAX_TEXT = 64 * 1024
DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
USAGE_LINE = re.compile(
    r"^(?P<label>[^:]{1,60}):\s*(?P<pct>\d{1,3})% used(?:\s*·\s*resets\s+(?P<resets>.{1,80}))?$"
)


def stamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def run(
    args: list[str], cwd: Path | None = None, timeout: float = 20, path_extra: str = ""
) -> tuple[int, str]:
    """Run without a shell; (returncode, stdout). A missing binary or a timeout is (127, "")."""
    env = dict(os.environ)
    if path_extra:
        env["PATH"] = f"{path_extra}:{env.get('PATH', '')}"
    try:
        p = subprocess.run(
            args,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return p.returncode, p.stdout


def find_claude() -> str:
    """CLAUDE_BIN, else `claude` on PATH, else the newest nvm install (launchd has no nvm)."""
    if os.getenv("CLAUDE_BIN"):
        return os.path.expanduser(os.environ["CLAUDE_BIN"])
    if found := shutil.which("claude"):
        return found
    nvm = sorted(
        Path.home().glob(".nvm/versions/node/*/bin/claude"),
        key=lambda p: [int(x) for x in re.findall(r"\d+", p.parent.parent.name)],
    )
    return str(nvm[-1]) if nvm else ""


def read_json(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text()) if path else None
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(errors="replace")[:MAX_TEXT]
    except OSError:
        return None


ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Z_][A-Z0-9_]*)=(.*)$")
DEFAULT_VAR = re.compile(r"\$\{(\w+):-([^}]*)\}")
PLAIN_VAR = re.compile(r"\$\{?(\w+)\}?")


def assistant_env(path: Path | None, keys=("ASSISTANT_CWD", "COMPACT_AT")) -> dict:
    """The few keys we need from assistant.env (a shell file): `K=v`, `K="${K:-default}"`,
    $HOME. The process environment wins, like in bin/_env.sh. Other keys are never read."""
    out: dict[str, str] = {}
    text = read_text(path) if path else None
    for line in (text or "").splitlines():
        m = ENV_LINE.match(line)
        if not m or m.group(1) not in keys:
            continue
        value = m.group(2).split(" #")[0].strip().strip("\"'")
        value = DEFAULT_VAR.sub(lambda v: os.environ.get(v.group(1)) or v.group(2), value)
        value = PLAIN_VAR.sub(lambda v: os.environ.get(v.group(1), ""), value)
        out[m.group(1)] = value
    for k in keys:
        if os.environ.get(k):
            out[k] = os.environ[k]
    out.setdefault("ASSISTANT_CWD", str(Path.home() / "workspace"))
    out.setdefault("COMPACT_AT", "120000")
    return out


def needs_login(pane: str) -> bool:
    return "please run /login" in pane.lower()


def cli_version(binary: str) -> str | None:
    if not binary:
        return None
    code, out = run([binary, "--version"], timeout=15)
    words = out.strip().split()
    first = words[1:2] if words[:1] == ["codex-cli"] else words[:1]
    if words[:3] == ["GitHub", "Copilot", "CLI"]:  # "GitHub Copilot CLI 1.0.105."
        first = [w.rstrip(".") for w in words[3:4]]
    return first[0][:40] if code == 0 and first else None


# sections


def account(claude: str, claude_json: Path | None, pane: str) -> dict:
    out: dict = {}
    _, text = run([claude, "auth", "status", "--json"], timeout=20) if claude else (127, "")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        out.update({k: data[k] for k in AUTH_KEYS if k in data})
    else:
        out["error"] = "claude auth status failed"
    oauth = read_json(claude_json).get("oauthAccount")
    if isinstance(oauth, dict):
        out["oauth"] = {k: oauth[k] for k in OAUTH_KEYS if k in oauth}
    out["needs_login"] = needs_login(pane) or out.get("loggedIn") is False
    return out


def parse_usage(text: str) -> dict:
    lines = [ln.strip() for ln in text.splitlines()]
    limits = []
    for ln in lines:
        if m := USAGE_LINE.match(ln):
            limits.append(
                {"label": m["label"].strip(), "pct": int(m["pct"]), "resets": m["resets"]}
            )
    plan = next((ln for ln in lines if ln), "")
    return {"plan": "" if USAGE_LINE.match(plan) else plan[:120], "limits": limits[:8]}


class UsageProbe:
    """`claude -p /usage` from a fixed empty dir, at most every USAGE_EVERY seconds."""

    def __init__(self, every: float = USAGE_EVERY) -> None:
        self.every = every
        self.last: tuple[float, dict] | None = None

    def get(self, claude: str, probe_dir: Path) -> dict:
        if self.last and time.monotonic() - self.last[0] < self.every:
            return self.last[1]
        probe_dir.mkdir(parents=True, exist_ok=True)
        args = [claude, "-p", "/usage", "--strict-mcp-config", "--no-session-persistence"]
        code, text = run([*args, "--output-format", "json"], cwd=probe_dir, timeout=60)
        try:
            result = json.loads(text).get("result")
        except (ValueError, AttributeError):
            result = None
        if not isinstance(result, str):
            return {"error": "usage not available", "measured_at": stamp()}
        data = {**parse_usage(result), "measured_at": stamp()}
        self.last = (time.monotonic(), data)
        return data


def names(value) -> list[str]:
    return [n[:100] for n in value or [] if isinstance(n, str)][:100]


def bin_dir(binary: str) -> str:
    """Folder of the agent CLI, put first on PATH so `npx`-style MCP servers find node."""
    return str(Path(binary).parent) if binary and "/" in binary else ""


def transcript_state(session: Path | None) -> tuple[str | None, int | None]:
    """(model of the newest reply, context tokens now) from the session transcript; a compact
    summary resets the context, like assistant-compact counts it."""
    if not session:
        return None, None
    model, ctx = None, None
    for e in agents.read_tail(session, 1024 * 1024):
        if e.get("isCompactSummary"):
            ctx = 0
            continue
        m = e.get("message")
        if not isinstance(m, dict):
            continue
        if isinstance(m.get("model"), str) and not m["model"].startswith("<"):
            model = m["model"]
        if isinstance(u := m.get("usage"), dict):
            ctx = sum(
                int(u.get(k) or 0)
                for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
            )
    return model, ctx


def host(project_dir: Path, env: dict, description: str, target: str, pane: str) -> dict:
    session = (
        agents.newest_session(project_dir)
        if project_dir.is_dir() and tmux.provider(pane) == "claude"
        else None
    )
    model, ctx = transcript_state(session)
    try:
        compact_at = int(env.get("COMPACT_AT") or 0) or None
    except ValueError:
        compact_at = None
    return {
        "description": description,
        "agent": tmux.provider(pane),
        "tmux_target": target,
        "cwd": env.get("ASSISTANT_CWD"),
        "model": model,
        "context_tokens": ctx,
        "compact_at": compact_at if tmux.provider(pane) == "claude" else None,
        "effort": agents.main_effort(session) if session else None,
    }


def calendar_times(cal) -> list[str]:
    entries = cal if isinstance(cal, list) else [cal] if isinstance(cal, dict) else []
    out = []
    for e in entries:
        h, m, wd = e.get("Hour"), e.get("Minute"), e.get("Weekday")
        if h is not None:
            t = f"{h:02d}:{m or 0:02d}"
        elif m is not None:
            t = f"hourly :{m:02d}"
        else:
            t = "every minute"
        out.append(f"{DAYS[wd % 7]} {t}" if isinstance(wd, int) else t)
    return out


def launchctl_state(label: str) -> dict:
    """Loaded, state, runs and last exit from `launchctl print`; nothing else is kept."""
    code, text = run(["launchctl", "print", f"gui/{os.getuid()}/{label}"], timeout=10)
    if code != 0:
        return {"loaded": False}

    def field(key: str) -> str | None:
        m = re.search(rf"^\s*{key} = (.+)$", text, re.M)
        return m.group(1).strip()[:60] if m else None

    runs = field("runs")
    return {
        "loaded": True,
        "state": field("state"),
        "runs": int(runs) if runs and runs.isdigit() else None,
        "last_exit": field("last exit code"),
    }


def job_plists(launch_agents: Path):
    """(job, label, plist, prompt) per assistant launchd job; `prompt` is the text a job types
    into the assistant with assistant-prompt, else None."""
    for path in sorted(launch_agents.glob(f"{LABEL_PREFIX}*.plist")):
        try:
            plist = plistlib.loads(path.read_bytes())
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
        label = str(plist.get("Label") or path.stem)
        if not label.startswith(LABEL_PREFIX):
            continue
        args = [str(a) for a in plist.get("ProgramArguments") or []]
        prompt = args[-1] if len(args) >= 3 and args[-2].endswith("assistant-prompt") else None
        yield label.removeprefix(LABEL_PREFIX), label, plist, prompt


def job_prompts(launch_agents: Path) -> dict[str, str]:
    """Job -> prompt for the allowlisted `[scheduled]` jobs (the ones with a model and effort)."""
    return {
        job: prompt
        for job, _, _, prompt in job_plists(launch_agents)
        if job in RUN_JOBS and prompt and prompt.startswith("[scheduled]")
    }


# a run's outcome, as assistant-compact logs it: "2026-11-03 20:40:01 skipped: not idle"
RESULT_LINE = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (skipped|compacted|restarted|failed): (.{1,120})$"
)
LOG_TAIL = 64 * 1024


def last_results(log) -> dict:
    """The newest logged outcome and the newest run that did act (compacted or failed), from the
    tail of a job's launchd log; empty for jobs that log no outcome lines."""
    if not isinstance(log, str) or not log:
        return {}
    try:
        with open(log, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - LOG_TAIL))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return {}
    out: dict = {}
    for line in reversed(lines):
        if not (m := RESULT_LINE.match(line)):
            continue
        r = {"at": m[1], "status": m[2], "reason": m[3]}
        out.setdefault("last_result", r)
        if m[2] != "skipped":
            out["last_acted"] = r
            break
    return out


def schedules(launch_agents: Path, later_file: Path | None = None) -> dict:
    """The assistant's launchd jobs, plus the waiting hub-later prompts when `later_file` is set."""
    jobs = []
    for job, label, plist, prompt in job_plists(launch_agents):
        interval = plist.get("StartInterval")
        jobs.append(
            {
                "job": job,
                "label": label,
                "times": calendar_times(plist.get("StartCalendarInterval")),
                "interval": interval if isinstance(interval, int) else None,
                "keep_alive": bool(plist.get("KeepAlive")),
                "prompt": prompt[:80] if prompt else None,
                "runnable": job in RUN_JOBS,
                **launchctl_state(label),
                **last_results(plist.get("StandardErrorPath")),
            }
        )
    out: dict = {"jobs": jobs}
    if later_file:
        out["later"] = [
            {"id": i["id"], "at": i["at"], "prompt": p if len(p) <= 200 else p[:199] + "…"}
            for i in later.listing(later_file)[:50]
            for p in [i["prompt"]]
        ]
    return out


def kickstart(job: str) -> bool:
    """Start one of the allowlisted jobs now; anything else is refused."""
    if job not in RUN_JOBS:
        return False
    code, _ = run(["launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL_PREFIX}{job}"])
    return code == 0


def git(repo: Path, *args: str) -> str | None:
    code, out = run(["git", "-C", str(repo), *args], timeout=10)
    return out.strip() if code == 0 else None


def rules(assistant_dir: Path) -> dict:
    """rules.md with its git state, and rules.local.md text (the hub keeps that in memory only).
    ahead/behind are against the last fetched upstream; nothing is fetched."""
    shared, local = assistant_dir / "rules.md", assistant_dir / "rules.local.md"
    text, local_text = read_text(shared), read_text(local)
    status = git(assistant_dir, "status", "--porcelain", "--", "rules.md")
    counts = git(assistant_dir, "rev-list", "--left-right", "--count", "HEAD...@{upstream}") or ""
    ahead, behind = (int(x) for x in counts.split()) if len(counts.split()) == 2 else (None, None)
    return {
        "shared": {
            "text": text,
            "sha": git(assistant_dir, "rev-parse", "--short", "HEAD"),
            "dirty": None if status is None else bool(status),
            "ahead": ahead,
            "behind": behind,
        },
        "local": {"exists": local_text is not None, "bytes": len(local_text or "")},
        "local_text": local_text,
    }
