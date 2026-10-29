import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(data_dir=str(tmp_path), static_dir=str(tmp_path / "nostatic"))


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out
