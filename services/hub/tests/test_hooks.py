from app.models import Message


def test_lead_hook(anon, app, monkeypatch):
    payload = {"lead_id": 7, "kind": "access", "source": "/#access"}
    assert anon.post("/hooks/lead", json=payload).status_code == 404  # no token configured
    monkeypatch.setenv("HUB_LEAD_HOOK_TOKEN", "s3cret")
    assert anon.post("/hooks/lead?token=nope", json=payload).status_code == 401
    assert anon.post("/hooks/lead", json=payload).status_code == 401
    r = anon.post("/hooks/lead?token=s3cret", json={**payload, "email": "x@y.z"})
    assert r.status_code == 200
    r = anon.post("/hooks/lead", json=payload, headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200
    with app.state.Session() as s:
        msgs = s.query(Message).all()
        assert len(msgs) == 2
        assert "#7" in msgs[0].text and "access" in msgs[0].text and "x@y.z" not in msgs[0].text
