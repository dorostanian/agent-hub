from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Host(Base):
    __tablename__ = "hosts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen: Mapped[datetime | None] = mapped_column(DateTime)
    master_state: Mapped[str] = mapped_column(String(20), default="unknown")
    status_html: Mapped[str] = mapped_column(Text, default="")
    status_at: Mapped[datetime | None] = mapped_column(DateTime)
    # structured "Waiting on you" items: [{"text", "buttons": [...], "answer": label | None,
    # "ref", "dismissed"}]
    status_waiting: Mapped[list | None] = mapped_column(JSON)
    agents: Mapped[dict] = mapped_column(JSON, default=dict)
    activity: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    commands: Mapped[list] = mapped_column(JSON, default=list)
    prefs: Mapped[dict] = mapped_column(JSON, default=dict)
    last_read_id: Mapped[int] = mapped_column(default=0)
    description: Mapped[str] = mapped_column(String(300), default="", server_default="")
    # shown in the app instead of the name (None: the name); routing still uses the name
    display_name: Mapped[str | None] = mapped_column(String(100))
    # saved reasoning effort {"main", "agents", "codex"?} (None: defaults, never sent)
    effort: Mapped[dict | None] = mapped_column(JSON)
    # effort levels last queued to this host's node ({"main", "agents"}), to skip repeats
    effort_applied: Mapped[dict | None] = mapped_column(JSON)
    # model and effort per scheduled job: {"mailwatch": {"model": "sonnet", "effort": "medium"}};
    # `default` is never stored, so a job without an entry runs at the agents level
    jobs: Mapped[dict | None] = mapped_column(JSON)
    # silenced on every device: no push, toast or sound (unread still counts)
    muted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # what the node can report and do, sent at register (None: older node, nothing reported)
    capabilities: Mapped[dict | None] = mapped_column(JSON)
    # settings snapshot pushed by the node, one entry per section with its time ("at");
    # rules.local.md text is never stored here (kept in memory for a few minutes)
    info: Mapped[dict | None] = mapped_column(JSON)


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"), index=True)
    direction: Mapped[str] = mapped_column(String(3))  # "in" = user to agent, "out" = agent to user
    kind: Mapped[str] = mapped_column(String(10), default="text")
    text: Mapped[str] = mapped_column(Text, default="")
    html: Mapped[str] = mapped_column(Text, default="")
    reply_to: Mapped[int | None] = mapped_column()
    buttons: Mapped[list | None] = mapped_column(JSON)
    form: Mapped[dict | None] = mapped_column(JSON)
    select: Mapped[dict | None] = mapped_column(JSON)
    answer: Mapped[dict | None] = mapped_column(JSON)
    # per-item decisions inside the message: [{"text", "buttons", "input", "answer", "reply"}]
    items: Mapped[list | None] = mapped_column(JSON)
    reactions: Mapped[list] = mapped_column(JSON, default=list)
    audio_url: Mapped[str | None] = mapped_column(String(200))
    images: Mapped[list | None] = mapped_column(JSON)
    # hub-notify --file attachments: [{"url", "name", "size", "type"}] (original name and type)
    files: Mapped[list | None] = mapped_column(JSON)
    # peer messages (kind "peer"): the other assistant, and the shared #p id of the exchange
    peer: Mapped[str | None] = mapped_column(String(100))
    peer_ref: Mapped[int | None] = mapped_column()
    user: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    # read receipts on messages to the agent: its node acked the delivery; the agent CLI took
    # it (the message showed up in its transcript)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    # hub-notify --action: in the "Needs you" bell until done (answered, replied to or opened
    # there) or past its deadline (`due`, UTC)
    action: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    due: Mapped[datetime | None] = mapped_column(DateTime)
    done_at: Mapped[datetime | None] = mapped_column(DateTime)
    # the topic it belongs to inside its host's chat (no foreign key, like reply_to); since
    # 2026-11-05 always set: a message with no topic yet is in the host's Inbox thread
    thread_id: Mapped[int | None] = mapped_column(index=True)
    # Clear + summarize: hidden from the thread view, still in the DB and in search
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)
    # hub-progress: the subagent (its description) that wrote this progress line
    worker: Mapped[str | None] = mapped_column(String(100))


class Thread(Base):
    """A topic inside a host's chat. Titles are unique per host, ignoring case."""

    __tablename__ = "threads"

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"), index=True)
    title: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    # hub-thread note (2026-10-30): the assistant's running summary (decisions, open items, next
    # step), shown to it with the thread's latest messages when it comes back to the thread
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    # hub-thread summary (2026-11-04): a short paragraph on the thread's latest ~50 messages,
    # written by the assistant, shown to the user under the status line; summary_at: when
    summary: Mapped[str] = mapped_column(Text, default="", server_default="")
    summary_at: Mapped[datetime | None] = mapped_column(DateTime)
    # silenced on every device: no push, toast or sound (messages and unread still show)
    muted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class ThreadPin(Base):
    """One of a thread's pins (2026-11-03, one pin per thread before): the thread's key facts,
    shown to the user at the top of the thread and to the assistant in every recap and after a
    compaction. Ordered by `pos`. `text` is the source the hub renders (light markdown or
    Telegram HTML); by: "user" or "assistant", who last wrote it; message_id: the message it was
    pinned from."""

    __tablename__ = "thread_pins"

    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("threads.id"), index=True)
    pos: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(80), default="", server_default="")
    text: Mapped[str] = mapped_column(Text)
    by: Mapped[str] = mapped_column(String(10))
    message_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class ChecklistItem(Base):
    """One to-do of a thread's checklist (2026-11-05): remaining work (tickets, fixes, next
    steps), kept by the assistant and the user, shown in the thread's side panel. status: open,
    done, dismissed (the user put it aside) or working (the user tapped Work on this; the
    assistant ticks it done when finished); by: "user" or "assistant", who added it;
    message_id: the message it came from; done_at: when it was ticked (None unless done);
    blocked: an open item flagged as waiting on something (the user, someone else, a missing
    prerequisite), the short reason; None when not flagged; kind: "human" (needs the user:
    asking someone, an approval, a merge, a payment, a login, a decision) or "robot" (an agent
    can do it alone)."""

    __tablename__ = "thread_checklist"

    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("threads.id"), index=True)
    text: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10), default="open")
    by: Mapped[str] = mapped_column(String(10))
    message_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    done_at: Mapped[datetime | None] = mapped_column(DateTime)
    blocked: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10), default="robot", server_default="robot")


