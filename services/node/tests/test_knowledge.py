"""Knowledge: the memory dir (facts + MEMORY.md index), proposals and hub-knowledge. Everything
runs on temp dirs; the conftest guard blocks tmux, so injected lines go to an inbox log."""

import asyncio
import io
import json
import os
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from node import knowledge as k
from node.config import Config
from node.main import Node
from tests.test_node import load_script

FACT = """---
name: wife-sanaz
description: "User's wife is Sanaz; \\"send to Sanaz\\" means her"
metadata:
  node_type: memory
  type: user
  originSessionId: abc-123
  modified: 2026-10-20T10:00:00.000Z
---

Sanaz, +31 6 0000.
"""
INDEX = """## People
- [Wife Sanaz](wife-sanaz.md) — Sanaz, phone, Telegram

## Tools
- [Grocery list](grocery.md) — tasks #228
"""


@pytest.fixture
def mem(tmp_path):
    d = tmp_path / "memory"
    d.mkdir()
    (d / "wife-sanaz.md").write_text(FACT)
    (d / "grocery.md").write_text(
        "---\nname: grocery\ndescription: Grocery list in tasks\nmetadata:\n  type: reference\n"
        "---\n\nTask #228.\n"
    )
    (d / "loose.md").write_text("no frontmatter here\n")
    (d / "MEMORY.md").write_text(INDEX)
    return d


def test_memory_dir_follows_the_agent_cli_project_key():
    assert k.project_key("/Users/amin/workspace") == "-Users-amin-workspace"
    assert k.project_key("/Users/a/x.y/b_c") == "-Users-a-x-y-b-c"
    assert k.default_dir("/Users/a/w").parts[-4:] == (".claude", "projects", "-Users-a-w", "memory")


def test_listing_in_index_order_with_titles_types_and_sections(mem, tmp_path):
    (tmp_path / "outside.md").write_text("secret")
    (mem / "link.md").symlink_to(tmp_path / "outside.md")
    data = k.listing(mem, tmp_path / "proposals")
    assert [f["file"] for f in data["facts"]] == ["wife-sanaz.md", "grocery.md", "loose.md"]
    sanaz, grocery, loose = data["facts"]
    assert sanaz["description"] == 'User\'s wife is Sanaz; "send to Sanaz" means her'
    assert (sanaz["type"], sanaz["title"], sanaz["section"]) == ("user", "Wife Sanaz", "People")
    assert sanaz["body"] == "Sanaz, +31 6 0000." and sanaz["hook"] == "Sanaz, phone, Telegram"
    assert grocery["type"] == "reference" and grocery["section"] == "Tools"
    assert loose["name"] == "loose" and loose["title"] is None and loose["type"] is None
    assert data["sections"] == ["People", "Tools"] and data["count"] == 3
    assert data["proposals"] == []


def test_listing_leaves_out_text_past_the_budget(mem, monkeypatch):
    monkeypatch.setattr(k, "TEXT_BUDGET", len(FACT) + 10)
    facts = k.listing(mem, None)["facts"]
    assert facts[0]["body"] and facts[1]["body"] is None and facts[1]["bytes"] > 0


@pytest.mark.parametrize(
    "file", ["../x.md", "a/b.md", "MEMORY.md", "x.txt", ".hidden.md", "", None, "x" * 120 + ".md"]
)
def test_file_names_stay_inside_the_memory_dir(mem, file):
    with pytest.raises(k.KnowledgeError):
        k.apply(mem, {"op": "set", "file": file, "type": "user", "description": "d", "body": "b"})


def test_symlinked_fact_is_refused(mem, tmp_path):
    (tmp_path / "outside.md").write_text("x")
    (mem / "link.md").symlink_to(tmp_path / "outside.md")
    with pytest.raises(k.KnowledgeError, match="not a plain file"):
        k.apply(mem, {"op": "set", "file": "link.md", "body": "overwrite"})
    assert (tmp_path / "outside.md").read_text() == "x"


