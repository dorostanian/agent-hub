from datetime import UTC, datetime, timedelta

from tests.conftest import drain

N = "/api/nodes/test-node"


def notify(client, **extra):
    client.post(f"{N}/register", json={})
    return client.post(f"{N}/messages", json={"html": "Prod <b>down</b>", **extra}).json()


def bell(client) -> list[int]:
    [h] = client.get("/api/hosts").json()
    return [m["id"] for m in h["actions"]]


def test_action_and_due_stored_and_in_bell(client):
    plain = notify(client, buttons=[["Yes", "No"]])
    assert plain["action"] is False and plain["due"] is None and plain["done_at"] is None
    m = notify(client, action=True, due="2099-10-31T17:00:00+01:00")
    assert m["action"] is True and m["due"] == "2099-10-31T16:00:00Z"
    # inline questions never feed the bell
    assert bell(client) == [m["id"]]
    [listed] = [x for x in client.get("/api/hosts/test-node/messages").json() if x["id"] == m["id"]]
    assert listed["due"] == m["due"]


def test_due_ignored_without_action(client):
    assert notify(client, due="2099-10-31T17:00:00Z")["due"] is None


def test_past_due_leaves_bell(client):
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    notify(client, action=True, due=past)
    assert bell(client) == []


def test_button_answer_closes_action(client, app):
    m = notify(client, action=True, buttons=[["Restart", "Ignore"]])
    q = app.state.broker.subscribe()
    client.post(f"/api/messages/{m['id']}/answer", json={"type": "button", "value": "Ignore"})
    assert bell(client) == []
    events = drain(q)
    closed = [d for e, d in events if e == "message" and d["id"] == m["id"] and d["done_at"]]
    assert closed
    assert any(e == "host" and d["actions"] == [] for e, d in events)


def test_reply_closes_action(client):
    m = notify(client, action=True)
    other = notify(client, action=True)
    client.post("/api/hosts/test-node/messages", json={"text": "on it", "reply_to": m["id"]})
    assert bell(client) == [other["id"]]


def test_items_close_action_when_all_answered(client):
    items = [{"text": "A", "buttons": ["Ok"]}, {"text": "B", "buttons": ["Ok"]}]
    m = notify(client, action=True, items=items)
    tap = {"item": 0, "label": "Ok", "text": "A"}
    client.post(f"/api/messages/{m['id']}/items/tap", json=tap)
    assert bell(client) == [m["id"]]
    client.post(f"/api/messages/{m['id']}/items/tap", json={**tap, "item": 1, "text": "B"})
    assert bell(client) == []


def test_done_marks_alert_seen(client):
    m = notify(client, action=True)
    r = client.post(f"/api/messages/{m['id']}/done").json()
    assert r["done_at"] and bell(client) == []
    # again is harmless; non-action messages have no done
    assert client.post(f"/api/messages/{m['id']}/done").status_code == 200
    plain = notify(client)
    assert client.post(f"/api/messages/{plain['id']}/done").status_code == 404


def test_dismiss_action_with_buttons(client, app):
    m = notify(client, action=True, buttons=[["Restart", "Ignore"]])
    other = notify(client, action=True)
    q = app.state.broker.subscribe()
    assert client.post(f"/api/messages/{m['id']}/done").status_code == 200
    assert bell(client) == [other["id"]]
    hosts = [d for e, d in drain(q) if e == "host"]
    assert hosts and [a["id"] for a in hosts[-1]["actions"]] == [other["id"]]
    # still answerable in the chat after leaving the bell
    r = client.post(f"/api/messages/{m['id']}/answer", json={"type": "button", "value": "Ignore"})
    assert r.status_code == 200 and bell(client) == [other["id"]]


def test_node_closes_own_action(client):
    m = notify(client, action=True)
    other = notify(client, action=True)
    r = client.post(f"{N}/messages/{m['id']}/done")
    assert r.status_code == 200 and r.json()["done_at"] and bell(client) == [other["id"]]
    assert client.post(f"{N}/messages/{m['id']}/done").status_code == 200
    assert client.post(f"{N}/messages/{notify(client)['id']}/done").status_code == 404
    # another node cannot close it
    client.post("/api/nodes/other-node/register", json={})
    assert client.post(f"/api/nodes/other-node/messages/{other['id']}/done").status_code == 404


def test_waiting_copy_of_an_action_ask_is_hidden(client):
    """w9019: an ask sent as an --action and repeated in hub-status --waiting showed twice in
    Needs you (the action card with its amber edge, the waiting card without). The action is the
    ask's one card: a waiting item that names it (ref) or repeats one of its items is hidden."""
    ask = {"text": "Queue  #10178 now?", "buttons": ["Queue", "Wait"], "input": True}
    m = notify(client, action=True, items=[ask])
    other = notify(client, action=True, buttons=[["Yes", "No"]])
    waiting = [
        {"text": "Queue #10178 now?", "buttons": ["Queue", "Wait"]},
        {"text": "Restart prod: yes or no", "buttons": ["Yes", "No"], "ref": f"#w{other['id']}"},
        {"text": "VAT Q3 by 31 Oct", "buttons": ["Paid"], "ref": "1458"},
    ]
    client.put(f"{N}/status", json={"html": "", "waiting": waiting})
    items = client.get("/api/hosts").json()[0]["status_waiting"]
    assert [w["dismissed"] for w in items] == [True, True, False]
    # closed on the action: its copy stays hidden, not left behind as an open card
    client.post(f"{N}/messages/{other['id']}/done")
    assert bell(client) == [m["id"]]
    items = client.get("/api/hosts").json()[0]["status_waiting"]
    assert [w["dismissed"] for w in items] == [True, True, False]
