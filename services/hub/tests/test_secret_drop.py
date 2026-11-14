import logging
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import routes_secrets
from app.core import now
from app.models import Delivery, Message, SecretDrop
from tests.conftest import BASE

VALUE = "s3cr3t-Value-0000-xyz"


@pytest.fixture
def node(client, app):
    return TestClient(app, base_url=BASE)  # grace mode: no node token needed in tests


@pytest.fixture
def browser(client, app):
    """The user's phone: no app session, only the link."""
    return TestClient(app, base_url=BASE, headers={"sec-fetch-site": "same-origin"})


def ask(node, name="github_token", **kw) -> tuple[dict, str]:
    r = node.post("/api/nodes/lap/secrets", json={"name": name, **kw})
    assert r.status_code == 200, r.text
    out = r.json()
    return out, out["url"].split(BASE, 1)[-1]


def everything(app) -> bytes:
    """Every byte the hub keeps on disk: the database with its WAL, and the other data files."""
    data = Path(app.state.media_dir).parent
    return b"".join(p.read_bytes() for p in data.rglob("*") if p.is_file())


def test_link_is_single_use_and_never_stores_or_relays_the_value(app, node, browser):
    out, path = ask(node, note="for the deploy", thread_id=None)
    assert out["name"] == "GITHUB_TOKEN" and out["status"] == "pending"
    token = path.rsplit("/", 1)[-1]
    page = browser.get(path)
    assert page.status_code == 200
    assert 'type="password"' in page.text and "for the deploy" in page.text
    assert page.headers["cache-control"].startswith("no-store")
    assert page.headers["referrer-policy"] == "no-referrer"
    r = browser.post(path, data={"value": VALUE})
    assert r.status_code == 200 and "Received" in r.text and VALUE not in r.text
    assert 'class="close"' in r.text and 'id="closehint"' in r.text
    assert (
        "window.close()" in routes_secrets.SCRIPT
        and f"<script>{routes_secrets.SCRIPT}</script>" in r.text
    )
    # dead after one submit, for GET and POST
    assert browser.get(path).status_code == 404
    assert browser.post(path, data={"value": "other"}).status_code == 404
    with app.state.Session() as s:
        d = s.query(SecretDrop).one()
        assert d.status == "filled" and d.ciphertext and VALUE.encode() not in d.ciphertext
        assert token not in d.token_hash
        msgs = s.query(Message).all()
        assert [m.kind for m in msgs] == ["notice"]
        assert "GITHUB_TOKEN" in msgs[0].text and VALUE not in msgs[0].text + msgs[0].html
        payloads = [d.payload for d in s.query(Delivery)]
        assert {"cmd": "secret", "name": "GITHUB_TOKEN", "state": "received"}.items() <= (
            payloads[-1].items()
        )
        assert VALUE not in repr(payloads)
    blob = everything(app)
    assert VALUE.encode() not in blob and token.encode() not in blob


def test_use_then_wipe(app, node, browser):
    _, path = ask(node)
    browser.post(path, data={"value": VALUE})
    r = node.post("/api/nodes/lap/secrets/GITHUB_TOKEN/take", json={})
    assert r.json() == {"name": "GITHUB_TOKEN", "value": VALUE}
    st = node.get("/api/nodes/lap/secrets/github_token").json()
    assert st["status"] == "used" and st["stored"] is False
    assert node.post("/api/nodes/lap/secrets/GITHUB_TOKEN/take", json={}).status_code == 410
    with app.state.Session() as s:
        assert s.query(SecretDrop).one().ciphertext is None


def test_keep_allows_a_second_take_until_the_day_is_over(app, node, browser):
    _, path = ask(node)
    browser.post(path, data={"value": VALUE})
    take = "/api/nodes/lap/secrets/GITHUB_TOKEN/take"
    assert node.post(take, json={"keep": True}).json()["value"] == VALUE
    assert node.post(take, json={}).json()["value"] == VALUE
    assert node.post(take, json={}).status_code == 410


def test_filled_value_is_wiped_after_24h(app, node, browser):
    _, path = ask(node)
    browser.post(path, data={"value": VALUE})
    with app.state.Session() as s:
        s.query(SecretDrop).one().filled_at = now() - timedelta(hours=25)
        s.commit()
    assert node.post("/api/nodes/lap/secrets/GITHUB_TOKEN/take", json={}).status_code == 410


def test_take_before_fill_waits(node):
    ask(node)
    r = node.post("/api/nodes/lap/secrets/GITHUB_TOKEN/take", json={})
    assert r.status_code == 409


def test_expired_link_is_dead_and_the_assistant_is_told(app, node, browser):
    _, path = ask(node, ttl=1)
    with app.state.Session() as s:
        s.query(SecretDrop).one().expires_at = now() - timedelta(seconds=1)
        s.commit()
    assert browser.get(path).status_code == 404
    assert browser.post(path, data={"value": VALUE}).status_code == 404
    assert node.get("/api/nodes/lap/secrets/GITHUB_TOKEN").json()["status"] == "expired"
    with app.state.Session() as s:
        states = [d.payload.get("state") for d in s.query(Delivery)]
        assert "expired" in states


def test_wrong_token_and_rate_limit(app, node, browser):
    _, path = ask(node)
    assert browser.get("/drop/not-a-real-token").status_code == 404
    assert browser.post("/drop/not-a-real-token", data={"value": VALUE}).status_code == 404
    app.state.drop_limit = routes_secrets.RateLimit(limit=3)
    for _ in range(3):
        browser.get("/drop/guess")
    assert browser.get(path).status_code == 429
    with app.state.Session() as s:
        assert s.query(SecretDrop).one().status == "pending"


