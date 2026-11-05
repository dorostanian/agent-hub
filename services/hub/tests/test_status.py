from app.schemas import REPLY_MAX
from tests.conftest import drain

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
    assert items[1] == {
        **WAITING[1],
        "due": None,
        "context": None,
        "answer": None,
        "reply": None,
        "ref": None,
        "dismissed": False,
    }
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


def test_text_reply_delivered_and_locks_item(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"waiting": WAITING})
    url = "/api/hosts/test-node/status/reply"
    body = {"item": 0, "text": WAITING[0]["text"], "reply": "  move it,\nbut keep\tthe old one  "}
    m = client.post(url, json=body).json()
    assert m["kind"] == "status_reply" and m["direction"] == "in"
    assert m["text"] == "move it, but keep the old one [re: Home bot: move to hub?]"
    [d] = client.get(f"{N}/pending").json()
    assert d["kind"] == "status_reply" and d["text"] == m["text"]
    assert host(client)["status_waiting"][0]["reply"] == "move it, but keep the old one"
    # answered once: no second reply, no tap
    assert client.post(url, json=body).status_code == 409
    tap = {"item": 0, "label": "Leave it", "text": WAITING[0]["text"]}
    assert client.post("/api/hosts/test-node/status/tap", json=tap).status_code == 409


def test_text_reply_validated(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"waiting": WAITING})
    url = "/api/hosts/test-node/status/reply"
    stale = {"item": 0, "text": "something else", "reply": "ok"}
    assert client.post(url, json=stale).status_code == 409
    long = {"item": 1, "text": WAITING[1]["text"], "reply": "x" * (REPLY_MAX + 1)}
    assert client.post(url, json=long).status_code == 422
    blank = {"item": 1, "text": WAITING[1]["text"], "reply": " \n "}
    assert client.post(url, json=blank).status_code == 422
    cross = {"origin": "https://evil.example"}
    ok = {"item": 1, "text": WAITING[1]["text"], "reply": "paid"}
    assert client.post(url, json=ok, headers=cross).status_code == 403
    assert client.get(f"{N}/pending").json() == []


def test_resent_identical_item_keeps_its_answer(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"waiting": WAITING})
    tap = {"item": 1, "label": "Paid", "text": WAITING[1]["text"]}
    client.post("/api/hosts/test-node/status/tap", json=tap)
    # the assistant resends the status before handling the tap, items reordered
    client.put(f"{N}/status", json={"waiting": [WAITING[1], WAITING[0]]})
    items = host(client)["status_waiting"]
    assert items[0]["answer"] == "Paid" and items[1]["answer"] is None
    tap["item"] = 0
    assert client.post("/api/hosts/test-node/status/tap", json=tap).status_code == 409
    assert len(client.get(f"{N}/pending").json()) == 1
    # a changed item text is a new question
    client.put(f"{N}/status", json={"waiting": [{**WAITING[1], "text": "VAT Q3: paid?"}]})
    assert host(client)["status_waiting"][0]["answer"] is None


def test_waiting_due_and_context_optional(client):
    client.post(f"{N}/register", json={})
    item = {
        "text": "VAT Q3 €22,543",
        "buttons": ["Paid"],
        "due": " 2026-10-31 ",
        "context": "from the\naccountant  mail",
    }
    assert client.put(f"{N}/status", json={"waiting": [item, WAITING[0]]}).json()["ok"]
    full, plain = host(client)["status_waiting"]
    assert full["due"] == "2026-10-31" and full["context"] == "from the accountant mail"
    assert plain["due"] is None and plain["context"] is None
    # blank means absent; too long is refused
    blank = {**item, "due": "  ", "context": ""}
    client.put(f"{N}/status", json={"waiting": [blank]})
    assert host(client)["status_waiting"][0]["due"] is None
    long_due = {**item, "due": "x" * 41}
    assert client.put(f"{N}/status", json={"waiting": [long_due]}).status_code == 422
    long_ctx = {**item, "context": "x" * 201}
    assert client.put(f"{N}/status", json={"waiting": [long_ctx]}).status_code == 422
    # answered item resent with a new deadline: same text, still answered, new due shown
    client.put(f"{N}/status", json={"waiting": [item]})
    tap = {"item": 0, "label": "Paid", "text": item["text"]}
    assert client.post("/api/hosts/test-node/status/tap", json=tap).status_code == 200
    client.put(f"{N}/status", json={"waiting": [{**item, "due": "2026-11-07"}]})
    [w] = host(client)["status_waiting"]
    assert w["answer"] == "Paid" and w["due"] == "2026-11-07"
    [d] = client.get(f"{N}/pending").json()
    assert d["text"] == "Paid [re: VAT Q3 €22,543]"


