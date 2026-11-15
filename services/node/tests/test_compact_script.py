"""assistant/bin/assistant-compact logs one outcome line per run (shown in the app's Jobs tab)."""

import json
import os
import re
import shutil
import subprocess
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
    (fake / "tmux").write_text(f'#!/bin/bash\n[ "$1" = capture-pane ] && cat "{pane}"\nexit 0\n')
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
