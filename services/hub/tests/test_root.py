import base64
import importlib.util
import json
import time
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import routes_root
from app.core import now
from app.models import Delivery, RootRequest
from tests.conftest import BASE, drain

HELPER = Path(__file__).resolve().parents[2] / "node" / "node" / "root_helper.py"
ARGV = ["/bin/launchctl", "kickstart", "-k", "system/com.tailscale.tailscaled"]
ASK = {"action": "restart-tailscale", "label": "Restart tailscaled", "argv": ARGV, "reason": "vpn"}


def helper():
    """The node's root helper module, loaded by path: its check() verifies the hub's tokens."""
    spec = importlib.util.spec_from_file_location("root_helper", HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def owner(app):
    with TestClient(app, base_url=BASE) as c:
        assert c.post("/api/auth/setup", json={"pin": "2580"}).json()["unlocked"]
        yield c


@pytest.fixture
def pushes(app, owner, monkeypatch):
    sent = []
    monkeypatch.setattr(app.state.pusher, "notify_all", lambda *a: sent.append(a))
    return sent


@pytest.fixture
def node(app, owner):
    return TestClient(app, base_url=BASE)  # grace mode: no token needed in tests


def deliveries(app) -> list[dict]:
    with app.state.Session() as s:
        return [d.payload for d in s.query(Delivery).order_by(Delivery.id)]


def test_ask_approve_with_pin_signs_a_token_the_helper_accepts(app, owner, node, pushes):
    q = app.state.broker.subscribe()
    r = node.post("/api/nodes/lap/root", json={**ASK, "reply_to": 7})
    assert r.status_code == 200
    rid = r.json()["id"]
    assert r.json()["status"] == "pending" and r.json()["argv"] == ARGV
    assert pushes and "lap asks to run as root" in pushes[0][0]
    events = [e for e, _ in drain(q)]
    assert "root_requests" in events
    [shown] = owner.get("/api/root/requests").json()
    assert shown["label"] == "Restart tailscaled" and shown["host"] == "lap"

    # a wrong PIN changes nothing
    r = owner.post(f"/api/root/requests/{rid}/approve", json={"pin": "0000"})
    assert r.status_code == 403
    assert owner.get("/api/root/requests").json()[0]["status"] == "pending"
    assert not deliveries(app)

    r = owner.post(f"/api/root/requests/{rid}/approve", json={"pin": "2580"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert owner.get("/api/root/requests").json() == []
    [cmd] = deliveries(app)
    assert cmd["cmd"] == "root" and cmd["state"] == "approved" and cmd["reply_to"] == 7
    data = json.loads(cmd["token"]["data"])
    assert data["host"] == "lap" and data["action"] == "restart-tailscale" and data["argv"] == ARGV
    assert data["exp"] - time.time() <= routes_root.APPROVAL_TTL + 1

    # the helper on that host accepts it, with the key from /api/root/key
    key = owner.get("/api/root/key").json()["key"]
    cfg = {
        "host": "lap",
        "hub_key": key,
        "actions": {"restart-tailscale": {"argv": ARGV}},
    }
    rh = helper()
    assert rh.check(cfg, cmd["token"], time.time())["id"] == rid
    # not on another host, not for another argv, not after it expired, not with a changed byte
    with pytest.raises(rh.Refused, match="another host"):
        rh.check({**cfg, "host": "other"}, cmd["token"], time.time())
    with pytest.raises(rh.Refused, match="argv"):
        rh.check({**cfg, "actions": {"restart-tailscale": {"argv": ["/bin/sh"]}}}, cmd["token"], 0)
    with pytest.raises(rh.Refused, match="expired"):
        rh.check(cfg, cmd["token"], time.time() + routes_root.APPROVAL_TTL + 5)
    forged = {**cmd["token"], "data": cmd["token"]["data"].replace("lap", "lap", 1) + " "}
    with pytest.raises(rh.Refused, match="signature"):
        rh.check(cfg, forged, time.time())

    # answered once only
    assert owner.post(f"/api/root/requests/{rid}/approve", json={"pin": "2580"}).status_code == 404
    assert owner.post(f"/api/root/requests/{rid}/deny").status_code == 404

    # the node reports the result
    r = node.post(f"/api/nodes/lap/root/{rid}/result", json={"exit": 0, "output": "ok"})
    assert r.json() == {"id": rid, "status": "done"}
    r = node.post(f"/api/nodes/lap/root/{rid}/result", json={"exit": 0, "output": "again"})
    assert r.status_code == 409
    with app.state.Session() as s:
        assert s.get(RootRequest, rid).result["output"] == "ok"


def test_the_key_persists_and_is_owner_only(app, tmp_path):
    pem = tmp_path / "root_signing.pem"
    assert pem.stat().st_mode & 0o777 == 0o600
    again = routes_root.load_key(tmp_path)
    assert routes_root.public_key(again) == routes_root.public_key(app.state.root_key)


def test_deny_tells_the_node(app, owner, node, pushes):
    rid = node.post("/api/nodes/lap/root", json=ASK).json()["id"]
    assert owner.post(f"/api/root/requests/{rid}/deny").json()["status"] == "denied"
    [cmd] = deliveries(app)
    assert cmd == {"cmd": "root", "id": rid, "state": "denied", "action": "restart-tailscale"}
    assert node.post(f"/api/nodes/lap/root/{rid}/result", json={"exit": 0}).status_code == 409


def test_unanswered_requests_expire(app, owner, node, pushes):
    rid = node.post("/api/nodes/lap/root", json=ASK).json()["id"]
    with app.state.Session() as s:
        s.get(RootRequest, rid).created_at = now() - routes_root.PENDING_TTL - timedelta(seconds=1)
        s.commit()
    assert owner.get("/api/root/requests").json() == []
    [cmd] = deliveries(app)
    assert cmd["state"] == "expired"
    assert owner.post(f"/api/root/requests/{rid}/approve", json={"pin": "2580"}).status_code == 404


def test_limits_and_validation(app, owner, node, pushes):
    assert node.post("/api/nodes/lap/root", json={**ASK, "argv": ["sh"]}).status_code == 422
    assert node.post("/api/nodes/lap/root", json={**ASK, "argv": []}).status_code == 422
    assert node.post("/api/nodes/lap/root", json={**ASK, "action": "a b"}).status_code == 422
    for _ in range(routes_root.PENDING_MAX):
        assert node.post("/api/nodes/lap/root", json=ASK).status_code == 200
    assert node.post("/api/nodes/lap/root", json=ASK).status_code == 429
    # another host has its own limit
    assert node.post("/api/nodes/other/root", json=ASK).status_code == 200


def test_only_an_unlocked_browser_answers(app, owner, node, pushes):
    rid = node.post("/api/nodes/lap/root", json=ASK).json()["id"]
    anon = TestClient(app, base_url=BASE)
    assert anon.post(f"/api/root/requests/{rid}/approve", json={"pin": "2580"}).status_code == 401
    assert anon.post(f"/api/root/requests/{rid}/deny").status_code == 401
    assert anon.get("/api/root/requests").status_code == 401
    # a node token never reaches the app routes
    bearer = {"Authorization": "Bearer " + "x" * 40}
    r = anon.post(f"/api/root/requests/{rid}/approve", json={"pin": "2580"}, headers=bearer)
    assert r.status_code == 401
    assert owner.get("/api/root/requests").json()[0]["status"] == "pending"


def test_token_signature_is_plain_ed25519(app):
    tok = routes_root.sign(app.state.root_key, {"v": 1})
    pub = base64.b64decode(routes_root.public_key(app.state.root_key))
    assert helper().verify(pub, tok["data"].encode(), base64.b64decode(tok["sig"]))