def test_add_writes_fact_and_index_line_in_its_section(mem):
    done = k.apply(
        mem,
        {
            "op": "set",
            "file": "dentist.md",
            "type": "reference",
            "description": "Dentist: Dr. Smile",
            "body": "Dr. Smile, Amsterdam\n",
            "title": "Dentist",
            "section": "People",
        },
    )
    assert done == "added dentist.md, MEMORY.md updated"
    text = (mem / "dentist.md").read_text()
    assert text.startswith('---\nname: dentist\ndescription: "Dentist: Dr. Smile"\nmetadata:\n')
    assert "  node_type: memory\n  type: reference\n  modified: " in text
    assert text.endswith("---\n\nDr. Smile, Amsterdam\n")
    assert (mem / "MEMORY.md").read_text() == INDEX.replace(
        "Telegram\n", "Telegram\n- [Dentist](dentist.md) — Dentist: Dr. Smile\n"
    )
    # no section: at the end; a new section: a new heading
    k.apply(mem, {"op": "set", "file": "a.md", "type": "user", "description": "A", "body": "a"})
    k.apply(
        mem,
        {
            "op": "set",
            "file": "b.md",
            "type": "user",
            "description": "B",
            "body": "b",
            "section": "New",
        },
    )
    tail = "- [Grocery list](grocery.md) — tasks #228\n- [A](a.md) — A\n\n## New\n- [B](b.md) — B\n"
    assert (mem / "MEMORY.md").read_text().endswith(tail)
    # indexed facts first, in index order; loose.md is not in the index
    facts = k.listing(mem, None)["facts"]
    assert [f["file"] for f in facts][-3:] == ["a.md", "b.md", "loose.md"]
    assert facts[-2]["section"] == "New"


def test_edit_changes_only_given_fields_and_keeps_other_frontmatter(mem):
    assert k.apply(mem, {"op": "set", "file": "wife-sanaz.md", "body": "Sanaz, +31 6 1111."}) == (
        "updated wife-sanaz.md"
    )
    text = (mem / "wife-sanaz.md").read_text()
    head, old_head = text.split("\n---\n")[0], FACT.split("\n---\n")[0]
    # only `modified` changed in the frontmatter, quoting kept as it was
    assert [ln for ln in head.splitlines() if ln not in old_head.splitlines()] == [
        ln for ln in head.splitlines() if ln.startswith("  modified:")
    ]
    assert "originSessionId: abc-123" in head and text.endswith("\n\nSanaz, +31 6 1111.\n")
    assert (mem / "MEMORY.md").read_text() == INDEX
    k.apply(mem, {"op": "set", "file": "wife-sanaz.md", "description": "Wife", "hook": "new hook"})
    fact = k.listing(mem, None)["facts"][0]
    assert (fact["description"], fact["hook"], fact["body"]) == (
        "Wife",
        "new hook",
        "Sanaz, +31 6 1111.",
    )
    assert "- [Wife Sanaz](wife-sanaz.md) — new hook\n" in (mem / "MEMORY.md").read_text()
    # a fact without frontmatter gets one, and an index line
    k.apply(mem, {"op": "set", "file": "loose.md", "type": "feedback", "description": "Loose"})
    loose = k.listing(mem, None)["facts"][-1]
    assert (loose["type"], loose["body"], loose["title"]) == (
        "feedback",
        "no frontmatter here",
        "Loose",
    )


def test_rm_moves_to_trash_and_drops_the_index_line(mem):
    keep = (mem / "grocery.md").read_text()
    assert k.apply(mem, {"op": "delete", "file": "grocery.md"}) == (
        "moved grocery.md to .trash/, MEMORY.md updated"
    )
    assert not (mem / "grocery.md").exists() and (mem / ".trash" / "grocery.md").read_text() == keep
    assert "grocery.md" not in (mem / "MEMORY.md").read_text()
    # the same name again keeps both copies
    (mem / "grocery.md").write_text("v2")
    k.apply(mem, {"op": "delete", "file": "grocery.md"})
    assert len(list((mem / ".trash").iterdir())) == 2
    with pytest.raises(k.KnowledgeError, match="no fact"):
        k.apply(mem, {"op": "delete", "file": "grocery.md"})


