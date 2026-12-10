import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from tests.conftest import drain

ROOT = Path(__file__).resolve().parent.parent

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


def inbox_id(client):
    return next(t["id"] for t in client.get(f"{H}/threads").json() if t["inbox"])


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
    assert loose["thread_id"] == inbox_id(client)
    [d] = pending(client)
    assert "thread" not in d and len(d["threads"]) == 10
    assert "Inbox" not in [t["title"] for t in d["threads"]]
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
        assert "threads" not in d
    # typed in the Inbox tab: still asks to sort
    send(client, "from the inbox tab", thread_id=inbox_id(client))
    [d] = pending(client)[-1:]
    assert "thread" not in d and len(d["threads"]) == 10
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
    assert loose["thread_id"] == inbox_id(client)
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
    # nothing to go by: the Inbox, created on the first such message
    assert notify(client)["thread_id"] == inbox_id(client)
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
    assert next(t for t in threads["threads"] if t["id"] == car)["count"] == 4
    later = notify(client, "done", reply_to=tap["id"])
    assert later["thread_id"] == car


def test_inbox_move_leaves_a_notice(client, app, monkeypatch):
    setup(client)
    pushes = []
    monkeypatch.setattr(app.state.pusher, "notify", lambda *a: pushes.append(a))
    asked = send(client, "renew the <car> lease?")
    box = asked["thread_id"]
    q = app.state.broker.subscribe()
    m = notify(client, "on it", reply_to=asked["id"], thread_title="Car lease")
    car = m["thread_id"]
    [notice] = [d for e, d in drain(q) if e == "message" and d["kind"] == "notice"]
    assert notice["thread_id"] == box and notice["direction"] == "out"
    assert notice["reply_to"] is None
    assert notice["text"] == (
        f"Moved to t{car} <b>Car lease</b> · reply #w{m['id']}\n"
        "<i>“renew the &lt;car&gt; lease?”</i>"
    )
    # the reply's push names the thread; no second push for the notice
    assert [p[2] for p in pushes] == ["test-node · Car lease"]
    # a later reply in the thread, a reply in the Inbox and an alert's move leave no notice
    notify(client, "done", reply_to=asked["id"])
    alert = notify(client, "disk full")
    notify(client, "x", reply_to=alert["id"], thread_title="Disk")
    # the background sort (hub-thread apply): one notice per thread, with a push
    a = send(client, "first")
    b = notify(client, "reply", reply_to=a["id"])
    c = send(client, "second")
    pushes.clear()
    r = client.post(f"{N}/threads", json={"title": "Car lease", "ids": [a["id"], c["id"]]})
    assert r.json()["moved"] == [a["id"], b["id"], c["id"]]
    msgs = client.get(f"{H}/messages", params={"thread": box}).json()
    notices = [x for x in msgs if x["kind"] == "notice"]
    assert len(notices) == 2
    assert notices[1]["text"] == (
        f"Moved to t{car} <b>Car lease</b> · reply #w{b['id']}\n<i>“first”</i> (+1 more)"
    )
    [push] = pushes
    assert push[:3] == ("test-node", "message", "test-node: moved to Car lease")
    assert push[4] == a["id"]
    # notices are never sorted: not listed as unsorted, skipped by assign
    assert client.get(f"{N}/threads/unsorted").json() == []
    r = client.post(f"{N}/threads/{car}/messages", json={"ids": [notices[0]["id"]]})
    assert r.json() == {"moved": [], "skipped": [notices[0]["id"]]}
    # the user's own move in the app leaves none
    d = send(client, "third")
    client.put(f"/api/messages/{d['id']}/thread", json={"thread_id": car})
    msgs = client.get(f"{H}/messages", params={"thread": box}).json()
    assert len([x for x in msgs if x["kind"] == "notice"]) == 2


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
    box = notify(client, "📋 <b>Updates</b>")["thread_id"]
    assert box == inbox_id(client)
    assert notify(client, "Done, see <b>Update</b>")["thread_id"] == box
    assert notify(client, "Update done")["thread_id"] == box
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
    # the reply moves to another thread alone, then everything to the Inbox (null)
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


def test_delete_thread_moves_its_messages_to_the_inbox(client, app):
    setup(client)
    tax = new_thread(client, "Tax return")
    m = notify(client, thread=tax["id"])
    del m["checklist"]  # only the reply to the node carries it
    q = app.state.broker.subscribe()
    assert client.delete(f"/api/threads/{tax['id']}").json() == {"ok": True, "moved": 1}
    events = drain(q)
    box = inbox_id(client)
    assert ("message", {**m, "thread_id": box}) in events
    assert [t["title"] for t in events[-1][1]["threads"]] == ["Inbox"]
    assert client.delete(f"/api/threads/{tax['id']}").status_code == 404
    # the Inbox goes only empty or with its messages
    assert client.delete(f"/api/threads/{box}").status_code == 409
    assert client.delete(f"/api/threads/{box}?messages=true").json()["deleted"] == 1
    # the next message with no thread brings it back; merged away it goes too
    box = notify(client)["thread_id"]
    assert [(t["title"], t["count"]) for t in client.get(f"{H}/threads").json()] == [("Inbox", 1)]
    other = new_thread(client, "Other")
    r = client.post(f"/api/threads/{box}/merge", json={"into": other["id"]})
    assert r.status_code == 200 and r.json()["moved"] == 1
    # the Inbox keeps its title
    again = notify(client)["thread_id"]
    assert client.put(f"/api/threads/{again}", json={"title": "Stuff"}).status_code == 409
    assert client.put(f"/api/threads/{again}", json={"title": "inbox"}).status_code == 200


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


