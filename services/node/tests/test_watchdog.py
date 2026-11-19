from node import watchdog
from node.watchdog import COOLDOWN, IDLE_SECONDS, Watchdog


def said(text: str) -> dict:
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def test_reasons():
    assert watchdog.reasons([said("Done, all merged.")], 0) == []
    assert watchdog.reasons([said("Next turn I'll check CI.")], 0) == [
        "your last reply promised work you have not started"
    ]
    assert watchdog.reasons([said("All done.")], 2) == ["2 subagent(s) still running"]
    # a newer user line (input arrived) makes an older promise moot
    assert watchdog.reasons([said("I'll check it next turn"), {"type": "user"}], 0) == []


def test_nudges_once_per_idle_stretch_with_cooldown():
    w, calls = Watchdog(), []

    def pending():
        calls.append(1)
        return ["1 subagent(s) still running"]

    assert w.due("idle", 0, pending) is None
    assert w.due("idle", IDLE_SECONDS - 1, pending) is None and not calls  # too early
    line = w.due("idle", IDLE_SECONDS, pending)
    assert line.startswith("[watchdog] idle 10 min with pending work: 1 subagent")
    assert w.due("idle", IDLE_SECONDS + 600, pending) is None  # once per idle stretch
    w.due("busy", IDLE_SECONDS + 700, pending)  # a turn ran
    assert w.due("idle", IDLE_SECONDS + 800, pending) is None
    assert w.due("idle", IDLE_SECONDS + 800 + IDLE_SECONDS, pending) is None  # cooldown
    assert w.due("idle", IDLE_SECONDS + COOLDOWN, pending) is not None


def test_no_nudge_without_pending_work_and_rechecks_slowly():
    w, calls = Watchdog(), []

    def pending():
        calls.append(1)
        return []

    w.due("idle", 0, pending)
    for t in range(IDLE_SECONDS, IDLE_SECONDS + 59):
        assert w.due("idle", t, pending) is None
    assert len(calls) == 1
    assert w.due("idle", IDLE_SECONDS + watchdog.CHECK_SECONDS, pending) is None
    assert len(calls) == 2
