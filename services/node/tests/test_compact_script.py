"""assistant/bin/assistant-compact logs one outcome line per run (shown in the app's Jobs tab)."""

import json
import os
import re
import shutil
import subprocess
import time
from datetime import date
from pathlib import Path

import pytest

from node import info

BIN = Path(__file__).resolve().parents[3] / "assistant" / "bin"


@pytest.fixture
def compact(tmp_path):
    """Run a copy of assistant-compact (no assistant.env next to it) with a fake tmux and a
    stub assistant-prompt; returns run(pane, tokens) -> the logged line."""
    bin_dir = tmp_path / "assistant" / "bin"
    bin_dir.mkdir(parents=True)
    for name in ("assistant-compact", "_env.sh"):
        shutil.copy(BIN / name, bin_dir / name)
    sent = tmp_path / "sent.txt"
    (bin_dir / "assistant-prompt").write_text(f'#!/bin/bash\necho "$1" >>"{sent}"\n')
    fake = tmp_path / "fakebin"
    fake.mkdir()
    pane = tmp_path / "pane.txt"
    (fake / "tmux").write_text(
        f'#!/bin/bash\n[ "$1" = capture-pane ] && cat "{pane}"\n'
        '[ "$1" = display ] && echo "$FAKE_PANE_PID"\nexit 0\n'
    )
    # the node's POST /restart: answers from curl-answers.txt in order (one line per call)
    answers, calls = tmp_path / "curl-answers.txt", tmp_path / "curl-calls.txt"
    (fake / "curl").write_text(
        f'#!/bin/bash\necho "$*" >>"{calls}"\nn=$(wc -l <"{calls}")\nsed -n "${{n}}p" "{answers}"\n'
    )
    for f in (bin_dir / "assistant-prompt", fake / "tmux", fake / "curl"):
        f.chmod(0o755)
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir()
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "ASSISTANT_PATH_EXTRA": str(fake),
        "AGENT_TRANSCRIPTS_DIR": str(transcripts),
        "ASSISTANT_STATE_DIR": str(tmp_path / "state"),
        "COMPACT_AT": "120000",
        "ASSISTANT_RESTART_INSTEAD_OF_COMPACT": "0",
    }

    writes = []

    def run(screen: str, tokens: int | None = None) -> str:
        pane.write_text(screen)
        if tokens is not None:
            t = transcripts / "s.jsonl"
            t.write_text(json.dumps({"message": {"usage": {"input_tokens": tokens}}}) + "\n")
            writes.append(tokens)
            os.utime(t, (1_700_000_000 + len(writes),) * 2)  # a new whole-second mtime each write
        r = subprocess.run(
            ["/bin/bash", str(bin_dir / "assistant-compact")],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        [line] = r.stderr.splitlines()
        return line

    run.sent, run.env, run.answers, run.calls = sent, env, answers, calls
    return run


def outcome(line: str) -> str:
    m = info.RESULT_LINE.match(line)
    assert m, line
    return f"{m[2]}: {m[3]}"


def test_compact_logs_why_it_skipped_or_compacted(compact):
    idle = "❯ \n"
    assert outcome(compact(idle, 95_000)) == "skipped: context 95k/120k below threshold"
    assert outcome(compact(idle)) == "skipped: no new activity"
    assert outcome(compact("✻ Thinking… (12s · esc to interrupt)\n", 130_000)) == (
        "skipped: not idle"
    )
    assert not compact.sent.exists()
    assert outcome(compact(idle, 130_000)) == "compacted: context 130k/120k"
    assert re.match(r"^/compact Keep one line per active hub thread", compact.sent.read_text())
    assert outcome(compact("Compacting conversation…\n")) == "skipped: compact in progress"


def test_restart_instead_of_compact(compact, tmp_path):
    """ASSISTANT_RESTART_INSTEAD_OF_COMPACT=1: at RESTART_AT the session saves its notes, then
    the node starts a fresh chat; when the node says no it waits, above COMPACT_AT it compacts."""
    compact.env.update(
        ASSISTANT_RESTART_INSTEAD_OF_COMPACT="1",
        RESTART_AT="100000",
        RESTART_POLL="0",
        COMPACT_MIN_GAP="0",
    )
    idle = "❯ \n"
    ok, busy = '{"ok":true}', '{"ok":false,"reason":"subagents running"}'
    assert outcome(compact(idle, 95_000)) == "skipped: context 95k/100k below threshold"
    compact.answers.write_text(f"{ok}\n{ok}\n")
    assert outcome(compact(idle, 110_000)) == "restarted: context 110k/100k"
    assert compact.sent.read_text().startswith("[restart-prep] update the note")
    calls = compact.calls.read_text().splitlines()
    assert '"check": true' in calls[0] and '"check": false' in calls[1]
    assert all("/restart" in c for c in calls)
    # the node refuses: no prep typed, wait for the next run below COMPACT_AT
    compact.calls.unlink()
    compact.sent.unlink()
    compact.answers.write_text(f"{busy}\n")
    line = outcome(compact(idle, 115_000))
    assert line.startswith("skipped: context 115k/100k, restart not done (node:"), line
    assert not compact.sent.exists()
    # above COMPACT_AT a failed restart falls back to /compact
    compact.calls.unlink()
    compact.answers.write_text(f"{busy}\n")
    line = outcome(compact(idle, 130_000))
    assert line.startswith("compacted: context 130k/100k, restart not done"), line
    assert compact.sent.read_text().startswith("/compact ")


def test_restart_prep_that_never_goes_idle_falls_back(compact):
    compact.env.update(
        ASSISTANT_RESTART_INSTEAD_OF_COMPACT="1",
        RESTART_AT="120000",
        RESTART_POLL="0",
        RESTART_PREP_WAIT="0",
    )
    compact.answers.write_text('{"ok":true}\n')
    line = outcome(compact("❯ \n", 130_000))
    assert line == "compacted: context 130k/120k, restart not done (prep not idle in time)"
    [prep, comp] = compact.sent.read_text().splitlines()
    assert prep.startswith("[restart-prep]") and comp.startswith("/compact ")
    assert len(compact.calls.read_text().splitlines()) == 1  # only the check


def test_restart_is_the_default(compact):
    del compact.env["ASSISTANT_RESTART_INSTEAD_OF_COMPACT"]
    assert outcome(compact("❯ \n", 140_000)) == "skipped: context 140k/150k below threshold"


def test_restart_ignores_the_compact_min_gap(compact):
    """2026-11-15: the 60 min gap after a /compact kept a fresh restart away while the context
    grew from 189k to 665k. Only /compact waits for the gap."""
    compact.env.update(
        ASSISTANT_RESTART_INSTEAD_OF_COMPACT="1", RESTART_AT="100000", RESTART_POLL="0"
    )
    state = Path(compact.env["ASSISTANT_STATE_DIR"])
    state.mkdir()
    (state / "compact.state.last").write_text(str(int(time.time())))
    compact.answers.write_text('{"ok":true}\n{"ok":true}\n')
    assert outcome(compact("❯ \n", 300_000)) == "restarted: context 300k/100k"
    # the node refuses and the gap is still on: no /compact
    compact.answers.write_text('{"ok":false,"reason":"session busy"}\n')
    compact.calls.unlink()
    line = outcome(compact("❯ \n", 310_000))
    assert line.startswith("skipped: context 310k/100k, restart not done (node:"), line
    line = outcome(compact("❯ \n", 320_000))
    assert "last compact under 60 min ago" in line, line


def test_reads_the_panes_own_transcript(compact, tmp_path):
    """The newest transcript can be an interactive session in the same directory."""
    transcripts = Path(compact.env["AGENT_TRANSCRIPTS_DIR"])
    (transcripts / "mine.jsonl").write_text(
        json.dumps({"message": {"usage": {"input_tokens": 500_000}}}) + "\n"
    )
    sessions = tmp_path / ".claude" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "4242.json").write_text(json.dumps({"sessionId": "mine"}))
    compact.env["FAKE_PANE_PID"] = "4242"
    # s.jsonl (130k) is written last, so it is the newest; the pane's chat says 500k
    assert outcome(compact("❯ \n", 130_000)) == "compacted: context 500k/120k"


