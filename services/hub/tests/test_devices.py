import sqlite3
from datetime import timedelta

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, device_approve
from app.core import now
from app.main import ROOT
from app.models import DeviceRequest, TrustedDevice
from tests.conftest import BASE, drain

PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/130.0 Safari/537.36"


@pytest.fixture
def owner(app):
    """The device that set the PIN: trusted, unlocked."""
    with TestClient(app, base_url=BASE, headers={"User-Agent": MAC}) as c:
        assert c.post("/api/auth/setup", json={"pin": "2580"}).json()["unlocked"]
        yield c


@pytest.fixture
def pushes(app, owner, monkeypatch):
    sent = []
    monkeypatch.setattr(app.state.pusher, "notify_all", lambda *a: sent.append(a))
    return sent


def new_device(app, ua=PHONE) -> TestClient:
    return TestClient(app, base_url=BASE, headers={"User-Agent": ua})


def test_setup_trusts_the_device_and_lock_unlock_needs_only_the_pin(app, owner):
    cookies = owner.cookies
    assert cookies.get(auth.DEVICE_COOKIE) and cookies.get(auth.COOKIE)
    [dev] = owner.get("/api/auth/devices").json()
    assert dev["name"] == "Chrome · Mac" and dev["current"]
    owner.post("/api/auth/lock")
    assert owner.get("/api/hosts").status_code == 401
    r = owner.post("/api/auth/unlock", json={"pin": "2580"})
    assert r.json()["unlocked"] and r.json()["approval"] is None
    device = [c for c in r.headers.get_list("set-cookie") if c.startswith("hub_device=")]
    assert "Max-Age=31536000" in device[0] and "HttpOnly" in device[0]
    with app.state.Session() as s:
        stored = s.scalar(select(TrustedDevice.token_hash))
    assert stored == auth.token_hash(owner.cookies[auth.DEVICE_COOKIE])


def test_new_device_waits_for_approval_and_gets_no_data(app, owner, pushes):
    q = app.state.broker.subscribe()
    phone = new_device(app)
    r = phone.post("/api/auth/unlock", json={"pin": "2580"})
    body = r.json()
    assert r.status_code == 200 and not body["unlocked"]
    assert body["approval"]["state"] == "pending"
    rid = body["approval"]["id"]
    assert phone.cookies.get(auth.DEVICE_COOKIE) and not phone.cookies.get(auth.COOKIE)
    for path in ("/api/hosts", "/api/auth/requests", "/api/auth/devices", "/api/events"):
        assert phone.get(path).status_code == 401, path
    assert phone.post(f"/api/auth/requests/{rid}/approve").status_code == 401  # not itself
    # trusted devices see it live, and as a push
    [(event, data)] = drain(q)
    assert event == "device_requests" and data["requests"][0]["name"] == "Safari · iPhone"
    assert pushes and "Safari · iPhone" in pushes[0][1]
    [req] = owner.get("/api/auth/requests").json()
    assert req["id"] == rid and req["status"] == "pending" and req["origin"] == "testclient"
    # a second PIN entry reuses the request
    assert phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["id"] == rid
    assert phone.get("/api/auth/status").json()["approval"]["state"] == "pending"
    # approve: the next status check signs it in, once
    assert owner.post(f"/api/auth/requests/{rid}/approve").json()["status"] == "approved"
    r = phone.get("/api/auth/status")
    assert r.json()["unlocked"] and phone.cookies.get(auth.COOKIE)
    assert phone.get("/api/hosts").status_code == 200
    assert owner.get("/api/auth/requests").json() == []
    names = {d["name"] for d in owner.get("/api/auth/devices").json()}
    assert names == {"Chrome · Mac", "Safari · iPhone"}
    # from now on the PIN alone
    phone.post("/api/auth/lock")
    assert phone.get("/api/auth/status").json() == {
        "pin_set": True,
        "unlocked": False,
        "retry_after": 0,
        "approval": None,
    }
    assert phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["unlocked"]


