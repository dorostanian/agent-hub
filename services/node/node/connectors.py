"""Connectors this assistant can use, each with its kind and a cheap read-only health check.

Found on their own: MCP servers (`claude mcp list`, scope from ~/.claude.json), the Chrome
extension bridge, and the Google (gog) and GitHub (gh) CLIs when on PATH. API tokens, service
accounts and scripts come from CONNECTORS_FILE (default assistant/connectors.local.json):

    {"connectors": [{"name": "Telegram bot", "kind": "api-token", "category": "Messaging",
                     "check": ["/bin/zsh", "-c", "source ~/bot.env && curl -sSf ..."]}]}

A check passes on exit 0. Each connector gets a category from its name (CATEGORIES), unless the
file names one. Only names, kinds, health and a short scrubbed error leave the laptop:
never tokens, commands, URLs or command output.

MCP servers (claude.ai, plugin, user, local, project, the Chrome bridge) can be switched off for
the assistant's project the way /mcp does it: the name in projects[cwd].disabledMcpServers of
~/.claude.json (`toggle` and `disabled` on the item). The session reads it when it starts.
"""

import ipaddress
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

from . import info

# preferred first: a token or service account, then a CLI login, a local MCP, a cloud MCP last
KINDS = ("api-token", "service-account", "cli-oauth", "local-mcp", "cloud-mcp")
# off = not set up here (never signed in, not configured, disabled): listed, never an alert
HEALTH = ("ok", "failing", "unknown", "off")
CHECK_TIMEOUT = 15
MCP_TIMEOUT = 60
MAX_ITEMS = 300
MCP_LINE = re.compile(r"^(?P<name>\S.*?): (?P<target>.*?) - (?P<mark>[✔✓✘✗!⚠⊘-]) (?P<label>.*)$")
MARKS = {
    "✔": "ok",
    "✓": "ok",
    "✘": "failing",
    "✗": "failing",
    "!": "auth",
    "⚠": "auth",
    "-": "off",
    "⊘": "disabled",
}
CONFIGURED = ("user", "local", "project")
CHROME_HOSTS = (
    Path.home() / "Library/Application Support/Google/Chrome/NativeMessagingHosts",
    Path.home() / ".config/google-chrome/NativeMessagingHosts",
)
CHROME_MANIFEST = "com.anthropic.claude_code_browser_extension.json"
CHROME = "claude-in-chrome"
# name, binary, read-only check
CLIS = (
    ("Google (gog)", "gog", ["auth", "list", "--check", "--no-input", "--json"]),
    ("GitHub (gh)", "gh", ["auth", "status"]),
)
# category by words in the name (lowercase), first match wins; the app lists them in this order
CATEGORIES = (
    ("Mail & calendar", ("gmail", "calendar", "superhuman", "outlook", "microsoft 365", "gog")),
    ("Messaging", ("slack", "telegram", "whatsapp", "ringex", "teams", "signal", "discord")),
    (
        "Tasks & docs",
        ("tasks", "gist", "trello", "docs", "drive", "notion", "linear", "atlassian", "wispr"),
    ),
    (
        "Finance",
        ("bunq", "stripe", "paypal", "quickbooks", "expensify", "ramp", "xero", "books", "gusto"),
    ),
    ("Secrets", ("1password", "keychain", "vault")),
    ("Home & car", ("tessie", "tesla", "maxem", "alfen", "home")),
    ("Travel", ("booking", "expedia", "kiwi", "lastminute")),
    ("Browser & desktop", ("chrome", "browser", "computer-use")),
    (
        "Dev & data",
        ("github", "gitlab", "codex", "figma", "snowflake", "databricks", "smartclaim", "hex"),
    ),
)
OTHER = "Other"
TAILNET = ipaddress.ip_network("100.64.0.0/10")
URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
TOKENISH = re.compile(r"[A-Za-z0-9_\-+/=.:~]{24,}")


def run(
    args: list[str], cwd: Path | None = None, timeout: float = CHECK_TIMEOUT, path_extra: str = ""
) -> tuple[int, str, str]:
    """(returncode, stdout, stderr) without a shell; 127 = not found, 124 = timed out."""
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
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"
    except OSError:
        return 127, "", "not found"
    return p.returncode, p.stdout, p.stderr