def test_invalid_changes_refused(mem):
    bad = [
        (
            {"op": "add", "file": "wife-sanaz.md", "type": "user", "description": "d", "body": "b"},
            "exists",
        ),
        ({"op": "edit", "file": "nope.md", "body": "b"}, "no fact"),
        ({"op": "set", "file": "new.md", "description": "d", "body": "b"}, "needs a type"),
        ({"op": "set", "file": "new.md", "type": "User!", "description": "d", "body": "b"}, "type"),
        ({"op": "set", "file": "wife-sanaz.md", "title": "x" * 101}, "longer"),
        ({"op": "set", "file": "wife-sanaz.md", "body": "x" * 40_000}, "larger"),
        ({"op": "chmod", "file": "wife-sanaz.md"}, "unknown"),
    ]
    for change, error in bad:
        with pytest.raises(k.KnowledgeError, match=error):
            k.apply(mem, change)
    assert (mem / "wife-sanaz.md").read_text() == FACT
    # one-line fields stay one line
    k.apply(mem, {"op": "set", "file": "wife-sanaz.md", "hook": "a\nb\n- [x](y.md)"})
    assert "— a b - [x](y.md)\n" in (mem / "MEMORY.md").read_text()


def test_proposal_waits_until_applied(mem, tmp_path):
    pdir = tmp_path / "proposals"
    p = k.propose(mem, pdir, {"op": "edit", "file": "wife-sanaz.md", "body": "new number"})
    assert p["id"].startswith("k") and p["summary"] == '"Wife Sanaz": body changed'
    assert (mem / "wife-sanaz.md").read_text() == FACT
    assert oct((pdir / f"{p['id']}.json").stat().st_mode & 0o777) == "0o600"
    [pending] = k.listing(mem, pdir)["proposals"]
    assert pending["id"] == p["id"] and "body" not in pending
    shown = k.show(mem, pdir, p["id"])
    assert "-Sanaz, +31 6 0000.\n+new number\n" in shown["diff"] and shown["stale"] is False
    assert shown["index_diff"] == ""
    assert k.apply_proposal(mem, pdir, p["id"]) == "updated wife-sanaz.md"
    assert k.listing(mem, None)["facts"][0]["body"] == "new number"
    assert k.listing(mem, pdir)["proposals"] == []
    with pytest.raises(k.KnowledgeError, match="no pending"):
        k.apply_proposal(mem, pdir, p["id"])


def test_proposal_refused_when_the_fact_changed_meanwhile(mem, tmp_path):
    pdir = tmp_path / "proposals"
    p = k.propose(mem, pdir, {"op": "delete", "file": "grocery.md"})
    assert p["summary"] == '"Grocery list" to trash'
    (mem / "grocery.md").write_text("edited in chat")
    assert k.show(mem, pdir, p["id"])["stale"] is True
    with pytest.raises(k.KnowledgeError, match="changed since"):
        k.apply_proposal(mem, pdir, p["id"])
    assert (mem / "grocery.md").read_text() == "edited in chat"
    assert k.discard(pdir, p["id"]) == f"discarded proposal {p['id']}"
    for pid in ("../x", "kzzzzzz", p["id"]):
        with pytest.raises(k.KnowledgeError):
            k.discard(pdir, pid)


def test_bad_proposal_refused_up_front(mem, tmp_path):
    with pytest.raises(k.KnowledgeError, match="exists"):
        k.propose(
            mem,
            tmp_path / "p",
            {"op": "add", "file": "grocery.md", "type": "user", "description": "d", "body": "b"},
        )
    assert not (tmp_path / "p").exists()


# node


