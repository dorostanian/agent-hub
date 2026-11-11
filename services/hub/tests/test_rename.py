from tests.conftest import drain

N = "/api/nodes/n1"


def host(client, name="n1"):
    return next(h for h in client.get("/api/hosts").json() if h["name"] == name)


def test_rename_and_reset(app, client):
    client.post(f"{N}/register", json={})
    assert host(client)["display_name"] is None
    q = app.state.broker.subscribe()
    r = client.put("/api/hosts/n1/display-name", json={"display_name": "  Laptop  "})
    assert r.json() == {"display_name": "Laptop"}
    assert host(client)["display_name"] == "Laptop"
    assert host(client)["name"] == "n1"
    assert any(e == "host" and d["display_name"] == "Laptop" for e, d in drain(q))
    client.put("/api/hosts/n1/display-name", json={"display_name": " "})
    assert host(client)["display_name"] is None


def test_renamed_host_still_routes_by_name(client):
    client.post(f"{N}/register", json={})
    client.put("/api/hosts/n1/display-name", json={"display_name": "Laptop"})
    assert client.post(f"{N}/messages", json={"html": "build done"}).status_code == 200
    assert host(client)["unread"] == 1


def test_rename_unknown_or_too_long(client):
    assert client.put("/api/hosts/nope/display-name", json={"display_name": "x"}).status_code == 404
    client.post(f"{N}/register", json={})
    r = client.put("/api/hosts/n1/display-name", json={"display_name": "x" * 101})
    assert r.status_code == 422
