from tests.conftest import drain

N = "/api/nodes/test-node"
H = "/api/hosts/test-node"


def setup(client):
    client.post(f"{N}/register", json={})


def pending(client):
    return client.get(f"{N}/pending").json()


def ack_all(client):
    client.post(f"{N}/ack", json={"ids": [d["delivery"] for d in pending(client)]})


def new_thread(client, title):
    return client.post(f"{H}/threads", json={"title": title}).json()


def send(client, text="hi", **extra):
    return client.post(f"{H}/messages", json={"text": text, **extra}).json()


def notify(client, html="ok", **extra):
    return client.post(f"{N}/messages", json={"html": html, **extra}).json()


def test_create_list_and_rename(client, app):
    setup(client)
    q = app.state.broker.subscribe()
    tax = new_thread(client, "  Tax\n return ")
    assert tax["title"] == "Tax return" and tax["count"] == 0 and tax["last_id"] is None
    [(event, data)] = drain(q)
    assert event == "threads" and data["host"] == "test-node" and data["threads"][0] == tax
    # the same title (any case) is the same thread, and nothing is published
    assert new_thread(client, "TAX RETURN")["id"] == tax["id"]
    assert drain(q) == []
    hub = new_thread(client, "Hub [threads]")
    assert hub["title"] == "Hub (threads)"
    assert len(new_thread(client, "x" * 100)["title"]) == 60
    # an empty thread counts from its creation; one with messages from its latest message
    notify(client, thread=tax["id"])
    assert [t["title"] for t in client.get(f"{H}/threads").json()] == [
        "Tax return",
        "x" * 60,
        "Hub (threads)",
    ]
    listed = client.get(f"{H}/threads").json()[0]
    assert listed["count"] == 1 and listed["last_id"] == listed["last_out_id"]

    r = client.put(f"/api/threads/{hub['id']}", json={"title": "Agent hub"})
    assert r.status_code == 200 and r.json()["title"] == "Agent hub"
    assert any(e == "threads" for e, _ in drain(q))
    assert client.put(f"/api/threads/{hub['id']}", json={"title": "agent HUB"}).status_code == 200
    assert client.put(f"/api/threads/{hub['id']}", json={"title": "tax RETURN"}).status_code == 409
    assert client.put(f"/api/threads/{hub['id']}", json={"title": "  "}).status_code == 422
    assert client.put(f"/api/threads/{hub['id']}", json={"title": ""}).status_code == 422
    assert client.put("/api/threads/999", json={"title": "x"}).status_code == 404
    assert client.post(f"{H}/threads", json={"title": " \n "}).status_code == 422


