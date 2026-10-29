"""Per-assistant settings: capabilities, the node's info snapshot, refresh and actions."""

import time

from sqlalchemy import select

from app.hostinfo import LocalRules
from app.models import Host
from tests.conftest import drain

N = "/api/nodes/n1"
CAPS = {
    "agent": "claude",
    "version": "2.1.312",
    "account": True,
    "mcp": True,
    "model": True,
    "compact": True,
    "schedules": "launchd",
    "rules": True,
}


def pending(client, node="n1"):
    return client.get(f"/api/nodes/{node}/pending").json()


def test_capabilities_at_register_and_older_node(client):
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "extra": 1}})
    [h] = client.get("/api/hosts").json()
    assert h["capabilities"] == CAPS
    assert client.get("/api/hosts/n1/settings").json() == {
        "host": "n1",
        "capabilities": CAPS,
        "info": {},
    }
    # the same host after a downgrade (or an old node): nothing reported, UI says update
    client.post(f"{N}/register", json={})
    assert client.get("/api/hosts").json()[0]["capabilities"] is None
    r = client.post("/api/hosts/n1/settings/refresh", json={"parts": ["account"]})
    assert r.status_code == 409 and "node:update" in r.text


def test_info_partial_merge_with_times_and_sse(client, app):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    q = app.state.broker.subscribe()
    host = {"description": "Personal", "model": "claude-opus-5-5", "compact_at": 120000}
    client.put(f"{N}/info", json={"parts": {"host": host}, "req": "r1"})
    client.put(f"{N}/info", json={"parts": {"schedules": {"jobs": []}}})
    info = client.get("/api/hosts/n1/settings").json()["info"]
    assert set(info) == {"host", "schedules"}
    assert info["host"]["model"] == "claude-opus-5-5" and info["host"]["at"].endswith("Z")
    events = [d for e, d in drain(q) if e == "host_info"]
    assert events[0]["host"] == "n1" and events[0]["req"] == "r1"
    assert set(events[0]["parts"]) == {"host"} and set(events[1]["parts"]) == {"schedules"}
    # unknown sections are refused
    assert client.put(f"{N}/info", json={"parts": {"secrets": {}}}).status_code == 422


def test_account_keeps_only_allowlisted_fields(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    account = {
        "loggedIn": True,
        "email": "a@b.c",
        "subscriptionType": "team",
        "accessToken": "sk-ant-oat-x",
        "env": {"ANTHROPIC_API_KEY": "x"},
        "oauth": {"displayName": "A", "seatTier": "x", "accountUuid": "u", "refreshToken": "t"},
    }
    client.put(f"{N}/info", json={"parts": {"account": account}})
    got = client.get("/api/hosts/n1/settings").json()["info"]["account"]
    assert set(got) == {"loggedIn", "email", "subscriptionType", "oauth", "at"}
    assert got["oauth"] == {"displayName": "A", "seatTier": "x"}


def test_rules_local_text_never_stored(client, app):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    q = app.state.broker.subscribe()
    rules = {
        "shared": {"text": "# rules", "sha": "abc1234", "dirty": False, "ahead": 0, "behind": 1},
        "local": {"exists": True, "bytes": 15},
        "local_text": "PRIVATE people",
    }
    client.put(f"{N}/info", json={"parts": {"rules": rules}})
    [ev] = [d for e, d in drain(q) if e == "host_info"]
    assert ev["parts"]["rules"]["local_text"] == "PRIVATE people"
    got = client.get("/api/hosts/n1/settings").json()["info"]["rules"]
    assert got["local_text"] == "PRIVATE people" and got["shared"]["behind"] == 1
    with app.state.Session() as s:
        stored = s.scalar(select(Host).where(Host.name == "n1")).info
    assert "PRIVATE" not in str(stored) and "local_text" not in stored["rules"]
    # after the memory ttl the text is gone, the rest stays
    app.state.local_rules.ttl = 0
    time.sleep(0.01)
    got = client.get("/api/hosts/n1/settings").json()["info"]["rules"]
    assert got["local_text"] is None and got["local"]["exists"] is True


def test_local_rules_cache():
    c = LocalRules(ttl=60)
    c.put("a", "x")
    assert c.get("a") == "x" and c.get("b") is None
    c.put("a", None)
    assert c.get("a") is None


def test_oversized_part_refused(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    big = {"shared": {"text": "x" * 200_000}}
    assert client.put(f"{N}/info", json={"parts": {"rules": big}}).status_code == 413


def test_refresh_queues_info_command_with_req_and_ttl(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    r = client.post(
        "/api/hosts/n1/settings/refresh", json={"parts": ["connectors", "mcp_live", "connectors"]}
    ).json()
    [d] = pending(client)
    assert d["cmd"] == "info" and d["parts"] == ["connectors", "mcp_live"]
    assert d["req"] == r["req"] and d["ttl"] == 120 and d["at"].endswith("Z")
    bad = client.post("/api/hosts/n1/settings/refresh", json={"parts": ["keychain"]})
    assert bad.status_code == 422


def test_run_job_only_allowlisted_and_reported(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    jobs = [{"job": "brief", "label": "com.agent-hub.assistant-brief"}, {"job": "session"}]
    client.put(f"{N}/info", json={"parts": {"schedules": {"jobs": jobs}}})
    assert client.post("/api/hosts/n1/settings/schedules/session/run").status_code == 400
    assert client.post("/api/hosts/n1/settings/schedules/checkin/run").status_code == 404
    r = client.post("/api/hosts/n1/settings/schedules/brief/run")
    assert r.status_code == 200
    [d] = pending(client)
    assert (d["cmd"], d["job"], d["req"], d["ttl"]) == ("kickstart", "brief", r.json()["req"], 120)
    # a host that does not report launchd schedules cannot run jobs
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "schedules": None}})
    assert client.post("/api/hosts/n1/settings/schedules/brief/run").status_code == 409


def test_reload_rules_sends_line(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    assert client.post("/api/hosts/n1/settings/rules/reload").status_code == 200
    [d] = pending(client)
    assert d["cmd"] == "raw" and d["text"] == "[web] [rules] re-read" and d["ttl"] == 120
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "rules": False}})
    assert client.post("/api/hosts/n1/settings/rules/reload").status_code == 409
