from tests.conftest import drain


def test_defaults_are_an_empty_list(client):
    assert client.get("/api/settings/msgmenu").json() == {"items": []}


def test_put_stores_order_and_publishes(app, client):
    q = app.state.broker.subscribe()
    items = [{"action": "copy-id", "on": True}, {"action": "reply", "on": False}]
    r = client.put("/api/settings/msgmenu", json={"items": items})
    assert r.status_code == 200
    assert r.json() == {"items": items}
    assert ("msgmenu", {"items": items}) in drain(q)
    assert client.get("/api/settings/msgmenu").json() == {"items": items}
    # replaced as a whole on the next save
    client.put("/api/settings/msgmenu", json={"items": [{"action": "copy", "on": False}]})
    assert client.get("/api/settings/msgmenu").json() == {
        "items": [{"action": "copy", "on": False}]
    }


def test_duplicates_keep_the_first(client):
    items = [{"action": "reply", "on": False}, {"action": "reply", "on": True}]
    assert client.put("/api/settings/msgmenu", json={"items": items}).json() == {
        "items": [{"action": "reply", "on": False}]
    }


def test_rejects_bad_action_names_and_long_lists(client):
    bad = client.put("/api/settings/msgmenu", json={"items": [{"action": "<b>x</b>", "on": True}]})
    assert bad.status_code == 422
    many = [{"action": f"a{chr(97 + i % 26)}", "on": True} for i in range(21)]
    assert client.put("/api/settings/msgmenu", json={"items": many}).status_code == 422
