from fastapi.testclient import TestClient

from app import lease
from app.main import create_app

from .conftest import BASE


def test_first_taker_wins_and_renews():
    store = lease.MemoryStore()
    a = lease.acquire(store, "a", now=100)
    assert a.epoch == 1 and a.expires_at == 100 + lease.TTL
    assert lease.acquire(store, "b", now=110) is None
    assert lease.acquire(store, "a", now=110).epoch == 1


def test_expired_lease_moves_with_higher_epoch():
    store = lease.MemoryStore()
    lease.acquire(store, "a", now=100)
    b = lease.acquire(store, "b", now=100 + lease.TTL + 1)
    assert (b.holder, b.epoch) == ("b", 2)
    # the old holder wakes up and cannot take it back
    assert lease.acquire(store, "a", now=100 + lease.TTL + 2) is None


def test_race_loses_on_stale_etag():
    store = lease.MemoryStore()
    lease.acquire(store, "a", now=100)
    _, etag = lease.read(store)
    lease.acquire(store, "a", now=101)  # etag moves on
    try:
        store.put(b"{}", etag)
        raise AssertionError("stale write accepted")
    except lease.Conflict:
        pass


def test_release_lets_next_take_at_once():
    store = lease.MemoryStore()
    lease.acquire(store, "a", now=100)
    assert not lease.release(store, "b")
    assert lease.release(store, "a")
    assert lease.acquire(store, "b", now=101).epoch == 2


def test_off_by_default(app):
    assert app.state.lease is None


def test_guard_refuses_writes_without_lease(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_ALLOWED_HOSTS", "")
    monkeypatch.setenv("HUB_ENV_FILE", str(tmp_path / "test.env"))
    store = lease.MemoryStore()
    lease.acquire(store, "other-host", now=__import__("time").time())
    app = create_app(data_dir=str(tmp_path), static_dir=str(tmp_path / "x"), lease_store=store)
    with TestClient(app, base_url=BASE) as c:
        assert c.get("/healthz").json() == {"ok": True, "writer": False}
        r = c.post("/api/auth/pin", json={"pin": "1234"})
        assert r.status_code == 503 and r.json() == {"moved": True}
        assert c.get("/api/nodes/x/stream").status_code == 503
        # once the other lease is released this host takes it on the next tick
        assert lease.release(store, "other-host")
        app.state.lease.tick()
        assert c.get("/healthz").json() == {"ok": True, "writer": True}
        assert c.post("/api/auth/pin", json={"pin": "1234"}).status_code != 503
