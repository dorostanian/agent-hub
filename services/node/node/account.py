"""Backup account: when the assistant hits its plan's usage limit on account A (the agent CLI's
default config dir), run it on account B (CLAUDE_CONFIG_DIR=~/.claude-b) until A has reset.

Stdlib only: bin/setup-account-b imports it with a plain python3."""

import json
import re
import shlex
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .restart import AGENTS

ENV = "CLAUDE_CONFIG_DIR"
A_DIR = Path.home() / ".claude"
# never more than one switch in this many seconds
DEBOUNCE = 300
# when the limit line names no reset time: try the other account again after the 5-hour window
FALLBACK = 5 * 3600
# only the bottom of the pane: the latest output, a limit dialog, the prompt box and footer
BOTTOM_LINES = 25
# links from A's config dir into B's: rules, settings, skills, plugins, and the transcripts
# (with memory) plus running-session files, so B resumes the same chat and the node reads it
SHARED = (
    "CLAUDE.md",
    "settings.json",
    "keybindings.json",
    "skills",
    "plugins",
    "agents",
    "commands",
    "projects",
    "sessions",
)
# the prompts the agent is (re)started with: a limit line above one is from before that start
START_TAGS = ("[web] [account]", "[web] [restart]")
# the plan usage windows bin/statusline-usage saves: one at 100% used is a limit too
USAGE_WINDOWS = {"five_hour": "5-hour", "seven_day": "weekly"}

KINDS = (
    r"5-hour limit|session limit|weekly limit|Opus limit|Sonnet limit|Fable limit|usage limit|limit"
)
_LEAD = r"^[\s⎿⏺●│>*]*(?:API Error:\s*)?"
_SEP = r"\s*[·∙•]\s*"
LIMIT_LINES = (
    # "You've hit your 5-hour limit · resets 6pm (Europe/Amsterdam) · progress saved"
    re.compile(
        _LEAD + rf"You['’]ve hit your (?:{KINDS})(?=\s*(?:[·∙•.]|$))"
        rf"(?:{_SEP}resets (?P<reset>[^·∙•]+))?",
        re.I,
    ),
    # older CLI: "5-hour limit reached ∙ resets 6pm"
    re.compile(
        _LEAD + r"(?:5-hour|session|weekly|Opus|Sonnet) limit reached"
        rf"(?:{_SEP}resets (?P<reset>[^·∙•]+))?",
        re.I,
    ),
    # "Usage limit reached · continuing automatically at 6pm · esc to cancel",
    # "Usage limit reached · limit resets 6pm"
    re.compile(
        _LEAD + r"Usage limit reached(?: again)?"
        rf"(?:{_SEP}(?:limit resets|continuing automatically at) (?P<reset>[^·∙•]+))?",
        re.I,
    ),
    # legacy: "Claude usage limit reached. Your limit will reset at 5pm (Europe/Amsterdam)."
    # and the raw "Claude AI usage limit reached|1761843600"
    re.compile(
        _LEAD + r"Claude (?:AI )?usage limit reached"
        r"(?:\|(?P<epoch>\d{9,11})|\.?\s*Your limit will reset at (?P<reset>.+?)\.?\s*$)?",
        re.I,
    ),
)
_TZ = re.compile(r"\(([^()]+)\)\s*$")
_RESET = re.compile(
    r"^(?:(?P<mon>[A-Za-z]{3})[a-z]*\.?\s+(?P<day>\d{1,2}),?\s+(?:(?P<year>\d{4}),?\s+)?(?:at\s+)?)?"
    r"(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>[ap]m)$",
    re.I,
)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


@dataclass
class Limit:
    text: str
    resets_at: datetime | None


