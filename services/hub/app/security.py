"""Request guard: Host allowlist (DNS rebinding), same-origin writes (CSRF), login allowlist.

HUB_ALLOWED_HOSTS: comma separated host names, `*.domain` for a suffix (default below).
HUB_ALLOWED_LOGINS: comma separated Tailscale logins. When set, a request that came through
tailscale serve (it adds X-Forwarded-For) must carry one of them in Tailscale-User-Login.
Direct local requests (the hub laptop's own node) carry neither header and stay allowed.
Node enroll and the first PIN setup also need from_tailnet: never a Funnel request.
"""

import logging
import os

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse

log = logging.getLogger("agent-hub.security")
DEFAULT_HOSTS = "localhost,127.0.0.1,*.ts.net"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def split(value: str) -> list[str]:
    return [v.strip().lower() for v in value.split(",") if v.strip()]


def host_ok(host: str, allowed: list[str]) -> bool:
    name = host.rsplit(":", 1)[0].lower() if host.count(":") == 1 else host.lower()
    return any(
        a == "*" or name == a or (a.startswith("*.") and name.endswith(a[1:])) for a in allowed
    )


def from_tailnet(headers: Headers) -> bool:
    """A tailnet user through tailscale serve (Tailscale-User-Login) or a direct local request
    (no X-Forwarded-For). Funnel requests come from the internet: serve marks them with
    Tailscale-Funnel-Request and never sends a login for them."""
    if "tailscale-funnel-request" in headers:
        return False
    return bool(headers.get("tailscale-user-login")) or "x-forwarded-for" not in headers


def check(method: str, headers: Headers, hosts: list[str], logins: list[str]) -> str | None:
    """Return why the request is refused, or None."""
    if not host_ok(headers.get("host", ""), hosts):
        return "host not allowed"
    if logins:
        login = (headers.get("tailscale-user-login") or "").lower()
        proxied = "x-forwarded-for" in headers or login
        if proxied and login not in logins:
            return "tailnet user not allowed"
    if method not in SAFE_METHODS:
        site = headers.get("sec-fetch-site")
        if site is not None:
            if site not in ("same-origin", "none"):
                return "cross-site request"
        elif (origin := headers.get("origin")) is not None:
            if origin.split("://", 1)[-1].lower() != headers.get("host", "").lower():
                return "cross-origin request"
    return None


class Guard:
    """Pure ASGI middleware, so SSE disconnect detection keeps working."""

    def __init__(self, app, hosts: str | None = None, logins: str | None = None):
        self.app = app
        self.hosts = split(hosts if hosts is not None else os.getenv("HUB_ALLOWED_HOSTS", ""))
        self.hosts = self.hosts or split(DEFAULT_HOSTS)
        self.logins = split(logins if logins is not None else os.getenv("HUB_ALLOWED_LOGINS", ""))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        reason = check(scope["method"], headers, self.hosts, self.logins)
        if reason:
            log.warning("refused %s %s: %s", scope["method"], scope["path"], reason)
            return await PlainTextResponse(reason, 403)(scope, receive, send)

        async def send_secure(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h.setdefault("X-Content-Type-Options", "nosniff")
                h.setdefault("X-Frame-Options", "DENY")
            await send(message)

        await self.app(scope, receive, send_secure)
