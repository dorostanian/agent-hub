"""Per-assistant settings: capabilities, the node's info snapshot, refresh and actions."""

import time

from sqlalchemy import select

from app.hostinfo import MemoryCache
from app.models import Delivery, Host
from tests.conftest import drain

N = "/api/nodes/n1"
CAPS = {
    "providers": [],
    "agent": "claude",
    "version": "2.1.312",
    "account": True,
    "mcp": True,
    "model": True,
    "compact": True,
    "schedules": "launchd",
    "rules": True,
    "knowledge": True,
    "job_settings": True,
    "job_schedule": True,
    "later": True,
}


def pending(client, node="n1"):
    return client.get(f"/api/nodes/{node}/pending").json()


def test_capabilities_at_register_and_older_node(client):
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "extra": 1}})
    [h] = client.get("/api/hosts").json()
    assert h["capabilities"] == {**CAPS, "agent_hook": None}
    assert client.get("/api/hosts/n1/settings").json() == {
        "host": "n1",
        "capabilities": {**CAPS, "agent_hook": None},
        "info": {},
        "jobs": {},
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
    c = MemoryCache(ttl=60)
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


def test_later_edit_run_delete_queue_node_commands(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    later = [{"id": "l3", "at": "2026-11-25T15:00:00+01:00", "prompt": "ping"}]
    client.put(f"{N}/info", json={"parts": {"schedules": {"jobs": [], "later": later}}})
    base = "/api/hosts/n1/settings/later"
    assert client.put(f"{base}/l9", json={"prompt": "x"}).status_code == 404
    assert client.put(f"{base}/l3", json={}).status_code == 400
    r = client.put(f"{base}/l3", json={"when": "16:00", "prompt": "ping again"})
    assert r.status_code == 200
    [d] = pending(client)
    assert (d["cmd"], d["action"], d["id"], d["when"], d["prompt"]) == (
        "later",
        "edit",
        "l3",
        "16:00",
        "ping again",
    )
    assert d["req"] == r.json()["req"]
    assert client.post(f"{base}/l3/run").status_code == 200
    assert client.delete(f"{base}/l3").status_code == 200
    assert [(d["action"], d["id"]) for d in pending(client)][-2:] == [
        ("run", "l3"),
        ("delete", "l3"),
    ]
    # an older node without the later command
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "later": None}})
    assert client.delete(f"{base}/l3").status_code == 409


def test_reload_rules_sends_line(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    assert client.post("/api/hosts/n1/settings/rules/reload").status_code == 200
    [d] = pending(client)
    assert d["cmd"] == "raw" and d["text"] == "[web] [rules] re-read" and d["ttl"] == 120
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "rules": False}})
    assert client.post("/api/hosts/n1/settings/rules/reload").status_code == 409


KNOWLEDGE = {
    "dir": "/Users/x/.claude/projects/-Users-x-w/memory",
    "count": 1,
    "facts": [
        {
            "file": "wife.md",
            "name": "wife",
            "description": "PRIVATE wife phone",
            "type": "user",
            "body": "PRIVATE +31 6",
        }
    ],
    "sections": ["People"],
    "proposals": [{"id": "k1a2b3c", "op": "edit", "file": "wife.md", "summary": "PRIVATE x"}],
}


def stored_info(app) -> dict:
    with app.state.Session() as s:
        return s.scalar(select(Host).where(Host.name == "n1")).info


def test_knowledge_listing_kept_in_memory_only(client, app):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    q = app.state.broker.subscribe()
    client.put(f"{N}/info", json={"parts": {"knowledge": KNOWLEDGE}, "req": "r1"})
    [ev] = [d for e, d in drain(q) if e == "host_info"]
    assert ev["req"] == "r1" and ev["parts"]["knowledge"]["facts"] == KNOWLEDGE["facts"]
    got = client.get("/api/hosts/n1/settings").json()["info"]["knowledge"]
    assert got["facts"][0]["body"] == "PRIVATE +31 6" and got["proposals"][0]["id"] == "k1a2b3c"
    assert (got["count"], got["pending"]) == (1, 1)
    stored = stored_info(app)["knowledge"]
    assert "PRIVATE" not in str(stored_info(app))
    assert set(stored) == {"dir", "count", "pending", "at"}
    # after the memory ttl only the counts are left
    app.state.knowledge.ttl = 0
    time.sleep(0.01)
    got = client.get("/api/hosts/n1/settings").json()["info"]["knowledge"]
    assert got["facts"] is None and got["proposals"] is None and got["count"] == 1
    # the listing carries text: larger than other parts, still bounded
    big = {**KNOWLEDGE, "facts": [{"file": "a.md", "body": "x" * 300_000}]}
    assert client.put(f"{N}/info", json={"parts": {"knowledge": big}}).status_code == 200
    huge = {**KNOWLEDGE, "facts": [{"file": "a.md", "body": "x" * 1_100_000}]}
    assert client.put(f"{N}/info", json={"parts": {"knowledge": huge}}).status_code == 413


