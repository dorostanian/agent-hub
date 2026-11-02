from app.models import Delivery


def test_provider_control_is_validated_and_expires(client, app):
    client.post(
        "/api/nodes/test-node/register",
        json={"capabilities": {"agent": "codex", "providers": ["claude", "opencode", "codex"]}},
    )
    host = client.get("/api/hosts").json()[0]
    assert host["capabilities"]["agent"] == "codex"
    url = "/api/hosts/test-node/control"
    assert client.post(url, json={"action": "provider"}).status_code == 400
    assert client.post(url, json={"action": "provider", "provider": "shell"}).status_code == 422
    response = client.post(url, json={"action": "provider", "provider": "codex"})
    assert response.status_code == 200
    with app.state.Session() as session:
        delivery = session.get(Delivery, response.json()["delivery"])
        assert delivery.payload["provider"] == "codex"
        assert delivery.payload["ttl"] == 120
        assert delivery.payload["at"]


def test_copilot_is_a_provider(client):
    client.post(
        "/api/nodes/test-node/register",
        json={"capabilities": {"agent": "copilot", "providers": ["claude", "copilot"]}},
    )
    assert client.get("/api/hosts").json()[0]["capabilities"]["agent"] == "copilot"
    url = "/api/hosts/test-node/control"
    assert client.post(url, json={"action": "provider", "provider": "copilot"}).status_code == 200
