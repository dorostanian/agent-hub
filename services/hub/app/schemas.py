from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, model_validator

from .render import real_newlines

# a thread summary (2 to 4 sentences), at most
SUMMARY_MAX = 800
# text an assistant sends: a literal "\\n" (from a double-quoted shell argument) is a line break
AgentText = Annotated[str, AfterValidator(real_newlines)]
# the user's comment on Work on this (a checklist item), at most
CHECK_COMMENT_MAX = 500
# a typed reply to a "Waiting on you" item or an item inside a message, at most
REPLY_MAX = 20_000


class Command(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_-]{1,32}$")
    description: str = ""
    icon: str = ""
    text: str = ""
    action: Literal["interrupt", "compact"] | None = None
    confirm: bool = False
    args: str | None = None
    pinned: bool = False


class Commands(BaseModel):
    commands: list[Command]


class LinkIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    url: str = Field(pattern=r"^https?://\S+$", max_length=500)
    icon: str = Field("globe", max_length=32)


class Links(BaseModel):
    links: list[LinkIn] = Field(max_length=50)


RunModel = Literal["haiku", "sonnet", "opus", "fable"]
RunEffort = Literal["low", "medium", "high", "xhigh", "max"]


class SendIn(BaseModel):
    text: str = Field(min_length=1)
    reply_to: int | None = None
    # sent from a thread tab: the message lands in that thread
    thread_id: int | None = None
    # the composer's picks for this request's subagents; None = the Subagents setting
    model: RunModel | None = None
    effort: RunEffort | None = None
    # typed while one agent is selected: kept under it (its progress `worker` name) and, while
    # it runs, delivered to it as `tell agent <agent_id>: <text>`
    worker: str | None = Field(None, max_length=100)
    agent_id: str | None = Field(None, pattern=r"^[\w-]{1,64}$")


class ThreadIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ThreadMuteIn(BaseModel):
    muted: bool


class MoveIn(BaseModel):
    """The user moves a message (and its replies) to a thread; null = the Inbox."""

    thread_id: int | None


class MergeIn(BaseModel):
    """Merge a thread into this one of the same host."""

    into: int


class MergeGroupIn(BaseModel):
    """Merge a host's threads into the one named `title` (found, ignoring case, or new)."""

    title: str = Field(min_length=1, max_length=200)
    ids: list[int] = Field(min_length=1, max_length=100)


class NodeThreadIn(BaseModel):
    """hub-thread new/apply: find or create the thread by title, then sort `ids` into it."""

    title: str = Field(min_length=1, max_length=200)
    ids: list[int] = Field(default_factory=list, max_length=2000)


class NoteIn(BaseModel):
    """hub-thread note: replaces the thread's note; "" clears it."""

    note: str = Field(max_length=600)


class SummaryIn(BaseModel):
    """hub-thread summary: replaces the thread's summary for the user; "" clears it."""

    summary: str = Field(max_length=SUMMARY_MAX)


class PinIn(BaseModel):
    """Older nodes' single pin (PUT .../pin): pin 1 becomes the text of `message_id` (a
    message of the thread), else `text`; "" removes every pin. Max length: PIN_MAX in core."""

    text: str = Field(default="", max_length=1000)
    message_id: int | None = None


class PinAddIn(BaseModel):
    """A new pin: the text of `message_id` (a message of the thread), else `text`. Limits:
    PIN_MAX, PIN_TITLE_MAX and PIN_COUNT in core."""

    text: str = Field(default="", max_length=1000)
    title: str = Field(default="", max_length=200)
    message_id: int | None = None


class PinEditIn(BaseModel):
    """New text and/or title for a pin; a field left out stays."""

    text: str | None = Field(default=None, max_length=1000)
    title: str | None = Field(default=None, max_length=200)


