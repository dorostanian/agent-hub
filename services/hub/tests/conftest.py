import pytest
from fastapi.testclient import TestClient

from app.auth import COOKIE, create_session
from app.main import create_app

BASE = "http://127.0.0.1:8790"


@pytest.fixture
def app(tmp_path, monkeypatch):
    # keep the developer's .env out of the request guard
    monkeypatch.setenv("HUB_ALLOWED_HOSTS", "")
    monkeypatch.setenv("HUB_ALLOWED_LOGINS", "")
    return create_app(data_dir=str(tmp_path), static_dir=str(tmp_path / "nostatic"))


@pytest.fixture
def client(app):
    """An unlocked browser: its session is made directly, no PIN involved."""
    with TestClient(app, base_url=BASE) as c:
        with app.state.Session() as s:
            c.cookies.set(COOKIE, create_session(s))
        yield c


@pytest.fixture
def anon(client, app):
    """A second client without a session (the app is already started by `client`)."""
    return TestClient(app, base_url=BASE)


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out