def test_denied_device_stays_out_until_the_request_expires(app, owner, pushes):
    phone = new_device(app)
    rid = phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["id"]
    assert owner.post(f"/api/auth/requests/{rid}/deny").json()["status"] == "denied"
    assert owner.post(f"/api/auth/requests/{rid}/approve").status_code == 404
    assert phone.get("/api/auth/status").json()["approval"]["state"] == "denied"
    r = phone.post("/api/auth/unlock", json={"pin": "2580"})
    assert r.json()["approval"]["state"] == "denied" and not phone.cookies.get(auth.COOKIE)
    assert len(pushes) == 1
    with app.state.Session() as s:
        s.scalar(select(DeviceRequest)).created_at = now() - auth.REQUEST_TTL["device"]
        s.commit()
    assert phone.get("/api/auth/status").json()["approval"] is None
    assert phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["state"] == (
        "pending"
    )


def test_wrong_pin_from_new_device_counts_and_opens_no_request(app, owner, pushes):
    phone = new_device(app)
    r = phone.post("/api/auth/unlock", json={"pin": "0000"})
    assert r.status_code == 403 and r.json()["detail"]["tries_left"] == 4
    assert owner.get("/api/auth/requests").json() == [] and not pushes


def test_at_most_three_waiting_devices(app, owner, pushes):
    for _ in range(auth.MAX_PENDING):
        assert new_device(app).post("/api/auth/unlock", json={"pin": "2580"}).status_code == 200
    r = new_device(app).post("/api/auth/unlock", json={"pin": "2580"})
    assert r.status_code == 429 and r.json()["detail"]["error"] == "too many devices waiting"
    assert len(owner.get("/api/auth/requests").json()) == auth.MAX_PENDING


def test_revoke_ends_sessions_and_needs_approval_again(app, owner, pushes):
    phone = new_device(app)
    rid = phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["id"]
    owner.post(f"/api/auth/requests/{rid}/approve")
    phone.get("/api/auth/status")
    # sign out all keeps devices trusted
    owner.post("/api/auth/signout-all")
    for c in (owner, phone):
        assert c.post("/api/auth/unlock", json={"pin": "2580"}).json()["unlocked"]
    [mac, iphone] = sorted(owner.get("/api/auth/devices").json(), key=lambda d: d["name"])
    assert mac["current"] and not iphone["current"]
    assert owner.delete(f"/api/auth/devices/{iphone['id']}").json()["signed_out"] == 1
    assert phone.get("/api/hosts").status_code == 401
    assert owner.get("/api/hosts").status_code == 200
    assert phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["state"] == (
        "pending"
    )
    assert owner.delete(f"/api/auth/devices/{iphone['id']}").status_code == 404
    # revoking this device locks it too
    r = owner.delete(f"/api/auth/devices/{mac['id']}")
    assert any(c.startswith("hub_session=; Max-Age=0") for c in r.headers.get_list("set-cookie"))
    assert owner.get("/api/hosts").status_code == 401


def test_old_session_device_gets_its_device_cookie(app, owner):
    """Migration 0012 makes the session token hash the device hash."""
    old = new_device(app)
    with app.state.Session() as s:
        token = auth.create_session(s)
        s.add(
            TrustedDevice(
                token_hash=auth.token_hash(token), name="x", created_at=now(), last_seen=now()
            )
        )
        s.commit()
    old.cookies.set(auth.COOKIE, token)
    r = old.get("/api/hosts")
    assert r.status_code == 200 and old.cookies.get(auth.DEVICE_COOKIE) == token
    assert "hub_device" not in str(old.get("/api/hosts").headers.get_list("set-cookie"))
    old.post("/api/auth/lock")
    assert old.post("/api/auth/unlock", json={"pin": "2580"}).json()["unlocked"]
    assert "Safari · iPhone" in {d["name"] for d in owner.get("/api/auth/devices").json()}


def test_migration_trusts_signed_in_devices(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0011")
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO sessions (token_hash, created_at, last_used)"
            " VALUES ('abc', '2026-10-29 10:00:00', '2026-10-29 11:00:00')"
        )
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        [(did, th, seen)] = c.execute("SELECT id, token_hash, last_seen FROM trusted_devices")
        assert th == "abc" and seen == "2026-10-29 11:00:00"
        assert c.execute("SELECT device_id FROM sessions").fetchone() == (did,)
    command.downgrade(cfg, "0011")


