import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from . import knowledge
from .agents import DEFAULT_SCHEDULED_PATTERN
from .info import assistant_env, find_claude

ROOT = Path(__file__).resolve().parent.parent


def default_project_dir() -> Path:
    workspace = str(Path.home() / "workspace")
    return Path.home() / ".claude" / "projects" / workspace.replace("/", "-")


@dataclass
class Config:
    name: str
    hub_url: str
    tmux_target: str = "claude:"
    project_dir: Path = Path(".")
    inbox_log: Path | None = None
    port: int = 8791
    commands_file: Path = ROOT / "commands.json"
    stt_cmd: str = ""
    tts_cmd: str = ""
    poll_seconds: float = 2.0
    photo_dir: Path = ROOT / "data" / "photos"
    scheduled_pattern: str = ""
    description: str = ""
    # agent CLI settings file whose saved effortLevel is kept after `/effort` (None: leave it)
    claude_settings: Path | None = None
    # settings snapshot sources; None (the default, used by tests) leaves that section out
    claude_bin: str = ""
    claude_json: Path | None = None
    assistant_dir: Path | None = None
    # extra connectors (API tokens, service accounts, scripts) with their check commands
    connectors_file: Path | None = None
    launch_agents: Path | None = None
    probe_dir: Path | None = None
    # the agent CLI's memory dir (facts + MEMORY.md) and where Settings-tab proposals wait
    memory_dir: Path | None = None
    knowledge_dir: Path | None = None
    # this node's hub token (created on first start, 0600); None: send none (tests)
    token_file: Path | None = None
    # the agent CLI's `<pid>.json` files naming each running process's session; None: newest
    # transcript only (tests)
    claude_sessions: Path | None = None
    # plan usage saved by bin/statusline-usage, sent with the system stats; None: none (tests)
    usage_file: Path | None = None
    # the agent CLI's transcripts of every project, to estimate today's use when the usage
    # readings do not reach back to the start of the day; None: no estimate from them (tests)
    claude_projects: Path | None = None
    # backup account's config dir (CLAUDE_CONFIG_DIR), used after a usage limit, and where the
    # switch state is kept; None: off (tests)
    account_b: Path | None = None
    account_state: Path | None = None
    # hub-work jobs (jobs.json, logs, results); None: off (tests)
    work_dir: Path | None = None
    # the root helper's socket (hub-root), when one is installed on this host
    root_socket: Path | None = None
    # hub-later's timed prompts (later.json); None: off (tests)
    later_file: Path | None = None
    # assistant state dir (ASSISTANT_STATE_DIR): daily compaction cap and last-sweep; None: off
    state_dir: Path | None = None


def load() -> Config:
    load_dotenv(ROOT / ".env")
    inbox = os.getenv("INBOX_LOG")
    assistant_dir = Path(
        os.path.expanduser(os.getenv("ASSISTANT_DIR", ROOT.parent.parent / "assistant"))
    )
    memory = os.getenv("MEMORY_DIR")
    project = os.getenv("CLAUDE_PROJECT_DIR")
    cwd = assistant_env(assistant_dir / "assistant.env")["ASSISTANT_CWD"]
    state = assistant_env(assistant_dir / "assistant.env", ("ASSISTANT_STATE_DIR",)).get(
        "ASSISTANT_STATE_DIR"
    )
    work = os.getenv("WORK_DIR") or Path(state or "~/.local/state/assistant") / "work"
    return Config(
        name=os.environ["NODE_NAME"],
        hub_url=os.environ["HUB_URL"].rstrip("/"),
        tmux_target=os.getenv("TMUX_TARGET", "claude:"),
        project_dir=(
            Path(os.path.expanduser(os.getenv("CLAUDE_PROJECT_DIR", "")))
            if os.getenv("CLAUDE_PROJECT_DIR")
            else default_project_dir()
        ),
        inbox_log=Path(os.path.expanduser(inbox)) if inbox else None,
        port=int(os.getenv("NODE_PORT", "8791")),
        commands_file=Path(os.path.expanduser(os.getenv("COMMANDS_FILE", ROOT / "commands.json"))),
        stt_cmd=os.getenv("STT_CMD", str(ROOT / "bin" / "stt-default")),
        tts_cmd=os.getenv("TTS_CMD", str(ROOT / "bin" / "tts-default")),
        scheduled_pattern=os.getenv("SCHEDULED_AGENT_PATTERN", DEFAULT_SCHEDULED_PATTERN),
        description=os.getenv("NODE_DESCRIPTION", "").strip(),
        claude_settings=(
            Path(os.path.expanduser(os.getenv("CLAUDE_SETTINGS", "~/.claude/settings.json")))
            if os.getenv("CLAUDE_SETTINGS", "x")
            else None
        ),
        photo_dir=Path(os.path.expanduser(os.getenv("PHOTO_DIR", ROOT / "data" / "photos"))),
        claude_bin=find_claude(),
        claude_json=Path.home() / ".claude.json",
        assistant_dir=assistant_dir,
        connectors_file=Path(
            os.path.expanduser(
                os.getenv("CONNECTORS_FILE", assistant_dir / "connectors.local.json")
            )
        ),
        launch_agents=(
            Path.home() / "Library" / "LaunchAgents" if sys.platform == "darwin" else None
        ),
        # `claude -p /usage` runs here: an empty folder, so no project settings or MCP load
        probe_dir=ROOT / "data" / "usage-probe",
        # MEMORY_DIR, else the memory dir next to the transcripts the node already reads
        # (CLAUDE_PROJECT_DIR), else the one the agent CLI uses for ASSISTANT_CWD
        memory_dir=(
            Path(os.path.expanduser(memory))
            if memory
            else (
                Path(os.path.expanduser(project)) / "memory"
                if project
                else knowledge.default_dir(cwd)
            )
        ),
        knowledge_dir=Path(
            os.path.expanduser(os.getenv("KNOWLEDGE_STATE_DIR", ROOT / "data" / "knowledge"))
        ),
        token_file=Path(
            os.path.expanduser(os.getenv("NODE_TOKEN_FILE", ROOT / "data" / "hub-token"))
        ),
        claude_sessions=Path.home() / ".claude" / "sessions",
        claude_projects=Path.home() / ".claude" / "projects",
        usage_file=Path(os.path.expanduser(os.getenv("USAGE_FILE", "~/.agent-hub/usage.json"))),
        account_b=(
            Path(os.path.expanduser(os.getenv("ACCOUNT_B_DIR", "~/.claude-b")))
            if os.getenv("ACCOUNT_B_DIR", "x")
            else None
        ),
        account_state=ROOT / "data" / "account.json",
        work_dir=Path(os.path.expanduser(work)),
        root_socket=Path(os.getenv("ROOT_HELPER_SOCKET", "/var/run/agent-hub-root.sock")),
        later_file=ROOT / "data" / "later.json",
        state_dir=Path(os.path.expanduser(state or "~/.local/state/assistant")),
    )
