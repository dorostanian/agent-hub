import json
import threading
import time
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth, routes_ui
from app.core import now
from app.main import create_app
from app.models import BrowserSession, PinLockout, Setting
from tests.conftest import BASE

N = "/api/nodes/test-node"
BROWSER = {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"}


def session_rows(app) -> list[BrowserSession]:
    with app.state.Session() as s:
        return list(s.scalars(select(BrowserSession)))


def set_last_used(app, ago: timedelta) -> None:
    with app.state.Session() as s:
        for row in s.scalars(select(BrowserSession)):
            row.last_used = now() - ago
        s.commit()


def expire_lockout(app) -> None:
    with app.state.Session() as s:
        for row in s.scalars(select(PinLockout)):
            row.until = None
        s.commit()


def lockouts(app) -> dict[str, int]:
    with app.state.Session() as s:
        return {r.key: r.failures for r in s.scalars(select(PinLockout))}


def test_browser_routes_locked_without_session(anon):
    for method, path in [
        ("GET", "/api/hosts"),
        ("GET", "/api/me"),
        ("GET", "/api/events"),
        ("GET", "/api/hosts/x/messages"),
        ("GET", "/api/search"),
        ("POST", "/api/hosts/x/messages"),
        ("POST", "/api/hosts/x/photos"),
        ("GET", "/api/hosts/x/settings/effort"),
        ("GET", "/api/hosts/x/settings"),
        ("GET", "/api/push/key"),
        ("POST", "/api/push/subscribe"),
        ("POST", "/api/push/presence"),
        ("POST", "/api/auth/change"),
        ("POST", "/api/auth/signout-all"),
        ("GET", "/media/abc.jpg"),
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
    ]:
        r = anon.request(method, path, headers=BROWSER)
        assert r.status_code == 401, path
        assert r.json() == {"detail": "locked"}
        assert r.headers["cache-control"] == "no-store"


def test_open_paths_and_static_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_ALLOWED_HOSTS", "")
    static = tmp_path / "static"
    static.mkdir()
    for f in ("index.html", "sw.js", "manifest.webmanifest", "icon-192.png"):
        (static / f).write_text("x")
    app = create_app(data_dir=str(tmp_path / "data"), static_dir=str(static))
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        for path in ("/", "/sw.js", "/manifest.webmanifest", "/icon-192.png", "/healthz"):
            assert c.get(path, headers=BROWSER).status_code == 200, path
        # the app shell is revalidated on every load, so a reload picks up a new build
        assert c.get("/", headers=BROWSER).headers["cache-control"] == "no-cache"
        assert c.get("/sw.js", headers=BROWSER).headers["cache-control"] == "no-cache"
        assert "cache-control" not in c.get("/icon-192.png", headers=BROWSER).headers
        assert c.get("/api/auth/status").json() == {
            "pin_set": False,
            "unlocked": False,
            "retry_after": 0,
            "approval": None,
        }
        assert c.get("/api/hosts", headers=BROWSER).status_code == 401


def test_node_routes_open_for_nodes_not_browsers(client, anon):
    """Nodes (httpx, no Sec-Fetch headers) keep working without a session; a browser does not
    get chat data through the node API."""
    assert anon.post(f"{N}/register", json={}).status_code == 200
    assert anon.post(f"{N}/heartbeat").status_code == 200
    assert anon.post(f"{N}/state", json={"master_state": "idle"}).status_code == 200
    m = anon.post(f"{N}/messages", json={"html": "hi"}).json()
    assert anon.post(f"{N}/react", json={"id": m["id"], "emoji": "👀"}).status_code == 200
    assert anon.put(f"{N}/status", json={"html": "<b>Working on</b>"}).status_code == 200
    assert anon.put(f"{N}/info", json={"parts": {}}).status_code == 200
    assert anon.put(f"{N}/commands", json={"commands": []}).status_code == 200
    assert anon.get(f"{N}/peers").status_code == 200
    assert anon.get(f"{N}/knowledge/nope").status_code == 404
    sent = client.post("/api/hosts/test-node/messages", json={"text": "secret"}).json()
    pending = anon.get(f"{N}/pending").json()
    assert pending[-1]["text"] == "secret"
    assert anon.post(f"{N}/ack", json={"ids": [pending[-1]["delivery"]]}).status_code == 200
    assert anon.post(f"{N}/messages/{sent['id']}/transcript", json={"text": "t"}).is_success
    # the same routes from a browser without a session
    for method, path in [("GET", f"{N}/pending"), ("GET", f"{N}/stream"), ("POST", f"{N}/react")]:
        assert anon.request(method, path, headers=BROWSER).status_code == 401, path
    # a browser with a session may (nothing in the UI does, but it is not a bypass either)
    assert client.get(f"{N}/pending", headers=BROWSER).status_code == 200


def test_media_for_nodes_and_unlocked_browsers(client, anon):
    client.post(f"{N}/register", json={})
    files = {"file": ("v.m4a", b"\x00audio", "audio/mp4")}
    url = client.post("/api/hosts/test-node/voice", files=files).json()["audio_url"]
    assert anon.get(url).content == b"\x00audio"  # the node downloads voice notes and photos
    assert anon.get(url, headers=BROWSER).status_code == 401
    r = client.get(url, headers=BROWSER)
    assert r.status_code == 200 and r.headers["cache-control"] == "private, no-cache"


def test_setup_once_hashes_pin_and_sets_cookie(app, anon):
    r = anon.post("/api/auth/setup", json={"pin": "4821"})
    assert r.status_code == 200
    assert r.json() == {"pin_set": True, "unlocked": True, "retry_after": 0, "approval": None}
    [cookie] = [c for c in r.headers.get_list("set-cookie") if c.startswith(f"{auth.COOKIE}=")]
    for flag in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=86400"):
        assert flag in cookie
    assert "Secure" not in cookie  # plain http
    assert anon.get("/api/hosts", headers=BROWSER).status_code == 200
    # a second setup (another device, or a race) is refused
    other = TestClient(app, base_url="http://127.0.0.1:8790")
    assert other.post("/api/auth/setup", json={"pin": "0000"}).status_code == 409
    assert anon.post("/api/auth/setup", json={"pin": "0000"}).status_code == 409
    with app.state.Session() as s:
        stored = s.get(Setting, "pin").value
        assert set(stored) == {"salt", "hash", "n", "r", "p"}
        assert "4821" not in json.dumps(stored)
        assert auth.pin_ok(stored, "4821") and not auth.pin_ok(stored, "4822")
    token = cookie.split(";")[0].split("=", 1)[1]
    assert [r.token_hash for r in session_rows(app)][-1] == auth.token_hash(token)
    assert token not in json.dumps([r.token_hash for r in session_rows(app)])


def test_pin_format(anon):
    for pin in ("123", "12345", "12a4", "", "１２３４"):
        assert anon.post("/api/auth/setup", json={"pin": pin}).status_code == 422, pin
    assert anon.post("/api/auth/unlock", json={"pin": "1234"}).status_code == 409  # none set


def test_secure_cookie_over_https(anon):
    r = anon.post("/api/auth/setup", json={"pin": "1234"}, headers={"X-Forwarded-Proto": "https"})
    assert "; Secure" in r.headers["set-cookie"]


def test_unlock_lockout_grows_and_resets(app, anon):
    anon.post("/api/auth/setup", json={"pin": "2468"})
    anon.cookies.delete(auth.COOKIE)  # locked, still a trusted device
    for left in (4, 3, 2, 1):
        r = anon.post("/api/auth/unlock", json={"pin": "0000"})
        assert r.status_code == 403
        assert r.json()["detail"] == {"error": "wrong PIN", "retry_after": 0, "tries_left": left}
    r = anon.post("/api/auth/unlock", json={"pin": "0000"})
    assert r.json()["detail"]["retry_after"] == 60
    # this device is blocked, even with the right PIN
    r = anon.post("/api/auth/unlock", json={"pin": "2468"})
    assert r.status_code == 429 and 55 <= r.json()["detail"]["retry_after"] <= 60
    assert 55 <= anon.get("/api/auth/status").json()["retry_after"] <= 60
    assert anon.get("/api/hosts", headers=BROWSER).status_code == 401
    for minutes in (5, 15, 60, 240, 1440, 1440):
        expire_lockout(app)
        r = anon.post("/api/auth/unlock", json={"pin": "1111"})
        assert r.json()["detail"]["retry_after"] == minutes * 60
    expire_lockout(app)
    r = anon.post("/api/auth/unlock", json={"pin": "2468"})
    assert r.status_code == 200 and r.json()["unlocked"]
    assert anon.get("/api/hosts", headers=BROWSER).status_code == 200
    assert lockouts(app) == {}  # reset on success
    anon.cookies.delete(auth.COOKIE)
    assert anon.post("/api/auth/unlock", json={"pin": "0000"}).json()["detail"]["tries_left"] == 4


def test_sliding_expiry_throttled(app, client):
    [row] = session_rows(app)
    # used 23 h ago: still valid, refreshed, cookie renewed
    set_last_used(app, timedelta(hours=23))
    r = client.get("/api/hosts")
    assert r.status_code == 200 and "Max-Age=86400" in r.headers["set-cookie"]
    [row] = session_rows(app)
    assert now() - row.last_used < timedelta(seconds=5)
    # used a minute ago: no write, no new cookie
    set_last_used(app, timedelta(minutes=1))
    r = client.get("/api/hosts")
    assert "set-cookie" not in r.headers
    assert now() - session_rows(app)[0].last_used >= timedelta(minutes=1)
    # background requests (presence, read markers) are not use
    set_last_used(app, timedelta(minutes=10))
    client.post("/api/push/presence", json={"device_id": "dev-12345", "host": None})
    assert now() - session_rows(app)[0].last_used >= timedelta(minutes=10)
    # 24 h without use: locked, session gone
    set_last_used(app, timedelta(hours=24, seconds=1))
    assert client.get("/api/hosts").status_code == 401
    assert session_rows(app) == []
    assert client.get("/api/auth/status").json()["unlocked"] is False


def test_lock_now_and_signout_all(app, client):
    other = TestClient(app, base_url="http://127.0.0.1:8790")
    with app.state.Session() as s:
        other.cookies.set(auth.COOKIE, auth.create_session(s))
    r = client.post("/api/auth/lock")
    assert "Max-Age=0" in r.headers["set-cookie"]
    assert client.get("/api/hosts").status_code == 401
    assert other.get("/api/hosts").status_code == 200
    with app.state.Session() as s:
        client.cookies.set(auth.COOKIE, auth.create_session(s))
    set_last_used(app, timedelta(minutes=10))  # a request that also renews the cookie
    r = other.post("/api/auth/signout-all")
    assert r.json()["signed_out"] == 2
    assert r.headers.get_list("set-cookie") == [
        f"{auth.COOKIE}=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict"
    ]
    assert other.get("/api/hosts").status_code == 401
    assert client.get("/api/hosts").status_code == 401
    assert client.post("/api/auth/lock").status_code == 200  # no session: no-op


def test_change_pin_signs_out_others(app, anon):
    anon.post("/api/auth/setup", json={"pin": "1357"})
    other = TestClient(app, base_url="http://127.0.0.1:8790")
    with app.state.Session() as s:
        other.cookies.set(auth.COOKIE, auth.create_session(s))
    r = anon.post("/api/auth/change", json={"current": "0000", "pin": "9753"})
    assert r.status_code == 403 and r.json()["detail"]["tries_left"] == 4  # counts as a miss
    r = anon.post("/api/auth/change", json={"current": "1357", "pin": "9753"})
    assert r.json() == {"ok": True, "signed_out": 2}  # `other` and the `client` fixture
    assert other.get("/api/hosts").status_code == 401
    assert anon.get("/api/hosts").status_code == 200
    other.cookies.clear()
    assert other.post("/api/auth/unlock", json={"pin": "1357"}).status_code == 403
    assert other.post("/api/auth/unlock", json={"pin": "9753"}).status_code == 200


def test_event_stream_ends_when_signed_out(app, client, monkeypatch):
    monkeypatch.setattr(routes_ui, "SESSION_RECHECK", 0)
    out = {}

    def listen():
        out["r"] = client.get("/api/events")

    t = threading.Thread(target=listen, daemon=True)
    t.start()
    deadline = time.monotonic() + 5
    while not app.state.broker.subscribers and time.monotonic() < deadline:
        time.sleep(0.02)
    with app.state.Session() as s:
        auth.end_sessions(s)
    client.portal.call(app.state.broker.publish, "links", {"links": []})
    t.join(5)
    assert not t.is_alive(), "stream kept running after sign-out"
    assert out["r"].status_code == 200 and "event: links" in out["r"].text
    assert client.get("/api/events").status_code == 401


def test_lockout_is_per_client_not_hub_wide(app, anon):
    """Misses from one IP block only that IP: a trusted device (its own count, by device cookie)
    and other IPs still get in. Dropping cookies does not reset an IP's count."""
    anon.post("/api/auth/setup", json={"pin": "2468"})
    anon.cookies.delete(auth.COOKIE)
    attacker = {"X-Forwarded-For": "100.64.0.9", "Tailscale-User-Login": "eve@example.com"}
    for _ in range(auth.FREE_TRIES):
        TestClient(app, base_url=BASE).post(
            "/api/auth/unlock", json={"pin": "0000"}, headers=attacker
        )
    fresh = TestClient(app, base_url=BASE)  # no cookies at all, same IP
    r = fresh.post("/api/auth/unlock", json={"pin": "2468"}, headers=attacker)
    assert r.status_code == 429 and 55 <= r.json()["detail"]["retry_after"] <= 60
    assert 55 <= fresh.get("/api/auth/status", headers=attacker).json()["retry_after"] <= 60
    # the first X-Forwarded-For hop counts, not what a client appends after it
    hops = {**attacker, "X-Forwarded-For": "100.64.0.9, 10.0.0.1"}
    assert fresh.post("/api/auth/unlock", json={"pin": "0000"}, headers=hops).status_code == 429
    assert lockouts(app) == {"ip:100.64.0.9": auth.FREE_TRIES}
    # the trusted device is not blocked, from the same IP either
    assert anon.get("/api/auth/status", headers=attacker).json()["retry_after"] == 0
    r = anon.post("/api/auth/unlock", json={"pin": "2468"}, headers=attacker)
    assert r.status_code == 200 and r.json()["unlocked"]
    # another IP has its own count
    other = {"X-Forwarded-For": "100.64.0.10", "Tailscale-User-Login": "amin@example.com"}
    r = TestClient(app, base_url=BASE).post("/api/auth/unlock", json={"pin": "0000"}, headers=other)
    assert r.json()["detail"]["tries_left"] == auth.FREE_TRIES - 1
    # a trusted device counts on its own key
    anon.cookies.delete(auth.COOKIE)
    anon.post("/api/auth/unlock", json={"pin": "0000"})
    dh = auth.token_hash(anon.cookies[auth.DEVICE_COOKIE])
    assert lockouts(app)[f"device:{dh}"] == 1


def test_setup_only_from_tailnet_or_local(anon):
    for headers in (
        {"Tailscale-Funnel-Request": "?1", "X-Forwarded-For": "203.0.113.5"},
        {"Tailscale-Funnel-Request": "?1"},
        {"X-Forwarded-For": "203.0.113.5"},  # through serve without a tailnet login
    ):
        r = anon.post("/api/auth/setup", json={"pin": "1234"}, headers=headers)
        assert r.status_code == 403, headers
    assert anon.get("/api/auth/status").json()["pin_set"] is False
    tailnet = {"X-Forwarded-For": "100.64.0.2", "Tailscale-User-Login": "amin@example.com"}
    assert anon.post("/api/auth/setup", json={"pin": "1234"}, headers=tailnet).status_code == 200


def test_pin_reset_sets_the_new_pin(app, anon, tmp_path, monkeypatch, capsys):
    from app import pin_reset

    anon.post("/api/auth/setup", json={"pin": "1234"})
    for _ in range(5):
        anon.post("/api/auth/unlock", json={"pin": "0000"})
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    pin_reset.main(["5678"])
    assert "new PIN set, 2 device(s) signed out" in capsys.readouterr().out
    assert lockouts(app) == {}
    assert anon.get("/api/hosts", headers=BROWSER).status_code == 401
    # the PIN is never unset: setup stays closed, the trusted device unlocks with the new PIN
    assert anon.get("/api/auth/status").json() == {
        "pin_set": True,
        "unlocked": False,
        "retry_after": 0,
        "approval": None,
    }
    assert anon.post("/api/auth/setup", json={"pin": "0000"}).status_code == 409
    assert anon.post("/api/auth/unlock", json={"pin": "1234"}).status_code == 403
    assert anon.post("/api/auth/unlock", json={"pin": "5678"}).json()["unlocked"]
    # asked twice when no argument is given
    answers = iter(["9012", "9012"])
    monkeypatch.setattr(pin_reset.getpass, "getpass", lambda _: next(answers))
    pin_reset.main([])
    with app.state.Session() as s:
        assert auth.pin_ok(s.get(Setting, "pin").value, "9012")
    # nothing changes on a typo or a bad PIN
    for argv, answers in (([], iter(["1111", "2222"])), (["12a4"], iter([])), ([], iter(["123"]))):
        monkeypatch.setattr(pin_reset.getpass, "getpass", lambda _, a=answers: next(a))
        with pytest.raises(SystemExit):
            pin_reset.main(argv)
    with app.state.Session() as s:
        assert auth.pin_ok(s.get(Setting, "pin").value, "9012")