def scrub(text: str | None, limit: int = 100) -> str | None:
    """The last non-empty line, without JSON, URLs, emails or anything token-like."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return None
    s = lines[-1].split("{", 1)[0]
    s = TOKENISH.sub("…", EMAIL.sub("<email>", URL.sub("<url>", s)))
    s = s.replace(" — ", ": ").strip(" :")
    return s[:limit] or None


def category(name: str) -> str:
    low = name.lower()
    return next((c for c, words in CATEGORIES if any(w in low for w in words)), OTHER)


def item(name, kind, health, error=None, scope=None, detail=None, group=None) -> dict:
    return {
        "name": name[:100],
        "kind": kind,
        "category": group or category(name),
        "health": health,
        "error": error,
        "detail": detail,
        "scope": scope,
        "checked_at": info.stamp(),
    }


def outcome(code: int, out: str, err: str) -> tuple[str, str | None]:
    """Exit 0 is ok; not found or a timeout could not be checked; anything else failed."""
    if code == 0:
        return "ok", None
    health = "unknown" if code in (124, 127) else "failing"
    return health, scrub(err) or scrub(out) or f"exit {code}"


# MCP servers


def local_url(url: str) -> bool:
    """This machine or the tailnet: a self-hosted server, not a cloud one."""
    host = (urlparse(url).hostname or "").lower()
    if host == "localhost" or host.endswith((".local", ".ts.net", ".internal", ".lan")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or ip in TAILNET


def configured(claude_json: Path | None, cwd: Path) -> tuple[dict, set, list]:
    """{name: (scope, conf)} from ~/.claude.json and the cwd's .mcp.json, the disabled, and the
    enabled built-ins (computer-use)."""
    data = info.read_json(claude_json)
    project = (data.get("projects") or {}).get(str(cwd)) or {}
    out: dict[str, tuple[str, dict]] = {}
    for scope, src in (
        ("user", data.get("mcpServers")),
        ("local", project.get("mcpServers")),
        ("project", info.read_json(cwd / ".mcp.json").get("mcpServers")),
    ):
        for name, conf in (src if isinstance(src, dict) else {}).items():
            out[name] = (scope, conf if isinstance(conf, dict) else {})
    off = set(info.names(project.get("disabledMcpServers")))
    off |= set(info.names(project.get("disabledMcpjsonServers")))
    builtin = [n for n in info.names(project.get("enabledMcpServers")) if n not in out]
    return out, off, builtin


def mcp_kind(name: str, target: str, conf: dict) -> str:
    if name.startswith("claude.ai "):
        return "cloud-mcp"
    url = conf.get("url") if isinstance(conf.get("url"), str) else None
    url = url or next((w for w in target.split() if "://" in w), None)
    if url:
        return "local-mcp" if local_url(url) else "cloud-mcp"
    if conf.get("command") or (target.strip() and not target.strip().startswith("(")):
        return "local-mcp"
    return "cloud-mcp"


def mcp_scope(name: str, known: dict) -> str:
    if name.startswith("claude.ai "):
        return "claude.ai"
    if name.startswith("plugin:"):
        return "plugin"
    return known[name][0] if name in known else "other"


def parse_mcp_list(text: str, known: dict, off: set) -> list[dict]:
    """`name: <command or url> - ✔ Connected` lines; the command and URL never leave here."""
    out = []
    for line in text.splitlines():
        m = MCP_LINE.match(line.strip())
        if not m or len(m["name"]) > 100:
            continue
        name, state = m["name"], MARKS[m["mark"]]
        scope = mcp_scope(name, known)
        kind = mcp_kind(name, m["target"], known.get(name, ("", {}))[1])
        if name in off or state == "disabled":
            health, error = "off", "disabled"
        elif state == "ok":
            health, error = "ok", None
        elif state == "failing":
            health, error = "failing", scrub(m["label"]) or "failed to connect"
        elif state == "auth" and scope in CONFIGURED:
            health, error = "failing", "needs login"
        elif state == "auth":
            health, error = "off", "not signed in"
        else:
            health, error = "off", "not configured"
        disabled = health == "off" and error == "disabled"
        out.append({**item(name, kind, health, error, scope), "toggle": True, "disabled": disabled})
    return out[:MAX_ITEMS]


def mcp(claude: str, claude_json: Path | None, cwd: Path) -> list[dict]:
    """Every server `claude mcp list` checks (claude.ai, plugins, configured), plus configured
    ones it did not list. Enabled built-ins are listed as is: nothing cheap can probe them."""
    known, off, builtin = configured(claude_json, cwd)
    code, text, _ = run(
        [claude, "mcp", "list"], cwd=cwd, timeout=MCP_TIMEOUT, path_extra=info.bin_dir(claude)
    )
    items = parse_mcp_list(text, known, off)
    failed = code != 0 and not items
    why = "claude mcp list failed or timed out" if failed else "not in claude mcp list"
    listed = {i["name"] for i in items}
    for name, (scope, conf) in known.items():
        if name not in listed:
            health, error = ("off", "disabled") if name in off else ("unknown", why)
            found = item(name, mcp_kind(name, "", conf), health, error, scope)
            items.append({**found, "toggle": True, "disabled": name in off})
    if failed and not known:
        items.append(item("MCP servers", "local-mcp", "unknown", why, "claude"))
    for name in builtin:
        if name not in listed:
            items.append(item(name, "local-mcp", "ok", None, "built-in", "enabled, not probed"))
    return items


# switching MCP servers on and off for the assistant's project


class ToggleError(Exception):
    pass


def set_enabled(claude_json: Path, cwd: Path, name: str, enabled: bool) -> bool:
    """What /mcp enable|disable writes: the name in or out of projects[cwd].disabledMcpServers.
    Enabling also approves a .mcp.json server the project had rejected. Written atomically,
    everything else in the file kept; the session applies it when it starts. True when the
    server was off before."""
    try:
        data = json.loads(claude_json.read_text())
    except (OSError, ValueError) as e:
        raise ToggleError(f"cannot read {claude_json.name}: {e}") from None
    projects = data.setdefault("projects", {}) if isinstance(data, dict) else None
    if not isinstance(projects, dict):
        raise ToggleError(f"unexpected {claude_json.name} layout")
    project = projects.setdefault(str(cwd), {})
    disabled = info.names(project.get("disabledMcpServers"))
    rejected = info.names(project.get("disabledMcpjsonServers"))
    was = name in disabled or name in rejected
    off = [n for n in disabled if n != name]
    project["disabledMcpServers"] = off if enabled else [*off, name]
    if enabled and name in rejected:
        project["disabledMcpjsonServers"] = [n for n in rejected if n != name]
        approved = [n for n in info.names(project.get("enabledMcpjsonServers")) if n != name]
        project["enabledMcpjsonServers"] = [*approved, name]
    path = claude_json.resolve()
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False))
    tmp.chmod(stat.S_IMODE(path.stat().st_mode))
    os.replace(tmp, path)
    return was


def session_started(sessions_dir: Path | None, pids: list[int]) -> float | None:
    """When the running agent CLI started (epoch seconds, `<sessions_dir>/<pid>.json`)."""
    for pid in pids if sessions_dir else []:
        try:
            ms = json.loads((sessions_dir / f"{pid}.json").read_text()).get("startedAt")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(ms, int | float) and ms > 0:
            return ms / 1000
    return None


# Chrome bridge and CLIs


def chrome(claude_json: Path | None, off: set | None = None) -> list[dict]:
    """claude-in-chrome: its native messaging host must point at an executable. `off`: the
    project's disabled servers, when the agent is claude (then it can be switched). Turned off
    for every project (/chrome) it cannot be switched on here."""
    enabled = info.read_json(claude_json).get("claudeInChromeDefaultEnabled")
    manifest = next((p for d in CHROME_HOSTS if (p := d / CHROME_MANIFEST).is_file()), None)
    if not manifest and not enabled:
        return []
    exe = info.read_json(manifest).get("path") if manifest else None
    if enabled is False:
        return [item(CHROME, "local-mcp", "off", "turned off", "chrome")]
    if CHROME in (off or ()):
        found = item(CHROME, "local-mcp", "off", "disabled", "chrome")
    elif isinstance(exe, str) and os.access(exe, os.X_OK):
        found = item(CHROME, "local-mcp", "ok", None, "chrome", "bridge installed")
    else:
        found = item(CHROME, "local-mcp", "failing", "native host missing", "chrome")
    if off is None:
        return [found]
    return [{**found, "toggle": True, "disabled": CHROME in off}]


def gog_result(code: int, out: str, err: str) -> tuple[str, str | None, str | None]:
    """`gog auth list --check --json`: every stored account must still get an access token."""
    try:
        accounts = json.loads(out).get("accounts")
    except (ValueError, AttributeError):
        accounts = None
    if not isinstance(accounts, list):
        health, error = outcome(code or 1, out, err)
        return health, error, None
    good = [a for a in accounts if isinstance(a, dict) and a.get("valid") is True]
    services = sorted(
        {s for a in good for s in a.get("services") or [] if isinstance(s, str) and len(s) < 30}
    )
    detail = ", ".join(services)[:100] or None
    if not accounts:
        return "failing", "no account signed in", None
    if len(good) < len(accounts):
        return (
            "failing",
            f"{len(accounts) - len(good)} of {len(accounts)} accounts need login",
            detail,
        )
    return "ok", None, detail


def cli(name: str, binary: str, args: list[str]) -> dict | None:
    path = shutil.which(binary)
    if not path:
        return None
    code, out, err = run([path, *args])
    if binary == "gog":
        health, error, detail = gog_result(code, out, err)
    else:
        health, error = outcome(code, out, err)
        detail = None
    return item(name, "cli-oauth", health, error, "cli", detail)


# declared in the connectors file


def declared(path: Path | None) -> tuple[list[dict], str | None]:
    """The file's entries (name, kind, check argv) and what was wrong with it, if anything."""
    if not path or not path.is_file():
        return [], None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return [], "not valid JSON"
    entries = data.get("connectors") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], 'expected {"connectors": [...]}'
    out, bad = [], 0
    for e in entries[:100]:
        if (
            not isinstance(e, dict)
            or not isinstance(e.get("name"), str)
            or e.get("kind") not in KINDS
        ):
            bad += 1
            continue
        check = e.get("check")
        if isinstance(check, str):
            try:
                check = shlex.split(check)
            except ValueError:
                check = None
        if not (isinstance(check, list) and check and all(isinstance(a, str) for a in check)):
            check = None
        argv = [os.path.expanduser(a) for a in check] if check else None
        group = e.get("category")
        group = group.strip()[:40] if isinstance(group, str) and group.strip() else None
        out.append({"name": e["name"], "kind": e["kind"], "category": group, "check": argv})
    return out, f"{bad} entries skipped (each needs a name and a known kind)" if bad else None


