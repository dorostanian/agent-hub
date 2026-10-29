N = "/api/nodes/test-node"
WAITING = [
    {"text": "Home bot: move to hub?", "buttons": ["Move to hub", "Leave it"]},
    {"text": "VAT Q3 €22,543 by 31 Oct", "buttons": ["Paid", "Remind me tomorrow"]},
]


def host(client):
    return client.get("/api/hosts").json()[0]


def test_html_only_status_still_works_and_clears_items(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"html": "<b>Working on</b> x", "waiting": WAITING})
    assert [w["text"] for w in host(client)["status_waiting"]] == [w["text"] for w in WAITING]
    assert client.put(f"{N}/status", json={"html": "<b>Done</b><script>x</script>"}).json()
    h = host(client)
    assert h["status_html"] == "<b>Done</b>" and h["status_waiting"] == []


def test_waiting_items_stored_and_tap_delivered(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"html": "", "waiting": WAITING})
    items = host(client)["status_waiting"]
    assert items[1] == {**WAITING[1], "answer": None}
    tap = {"item": 1, "label": "Paid", "text": WAITING[1]["text"]}
    m = client.post("/api/hosts/test-node/status/tap", json=tap).json()
    assert m["direction"] == "in" and m["kind"] == "status"
    assert m["text"] == "Paid [re: VAT Q3 €22,543 by 31 Oct]"
    [d] = client.get(f"{N}/pending").json()
    assert d["cmd"] == "deliver" and d["kind"] == "status" and d["id"] == m["id"]
    assert d["text"] == "Paid [re: VAT Q3 €22,543 by 31 Oct]"
    assert host(client)["status_waiting"][1]["answer"] == "Paid"
    # one answer per item; other items still open
    assert client.post("/api/hosts/test-node/status/tap", json=tap).status_code == 409
    assert host(client)["status_waiting"][0]["answer"] is None


def test_tap_validated(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"waiting": WAITING})
    url = "/api/hosts/test-node/status/tap"
    bad_label = {"item": 0, "label": "Delete all", "text": WAITING[0]["text"]}
    assert client.post(url, json=bad_label).status_code == 400
    stale = {"item": 0, "label": "Paid", "text": WAITING[1]["text"]}
    assert client.post(url, json=stale).status_code == 409
    assert client.post(url, json={"item": 9, "label": "x", "text": "y"}).status_code == 409
    assert client.get(f"{N}/pending").json() == []
    too_many = {"waiting": [{"text": "x", "buttons": [str(i) for i in range(7)]}]}
    assert client.put(f"{N}/status", json=too_many).status_code == 422