def test_knowledge_change_relayed_through_memory_once(client, app):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    change = {
        "op": "edit",
        "file": "wife.md",
        "description": "PRIVATE new",
        "body": "PRIVATE +31 6 1111",
    }
    r = client.post("/api/hosts/n1/settings/knowledge", json=change)
    assert r.status_code == 200
    [d] = pending(client)
    assert d == {
        "cmd": "knowledge",
        "req": r.json()["req"],
        "ttl": 120,
        "at": d["at"],
        "delivery": d["delivery"],
    }
    with app.state.Session() as s:
        assert "PRIVATE" not in str([x.payload for x in s.scalars(select(Delivery))])
    # another node cannot take it; this node gets it once
    assert client.get(f"/api/nodes/n2/knowledge/{d['req']}").status_code == 404
    assert client.get(f"{N}/knowledge/{d['req']}").json() == change
    assert client.get(f"{N}/knowledge/{d['req']}").status_code == 404
    # delete relays only the file; an expired change is gone
    r = client.post(
        "/api/hosts/n1/settings/knowledge", json={"op": "delete", "file": "wife.md", "body": "x"}
    )
    app.state.knowledge_changes.ttl = 0
    time.sleep(0.01)
    assert client.get(f"{N}/knowledge/{r.json()['req']}").status_code == 404
    app.state.knowledge_changes.ttl = 60
    r = client.post("/api/hosts/n1/settings/knowledge", json={"op": "delete", "file": "wife.md"})
    assert client.get(f"{N}/knowledge/{r.json()['req']}").json() == {
        "op": "delete",
        "file": "wife.md",
    }


def test_knowledge_change_validated(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    url = "/api/hosts/n1/settings/knowledge"
    for bad in (
        {"op": "edit", "file": "MEMORY.md", "body": "x"},
        {"op": "edit", "file": "../x.md", "body": "x"},
        {"op": "edit", "file": "sub/x.md", "body": "x"},
        {"op": "edit", "file": "x.txt", "body": "x"},
        {"op": "edit", "file": "x.md", "type": "User Type"},
        {"op": "edit", "file": "x.md", "body": "x" * 30_001},
        {"op": "add", "file": "x.md", "type": "user", "description": "d"},
        {"op": "chmod", "file": "x.md"},
    ):
        assert client.post(url, json=bad).status_code == 422, bad
    assert pending(client) == []
    # a node without a memory dir, or one older than this
    for caps in ({**CAPS, "knowledge": False}, {k: v for k, v in CAPS.items() if k != "knowledge"}):
        client.post(f"{N}/register", json={"capabilities": caps})
        assert client.post(url, json={"op": "delete", "file": "x.md"}).status_code == 409
    assert (
        client.post("/api/hosts/n1/settings/refresh", json={"parts": ["knowledge"]}).status_code
        == 200
    )


def test_connector_health_cleaned_and_failing_ones_on_the_top_bar(client, app):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    q = app.state.broker.subscribe()
    items = [
        {"name": "Telegram bot", "kind": "api-token", "health": "ok", "token": "secret"},
        {"name": "superhuman", "kind": "cloud-mcp", "health": "failing", "error": "needs login"},
        {"name": "gog", "kind": "cli-oauth", "health": "unknown", "error": "timed out"},
        {"name": "claude.ai Tavily", "kind": "cloud-mcp", "health": "off", "error": "x" * 500},
    ]
    part = {"items": items, "checked_at": "2026-11-02T09:00:00Z"}
    client.put(f"{N}/info", json={"parts": {"connectors": part}})
    stored = client.get("/api/hosts/n1/settings").json()["info"]["connectors"]
    assert "token" not in stored["items"][0] and len(stored["items"][3]["error"]) == 120
    [h] = client.get("/api/hosts").json()
    assert [(a["name"], a["health"]) for a in h["connector_alerts"]] == [
        ("superhuman", "failing"),
        ("gog", "unknown"),
    ]
    # the header updates live: a host event follows the info push
    assert [d["connector_alerts"][0]["name"] for e, d in drain(q) if e == "host"] == ["superhuman"]
    # older nodes (MCP server list only) raise no alert
    client.put(f"{N}/info", json={"parts": {"connectors": {"servers": [{"name": "x"}]}}})
    assert client.get("/api/hosts").json()[0]["connector_alerts"] == []


def test_connector_switch_queued_only_for_switchable_mcp_servers(client, app):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    items = [
        {"name": "claude.ai Slack", "kind": "cloud-mcp", "health": "ok", "toggle": True},
        {"name": "gist", "kind": "local-mcp", "health": "off", "toggle": True, "disabled": True},
        {"name": "computer-use", "kind": "local-mcp", "health": "ok", "scope": "built-in"},
        {"name": "gog", "kind": "cli-oauth", "health": "ok", "toggle": "yes"},
    ]
    part = {"items": items, "restart": ["gist", 3, "x" * 300]}
    client.put(f"{N}/info", json={"parts": {"connectors": part}})
    stored = client.get("/api/hosts/n1/settings").json()["info"]["connectors"]
    by = {i["name"]: i for i in stored["items"]}
    assert by["gist"]["toggle"] is True and by["gist"]["disabled"] is True
    assert "toggle" not in by["computer-use"] and "toggle" not in by["gog"]  # flags are bools
    assert stored["restart"] == ["gist", "x" * 100]

    url = "/api/hosts/n1/settings/connectors"
    r = client.put(url, json={"name": "claude.ai Slack", "enabled": False})
    assert r.status_code == 200
    [d] = pending(client)
    want = ("connector", "claude.ai Slack", False, 120)
    assert (d["cmd"], d["name"], d["enabled"], d["ttl"]) == want
    assert d["req"] == r.json()["req"]
    assert client.put(url, json={"name": "nope", "enabled": False}).status_code == 404
    assert client.put(url, json={"name": "computer-use", "enabled": False}).status_code == 409
    assert client.put(url, json={"name": "gog", "enabled": False}).status_code == 409
    assert client.put(url, json={"name": "gist"}).status_code == 422
    # a host whose agent is not claude has no MCP config to write
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "mcp": False}})
    assert client.put(url, json={"name": "gist", "enabled": True}).status_code == 409