def make_node(tmp_path, mem, handler) -> Node:
    cfg = Config(
        name="n1",
        hub_url="http://hub",
        commands_file=tmp_path / "commands.json",
        inbox_log=tmp_path / "inbox.log",
        memory_dir=mem,
        knowledge_dir=tmp_path / "proposals",
    )
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hub/api/nodes/n1"
    )
    node = Node(cfg, client)
    node.caps = {"knowledge": True}
    return node


class Hub:
    """Fake hub: serves one relayed change, records the pushed listings."""

    def __init__(self, change: dict | None):
        self.change = change
        self.puts: list[dict] = []

    def __call__(self, req: httpx.Request):
        if req.method == "GET" and req.url.path == "/api/nodes/n1/knowledge/r1":
            if self.change is None:
                return httpx.Response(404, json={"detail": "change expired or unknown"})
            return httpx.Response(200, json=self.change)
        if req.method == "PUT":
            self.puts.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})


def run(node: Node, p: dict) -> None:
    async def go():
        await node.handle(p)
        while node.tasks:
            await asyncio.gather(*list(node.tasks))

    asyncio.run(go())


def cmd(at=None) -> dict:
    at = at or datetime.now(UTC).isoformat()
    return {"cmd": "knowledge", "req": "r1", "ttl": 120, "at": at, "delivery": 1}


def test_settings_change_becomes_proposal_and_asks_the_assistant(tmp_path, mem):
    hub = Hub({"op": "edit", "file": "wife-sanaz.md", "body": "new number", "title": "Wife"})
    node = make_node(tmp_path, mem, hub)
    run(node, cmd())
    assert (mem / "wife-sanaz.md").read_text() == FACT
    [put] = hub.puts
    kn = put["parts"]["knowledge"]
    [pending] = kn["proposals"]
    assert put["req"] == "r1" and kn["count"] == 3 and "rejected" not in kn
    line = (tmp_path / "inbox.log").read_text().rstrip("\n").split("\t")[1]
    assert line == (
        f"[knowledge] proposal {pending['id']}: edit wife-sanaz.md: \"Wife\": title, body changed"
    )


def test_settings_change_refused_expired_or_gone(tmp_path, mem):
    hub = Hub({"op": "add", "file": "grocery.md", "type": "user", "description": "d", "body": "b"})
    node = make_node(tmp_path, mem, hub)
    run(node, cmd())
    assert hub.puts[0]["parts"]["knowledge"]["rejected"] == "grocery.md already exists"
    assert not (tmp_path / "inbox.log").exists()
    # an old command is ignored, a change the hub no longer holds too
    hub.puts.clear()
    run(node, cmd((datetime.now(UTC) - timedelta(minutes=5)).isoformat()))
    gone = Hub(None)
    run(make_node(tmp_path, mem, gone), cmd())
    assert hub.puts == gone.puts == [] and not (tmp_path / "inbox.log").exists()


def test_local_api_for_hub_knowledge(tmp_path, mem):
    from fastapi.testclient import TestClient

    hub = Hub(None)
    node = make_node(tmp_path, mem, hub)
    api = TestClient(node.local_api(), base_url="http://127.0.0.1:8791")
    assert [f["file"] for f in api.get("/knowledge").json()["facts"]][0] == "wife-sanaz.md"
    assert api.get("/knowledge/facts/wife-sanaz.md").json()["text"] == FACT
    assert api.get("/knowledge/facts/..%2Fx.md").status_code in (400, 404)
    r = api.post(
        "/knowledge/set",
        json={"file": "tea.md", "type": "user", "description": "Likes tea", "body": "Earl Grey"},
    )
    assert r.json() == {"done": "added tea.md, MEMORY.md updated"}
    bad = api.post("/knowledge/set", json={"file": "../tea.md", "body": "x"})
    assert bad.status_code == 400 and "invalid fact file" in bad.text
    assert api.post("/knowledge/rm", json={"file": "tea.md"}).json()["done"].startswith("moved")
    p = k.propose(mem, tmp_path / "proposals", {"op": "delete", "file": "loose.md"})
    shown = api.get(f"/knowledge/proposals/{p['id']}").json()
    assert shown["proposal"]["op"] == "delete" and "-no frontmatter here" in shown["diff"]
    assert api.post(f"/knowledge/proposals/{p['id']}/apply").json()["done"].startswith("moved")
    assert api.post(f"/knowledge/proposals/{p['id']}/discard").status_code == 400
    node.caps = {"knowledge": False}
    assert api.get("/knowledge").status_code == 404


