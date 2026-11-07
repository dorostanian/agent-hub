import asyncio
import base64
import getpass
import hashlib
import json
import os
import shutil
import tempfile
import threading
import time

import httpx
import pytest

from node import root_helper as rh
from node.config import Config
from node.main import Node, RootIn

# RFC 8032, 7.1, test 1
SECRET = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
PUBLIC = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
SIG = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e3970"
    "1cf9b46bd25bf5f0595bbe24655141438e7a100b"
)


def compress(pt) -> bytes:
    zi = pow(pt[2], rh.P - 2, rh.P)
    x, y = pt[0] * zi % rh.P, pt[1] * zi % rh.P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def sign(secret: bytes, msg: bytes) -> bytes:
    """RFC 8032 signing, for the tests only (the hub signs with its own library)."""
    h = hashlib.sha512(secret).digest()
    a = int.from_bytes(h[:32], "little")
    a = (a & ((1 << 254) - 8)) | (1 << 254)
    pub = compress(rh._mul(a, rh.G))
    r = int.from_bytes(hashlib.sha512(h[32:] + msg).digest(), "little") % rh.L
    big_r = compress(rh._mul(r, rh.G))
    k = int.from_bytes(hashlib.sha512(big_r + pub + msg).digest(), "little") % rh.L
    return big_r + ((r + k * a) % rh.L).to_bytes(32, "little")


def token(payload: dict, secret: bytes = SECRET) -> dict:
    data = json.dumps(payload, separators=(",", ":"))
    return {"data": data, "sig": base64.b64encode(sign(secret, data.encode())).decode()}


def approval(**kw) -> dict:
    p = {
        "v": 1,
        "id": 5,
        "host": "lap",
        "action": "hello",
        "argv": ["/bin/echo", "hi"],
        "nonce": os.urandom(16).hex(),
        "exp": int(time.time()) + 300,
    }
    return token({**p, **kw})


@pytest.fixture
def helper(tmp_path):
    cfg = {
        "host": "lap",
        "user": getpass.getuser(),
        "hub_key": base64.b64encode(PUBLIC).decode(),
        "actions": {"hello": {"label": "Say hi", "argv": ["/bin/echo", "hi"]}},
    }
    (tmp_path / "config.json").write_text(json.dumps(cfg))
    return rh.Helper(str(tmp_path))


def test_ed25519_rfc_vector():
    assert sign(SECRET, b"") == SIG
    assert rh.verify(PUBLIC, b"", SIG)
    assert not rh.verify(PUBLIC, b"x", SIG)
    bad = bytearray(SIG)
    bad[5] ^= 1
    assert not rh.verify(PUBLIC, b"", bytes(bad))
    # s >= L is refused (no malleable second form)
    s = int.from_bytes(SIG[32:], "little") + rh.L
    assert s < 2**256 and not rh.verify(PUBLIC, b"", SIG[:32] + s.to_bytes(32, "little"))
    assert not rh.verify(PUBLIC[:31], b"", SIG)


def test_runs_an_approved_action_once(helper):
    tok = approval()
    assert helper.answer({"op": "run", "token": tok}) == {"ok": True, "exit": 0, "output": "hi\n"}
    again = helper.answer({"op": "run", "token": tok})
    assert again == {"ok": False, "error": "approval already used"}


@pytest.mark.parametrize(
    "tok,why",
    [
        (lambda: approval(host="other"), "another host"),
        (lambda: approval(action="rm"), "not in the allowlist"),
        (lambda: approval(argv=["/bin/echo", "hi", "; rm"]), "argv differs"),
        (lambda: approval(exp=int(time.time()) - 1), "expired"),
        (lambda: approval(exp=int(time.time()) + 3600), "expired"),
        (lambda: approval(nonce="short"), "malformed"),
        (lambda: token({"v": 1, "host": "lap"}, secret=b"\x01" * 32), "bad signature"),
        (lambda: {**approval(), "sig": "!!"}, "malformed"),
        (lambda: {"data": "{}"}, "malformed"),
    ],
)
def test_refuses(helper, tok, why):
    out = helper.answer({"op": "run", "token": tok()})
    assert out["ok"] is False and why in out["error"]


