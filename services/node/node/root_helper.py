"""Root helper: a small daemon that runs as root on a host and runs only the exact commands in
its allowlist, each one only with an approval signed by the hub after the user confirmed it in
the app (with the PIN). No root password is stored or sent anywhere.

Installed by deploy/root-helper/install.sh into a root-owned directory (it never runs from the
repo, which the assistant can edit) and started by launchd or systemd. Standard library only,
Python 3.9 or newer (the system python3 on macOS).

  config.json  {"host": "<node name>", "user": "<login of the node>", "hub_key": "<base64
               Ed25519 public key of the hub>", "actions": {"<name>": {"label": "...",
               "argv": ["/abs/path", "arg", ...], "timeout": 120}}}
  used.json    approvals already used (nonce -> expiry), so none runs twice

Protocol: one JSON line in, one JSON line out, on a Unix socket only the node's user can open.
  {"op": "list"}   -> {"ok": true, "host", "actions": [{"name", "label", "argv"}]}
  {"op": "run", "token": {"data", "sig"}}
                                      -> {"ok": true, "exit", "output"} or {"ok": false, "error"}

A token's `data` is the JSON the hub signed: {"v": 1, "id", "host", "action", "argv", "nonce",
"exp"}. It runs only when the signature is the hub's, host is this one, action is in the
allowlist with exactly that argv, it has not expired (and expires within MAX_TTL) and its nonce
was never used. The command gets no shell, a fixed PATH, cwd /, no stdin.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import pwd
import socket
import socketserver
import subprocess
import sys
import time

DIR = os.environ.get("ROOT_HELPER_DIR", "/usr/local/lib/agent-hub-root")
SOCKET = os.environ.get("ROOT_HELPER_SOCKET", "/var/run/agent-hub-root.sock")
# an approval is good for this long at most (the hub gives 5 minutes)
MAX_TTL = 900
OUTPUT_MAX = 8000
TIMEOUT_DEFAULT = 120
TIMEOUT_MAX = 1800
REQUEST_MAX = 65536
HOME = "/var/root" if sys.platform == "darwin" else "/root"
ENV = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C", "HOME": HOME}

# Ed25519 signature check (RFC 8032, section 6; verification only, so no secret is handled)
P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)


def _add(a, b):
    x = (a[1] - a[0]) * (b[1] - b[0]) % P
    y = (a[1] + a[0]) * (b[1] + b[0]) % P
    c = 2 * a[3] * b[3] * D % P
    z = 2 * a[2] * b[2] % P
    e, f, g, h = y - x, z - c, z + c, y + x
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _mul(s, pt):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        s >>= 1
    return q


def _equal(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def _x(y, sign):
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P:
        x = x * SQRT_M1 % P
    if (x * x - x2) % P:
        return None
    return P - x if (x & 1) != sign else x


def _point(raw: bytes):
    if len(raw) != 32:
        return None
    y = int.from_bytes(raw, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


_GY = 4 * pow(5, P - 2, P) % P
_GX = _x(_GY, 0)
G = (_GX, _GY, 1, _GX * _GY % P)


def verify(public: bytes, message: bytes, sig: bytes) -> bool:
    if len(public) != 32 or len(sig) != 64:
        return False
    a, r = _point(public), _point(sig[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(sig[32:], "little")
    if s >= L:
        return False
    h = int.from_bytes(hashlib.sha512(sig[:32] + public + message).digest(), "little") % L
    return _equal(_mul(s, G), _add(r, _mul(h, a)))


# the allowlist and the approvals


class Refused(Exception):
    pass


def load_config(path: str) -> dict:
    with open(path) as f:
        cfg = json.load(f)
    actions = cfg.get("actions") or {}
    for name, a in actions.items():
        argv = a.get("argv")
        ok = isinstance(argv, list) and argv and all(isinstance(x, str) for x in argv)
        if not ok or not argv[0].startswith("/"):
            raise ValueError(f"action {name}: argv must be a list starting with an absolute path")
    cfg["actions"] = actions
    return cfg


def listing(cfg: dict) -> dict:
    actions = [
        {"name": n, "label": a.get("label") or n, "argv": a["argv"]}
        for n, a in sorted(cfg["actions"].items())
    ]
    return {"ok": True, "host": cfg.get("host"), "actions": actions}


def load_used(path: str, now: float) -> dict:
    try:
        with open(path) as f:
            used = json.load(f)
    except (OSError, ValueError):
        used = {}
    return {k: v for k, v in used.items() if isinstance(v, (int, float)) and v > now}


def save_used(path: str, used: dict) -> None:
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(used, f)
    os.replace(tmp, path)


def check(cfg: dict, token: dict, now: float) -> dict:
    """The approved request in `token`, or Refused with the reason."""
    try:
        data = token["data"]
        sig = base64.b64decode(token["sig"], validate=True)
        key = base64.b64decode(cfg["hub_key"], validate=True)
    except (KeyError, TypeError, ValueError) as e:
        raise Refused("malformed token") from e
    if not isinstance(data, str) or not verify(key, data.encode(), sig):
        raise Refused("bad signature")
    req = json.loads(data)
    if not isinstance(req, dict) or req.get("v") != 1 or req.get("host") != cfg.get("host"):
        raise Refused("approval is for another host")
    action = cfg["actions"].get(req.get("action"))
    if action is None:
        raise Refused(f"action {req.get('action')!r} is not in the allowlist")
    if req.get("argv") != action["argv"]:
        raise Refused("argv differs from the allowlist")
    exp = req.get("exp")
    if not isinstance(exp, int) or exp <= now or exp > now + MAX_TTL:
        raise Refused("approval expired")
    if not isinstance(req.get("nonce"), str) or len(req["nonce"]) < 16:
        raise Refused("malformed token")
    return req


def run(argv: list, timeout: int) -> dict:
    try:
        p = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd="/",
            env=ENV,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode(errors="replace")
        return {"ok": True, "exit": -1, "output": out[-OUTPUT_MAX:] + f"\n(timed out {timeout}s)"}
    except OSError as e:
        return {"ok": False, "error": f"could not start: {e}"}
    out = p.stdout.decode(errors="replace")
    return {"ok": True, "exit": p.returncode, "output": out[-OUTPUT_MAX:]}


class Helper:
    def __init__(self, directory: str = DIR):
        self.config = os.path.join(directory, "config.json")
        self.used = os.path.join(directory, "used.json")

    def answer(self, req: dict, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        cfg = load_config(self.config)  # read each time: an edited allowlist applies at once
        op = req.get("op")
        if op == "list":
            return listing(cfg)
        if op != "run":
            return {"ok": False, "error": "unknown op"}
        try:
            approved = check(cfg, req.get("token") or {}, now)
            used = load_used(self.used, now)
            if approved["nonce"] in used:
                raise Refused("approval already used")
            used[approved["nonce"]] = approved["exp"]
            save_used(self.used, used)  # before running: a crash never lets it run twice
        except Refused as e:
            log(f"refused: {e}")
            return {"ok": False, "error": str(e)}
        action = cfg["actions"][approved["action"]]
        timeout = min(int(action.get("timeout") or TIMEOUT_DEFAULT), TIMEOUT_MAX)
        log(f"run r{approved['id']} {approved['action']}: {action['argv']}")
        out = run(action["argv"], timeout)
        log(f"r{approved['id']} {approved['action']}: exit {out.get('exit', out.get('error'))}")
        return out


def log(text: str) -> None:
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    print(f"{stamp} {text}", flush=True)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline(REQUEST_MAX)
        try:
            out = self.server.helper.answer(json.loads(line))
        except Exception as e:  # noqa: BLE001
            out = {"ok": False, "error": f"helper error: {type(e).__name__}: {e}"}
        self.wfile.write(json.dumps(out).encode() + b"\n")


def serve(directory: str = DIR, path: str = SOCKET) -> None:
    """Listen on `path`, owned by the config's user with mode 0600 (root can always connect)."""
    helper = Helper(directory)
    cfg = load_config(helper.config)
    uid = pwd.getpwnam(cfg["user"]).pw_uid
    if os.path.exists(path):
        os.unlink(path)
    old = os.umask(0o177)
    server = socketserver.UnixStreamServer(path, Handler)
    os.umask(old)
    os.chown(path, uid, -1)
    os.chmod(path, 0o600)
    server.helper = helper
    log(f"root helper for {cfg.get('host')} on {path}, {len(cfg['actions'])} action(s)")
    server.serve_forever()


def call(request: dict, path: str = SOCKET, timeout: float = TIMEOUT_MAX + 30) -> dict:
    """Client side (the node): one request, one answer."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(path)
        s.sendall(json.dumps(request).encode() + b"\n")
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf)


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit("the root helper runs as root (installed by deploy/root-helper/install.sh)")
    serve()