def test_dismiss_hides_item_everywhere_and_tells_assistant(client, app):
    client.post(f"{N}/register", json={})
    waiting = [{**WAITING[0], "ref": " 1458 "}, WAITING[1]]
    client.put(f"{N}/status", json={"waiting": waiting})
    assert host(client)["status_waiting"][0]["ref"] == "1458"
    q = app.state.broker.subscribe()
    url = "/api/hosts/test-node/status/dismiss"
    m = client.post(url, json={"item": 0, "text": WAITING[0]["text"]}).json()
    assert m["direction"] == "in" and m["kind"] == "dismiss"
    assert m["text"] == "dismissed [re: Home bot: move to hub?] (#1458)"
    [d] = client.get(f"{N}/pending").json()
    assert d["kind"] == "dismiss" and d["text"] == m["text"]
    # every device gets the dismissed flag, the other item stays open
    hosts = [d for e, d in drain(q) if e == "host"]
    assert [w["dismissed"] for w in hosts[-1]["status_waiting"]] == [True, False]
    assert client.post(url, json={"item": 0, "text": WAITING[0]["text"]}).status_code == 409
    # an item without ref is told by its text
    m = client.post(url, json={"item": 1, "text": WAITING[1]["text"]}).json()
    assert m["text"] == "dismissed [re: VAT Q3 €22,543 by 31 Oct]"


def test_dismissed_item_stays_dismissed_when_resent(client):
    client.post(f"{N}/register", json={})
    waiting = [{**WAITING[0], "ref": "1458"}, WAITING[1]]
    client.put(f"{N}/status", json={"waiting": waiting})
    url = "/api/hosts/test-node/status/dismiss"
    client.post(url, json={"item": 0, "text": WAITING[0]["text"]})
    client.post(url, json={"item": 1, "text": WAITING[1]["text"]})
    # resent before the assistant read the dismissal: by ref (text reworded), else by text
    reworded = {**waiting[0], "text": "Home bot: move it?"}
    new = {"text": "Renew domain", "buttons": []}
    client.put(f"{N}/status", json={"waiting": [WAITING[1], reworded, new]})
    assert [w["dismissed"] for w in host(client)["status_waiting"]] == [True, True, False]
    # a different ref is a different item, even with the same text
    client.put(f"{N}/status", json={"waiting": [{**reworded, "ref": "1500"}]})
    assert host(client)["status_waiting"][0]["dismissed"] is False


def test_dismiss_validated(client):
    client.post(f"{N}/register", json={})
    client.put(f"{N}/status", json={"waiting": WAITING})
    url = "/api/hosts/test-node/status/dismiss"
    assert client.post(url, json={"item": 0, "text": WAITING[1]["text"]}).status_code == 409
    assert client.post(url, json={"item": 9, "text": "y"}).status_code == 409
    cross = {"origin": "https://evil.example"}
    ok = {"item": 0, "text": WAITING[0]["text"]}
    assert client.post(url, json=ok, headers=cross).status_code == 403
    assert client.get(f"{N}/pending").json() == []
    # answered items can still be dismissed
    client.post("/api/hosts/test-node/status/tap", json={**ok, "label": "Leave it"})
    assert client.post(url, json=ok).status_code == 200
    long_ref = {"waiting": [{"text": "x", "ref": "1" * 41}]}
    assert client.put(f"{N}/status", json=long_ref).status_code == 422