def test_node_renames_a_thread(client, app):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    m = send(client, "q", thread_id=tax["id"])
    client.post(f"{N}/threads/{tax['id']}/pins", json={"text": "VAT due"})
    q = app.state.broker.subscribe()
    r = client.put(f"{N}/threads/{tax['id']}", json={"title": "  Tax\n 2026 [nl] "})
    assert r.status_code == 200
    assert (r.json()["id"], r.json()["title"], r.json()["count"]) == (tax["id"], "Tax 2026 (nl)", 1)
    assert any(e == "threads" for e, _ in drain(q))
    # the same thread: its messages and pins stay
    ctx = client.get(f"{N}/threads/{tax['id']}/context").json()
    assert [x["id"] for x in ctx["messages"]] == [m["id"]] and ctx["pins"][0]["text"] == "VAT due"
    url = f"{N}/threads/{tax['id']}"
    assert client.put(url, json={"title": "tax 2026 (NL)"}).status_code == 200
    assert client.put(url, json={"title": "CAR LEASE"}).status_code == 409
    assert client.put(url, json={"title": " "}).status_code == 422
    assert client.put(url, json={"title": "x" * 201}).status_code == 422
    assert client.put(f"{N}/threads/999", json={"title": "x"}).status_code == 404
    # a scheduled job's fixed thread keeps its title
    for title in ("Morning brief", "Check-in", "update", "Mail-watch", "Monitoring"):
        job = new_thread(client, title)
        r = client.put(f"{N}/threads/{job['id']}", json={"title": "Other"})
        assert r.status_code == 409 and "scheduled job" in r.json()["detail"]
    assert client.put(f"{N}/threads/{car['id']}", json={"title": "Updates"}).status_code == 200
    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert client.put(f"{N}/threads/{theirs['id']}", json={"title": "x"}).status_code == 404
    assert client.get("/api/hosts/other/threads").json()[0]["title"] == "Theirs"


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
    # the same title reuses the thread; only messages in the Inbox move
    r = client.post(f"{N}/threads/{hub['id']}/messages", json={"ids": [c["id"], placed["id"]]})
    assert r.json() == {"moved": [c["id"]], "skipped": [placed["id"]]}
    assert client.post(f"{N}/threads", json={"title": "hub WORK"}).json()["id"] == hub["id"]
    assert client.get(f"{N}/threads/unsorted").json() == []
    listed = client.get(f"{N}/threads").json()
    # each move left a notice in the Inbox (the latest message); notices are never unsorted
    assert [(t["title"], t["count"]) for t in listed] == [
        ("Inbox", 2),
        ("Tax return", 1),
        ("Hub work", 3),
    ]
    bad = client.post(f"{N}/threads/999/messages", json={"ids": [a["id"]]})
    assert bad.status_code == 404


def test_node_moves_sorted_messages_with_their_replies(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    car = new_thread(client, "Car")
    a = send(client, "question", thread_id=tax["id"])
    b = notify(client, "answer", reply_to=a["id"])
    c = send(client, "other", thread_id=tax["id"])
    d = send(client, "in the inbox")
    assert b["thread_id"] == tax["id"]

    r = client.post(f"{N}/threads/{car['id']}/move", json={"ids": [a["id"], b["id"], d["id"], 999]})
    assert r.json() == {"moved": [a["id"], b["id"], d["id"]], "skipped": [999]}
    counts = {t["title"]: t["count"] for t in client.get(f"{N}/threads").json()}
    assert counts["Tax return"] == 1 and counts["Car"] == 3
    # already there: skipped; and back again
    r = client.post(f"{N}/threads/{car['id']}/move", json={"ids": [a["id"]]})
    assert r.json() == {"moved": [], "skipped": [a["id"]]}
    r = client.post(f"{N}/threads/{tax['id']}/move", json={"ids": [a["id"]]})
    assert r.json() == {"moved": [a["id"], b["id"]], "skipped": []}
    assert c["thread_id"] == tax["id"]
    assert client.post(f"{N}/threads/999/move", json={"ids": [a["id"]]}).status_code == 404
    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    r = client.post(f"{N}/threads/{theirs['id']}/move", json={"ids": [a["id"]]})
    assert r.status_code == 404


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
    box = inbox_id(client)
    assert listed(thread=box) == ["u0", "u1", "u2", "u3"]
    assert listed(thread=box, before=ids[5], limit=2) == ["u0", "u1"]
    assert listed(thread="none") == []
    assert listed(thread=tax["id"], before=ids[6], limit=10) == ["t0", "t1", "t2"]
    assert len(listed()) == 8
    assert client.get(f"{H}/messages", params={"thread": "x"}).status_code == 422


def test_node_thread_summary(client, app):
    setup(client)
    tax = new_thread(client, "Tax return")
    assert (tax["summary"], tax["summary_at"]) == ("", None)
    q = app.state.broker.subscribe()
    url = f"{N}/threads/{tax['id']}/summary"
    r = client.put(
        url, json={"summary": "  Filing in May.\n  Waiting on the\nbank statement. "}
    ).json()
    assert (r["id"], r["title"], r["summary"]) == (
        tax["id"],
        "Tax return",
        "Filing in May. Waiting on the bank statement.",
    )
    assert r["summary_at"].endswith("Z")
    # every device gets it with the thread list
    [(event, data)] = drain(q)
    assert event == "threads" and data["threads"][0]["summary"] == r["summary"]
    assert data["threads"][0]["summary_at"] == r["summary_at"]
    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"limit": 0}).json()
    assert (ctx["summary"], ctx["summary_at"]) == (r["summary"], r["summary_at"])
    assert client.put(url, json={"summary": "x" * 801}).status_code == 422
    assert client.put(url, json={"summary": " "}).json()["summary_at"] is None
    assert client.get(f"{H}/threads").json()[0]["summary"] == ""

    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert (
        client.put(f"{N}/threads/{theirs['id']}/summary", json={"summary": "x"}).status_code == 404
    )


def test_merge_keeps_the_target_summary_else_takes_the_merged_one(client):
    setup(client)
    tax, car, bike = (new_thread(client, t) for t in ("Tax", "Car", "Bike"))
    client.put(f"{N}/threads/{tax['id']}/summary", json={"summary": "Tax filed."})
    client.put(f"{N}/threads/{bike['id']}/summary", json={"summary": "Bike sold."})
    r = client.post(f"/api/threads/{tax['id']}/merge", json={"into": car["id"]}).json()
    assert r["summary"] == "Tax filed."
    r = client.post(f"/api/threads/{car['id']}/merge", json={"into": bike["id"]}).json()
    assert r["summary"] == "Bike sold."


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


