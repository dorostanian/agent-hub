"""Shared helper for the hub-* scripts: call the local node API (stdlib only)."""

import json
import os
import re
import sys
import urllib.error
import urllib.request

NODE_URL = os.getenv("AGENT_HUB_NODE_URL", f"http://127.0.0.1:{os.getenv('NODE_PORT', '8791')}")


def msg_id(value: str) -> int:
    """`12`, `#12`, `w12`, `#w12`, `p12` and `#p12` all mean message 12."""
    return int(value.strip().lstrip("#").lstrip("wp"))


def thread_id(value: str) -> int | None:
    """`5`, `t5` and `#t5` mean thread 5; anything else is not an id (a title)."""
    m = re.fullmatch(r"#?t?(\d+)", value.strip())
    return int(m.group(1)) if m else None


def text_arg(value: str) -> str:
    return sys.stdin.read() if value == "-" else value


def post(path: str, body: dict, timeout: float = 30) -> dict:
    return call(
        urllib.request.Request(
            NODE_URL + path, json.dumps(body).encode(), {"Content-Type": "application/json"}
        ),
        timeout,
    )


def get(path: str):
    return call(urllib.request.Request(NODE_URL + path))


def call(req: urllib.request.Request, timeout: float = 30):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        sys.exit(f"agent-hub: {e.code} {e.read().decode()[:300]}")
    except urllib.error.URLError as e:
        sys.exit(f"agent-hub: node not reachable at {NODE_URL} ({e.reason})")