def parse_reset(text: str, now: datetime) -> datetime | None:
    """The CLI's reset time ("6pm", "6:30pm (Europe/Amsterdam)", "Nov 3, 9am", "Jan 2, 2027,
    9am"): a time alone is its next occurrence after `now` (a few minutes late still counts as
    today), a date without a year is this year unless that is long past."""
    text = text.strip().rstrip(".").strip()
    tz = now.tzinfo or UTC
    if m := _TZ.search(text):
        try:
            tz = ZoneInfo(m.group(1).strip())
        except (ValueError, KeyError):  # ZoneInfoNotFoundError is a KeyError
            pass
        text = text[: m.start()].strip()
    m = _RESET.match(text)
    if not m or not 1 <= int(m["h"]) <= 12 or int(m["m"] or 0) > 59:
        return None
    hour = int(m["h"]) % 12 + (12 if m["ap"].lower() == "pm" else 0)
    minute = int(m["m"] or 0)
    local = now.astimezone(tz)
    if not m["mon"]:
        at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return at + timedelta(days=1) if at < local - timedelta(minutes=5) else at
    if m["mon"].lower() not in MONTHS:
        return None
    year = int(m["year"]) if m["year"] else local.year
    try:
        at = datetime(
            year, MONTHS.index(m["mon"].lower()) + 1, int(m["day"]), hour, minute, tzinfo=tz
        )
    except ValueError:
        return None
    if not m["year"] and at < local - timedelta(days=1):
        at = at.replace(year=year + 1)
    return at


def find_limit(pane: str, now: datetime) -> Limit | None:
    """The latest usage-limit line at the bottom of the pane, unless the agent was (re)started
    after it (our own `[web] [account]` / `[web] [restart]` prompt shows below it)."""
    found = None
    for line in pane.rstrip().splitlines()[-BOTTOM_LINES:]:
        if any(tag in line for tag in START_TAGS):
            found = None
            continue
        for rx in LIMIT_LINES:
            if m := rx.search(line):
                d = m.groupdict()
                if d.get("epoch"):
                    at = datetime.fromtimestamp(int(d["epoch"]), UTC)
                else:
                    at = parse_reset(d["reset"], now) if d.get("reset") else None
                found = Limit(line.strip(), at)
                break
    return found


def usage_limit(path: Path, current: str, b_dir: Path, since: float, now: float) -> Limit | None:
    """The active account's 5-hour or weekly window at 100% used in the status line's usage file
    (bin/statusline-usage), a limit until its reset (the later one when both are full). Only
    data saved under the active account's config dir after `since` (the last switch) counts:
    the file is shared by every session on the host, an older wrapper saves no config dir."""
    try:
        d = json.loads(path.read_text())
        where = Path(d["config_dir"] or A_DIR).expanduser().resolve()
        owner = "B" if where == b_dir.resolve() else "A" if where == A_DIR.resolve() else None
        if owner != current or float(d["at"]) <= since:
            return None
        full = [
            (int(w["resets_at"]), name)
            for key, name in USAGE_WINDOWS.items()
            if isinstance(w := d.get(key), dict)
            and float(w["used_percentage"]) >= 100
            and int(w["resets_at"]) > now
        ]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
    if not full:
        return None
    resets, name = max(full)
    return Limit(
        f"{current} {name} usage at 100% until {resets}", datetime.fromtimestamp(resets, UTC)
    )


def logged_in(config_dir: Path) -> bool:
    """The agent CLI's `.claude.json` in that config dir names an account (`oauthAccount`, no
    secret). Credentials themselves (Keychain, `.credentials.json`) are never read."""
    try:
        return bool(json.loads((config_dir / ".claude.json").read_text()).get("oauthAccount"))
    except (OSError, ValueError, AttributeError):
        return False


def shared(b_dir: Path, a_dir: Path, name: str) -> bool:
    return (b_dir / name).resolve() == (a_dir / name).resolve()


def problems(b_dir: Path, a_dir: Path | None = None) -> list[str]:
    """What keeps account B from being used; empty when it is ready."""
    a_dir = a_dir or A_DIR
    if not b_dir.is_dir():
        return [f"{b_dir} does not exist"]
    out = []
    if not logged_in(b_dir):
        out.append("not logged in")
    if not shared(b_dir, a_dir, "projects"):
        out.append("projects not shared (the chat could not resume)")
    return out


def active(start_command: str, b_dir: Path) -> str:
    """B when the pane's command line sets CLAUDE_CONFIG_DIR to B's dir, else A."""
    try:
        argv = shlex.split(start_command)
        if len(argv) == 1 and " " in argv[0]:
            argv = shlex.split(argv[0])
    except ValueError:
        return "A"
    for a in argv:
        if Path(a).name in AGENTS:
            break
        if a.startswith(f"{ENV}="):
            value = Path(a.split("=", 1)[1]).expanduser()
            return "B" if value.resolve() == b_dir.resolve() else "A"
    return "A"


