import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.models import HostSecret

N = "/api/nodes/test-node"
ROOT = Path(__file__).resolve().parent.parent
TOKEN = "ghp_fake_0123456789abcdef"
TABLE = "SELECT name FROM sqlite_master WHERE name = 'host_secrets'"


def url(host="test-node", name="GITHUB_TOKEN"):
    return f"/api/hosts/{host}/settings/secrets/{name}"


def test_list_empty_and_unknown_host(client):
    client.post(f"{N}/register", json={})
    assert client.get("/api/hosts/test-node/settings/secrets").json() == {"items": []}
    assert client.get("/api/hosts/nope/settings/secrets").status_code == 404


def test_put_stores_masked_and_never_returns_the_value(client):
    client.post(f"{N}/register", json={})
    r = client.put(url(), json={"value": TOKEN})
    assert r.status_code == 200
    item = r.json()
    assert item["name"] == "GITHUB_TOKEN" and item["masked"] == "•••• cdef"
    assert item["updated_at"]
    listed = client.get("/api/hosts/test-node/settings/secrets").json()
    assert [i["name"] for i in listed["items"]] == ["GITHUB_TOKEN"]
    listing = client.get("/api/hosts/test-node/settings/secrets").text
    assert TOKEN not in r.text and TOKEN not in listing


def test_short_values_are_fully_masked(client):
    client.post(f"{N}/register", json={})
    assert client.put(url(name="PIN"), json={"value": "1234"}).json()["masked"] == "••••"


def test_put_replaces_same_name_and_keeps_other_hosts_apart(client):
    client.post(f"{N}/register", json={})
    client.post("/api/nodes/other/register", json={})
    client.put(url(), json={"value": TOKEN})
    client.put(url(), json={"value": "ghp_other_abcdefghijkl"})
    client.put(url("other"), json={"value": "ghp_other_zzzzzzzzzzzz"})
    mine = client.get("/api/hosts/test-node/settings/secrets").json()["items"]
    theirs = client.get("/api/hosts/other/settings/secrets").json()["items"]
    assert len(mine) == 1 and mine[0]["masked"] == "•••• ijkl"
    assert len(theirs) == 1 and theirs[0]["masked"] == "•••• zzzz"


def test_delete(client):
    client.post(f"{N}/register", json={})
    client.put(url(), json={"value": TOKEN})
    assert client.delete(url()).json() == {"ok": True}
    assert client.get("/api/hosts/test-node/settings/secrets").json() == {"items": []}
    assert client.delete(url()).status_code == 404


def test_bad_names_and_values_rejected(client):
    client.post(f"{N}/register", json={})
    assert client.put(url(name="github-token"), json={"value": TOKEN}).status_code == 422
    assert client.put(url(name="1ABC"), json={"value": TOKEN}).status_code == 422
    assert client.put(url(), json={"value": ""}).status_code == 422
    assert client.delete(url(name="bad-name")).status_code == 422


def test_value_stored_per_host_row(client, app):
    client.post(f"{N}/register", json={})
    client.put(url(), json={"value": TOKEN})
    with app.state.Session() as s:
        row = s.query(HostSecret).one()
        assert (row.name, row.value) == ("GITHUB_TOKEN", TOKEN)


def test_anon_is_refused(client, anon):
    client.post(f"{N}/register", json={})
    assert anon.get("/api/hosts/test-node/settings/secrets").status_code == 401


def test_migration_adds_and_drops_host_secrets(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0021")
    with sqlite3.connect(db) as c:
        assert c.execute(TABLE).fetchall() == []
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(host_secrets)")]
        assert cols == ["id", "host_id", "name", "value", "created_at", "updated_at"]
    command.downgrade(cfg, "0021")
    with sqlite3.connect(db) as c:
        assert c.execute(TABLE).fetchall() == []
