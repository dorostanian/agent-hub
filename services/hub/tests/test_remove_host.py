from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import models

from .conftest import BASE

N = "/api/nodes/n1"
TOKEN = "r" * 43


def names(client):
    return [h["name"] for h in client.get("/api/hosts").json()]


def count(app, model):
    with app.state.Session() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_remove_host_drops_its_rows_only(app, client):
    client.post(f"{N}/register", json={})
    client.post("/api/nodes/n2/register", json={})
    client.post(f"{N}/messages", json={"html": "hi"})
    client.post("/api/nodes/n2/messages", json={"html": "keep"})
    tid = client.post("/api/hosts/n1/threads", json={"title": "Work"}).json()["id"]
    client.post(f"{N}/threads/{tid}/pins", json={"text": "fact"})
    client.post(f"{N}/threads/{tid}/checklist", json={"items": [{"text": "todo"}]})
    client.put("/api/settings/hidden", json={"host": "n1", "hidden": True})
    r = client.delete("/api/hosts/n1?force=true")
    assert r.status_code == 200 and r.json()["ok"]
    assert names(client) == ["n2"]
    with app.state.Session() as s:
        n2 = s.scalar(select(models.Host).where(models.Host.name == "n2"))
        assert {m.host_id for m in s.scalars(select(models.Message))} == {n2.id}
        assert {t.host_id for t in s.scalars(select(models.Thread))} == {n2.id}
    assert count(app, models.ThreadPin) == 0 and count(app, models.ChecklistItem) == 0
    assert client.get("/api/settings/hidden").json() == []
    assert client.delete("/api/hosts/n1").status_code == 404


def test_removed_name_is_refused_by_the_node_api(client):
    client.post(f"{N}/register", json={})
    client.delete("/api/hosts/n1?force=true")
    assert client.post(f"{N}/register", json={}).status_code == 410
    assert client.post(f"{N}/messages", json={"html": "x"}).status_code == 410
    assert "n1" not in names(client)


def test_online_host_needs_force(app, client):
    client.post(f"{N}/register", json={})
    assert client.delete("/api/hosts/n1").status_code == 409
    assert "n1" in names(client)
    assert client.delete("/api/hosts/n1?force=true").status_code == 200
    assert "n1" not in names(client)


def test_offline_host_removes_without_force(app, client):
    client.post(f"{N}/register", json={})
    with app.state.Session() as s:
        s.scalar(select(models.Host)).last_seen = None
        s.commit()
    assert client.delete("/api/hosts/n1").status_code == 200


def test_token_revoked_and_rejoin_after_approval(app, client):
    app.state.require_node_token = True
    node = TestClient(app, base_url=BASE, headers={"Authorization": f"Bearer {TOKEN}"})
    rid = node.post(f"{N}/enroll").json()["id"]
    client.post(f"/api/auth/requests/{rid}/approve")
    assert node.post(f"{N}/register", json={}).status_code == 200
    client.delete("/api/hosts/n1?force=true")
    assert count(app, models.NodeToken) == 0
    assert node.post(f"{N}/register", json={}).status_code == 401
    # rejoin: a new enroll approved in the app lifts the block
    rid = node.post(f"{N}/enroll").json()["id"]
    client.post(f"/api/auth/requests/{rid}/approve")
    assert node.post(f"{N}/register", json={}).status_code == 200
    assert "n1" in names(client)


def test_remove_needs_a_session(anon, client):
    client.post(f"{N}/register", json={})
    assert anon.delete("/api/hosts/n1").status_code == 401
