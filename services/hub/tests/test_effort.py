from tests.conftest import drain

N = "/api/nodes/test-node"


def pending(client, node="test-node"):
    return client.get(f"/api/nodes/{node}/pending").json()


def effort_cmds(client, node="test-node"):
    return [(d["main"], d["agents"]) for d in pending(client, node) if d["cmd"] == "effort"]


def test_defaults_are_not_pushed_until_saved(client):
    assert client.get("/api/settings/effort").json() == {
        "main": "low",
        "agents": "xhigh",
        "saved": False,
    }
    client.post(f"{N}/register", json={"features": ["effort"]})
    assert effort_cmds(client) == []


def test_put_queues_to_every_host_once(client, app):
    client.post(f"{N}/register", json={"features": ["effort"]})
    client.post("/api/nodes/other/register", json={"features": ["effort"]})
    q = app.state.broker.subscribe()
    r = client.put("/api/settings/effort", json={"main": "medium"})
    assert r.status_code == 200
    body = r.json()
    assert (body["main"], body["agents"], body["saved"]) == ("medium", "xhigh", True)
    assert sorted(body["queued"]) == ["other", "test-node"]
    assert ("effort", {"main": "medium", "agents": "xhigh", "saved": True}) in drain(q)
    assert effort_cmds(client) == [("medium", "xhigh")]
    assert effort_cmds(client, "other") == [("medium", "xhigh")]
    # same levels again: nothing new queued
    assert client.put("/api/settings/effort", json={"main": "medium"}).json()["queued"] == []
    assert len(effort_cmds(client)) == 1


def test_reconnect_delivers_only_when_changed(client):
    client.put("/api/settings/effort", json={"main": "low", "agents": "high"})
    client.post(f"{N}/register", json={"features": ["effort"]})
    [d] = [d for d in pending(client) if d["cmd"] == "effort"]
    client.post(f"{N}/ack", json={"ids": [d["delivery"]]})
    client.post(f"{N}/register", json={"features": ["effort"]})  # reconnect
    assert effort_cmds(client) == []


def test_old_node_gets_levels_after_update(client):
    client.put("/api/settings/effort", json={"agents": "max"})
    client.post(f"{N}/register", json={})  # old node: no features
    assert effort_cmds(client) == []
    client.post(f"{N}/register", json={"features": ["effort"]})  # after node:update
    assert effort_cmds(client) == [("low", "max")]


def test_invalid_level_rejected(client):
    assert client.put("/api/settings/effort", json={"main": "turbo"}).status_code == 422


def test_codex_models_saved_queued_and_retained_on_effort_change(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    models = {"main": "gpt-6-luna", "agents": "gpt-6.1-sol"}
    result = client.put("/api/settings/effort", json={"codex": models})
    assert result.status_code == 200
    assert result.json()["codex"] == models
    assert client.get("/api/settings/effort").json()["codex"] == models
    assert [d for d in pending(client) if d["cmd"] == "effort"][-1]["codex"] == models
    changed = client.put("/api/settings/effort", json={"main": "medium"}).json()
    assert changed["codex"] == models and changed["main"] == "medium"
    assert (
        client.put("/api/settings/effort", json={"codex": {"main": "not-a-model"}}).status_code
        == 422
    )
