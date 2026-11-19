"""Idle watchdog (2026-11-19): the main session acts only on typed input, so a turn that ends with
a promise ("next turn", "I'll do X now") or with workers still running can sit idle for long
(18 Nov 07:02: 28 minutes). The node checks while the session is idle and types one short
`[watchdog]` nudge when something is pending: at most once per idle stretch and COOLDOWN apart.
"""

import re

from . import agents

IDLE_SECONDS = 10 * 60  # idle this long with pending work before a nudge
COOLDOWN = 30 * 60  # seconds between two nudges
CHECK_SECONDS = 60  # an idle session with nothing pending is looked at again after this
# the last thing main said promises work it has not started
PROMISE = re.compile(
    r"\b(next turn|in the next (message|step)|i'?ll (now |then )?(do|start|run|check|"
    r"continue|follow up|get back)|i will (now |then )?(do|start|run|check|continue)|"
    r"(will|going to) (do|continue|pick) (this|it|that) (up )?(next|later|shortly))\b",
    re.IGNORECASE,
)


def last_text(entries: list[dict]) -> str:
    """The newest assistant text of a transcript tail, '' when the newest line is not one."""
    for e in reversed(entries):
        if e.get("type") == "user":
            return ""
        if e.get("type") == "assistant":
            text = agents._text((e.get("message") or {}).get("content"))
            if text.strip():
                return text
    return ""


def reasons(entries: list[dict], running: int) -> list[str]:
    """What is pending for an idle main session: running workers, a promise it ended on."""
    out = []
    if running:
        out.append(f"{running} subagent(s) still running")
    if PROMISE.search(last_text(entries)):
        out.append("your last reply promised work you have not started")
    return out


class Watchdog:
    def __init__(self) -> None:
        self.idle_since: float | None = None
        self.nudged = False  # this idle stretch already got its nudge
        self.last_nudge: float | None = None
        self.checked: float | None = None

    def due(self, state: str, now: float, pending) -> str | None:
        """The nudge line to type now, or None. `pending()` lists what is pending; it is only
        called once the session was idle long enough."""
        if state != "idle":
            self.idle_since, self.nudged, self.checked = None, False, None
            return None
        if self.idle_since is None:
            self.idle_since = now
        if (
            self.nudged
            or now - self.idle_since < IDLE_SECONDS
            or (self.last_nudge is not None and now - self.last_nudge < COOLDOWN)
            or (self.checked is not None and now - self.checked < CHECK_SECONDS)
        ):
            return None
        self.checked = now
        if not (found := pending()):
            return None
        self.nudged, self.last_nudge = True, now
        minutes = int((now - self.idle_since) // 60)
        return (
            f"[watchdog] idle {minutes} min with pending work: {'; '.join(found)}. "
            "Resume it now (relay results, start the promised step, queue timed work with "
            "hub-later), or close it. No reply if nothing is left."
        )
