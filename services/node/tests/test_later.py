import asyncio
import os
import subprocess
import time
from datetime import datetime, timedelta

import httpx
import pytest

from node import later
from tests.test_node import load_script, node_with


@pytest.fixture(autouse=True)
def amsterdam():
    """The node's local zone, as on the hosts (DST change 2026-10-25 03:00)."""
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Europe/Amsterdam"
    time.tzset()
    yield
    if old is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = old
    time.tzset()


def at(text: str) -> datetime:
    return datetime.fromisoformat(text)


NOW = at("2026-11-10T10:15:30+01:00")


def test_parse_when_clock_date_and_offsets():
    iso = lambda when, now=NOW: later.parse_when(when, now).isoformat()  # noqa: E731
    assert iso("13:00") == "2026-11-10T13:00:00+01:00"
    assert iso("9:05") == "2026-11-11T09:05:00+01:00"  # passed: tomorrow
    assert iso("10:15") == "2026-11-11T10:15:00+01:00"
    assert iso("+30m") == "2026-11-10T10:45:30+01:00"
    assert iso("+1h30m") == "2026-11-10T11:45:30+01:00"
    assert iso("+2d") == "2026-11-12T10:15:30+01:00"
    assert iso("2026-12-01 08:00") == "2026-12-01T08:00:00+01:00"
    assert iso(" 2026-12-01   8:00 ") == "2026-12-01T08:00:00+01:00"
    # a wall clock time over the DST change keeps its clock time
    assert iso("09:00", at("2026-10-24T22:00:00+02:00")) == "2026-10-25T09:00:00+01:00"
    assert iso("2027-07-01 13:00") == "2027-07-01T13:00:00+02:00"
    for bad in ("2026-11-09 13:00", "13", "24:00", "+", "+5x", "tomorrow", "2026-11-10"):
        with pytest.raises(ValueError):
            later.parse_when(bad, NOW)


def test_add_list_cancel_kept_on_disk(tmp_path):
    path = tmp_path / "data" / "later.json"
    with pytest.raises(ValueError, match="empty"):
        later.add(path, "13:00", " \n ", NOW)
    with pytest.raises(ValueError, match="not a time"):
        later.add(path, "soon", "x", NOW)
    one = later.add(path, "16:00", "Review repo#5\nthen reply", NOW)
    two = later.add(path, "13:00", "Call back", NOW)
    assert one == {
        "id": "l1",
        "at": "2026-11-10T16:00:00+01:00",
        "prompt": "Review repo#5 ↵ then reply",
        "created": "2026-11-10T10:15:30+01:00",
    }
    assert [i["id"] for i in later.listing(path)] == ["l2", "l1"]  # by time
    assert later.cancel(path, "l2") == two and later.cancel(path, "l2") is None
    assert later.add(path, "+1h", "next", NOW)["id"] == "l3"  # ids are never reused
    assert [i["id"] for i in later.listing(path)] == ["l3", "l1"]
    path.write_text("not json")
    assert later.listing(path) == []


def test_due_and_line_marks_late_ones(tmp_path):
    path = tmp_path / "later.json"
    later.add(path, "10:20", "on time", NOW)
    later.add(path, "2026-11-11 09:00", "next day", NOW)
    assert later.due(path, NOW) == []
    item = later.due(path, at("2026-11-10T10:20:01+01:00"))[0]
    assert later.line(item, at("2026-11-10T10:21:00+01:00")) == "[later] on time"
    assert later.line(item, at("2026-11-10T10:25:00+01:00")) == "[later] (late, due 10:20) on time"
    assert later.line(item, at("2026-11-11T08:00:00+01:00")) == (
        "[later] (late, due 2026-11-10 10:20) on time"
    )
    assert len(later.due(path, at("2026-11-12T00:00:00+01:00"))) == 2


