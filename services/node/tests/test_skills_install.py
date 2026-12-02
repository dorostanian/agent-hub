"""assistant/install-skills.sh copies the vendored UX skills into ~/.claude/skills, idempotently."""

import filecmp
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "assistant" / "install-skills.sh"
SKILLS = ("emil-design-eng", "break-ui", "learn-taste")


def run(home):
    env = {**os.environ, "HOME": str(home)}
    env.pop("SKILLS_DIR", None)
    r = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


def same(a, b):
    cmp = filecmp.dircmp(a, b)
    return not (cmp.left_only or cmp.right_only or cmp.diff_files or cmp.funny_files)


def test_vendored_skills_and_license_are_there():
    for name in SKILLS:
        assert (REPO / "assistant/skills" / name / "SKILL.md").is_file()
    assert "MIT License" in (REPO / "assistant/skills/LICENSE").read_text()


def test_installs_once_then_leaves_identical_skills_alone(tmp_path):
    other = tmp_path / ".claude/skills/mine"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("keep me")
    out = run(tmp_path)
    for name in SKILLS:
        assert f"skill installed  {name}" in out
        assert same(REPO / "assistant/skills" / name, tmp_path / ".claude/skills" / name)
    assert not (tmp_path / ".claude/skills/LICENSE").exists()
    assert (other / "SKILL.md").read_text() == "keep me"
    assert run(tmp_path) == ""


def test_replaces_a_changed_skill(tmp_path):
    (tmp_path / ".claude").mkdir()
    run(tmp_path)
    skill = tmp_path / ".claude/skills/break-ui"
    (skill / "SKILL.md").write_text("edited")
    (skill / "extra.md").write_text("stale")
    assert run(tmp_path) == "skill installed  break-ui\n"
    assert same(REPO / "assistant/skills/break-ui", skill)


def test_skips_without_claude_code(tmp_path):
    assert run(tmp_path) == "skills skipped (no ~/.claude)\n"
    assert not (tmp_path / ".claude").exists()


def test_update_and_install_only_warn_on_failure():
    update = (REPO / "deploy/update-node.sh").read_text()
    assert 'bash assistant/install-skills.sh || echo "warning' in update
    assert update.count("\n  skills\n") == 1 and update.count("\nskills\nexit 0") == 1
    install = (REPO / "services/hub/app/install-node.sh").read_text()
    assert 'bash "$DIR/assistant/install-skills.sh" || say' in install
