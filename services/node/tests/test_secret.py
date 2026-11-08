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


def test_local_api_forwards_secret_routes(tmp_path):
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.method, req.url.path, json.loads(req.content or b"null")))
        return httpx.Response(200, json={"ok": True})

    api = TestClient(node_with(tmp_path, handler).local_api(), base_url="http://127.0.0.1:8791")
    api.post("/secrets", json={"name": "GH", "note": "n", "ttl": 5, "thread_id": 3})
    api.get("/secrets/GH")
    api.post("/secrets/GH/take", json={"keep": True})
    assert seen == [
        ("POST", "/api/nodes/n1/secrets", {"name": "GH", "note": "n", "ttl": 5, "thread_id": 3}),
        ("GET", "/api/nodes/n1/secrets/GH", None),
        ("POST", "/api/nodes/n1/secrets/GH/take", {"keep": True}),
    ]


def test_secret_line_names_no_value():
    line = secret_line({"cmd": "secret", "name": "GH", "state": "received", "thread_id": 4})
    assert line.startswith("[secret GH] received (t4)") and "hub-secret use GH" in line
    assert "expired" in secret_line({"name": "GH", "state": "expired"})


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
            self.reply({"name": "GH", "status": "filled", "stored": True, "expires_at": "x"})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(("POST", self.path, body))
            if self.path.endswith("/take"):
                self.reply({"name": "GH", "value": VALUE})
            else:
                self.reply({"name": "GH", "url": "https://hub/drop/tok", "expires_at": "x"})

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
        ("POST", "/secrets", {"name": "GH", "note": "deploy", "ttl": 60, "thread_id": 7})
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
