import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pywebpush import WebPushException

from app import push
from app.models import PushSub
from app.push import should_push
from tests.conftest import drain

N = "/api/nodes/test-node"
SUB = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "k", "auth": "a"}}


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def fake(info, data, **kw):
        calls.append((info["endpoint"], data))

    monkeypatch.setattr(push, "webpush", fake)
    return calls


def wait_for(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def subscribe(client, device="device-0001", endpoint=SUB["endpoint"], tz="UTC"):
    sub = {**SUB, "endpoint": endpoint}
    r = client.post(
        "/api/push/subscribe", json={"device_id": device, "subscription": sub, "tz": tz}
    )
    assert r.status_code == 200


def test_rules_events_mute_and_quiet_hours():
    now = datetime(2026, 10, 29, 23, 30, tzinfo=UTC)
    assert should_push({}, "message", now)
    assert not should_push({"enabled": False}, "message", now)
    assert not should_push({"events": ["question"]}, "message", now)
    assert should_push({"events": ["question"]}, "question", now)
    assert not should_push({"muted_until": "2026-10-30T01:00:00Z"}, "message", now)
    assert should_push({"muted_until": "2026-10-29T20:00:00Z"}, "message", now)
    over_midnight = {"quiet_start": "22:00", "quiet_end": "07:00"}
    assert not should_push(over_midnight, "message", now)
    assert should_push(over_midnight, "message", now.replace(hour=12))
    assert not should_push(
        {"quiet_start": "12:00", "quiet_end": "13:00"}, "message", now.replace(hour=12, minute=30)
    )
    # 23:30 UTC is 00:30 in Amsterdam (CET), inside 00:00-06:00 there
    assert not should_push(
        {"quiet_start": "00:00", "quiet_end": "06:00"}, "message", now, "Europe/Amsterdam"
    )
    assert should_push({"quiet_start": "00:00", "quiet_end": "06:00"}, "message", now)


def test_vapid_key_generated_once(client, app, tmp_path):
    k1 = client.get("/api/push/key").json()["public_key"]
    assert len(k1) > 80 and (tmp_path / "vapid_private.pem").exists()
    assert push.load_vapid(tmp_path)[1] == k1


def test_message_and_question_trigger_push(client, sent):
    client.post(f"{N}/register", json={})
    subscribe(client)
    client.post(f"{N}/messages", json={"html": "<b>Build</b> done"})
    assert wait_for(lambda: len(sent) == 1)
    assert '"event": "message"' in sent[0][1] and '"body": "Build done"' in sent[0][1]
    client.post(f"{N}/messages", json={"html": "Deploy?", "buttons": [["Yes"]]})
    assert wait_for(lambda: len(sent) == 2)
    assert '"event": "question"' in sent[1][1] and "waiting on you" in sent[1][1]


def test_per_host_settings_and_presence_suppress(client, sent):
    client.post(f"{N}/register", json={})
    subscribe(client)
    r = client.put(
        "/api/push/settings",
        json={
            "device_id": "device-0001",
            "host": "test-node",
            "settings": {"events": ["question"]},
        },
    )
    assert r.json()["events"] == ["question"]
    client.post(f"{N}/messages", json={"html": "fyi"})
    client.post("/api/push/presence", json={"device_id": "device-0001", "host": "test-node"})
    client.post(f"{N}/messages", json={"html": "q", "buttons": [["A"]]})
    client.post("/api/push/presence", json={"device_id": "device-0001", "host": None})
    client.post(f"{N}/messages", json={"html": "q2", "select": {"options": ["a"]}})
    assert wait_for(lambda: len(sent) == 1)
    time.sleep(0.1)
    assert len(sent) == 1 and '"body": "q2"' in sent[0][1]
    got = client.get("/api/push/settings", params={"device_id": "device-0001", "host": "test-node"})
    assert got.json()["subscribed"] and got.json()["settings"]["events"] == ["question"]


def test_unchecking_one_assistant_keeps_the_others_pushing(client, sent):
    for name in ("test-node", "other-node"):
        client.post(f"/api/nodes/{name}/register", json={})
    subscribe(client)
    r = client.put(
        "/api/push/settings",
        json={
            "device_id": "device-0001",
            "host": "test-node",
            "settings": {"enabled": False},
        },
    )
    assert r.status_code == 200 and r.json()["enabled"] is False
    client.post("/api/nodes/test-node/messages", json={"html": "silenced"})
    client.post("/api/nodes/other-node/messages", json={"html": "still on"})
    assert wait_for(lambda: len(sent) == 1)
    time.sleep(0.1)
    assert len(sent) == 1 and '"body": "still on"' in sent[0][1]
    other = client.get(
        "/api/push/settings", params={"device_id": "device-0001", "host": "other-node"}
    )
    assert other.json()["settings"]["enabled"] is True


def test_agent_finished_and_unknown_state_alerts(client, sent):
    client.post(f"{N}/register", json={})
    subscribe(client)
    agent = {"id": "a1", "description": "Build app"}
    client.post(
        f"{N}/state", json={"master_state": "idle", "agents": {"active": [agent], "finished": []}}
    )
    client.post(f"{N}/state", json={"agents": {"active": [], "finished": [agent]}})
    client.post(f"{N}/state", json={"agents": {"active": [], "finished": [agent]}})
    client.post(f"{N}/state", json={"master_state": "unknown"})
    assert wait_for(lambda: len(sent) == 2)
    time.sleep(0.1)
    assert '"event": "agent"' in sent[0][1] and "Build app" in sent[0][1]
    assert '"event": "alert"' in sent[1][1] and len(sent) == 2


def test_expired_subscription_removed(client, app, monkeypatch):
    def gone(info, data, **kw):
        if info["endpoint"].endswith("dead"):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))

    monkeypatch.setattr(push, "webpush", gone)
    client.post(f"{N}/register", json={})
    subscribe(client, "device-live", "https://push.example/live")
    subscribe(client, "device-dead", "https://push.example/dead")
    client.post(f"{N}/messages", json={"html": "hi"})

    def remaining():
        with app.state.Session() as s:
            return sorted(p.device_id for p in s.query(PushSub))

    assert wait_for(lambda: remaining() == ["device-live"])
    assert client.post("/api/push/test", json={"device_id": "device-live"}).status_code == 200
    assert client.post("/api/push/test", json={"device_id": "device-dead"}).status_code == 404