def test_user_pins_many_edits_reorders_and_deletes(client, app):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    assert tax["pins"] == []
    m = notify(
        client,
        '<b>Decided</b>: file in May<br>\n\n\n<i>see</i> <a href="https://x.io">docs</a>',
        thread=tax["id"],
    )
    q = app.state.broker.subscribe()
    t = client.post(f"/api/threads/{tax['id']}/pins", json={"message_id": m["id"]}).json()
    [p1] = t["pins"]
    # the message's formatting is kept as light markdown and rendered like a message
    assert p1["text"] == "**Decided**: file in May\n\nsee [docs](https://x.io)"
    assert (
        p1["html"].startswith("<b>Decided</b>: file in May") and 'href="https://x.io"' in p1["html"]
    )
    assert (p1["title"], p1["by"], p1["message_id"]) == ("", "user", m["id"])
    assert p1["created_at"] == p1["updated_at"]
    # every device gets it with the thread list
    [(event, data)] = drain(q)
    assert event == "threads" and next(x for x in data["threads"] if x["id"] == tax["id"]) == t
    assert client.get(f"{H}/threads").json()[0]["pins"] == t["pins"]

    # a second pin goes last; the title is one line, cut to 80
    body = {"text": "  Box 3: **€1,200**  ", "title": " Live\n numbers " + "x" * 90}
    t = client.post(f"/api/threads/{tax['id']}/pins", json=body).json()
    p2 = t["pins"][1]
    assert p2["text"] == "Box 3: **€1,200**" and p2["html"] == "Box 3: <b>€1,200</b>"
    assert p2["title"].startswith("Live numbers xx") and len(p2["title"]) == 80
    assert [p["id"] for p in client.get(f"/api/threads/{tax['id']}/pins").json()] == [
        p1["id"],
        p2["id"],
    ]

    # edit: text and title each on their own; it keeps the message it came from
    r = client.put(f"/api/threads/{tax['id']}/pins/{p1['id']}", json={"title": "Decision"})
    e = r.json()["pins"][0]
    assert (e["title"], e["text"], e["message_id"]) == ("Decision", p1["text"], m["id"])
    r = client.put(f"/api/threads/{tax['id']}/pins/{p1['id']}", json={"text": " File in May. "})
    assert r.json()["pins"][0]["text"] == "File in May." and r.json()["pins"][0]["title"]
    assert (
        client.put(f"/api/threads/{tax['id']}/pins/{p1['id']}", json={"text": " "}).status_code
        == 400
    )

    # reorder: every pin once
    r = client.put(f"/api/threads/{tax['id']}/pins", json={"ids": [p2["id"], p1["id"]]})
    assert [p["id"] for p in r.json()["pins"]] == [p2["id"], p1["id"]]
    for ids in ([p2["id"]], [p1["id"], p1["id"]], [p1["id"], p2["id"], 999]):
        assert client.put(f"/api/threads/{tax['id']}/pins", json={"ids": ids}).status_code == 400

    # no limits: a long message is pinned in full with its formatting, any text length, any count
    long = send(client, "**long** text " * 120, thread_id=tax["id"])
    t = client.post(f"/api/threads/{tax['id']}/pins", json={"message_id": long["id"]}).json()
    full = t["pins"][-1]["text"]
    assert len(full) > 1000 and full.startswith("**long**") and not full.endswith("…")
    r = client.post(f"/api/threads/{tax['id']}/pins", json={"text": "x" * 20000})
    assert r.status_code == 200 and r.json()["pins"][-1]["text"] == "x" * 20000
    assert client.post(f"/api/threads/{tax['id']}/pins", json={"text": " "}).status_code == 400
    for i in range(30):
        client.post(f"/api/threads/{tax['id']}/pins", json={"text": f"pin {i}"})
    r = client.post(f"/api/threads/{tax['id']}/pins", json={"text": "one more"})
    assert r.status_code == 200 and len(r.json()["pins"]) == 35
    ids = [p["id"] for p in r.json()["pins"]][::-1]
    r = client.put(f"/api/threads/{tax['id']}/pins", json={"ids": ids})
    assert [p["id"] for p in r.json()["pins"]] == ids
    # only a message of this thread, with text
    other = send(client, "lease", thread_id=car["id"])
    r = client.post(f"/api/threads/{car['id']}/pins", json={"message_id": m["id"]})
    assert r.status_code == 400
    photo = notify(client, "", thread=car["id"])
    r = client.post(f"/api/threads/{car['id']}/pins", json={"message_id": photo["id"]})
    assert r.status_code == 400
    assert client.post("/api/threads/9999/pins", json={"text": "x"}).status_code == 404
    # a pin of another thread is not found through this one
    c = client.post(f"/api/threads/{car['id']}/pins", json={"message_id": other["id"]}).json()
    cid = c["pins"][0]["id"]
    assert client.put(f"/api/threads/{tax['id']}/pins/{cid}", json={"text": "x"}).status_code == 404
    assert client.delete(f"/api/threads/{tax['id']}/pins/{cid}").status_code == 404

    t = client.delete(f"/api/threads/{tax['id']}/pins/{p2['id']}").json()
    assert len(t["pins"]) == 34 and p2["id"] not in [p["id"] for p in t["pins"]]
    assert client.delete(f"/api/threads/{tax['id']}/pins").json()["pins"] == []
    assert len(client.get(f"/api/threads/{car['id']}/pins").json()) == 1


