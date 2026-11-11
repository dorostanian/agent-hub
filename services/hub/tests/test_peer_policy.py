"""Hub-wide peer policy: trusted hosts, explicit pairs, 403 for blocked pairs."""

from app.peers import allowed
from tests.conftest import drain

HOSTS = ("personal", "mondrio", "bmw", "newbie")


def setup(client):
    for h in HOSTS:
        client.post(f"/api/nodes/{h}/register", json={"description": f"{h} assistant"})


def send(client, a, b, text="hi", reply_to=None):
    return client.post(f"/api/nodes/{a}/peer", json={"to": b, "text": text, "reply_to": reply_to})


def test_allowed_rule():
    p = {"trusted": ["personal"], "allow": {"mondrio>personal": False, "bmw>newbie": True}}
    assert allowed(None, "a", "b")
    assert allowed(p, "personal", "bmw") and allowed(p, "bmw", "personal")
    assert not allowed(p, "mondrio", "personal")  # explicit wins over trusted
    assert allowed(p, "bmw", "newbie") and not allowed(p, "newbie", "bmw")
    assert not allowed(p, "mondrio", "bmw")


def test_no_row_allows_all_and_first_save_seeds_defaults(client, app):
    setup(client)
    p = client.get("/api/settings/peers").json()
    assert p["saved"] is False and p["hosts"] == sorted(HOSTS)
    assert send(client, "mondrio", "bmw").status_code == 200
    q = app.state.broker.subscribe()
    r = client.put("/api/settings/peers", json={}).json()
    assert r["saved"] and r["trusted"] == ["personal"]
    assert r["allow"] == {"mondrio>bmw": False, "bmw>mondrio": False}
    assert [e for e, _ in drain(q)] == ["peers"]
    assert send(client, "newbie", "personal").status_code == 200
    assert send(client, "personal", "newbie").status_code == 200
    for a, b in (("newbie", "mondrio"), ("mondrio", "bmw"), ("bmw", "mondrio")):
        r = send(client, a, b)
        assert r.status_code == 403
        assert r.json()["detail"] == (
            f"peer messages from {a} to {b} are blocked by hub policy; "
            "do not retry or relay, ask the user"
        )


def test_patch_trusted_and_pairs(client):
    setup(client)
    client.put("/api/settings/peers", json={})
    r = client.put(
        "/api/settings/peers",
        json={"trusted": ["personal", "bmw"], "allow": {"bmw>mondrio": None, "x>y": True}},
    ).json()
    assert r["trusted"] == ["bmw", "personal"]
    assert r["allow"] == {"mondrio>bmw": False, "x>y": True}
    assert send(client, "bmw", "mondrio").status_code == 200  # bmw trusted now
    assert send(client, "mondrio", "bmw").status_code == 403  # explicit block stays
    for bad in ({"a>a": True}, {"a": True}, {"a>b>c": False}):
        assert client.put("/api/settings/peers", json={"allow": bad}).status_code == 422


def test_reply_blocked_too(client):
    setup(client)
    asked = send(client, "mondrio", "bmw", "q").json()
    client.put("/api/settings/peers", json={})
    r = send(client, "bmw", "mondrio", "a", reply_to=asked["id"])
    assert r.status_code == 403 and "do not retry or relay" in r.text


def test_undelivered_messages_dropped_for_newly_blocked_pairs(client):
    setup(client)
    blocked = send(client, "mondrio", "bmw", "q1").json()
    kept = send(client, "personal", "bmw", "q2").json()
    assert {d["id"] for d in client.get("/api/nodes/bmw/pending").json()} == {
        blocked["id"],
        kept["id"],
    }
    r = client.put("/api/settings/peers", json={}).json()
    assert r["dropped"] == 1
    assert [d["id"] for d in client.get("/api/nodes/bmw/pending").json()] == [kept["id"]]


def test_node_peers_lists_reachable_hosts_with_direction(client):
    setup(client)
    every = client.get("/api/nodes/mondrio/peers").json()
    assert [h["name"] for h in every] == ["bmw", "newbie", "personal"]
    client.put("/api/settings/peers", json={"allow": {"newbie>mondrio": True}})
    rows = client.get("/api/nodes/mondrio/peers").json()
    assert [(h["name"], h["send"], h["receive"]) for h in rows] == [
        ("newbie", False, True),
        ("personal", True, True),
    ]
    assert rows[1]["description"] == "personal assistant" and rows[1]["online"] is True
    client.put("/api/hosts/personal/display-name", json={"display_name": "Home"})
    rows = client.get("/api/nodes/mondrio/peers").json()
    assert [(h["name"], h["display_name"]) for h in rows] == [
        ("newbie", None),
        ("personal", "Home"),
    ]
