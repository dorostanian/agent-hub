import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config

from tests.conftest import drain

N = "/api/nodes/test-node"
ROOT = Path(__file__).resolve().parent.parent


def pending(client, node="test-node"):
    return client.get(f"/api/nodes/{node}/pending").json()


def effort_cmds(client, node="test-node"):
    return [(d["main"], d["agents"]) for d in pending(client, node) if d["cmd"] == "effort"]


def url(host="test-node"):
    return f"/api/hosts/{host}/settings/effort"


def test_defaults_are_not_pushed_until_saved(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    assert client.get(url()).json() == {
        "main": "low",
        "agents": "xhigh",
        "max_agents": 6,
        "saved": False,
    }
    assert effort_cmds(client) == []
    assert client.get(url("nope")).status_code == 404


def test_put_queues_only_to_its_host_once(client, app):
    client.post(f"{N}/register", json={"features": ["effort"]})
    client.post("/api/nodes/other/register", json={"features": ["effort"]})
    q = app.state.broker.subscribe()
    r = client.put(url(), json={"main": "medium"})
    assert r.status_code == 200
    body = r.json()
    assert (body["main"], body["agents"], body["saved"], body["queued"]) == (
        "medium",
        "xhigh",
        True,
        True,
    )
    hosts = [d for e, d in drain(q) if e == "host" and d["name"] == "test-node"]
    assert hosts[-1]["effort"] == {
        "main": "medium",
        "agents": "xhigh",
        "max_agents": 6,
        "saved": True,
    }
    assert effort_cmds(client) == [("medium", "xhigh")]
    assert effort_cmds(client, "other") == []
    assert client.get(url("other")).json()["saved"] is False
    # same levels again: nothing new queued
    assert client.put(url(), json={"main": "medium"}).json()["queued"] is False
    assert len(effort_cmds(client)) == 1


def test_hosts_keep_their_own_levels(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    client.post("/api/nodes/other/register", json={"features": ["effort"]})
    client.put(url(), json={"main": "high"})
    client.put(url("other"), json={"agents": "max"})
    hosts = {h["name"]: h["effort"] for h in client.get("/api/hosts").json()}
    assert (hosts["test-node"]["main"], hosts["test-node"]["agents"]) == ("high", "xhigh")
    assert (hosts["other"]["main"], hosts["other"]["agents"]) == ("low", "max")


def test_reconnect_delivers_only_when_changed(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    client.put(url(), json={"main": "low", "agents": "high"})
    [d] = [d for d in pending(client) if d["cmd"] == "effort"]
    client.post(f"{N}/ack", json={"ids": [d["delivery"]]})
    client.post(f"{N}/register", json={"features": ["effort"]})  # reconnect
    assert effort_cmds(client) == []


def test_old_node_gets_levels_after_update(client):
    client.post(f"{N}/register", json={})  # old node: no features
    client.put(url(), json={"agents": "max"})
    client.post(f"{N}/register", json={})  # still old: forget what was sent
    client.post(f"{N}/register", json={"features": ["effort"]})  # after node:update
    assert effort_cmds(client)[-1] == ("low", "max")


def test_invalid_level_rejected(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    assert client.put(url(), json={"main": "turbo"}).status_code == 422


def test_codex_models_saved_queued_and_retained_on_effort_change(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    models = {"main": "gpt-6-luna", "agents": "gpt-6.1-sol"}
    result = client.put(url(), json={"codex": models})
    assert result.status_code == 200
    assert result.json()["codex"] == models
    assert client.get(url()).json()["codex"] == models
    assert [d for d in pending(client) if d["cmd"] == "effort"][-1]["codex"] == models
    changed = client.put(url(), json={"main": "medium"}).json()
    assert changed["codex"] == models and changed["main"] == "medium"
    assert client.put(url(), json={"codex": {"main": "not-a-model"}}).status_code == 422


def test_save_requeues_when_the_session_runs_other_model_or_effort(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    models = {"main": "claude-sonnet-5-5", "agents": "claude-opus-5-5"}
    assert client.put(url(), json={"claude": models, "main": "medium"}).json()["queued"] is True
    host = {"model": "claude-sonnet-5-5", "effort": "medium"}
    client.put(f"{N}/info", json={"parts": {"host": host}})
    assert client.put(url(), json={"main": "medium"}).json()["queued"] is False
    # a restart reverted the session: Save applies the same levels again
    host = {"model": "claude-opus-5-5", "effort": "high"}
    client.put(f"{N}/info", json={"parts": {"host": host}})
    assert client.put(url(), json={"main": "medium"}).json()["queued"] is True
    assert len(effort_cmds(client)) == 2
    # a node reconnect does not re-queue on drift
    client.post(f"{N}/register", json={"features": ["effort"]})
    assert len(effort_cmds(client)) == 2


def test_claude_models_saved_queued_and_kept_next_to_codex(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    models = {"main": "claude-haiku-5-5", "agents": "claude-opus-5-5"}
    result = client.put(url(), json={"claude": models})
    assert result.status_code == 200 and result.json()["queued"] is True
    assert client.get(url()).json()["claude"] == models
    assert [d for d in pending(client) if d["cmd"] == "effort"][-1]["claude"] == models
    assert client.put(url(), json={"claude": models}).json()["queued"] is False
    codex = {"main": "gpt-6-luna", "agents": "gpt-6.1-sol"}
    both = client.put(url(), json={"codex": codex, "main": "high"}).json()
    assert both["claude"] == models and both["codex"] == codex
    partial = client.put(url(), json={"claude": {"main": "claude-fable-5-1"}}).json()
    assert partial["claude"] == {"main": "claude-fable-5-1", "agents": "default"}
    newest = {"main": "claude-opus-5-6", "agents": "claude-opus-5-6"}
    assert client.put(url(), json={"claude": newest}).json()["claude"] == newest
    assert client.put(url(), json={"claude": {"main": "gpt-6-luna"}}).status_code == 422


def test_register_returns_the_levels_for_the_spawn_hook(client):
    first = client.post(f"{N}/register", json={"features": ["effort"]}).json()
    assert first["effort"] == {"main": "low", "agents": "xhigh", "max_agents": 6, "saved": False}
    client.put(url(), json={"agents": "high", "claude": {"agents": "claude-opus-5-5"}})
    again = client.post(f"{N}/register", json={"features": ["effort"]}).json()["effort"]
    assert again["agents"] == "high" and again["claude"]["agents"] == "claude-opus-5-5"


def test_migration_copies_hub_wide_effort_to_every_host(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0020")
    levels = (
        '{"main": "medium", "agents": "max",'
        ' "codex": {"main": "gpt-6-luna", "agents": "gpt-6-astra"}}'
    )
    with sqlite3.connect(db) as c:
        for name in ("a", "b"):
            c.execute(
                "INSERT INTO hosts (name, created_at, master_state, status_html, agents, commands,"
                " prefs, last_read_id) VALUES (?, '2026-11-01', 'idle', '', '{}', '[]', '{}', 0)",
                (name,),
            )
        c.execute("INSERT INTO settings (key, value) VALUES ('effort', ?)", (levels,))
        c.execute("INSERT INTO settings (key, value) VALUES ('peers', '{}')")
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        rows = dict(c.execute("SELECT name, effort FROM hosts"))
        assert rows == {"a": levels, "b": levels}
        assert [k for (k,) in c.execute("SELECT key FROM settings")] == ["peers"]
    command.downgrade(cfg, "0020")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT value FROM settings WHERE key = 'effort'").fetchone() == (levels,)


def test_migration_without_saved_effort_leaves_hosts_on_defaults(tmp_path):
    db = tmp_path / "hub.db"
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db}")
    command.upgrade(cfg, "0020")
    with sqlite3.connect(db) as c:
        c.execute(
            "INSERT INTO hosts (name, created_at, master_state, status_html, agents, commands,"
            " prefs, last_read_id) VALUES ('a', '2026-11-01', 'idle', '', '{}', '[]', '{}', 0)"
        )
    command.upgrade(cfg, "head")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT effort FROM hosts").fetchone() == (None,)


COPILOT_IDS = [
    "gpt-6.1-sol",
    "gpt-6-sol",
    "gpt-6-luna",
    "gpt-6-astra",
    "gpt-5.6-sol",
    "gpt-5.6-terra",
    "gpt-5.6-luna",
    "gpt-5.5",
    "gpt-5.4",
    "gpt-5.4-mini",
    "gpt-5.3-codex",
    "gpt-5-mini",
    "claude-sonnet-5.5",
    "claude-sonnet-5",
    "claude-fable-5.2",
    "claude-fable-5.1",
    "claude-fable-5",
    "claude-opus-5.6",
    "claude-opus-5.5",
    "claude-opus-5",
    "claude-opus-4.8",
    "claude-opus-4.8-fast",
    "claude-sonnet-4.6",
    "claude-haiku-5.5",
    "claude-haiku-4.5",
    "mai-code-1.1-flash",
    "gemini-4-argon",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "grok-4.7",
    "grok-4.6",
    "grok-4.5",
    "kimi-k3",
]


def test_copilot_accepts_every_listed_model(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    for model in COPILOT_IDS:
        assert (
            client.put(url(), json={"copilot": {"main": model, "agents": model}}).status_code == 200
        )


def test_copilot_models_saved_queued_and_kept_next_to_claude(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    claude = {"main": "claude-haiku-5-5", "agents": "default"}
    client.put(url(), json={"claude": claude})
    models = {"main": "claude-haiku-5.5", "agents": "gpt-6.1-sol"}
    result = client.put(url(), json={"copilot": models})
    assert result.status_code == 200 and result.json()["queued"] is True
    assert result.json()["copilot"] == models and result.json()["claude"] == claude
    assert [d for d in pending(client) if d["cmd"] == "effort"][-1]["copilot"] == models
    partial = client.put(url(), json={"copilot": {"agents": "gpt-5.5"}}).json()
    assert partial["copilot"] == {"main": "claude-sonnet-5.5", "agents": "gpt-5.5"}
    assert client.put(url(), json={"copilot": {"agents": "auto"}}).status_code == 422
    # Copilot ids use dots: the Claude Code ids are not Copilot models
    assert client.put(url(), json={"copilot": {"main": "claude-opus-5-5"}}).status_code == 422


def test_max_agents_saved_and_queued(client):
    client.post(f"{N}/register", json={"features": ["effort"]})
    r = client.put(url(), json={"max_agents": 3})
    assert r.status_code == 200 and r.json()["max_agents"] == 3
    cmds = [d for d in pending(client) if d["cmd"] == "effort"]
    assert cmds[-1]["max_agents"] == 3
    assert client.get(url()).json()["max_agents"] == 3
    client.put(url(), json={"main": "high"})
    assert client.get(url()).json()["max_agents"] == 3
    assert client.put(url(), json={"max_agents": 11}).status_code == 422
    assert client.put(url(), json={"max_agents": 0}).status_code == 422
