"""Hub-wide peer policy: which assistant may message which.

Setting "peers" = {"trusted": [host, ...], "allow": {"<from>><to>": bool}}. An explicit pair wins;
otherwise a pair is allowed when either side is trusted. No row: every pair is allowed (the
behaviour before the policy existed). The first save starts from DEFAULT_PEERS.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import now
from .models import Delivery, Host, Message, Setting

# chosen by the user: personal is trusted; the two work hosts never talk to each other directly;
# any other (new) host can only message personal
DEFAULT_PEERS = {"trusted": ["personal"], "allow": {"mondrio>bmw": False, "bmw>mondrio": False}}


def get_policy(s: Session) -> dict | None:
    row = s.get(Setting, "peers")
    return row.value if row else None


def allowed(policy: dict | None, sender: str, target: str) -> bool:
    if policy is None:
        return True
    explicit = (policy.get("allow") or {}).get(f"{sender}>{target}")
    if explicit is not None:
        return bool(explicit)
    trusted = policy.get("trusted") or []
    return sender in trusted or target in trusted


def blocked_detail(sender: str, target: str) -> str:
    return (
        f"peer messages from {sender} to {target} are blocked by hub policy; "
        "do not retry or relay, ask the user"
    )


def drop_blocked(s: Session, policy: dict | None) -> int:
    """Ack (drop) peer messages still queued for a node whose pair is now blocked."""
    dropped = 0
    for d in s.scalars(select(Delivery).where(Delivery.acked_at.is_(None))):
        p = d.payload or {}
        if p.get("cmd") != "deliver" or p.get("kind") != "peer":
            continue
        m = s.get(Message, p.get("id"))
        target = s.get(Host, d.host_id)
        if m and m.peer and target and not allowed(policy, m.peer, target.name):
            d.acked_at = now()
            dropped += 1
    s.commit()
    return dropped


def policy_json(s: Session) -> dict:
    policy = get_policy(s)
    names = list(s.scalars(select(Host.name).order_by(Host.name)))
    return {
        "saved": policy is not None,
        "trusted": (policy or {}).get("trusted", []),
        "allow": (policy or {}).get("allow", {}),
        "hosts": names,
    }
