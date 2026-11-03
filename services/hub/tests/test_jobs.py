"""Model and effort per scheduled job: stored per host, sent to its node."""

N = "/api/nodes/n1"
CAPS = {"agent": "claude", "schedules": "launchd", "job_settings": True}


def url(job="mailwatch", host="n1"):
    return f"/api/hosts/{host}/settings/jobs/{job}"


def pending(client, node="n1"):
    return client.get(f"/api/nodes/{node}/pending").json()


def job_cmds(client, node="n1"):
    return [d["jobs"] for d in pending(client, node) if d["cmd"] == "jobs"]


def test_default_until_set_and_in_settings(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    assert client.get("/api/hosts/n1/settings/jobs").json() == {"jobs": {}}
    assert client.get("/api/hosts/n1/settings").json()["jobs"] == {}
    assert client.get("/api/hosts/nope/settings/jobs").status_code == 404


def test_put_stores_and_queues_once(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    r = client.put(url(), json={"model": "sonnet", "effort": "medium"})
    assert r.status_code == 200
    want = {"mailwatch": {"model": "sonnet", "effort": "medium"}}
    assert r.json() == {"jobs": want, "queued": True}
    assert client.get("/api/hosts/n1/settings/jobs").json() == {"jobs": want}
    assert job_cmds(client) == [want]
    # the same values again: nothing new queued
    assert client.put(url(), json={"model": "sonnet"}).json()["queued"] is False
    assert len(job_cmds(client)) == 1


def test_fields_are_patched_and_default_clears(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    client.put(url(), json={"model": "opus"})
    r = client.put(url(), json={"effort": "high"}).json()
    assert r["jobs"] == {"mailwatch": {"model": "opus", "effort": "high"}}
    r = client.put(url(), json={"model": "default"}).json()
    assert r["jobs"] == {"mailwatch": {"effort": "high"}}
    r = client.put(url(), json={"effort": "default"}).json()
    assert r == {"jobs": {}, "queued": True}
    assert job_cmds(client)[-1] == {}


def test_jobs_are_per_job_and_per_host(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    client.post("/api/nodes/n2/register", json={"capabilities": CAPS})
    client.put(url("brief"), json={"model": "fable"})
    client.put(url("checkin", "n2"), json={"effort": "low"})
    one = client.get("/api/hosts/n1/settings/jobs").json()
    two = client.get("/api/hosts/n2/settings/jobs").json()
    assert one["jobs"] == {"brief": {"model": "fable"}}
    assert two["jobs"] == {"checkin": {"effort": "low"}}
    assert job_cmds(client, "n2") == [{"checkin": {"effort": "low"}}]


def test_refused_values_jobs_and_old_nodes(client):
    client.post(f"{N}/register", json={"capabilities": CAPS})
    assert client.put(url(), json={"model": "gpt-6"}).status_code == 422
    assert client.put(url(), json={"effort": "ultra"}).status_code == 422
    assert client.put(url("session"), json={"model": "haiku"}).status_code == 400
    client.post(f"{N}/register", json={"capabilities": {**CAPS, "job_settings": None}})
    assert client.put(url(), json={"model": "haiku"}).status_code == 409
    client.post(f"{N}/register", json={})
    r = client.put(url(), json={"model": "haiku"})
    assert r.status_code == 409 and "node:update" in r.text
    assert job_cmds(client) == []


def test_register_returns_the_jobs(client):
    assert client.post(f"{N}/register", json={"capabilities": CAPS}).json()["jobs"] == {}
    client.put(url(), json={"effort": "xhigh"})
    r = client.post(f"{N}/register", json={"capabilities": CAPS})
    assert r.json()["jobs"] == {"mailwatch": {"effort": "xhigh"}}
