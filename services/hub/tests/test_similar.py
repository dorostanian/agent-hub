from app.similar import Doc, common_name, groups, tokens

H = "/api/hosts/test-node"
N = "/api/nodes/test-node"


def test_tokens_drop_stop_words_numbers_and_plurals():
    assert tokens("The threads of #600 and the Entries, in Agent-hub") == [
        "thread",
        "entry",
        "agent",
        "hub",
    ]


def test_common_name_is_what_every_title_shares_else_the_top_terms():
    assert common_name(["Betabrain Jira tickets", "Jira tickets"], []) == "Jira tickets"
    assert common_name(["Home and car", "Home dashboard"], []) == "Home"
    assert common_name(["Wiz CVE fix #600", "Betabrain Wiz scans"], []) == "Wiz"
    assert common_name(["Morning brief", "Check-in"], ["mail", "calendar"]) == "Mail calendar"


def test_groups_similar_threads_with_a_common_name_and_leaves_the_rest():
    docs = [
        Doc(1, "Tax return 2025", "income tax return box 3 savings deadline accountant"),
        Doc(2, "Car lease", "lease contract car monthly fee BMW dealer"),
        Doc(3, "Tax return docs", "accountant asked for box 3 savings statements, tax deadline"),
        Doc(4, "Hub deploy", "caddy tailscale serve restart the hub node"),
        Doc(5, "Garden", "lawn mower and hedge"),
    ]
    [g] = groups(docs)
    assert (g["title"], g["ids"]) == ("Tax return", [1, 3])
    assert g["score"] > 0.3 and {"tax", "accountant"} <= {t.casefold() for t in g["terms"]}
    # nothing alike: no groups; one thread or none: nothing to compare
    assert groups([docs[1], docs[3], docs[4]]) == []
    assert groups(docs[:1]) == groups([]) == []


def test_groups_join_three_on_one_topic_and_keep_two_topics_apart():
    docs = [
        Doc(1, "Trader alerts", "btc strategy signal stop reverse walk-forward"),
        Doc(2, "Trader research", "walk-forward btc strategy backtest signal"),
        Doc(3, "Trader UI", "btc strategy signal walk-forward chart pane toggle"),
        Doc(4, "VAT Q3", "vat return belastingdienst invoice amount"),
        Doc(5, "VAT Q4", "vat return invoice amount accountant"),
    ]
    out = groups(docs)
    assert sorted((g["title"], g["ids"]) for g in out) == [("Trader", [1, 2, 3]), ("VAT", [4, 5])]
    # most alike first
    assert out[0]["score"] >= out[1]["score"]
    assert out == groups(list(reversed(docs)))


def test_a_shared_title_word_and_a_term_or_two_are_not_enough():
    # like Agent tickets and Agent hub on the live hub: one title word, little else
    docs = [
        Doc(1, "Agent tickets", "linear ticket review comment policy renewal quote demo index"),
        Doc(2, "Agent hub", "hub update node restart rules ui composer index linear"),
        Doc(3, "Car lease", "lease contract car monthly fee dealer"),
        Doc(4, "Garden", "lawn mower and hedge"),
    ]
    assert groups(docs) == []
    [g] = groups(docs, threshold=0.15)
    assert g["ids"] == [1, 2] and 0.15 <= g["score"] < 0.18


def setup(client):
    client.post(f"{N}/register", json={})


def new_thread(client, title):
    return client.post(f"{H}/threads", json={"title": title}).json()


def send(client, text, thread_id):
    return client.post(f"{H}/messages", json={"text": text, "thread_id": thread_id}).json()


def test_similar_endpoint_reads_titles_pins_notes_and_messages(client):
    setup(client)
    a, b, c = (new_thread(client, t) for t in ("Tax return 2025", "Car lease", "Accountant"))
    send(client, "income tax return box 3 savings", a["id"])
    send(client, "lease contract monthly fee", b["id"])
    # c only matches through its pin (title and text) and note
    pin = {"title": "tax return", "text": "box 3 savings"}
    client.post(f"/api/threads/{c['id']}/pins", json=pin)
    client.put(f"{N}/threads/{c['id']}/note", json={"note": "income tax savings deadline"})
    [g] = client.get(f"{H}/threads/similar").json()
    assert g["ids"] == [a["id"], c["id"]] and g["title"]
    assert set(g) == {"title", "score", "terms", "ids"}
    assert client.get("/api/hosts/nobody/threads/similar").status_code == 404


def test_merge_group_into_a_new_thread_moves_everything(client, app):
    setup(client)
    a, b, c = (new_thread(client, t) for t in ("Tax return 2025", "Tax return docs", "Car"))
    m1 = send(client, "q1", a["id"])
    m2, m3 = send(client, "q2", b["id"]), send(client, "q3", b["id"])
    client.post(f"/api/threads/{b['id']}/pins", json={"text": "b pin"})
    client.put(f"{N}/threads/{b['id']}/note", json={"note": "b note"})
    r = client.post(
        f"{H}/threads/merge", json={"title": " Tax  return ", "ids": [a["id"], b["id"]]}
    )
    out = r.json()
    assert r.status_code == 200
    assert (out["title"], out["count"], out["moved"], out["created"]) == ("Tax return", 3, 3, True)
    # the biggest goes first, so the new thread takes its pins and note
    assert sorted(out["merged"]) == sorted([a["id"], b["id"]])
    assert [p["text"] for p in out["pins"]] == ["b pin"]
    assert client.get(f"{N}/threads/{out['id']}/context").json()["note"] == "b note"
    listed = client.get(f"{H}/messages", params={"thread": out["id"]}).json()
    assert [m["id"] for m in listed] == [m1["id"], m2["id"], m3["id"]]
    assert {t["title"] for t in client.get(f"{H}/threads").json()} == {"Tax return", "Car"}
    assert c["id"] in [t["id"] for t in client.get(f"{H}/threads").json()]


def test_merge_group_reuses_a_thread_with_that_title(client):
    setup(client)
    a, b, c = (new_thread(client, t) for t in ("Jira tickets", "Betabrain Jira tickets", "Car"))
    send(client, "x", b["id"])
    # one of the picked threads (any case) stays and takes the others
    out = client.post(
        f"{H}/threads/merge", json={"title": "jira TICKETS", "ids": [a["id"], b["id"]]}
    )
    out = out.json()
    assert (out["id"], out["title"], out["moved"], out["created"]) == (
        a["id"],
        "Jira tickets",
        1,
        False,
    )
    assert out["merged"] == [b["id"]]
    # or another existing thread
    d = new_thread(client, "Garage")
    out = client.post(f"{H}/threads/merge", json={"title": "Car", "ids": [d["id"]]}).json()
    assert (out["id"], out["merged"], out["created"]) == (c["id"], [d["id"]], False)


def test_merge_group_checks_every_thread_before_moving_any(client):
    setup(client)
    a, b = new_thread(client, "Tax"), new_thread(client, "Car")
    send(client, "x", a["id"])
    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    r = client.post(f"{H}/threads/merge", json={"title": "Both", "ids": [a["id"], theirs["id"]]})
    assert r.status_code == 404
    titles = {t["title"] for t in client.get(f"{H}/threads").json()}
    assert titles == {"Tax", "Car"}
    # only the target itself: nothing to merge
    r = client.post(f"{H}/threads/merge", json={"title": "car", "ids": [b["id"]]})
    assert r.status_code == 400
    for bad in ({"title": "", "ids": [a["id"]]}, {"title": "X", "ids": []}):
        assert client.post(f"{H}/threads/merge", json=bad).status_code == 422