def test_node_pins_and_context_carries_them(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    m = send(client, "VAT Q3: €22,543, due 31 Oct", thread_id=tax["id"])
    r = client.post(f"{N}/threads/{tax['id']}/pins", json={"message_id": m["id"]}).json()
    [p1] = r["pins"]
    assert (p1["text"], p1["by"], p1["message_id"]) == (
        "VAT Q3: €22,543, due 31 Oct",
        "assistant",
        m["id"],
    )
    body = {"text": "**Paid** on\n2 Nov", "title": "Status"}
    p2 = client.post(f"{N}/threads/{tax['id']}/pins", json=body).json()["pins"][1]
    # the recap has each pin as plain text, plus the joined text older nodes read
    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"limit": 0}).json()
    assert ctx["pins"] == [
        {"title": "", "text": "VAT Q3: €22,543, due 31 Oct", "by": "assistant"},
        {"title": "Status", "text": "Paid on\n2 Nov", "by": "assistant"},
    ]
    assert (
        ctx["pin"] == "VAT Q3: €22,543, due 31 Oct\nPaid on\n2 Nov" and ctx["pin_by"] == "assistant"
    )
    assert [p["id"] for p in client.get(f"{N}/threads/{tax['id']}/pins").json()] == [
        p1["id"],
        p2["id"],
    ]
    # the user's edit marks it as theirs; the assistant's edit back
    client.put(f"/api/threads/{tax['id']}/pins/{p2['id']}", json={"text": "Paid."})
    r = client.get(f"{N}/threads/{tax['id']}/pins").json()
    assert (r[1]["text"], r[1]["by"]) == ("Paid.", "user")
    r = client.put(f"{N}/threads/{tax['id']}/pins/{p2['id']}", json={"title": "Done"}).json()
    assert (r["pins"][1]["title"], r["pins"][1]["by"]) == ("Done", "assistant")
    r = client.put(f"{N}/threads/{tax['id']}/pins", json={"ids": [p2["id"], p1["id"]]}).json()
    assert [p["id"] for p in r["pins"]] == [p2["id"], p1["id"]]
    r = client.delete(f"{N}/threads/{tax['id']}/pins/{p2['id']}").json()
    assert [p["id"] for p in r["pins"]] == [p1["id"]]
    assert client.delete(f"{N}/threads/{tax['id']}/pins").json()["pins"] == []
    ctx = client.get(f"{N}/threads/{tax['id']}/context").json()
    assert (ctx["pins"], ctx["pin"], ctx["pin_by"]) == ([], "", "")

    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    assert client.post(f"{N}/threads/{theirs['id']}/pins", json={"text": "x"}).status_code == 404
    assert client.get(f"{N}/threads/{theirs['id']}/pins").status_code == 404


def test_older_nodes_single_pin_sets_pin_one(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    m = send(client, "VAT Q3 due 31 Oct", thread_id=tax["id"])
    r = client.put(f"{N}/threads/{tax['id']}/pin", json={"text": "first"}).json()
    assert (r["pin"], r["pin_msg"], [p["text"] for p in r["pins"]]) == ("first", None, ["first"])
    client.post(f"/api/threads/{tax['id']}/pins", json={"text": "second"})
    # it replaces pin 1 and leaves the others
    r = client.put(f"{N}/threads/{tax['id']}/pin", json={"message_id": m["id"]}).json()
    assert (r["pin"], r["pin_msg"]) == ("VAT Q3 due 31 Oct", m["id"])
    assert [(p["text"], p["by"]) for p in r["pins"]] == [
        ("VAT Q3 due 31 Oct", "assistant"),
        ("second", "user"),
    ]
    r = client.put(f"{N}/threads/{tax['id']}/pin", json={"text": ""}).json()
    assert (r["pin"], r["pin_msg"], r["pins"]) == ("", None, [])


def test_merge_appends_the_pins(client):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    client.post(f"/api/threads/{tax['id']}/pins", json={"text": "tax 1"})
    client.post(f"/api/threads/{tax['id']}/pins", json={"text": "tax 2"})
    client.post(f"/api/threads/{car['id']}/pins", json={"text": "car 1"})
    r = client.post(f"/api/threads/{tax['id']}/merge", json={"into": car["id"]}).json()
    assert [p["text"] for p in r["pins"]] == ["car 1", "tax 1", "tax 2"]


def test_delete_thread_takes_its_pins(client):
    setup(client)
    for messages in (False, True):
        t = new_thread(client, f"Tax {messages}")
        send(client, "hi", thread_id=t["id"])
        client.post(f"/api/threads/{t['id']}/pins", json={"text": "x"})
        r = client.delete(f"/api/threads/{t['id']}", params={"messages": messages})
        assert r.status_code == 200
        assert client.get(f"/api/threads/{t['id']}/pins").status_code == 404


def test_migration_moves_each_pin_to_pin_one(tmp_path):
    import sqlite3
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0022")
    with sqlite3.connect(db) as c:
        for tid, pin, by, msg, at in (
            (1, "Live config\n• port 8790", "assistant", None, "2026-10-31 13:29:24"),
            (2, "", "", None, None),
            (3, "from a message", "user", 42, "2026-11-03 16:38:05"),
        ):
            c.execute(
                "INSERT INTO threads (id, host_id, title, created_at, note, pin, pin_by, pin_msg,"
                " pin_at) VALUES (?, 1, ?, '2026-10-30 09:00:00', '', ?, ?, ?, ?)",
                (tid, f"t{tid}", pin, by, msg, at),
            )
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        rows = c.execute(
            "SELECT thread_id, pos, title, text, by, message_id, created_at, updated_at"
            " FROM thread_pins ORDER BY thread_id"
        ).fetchall()
        assert rows == [
            (
                1,
                0,
                "",
                "Live config\n• port 8790",
                "assistant",
                None,
                "2026-10-31 13:29:24",
                "2026-10-31 13:29:24",
            ),
            (3, 0, "", "from a message", "user", 42, "2026-11-03 16:38:05", "2026-11-03 16:38:05"),
        ]
        cols = {r[1] for r in c.execute("PRAGMA table_info(threads)")}
        assert not cols & {"pin", "pin_by", "pin_msg", "pin_at"}
        c.execute(
            "INSERT INTO thread_pins (thread_id, pos, title, text, by, created_at, updated_at)"
            " VALUES (1, 1, 'B', 'second', 'user', '2026-11-03 10:00:00', '2026-11-03 10:00:00')"
        )
    # back down: pin 1 of each thread is its single pin again
    command.downgrade(cfg, "0022")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT id, pin, pin_by, pin_msg FROM threads ORDER BY id").fetchall() == [
            (1, "Live config\n• port 8790", "assistant", None),
            (2, "", "", None),
            (3, "from a message", "user", 42),
        ]


