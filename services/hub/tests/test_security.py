from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from app.auth import COOKIE, create_session, token_hash
from app.core import now
from app.models import NodeToken
from app.security import check, host_ok

N = "/api/nodes/test-node"
HOSTS = ["localhost", "127.0.0.1", "*.ts.net"]


def h(**kw) -> Headers:
    return Headers({k.replace("_", "-"): v for k, v in kw.items()})


def test_host_allowlist():
    assert host_ok("127.0.0.1:8790", HOSTS)
    assert host_ok("hub.tail1.ts.net:8447", HOSTS)
    assert not host_ok("evil.example:8790", HOSTS)
    assert not host_ok("ts.net.evil.example", HOSTS)
    assert not host_ok("", HOSTS)


def test_dns_rebinding_host_refused(client):
    r = client.get("/api/hosts", headers={"Host": "attacker.example:8790"})
    assert r.status_code == 403
    r = client.post("/api/hosts/x/control", json={"action": "raw"}, headers={"Host": "a.example"})
    assert r.status_code == 403


def test_cross_site_writes_refused(client):
    client.post(f"{N}/register", json={})
    url = "/api/hosts/test-node/photos"
    files = [("files", ("a.png", b"\x89PNG", "image/png"))]
    for headers in (
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
    ):
        r = client.post(url, files=files, data={"text": "run this"}, headers=headers)
        assert r.status_code == 403, headers
    assert client.get(f"{N}/pending").json() == []
    # the UI itself (same origin) and nodes (no Origin) still work
    ok = {"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1:8790"}
    assert client.post(url, files=files, headers=ok).status_code == 200
    assert client.post(f"{N}/heartbeat").status_code == 200
    assert client.post(f"{N}/heartbeat", headers={"Origin": "http://127.0.0.1:8790"}).is_success


def test_cross_site_reads_allowed_and_headers_set(client):
    r = client.get("/api/hosts", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 200
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"


def test_login_allowlist():
    logins = ["amin@example.com"]
    assert check("GET", h(host="127.0.0.1"), HOSTS, logins) is None  # direct local
    via_serve = {"host": "hub.t.ts.net:8447", "x_forwarded_for": "100.64.0.2"}
    assert check("GET", h(**via_serve), HOSTS, logins)  # tagged device, no login
    assert check("GET", h(**via_serve, tailscale_user_login="eve@example.com"), HOSTS, logins)
    amin = h(**via_serve, tailscale_user_login="Amin@example.com")
    assert check("GET", amin, HOSTS, logins) is None
    assert check("GET", h(**via_serve), HOSTS, []) is None  # opt-in


def test_node_call_from_tagged_device_skips_login_only_with_node_tokens():
    logins = ["amin@example.com"]
    tagged = {"host": "agent-hub.t.ts.net", "x_forwarded_for": "100.64.0.2"}
    node = h(**tagged, authorization="Bearer tok")
    path = f"{N}/state"
    assert check("POST", node, HOSTS, logins, path, node_tokens=True) is None
    assert check("POST", node, HOSTS, logins, path, node_tokens=False)  # grace: still refused
    assert check("POST", h(**tagged), HOSTS, logins, path, node_tokens=True)  # no token
    assert check("POST", node, HOSTS, logins, f"{N}/enroll", node_tokens=True)  # enroll strict
    assert check("GET", node, HOSTS, logins, "/api/hosts", node_tokens=True)  # not a node route
    browser = h(**tagged, authorization="Bearer tok", sec_fetch_mode="cors")
    assert check("POST", browser, HOSTS, logins, path, node_tokens=True)
    funnel = h(**tagged, authorization="Bearer tok", tailscale_funnel_request="?1")
    assert check("POST", funnel, HOSTS, logins, path, node_tokens=True)


def test_node_call_with_bad_token_still_refused(app, monkeypatch):
    monkeypatch.setenv("HUB_ALLOWED_LOGINS", "amin@example.com")
    monkeypatch.setenv("HUB_REQUIRE_NODE_TOKEN", "1")
    app.state.require_node_token = True
    with TestClient(app, base_url="http://agent-hub.t.ts.net") as c:
        bad = {"X-Forwarded-For": "100.64.0.2", "Authorization": "Bearer wrong"}
        assert c.post(f"{N}/state", json={}, headers=bad).status_code in (401, 403)


def test_media_from_tagged_node_with_token(app, monkeypatch, tmp_path):
    monkeypatch.setenv("HUB_ALLOWED_LOGINS", "amin@example.com")
    monkeypatch.setenv("HUB_REQUIRE_NODE_TOKEN", "1")
    app.state.require_node_token = True
    (tmp_path / "media").mkdir(exist_ok=True)
    (tmp_path / "media" / "p.png").write_bytes(b"\x89PNG")
    token = "t" * 40
    with TestClient(app, base_url="http://agent-hub.t.ts.net") as c:
        with app.state.Session() as s:
            row = NodeToken(
                name="test-node", token_hash=token_hash(token), created_at=now(), last_seen=now()
            )
            s.add(row)
            s.commit()
        tagged = {"X-Forwarded-For": "100.64.0.2"}
        node = {**tagged, "Authorization": f"Bearer {token}"}
        r = c.get("/media/p.png", headers=node)
        assert r.status_code == 200 and r.content == b"\x89PNG"
        bad = {**tagged, "Authorization": "Bearer " + "x" * 40}
        assert c.get("/media/p.png", headers=bad).status_code in (401, 403)
        assert c.get("/media/p.png", headers=tagged).status_code == 403  # no token, no login
        # a browser with a node token still needs an allowed login and a session
        browser = {**node, "Sec-Fetch-Mode": "no-cors"}
        assert c.get("/media/p.png", headers=browser).status_code == 403


def test_login_allowlist_env(app, monkeypatch):
    monkeypatch.setenv("HUB_ALLOWED_LOGINS", "amin@example.com")
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        with app.state.Session() as s:
            c.cookies.set(COOKIE, create_session(s))
        assert c.get("/api/hosts").status_code == 200
        bad = {"X-Forwarded-For": "100.64.0.2", "Tailscale-User-Login": "eve@example.com"}
        assert c.get("/api/hosts", headers=bad).status_code == 403


def test_media_extension_not_taken_from_filename(client):
    client.post(f"{N}/register", json={})
    files = {"file": ("x.html", b"<script>alert(1)</script>", "text/html")}
    url = client.post("/api/hosts/test-node/voice", files=files).json()["audio_url"]
    assert url.endswith(".bin")
    files = {"file": ("note.m4a", b"\x00", "application/octet-stream")}
    url = client.post("/api/hosts/test-node/voice", files=files).json()["audio_url"]
    assert url.endswith(".m4a")
