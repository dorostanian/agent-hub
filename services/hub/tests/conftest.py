import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    # keep the developer's .env out of the request guard
    monkeypatch.setenv("HUB_ALLOWED_HOSTS", "")
    monkeypatch.setenv("HUB_ALLOWED_LOGINS", "")
    return create_app(data_dir=str(tmp_path), static_dir=str(tmp_path / "nostatic"))


@pytest.fixture
def client(app):
    with TestClient(app, base_url="http://127.0.0.1:8790") as c:
        yield c


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out
