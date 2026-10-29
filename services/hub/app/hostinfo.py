"""Per-assistant settings snapshot the node pushes (PUT /api/nodes/{name}/info): account,
usage, connectors, live MCP status, host, schedules and rules, each with its time.

The hub keeps only allowlisted account fields, and never stores rules.local.md text: that
stays in memory for a few minutes, for the settings panel that asked for it.
"""

import json
import time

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
LOCAL_TTL = 600.0


class LocalRules:
    """rules.local.md text per host, in memory only, dropped after LOCAL_TTL seconds."""

    def __init__(self, ttl: float = LOCAL_TTL) -> None:
        self.ttl = ttl
        self.items: dict[str, tuple[float, str]] = {}

    def put(self, host: str, text: str | None) -> None:
        if text is None:
            self.items.pop(host, None)
        else:
            self.items[host] = (time.monotonic(), text)

    def get(self, host: str) -> str | None:
        item = self.items.get(host)
        if item and time.monotonic() - item[0] <= self.ttl:
            return item[1]
        self.items.pop(host, None)
        return None


def clean_part(name: str, data: dict) -> tuple[dict, str | None]:
    """The section as stored, plus rules.local.md text (kept in memory only)."""
    if len(json.dumps(data)) > MAX_PART_BYTES:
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
    return data, local


def with_local(part: dict, text: str | None) -> dict:
    return {**part, "local_text": text}


def info_json(local: LocalRules, h: Host) -> dict:
    info = dict(h.info or {})
    if "rules" in info:
        info["rules"] = with_local(info["rules"], local.get(h.name))
    return info
