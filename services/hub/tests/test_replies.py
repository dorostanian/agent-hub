from tests.test_threads import N, new_thread, notify, send, setup


def test_replies_list_the_assistant_answers_with_their_thread(client):
    setup(client)
    tax = new_thread(client, "Tax return")
    car = new_thread(client, "Car lease")
    asked = send(client, "question", thread_id=tax["id"])
    first = notify(client, "answer", reply_to=asked["id"])
    # the user's own follow-up and the node's delivery alert are no answers
    send(client, "and also", reply_to=asked["id"])
    client.post(
        f"{N}/messages",
        json={
            "html": f"⚠️ #w{asked['id']} may not have reached the assistant",
            "reply_to": asked["id"],
        },
    )
    other = notify(client, "split off", reply_to=asked["id"], thread=car["id"])
    r = client.get(f"/api/messages/{asked['id']}/replies")
    assert r.status_code == 200
    assert r.json() == [
        {"id": first["id"], "thread_id": tax["id"]},
        {"id": other["id"], "thread_id": car["id"]},
    ]
    # an assistant message with no reply to it, and a missing message
    assert client.get(f"/api/messages/{first['id']}/replies").json() == []
    assert client.get("/api/messages/99999/replies").status_code == 404


def test_replies_need_an_unlocked_browser(client, anon):
    setup(client)
    asked = send(client, "question")
    assert anon.get(f"/api/messages/{asked['id']}/replies").status_code == 401
