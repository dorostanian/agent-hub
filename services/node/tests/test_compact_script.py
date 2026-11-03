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
    for f in (bin_dir / "assistant-prompt", fake / "tmux"):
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

    run.sent = sent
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