def test_send_in_thread_and_unsorted_delivery(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    sent = send(client, "the VAT one", thread_id=tax["id"])
    assert sent["thread_id"] == tax["id"]
    [d] = pending(client)
    assert d["thread"] == {"id": tax["id"], "title": "Tax return"} and "threads" not in d
    ack_all(client)

    for i in range(11):
        new_thread(client, f"Topic {i} with a rather long title here")
    loose = send(client, "something new")
    assert loose["thread_id"] is None
    [d] = pending(client)
    assert "thread" not in d and len(d["threads"]) == 10
    assert d["threads"][0]["title"] == "Topic 10 with a rather long ti"
    assert all(len(t["title"]) <= 30 for t in d["threads"])
    # the thread with a message is older than the ten new empty ones
    assert tax["id"] not in [t["id"] for t in d["threads"]]
    ack_all(client)

    # slash commands, commands and button answers never ask to sort
    send(client, "/compact")
    client.put(f"{H}/commands", json={"commands": [{"name": "checkin", "text": "[scheduled] x"}]})
    client.post(f"{H}/commands/checkin/run", json={})
    q = notify(client, "Deploy?", buttons=[["Yes", "No"]])
    client.post(f"/api/messages/{q['id']}/answer", json={"type": "button", "value": "Yes"})
    for d in pending(client):
        assert "thread" not in d and "threads" not in d
    # an unknown thread is not found
    assert client.post(f"{H}/messages", json={"text": "x", "thread_id": 999}).status_code == 404


def test_unsorted_without_threads_gets_empty_list(client):
    setup(client)
    send(client, "first ever")
    [d] = pending(client)
    assert d["threads"] == []


def test_replies_answers_and_taps_inherit_the_thread(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    q = notify(client, "Pay VAT?", thread=tax["id"], buttons=[["Yes", "No"]])
    assert q["thread_id"] == tax["id"]
    reply = send(client, "which amount?", reply_to=q["id"])
    assert reply["thread_id"] == tax["id"]
    r = client.post(f"/api/messages/{q['id']}/answer", json={"type": "button", "value": "No"})
    assert r.json()["sent"]["thread_id"] == tax["id"]
    items = [{"text": "VAT Q3", "buttons": ["Paid"], "input": True}]
    m = notify(client, "Mail", thread=tax["id"], items=items)
    tap = {"item": 0, "label": "Paid", "text": "VAT Q3"}
    r = client.post(f"/api/messages/{m['id']}/items/tap", json=tap).json()
    assert r["sent"]["thread_id"] == tax["id"]
    m2 = notify(client, "Mail 2", thread=tax["id"], items=items)
    body = {"item": 0, "text": "VAT Q3", "reply": "done"}
    r = client.post(f"/api/messages/{m2['id']}/items/reply", json=body).json()
    assert r["sent"]["thread_id"] == tax["id"]
    for d in pending(client):
        assert d["thread"] == {"id": tax["id"], "title": "Tax return"}
    # the assistant's reply follows the message it answers
    assert notify(client, reply_to=reply["id"])["thread_id"] == tax["id"]


def test_voice_and_photos_with_thread(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    files = {"file": ("v.webm", b"abc", "audio/webm")}
    v = client.post(f"{H}/voice", files=files, data={"thread_id": str(tax["id"])}).json()
    assert v["thread_id"] == tax["id"]
    photo = {"files": ("p.png", b"\x89PNG", "image/png")}
    p = client.post(f"{H}/photos", files=photo, data={"thread_id": str(tax["id"])}).json()
    assert p["thread_id"] == tax["id"]
    loose = client.post(f"{H}/voice", files=files).json()
    assert loose["thread_id"] is None
    d = pending(client)
    assert [x.get("thread", {}).get("id") for x in d] == [tax["id"], tax["id"], None]
    assert d[2]["cmd"] == "voice" and d[2]["threads"][0]["id"] == tax["id"]
    bad = client.post(f"{H}/voice", files=files, data={"thread_id": "999"})
    assert bad.status_code == 404


def test_notify_thread_choices(client, app):
    setup(client)
    tax = new_thread(client, "Tax return")
    assert notify(client, thread=tax["id"])["thread_id"] == tax["id"]
    # a title finds the thread ignoring case, or creates it
    assert notify(client, thread_title="tax RETURN")["thread_id"] == tax["id"]
    car = notify(client, thread_title="Car lease")["thread_id"]
    assert car not in (None, tax["id"])
    assert [t["title"] for t in client.get(f"{H}/threads").json()] == ["Car lease", "Tax return"]
    assert notify(client)["thread_id"] is None
    assert client.post(f"{N}/messages", json={"html": "x", "thread": 999}).status_code == 404
    # another host's thread
    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert (
        client.post(f"{N}/messages", json={"html": "x", "thread": theirs["id"]}).status_code == 404
    )


def test_notify_sorts_the_unsorted_message_it_answers(client, app):
    setup(client)
    asked = send(client, "renew the car lease?")
    tap_q = notify(client, "Which car?", reply_to=asked["id"], buttons=[["A", "B"]])
    tap = client.post(
        f"/api/messages/{tap_q['id']}/answer", json={"type": "button", "value": "A"}
    ).json()["sent"]
    q = app.state.broker.subscribe()
    m = notify(client, "on it", reply_to=asked["id"], thread_title="Car lease")
    car = m["thread_id"]
    events = drain(q)
    moved = {d["id"] for e, d in events if e == "message" and d["thread_id"] == car}
    # the question, its reply chain (the button and its answer) and the new reply
    assert moved == {asked["id"], tap_q["id"], tap["id"], m["id"]}
    [threads] = [d for e, d in events if e == "threads"]
    assert threads["threads"][0]["count"] == 4
    later = notify(client, "done", reply_to=tap["id"])
    assert later["thread_id"] == car


def test_notify_never_moves_a_placed_message(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    placed = send(client, "about the car", thread_id=tax["id"])
    m = notify(client, "split off", reply_to=placed["id"], thread_title="Car lease")
    assert m["thread_id"] != tax["id"]
    msgs = {x["id"]: x for x in client.get(f"{H}/messages").json()}
    assert msgs[placed["id"]]["thread_id"] == tax["id"]


def test_notify_files_by_its_bold_title(client):
    setup(client)
    update = new_thread(client, "Update")
    check = new_thread(client, "Check")
    checkin = new_thread(client, "check-in")
    # the opening bold title names a thread: ignoring case, at a word boundary, longest wins
    assert notify(client, "📋 <b>Update</b> • all quiet")["thread_id"] == update["id"]
    assert notify(client, "⏰ <b>Check-in 20:00</b> • due")["thread_id"] == checkin["id"]
    assert notify(client, "<b>Check: disk</b>")["thread_id"] == check["id"]
    # no match: another word, a bold word later on, no bold title
    assert notify(client, "📋 <b>Updates</b>")["thread_id"] is None
    assert notify(client, "Done, see <b>Update</b>")["thread_id"] is None
    assert notify(client, "Update done")["thread_id"] is None
    # the unsorted message it answers moves along; a thread to follow or --thread wins
    asked = send(client, "/update")
    m = notify(client, "📋 <b>Update</b>", reply_to=asked["id"])
    assert m["thread_id"] == update["id"]
    msgs = {x["id"]: x for x in client.get(f"{H}/messages").json()}
    assert msgs[asked["id"]]["thread_id"] == update["id"]
    assert notify(client, "<b>Check</b>", reply_to=asked["id"])["thread_id"] == update["id"]
    assert notify(client, "<b>Check</b>", thread=update["id"])["thread_id"] == update["id"]


def test_user_moves_a_message_with_its_chain(client, app):
    setup(client)
    tax = new_thread(client, "Tax return")
    car = new_thread(client, "Car lease")
    asked = send(client, "question")
    answer = notify(client, "answer", reply_to=asked["id"])
    follow = send(client, "follow-up", reply_to=answer["id"])
    elsewhere = send(client, "other", reply_to=asked["id"], thread_id=car["id"])
    q = app.state.broker.subscribe()
    r = client.put(f"/api/messages/{asked['id']}/thread", json={"thread_id": tax["id"]})
    assert r.status_code == 200
    assert r.json()["moved"] == [asked["id"], answer["id"], follow["id"]]
    events = drain(q)
    assert [d["id"] for e, d in events if e == "message"] == r.json()["moved"]
    assert events[-1][0] == "threads"
    msgs = {x["id"]: x["thread_id"] for x in client.get(f"{H}/messages").json()}
    assert msgs[elsewhere["id"]] == car["id"]
    # the reply moves to another thread alone, then everything back to Unsorted
    r = client.put(f"/api/messages/{follow['id']}/thread", json={"thread_id": car["id"]})
    assert r.json()["moved"] == [follow["id"]]
    r = client.put(f"/api/messages/{asked['id']}/thread", json={"thread_id": None})
    assert r.json()["moved"] == [asked["id"], answer["id"]]
    assert client.put(f"/api/messages/{asked['id']}/thread", json={"thread_id": None}).json() == {
        "moved": []
    }
    assert client.put("/api/messages/999/thread", json={"thread_id": None}).status_code == 404
    bad = client.put(f"/api/messages/{asked['id']}/thread", json={"thread_id": 999})
    assert bad.status_code == 404


def test_delete_thread_unsorts_its_messages(client, app):
    setup(client)
    tax = new_thread(client, "Tax return")
    m = notify(client, thread=tax["id"])
    q = app.state.broker.subscribe()
    assert client.delete(f"/api/threads/{tax['id']}").json() == {"ok": True, "moved": 1}
    events = drain(q)
    assert ("message", {**m, "thread_id": None}) in events
    assert events[-1] == ("threads", {"host": "test-node", "threads": []})
    assert client.delete(f"/api/threads/{tax['id']}").status_code == 404


def test_delete_thread_with_its_messages(client, app):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    ack_all(client)
    voice = {"file": ("v.webm", b"abc", "audio/webm")}
    v = client.post(f"{H}/voice", files=voice, data={"thread_id": str(tax["id"])}).json()
    photo = {"files": ("p.png", b"\x89PNG", "image/png")}
    p = client.post(f"{H}/photos", files=photo, data={"thread_id": str(tax["id"])}).json()
    asked = notify(client, "pay?", thread=tax["id"], action=True, buttons=[["Paid"]])
    pdf = {"file": ("a.pdf", b"%PDF", "application/pdf")}
    asked = client.post(f"{N}/messages/{asked['id']}/files", files=pdf).json()
    keep = send(client, "lease", thread_id=car["id"])
    keep_photo = client.post(f"{H}/photos", files=photo, data={"thread_id": str(car["id"])}).json()
    tts = app.state.speech.dir
    tts.mkdir(parents=True, exist_ok=True)
    (tts / f"{asked['id']}-Kore-x.wav").write_bytes(b"w")
    (tts / f"{keep['id']}-Kore-x.wav").write_bytes(b"w")
    media = app.state.media_dir
    gone = [v["audio_url"], p["images"][0], asked["files"][0]["url"]]
    assert all((media / u.split("/")[-1]).is_file() for u in gone)
    assert client.get(f"{H}/messages").json()[-1]["id"] == keep_photo["id"]
    assert [m["id"] for m in client.get("/api/hosts").json()[0]["actions"]] == [asked["id"]]

    q = app.state.broker.subscribe()
    r = client.delete(f"/api/threads/{tax['id']}", params={"messages": "true"})
    assert r.json() == {"ok": True, "deleted": 3}
    events = drain(q)
    ids = [v["id"], p["id"], asked["id"]]
    assert events[0] == (
        "messages_deleted",
        {"host": "test-node", "thread_id": tax["id"], "ids": ids},
    )
    assert [e for e, _ in events[1:]] == ["threads", "host"]
    assert [t["id"] for t in events[1][1]["threads"]] == [car["id"]]
    assert events[2][1]["actions"] == []
    left = client.get(f"{H}/messages").json()
    assert [m["id"] for m in left] == [keep["id"], keep_photo["id"]]
    assert not any((media / u.split("/")[-1]).exists() for u in gone)
    assert (media / keep_photo["images"][0].split("/")[-1]).is_file()
    assert sorted(x.name for x in tts.iterdir()) == [f"{keep['id']}-Kore-x.wav"]
    # the node never gets the deleted messages it had not picked up yet; the others still come
    assert [d["id"] for d in pending(client)] == [keep["id"], keep_photo["id"]]
    again = client.delete(f"/api/threads/{tax['id']}", params={"messages": "true"})
    assert again.status_code == 404


def test_merge_thread_moves_messages_and_deletes_it(client, app):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    a = send(client, "q", thread_id=tax["id"])
    b = notify(client, "answer", reply_to=a["id"])
    c = send(client, "lease", thread_id=car["id"])
    q = app.state.broker.subscribe()
    r = client.post(f"/api/threads/{tax['id']}/merge", json={"into": car["id"]}).json()
    assert (r["id"], r["title"], r["count"], r["moved"]) == (car["id"], "Car lease", 3, 2)
    events = drain(q)
    moved = [d["id"] for e, d in events if e == "message" and d["thread_id"] == car["id"]]
    assert moved == [a["id"], b["id"]]
    assert [t["id"] for t in events[-1][1]["threads"]] == [car["id"]]
    listed = client.get(f"{H}/messages", params={"thread": car["id"]}).json()
    assert [m["id"] for m in listed] == [a["id"], b["id"], c["id"]]
    assert (
        client.post(f"/api/threads/{tax['id']}/merge", json={"into": car["id"]}).status_code == 404
    )
    self_merge = client.post(f"/api/threads/{car['id']}/merge", json={"into": car["id"]})
    assert self_merge.status_code == 400
    # another host's thread is never a target
    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    r = client.post(f"/api/threads/{car['id']}/merge", json={"into": theirs["id"]})
    assert r.status_code == 404


def test_node_merges_threads(client):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    send(client, "q", thread_id=tax["id"])
    r = client.post(f"{N}/threads/{tax['id']}/merge", json={"into": car["id"]}).json()
    assert (r["id"], r["count"], r["moved"]) == (car["id"], 1, 1)
    assert [t["id"] for t in client.get(f"{N}/threads").json()] == [car["id"]]
    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert (
        client.post(f"{N}/threads/{theirs['id']}/merge", json={"into": car["id"]}).status_code
        == 404
    )


def test_node_threads_assign_and_unsorted(client):
    setup(client)
    a = send(client, "<b>first</b>\n  line")
    b = notify(client, "reply " + "y" * 400, reply_to=a["id"])
    c = send(client, "second")
    tax = new_thread(client, "Tax return")
    placed = send(client, "placed", thread_id=tax["id"])

    rows = client.get(f"{N}/threads/unsorted").json()
    assert [r["id"] for r in rows] == [a["id"], b["id"], c["id"]]
    assert rows[0] == {
        "id": a["id"],
        "direction": "in",
        "kind": "text",
        "reply_to": None,
        "peer": None,
        "created_at": a["created_at"],
        "text": "first line",
    }
    assert rows[1]["reply_to"] == a["id"] and len(rows[1]["text"]) == 300
    page = client.get(f"{N}/threads/unsorted", params={"after": a["id"], "limit": 1}).json()
    assert [r["id"] for r in page] == [b["id"]]

    r = client.post(f"{N}/threads", json={"title": "Hub work", "ids": [a["id"], b["id"], 999]})
    hub = r.json()
    assert hub["title"] == "Hub work" and hub["count"] == 2
    assert hub["moved"] == [a["id"], b["id"]] and hub["skipped"] == [999]
    # the same title reuses the thread; only Unsorted messages move
    r = client.post(f"{N}/threads/{hub['id']}/messages", json={"ids": [c["id"], placed["id"]]})
    assert r.json() == {"moved": [c["id"]], "skipped": [placed["id"]]}
    assert client.post(f"{N}/threads", json={"title": "hub WORK"}).json()["id"] == hub["id"]
    assert client.get(f"{N}/threads/unsorted").json() == []
    listed = client.get(f"{N}/threads").json()
    # "placed" is the latest message
    assert [(t["title"], t["count"]) for t in listed] == [("Tax return", 1), ("Hub work", 3)]
    bad = client.post(f"{N}/threads/999/messages", json={"ids": [a["id"]]})
    assert bad.status_code == 404


def test_message_filters(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    ids = []
    for i in range(4):
        ids.append(send(client, f"t{i}", thread_id=tax["id"])["id"])
        ids.append(send(client, f"u{i}")["id"])

    def listed(**params):
        return [m["text"] for m in client.get(f"{H}/messages", params=params).json()]

    assert listed(thread=tax["id"]) == ["t0", "t1", "t2", "t3"]
    assert listed(thread="none") == ["u0", "u1", "u2", "u3"]
    assert listed(thread="none", before=ids[5], limit=2) == ["u0", "u1"]
    assert listed(thread=tax["id"], before=ids[6], limit=10) == ["t0", "t1", "t2"]
    assert len(listed()) == 8
    assert client.get(f"{H}/messages", params={"thread": "x"}).status_code == 422


def test_node_thread_note_and_context(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    first = send(client, "<b>file</b> the\n  VAT one", thread_id=tax["id"])
    notify(client, "on it " + "y" * 300, reply_to=first["id"])
    send(client, "elsewhere")
    last = send(client, "and the car?", thread_id=tax["id"])

    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"before": last["id"]}).json()
    assert (ctx["id"], ctx["title"], ctx["note"]) == (tax["id"], "Tax return", "")
    msgs = ctx["messages"]
    assert [(m["direction"], m["text"][:12]) for m in msgs] == [
        ("in", "file the VAT"),
        ("out", "on it yyyyyy"),
    ]
    assert msgs[0]["created_at"] == first["created_at"] and msgs[0]["kind"] == "text"
    assert len(msgs[1]["text"]) == 200 and msgs[1]["text"].endswith("…")
    # latest first by limit, still oldest first; 0 = up to the newest
    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"limit": 2}).json()
    assert [m["text"] for m in ctx["messages"]][1] == "and the car?"

    r = client.put(f"{N}/threads/{tax['id']}/note", json={"note": "  Decided: file in May. "})
    assert r.json() == {"id": tax["id"], "title": "Tax return", "note": "Decided: file in May."}
    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"limit": 0}).json()
    assert ctx["note"] == "Decided: file in May." and ctx["messages"] == []
    assert client.put(f"{N}/threads/{tax['id']}/note", json={"note": "x" * 601}).status_code == 422
    client.put(f"{N}/threads/{tax['id']}/note", json={"note": ""})
    assert client.get(f"{N}/threads/{tax['id']}/context").json()["note"] == ""

    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert client.get(f"{N}/threads/{theirs['id']}/context").status_code == 404
    assert client.put(f"{N}/threads/{theirs['id']}/note", json={"note": "x"}).status_code == 404