def test_session_start_never_resumes_a_saved_chat(tmp_path):
    """2026-11-15: provider-state.json kept `--resume <id>` from a provider switch, so every
    launchd start resumed a 945 MB chat that exited at once. A dead session starts a new chat."""
    d = tmp_path / "assistant"
    (d / "bin").mkdir(parents=True)
    for name in ("assistant-session", "_env.sh"):
        shutil.copy(BIN / name, d / "bin" / name)
    saved = "claude --dangerously-skip-permissions --resume abc '[web] [restart] back'"
    (d / "provider-state.json").write_text(json.dumps({"active": "claude", "command": saved}))
    fake = tmp_path / "fakebin"
    fake.mkdir()
    args = tmp_path / "tmux-args.txt"
    (fake / "tmux").write_text(
        f'#!/bin/bash\n[ "$1" = has-session ] && exit 1\nprintf "%s\\n" "$@" >"{args}"\n'
    )
    (fake / "tmux").chmod(0o755)
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "ASSISTANT_PATH_EXTRA": str(fake),
        "AGENT_HUB_DIR": str(BIN.parents[1]),
        "ASSISTANT_STATE_DIR": str(tmp_path / "state"),
    }
    subprocess.run(["/bin/bash", str(d / "bin" / "assistant-session")], env=env, check=True)
    command = args.read_text().splitlines()[-1]
    assert "--resume" not in command and "[restart]" not in command, command
    assert command.startswith("claude --dangerously-skip-permissions 'Read "), command