def test_list_and_bad_allowlist(helper, tmp_path):
    out = helper.answer({"op": "list"})
    assert out["actions"] == [{"name": "hello", "label": "Say hi", "argv": ["/bin/echo", "hi"]}]
    cfg = json.loads((tmp_path / "config.json").read_text())
    cfg["actions"]["x"] = {"argv": ["echo"]}  # a relative path never runs
    (tmp_path / "config.json").write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match="absolute"):
        helper.answer({"op": "list"})


def test_serves_on_a_socket_only_the_user_opens():
    folder = tempfile.mkdtemp(prefix="rh", dir="/tmp")  # short: Unix socket paths are limited
    try:
        sock = os.path.join(folder, "s")
        cfg = {
            "host": "lap",
            "user": getpass.getuser(),
            "hub_key": base64.b64encode(PUBLIC).decode(),
            "actions": {"hello": {"argv": ["/bin/echo", "hi"]}},
        }
        with open(os.path.join(folder, "config.json"), "w") as f:
            json.dump(cfg, f)
        threading.Thread(target=rh.serve, args=(folder, sock), daemon=True).start()
        for _ in range(100):
            if os.path.exists(sock):
                break
            time.sleep(0.02)
        assert os.stat(sock).st_mode & 0o777 == 0o600
        assert rh.call({"op": "list"}, sock)["actions"][0]["name"] == "hello"
        assert rh.call({"op": "run", "token": approval()}, sock)["output"] == "hi\n"
        assert rh.call({"op": "nope"}, sock) == {"ok": False, "error": "unknown op"}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def node_with(tmp_path, handler) -> Node:
    cfg = Config(
        name="lap",
        hub_url="http://hub",
        commands_file=tmp_path / "commands.json",
        inbox_log=tmp_path / "inbox.log",
        photo_dir=tmp_path / "photos",
        root_socket=tmp_path / "root.sock",
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/lap"
    )
    return Node(cfg, client)


def test_node_asks_with_the_helpers_argv_and_reports_the_run(tmp_path, monkeypatch):
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.url.path, json.loads(req.content or b"null")))
        return httpx.Response(200, json={"id": 9, "status": "pending"})

    calls = []

    def fake_call(request, path):
        calls.append(request)
        if request["op"] == "list":
            return {"ok": True, "actions": [{"name": "hello", "label": "Say hi", "argv": ["/a"]}]}
        return {"ok": True, "exit": 0, "output": "line one\nline two\n"}

    monkeypatch.setattr(rh, "call", fake_call)
    node = node_with(tmp_path, handler)
    (tmp_path / "root.sock").touch()

    async def go():
        assert (await node.root_ask(RootIn(action="hello", reason="why", reply_to=3)))["id"] == 9
        with pytest.raises(Exception, match="not in the allowlist"):
            await node.root_ask(RootIn(action="rm"))
        tok = {"data": "{}", "sig": "x"}
        p = {"cmd": "root", "id": 9, "state": "approved", "action": "hello", "token": tok}
        await node.handle({**p, "reply_to": 3})
        await node.handle({**p, "reply_to": 3})  # resent after a reconnect: once only
        await asyncio.gather(*node.tasks)
        await node.handle({"cmd": "root", "id": 10, "state": "denied", "action": "hello"})
        await asyncio.gather(*node.tasks)

    asyncio.run(go())
    assert seen[0] == (
        "/api/nodes/lap/root",
        {"action": "hello", "label": "Say hi", "argv": ["/a"], "reason": "why", "reply_to": 3},
    )
    assert (
        "/api/nodes/lap/root/9/result",
        {"exit": 0, "output": "line one\nline two\n", "error": None},
    ) in seen
    assert [c["op"] for c in calls] == ["list", "list", "run"]
    lines = [ln.split("\t", 1)[1] for ln in (tmp_path / "inbox.log").read_text().splitlines()]
    out = tmp_path / "long" / "r9-output.txt"
    assert lines == [
        f"[root r9 hello] [re #w3] exit 0: line one ↵ line two (full: {out})",
        "[root r10 hello] denied by the user",
    ]
    assert out.read_text() == "line one\nline two\n"


def test_node_without_a_helper(tmp_path):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    with pytest.raises(Exception, match="no root helper"):
        asyncio.run(node.root_call({"op": "list"}))
