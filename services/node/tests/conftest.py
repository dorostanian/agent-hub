import pytest

from node import connectors, info, tmux


@pytest.fixture(autouse=True)
def no_real_tmux_or_cli(monkeypatch):
    """Nothing in the node tests may reach a real tmux session, agent CLI, git or launchctl:
    tmux and the settings collectors' command runners fail unless a test fakes them."""

    def blocked(*args, **kwargs):
        raise RuntimeError(f"real command blocked in tests: {args}")

    monkeypatch.setattr(tmux, "tmux", blocked)
    monkeypatch.setattr(info, "run", blocked)
    monkeypatch.setattr(connectors, "run", blocked)