def test_session_start_uses_hub_main_model(tmp_path):
    """2026-11-17: launchd restarted a dead session on settings.json's model (opus) while the hub
    Settings said sonnet. The node's `claude_flags` go on the new command line."""
    d = tmp_path / "assistant"
    (d / "bin").mkdir(parents=True)
    for name in ("assistant-session", "_env.sh"):
        shutil.copy(BIN / name, d / "bin" / name)
    flags = {"--model": "claude-sonnet-5-5", "--effort": "medium"}
    (d / "provider-state.json").write_text(json.dumps({"claude_flags": flags}))
    fake = tmp_path / "fakebin"
    fake.mkdir()
    args = tmp_path / "tmux-args.txt"
    (fake / "tmux").write_text(
        f'#!/bin/bash\n[ "$1" = has-session ] && exit 1\nprintf "%s\\n" "$@" >"{args}"\n'
    )
    (fake / "tmux").chmod(0o755)
    env = {
        "HOME": str(tmp_path),
        "PATH": os.environ["PATH"],
        "ASSISTANT_PATH_EXTRA": str(fake),
        "AGENT_HUB_DIR": str(BIN.parents[1]),
        "ASSISTANT_STATE_DIR": str(tmp_path / "state"),
    }
    subprocess.run(["/bin/bash", str(d / "bin" / "assistant-session")], env=env, check=True)
    command = args.read_text().splitlines()[-1]
    assert command.startswith(
        "claude --model claude-sonnet-5-5 --effort medium --dangerously-skip-permissions 'Read "
    ), command


def test_daily_cap_stops_restart_and_compact(compact, tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    today = date.today().isoformat()
    cap = state / "daily-cap.json"
    cap.write_text(json.dumps({"date": today, "events": ["compaction"] * 2, "limit": 3}))
    assert outcome(compact("❯ \n", 130_000)) == "compacted: context 130k/120k"
    cap.write_text(json.dumps({"date": today, "events": ["compaction"] * 3, "limit": 3}))
    assert outcome(compact("❯ \n", 140_000)) == ("skipped: context 140k/120k, daily cap 3 reached")
    # yesterday's count does not hold today
    cap.write_text(json.dumps({"date": "2000-01-01", "events": ["x"] * 9, "limit": 3}))
    (state / "compact.state.last").write_text("0")
    assert outcome(compact("❯ \n", 150_000)) == "compacted: context 150k/120k"
