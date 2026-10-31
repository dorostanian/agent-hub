from tests.conftest import drain

N = "/api/nodes/n1"


def test_hide_and_unhide_publishes(app, client):
    client.post(f"{N}/register", json={})
    client.post("/api/nodes/n2/register", json={})
    assert client.get("/api/settings/hidden").json() == []
    q = app.state.broker.subscribe()
    assert client.put("/api/settings/hidden", json={"host": "n2", "hidden": True}).json() == ["n2"]
    assert client.put("/api/settings/hidden", json={"host": "n1", "hidden": True}).json() == [
        "n1",
        "n2",
    ]
    # idempotent
    assert client.put("/api/settings/hidden", json={"host": "n1", "hidden": True}).json() == [
        "n1",
        "n2",
    ]
    assert ("hidden", {"hosts": ["n1", "n2"]}) in drain(q)
    assert client.put("/api/settings/hidden", json={"host": "n1", "hidden": False}).json() == ["n2"]
    assert client.get("/api/settings/hidden").json() == ["n2"]


def test_hidden_host_still_gets_messages(client):
    client.post(f"{N}/register", json={})
    client.put("/api/settings/hidden", json={"host": "n1", "hidden": True})
    assert client.post(f"{N}/messages", json={"html": "build done"}).status_code == 200
    host = next(h for h in client.get("/api/hosts").json() if h["name"] == "n1")
    assert host["unread"] == 1


def test_unknown_host_refused(client):
    r = client.put("/api/settings/hidden", json={"host": "nope", "hidden": True})
    assert r.status_code == 404
