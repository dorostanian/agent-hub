"""Per-assistant settings snapshot the node pushes (PUT /api/nodes/{name}/info): account,
usage, connectors, live MCP status, host, schedules, rules and knowledge, each with its time.

The hub keeps only allowlisted account fields, and never stores rules.local.md text or the
assistant's knowledge (memory facts): those stay in memory for a few minutes, for the settings
panel that asked for them. The DB only gets the fact and proposal counts.
"""

import json
import time
from typing import Any

from fastapi import HTTPException

from .models import Host

ACCOUNT_KEYS = {
    "loggedIn",
    "authMethod",
    "apiProvider",
    "email",
    "orgName",
    "subscriptionType",
    "needs_login",
    "error",
}
OAUTH_KEYS = {
    "displayName",
    "organizationName",
    "billingType",
    "organizationRateLimitTier",
    "userRateLimitTier",
    "seatTier",
    "hasExtraUsageEnabled",
}
MAX_PART_BYTES = 128 * 1024
# the knowledge listing carries the facts' text
MAX_KNOWLEDGE_BYTES = 1024 * 1024
LOCAL_TTL = 600.0
KNOWLEDGE_MEMORY = ("facts", "sections", "proposals", "rejected")


class MemoryCache:
    """Values by key (rules.local.md text or a knowledge listing per host, a knowledge change
    per request), in memory only, dropped after `ttl` seconds."""

    def __init__(self, ttl: float = LOCAL_TTL) -> None:
        self.ttl = ttl
        self.items: dict[str, tuple[float, Any]] = {}

    def put(self, key: str, value: Any) -> None:
        if value is None:
            self.items.pop(key, None)
        else:
            self.items[key] = (time.monotonic(), value)

    def get(self, key: str) -> Any:
        item = self.items.get(key)
        if item and time.monotonic() - item[0] <= self.ttl:
            return item[1]
        self.items.pop(key, None)
        return None

    def pop(self, key: str) -> Any:
        value = self.get(key)
        self.items.pop(key, None)
        return value


def clean_part(name: str, data: dict) -> tuple[dict, Any]:
    """The section as stored, plus what is kept in memory only: rules.local.md text, or the
    knowledge facts and proposals."""
    limit = MAX_KNOWLEDGE_BYTES if name == "knowledge" else MAX_PART_BYTES
    if len(json.dumps(data)) > limit:
        raise HTTPException(413, f"info part {name} too large")
    local = None
    if name == "account":
        oauth = data.get("oauth")
        data = {k: v for k, v in data.items() if k in ACCOUNT_KEYS}
        if isinstance(oauth, dict):
            data["oauth"] = {k: v for k, v in oauth.items() if k in OAUTH_KEYS}
    elif name == "rules":
        data = dict(data)
        text = data.pop("local_text", None)
        local = text if isinstance(text, str) else None
    elif name == "knowledge":
        local = {k: data.get(k) for k in KNOWLEDGE_MEMORY}
        facts, proposals = data.get("facts"), data.get("proposals")
        data = {
            "dir": str(data.get("dir") or "")[:300],
            "count": len(facts) if isinstance(facts, list) else 0,
            "pending": len(proposals) if isinstance(proposals, list) else 0,
        }
    return data, local


def with_local(part: dict, text: str | None) -> dict:
    return {**part, "local_text": text}


def with_knowledge(part: dict, kept: dict | None) -> dict:
    """The stored counts plus the listing while it is in memory (facts null once gone)."""
    return {**part, **(kept or dict.fromkeys(KNOWLEDGE_MEMORY))}


def info_json(local: MemoryCache, h: Host, knowledge: MemoryCache | None = None) -> dict:
    info = dict(h.info or {})
    if "rules" in info:
        info["rules"] = with_local(info["rules"], local.get(h.name))
    if "knowledge" in info and knowledge is not None:
        info["knowledge"] = with_knowledge(info["knowledge"], knowledge.get(h.name))
    return info