def test_later_tick_types_due_once_and_keeps_them_until_typed(tmp_path, monkeypatch):
    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    path = node.cfg.later_file = tmp_path / "later.json"
    now = later.now_local()
    missed = (now - timedelta(hours=3)).isoformat(timespec="seconds")
    later.save(
        path,
        {
            "next": 3,
            "items": [
                {"id": "l1", "at": missed, "prompt": "missed one"},
                {"id": "l2", "at": "2999-01-01T09:00:00+01:00", "prompt": "far away"},
            ],
        },
    )
    asyncio.run(node.later_tick("unknown"))  # inbox log: no pane needed
    typed = (tmp_path / "inbox.log").read_text()
    assert "\t[later] (late, due " in typed and typed.endswith(") missed one\n")
    assert [i["id"] for i in later.listing(path)] == ["l2"]
    asyncio.run(node.later_tick("idle"))
    assert typed == (tmp_path / "inbox.log").read_text()  # fired once

    # tmux: nothing without a session or while messages wait; a failed typing keeps it
    node.cfg.inbox_log = None
    item = later.add(path, "+1m", "check the build", now)
    monkeypatch.setattr(later, "now_local", lambda: now.replace(year=now.year + 1))
    sent: list[tuple[str, str]] = []
    fail = {"on": True}

    def send_text(target, text):
        if fail["on"]:
            raise subprocess.CalledProcessError(1, "tmux", stderr="no session")
        sent.append((target, text))

    monkeypatch.setattr("node.tmux.send_text", send_text)
    asyncio.run(node.later_tick("unknown"))
    node.backlog = [{"id": 1}]
    asyncio.run(node.later_tick("idle"))
    node.backlog = []
    with pytest.raises(subprocess.CalledProcessError):
        asyncio.run(node.later_tick("idle"))
    assert sent == [] and item["id"] in [i["id"] for i in later.listing(path)]
    fail["on"] = False
    fresh = node_with(tmp_path, lambda r: httpx.Response(200, json={}))  # after a node restart
    fresh.cfg.inbox_log, fresh.cfg.later_file = None, path
    asyncio.run(fresh.later_tick("busy"))
    assert sent == [("claude:", sent[0][1])] and sent[0][1].startswith("[later] (late, due ")
    assert sent[0][1].endswith(") check the build")
    assert [i["id"] for i in later.listing(path)] == ["l2"]


def test_local_api_adds_lists_and_cancels(tmp_path):
    from fastapi.testclient import TestClient

    node = node_with(tmp_path, lambda r: httpx.Response(200, json={}))
    api = TestClient(node.local_api(), base_url="http://127.0.0.1:8791")
    assert api.get("/later").status_code == 404
    node.cfg.later_file = tmp_path / "later.json"
    r = api.post("/later", json={"when": "+2h", "prompt": "Review the PR"})
    assert r.status_code == 200 and r.json()["id"] == "l1"
    assert datetime.fromisoformat(r.json()["at"]).utcoffset() is not None
    assert api.post("/later", json={"when": "noon", "prompt": "x"}).status_code == 400
    assert api.post("/later", json={"when": "+1m", "prompt": " "}).status_code == 400
    assert [i["prompt"] for i in api.get("/later").json()] == ["Review the PR"]
    assert api.post("/later/l1/cancel").json()["id"] == "l1"
    assert api.post("/later/l1/cancel").status_code == 404
    assert api.get("/later").json() == []


def test_hub_later_args_and_rows(monkeypatch):
    import io

    hl = load_script("hub-later")
    assert hl.parse(["list"]) == ("list", {})
    assert hl.parse(["cancel", "l3"]) == ("cancel", {"id": "l3"})
    assert hl.parse(["13:00", "Review w12"]) == ("add", {"when": "13:00", "prompt": "Review w12"})
    assert hl.parse(["2026-11-11", "09:00", "Call"]) == (
        "add",
        {"when": "2026-11-11 09:00", "prompt": "Call"},
    )
    monkeypatch.setattr("sys.stdin", io.StringIO("multi\nline"))
    assert hl.parse(["+30m", "-"])[1]["prompt"] == "multi\nline"
    for bad in (["cancel", "j3"], ["cancel"], ["13:00"], ["13:00", " "], ["a", "b", "c"]):
        with pytest.raises(SystemExit):
            hl.parse(bad)
    items = [
        {"id": "l1", "at": "2026-11-10T13:00:00+01:00", "prompt": "Review"},
        {"id": "l2", "at": "2026-11-12T09:00:00+01:00", "prompt": "Call"},
    ]
    assert hl.rows(items, NOW) == [
        "l1   13:00 today          Review",
        "l2   Thu 2026-11-12 09:00 Call",
    ]