def check_declared(e: dict) -> dict:
    name, kind, group = e["name"], e["kind"], e["category"]
    if not e["check"]:
        return item(name, kind, "unknown", "no check command", "config", group=group)
    health, error = outcome(*run(e["check"], cwd=Path.home()))
    return item(name, kind, health, error, "config", group=group)


def order(i: dict) -> tuple:
    return (KINDS.index(i["kind"]), i["name"].lower())


def collect(claude: str, claude_json: Path | None, cwd: Path, config_file: Path | None) -> dict:
    """Run every check (in parallel, each with a timeout) and list them in preferred order."""
    entries, config_error = declared(config_file)
    jobs: list[Callable[[], list[dict] | dict | None]] = []
    if claude:
        jobs.append(lambda: mcp(claude, claude_json, cwd))
    jobs += [lambda c=c: cli(*c) for c in CLIS]
    jobs += [lambda e=e: check_declared(e) for e in entries]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda job: job(), jobs))
    items, seen = [], set()
    off = configured(claude_json, cwd)[1] if claude else None
    for found in [*results, chrome(claude_json, off)]:
        for i in found if isinstance(found, list) else [found] if found else []:
            if i["name"] not in seen:
                seen.add(i["name"])
                items.append(i)
    return {
        "items": sorted(items, key=order)[:MAX_ITEMS],
        "checked_at": info.stamp(),
        "config": str(config_file) if config_file and config_file.is_file() else None,
        "config_error": config_error,
    }