def with_config_dir(argv: list[str], config_dir: Path | None) -> list[str]:
    """The command line with CLAUDE_CONFIG_DIR set to `config_dir` (None: the default, A)."""
    at = next((i for i, a in enumerate(argv) if Path(a).name in AGENTS), 0)
    prefix = [a for a in argv[:at] if not a.startswith(f"{ENV}=")]
    if config_dir:
        assign = f"{ENV}={config_dir}"
        prefix = (
            [*prefix[:1], assign, *prefix[1:]]
            if prefix[:1] == ["env"]
            else ["env", assign, *prefix]
        )
    elif prefix == ["env"]:
        prefix = []
    return [*prefix, *argv[at:]]


def prompt(to: str) -> str:
    return (
        f"[web] [account] The node moved this session to account {to} after a plan usage limit "
        "(same chat). Continue the task you were working on; do not repeat finished work. "
        "No reply needed."
    )


def when(epoch: float, now: float) -> str:
    """Local "HH:MM", with the weekday when it is not today."""
    at, today = datetime.fromtimestamp(epoch).astimezone(), datetime.fromtimestamp(now).astimezone()
    return at.strftime("%H:%M" if at.date() == today.date() else "%a %H:%M")


@dataclass
class State:
    # epoch s at which each account is free again, as its limit line said
    resets: dict = field(default_factory=dict)
    switched_at: float = 0.0
    # the limit line last handled and its reset (parsed once: "6pm" is not re-read as tomorrow)
    line: str = ""
    line_resets: float = 0.0
    # the one-time notice already sent for the current limit ("missing", "both")
    told: str = ""


def load(path: Path | None) -> State:
    try:
        d = json.loads(path.read_text()) if path else {}
        return State(
            resets={k: float(v) for k, v in (d.get("resets") or {}).items() if v is not None},
            switched_at=float(d.get("switched_at") or 0),
            line=str(d.get("line") or ""),
            line_resets=float(d.get("line_resets") or 0),
            told=str(d.get("told") or ""),
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return State()


def save(path: Path | None, st: State) -> None:
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(st)))
    tmp.replace(path)


def decide(
    st: State, current: str, limit: Limit | None, missing: list[str], now: float
) -> tuple[str | None, str | None]:
    """One check: (account to switch to or None, notice for the hub or None); updates `st`.

    The active account at its limit moves to the other one when that one is ready and not at its
    own limit; B moves back to A once A's reset time has passed. A limit line whose reset time
    has passed no longer counts. At most one switch per DEBOUNCE (that also covers the previous
    account's limit line while the resumed chat redraws), and a notice that changes nothing goes
    out once per limit."""
    if now - st.switched_at < DEBOUNCE:
        return None, None
    if not limit:
        st.line = ""
    elif limit.text != st.line:
        st.line = limit.text
        st.line_resets = limit.resets_at.timestamp() if limit.resets_at else now + FALLBACK
    if not limit or now >= st.line_resets:
        st.told = ""
        a_free = st.resets.get("A")
        if current == "B" and a_free is not None and now >= a_free:
            st.resets.pop("A", None)
            st.switched_at = now
            return "A", "🔁 Switched back to account A (its limit has reset)"
        return None, None
    resets = st.resets[current] = st.line_resets
    other = "B" if current == "A" else "A"
    if current == "A" and missing:
        if st.told == "missing":
            return None, None
        st.told = "missing"
        return None, (
            f"⚠️ Account A hit its usage limit (resets {when(resets, now)}). Account B is not "
            f"ready ({'; '.join(missing)}): run <code>setup-account-b</code> on this host."
        )
    other_free = st.resets.get(other)
    if other_free is not None and now < other_free:
        if st.told == "both":
            return None, None
        st.told = "both"
        return None, (
            f"⏸️ Both accounts hit their usage limit. Account {other} resets "
            f"{when(other_free, now)}, {current} {when(resets, now)}."
        )
    st.resets.pop(other, None)
    st.switched_at, st.told = now, ""
    if other == "B":
        note = f"A resets {when(resets, now)}"
        if not limit.resets_at:
            note = f"A reset time unknown, trying A again {when(resets, now)}"
        return "B", f"🔁 Switched to account B ({note})"
    return "A", f"🔁 Switched back to account A (B hit its limit, B resets {when(resets, now)})"