def test_migration_drops_the_hub_wide_lockout(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0019")
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO settings (key, value) VALUES ('pin', '{}')")
        c.execute("INSERT INTO settings (key, value) VALUES ('pin_lockout', '{\"failures\": 9}')")
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        assert [k for (k,) in c.execute("SELECT key FROM settings")] == ["pin"]
        assert c.execute("SELECT count(*) FROM pin_lockouts").fetchone() == (0,)
    command.downgrade(cfg, "0019")


def test_cli_approves_the_only_or_the_named_request(app, owner, pushes, tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    with pytest.raises(SystemExit, match="Nothing is waiting"):
        device_approve.main([])
    phone, tablet = new_device(app), new_device(app, "Mozilla/5.0 (iPad) Safari/1")
    rid = phone.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["id"]
    monkeypatch.setattr("builtins.input", lambda _: "y")
    device_approve.main([])
    assert phone.get("/api/auth/status").json()["unlocked"]
    tid = tablet.post("/api/auth/unlock", json={"pin": "2580"}).json()["approval"]["id"]
    new_device(app).post("/api/auth/unlock", json={"pin": "2580"})
    with pytest.raises(SystemExit, match="Several are waiting"):
        device_approve.main([])
    with pytest.raises(SystemExit, match="nothing waiting as"):
        device_approve.main([str(rid)])
    device_approve.main([f"#{tid}"])
    assert tablet.get("/api/auth/status").json()["unlocked"]


def test_ua_short():
    assert auth.ua_short(PHONE) == "Safari · iPhone"
    assert auth.ua_short(MAC) == "Chrome · Mac"
    assert auth.ua_short("") == "Unknown device"
    assert auth.ua_short("curl/8") == "Browser"


def test_expired_session_device_is_still_trusted(app, owner):
    with app.state.Session() as s:
        for row in s.scalars(select(auth.BrowserSession)):
            row.last_used = now() - timedelta(days=2)
        s.commit()
    assert owner.get("/api/hosts").status_code == 401
    assert owner.post("/api/auth/unlock", json={"pin": "2580"}).json()["unlocked"]


# node tokens

NODE_TOKEN = "n" * 43


def node_client(app, token=NODE_TOKEN) -> TestClient:
    return TestClient(app, base_url=BASE, headers={"Authorization": f"Bearer {token}"})


def test_node_enrolls_and_is_approved_in_the_app(app, owner, pushes):
    bmw = node_client(app)
    assert bmw.post("/api/nodes/bmw/enroll").status_code == 200
    r = bmw.post("/api/nodes/bmw/enroll").json()
    assert r["state"] == "pending"
    assert pushes[0][0] == "New assistant node wants access" and len(pushes) == 1
    [req] = owner.get("/api/auth/requests").json()
    assert req["kind"] == "node" and req["name"] == "bmw" and req["id"] == r["id"]
    assert owner.post(f"/api/auth/requests/{r['id']}/approve").json()["status"] == "approved"
    assert bmw.post("/api/nodes/bmw/enroll").json() == {"state": "approved"}
    assert owner.get("/api/auth/requests").json() == []
    nodes = owner.get("/api/auth/nodes").json()
    assert nodes["required"] is False
    assert [n["name"] for n in nodes["nodes"] if n["id"]] == ["bmw"]
    # bad tokens
    assert node_client(app, "short").post("/api/nodes/x/enroll").status_code == 400
    assert TestClient(app, base_url=BASE).post("/api/nodes/x/enroll").status_code == 400
    assert bmw.post("/api/nodes/other/enroll").status_code == 403
    with app.state.Session() as s:
        assert NODE_TOKEN not in str([r.token_hash for r in s.scalars(select(auth.NodeToken))])


def test_node_token_required(app, owner, pushes):
    app.state.require_node_token = True
    bmw, curl = node_client(app), TestClient(app, base_url=BASE)
    for c in (bmw, curl):  # nothing without an approved token
        assert c.post("/api/nodes/bmw/register", json={}).status_code == 401
        assert c.get("/api/nodes/bmw/pending").status_code == 401
        assert c.get("/media/x.jpg").status_code == 401
    rid = bmw.post("/api/nodes/bmw/enroll").json()["id"]
    owner.post(f"/api/auth/requests/{rid}/approve")
    assert bmw.post("/api/nodes/bmw/register", json={}).status_code == 200
    assert bmw.get("/api/nodes/bmw/pending").status_code == 200
    # only its own routes
    r = bmw.post("/api/nodes/personal/messages", json={"html": "spoof"})
    assert r.status_code == 403
    assert bmw.post("/api/nodes/personal/peer", json={"to": "bmw", "text": "x"}).status_code == 403
    # media: the node token or a session
    files = {"file": ("v.m4a", b"\x00a", "audio/mp4")}
    url = owner.post("/api/hosts/bmw/voice", files=files).json()["audio_url"]
    assert bmw.get(url).content == b"\x00a"
    assert curl.get(url).status_code == 401
    assert owner.get(url, headers={"Sec-Fetch-Mode": "no-cors"}).status_code == 200
    # a browser still needs its session, token or not
    assert bmw.get("/api/nodes/bmw/pending", headers={"Sec-Fetch-Mode": "cors"}).status_code == 401
    # revoke: locked out, asks again
    [node] = [n for n in owner.get("/api/auth/nodes").json()["nodes"] if n["id"]]
    assert owner.delete(f"/api/auth/nodes/{node['id']}").json() == {"ok": True}
    assert bmw.get("/api/nodes/bmw/pending").status_code == 401
    assert bmw.post("/api/nodes/bmw/enroll").json()["state"] == "pending"


def test_node_grace_mode_keeps_old_nodes_working(app, owner):
    old = TestClient(app, base_url=BASE)  # no token at all
    assert old.post("/api/nodes/mondrio/register", json={}).status_code == 200
    assert old.get("/api/nodes/mondrio/pending").status_code == 200
    # an approved token is still bound to its own name in grace mode
    bmw = node_client(app)
    rid = bmw.post("/api/nodes/bmw/enroll").json()["id"]
    owner.post(f"/api/auth/requests/{rid}/approve")
    assert bmw.post("/api/nodes/mondrio/heartbeat").status_code == 403
    assert bmw.post("/api/nodes/bmw/heartbeat").status_code == 200


def test_new_node_token_only_after_the_old_one_is_revoked(app, owner, pushes):
    rid = node_client(app).post("/api/nodes/bmw/enroll").json()["id"]
    owner.post(f"/api/auth/requests/{rid}/approve")
    # another token for a name with an approved one: refused, no request for the app
    new = node_client(app, "m" * 43)
    r = new.post("/api/nodes/bmw/enroll")
    assert r.status_code == 409 and "revoke" in r.json()["detail"]
    assert owner.get("/api/auth/requests").json() == [] and len(pushes) == 1
    assert node_client(app).post("/api/nodes/bmw/enroll").json() == {"state": "approved"}
    # revoked: the new token may ask, and replaces the old one once approved
    [node] = [n for n in owner.get("/api/auth/nodes").json()["nodes"] if n["id"]]
    owner.delete(f"/api/auth/nodes/{node['id']}")
    rid = new.post("/api/nodes/bmw/enroll").json()["id"]
    owner.post(f"/api/auth/requests/{rid}/approve")
    app.state.require_node_token = True
    assert node_client(app).post("/api/nodes/bmw/heartbeat").status_code == 401
    assert new.post("/api/nodes/bmw/heartbeat").status_code == 200


def test_node_enroll_only_from_tailnet_or_local(app, owner, pushes):
    bmw = node_client(app)
    for headers in (
        {"Tailscale-Funnel-Request": "?1", "X-Forwarded-For": "203.0.113.5"},
        {"Tailscale-Funnel-Request": "?1", "Tailscale-User-Login": "amin@example.com"},
        {"X-Forwarded-For": "203.0.113.5"},  # through serve without a tailnet login
    ):
        assert bmw.post("/api/nodes/bmw/enroll", headers=headers).status_code == 403, headers
    assert owner.get("/api/auth/requests").json() == [] and pushes == []
    tailnet = {"X-Forwarded-For": "100.64.0.3", "Tailscale-User-Login": "amin@example.com"}
    r = bmw.post("/api/nodes/bmw/enroll", headers=tailnet)
    assert r.status_code == 200 and r.json()["state"] == "pending"
    [req] = owner.get("/api/auth/requests").json()
    assert req["origin"] == "amin@example.com · 100.64.0.3"
    # direct on the hub machine (no proxy headers)
    assert node_client(app, "k" * 43).post("/api/nodes/local/enroll").status_code == 200


def test_too_many_waiting_nodes(app, owner, pushes):
    for i in range(auth.MAX_PENDING):
        assert node_client(app, f"{i}" * 40).post(f"/api/nodes/n{i}/enroll").status_code == 200
    assert node_client(app, "z" * 40).post("/api/nodes/z/enroll").status_code == 429
    # device requests have their own limit
    assert new_device(app).post("/api/auth/unlock", json={"pin": "2580"}).status_code == 200
