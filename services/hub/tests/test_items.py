from app.schemas import REPLY_MAX

N = "/api/nodes/test-node"
ITEMS = [
    {"text": "VAT Q3 €22,543", "buttons": ["Pay reminder", "Snooze"], "input": True},
    {"text": "Dentist  invoice\n€80", "buttons": ["Paid"]},
]


def notify(client, **extra):
    client.post(f"{N}/register", json={})
    return client.post(f"{N}/messages", json={"html": "📬 <b>Mail</b>", **extra}).json()


def pending(client):
    return client.get(f"{N}/pending").json()


def test_items_stored_and_returned(client):
    m = notify(client, items=ITEMS)
    assert m["items"] == [
        {**ITEMS[0], "html": "VAT Q3 €22,543", "answer": None, "reply": None},
        # one line, no input box unless asked for
        {
            "text": "Dentist invoice €80",
            "html": "Dentist invoice €80",
            "buttons": ["Paid"],
            "input": False,
            "answer": None,
            "reply": None,
        },
    ]
    [listed] = client.get("/api/hosts/test-node/messages").json()
    assert listed["items"] == m["items"]
    assert notify(client)["items"] is None


def test_item_tap_delivered_and_persisted(client, app):
    m = notify(client, items=ITEMS)
    q = app.state.broker.subscribe()
    tap = {"item": 0, "label": "Snooze", "text": "VAT Q3 €22,543"}
    r = client.post(f"/api/messages/{m['id']}/items/tap", json=tap).json()
    assert r["message"]["items"][0]["answer"] == "Snooze"
    assert r["message"]["items"][1]["answer"] is None
    sent = r["sent"]
    assert sent["direction"] == "in" and sent["kind"] == "item"
    # a reply to the message showing only the label; the assistant also gets the item text
    assert sent["text"] == "Snooze" and sent["reply_to"] == m["id"]
    [d] = pending(client)
    assert d["cmd"] == "deliver" and d["kind"] == "item" and d["id"] == sent["id"]
    assert d["text"] == "Snooze [re: VAT Q3 €22,543]" and d["reply_to"] == m["id"]
    # the answered state goes out live and survives a reload
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert any(e == "message" and p["id"] == m["id"] and p["items"][0]["answer"] for e, p in events)
    [stored, _] = client.get("/api/hosts/test-node/messages").json()
    assert stored["items"][0]["answer"] == "Snooze"
    # one answer per item
    assert client.post(f"/api/messages/{m['id']}/items/tap", json=tap).status_code == 409
    reply = {"item": 0, "text": "VAT Q3 €22,543", "reply": "x"}
    assert client.post(f"/api/messages/{m['id']}/items/reply", json=reply).status_code == 409


def test_item_reply_delivered_and_locks(client):
    m = notify(client, items=ITEMS)
    body = {"item": 0, "text": "VAT Q3 €22,543", "reply": "  paid via bunq,\n yesterday "}
    r = client.post(f"/api/messages/{m['id']}/items/reply", json=body).json()
    assert r["message"]["items"][0]["reply"] == "paid via bunq, yesterday"
    assert r["sent"]["kind"] == "item_reply"
    assert r["sent"]["text"] == "paid via bunq, yesterday" and r["sent"]["reply_to"] == m["id"]
    [d] = pending(client)
    assert d["kind"] == "item_reply"
    assert d["text"] == "paid via bunq, yesterday [re: VAT Q3 €22,543]"
    tap = {"item": 0, "label": "Snooze", "text": "VAT Q3 €22,543"}
    assert client.post(f"/api/messages/{m['id']}/items/tap", json=tap).status_code == 409


def test_long_item_reply_arrives_whole(client):
    # w9643: a pasted 2400-char code was cut at 1000 on its way to the assistant
    m = notify(client, items=ITEMS)
    code = "QUJD" * 600
    body = {"item": 0, "text": "VAT Q3 €22,543", "reply": code}
    r = client.post(f"/api/messages/{m['id']}/items/reply", json=body).json()
    assert r["message"]["items"][0]["reply"] == code and r["sent"]["text"] == code
    [d] = pending(client)
    assert d["text"] == f"{code} [re: VAT Q3 €22,543]"
    # the quoted message stays a short snippet
    assert d["reply_to"] == m["id"] and len(d["reply_text"]) <= 300
    over = {"item": 1, "text": "Dentist invoice €80", "reply": "x" * (REPLY_MAX + 1)}
    m2 = notify(client, items=[{**ITEMS[0]}, {**ITEMS[1], "input": True}])
    assert client.post(f"/api/messages/{m2['id']}/items/reply", json=over).status_code == 422
    full = {**over, "reply": "x" * REPLY_MAX}
    assert client.post(f"/api/messages/{m2['id']}/items/reply", json=full).status_code == 200


def test_item_answers_validated(client):
    m = notify(client, items=ITEMS)
    url = f"/api/messages/{m['id']}/items"
    bad_label = {"item": 0, "label": "Delete all", "text": "VAT Q3 €22,543"}
    assert client.post(f"{url}/tap", json=bad_label).status_code == 400
    stale = {"item": 1, "label": "Paid", "text": "VAT Q3 €22,543"}
    assert client.post(f"{url}/tap", json=stale).status_code == 409
    assert client.post(f"{url}/tap", json={"item": 9, "label": "x", "text": "y"}).status_code == 409
    no_box = {"item": 1, "text": "Dentist invoice €80", "reply": "hi"}
    assert client.post(f"{url}/reply", json=no_box).status_code == 400
    blank = {"item": 0, "text": "VAT Q3 €22,543", "reply": " \n "}
    assert client.post(f"{url}/reply", json=blank).status_code == 422
    plain = notify(client)
    tap = {"item": 0, "label": "Paid", "text": "x"}
    assert client.post(f"/api/messages/{plain['id']}/items/tap", json=tap).status_code == 409
    assert client.post("/api/messages/999/items/tap", json=tap).status_code == 404
    # a message the user sent has no items to answer
    mine = client.post("/api/hosts/test-node/messages", json={"text": "hi"}).json()
    assert client.post(f"/api/messages/{mine['id']}/items/tap", json=tap).status_code == 404
    assert [d["kind"] for d in pending(client)] == ["text"]  # only the typed "hi"
    too_many = [{"text": "x", "buttons": [str(i) for i in range(7)]}]
    assert client.post(f"{N}/messages", json={"items": too_many}).status_code == 422
    assert client.post(f"{N}/messages", json={"items": [{"text": ""}]}).status_code == 422