class CheckAddIn(BaseModel):
    """New checklist items (one short line each), optionally from message `message_id`. Limits:
    CHECK_MAX and CHECK_COUNT (not counting done items) in core; an add keeps only the newest
    CHECK_DONE_KEEP done items."""

    texts: list[str] = Field(min_length=1, max_length=20)
    message_id: int | None = None
    # human (needs the user) or robot (an agent can do it alone); checked in core (400)
    kind: str | None = None  # none: guessed from the text (guess_kind)


class CheckEditIn(BaseModel):
    """A checklist item's new status (open, done, dismissed, working) and/or text; a field left
    out stays. `done` (older nodes): true is status done, false open. `blocked`: flag the item
    as waiting on something with this reason (an empty string unflags). `kind`: human or robot."""

    text: str | None = Field(default=None, max_length=1000)
    status: Literal["open", "done", "dismissed", "working"] | None = None
    done: bool | None = None
    blocked: str | None = Field(default=None, max_length=1000)
    kind: str | None = None

    def new_status(self) -> str | None:
        if self.status is not None:
            return self.status
        return None if self.done is None else "done" if self.done else "open"


class ArchiveIn(BaseModel):
    """hub-thread archive t<id> [--before w<id>] / unarchive t<id>."""

    before: int = 0
    restore: bool = False


class CheckWorkIn(BaseModel):
    """Work on this, with the user's optional comment for the assistant."""

    comment: str = Field(default="", max_length=CHECK_COMMENT_MAX)


class PinOrderIn(BaseModel):
    """Every pin id of the thread, in the new order."""

    ids: list[int] = Field(max_length=100)


class AssignIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=2000)


class ReadIn(BaseModel):
    last_id: int


class ControlIn(BaseModel):
    action: Literal[
        "interrupt",
        "restart",
        "compact",
        "stop_agent",
        "tell_agent",
        "stop_process",
        "raw",
        "provider",
    ]
    provider: Literal["claude", "opencode", "codex", "copilot"] | None = None
    agent_id: str | None = None
    # a background shell of the assistant session (its task id)
    process_id: str | None = Field(None, pattern=r"^[\w-]{1,64}$")
    text: str | None = None


class BatteryIn(BaseModel):
    percent: int = Field(ge=0, le=100)
    plugged: bool = False
    secs_left: int | None = Field(None, ge=0)


class UsageWindowIn(BaseModel):
    used_percentage: float = Field(ge=0, le=100)
    resets_at: int = Field(ge=0)


class DayQuotaIn(BaseModel):
    """Today's share of the weekly quota, all in % of the week: `budget` for the day, `used` since
    the start of today, `left` of the budget; `start_used` (weekly % used then) was read at
    `start_at` (epoch seconds); `estimated`: no reading from before today, `start_used` is a
    guess."""

    budget: float = Field(ge=0, le=100)
    used: float = Field(ge=0, le=100)
    left: float = Field(ge=0, le=100)
    start_used: float = Field(ge=0, le=100)
    start_at: int = Field(ge=0)
    estimated: bool = False


class UsageIn(BaseModel):
    """Plan usage from the node's status line wrapper; `at` and `resets_at` are epoch seconds."""

    five_hour: UsageWindowIn | None = None
    seven_day: UsageWindowIn | None = None
    day: DayQuotaIn | None = None
    at: int = Field(ge=0)


class AccountIn(BaseModel):
    """Which subscription runs the assistant: A (default) or B (the backup after a usage limit),
    and when A resets (epoch seconds) once known."""

    active: Literal["A", "B"]
    a_resets: int | None = Field(None, ge=0)


class AgentHookIn(BaseModel):
    """The node's Agent spawn hook: in the CLI settings file, the subagent model and effort it
    enforces, and whether the assistant session has ASSISTANT_DIR (None: unknown)."""

    installed: bool = False
    settings: str | None = Field(None, max_length=500)
    model: str | None = Field(None, max_length=40)
    effort: str | None = Field(None, max_length=20)
    max_agents: int | None = None
    session_env: bool | None = None