class Delivery(Base):
    """A command queued for a node; kept until the node acks it."""

    __tablename__ = "deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    acked_at: Mapped[datetime | None] = mapped_column(DateTime)


class PushSub(Base):
    """One Web Push subscription per browser/device, with per-host notification settings."""

    __tablename__ = "push_subs"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[str] = mapped_column(String(64), unique=True)
    endpoint: Mapped[str] = mapped_column(Text)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    label: Mapped[str] = mapped_column(String(200), default="")
    tz: Mapped[str] = mapped_column(String(64), default="UTC")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Link(Base):
    """Quick-access web app shown as a tile in the sidebar; shared by all devices."""

    __tablename__ = "links"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40))
    url: Mapped[str] = mapped_column(String(500))
    icon: Mapped[str] = mapped_column(String(32), default="globe")
    position: Mapped[int] = mapped_column(default=0)


class Setting(Base):
    """Hub-wide setting, e.g. "peers" or "tts"."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)


class BrowserSession(Base):
    """An unlocked device (PIN lock). Only the SHA-256 of the cookie token is stored."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    # sliding expiry: written at most every few minutes, not on every request
    last_used: Mapped[datetime] = mapped_column(DateTime)
    # the trusted device it belongs to (revoking the device ends its sessions)
    device_id: Mapped[int | None] = mapped_column(index=True)


class PinLockout(Base):
    """Wrong PINs in a row for one client: "device:<hash>" (a trusted device) or "ip:<addr>"."""

    __tablename__ = "pin_lockouts"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    failures: Mapped[int] = mapped_column(default=0)
    until: Mapped[datetime | None] = mapped_column(DateTime)  # attempts blocked until then


class TrustedDevice(Base):
    """A browser approved once (device approval); it needs only the PIN from then on. Only the
    SHA-256 of its long-lived device cookie is stored."""

    __tablename__ = "trusted_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(100))  # "Chrome · Mac", from the user agent
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen: Mapped[datetime] = mapped_column(DateTime)


class NodeToken(Base):
    """An approved node (one per name). Only the SHA-256 of its bearer token is stored."""

    __tablename__ = "node_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen: Mapped[datetime] = mapped_column(DateTime)


class DeviceRequest(Base):
    """A new browser that entered the right PIN, or a node with a new token, waiting for
    approval (short-lived)."""

    __tablename__ = "device_requests"
    # ids are never reused: a stale Approve button must not hit a newer request
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), default="device")  # device | node
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # device cookie or token
    name: Mapped[str] = mapped_column(String(100))  # device name, or the node name
    origin: Mapped[str] = mapped_column(String(200))  # tailscale login and IP
    status: Mapped[str] = mapped_column(String(10), default="pending")  # approved | denied
    created_at: Mapped[datetime] = mapped_column(DateTime)


class HostSecret(Base):
    """A secret one assistant holds (e.g. its own API token). Shown masked, never returned whole."""

    __tablename__ = "host_secrets"
    __table_args__ = (UniqueConstraint("host_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"), index=True)
    name: Mapped[str] = mapped_column(String(64))  # env var style: GITHUB_TOKEN
    value: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class RootRequest(Base):
    """A command from a host's root helper allowlist the assistant asked to run as root, waiting
    for the user's yes in the app (with the PIN). Approved, the hub signs it for that host's
    helper; the signing key never leaves the hub."""

    __tablename__ = "root_requests"
    # ids are never reused: a stale Approve must not hit a newer request
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"), index=True)
    action: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(200))
    argv: Mapped[list] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(Text, default="")
    reply_to: Mapped[int | None] = mapped_column()
    # pending | approved | denied | expired | done | failed
    status: Mapped[str] = mapped_column(String(10), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    # {"exit", "output", "error"} from the helper
    result: Mapped[dict | None] = mapped_column(JSON)


class SecretDrop(Base):
    """A one-time secret link (hub-secret request): the user types a credential into the hub's
    /drop/<token> page and the assistant takes it once (hub-secret use). Only the token's
    SHA-256 and the value encrypted with the hub's drop key (AES-GCM) are stored."""

    __tablename__ = "secret_drops"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(64))  # env var style: GITHUB_TOKEN
    note: Mapped[str] = mapped_column(Text, default="")
    thread_id: Mapped[int | None] = mapped_column()
    # pending | filled | used | expired
    status: Mapped[str] = mapped_column(String(10), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)  # the link, while pending
    filled_at: Mapped[datetime | None] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    # field names (`--fields A,B`) for a secret with several named values; None = one value
    fields: Mapped[list | None] = mapped_column(JSON)
    # nonce + AES-GCM ciphertext (the value, or a JSON object of the fields); None once used
    # (without --keep), expired or wiped
    ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary)