def test_migration_gives_threads_an_empty_summary(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0024")
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO hosts (name, created_at, master_state, status_html, agents, commands,"
            " prefs, last_read_id) VALUES ('a', '2026-11-01', 'idle', '', '{}', '[]', '{}', 0)"
        )
        c.execute(
            "INSERT INTO threads (host_id, title, created_at) VALUES (1, 'Tax', '2026-11-01')"
        )
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT summary, summary_at FROM threads").fetchall() == [("", None)]
    command.downgrade(cfg, "0024")
    with sqlite3.connect(db) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(threads)")]
        assert "summary" not in cols and "summary_at" not in cols


def test_node_checklist_add_tick_edit_delete(client, app):
    setup(client)
    tax = new_thread(client, "Tax return")
    assert tax["checklist"] == []
    q = app.state.broker.subscribe()
    url = f"{N}/threads/{tax['id']}/checklist"
    r = client.post(url, json={"texts": ["  File the\n VAT return ", "Ask the bank"]}).json()
    items = r["checklist"]
    assert [(c["text"], c["done"], c["by"]) for c in items] == [
        ("File the VAT return", False, "assistant"),
        ("Ask the bank", False, "assistant"),
    ]
    # every device gets it with the thread list
    [(event, data)] = drain(q)
    assert event == "threads" and data["threads"][0]["checklist"] == items
    # an open item with the same text (any case) is kept once
    r = client.post(url, json={"texts": ["file the vat return", "Pay"], "message_id": 7}).json()
    assert [c["text"] for c in r["checklist"]] == ["File the VAT return", "Ask the bank", "Pay"]
    assert r["checklist"][2]["message_id"] == 7
    first = items[0]["id"]
    r = client.put(f"{url}/{first}", json={"done": True}).json()
    assert r["checklist"][0]["done"] and r["checklist"][0]["done_at"].endswith("Z")
    # a done item does not block adding it again
    r = client.post(url, json={"texts": ["File the VAT return"]}).json()
    assert len(r["checklist"]) == 4
    # the recap carries the open items, each with its id
    ctx = client.get(f"{N}/threads/{tax['id']}/context", params={"limit": 0}).json()
    ids = [c["id"] for c in r["checklist"]]
    assert ctx["checklist"] == [
        f"c{ids[1]} Ask the bank",
        f"c{ids[2]} Pay",
        f"c{ids[3]} File the VAT return",
    ]
    r = client.put(f"{url}/{first}", json={"done": False, "text": "File VAT Q3"}).json()
    assert (r["checklist"][0]["text"], r["checklist"][0]["done"]) == ("File VAT Q3", False)
    assert r["checklist"][0]["done_at"] is None
    assert client.put(f"{url}/{first}", json={"text": " "}).status_code == 400
    assert client.post(url, json={"texts": ["x" * 201]}).status_code == 400
    assert client.post(url, json={"texts": []}).status_code == 422
    assert client.delete(f"{url}/{first}").status_code == 200
    assert client.delete(f"{url}/{first}").status_code == 404

    client.post("/api/nodes/other/register", json={})
    theirs = client.post("/api/hosts/other/threads", json={"title": "Theirs"}).json()
    r = client.post(f"{N}/threads/{theirs['id']}/checklist", json={"texts": ["x"]})
    assert r.status_code == 404
    # an item of another thread is not found through this one
    mine = client.post(f"/api/threads/{theirs['id']}/checklist", json={"texts": ["x"]}).json()
    cid = mine["checklist"][0]["id"]
    assert client.put(f"{url}/{cid}", json={"done": True}).status_code == 404


def test_notify_returns_the_threads_open_checklist(client):
    setup(client)
    t = new_thread(client, "Tax return")
    assert notify(client, thread=t["id"])["checklist"] == []
    url = f"{N}/threads/{t['id']}/checklist"
    a, b, c = client.post(url, json={"texts": ["File VAT", "Ask the bank", "Pay"]}).json()[
        "checklist"
    ]
    client.put(f"{url}/{b['id']}", json={"status": "working"})
    client.put(f"{url}/{c['id']}", json={"status": "done"})
    r = notify(client, thread=t["id"])
    assert r["thread_id"] == t["id"]
    assert r["checklist"] == [
        {"id": a["id"], "text": "File VAT", "status": "open", "created_at": a["created_at"]},
        {"id": b["id"], "text": "Ask the bank", "status": "working", "created_at": b["created_at"]},
    ]
    assert a["created_at"].endswith("Z")
    # a reply follows its message into the thread, and so does the checklist
    assert notify(client, reply_to=r["id"])["checklist"] == r["checklist"]
    # a message in no thread has none
    assert notify(client)["checklist"] == []


def test_user_checklist(client):
    setup(client)
    t = new_thread(client, "Car lease")
    url = f"/api/threads/{t['id']}/checklist"
    r = client.post(url, json={"texts": ["Sign the lease"]}).json()
    [item] = r["checklist"]
    assert (item["by"], item["done"]) == ("user", False)
    r = client.put(f"{url}/{item['id']}", json={"done": True}).json()
    assert r["checklist"][0]["done"]
    assert client.get(f"{H}/threads").json()[0]["checklist"][0]["done"]
    r = client.delete(f"{url}/{item['id']}").json()
    assert r["checklist"] == []
    assert client.post("/api/threads/999/checklist", json={"texts": ["x"]}).status_code == 404


def test_merge_moves_and_delete_drops_the_checklist(client):
    setup(client)
    tax, car = new_thread(client, "Tax return"), new_thread(client, "Car lease")
    client.post(f"/api/threads/{car['id']}/checklist", json={"texts": ["car 1"]})
    client.post(f"/api/threads/{tax['id']}/checklist", json={"texts": ["tax 1"]})
    r = client.post(f"/api/threads/{tax['id']}/merge", json={"into": car["id"]}).json()
    assert [c["text"] for c in r["checklist"]] == ["car 1", "tax 1"]
    for messages in (False, True):
        t = new_thread(client, f"Bike {messages}")
        send(client, "hi", thread_id=t["id"])
        client.post(f"/api/threads/{t['id']}/checklist", json={"texts": ["x"]})
        r = client.delete(f"/api/threads/{t['id']}", params={"messages": messages})
        assert r.status_code == 200


def test_migration_adds_the_checklist_table(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0026")
    with sqlite3.connect(db) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(thread_checklist)")]
    assert cols == [
        "id",
        "thread_id",
        "text",
        "done",
        "by",
        "message_id",
        "created_at",
        "done_at",
    ]
    command.downgrade(cfg, "0025")
    with sqlite3.connect(db) as c:
        assert not c.execute(
            "SELECT name FROM sqlite_master WHERE name = 'thread_checklist'"
        ).fetchall()


def fill_checklist(client, url, n):
    ids = []
    for start in range(0, n, 20):
        texts = [f"item {i}" for i in range(start, min(start + 20, n))]
        ids += [c["id"] for c in client.post(url, json={"texts": texts}).json()["checklist"]]
    return ids[-n:]


def test_checklist_cap_skips_done_and_prunes_old_done(client):
    setup(client)
    t = new_thread(client, "Probatio")
    url = f"{N}/threads/{t['id']}/checklist"
    ids = fill_checklist(client, url, 100)
    for cid in ids:
        client.put(f"{url}/{cid}", json={"status": "done"})
    # 100 done items do not block an add; only the newest 50 done stay
    r = client.post(url, json={"texts": ["New one"]})
    assert r.status_code == 200
    items = r.json()["checklist"]
    assert [c["id"] for c in items if c["status"] == "done"] == ids[50:]
    assert [c["text"] for c in items if c["status"] == "open"] == ["New one"]
    assert len(items) == 51


def test_checklist_cap_still_rejects_100_not_done(client):
    setup(client)
    t = new_thread(client, "Full")
    url = f"{N}/threads/{t['id']}/checklist"
    ids = fill_checklist(client, url, 100)
    client.put(f"{url}/{ids[0]}", json={"status": "dismissed"})
    client.put(f"{url}/{ids[1]}", json={"status": "working"})
    r = client.post(url, json={"texts": ["One more"]})
    assert r.status_code == 400
    assert "at most 100 open, in progress or dismissed items" in r.text
    # ticking one makes room
    client.put(f"{url}/{ids[2]}", json={"status": "done"})
    assert client.post(url, json={"texts": ["One more"]}).status_code == 200
    assert client.post(url, json={"texts": ["Another"]}).status_code == 400


def test_checklist_dismiss_restore_and_clear(client):
    setup(client)
    t = new_thread(client, "Hub")
    url = f"/api/threads/{t['id']}/checklist"
    r = client.post(url, json={"texts": ["a", "b", "c"]}).json()
    a, b, c = (i["id"] for i in r["checklist"])
    assert all(i["status"] == "open" and not i["done"] for i in r["checklist"])
    r = client.put(f"{url}/{a}", json={"status": "dismissed"}).json()
    assert r["checklist"][0]["status"] == "dismissed" and r["checklist"][0]["done_at"] is None
    client.put(f"{url}/{b}", json={"status": "dismissed"})
    # a dismissed text is not added again (by the assistant or the user)
    r = client.post(f"{N}/threads/{t['id']}/checklist", json={"texts": ["A"]}).json()
    assert len(r["checklist"]) == 3
    # restore: open again
    r = client.put(f"{url}/{a}", json={"status": "open"}).json()
    assert [i["status"] for i in r["checklist"]] == ["open", "dismissed", "open"]
    # older nodes tick with done, which still works
    r = client.put(f"{N}/threads/{t['id']}/checklist/{c}", json={"done": True}).json()
    assert (r["checklist"][2]["status"], r["checklist"][2]["done"]) == ("done", True)
    assert client.put(f"{url}/{c}", json={"status": "gone"}).status_code == 422
    # clear dismissed: only the dismissed ones go
    r = client.delete(url, params={"status": "dismissed"}).json()
    assert [(i["id"], i["status"]) for i in r["checklist"]] == [(a, "open"), (c, "done")]
    assert client.delete(url, params={"status": "open"}).status_code == 422
    assert client.delete(url).status_code == 422
    client.put(f"{url}/{a}", json={"status": "dismissed"})
    r = client.delete(f"{N}/threads/{t['id']}/checklist", params={"status": "dismissed"})
    assert [i["id"] for i in r.json()["checklist"]] == [c]


def test_checklist_flag_unflag_and_doing_clears_it(client, app):
    setup(client)
    t = new_thread(client, "Hub")
    url = f"{N}/threads/{t['id']}/checklist"
    r = client.post(url, json={"texts": ["Push", "Deploy", "Old"]}).json()
    a, b, c = (i["id"] for i in r["checklist"])
    assert r["checklist"][0]["blocked"] is None
    q = app.state.broker.subscribe()
    r = client.put(f"{url}/{a}", json={"blocked": "  waiting for Amin:\n approve push "}).json()
    assert (r["checklist"][0]["status"], r["checklist"][0]["blocked"]) == (
        "open",
        "waiting for Amin: approve push",
    )
    # every device gets it with the thread list
    [(event, data)] = drain(q)
    assert event == "threads" and data["threads"][0]["checklist"][0]["blocked"]
    ctx = client.get(f"{N}/threads/{t['id']}/context", params={"limit": 0}).json()
    assert ctx["checklist"][0] == f"c{a} Push (waiting: waiting for Amin: approve push)"
    # work started on a flagged item clears the flag
    r = client.put(f"{url}/{a}", json={"status": "working"}).json()
    assert (r["checklist"][0]["status"], r["checklist"][0]["blocked"]) == ("working", None)
    # a worker hitting a blocker flags its item: back to open with the reason
    r = client.put(f"{url}/{a}", json={"blocked": "waiting for Moe review"}).json()
    assert (r["checklist"][0]["status"], r["checklist"][0]["blocked"]) == (
        "open",
        "waiting for Moe review",
    )
    # unflag
    r = client.put(f"/api/threads/{t['id']}/checklist/{a}", json={"blocked": ""}).json()
    assert r["checklist"][0]["blocked"] is None
    # Work on this clears it as well
    client.put(f"{url}/{b}", json={"blocked": "missing token"})
    r = client.post(f"/api/threads/{t['id']}/checklist/{b}/work", json={}).json()
    assert (r["checklist"][1]["status"], r["checklist"][1]["blocked"]) == ("working", None)
    # done or dismissed items cannot be flagged; a long reason is refused
    client.put(f"{url}/{c}", json={"status": "done"})
    assert client.put(f"{url}/{c}", json={"blocked": "x"}).status_code == 409
    assert client.put(f"{url}/{a}", json={"blocked": "x" * 201}).status_code == 400


def test_checklist_kind_human_robot(client, app):
    setup(client)
    t = new_thread(client, "Hub")
    url = f"{N}/threads/{t['id']}/checklist"
    r = client.post(url, json={"texts": ["Fix CI"]}).json()
    assert r["checklist"][0]["kind"] == "robot"
    q = app.state.broker.subscribe()
    r = client.post(url, json={"texts": ["Approve merge"], "kind": "human"}).json()
    a, b = (i["id"] for i in r["checklist"])
    assert [i["kind"] for i in r["checklist"]] == ["robot", "human"]
    [(event, data)] = drain(q)
    assert event == "threads" and data["threads"][0]["checklist"][1]["kind"] == "human"
    r = client.put(f"/api/threads/{t['id']}/checklist/{a}", json={"kind": "human"}).json()
    assert r["checklist"][0]["kind"] == "human"
    r = client.post(f"/api/threads/{t['id']}/checklist", json={"texts": ["Pay"], "kind": "human"})
    assert r.json()["checklist"][2]["kind"] == "human"
    assert client.put(f"{url}/{b}", json={"kind": "alien"}).status_code == 400
    assert client.post(url, json={"texts": ["x"], "kind": "cat"}).status_code == 400


def test_checklist_work_on_this(client, app):
    setup(client)
    t = new_thread(client, "Hub")
    src = notify(client, "found a bug", thread_id=t["id"])
    ack_all(client)
    url = f"/api/threads/{t['id']}/checklist"
    r = client.post(url, json={"texts": ["Fix SSE reconnect", "Deploy"]}).json()
    client.post(
        f"{N}/threads/{t['id']}/checklist", json={"texts": ["Bump"], "message_id": src["id"]}
    )
    fix, deploy = (i["id"] for i in r["checklist"])
    bump = fix + 2
    q = app.state.broker.subscribe()
    r = client.post(f"{url}/{fix}/work").json()
    assert r["checklist"][0]["status"] == "working" and not r["checklist"][0]["done"]
    # the assistant gets it like a message the user typed in the thread
    [d] = pending(client)
    assert d["cmd"] == "deliver" and d["kind"] == "checklist"
    assert d["text"] == f"[checklist] work on: Fix SSE reconnect (c{fix})"
    assert d["thread"] == {"id": t["id"], "title": "Hub"}
    events = drain(q)
    [(_, sent)] = [(e, x) for e, x in events if e == "message"]
    assert (sent["direction"], sent["kind"], sent["text"]) == (
        "in",
        "checklist",
        "Work on: Fix SSE reconnect",
    )
    assert sent["thread_id"] == t["id"]
    assert any(e == "threads" for e, _ in events)
    ack_all(client)
    # with the message it came from
    client.post(f"{url}/{bump}/work")
    [d] = pending(client)
    assert d["text"] == f"[checklist] work on: Bump (c{bump}, from #w{src['id']})"
    ack_all(client)
    # with the user's comment: one line, on a line of its own; too long is a 422
    ship = client.post(url, json={"texts": ["Ship"]}).json()["checklist"][-1]["id"]
    assert client.post(f"{url}/{ship}/work", json={"comment": "x" * 501}).status_code == 422
    q = app.state.broker.subscribe()
    client.post(f"{url}/{ship}/work", json={"comment": "  only staging\n first  "})
    [d] = pending(client)
    assert d["text"] == f"[checklist] work on: Ship (c{ship})\ncomment: only staging first"
    [sent] = [x for e, x in drain(q) if e == "message"]
    assert sent["text"] == "Work on: Ship\nComment: only staging first"
    ack_all(client)
    client.delete(f"{url}/{ship}")
    # only an open item: twice, or a dismissed one, is a conflict
    assert client.post(f"{url}/{fix}/work").status_code == 409
    client.put(f"{url}/{deploy}", json={"status": "dismissed"})
    assert client.post(f"{url}/{deploy}/work").status_code == 409
    assert client.post(f"{url}/999/work").status_code == 404
    # the recap carries the ones in progress apart from the open ones
    client.put(f"{url}/{deploy}", json={"status": "open"})
    ctx = client.get(f"{N}/threads/{t['id']}/context", params={"limit": 0}).json()
    assert ctx["checklist"] == [f"c{deploy} Deploy"]
    assert ctx["working"] == [f"c{fix} Fix SSE reconnect", f"c{bump} Bump"]
    # an item in progress cannot be dismissed (by the user or the assistant), it stays working
    for base in (url, f"{N}/threads/{t['id']}/checklist"):
        r = client.put(f"{base}/{fix}", json={"status": "dismissed"})
        assert r.status_code == 409 and "in progress" in r.json()["detail"]
    r = client.put(f"{url}/{fix}", json={"text": "Fix SSE reconnect on iOS"}).json()
    assert r["checklist"][0]["status"] == "working"
    # the assistant ticks it when finished
    r = client.put(f"{N}/threads/{t['id']}/checklist/{fix}", json={"status": "done"}).json()
    assert r["checklist"][0]["status"] == "done" and r["checklist"][0]["done_at"]


def test_migration_gives_checklist_items_a_status(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0026")
    with sqlite3.connect(db) as c:
        for i, done in ((1, 0), (2, 1)):
            c.execute(
                "INSERT INTO thread_checklist (id, thread_id, text, done, by, created_at)"
                " VALUES (?, 1, 'x', ?, 'user', '2026-11-05 10:00:00')",
                (i, done),
            )
    command.upgrade(cfg, "0027")
    with sqlite3.connect(db) as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(thread_checklist)")]
        assert "done" not in cols and "status" in cols
        rows = c.execute("SELECT id, status FROM thread_checklist ORDER BY id").fetchall()
        assert rows == [(1, "open"), (2, "done")]
        c.execute("UPDATE thread_checklist SET status = 'dismissed' WHERE id = 1")
    command.downgrade(cfg, "0026")
    with sqlite3.connect(db) as c:
        rows = c.execute("SELECT id, done FROM thread_checklist ORDER BY id").fetchall()
        assert rows == [(1, 0), (2, 1)]


def test_migration_moves_messages_in_no_thread_to_the_inbox(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0027")
    host = (
        "INSERT INTO hosts (name, created_at, master_state, status_html, agents, commands,"
        " prefs, last_read_id) VALUES (?, '2026-11-01', 'idle', '', '{}', '[]', '{}', 0)"
    )
    msg = (
        "INSERT INTO messages (host_id, direction, kind, text, html, reactions, created_at,"
        " thread_id) VALUES (?, 'in', 'text', ?, '', '[]', '2026-11-01', ?)"
    )
    with sqlite3.connect(db) as c:
        for name in ("a", "b", "c"):
            c.execute(host, (name,))
        c.execute(
            "INSERT INTO threads (host_id, title, created_at) VALUES (1, 'Tax', '2026-11-01')"
        )
        c.execute(
            "INSERT INTO threads (host_id, title, created_at) VALUES (2, 'inbox', '2026-11-01')"
        )
        c.executemany(
            msg, [(1, "sorted", 1), (1, "loose", None), (1, "gone", 99), (2, "b loose", None)]
        )
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        threads = c.execute("SELECT id, host_id, title FROM threads ORDER BY id").fetchall()
        # a gets an Inbox, b's existing one is reused, c has no loose messages and gets none
        assert threads == [(1, 1, "Tax"), (2, 2, "inbox"), (3, 1, "Inbox")]
        rows = c.execute("SELECT text, thread_id FROM messages ORDER BY id").fetchall()
        assert rows == [("sorted", 1), ("loose", 3), ("gone", 3), ("b loose", 2)]
    command.downgrade(cfg, "0027")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT title FROM threads").fetchall() == [("Tax",)]
        assert c.execute("SELECT count(*) FROM messages WHERE thread_id IS NULL").fetchone() == (3,)


def test_guess_kind_from_text():
    from app.core import guess_kind

    assert guess_kind("Amin: EU Teams Entra app secret via drop link") == "human"
    assert guess_kind("Send the saved Slack draft to Moe") == "human"
    assert guess_kind("Ask Moe if he kept a copy") == "human"
    assert guess_kind("Fix flaky draft_pro test order") == "robot"


def test_clear_summarize_asks_the_assistant_then_archive_hides_and_unarchive_restores(client, app):
    setup(client)
    t = new_thread(client, "Hub")
    old = [notify(client, f"old {i}", thread=t["id"])["id"] for i in range(3)]
    ack_all(client)
    client.post(f"/api/threads/{t['id']}/clear-summarize")
    # the assistant gets the request like a message the user typed in the thread
    [d] = pending(client)
    mid = d["id"]
    assert d["cmd"] == "deliver" and d["kind"] == "threads"
    assert d["thread"] == {"id": t["id"], "title": "Hub"}
    assert d["text"] == (
        f"[threads] clear-summarize t{t['id']}: write a summary pin (hub-thread pin t{t['id']} -"
        f' --title "Summary <date>"), then run hub-thread archive t{t["id"]} --before w{mid}'
    )
    ack_all(client)
    q = app.state.broker.subscribe()
    r = client.post(f"{N}/threads/{t['id']}/archive", json={"before": mid}).json()
    assert (r["id"], r["count"]) == (t["id"], 3)
    assert [e for e, _ in drain(q)] == ["archived", "threads"]
    # the view keeps the request, the assistant's context too; archived ones stay in search
    url = f"{H}/messages"
    shown = client.get(url, params={"thread": t["id"]}).json()
    assert [m["id"] for m in shown] == [mid]
    ctx = client.get(f"{N}/threads/{t['id']}/context").json()
    assert [m["id"] for m in ctx["messages"]] == [mid]
    every = client.get(url, params={"thread": t["id"], "archived": True}).json()
    assert [m["id"] for m in every] == [*old, mid]
    hits = client.get("/api/search", params={"q": "old 1"}).json()
    assert old[1] in [h["id"] for h in hits]
    # restorable from the app and with hub-thread unarchive
    assert client.post(f"/api/threads/{t['id']}/unarchive").json()["count"] == 3
    assert len(client.get(url, params={"thread": t["id"]}).json()) == 4
    client.post(f"{N}/threads/{t['id']}/archive", json={})
    assert client.get(url, params={"thread": t["id"]}).json() == []
    r = client.post(f"{N}/threads/{t['id']}/archive", json={"restore": True}).json()
    assert r["count"] == 4


def test_migration_adds_message_archived_at(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        assert "archived_at" in [r[1] for r in c.execute("PRAGMA table_info(messages)")]
    command.downgrade(cfg, "0034")
    with sqlite3.connect(db) as c:
        assert "archived_at" not in [r[1] for r in c.execute("PRAGMA table_info(messages)")]


def test_send_to_selected_agent(client):
    """A message typed while an agent is selected: kept under that agent, delivered as a
    tell-agent line; an agent no longer running gets a normal message tagged with it."""
    setup(client)
    tax = new_thread(client, "Tax return")
    body = {"thread_id": tax["id"], "worker": "Fix VAT", "agent_id": "a1b2"}
    m = send(client, "use the 2025 rate", **body)
    assert m["worker"] == "Fix VAT" and m["text"] == "use the 2025 rate"
    [d] = pending(client)
    assert d["text"] == "tell agent a1b2: use the 2025 rate" and "threads" not in d
    ack_all(client)

    done = send(client, "why that rate?", thread_id=tax["id"], worker="Fix VAT")
    assert done["worker"] == "Fix VAT"
    [d] = pending(client)
    assert d["text"] == "[about agent Fix VAT, not running] why that rate?"
    ack_all(client)

    bad = {"text": "x", "worker": "w", "agent_id": "a; rm -rf /"}
    assert client.post(f"{H}/messages", json=bad).status_code == 422
    assert send(client, "plain")["worker"] is None