def test_push_test_reports_status_ignores_rules_and_lists_devices(client, monkeypatch):
    calls = []

    def fake(info, data, **kw):
        calls.append(info["endpoint"])
        if info["endpoint"].endswith("bad"):
            resp = SimpleNamespace(status_code=403, text="invalid JWT")
            raise WebPushException("forbidden", response=resp)
        if info["endpoint"].endswith("gone"):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410, text=""))
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr(push, "webpush", fake)
    subscribe(client, "device-good", "https://fcm.googleapis.com/fcm/send/good")
    subscribe(client, "device-bad", "https://web.push.apple.com/bad")
    subscribe(client, "device-gone", "https://push.example/gone")
    # muted, quiet all day and viewing this host: the test still goes out, only to this device
    client.put(
        "/api/push/settings",
        json={
            "device_id": "device-good",
            "host": "test-node",
            "settings": {"muted_until": "2999-01-01T00:00:00Z", "quiet_start": "00:00"},
        },
    )
    client.post("/api/push/presence", json={"device_id": "device-good", "host": "test-node"})
    r = client.post("/api/push/test", json={"device_id": "device-good"})
    assert r.json() == {"ok": True, "status": 201}
    assert calls == ["https://fcm.googleapis.com/fcm/send/good"]
    bad = client.post("/api/push/test", json={"device_id": "device-bad"})
    assert bad.status_code == 502 and bad.json()["detail"] == "push service 403: invalid JWT"
    gone = client.post("/api/push/test", json={"device_id": "device-gone"})
    assert gone.status_code == 410
    listed = client.get("/api/push/devices").json()
    assert [(d["device_id"], d["service"]) for d in listed] == [
        ("device-good", "fcm.googleapis.com"),
        ("device-bad", "web.push.apple.com"),
    ]
    assert listed[0]["created_at"] and "endpoint" not in listed[0]


def test_visible_app_suppresses_message_pushes_for_all_hosts(client, app, sent, monkeypatch):
    client.post(f"{N}/register", json={})
    subscribe(client)
    pusher = app.state.pusher
    # app open and visible on another host: messages from test-node show as an in-app toast
    client.post(
        "/api/push/presence", json={"device_id": "device-0001", "host": "other", "visible": True}
    )
    client.post(f"{N}/messages", json={"html": "while open"})
    time.sleep(0.2)
    assert sent == []
    assert pusher.suppressed("device-0001", "test-node", "question")
    assert not pusher.suppressed("device-0001", "test-node", "alert")  # other host's alert
    assert pusher.suppressed("device-0001", "other", "alert")  # the open host's alert
    # app hidden: OS push as before
    client.post("/api/push/presence", json={"device_id": "device-0001", "visible": False})
    client.post(f"{N}/messages", json={"html": "while hidden"})
    assert wait_for(lambda: len(sent) == 1) and '"body": "while hidden"' in sent[0][1]
    # a stale "visible" report (no heartbeat for 45 s) no longer suppresses
    client.post(
        "/api/push/presence", json={"device_id": "device-0001", "host": "other", "visible": True}
    )
    now = time.monotonic()
    monkeypatch.setattr(push.time, "monotonic", lambda: now + push.PRESENCE_TTL + 1)
    assert not pusher.suppressed("device-0001", "test-node", "message")