class UsageStatsIn(BaseModel):
    """Node usage stats (node/usage_stats.py): estimated USD cost today and median of the prior
    days, this month so far and on usage credits since the weekly limit (None: under it),
    compactions in 24h (None: no compact log), spawns per hour and tool calls per turn."""

    cost_day: float = Field(0, ge=0)
    cost_median: float = Field(0, ge=0)
    cost_month: float = Field(0, ge=0)
    credits_since: str | None = Field(None, max_length=40)
    cost_credits: float | None = Field(None, ge=0)
    compactions_day: int | None = Field(None, ge=0)
    spawns_hour: int = Field(0, ge=0)
    spawns_hour_max: int = Field(0, ge=0)
    tools_per_turn_p90: float = Field(0, ge=0)
    turns: int = Field(0, ge=0)
    turns_over_6: int = Field(0, ge=0)
    at: str = Field(max_length=40)


class SystemIn(BaseModel):
    """CPU, memory and (laptops) battery of a node's machine, plus its plan usage and account."""

    cpu: float = Field(ge=0, le=100)
    mem: float = Field(ge=0, le=100)
    load: list[float] = Field(default_factory=list, max_length=3)
    cores: int = Field(0, ge=0, le=4096)
    mem_used_gb: float = Field(0, ge=0)
    mem_total_gb: float = Field(0, ge=0)
    battery: BatteryIn | None = None
    usage: UsageIn | None = None
    account: AccountIn | None = None
    # the Agent spawn hook, refreshed into the host's capabilities
    agent_hook: AgentHookIn | None = None
    usage_stats: UsageStatsIn | None = None


class RunIn(BaseModel):
    args: str | None = None


class PrefsIn(BaseModel):
    voice_replies: bool | None = None


class AnswerIn(BaseModel):
    type: Literal["button", "form", "select", "openui"]
    value: str | dict | list


class Capabilities(BaseModel):
    """What the node can report and do; the UI hides or greys what a host does not report."""

    agent: Literal["claude", "opencode", "codex", "copilot"] | None = None
    providers: list[Literal["claude", "opencode", "codex", "copilot"]] = []
    version: str | None = Field(None, max_length=80)
    account: bool = False
    mcp: bool = False
    model: bool = False
    compact: bool = False
    schedules: Literal["launchd"] | None = None
    rules: bool = False
    # the agent CLI's memory directory (facts); None from nodes older than this
    knowledge: bool | None = None
    # per-job model and effort for scheduled jobs; None from nodes older than this
    job_settings: bool | None = None
    # when a scheduled job runs (the node rewrites its launchd plist); None from older nodes
    job_schedule: bool | None = None
    # edit, run now and delete hub-later prompts from the app; None from older nodes
    later: bool | None = None
    # the Agent spawn hook (Claude hosts); None from older nodes
    agent_hook: AgentHookIn | None = None


class RegisterIn(BaseModel):
    commands: list[Command] | None = None
    description: str | None = Field(None, max_length=300)
    # what the node can handle, e.g. ["effort"]; older nodes send nothing
    features: list[str] | None = None
    capabilities: Capabilities | None = None


InfoPart = Literal[
    "account", "usage", "connectors", "mcp_live", "host", "schedules", "rules", "knowledge"
]


class InfoIn(BaseModel):
    """Settings snapshot from the node: only the sections it collected this time."""

    parts: dict[InfoPart, dict]
    req: str | None = Field(None, max_length=64)


class RefreshIn(BaseModel):
    parts: list[InfoPart] = Field(min_length=1, max_length=8)


class ConnectorToggleIn(BaseModel):
    """An MCP server on or off for the assistant's project (applies on session restart)."""

    name: str = Field(min_length=1, max_length=100)
    enabled: bool