def test_user_pins_edits_and_unpins(client, app):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    assert (tax["pin"], tax["pin_by"], tax["pin_msg"], tax["pin_at"]) == ("", "", None, None)
    m = notify(
        client, "<b>Decided</b>: file in May<br>\n\n\n<i>accountant</i> W-J", thread=tax["id"]
    )
    q = app.state.broker.subscribe()
    r = client.put(f"/api/threads/{tax['id']}/pin", json={"message_id": m["id"]})
    t = r.json()
    assert t["pin"] == "Decided: file in May\n\naccountant W-J"
    assert (t["pin_by"], t["pin_msg"]) == ("user", m["id"]) and t["pin_at"]
    # every device gets it with the thread list
    [(event, data)] = drain(q)
    assert event == "threads" and next(x for x in data["threads"] if x["id"] == tax["id"]) == t
    assert client.get(f"{H}/threads").json()[0]["pin"] == t["pin"]

    # edited text: no longer the message's
    t = client.put(f"/api/threads/{tax['id']}/pin", json={"text": "  File in May.  "}).json()
    assert (t["pin"], t["pin_by"], t["pin_msg"]) == ("File in May.", "user", None)
    # a long message is cut, a longer text refused
    long = send(client, "x" * 1500, thread_id=tax["id"])
    t = client.put(f"/api/threads/{tax['id']}/pin", json={"message_id": long["id"]}).json()
    assert len(t["pin"]) == 1000 and t["pin"].endswith("…")
    r = client.put(f"/api/threads/{tax['id']}/pin", json={"text": "x" * 1001})
    assert r.status_code == 422
    # only a message of this thread, with text
    other = send(client, "lease", thread_id=car["id"])
    r = client.put(f"/api/threads/{tax['id']}/pin", json={"message_id": other["id"]})
    assert r.status_code == 400
    photo = notify(client, "", thread=tax["id"])
    r = client.put(f"/api/threads/{tax['id']}/pin", json={"message_id": photo["id"]})
    assert r.status_code == 400
    assert client.put("/api/threads/9999/pin", json={"text": "x"}).status_code == 404

    t = client.put(f"/api/threads/{tax['id']}/pin", json={"text": ""}).json()
    assert (t["pin"], t["pin_by"], t["pin_msg"], t["pin_at"]) == ("", "", None, None)


