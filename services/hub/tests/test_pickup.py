from datetime import timedelta

from app import pickup
from app.core import now
from app.models import Message

N = "/api/nodes/test-node"
H = "/api/hosts/test-node"


def busy(client, state="busy"):
    client.post(f"{N}/register", json={})
    client.post(f"{N}/state", json={"master_state": state})


def notices(client, mid):
    return [
        m
        for m in client.get(f"{H}/messages").json()
        if m["kind"] == "notice" and m["reply_to"] == mid
    ]


def age_seen(app, mid, seconds):
    with app.state.Session() as s:
        m = s.get(Message, mid)
        m.seen_at = now() - timedelta(seconds=seconds)
        s.commit()


def test_receipt_when_the_session_is_busy(client):
    busy(client)
    m = client.post(f"{H}/messages", json={"text": "status?"}).json()
    [n] = notices(client, m["id"])
    assert n["text"] == pickup.RECEIPT and n["thread_id"] == m["thread_id"]
    # the receipt is no answer: "Go to answer" stays empty
    assert client.get(f"/api/messages/{m['id']}/replies").json() == []


def test_receipt_while_compacting_but_not_when_idle_or_for_taps(client):
    busy(client, "compacting")
    m = client.post(f"{H}/messages", json={"text": "x"}).json()
    assert len(notices(client, m["id"])) == 1
    client.post(f"{N}/state", json={"master_state": "idle"})
    m = client.post(f"{H}/messages", json={"text": "y"}).json()
    assert notices(client, m["id"]) == []


def test_watchdog_ends_the_turn_for_a_message_nobody_picked_up(client, app):
    busy(client)
    m = client.post(f"{H}/messages", json={"text": "hello?"}).json()
    client.get(f"{N}/pending")  # the deliver command
    client.post(f"{N}/messages/{m['id']}/seen")
    with app.state.Session() as s:
        assert pickup.check(app, s) == []  # seen just now
    age_seen(app, m["id"], 61)
    with app.state.Session() as s:
        assert pickup.check(app, s) == [m["id"]]
    texts = [n["text"] for n in notices(client, m["id"])]
    assert texts == [pickup.RECEIPT, pickup.STUCK]
    [d] = [d for d in client.get(f"{N}/pending").json() if d["cmd"] == "unstick"]
    assert d["ids"] == [m["id"]] and d["ttl"] == pickup.UNSTICK_TTL
    # once only
    with app.state.Session() as s:
        assert pickup.check(app, s) == []


def test_watchdog_leaves_picked_up_idle_and_old_messages_alone(client, app):
    busy(client)
    reacted = client.post(f"{H}/messages", json={"text": "a"}).json()
    replied = client.post(f"{H}/messages", json={"text": "b"}).json()
    worked = client.post(f"{H}/messages", json={"text": "c"}).json()
    old = client.post(f"{H}/messages", json={"text": "d"}).json()
    client.post(f"{N}/react", json={"id": reacted["id"], "emoji": "👀"})
    client.post(f"{N}/messages", json={"html": "on it", "reply_to": replied["id"]})
    client.post(f"{N}/messages/{worked['id']}/progress", json={"text": "tests pass"})
    for m in (reacted, replied, worked, old):
        age_seen(app, m["id"], 120)
    with app.state.Session() as s:
        o = s.get(Message, old["id"])
        o.created_at = now() - pickup.PICKUP_WINDOW - timedelta(minutes=1)
        s.commit()
        assert pickup.check(app, s) == []
    # not seen yet (never typed in): the node's own alert covers it
    m = client.post(f"{H}/messages", json={"text": "e"}).json()
    with app.state.Session() as s:
        assert pickup.check(app, s) == []
    client.post(f"{N}/messages/{m['id']}/seen")
    age_seen(app, m["id"], 120)
    client.post(f"{N}/state", json={"master_state": "idle"})
    with app.state.Session() as s:
        assert pickup.check(app, s) == []


def test_progress_line_from_a_worker(client):
    busy(client, "idle")
    m = client.post(f"{H}/messages", json={"text": "fix it"}).json()
    r = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "tests <pass>\n next: push"})
    n = r.json()
    assert r.status_code == 200 and n["kind"] == "notice" and n["reply_to"] == m["id"]
    assert n["text"] == "⏳ tests &lt;pass&gt; next: push"
    assert n["thread_id"] == m["thread_id"]
    assert n["worker"] == "fix it"  # old callers send no name: named after the request
    # only this node's messages
    client.post("/api/nodes/other/register", json={})
    r = client.post(f"/api/nodes/other/messages/{m['id']}/progress", json={"text": "x"})
    assert r.status_code == 404