def test_muted_host_skips_push_on_every_device(client, app, sent):
    client.post(f"{N}/register", json={})
    client.post("/api/nodes/other-node/register", json={})
    subscribe(client, "device-phone", "https://push.example/phone")
    subscribe(client, "device-mac", "https://push.example/mac")
    q = app.state.broker.subscribe()
    # muted from the phone: silences the Mac too
    mute = {"device_id": "device-phone", "host": "test-node", "muted": True}
    assert client.put("/api/push/mutes", json=mute).json() == ["test-node"]
    assert client.put("/api/push/mutes", json=mute).json() == ["test-node"]  # idempotent
    assert client.get("/api/push/mutes", params={"device_id": "device-mac"}).json() == ["test-node"]
    events = drain(q)
    assert ("mutes", {"hosts": ["test-node"]}) in events
    assert any(e == "host" and d["name"] == "test-node" and d["muted"] for e, d in events)
    client.post(f"{N}/messages", json={"html": "build done"})
    client.post(f"{N}/messages", json={"html": "Deploy?", "buttons": [["Yes"]]})
    client.post("/api/nodes/other-node/messages", json={"html": "from other"})
    assert wait_for(lambda: len(sent) == 2)
    time.sleep(0.1)
    by_device = sorted((e.rsplit("/", 1)[1], '"host": "test-node"' in d) for e, d in sent)
    assert by_device == [("mac", False), ("phone", False)]
    # unmute (no device id needed): every device gets test-node again
    sent.clear()
    assert client.put("/api/push/mutes", json={"host": "test-node", "muted": False}).json() == []
    client.post(f"{N}/messages", json={"html": "again"})
    assert wait_for(lambda: len(sent) == 2)
    assert client.put("/api/push/mutes", json={"host": "nope", "muted": True}).status_code == 404


def test_muted_thread_skips_push_on_every_device(client, app, sent):
    client.post(f"{N}/register", json={})
    subscribe(client, "device-phone", "https://push.example/phone")
    subscribe(client, "device-mac", "https://push.example/mac")
    quiet = client.post("/api/hosts/test-node/threads", json={"title": "Quiet"}).json()
    loud = client.post("/api/hosts/test-node/threads", json={"title": "Loud"}).json()
    q = app.state.broker.subscribe()
    r = client.put(f"/api/threads/{quiet['id']}/mute", json={"muted": True})
    assert r.json()["muted"] is True
    events = drain(q)
    assert any(e == "threads" and any(t["muted"] for t in d["threads"]) for e, d in events)
    # muted thread: no push for a reply or a question; the message still lands
    client.post(f"{N}/messages", json={"html": "build done", "thread": quiet["id"]})
    ask = {"html": "Deploy?", "buttons": [["Yes"]], "thread": quiet["id"]}
    client.post(f"{N}/messages", json=ask)
    client.post(f"{N}/messages", json={"html": "other thread", "thread": loud["id"]})
    assert wait_for(lambda: len(sent) == 2)
    time.sleep(0.1)
    assert all("other thread" in d for _, d in sent)
    threads = client.get("/api/hosts/test-node/threads").json()
    assert next(t for t in threads if t["id"] == quiet["id"])["count"] == 2
    # unmuted: pushes again
    sent.clear()
    r = client.put(f"/api/threads/{quiet['id']}/mute", json={"muted": False})
    assert r.json()["muted"] is False
    client.post(f"{N}/messages", json={"html": "again", "thread": quiet["id"]})
    assert wait_for(lambda: len(sent) == 2)
    assert client.put("/api/threads/999/mute", json={"muted": True}).status_code == 404


def test_push_titles_use_the_renamed_display_name(client, sent):
    client.post(f"{N}/register", json={})
    subscribe(client)
    client.put("/api/hosts/test-node/display-name", json={"display_name": "Laptop"})
    client.post(f"{N}/messages", json={"html": "Build done"})
    client.post(f"{N}/messages", json={"html": "Deploy?", "buttons": [["Yes"]]})
    agent = {"id": "a1", "description": "Build app"}
    client.post(f"{N}/state", json={"agents": {"active": [agent], "finished": []}})
    client.post(f"{N}/state", json={"agents": {"active": [], "finished": [agent]}})
    assert wait_for(lambda: len(sent) == 3)
    titles = sorted(json.loads(d)["title"] for _, d in sent)
    assert titles == ["Laptop", "Laptop: agent finished", "Laptop: waiting on you"]
    # routing keeps the technical name: the tap opens the host by name
    assert all(json.loads(d)["host"] == "test-node" for _, d in sent)