class KnowledgeChangeIn(BaseModel):
    """A fact change from the Settings tab, relayed to the node (never stored): add needs
    type, description and body; edit sends the fields it changes; delete only the file."""

    op: Literal["add", "edit", "delete"]
    file: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.md$")
    name: str | None = Field(None, max_length=100)
    description: str | None = Field(None, max_length=1000)
    type: str | None = Field(None, pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    title: str | None = Field(None, max_length=100)
    hook: str | None = Field(None, max_length=300)
    section: str | None = Field(None, max_length=100)
    body: str | None = Field(None, max_length=30_000)


class PeersIn(BaseModel):
    """Patch: `trusted` replaces the list; `allow` sets pairs ("a>b"), null removes one."""

    trusted: list[Annotated[str, Field(pattern=r"^[A-Za-z0-9._-]{1,100}$")]] | None = None
    allow: dict[str, bool | None] | None = None


class RenameIn(BaseModel):
    display_name: str = Field(max_length=100)


class HiddenIn(BaseModel):
    host: str = Field(min_length=1, max_length=100)
    hidden: bool


EffortLevel = Literal["low", "medium", "high", "xhigh", "max"]


class CodexModels(BaseModel):
    main: Literal["gpt-6-luna", "gpt-6.1-sol", "gpt-6-astra"] = "gpt-6-luna"
    agents: Literal["gpt-6-luna", "gpt-6.1-sol", "gpt-6-astra"] = "gpt-6.1-sol"


ClaudeModel = Literal[
    "default",
    "claude-haiku-5-5",
    "claude-sonnet-5-5",
    "claude-opus-5-5",
    "claude-fable-5-2",
    "claude-fable-5-1",
]


class ClaudeModels(BaseModel):
    """`default` leaves that model as it is."""

    main: ClaudeModel = "default"
    agents: ClaudeModel = "default"


CopilotModel = Literal[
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
]


class CopilotModels(BaseModel):
    """GitHub Copilot CLI model ids (dots)."""

    main: CopilotModel = "claude-sonnet-5.5"
    agents: CopilotModel = "claude-opus-5.5"


class EffortIn(BaseModel):
    claude: ClaudeModels | None = None
    copilot: CopilotModels | None = None
    codex: CodexModels | None = None
    main: EffortLevel | None = None
    agents: EffortLevel | None = None
    max_agents: int | None = Field(None, ge=1, le=10)


CLOCK = r"^([01]\d|2[0-3]):([0-5]\d)$"


class ScheduleIn(BaseModel):
    """When a job runs: off, every N minutes (inside from-to), or at fixed times of day; on all
    days or only on `days` (0 = Sunday)."""

    off: bool = False
    every: int | None = Field(None, ge=15, le=720)
    from_: str | None = Field(None, alias="from", pattern=CLOCK)
    to: str | None = Field(None, pattern=CLOCK)
    at: list[Annotated[str, Field(pattern=CLOCK)]] | None = Field(None, min_length=1, max_length=24)
    days: list[Annotated[int, Field(ge=0, le=6)]] | None = Field(None, max_length=7)

    @model_validator(mode="after")
    def one_shape(self):
        if self.off:
            return self
        if (self.every is None) == (self.at is None):
            raise ValueError("give `every` or `at`, or set `off`")
        if self.at is not None and (self.from_ or self.to):
            raise ValueError("`from` and `to` go with `every`")
        if (self.from_ or "00:00") > (self.to or "23:59"):
            raise ValueError("`from` must be before `to`")
        return self

    def stored(self) -> dict:
        """The schedule as the node reads it: only the fields that matter, days sorted."""
        if self.off:
            return {"off": True}
        out: dict = (
            {"every": self.every, "from": self.from_ or "00:00", "to": self.to or "23:59"}
            if self.every is not None
            else {"at": sorted(set(self.at or []))}
        )
        if self.days and len(set(self.days)) < 7:
            out["days"] = sorted(set(self.days))
        return out


class JobIn(BaseModel):
    """A scheduled job's subagent model (Agent tool alias) and effort; a missing field stays
    as it is, `default` = the host's agents setting. `schedule` sets when it runs, `default`
    restores the installed schedule."""

    model: Literal["default", "haiku", "sonnet", "opus", "fable"] | None = None
    effort: Literal["default", "low", "medium", "high", "xhigh", "max"] | None = None
    schedule: ScheduleIn | Literal["default"] | None = None


class LaterIn(BaseModel):
    """A new time (`HH:MM`, `YYYY-MM-DD HH:MM` or `+30m`, as hub-later takes it) and/or prompt
    for a waiting hub-later prompt; a missing field stays as it is."""

    when: str | None = Field(default=None, min_length=1, max_length=40)
    prompt: str | None = Field(default=None, min_length=1, max_length=4000)


class TTSIn(BaseModel):
    voice: str = Field(min_length=1, max_length=40)


class SecretIn(BaseModel):
    """A secret of one assistant. The value is stored as given and never sent back whole."""

    value: str = Field(min_length=1, max_length=4096)


class MenuItemIn(BaseModel):
    action: str = Field(pattern=r"^[a-z][a-z-]{0,23}$")
    on: bool = True


class MessageMenuIn(BaseModel):
    """Message context menu: actions in display order, each on or off. Empty = defaults."""

    items: list[MenuItemIn] = Field(max_length=20)


class PeerIn(BaseModel):
    to: str = Field(min_length=1, max_length=100)
    text: AgentText = Field(min_length=1, max_length=8000)
    reply_to: int | None = None


class AckIn(BaseModel):
    ids: list[int]


class StateIn(BaseModel):
    master_state: str | None = None
    activity: dict | None = None
    agents: dict | None = None


class MessageItem(BaseModel):
    """One decision inside a message: its own buttons and, with `input`, a small reply box."""

    text: str = Field(min_length=1, max_length=300)
    buttons: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list, max_length=6
    )
    input: bool = False