def test_unnamed_progress_is_named_after_the_reply_or_request(client):
    busy(client, "idle")
    m = client.post(
        f"{H}/messages", json={"text": "[w12] please merge both PRs now. thanks"}
    ).json()
    n = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "a"}).json()
    assert n["worker"] == "please merge both PRs now"  # the request's first clause
    html_ = "🚦 <b>Merging #13863, then #13864!</b><br>A worker checks CI"
    client.post(f"{N}/messages", json={"html": html_, "reply_to": m["id"]})
    for name in (None, "worker w34868", "w34868", " "):
        n = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "b", "name": name})
        assert n.json()["worker"] == "Merging #13863, then #13864"  # the reply's bold title
    n = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "c", "name": "Fix CI"})
    assert n.json()["worker"] == "Fix CI"


def test_unnamed_progress_takes_the_one_named_worker_of_its_request(client):
    busy(client, "idle")
    m = client.post(f"{H}/messages", json={"text": "all cases green please"}).json()
    client.post(f"{N}/messages", json={"html": "🎯 <b>Goal set</b><br>plan", "reply_to": m["id"]})
    url = f"{N}/messages/{m['id']}/progress"
    client.post(url, json={"text": "a", "name": "Eval cases for Roos items"})
    n = client.post(url, json={"text": "b"}).json()
    assert n["worker"] == "Eval cases for Roos items"  # not "Goal set"
    # two named workers: the one that reported last, never a third name like "Goal set"
    client.post(url, json={"text": "c", "name": "Build agent gaps"})
    assert client.post(url, json={"text": "d"}).json()["worker"] == "Build agent gaps"
    client.post(url, json={"text": "e", "name": "Eval cases for Roos items"})
    assert client.post(url, json={"text": "f"}).json()["worker"] == "Eval cases for Roos items"


def test_title_is_short_and_plain():
    from app.pickup import title

    assert title("✅ <b>Done</b>") == "Done"
    assert title("w123") is None and title("🚦") is None
    long = "Restart the leanline demo server on the tailscale host and then check it"
    assert title(long) == "Restart the leanline demo server on"
    assert len(title("x" * 80)) <= 40


def test_progress_line_carries_the_worker_name(client):
    busy(client, "idle")
    m = client.post(f"{H}/messages", json={"text": "fix it"}).json()
    name = "Restart  leanline\n demo " + "x" * 200
    n = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "a", "name": name}).json()
    assert n["worker"] == ("Restart leanline demo " + "x" * 200)[:100]
    assert client.get(f"/api/messages/{m['id']}/thread").json() == {
        "thread_id": m["thread_id"],
        "archived": False,
    }


def test_delete_one_progress_row_only(client, app):
    from tests.conftest import drain

    busy(client, "idle")
    m = client.post(f"{H}/messages", json={"text": "fix it"}).json()
    a = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "a", "name": "Fix CI"})
    b = client.post(f"{N}/messages/{m['id']}/progress", json={"text": "b", "name": "Fix CI"})
    reply = client.post(f"{N}/messages", json={"html": "done", "reply_to": m["id"]}).json()
    q = app.state.broker.subscribe()
    r = client.delete(f"/api/messages/{a.json()['id']}")
    assert r.json() == {"ok": True, "deleted": [a.json()["id"]]}
    assert (
        "messages_deleted",
        {"host": "test-node", "thread_id": m["thread_id"], "ids": [a.json()["id"]]},
    ) in drain(q)
    ids = [x["id"] for x in client.get(f"{H}/messages").json()]
    assert a.json()["id"] not in ids and b.json()["id"] in ids
    # the user's and the assistant's messages are not deletable here
    assert client.delete(f"/api/messages/{m['id']}").status_code == 409
    assert client.delete(f"/api/messages/{reply['id']}").status_code == 409
    assert client.delete("/api/messages/999999").status_code == 404


def test_delete_all_rows_of_one_subagent(client, app):
    busy(client, "idle")
    m = client.post(f"{H}/messages", json={"text": "fix it"}).json()
    other = client.post(f"{H}/messages", json={"text": "other"}).json()
    rows = [
        client.post(f"{N}/messages/{m['id']}/progress", json={"text": t, "name": "Fix CI"}).json()
        for t in "abc"
    ]
    keep = client.post(
        f"{N}/messages/{other['id']}/progress", json={"text": "x", "name": "Deploy"}
    ).json()
    # a row with no name is listed as `worker w<request>`
    with app.state.Session() as s:
        s.get(Message, keep["id"]).worker = None
        s.commit()
    tid = m["thread_id"]
    r = client.delete(f"/api/threads/{tid}/workers", params={"name": "Fix CI"})
    assert r.json() == {"ok": True, "deleted": [x["id"] for x in rows]}
    ids = [x["id"] for x in client.get(f"{H}/messages").json()]
    assert m["id"] in ids and keep["id"] in ids and not any(x["id"] in ids for x in rows)
    assert (
        client.delete(f"/api/threads/{tid}/workers", params={"name": "Fix CI"}).status_code == 404
    )
    r = client.delete(f"/api/threads/{tid}/workers", params={"name": f"worker w{other['id']}"})
    assert r.json()["deleted"] == [keep["id"]]
    assert client.delete("/api/threads/999999/workers", params={"name": "x"}).status_code == 404