def test_new_request_voids_the_old_link(node, browser):
    _, old = ask(node)
    _, new = ask(node)
    assert browser.get(old).status_code == 404
    assert browser.get(new).status_code == 200


def test_empty_value_keeps_the_link_open(node, browser):
    _, path = ask(node)
    r = browser.post(path, data={"value": ""})
    assert r.status_code == 200 and "Type the value" in r.text
    assert browser.get(path).status_code == 200


def test_bad_name_and_foreign_thread(node):
    assert node.post("/api/nodes/lap/secrets", json={"name": "1bad"}).status_code == 422
    r = node.post("/api/nodes/lap/secrets", json={"name": "OK", "thread_id": 99999})
    assert r.status_code == 404


def test_no_session_needed_but_cross_site_posts_refused(app, node):
    _, path = ask(node)
    evil = TestClient(app, base_url=BASE, headers={"sec-fetch-site": "cross-site"})
    assert evil.post(path, data={"value": VALUE}).status_code == 403


def test_access_log_redacts_the_token():
    rec = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s"', ("1.2.3.4", "GET", "/drop/abc"), None
    )
    routes_secrets.RedactDrop().filter(rec)
    assert "abc" not in rec.getMessage() and "/drop/<redacted>" in rec.getMessage()


def test_key_file_is_owner_only(app):
    key = Path(app.state.media_dir).parent / "secret_drop.key"
    assert key.stat().st_mode & 0o777 == 0o600


def test_db_rows_hold_no_plaintext(app, node, browser):
    _, path = ask(node, name="DB_PASS")
    browser.post(path, data={"value": VALUE})
    db = Path(app.state.media_dir).parent / "hub.db"
    con = sqlite3.connect(db)
    dump = "\n".join(con.iterdump())
    con.close()
    assert VALUE not in dump


# named fields (hub-secret request NAME --fields A,B)

ID_VALUE, KEY_VALUE = "client-id-value-1234", "client-secret-value-5678"


def test_fields_page_has_one_masked_input_per_field_with_an_eye(node, browser):
    out, path = ask(node, name="acme", fields=["CLIENT_ID", "CLIENT_SECRET"])
    assert out["fields"] == ["CLIENT_ID", "CLIENT_SECRET"]
    page = browser.get(path)
    assert page.text.count('type="password"') == 2
    assert "<code>CLIENT_ID</code> =" in page.text and 'name="CLIENT_SECRET"' in page.text
    assert page.text.count('class="eye"') == 2
    csp = page.headers["content-security-policy"]
    assert f"script-src 'sha256-{routes_secrets.SCRIPT_HASH}'" in csp
    assert f"<script>{routes_secrets.SCRIPT}</script>" in page.text


def test_single_value_page_also_has_the_eye(node, browser):
    _, path = ask(node)
    page = browser.get(path)
    assert 'name="value"' in page.text and page.text.count('class="eye"') == 1


def test_fields_submit_needs_every_field(app, node, browser):
    _, path = ask(node, name="acme", fields=["CLIENT_ID", "CLIENT_SECRET"])
    r = browser.post(path, data={"CLIENT_ID": ID_VALUE, "CLIENT_SECRET": ""})
    assert r.status_code == 200 and "missing: CLIENT_SECRET" in r.text
    assert ID_VALUE not in r.text
    assert browser.get(path).status_code == 200  # still open
    with app.state.Session() as s:
        assert s.query(SecretDrop).one().ciphertext is None


def test_fields_take_returns_them_once_and_nothing_leaks(app, node, browser):
    _, path = ask(node, name="acme", fields=["CLIENT_ID", "CLIENT_SECRET"])
    r = browser.post(path, data={"CLIENT_ID": ID_VALUE, "CLIENT_SECRET": KEY_VALUE})
    assert r.status_code == 200 and "Received" in r.text
    assert ID_VALUE not in r.text and KEY_VALUE not in r.text
    st = node.get("/api/nodes/lap/secrets/ACME").json()
    assert st["status"] == "filled" and st["fields"] == ["CLIENT_ID", "CLIENT_SECRET"]
    assert ID_VALUE not in repr(st) and KEY_VALUE not in repr(st)
    with app.state.Session() as s:
        m = s.query(Message).one()
        assert "CLIENT_ID" in m.text and "CLIENT_SECRET" in m.text
        assert ID_VALUE not in m.text + m.html and KEY_VALUE not in m.text + m.html
        payload = s.query(Delivery).all()[-1].payload
        assert payload["fields"] == ["CLIENT_ID", "CLIENT_SECRET"]
        assert payload["state"] == "received" and KEY_VALUE not in repr(payload)
    blob = everything(app)
    assert ID_VALUE.encode() not in blob and KEY_VALUE.encode() not in blob
    take = node.post("/api/nodes/lap/secrets/ACME/take", json={})
    assert take.json() == {
        "name": "ACME",
        "fields": {"CLIENT_ID": ID_VALUE, "CLIENT_SECRET": KEY_VALUE},
    }
    assert node.post("/api/nodes/lap/secrets/ACME/take", json={}).status_code == 410


@pytest.mark.parametrize(
    "fields", [["client_id"], ["1X"], ["A-B"], ["A", "A"], [f"F{i}" for i in range(21)]]
)
def test_bad_field_names_refused(node, fields):
    r = node.post("/api/nodes/lap/secrets", json={"name": "ACME", "fields": fields})
    assert r.status_code == 422


def test_no_fields_is_a_single_value(node):
    out, _ = ask(node, fields=[])
    assert out["fields"] is None