class NotifyIn(BaseModel):
    html: AgentText = ""
    reply_to: int | None = None
    buttons: list[list[str]] | None = None
    form: dict | None = None
    select: dict | None = None
    items: list[MessageItem] | None = Field(None, max_length=20)
    # something the user must do: shows in the "Needs you" bell, optionally until a deadline
    action: bool = False
    due: datetime | None = None
    # hub-notify --thread: a thread id, or a title (found or created); without either the
    # message follows the thread of the one it replies to
    thread: int | None = None
    thread_title: str | None = Field(None, max_length=200)


class TranscriptIn(BaseModel):
    text: str


class ProgressIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    name: str | None = None  # the worker's name (subagent description), cut to 100


class ReactIn(BaseModel):
    id: int
    emoji: str = Field(min_length=1, max_length=16)


class WaitingItem(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    buttons: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(
        default_factory=list, max_length=6
    )
    # optional, shown on the item's "Needs you" card: a deadline ("2026-10-31",
    # "2026-10-31T17:00" or short text like "Fri") and one short line of context
    due: str | None = Field(None, max_length=40)
    context: str | None = Field(None, max_length=200)
    # optional identity the assistant knows the item by (a message id like "1458"): a dismissal
    # follows the ref, or the text when there is none
    ref: str | None = Field(None, max_length=40)


class StatusIn(BaseModel):
    html: AgentText = ""
    waiting: list[WaitingItem] | None = Field(None, max_length=20)


# also used for the items inside a message (`/api/messages/{id}/items/tap` and `/reply`)
class StatusTapIn(BaseModel):
    item: int = Field(ge=0)
    label: str = Field(min_length=1, max_length=40)
    text: str  # the item text the user saw, so a status replaced meanwhile is not misread


class StatusDismissIn(BaseModel):
    item: int = Field(ge=0)
    text: str  # the item text the user saw


class StatusReplyIn(BaseModel):
    item: int = Field(ge=0)
    text: str  # the item text the user saw
    reply: str = Field(min_length=1, max_length=REPLY_MAX)