def test_node_pins_and_context_carries_it(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    m = send(client, "VAT Q3: €22,543, due 31 Oct", thread_id=tax["id"])
    r = client.put(f"{N}/threads/{tax['id']}/pin", json={"message_id": m["id"]}).json()
    assert (r["pin"], r["pin_by"], r["pin_msg"]) == (
        "VAT Q3: €22,543, due 31 Oct",
        "assistant",
        m["id"],
    )
    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"limit": 0}).json()
    assert (ctx["pin"], ctx["pin_by"]) == ("VAT Q3: €22,543, due 31 Oct", "assistant")
    client.put(f"{N}/threads/{tax['id']}/pin", json={"text": "Paid."})
    assert client.get(f"{N}/threads/{tax['id']}/context").json()["pin"] == "Paid."
    client.put(f"{N}/threads/{tax['id']}/pin", json={})
    assert client.get(f"{N}/threads/{tax['id']}/context").json()["pin"] == ""

    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert client.put(f"{N}/threads/{theirs['id']}/pin", json={"text": "x"}).status_code == 404


def test_merge_keeps_a_pin(client):
    setup(client)
    tax, car, van = (new_thread(client, t) for t in ("Tax return", "Car lease", "Van"))
    client.put(f"/api/threads/{tax['id']}/pin", json={"text": "tax pin"})
    client.put(f"/api/threads/{van['id']}/pin", json={"text": "van pin"})
    # a target without a pin takes the merged one's, a target with one keeps its own
    r = client.post(f"/api/threads/{tax['id']}/merge", json={"into": car["id"]}).json()
    assert (r["pin"], r["pin_by"]) == ("tax pin", "user")
    r = client.post(f"/api/threads/{car['id']}/merge", json={"into": van["id"]}).json()
    assert r["pin"] == "van pin"
