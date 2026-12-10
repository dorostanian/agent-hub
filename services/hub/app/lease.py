"""Single-writer lease for hub failover (off unless HUB_FAILOVER=on).

The lease is one JSON object `lease.json` in R2: {holder, epoch, expires_at}. The hub renews it
every RENEW s with a TTL of TTL s using conditional writes (If-Match etag / If-None-Match *), so
exactly one host holds it. Without the lease the hub is read-only: LeaseGuard answers 503
{"moved": true} on writes and on the node stream, so nodes reconnect to the stable name.
"""

import asyncio
import json
import logging
import os
import socket
import time
from dataclasses import dataclass

from starlette.responses import JSONResponse

log = logging.getLogger("hub.lease")

TTL = 60
RENEW = 15
KEY = "lease.json"


def enabled() -> bool:
    return os.getenv("HUB_FAILOVER", "off").lower() in ("1", "true", "yes", "on")


class Conflict(Exception):
    """A conditional write lost: someone else changed the lease first."""


@dataclass
class Lease:
    holder: str
    epoch: int
    expires_at: float

    def expired(self, now: float) -> bool:
        return now >= self.expires_at


class MemoryStore:
    """In-process store with the same conditional-write rules as R2 (tests)."""

    def __init__(self):
        self.body: bytes | None = None
        self.etag = 0

    def get(self) -> tuple[bytes | None, str | None]:
        return self.body, (str(self.etag) if self.body is not None else None)

    def put(self, body: bytes, if_match: str | None) -> None:
        current = str(self.etag) if self.body is not None else None
        if current != if_match:
            raise Conflict
        self.body, self.etag = body, self.etag + 1


class S3Store:
    """R2 through boto3 (`uv sync --extra failover`). Creds from the R2_* env values."""

    def __init__(self, key: str = KEY):
        import boto3  # only needed with HUB_FAILOVER=on

        self.s3 = boto3.client(
            "s3",
            endpoint_url=os.environ["R2_ACCOUNT_ID"],
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
            region_name="auto",
        )
        self.bucket, self.key = os.environ["R2_BUCKET"], key

    def get(self) -> tuple[bytes | None, str | None]:
        try:
            r = self.s3.get_object(Bucket=self.bucket, Key=self.key)
        except self.s3.exceptions.NoSuchKey:
            return None, None
        return r["Body"].read(), r["ETag"]

    def put(self, body: bytes, if_match: str | None) -> None:
        cond = {"IfMatch": if_match} if if_match else {"IfNoneMatch": "*"}
        try:
            self.s3.put_object(Bucket=self.bucket, Key=self.key, Body=body, **cond)
        except self.s3.exceptions.ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in ("PreconditionFailed", "ConditionalRequestConflict", "412"):
                raise Conflict from e
            raise


def read(store) -> tuple[Lease | None, str | None]:
    body, etag = store.get()
    if body is None:
        return None, None
    d = json.loads(body)
    return Lease(d["holder"], int(d["epoch"]), float(d["expires_at"])), etag


def _write(store, lease: Lease, etag: str | None) -> Lease:
    store.put(json.dumps(lease.__dict__).encode(), etag)
    return lease


def acquire(store, holder: str, now: float | None = None, force: bool = False) -> Lease | None:
    """Take or renew the lease. None when another holder's lease is still valid (or a race lost)."""
    now = time.time() if now is None else now
    cur, etag = read(store)
    try:
        if cur is None:
            return _write(store, Lease(holder, 1, now + TTL), None)
        if cur.holder == holder and not cur.expired(now):
            return _write(store, Lease(holder, cur.epoch, now + TTL), etag)
        if cur.expired(now) or force:
            return _write(store, Lease(holder, cur.epoch + 1, now + TTL), etag)
    except Conflict:
        return None
    return None


def release(store, holder: str) -> bool:
    """Expire our own lease now (stepdown). False if we do not hold it."""
    cur, etag = read(store)
    if cur is None or cur.holder != holder:
        return False
    try:
        _write(store, Lease(holder, cur.epoch, 0), etag)
    except Conflict:
        return False
    return True


class LeaseState:
    """What the guard checks: do we hold an unexpired lease right now."""

    def __init__(self, store, holder: str):
        self.store, self.holder = store, holder
        self.lease: Lease | None = None

    @property
    def held(self) -> bool:
        return self.lease is not None and not self.lease.expired(time.time())

    def tick(self) -> None:
        try:
            got = acquire(self.store, self.holder)
        except Exception:
            log.exception("lease renew failed")
            return  # keep the old lease until it expires on its own
        if got is None and self.lease is not None:
            log.warning("lease lost: hub is read-only")
        self.lease = got


def holder_name() -> str:
    return os.getenv("HUB_FAILOVER_NAME") or socket.gethostname().split(".")[0]


async def run(state: LeaseState) -> None:
    while True:
        await asyncio.to_thread(state.tick)
        await asyncio.sleep(RENEW)


READ_METHODS = {"GET", "HEAD", "OPTIONS"}


class LeaseGuard:
    """ASGI middleware: without the lease, refuse writes and the node stream."""

    def __init__(self, app, state: LeaseState):
        self.app, self.state = app, state

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not self.state.held:
            path, method = scope["path"], scope["method"]
            node_stream = path.startswith("/api/nodes/") and path.endswith("/stream")
            if method not in READ_METHODS or node_stream:
                await JSONResponse({"moved": True}, 503)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def main(argv: list[str] | None = None) -> int:
    """CLI for the failover scripts: show | take [--force] | release. Prints JSON, no secrets."""
    import sys

    args = sys.argv[1:] if argv is None else argv
    store, me = S3Store(), holder_name()
    cmd = args[0] if args else "show"
    if cmd == "show":
        cur, _ = read(store)
        print(json.dumps(cur.__dict__ if cur else None))
        return 0
    if cmd == "take":
        got = acquire(store, me, force="--force" in args)
        print(json.dumps(got.__dict__ if got else None))
        return 0 if got else 1
    if cmd == "release":
        return 0 if release(store, me) else 1
    print("usage: python -m app.lease show|take [--force]|release", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
