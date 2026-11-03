"""A job's schedule from the app, written into its launchd plist."""

import asyncio
import plistlib

import httpx
import pytest

from node import info, job_schedule
from node.job_settings import FILE
from tests.test_job_settings import launch_agents, make_node

HOURLY_30 = {"Minute": 30}


def test_normalize_accepts_the_three_shapes_and_rejects_the_rest():
    assert job_schedule.normalize({"off": True}) == {"off": True}
    assert job_schedule.normalize({"every": 120, "from": "08:00", "to": "22:00"}) == {
        "every": 120,
        "from": "08:00",
        "to": "22:00",
    }
    assert job_schedule.normalize({"every": 30}) == {"every": 30, "from": "00:00", "to": "23:59"}
    assert job_schedule.normalize({"at": ["14:00", "08:00", "08:00"], "days": [5, 1, 1]}) == {
        "at": ["08:00", "14:00"],
        "days": [1, 5],
    }
    # all seven days is the same as no days
    assert "days" not in job_schedule.normalize({"at": ["08:00"], "days": list(range(7))})
    for bad in (
        None,
        {},
        {"every": 5},
        {"every": 721},
        {"every": "30"},
        {"every": 30, "from": "22:00", "to": "08:00"},
        {"every": 30, "from": "8:00"},
        {"at": []},
        {"at": ["25:00"]},
        {"at": ["08:00"], "days": [7]},
        {"at": ["08:00"], "days": "all"},
    ):
        assert job_schedule.normalize(bad) is None, bad


def test_intervals_expand_times_and_days():
    every = job_schedule.normalize({"every": 120, "from": "08:00", "to": "22:00"})
    hours = [e["Hour"] for e in job_schedule.intervals(every)]
    assert hours == [8, 10, 12, 14, 16, 18, 20, 22]
    assert all(e["Minute"] == 0 and "Weekday" not in e for e in job_schedule.intervals(every))
    weekdays = job_schedule.normalize({"at": ["08:30"], "days": [1, 2, 3, 4, 5]})
    assert job_schedule.intervals(weekdays) == [
        {"Weekday": d, "Hour": 8, "Minute": 30} for d in (1, 2, 3, 4, 5)
    ]
    assert job_schedule.intervals({"off": True}) == []
    assert len(job_schedule.intervals(job_schedule.normalize({"every": 15}))) == 96


@pytest.fixture
def calls(monkeypatch):
    seen = []
    monkeypatch.setattr(info, "run", lambda args, **kw: (seen.append(args), (0, ""))[1])
    return seen


def read(la, job):
    return plistlib.loads((la / f"com.agent-hub.assistant-{job}.plist").read_bytes())


def test_apply_rewrites_the_plist_and_reloads_only_on_a_change(tmp_path, calls):
    la, ad = launch_agents(tmp_path), tmp_path / "assistant"
    ad.mkdir()
    spec = {"every": 60, "from": "09:00", "to": "11:00"}
    assert job_schedule.apply(la, ad, "mailwatch", spec) is True
    plist = read(la, "mailwatch")
    assert [e["Hour"] for e in plist["StartCalendarInterval"]] == [9, 10, 11]
    assert plist["ProgramArguments"][-1] == "[scheduled] mail-watch"  # the rest is untouched
    assert [c[1] for c in calls] == ["bootout", "bootstrap"]
    calls.clear()
    assert job_schedule.apply(la, ad, "mailwatch", spec) is False
    assert calls == []
    # one time of day is a single dict, off removes the trigger
    assert job_schedule.apply(la, ad, "brief", {"at": ["07:15"]})
    assert read(la, "brief")["StartCalendarInterval"] == {"Hour": 7, "Minute": 15}
    assert job_schedule.apply(la, ad, "brief", {"off": True})
    assert "StartCalendarInterval" not in read(la, "brief")


def test_apply_refuses_bad_specs_other_jobs_and_missing_plists(tmp_path, calls):
    la, ad = launch_agents(tmp_path), tmp_path / "assistant"
    ad.mkdir()
    assert job_schedule.apply(la, ad, "mailwatch", {"every": 1}) is False
    assert job_schedule.apply(la, ad, "session", {"at": ["08:00"]}) is False
    assert job_schedule.apply(la, ad, "compact", None) is False
    (la / "com.agent-hub.assistant-brief.plist").unlink()
    assert job_schedule.apply(la, ad, "brief", {"at": ["08:00"]}) is False
    assert calls == []


def test_no_schedule_restores_the_template_but_only_for_jobs_the_app_scheduled(tmp_path, calls):
    la, ad = launch_agents(tmp_path), tmp_path / "assistant"
    (ad / "launchd").mkdir(parents=True)
    template = {"Label": "x", "StartCalendarInterval": HOURLY_30}
    (ad / "launchd" / "com.agent-hub.assistant-mailwatch.plist").write_bytes(
        plistlib.dumps(template)
    )
    # a plist edited on the host is left alone while the app has no schedule for it
    custom = read(la, "mailwatch") | {"StartCalendarInterval": {"Hour": 3, "Minute": 0}}
    (la / "com.agent-hub.assistant-mailwatch.plist").write_bytes(plistlib.dumps(custom))
    assert job_schedule.sync(la, ad, {}) is False
    assert read(la, "mailwatch")["StartCalendarInterval"] == {"Hour": 3, "Minute": 0}
    assert job_schedule.sync(la, ad, {"mailwatch": {"schedule": {"at": ["06:00"]}}}) is True
    assert read(la, "mailwatch")["StartCalendarInterval"] == {"Hour": 6, "Minute": 0}
    # the app drops it: the template's schedule comes back, once
    assert job_schedule.sync(la, ad, {"mailwatch": {"model": "opus"}}) is True
    assert read(la, "mailwatch")["StartCalendarInterval"] == HOURLY_30
    assert job_schedule.sync(la, ad, {}) is False


def test_jobs_command_applies_schedules_and_pushes_them(tmp_path, calls):
    puts = []

    def handler(request):
        if request.method == "PUT":
            puts.append(request.url.path)
        return httpx.Response(200, json={})

    node = make_node(tmp_path, handler)
    jobs = {"checkin": {"schedule": {"at": ["09:00", "17:00"], "days": [1, 2, 3, 4, 5]}}}
    asyncio.run(node.handle({"cmd": "jobs", "jobs": jobs}))
    cal = read(node.cfg.launch_agents, "checkin")["StartCalendarInterval"]
    assert len(cal) == 10 and {e["Weekday"] for e in cal} == {1, 2, 3, 4, 5}
    assert puts == ["/api/nodes/n1/info"]
    assert (tmp_path / "assistant" / FILE).exists()
