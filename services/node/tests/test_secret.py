"""hub-secret: the node's local API forwards to the hub; the script never prints the value."""

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from node.main import secret_line
from tests.test_node import node_with

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "hub-secret"
VALUE = "pa55-Word-xyz"
FIELDS = {"CLIENT_ID": "id-Value-1234", "CLIENT_SECRET": "key-Value-5678"}


def test_local_api_forwards_secret_routes(tmp_path):
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, json.loads(req.content or b"null")))
        return httpx.Response(200, json={"ok": True})

    api = TestClient(node_with(tmp_path, handler).local_api(), base_url="http://127.0.0.1:8791")
    api.post("/secrets", json={"name": "GH", "note": "n", "ttl": 5, "thread_id": 3})
    api.get("/secrets/GH")
    api.post("/secrets/GH/take", json={"keep": True})
    api.post("/secrets", json={"name": "ACME", "fields": ["A", "B"]})
    assert seen == [
        (
            "POST",
            "/api/nodes/n1/secrets",
            {"name": "GH", "note": "n", "ttl": 5, "thread_id": 3, "fields": None},
        ),
        ("GET", "/api/nodes/n1/secrets/GH", None),
        ("POST", "/api/nodes/n1/secrets/GH/take", {"keep": True}),
        (
            "POST",
            "/api/nodes/n1/secrets",
            {"name": "ACME", "note": "", "ttl": 15, "thread_id": None, "fields": ["A", "B"]},
        ),
    ]


def test_secret_line_names_no_value():
    line = secret_line({"cmd": "secret", "name": "GH", "state": "received", "thread_id": 4})
    assert line.startswith("[secret GH] received (t4)") and "hub-secret use GH" in line
    assert "expired" in secret_line({"name": "GH", "state": "expired"})
    line = secret_line({"name": "ACME", "state": "received", "fields": ["CLIENT_ID", "B"]})
    assert "fields CLIENT_ID, B" in line and "hub-secret use ACME" in line


@pytest.fixture
def fake_node():
    """A stand-in for the node's local API on a free port."""
    calls = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            calls.append(("GET", self.path, None))
            r = {"name": "GH", "status": "filled", "stored": True, "expires_at": "x"}
            if "ACME" in self.path:
                r = {**r, "name": "ACME", "fields": list(FIELDS)}
            self.reply(r)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(("POST", self.path, body))
            if self.path.endswith("/take"):
                if "ACME" in self.path:
                    self.reply({"name": "ACME", "fields": FIELDS})
                else:
                    self.reply({"name": "GH", "value": VALUE})
            else:
                r = {"name": body["name"], "url": "https://hub/drop/tok", "expires_at": "x"}
                self.reply({**r, "fields": body.get("fields")})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", calls
    srv.shutdown()


def script(url: str, *args: str) -> subprocess.CompletedProcess:
    env = {"AGENT_HUB_NODE_URL": url, "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=30
    )


def test_request_prints_only_the_link(fake_node):
    url, calls = fake_node
    r = script(url, "request", "gh", "--note", "deploy", "--ttl", "1h", "--thread", "t7")
    assert r.returncode == 0 and r.stdout == "https://hub/drop/tok\n"
    assert calls == [
        (
            "POST",
            "/secrets",
            {"name": "GH", "note": "deploy", "ttl": 60, "thread_id": 7, "fields": None},
        )
    ]


def test_use_injects_env_and_masks_output(fake_node):
    url, calls = fake_node
    cmd = 'echo "out:$HUB_SECRET_GH"; echo "err:$HUB_SECRET_GH" >&2; [ -n "$HUB_SECRET_GH" ]'
    r = script(url, "use", "gh", "--", "sh", "-c", cmd)
    assert r.returncode == 0
    assert VALUE not in r.stdout + r.stderr
    assert "out:***" in r.stdout and "err:***" in r.stderr
    assert calls[-1] == ("POST", "/secrets/GH/take", {"keep": False})
    r = script(url, "use", "gh", "--keep", "--", "sh", "-c", "exit 3")
    assert r.returncode == 3 and calls[-1][2] == {"keep": True}


def test_file_writes_owner_only(fake_node, tmp_path):
    url, _ = fake_node
    path = tmp_path / "gh.txt"
    r = script(url, "file", "gh", "--path", str(path))
    assert r.returncode == 0 and VALUE not in r.stdout
    assert path.read_text() == VALUE and path.stat().st_mode & 0o777 == 0o600


def test_status_never_prints_the_value(fake_node):
    url, _ = fake_node
    r = script(url, "status", "gh")
    assert "filled" in r.stdout and VALUE not in r.stdout


def test_request_with_fields(fake_node):
    url, calls = fake_node
    r = script(url, "request", "acme", "--fields", "client_id, CLIENT_SECRET")
    assert r.returncode == 0 and r.stdout == "https://hub/drop/tok\n"
    assert calls[-1][2]["fields"] == ["CLIENT_ID", "CLIENT_SECRET"]
    assert "CLIENT_ID, CLIENT_SECRET" in r.stderr


def test_use_with_fields_sets_each_env_var_and_masks_them(fake_node):
    url, calls = fake_node
    cmd = (
        'echo "id:$CLIENT_ID key:$CLIENT_SECRET"; echo "$CLIENT_SECRET" >&2; '
        '[ -z "$HUB_SECRET_ACME" ]'
    )
    r = script(url, "use", "acme", "--", "sh", "-c", cmd)
    assert r.returncode == 0, r.stderr
    out = r.stdout + r.stderr
    assert all(v not in out for v in FIELDS.values())
    assert "id:*** key:***" in r.stdout and "***" in r.stderr
    assert calls[-1] == ("POST", "/secrets/ACME/take", {"keep": False})


def test_file_with_fields(fake_node, tmp_path):
    url, _ = fake_node
    path = tmp_path / "acme.env"
    r = script(url, "file", "acme", "--path", str(path))
    assert r.returncode == 0 and all(v not in r.stdout for v in FIELDS.values())
    assert path.read_text() == "".join(f"{k}={v}\n" for k, v in FIELDS.items())
    assert path.stat().st_mode & 0o777 == 0o600
    one = tmp_path / "id.txt"
    assert script(url, "file", "acme", "--path", str(one), "--field", "client_id").returncode == 0
    assert one.read_text() == FIELDS["CLIENT_ID"]


def test_status_with_fields_shows_names_only(fake_node):
    url, _ = fake_node
    r = script(url, "status", "acme")
    assert "filled" in r.stdout and "CLIENT_ID, CLIENT_SECRET" in r.stdout
    assert all(v not in r.stdout for v in FIELDS.values())
