N = "/api/nodes/test-node"
H = "/api/hosts/test-node"


def setup(client):
    client.post(f"{N}/register", json={})


def new_thread(client, title):
    return client.post(f"{H}/threads", json={"title": title}).json()


def send(client, text):
    return client.post(f"{H}/messages", json={"text": text}).json()


def notify(client, html, **extra):
    return client.post(f"{N}/messages", json={"html": html, **extra}).json()


def search(client, q, **params):
    return client.get(f"{H}/search", params={"q": q, **params}).json()


def test_search_finds_messages_in_every_thread_newest_first(client):
    setup(client)
    tax = new_thread(client, "Tax")
    hub = new_thread(client, "Hub")
    a = notify(client, "Tax plan: file by May", thread=tax["id"])
    notify(client, "Hub deploy done", thread=hub["id"])
    c = send(client, "Remind me about the TAX form")
    d = notify(client, "<b>Bold</b> tax note")
    box = d["thread_id"]
    hits = search(client, "tax")
    assert [(h["id"], h["thread"], h["thread_id"]) for h in hits] == [
        (d["id"], "Inbox", box),
        (c["id"], "Inbox", box),
        (a["id"], "Tax", tax["id"]),
    ]
    assert hits[0]["direction"] == "out" and hits[1]["direction"] == "in"
    assert hits[0]["snippet"] == "Bold tax note"
    assert hits[0]["created_at"]


def test_search_ignores_tags_and_blank_queries(client):
    setup(client)
    notify(client, "<b>Bold</b> tax note")
    assert search(client, "b>") == []
    assert search(client, "<b>") == []
    assert search(client, "   ") == []
    assert client.get(f"{H}/search").status_code == 422
    assert client.get("/api/hosts/nope/search", params={"q": "x"}).status_code == 404


def test_search_snippet_and_limit(client):
    setup(client)
    long = "x" * 200 + " needle " + "y" * 200
    notify(client, long)
    notify(client, "needle again")
    [first, second] = search(client, "NEEDLE")
    assert first["snippet"] == "needle again" and second["snippet"].startswith("…")
    assert second["snippet"].endswith("…") and "needle" in second["snippet"]
    assert len(second["snippet"]) < 200
    assert len(search(client, "needle", limit=1)) == 1


def test_search_stays_in_its_assistant_and_follows_deleted_threads(client):
    setup(client)
    tax = new_thread(client, "Tax")
    a = notify(client, "tax plan", thread=tax["id"])
    client.post("/api/nodes/other-node/register", json={})
    client.post("/api/hosts/other-node/messages", json={"text": "tax elsewhere"})
    assert [h["id"] for h in search(client, "tax")] == [a["id"]]
    client.delete(f"/api/threads/{tax['id']}")
    [hit] = search(client, "tax")
    assert hit["thread"] == "Inbox" and hit["thread_id"] != tax["id"]


def search_all(client, q, **params):
    return client.get("/api/search", params={"q": q, **params}).json()


def test_search_all_spans_every_assistant_newest_first(client):
    setup(client)
    client.post("/api/nodes/other-node/register", json={})
    tax = new_thread(client, "Tax")
    a = notify(client, "tax plan", thread=tax["id"])
    b = client.post("/api/hosts/other-node/messages", json={"text": "tax elsewhere"}).json()
    c = send(client, "tax again")
    hits = search_all(client, "tax")
    assert [(h["host"], h["id"], h["thread"]) for h in hits] == [
        ("test-node", c["id"], "Inbox"),
        ("other-node", b["id"], "Inbox"),
        ("test-node", a["id"], "Tax"),
    ]


def test_search_all_leaves_out_hidden_assistants(client):
    setup(client)
    client.post("/api/nodes/other-node/register", json={})
    client.post("/api/hosts/other-node/messages", json={"text": "tax elsewhere"})
    notify(client, "tax here")
    client.put("/api/settings/hidden", json={"host": "other-node", "hidden": True})
    assert [h["host"] for h in search_all(client, "tax")] == ["test-node"]
    assert search_all(client, "   ") == []
    assert client.get("/api/search").status_code == 422


def test_per_host_hits_name_their_assistant(client):
    setup(client)
    notify(client, "tax plan")
    assert [h["host"] for h in search(client, "tax")] == ["test-node"]