def test_listing_resent_after_changes_and_on_file_changes_while_watched(tmp_path, mem):
    hub = Hub(None)
    node = make_node(tmp_path, mem, hub)

    async def go():
        await node.knowledge_do(
            k.apply,
            mem,
            {"op": "set", "file": "x.md", "type": "user", "description": "X", "body": "x"},
            push=True,
        )
        while node.tasks:
            await asyncio.gather(*list(node.tasks))
        assert "x.md" in [f["file"] for f in hub.puts[-1]["parts"]["knowledge"]["facts"]]
        n = len(hub.puts)
        await node.watch_knowledge()  # nothing changed
        (mem / "y.md").write_text("written by the agent CLI")
        await node.watch_knowledge()
        assert len(hub.puts) == n + 1
        node.knowledge_until = 0  # nobody looked lately: no pushes
        (mem / "z.md").write_text("z")
        await node.watch_knowledge()
        assert len(hub.puts) == n + 1

    asyncio.run(go())


def test_hub_knowledge_script_args_and_output():
    hk = load_script("hub-knowledge")
    tty = io.StringIO()
    tty.isatty = lambda: True
    assert hk.parse(["list"], tty) == ("GET", "/knowledge", None)
    assert hk.parse(["list", "--type", "user"], tty) == ("GET", "/knowledge", {"type": "user"})
    assert hk.parse(["show", "a.md"], tty) == ("GET", "/knowledge/facts/a.md", None)
    assert hk.parse(["show", "k1a2b3c"], tty) == ("GET", "/knowledge/proposals/k1a2b3c", None)
    assert hk.parse(
        ["set", "a.md", "--type", "user", "--description", "D"], io.StringIO("body\n")
    ) == (
        "POST",
        "/knowledge/set",
        {"file": "a.md", "type": "user", "description": "D", "body": "body\n"},
    )
    # no body on stdin: keep the current one
    assert hk.parse(["set", "a.md", "--hook", "h"], io.StringIO("")) == (
        "POST",
        "/knowledge/set",
        {"file": "a.md", "hook": "h"},
    )
    assert hk.parse(["rm", "a.md"], tty) == ("POST", "/knowledge/rm", {"file": "a.md"})
    assert hk.parse(["apply", "k1a2b3c"], tty)[1] == "/knowledge/proposals/k1a2b3c/apply"
    assert hk.parse(["discard", "k1a2b3c"], tty)[1] == "/knowledge/proposals/k1a2b3c/discard"
    data = {
        "facts": [
            {"file": "a.md", "name": "a", "type": "user", "title": "A", "description": "aa"},
            {"file": "bb.md", "name": "bb", "type": None, "title": None, "description": ""},
        ],
        "proposals": [{"id": "k1", "op": "edit", "file": "a.md", "summary": '"A": body changed'}],
    }
    assert hk.rows(data) == [
        "a.md   user      A: aa",
        "bb.md  -         bb",
        'pending k1: edit a.md: "A": body changed',
    ]
    assert hk.rows(data, "user")[0].startswith("a.md") and len(hk.rows(data, "user")) == 2
    text = hk.proposal_text(
        {"proposal": {"id": "k1", "op": "edit", "file": "a.md", "summary": "s"}, "diff": "-a\n+b\n"}
    )
    assert text == "proposal k1: edit a.md: s\n\n-a\n+b"
    assert os.access(hk.__file__, os.X_OK)
