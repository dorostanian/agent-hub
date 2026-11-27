from tests.conftest import drain

N = "/api/nodes/test-node"
CMDS = [
    {"name": "checkin", "description": "Check-in", "text": "[scheduled] check-in", "pinned": True},
    {"name": "interrupt", "action": "interrupt", "confirm": True},
]


def pending(client):
    return client.get(f"{N}/pending").json()


def test_register_node_lists_host(client):
    r = client.post(f"{N}/register", json={"commands": CMDS})
    effort = {"main": "low", "agents": "xhigh", "max_agents": 6, "saved": False}
    assert r.status_code == 200 and r.json() == {"prefs": {}, "jobs": {}, "effort": effort}
    hosts = client.get("/api/hosts").json()
    assert [h["name"] for h in hosts] == ["test-node"]
    assert hosts[0]["online"] is True
    assert [c["name"] for c in hosts[0]["commands"]] == ["checkin", "interrupt"]


def test_invalid_node_name(client):
    assert client.post("/api/nodes/bad name!/register", json={}).status_code in (400, 404)


def test_post_message_and_sse_fanout(client, app):
    client.post(f"{N}/register", json={})
    q = app.state.broker.subscribe()
    r = client.post(
        f"{N}/messages",
        json={"html": "<b>hi</b><script>x</script>", "buttons": [["Yes", "No"], ["Later"]]},
    )
    m = r.json()
    assert m["html"] == "<b>hi</b>" and m["direction"] == "out"
    # nothing to go by: the host's Inbox
    assert m["thread_id"] == client.get("/api/hosts/test-node/threads").json()[0]["id"]
    assert m.pop("checklist") == []  # only the reply to the node carries it
    events = drain(q)
    assert ("message", m) in events
    host_ev = [d for e, d in events if e == "host"][-1]
    assert host_ev["unread"] == 1
    msgs = client.get("/api/hosts/test-node/messages").json()
    assert [x["id"] for x in msgs] == [m["id"]]
    client.post("/api/hosts/test-node/read", json={"last_id": m["id"]})
    assert client.get("/api/hosts").json()[0]["unread"] == 0


def test_user_message_queued_for_node_with_reply(client):
    client.post(f"{N}/register", json={})
    out = client.post(f"{N}/messages", json={"html": "Deploy <i>now</i>?"}).json()
    sent = client.post(
        "/api/hosts/test-node/messages", json={"text": "go ahead", "reply_to": out["id"]}
    ).json()
    [d] = pending(client)
    assert d["cmd"] == "deliver" and d["id"] == sent["id"] and d["text"] == "go ahead"
    assert d["reply_to"] == out["id"] and d["reply_text"] == "Deploy now?"
    client.post(f"{N}/ack", json={"ids": [d["delivery"]]})
    assert pending(client) == []


def test_composer_model_and_effort_go_with_the_message(client):
    client.post(f"{N}/register", json={})
    body = {"text": "research this", "model": "opus", "effort": "high"}
    client.post("/api/hosts/test-node/messages", json=body)
    client.post("/api/hosts/test-node/messages", json={"text": "plain", "effort": None})
    client.post("/api/hosts/test-node/messages", json={"text": "/compact", "model": "opus"})
    a, b, c = pending(client)
    assert a["run"] == {"model": "opus", "effort": "high"}
    assert "run" not in b and "run" not in c
    bad = client.post("/api/hosts/test-node/messages", json={"text": "x", "model": "gpt"})
    assert bad.status_code == 422


def test_composer_pick_goes_with_voice_photos_and_files(client):
    client.post(f"{N}/register", json={})
    pick = {"model": "sonnet", "effort": "xhigh"}
    H = "/api/hosts/test-node"
    client.post(f"{H}/voice", files={"file": ("v.webm", b"\x1aE", "audio/webm")}, data=pick)
    png = ("a.png", b"\x89PNG", "image/png")
    client.post(f"{H}/photos", files={"files": png}, data={"text": "cap", **pick})
    client.post(f"{H}/files", files={"files": ("a.txt", b"hi", "text/plain")}, data=pick)
    client.post(f"{H}/files", files={"files": ("b.txt", b"hi", "text/plain")})
    v, p, f, plain = pending(client)
    assert [d["cmd"] for d in (v, p, f)] == ["voice", "photo", "file"]
    assert v["run"] == p["run"] == f["run"] == pick
    assert "run" not in plain
    bad = client.post(
        f"{H}/files", files={"files": ("c.txt", b"x", "text/plain")}, data={"model": "gpt"}
    )
    assert bad.status_code == 422


def test_form_submit_delivered_and_locked(client):
    client.post(f"{N}/register", json={})
    form = {"fields": [{"name": "qty", "type": "number"}, {"name": "ok", "type": "toggle"}]}
    m = client.post(f"{N}/messages", json={"html": "Order?", "form": form}).json()
    r = client.post(
        f"/api/messages/{m['id']}/answer", json={"type": "form", "value": {"qty": 2, "ok": True}}
    )
    assert r.status_code == 200 and r.json()["message"]["answer"]["value"] == {"qty": 2, "ok": True}
    [d] = pending(client)
    assert d["kind"] == "form" and d["text"] == '{"qty":2,"ok":true}' and d["reply_to"] == m["id"]
    again = client.post(f"/api/messages/{m['id']}/answer", json={"type": "form", "value": {}})
    assert again.status_code == 409


def test_button_and_select(client):
    client.post(f"{N}/register", json={})
    b = client.post(f"{N}/messages", json={"html": "x", "buttons": [["A", "B"]]}).json()
    assert (
        client.post(
            f"/api/messages/{b['id']}/answer", json={"type": "button", "value": "Z"}
        ).status_code
        == 400
    )
    client.post(f"/api/messages/{b['id']}/answer", json={"type": "button", "value": "B"})
    sel = client.post(
        f"{N}/messages",
        json={"html": "pick", "select": {"options": ["a", "b", "c"], "multi": True}},
    )
    client.post(
        f"/api/messages/{sel.json()['id']}/answer", json={"type": "select", "value": ["a", "c"]}
    )
    kinds = [(d["kind"], d["text"]) for d in pending(client)]
    assert kinds == [("button", "B"), ("select", "a, c")]


def test_openui_tap_sends_action_as_button(client):
    client.post(f"{N}/register", json={})
    prog = 'root = Card("Deploy", [b], "deploy  now")\nb = Button("Skip", "skip \\"it\\" & wait")'
    m = client.post(f"{N}/messages", json={"html": f'Pick<pre class="openui">{prog}</pre>'}).json()
    url = f"/api/messages/{m['id']}/answer"
    for bad in ["not in the block", "", "x" * 500, ["deploy now"]]:
        assert client.post(url, json={"type": "openui", "value": bad}).status_code in (400, 422)
    r = client.post(url, json={"type": "openui", "value": 'skip "it" & wait'})
    assert r.status_code == 200
    assert r.json()["message"]["answer"] == {"type": "openui", "value": 'skip "it" & wait'}
    [d] = pending(client)
    assert d["kind"] == "button" and d["text"] == 'skip "it" & wait' and d["reply_to"] == m["id"]
    # one tap per message
    assert client.post(url, json={"type": "openui", "value": "deploy now"}).status_code == 409
    # plain-text fence works the same, whitespace collapsed
    t = client.post(f"{N}/messages", json={"html": '```openui\nroot = Button("Go", "go  on")\n```'})
    url = f"/api/messages/{t.json()['id']}/answer"
    assert client.post(url, json={"type": "openui", "value": "go on"}).status_code == 200


def test_status_react_and_state(client, app):
    client.post(f"{N}/register", json={})
    q = app.state.broker.subscribe()
    client.put(f"{N}/status", json={"html": "<b>Working on</b>\n• x<img src=x>"})
    client.post(
        f"{N}/state",
        json={
            "master_state": "busy",
            "activity": {"now": "Thinking… · Bash(ls)", "last": {"text": "x", "at": None}},
            "agents": {
                "active": [{"id": "a1"}],
                "finished": [],
                "processes": [{"id": "b1", "kind": "process", "running": True}],
                "background": 2,
            },
        },
    )
    h = client.get("/api/hosts").json()[0]
    assert h["status_html"] == "<b>Working on</b>\n• x" and h["status_at"]
    assert h["master_state"] == "busy" and h["agents"]["active"][0]["id"] == "a1"
    assert h["agents"]["processes"][0]["id"] == "b1" and h["agents"]["background"] == 2
    assert h["activity"]["now"] == "Thinking… · Bash(ls)"
    sent = client.post("/api/hosts/test-node/messages", json={"text": "hello"}).json()
    r = client.post(f"{N}/react", json={"id": sent["id"], "emoji": "👍"})
    assert r.json()["reactions"] == ["👍"]
    assert any(e == "host" and d["master_state"] == "busy" for e, d in drain(q))


def test_controls(client):
    client.post(f"{N}/register", json={})
    api = "/api/hosts/test-node/control"
    client.post(api, json={"action": "interrupt"})
    client.post(api, json={"action": "stop_agent", "agent_id": "abc"})
    client.post(api, json={"action": "tell_agent", "agent_id": "abc", "text": "hurry"})
    client.post(api, json={"action": "stop_process", "process_id": "b8atc6uuv"})
    assert client.post(api, json={"action": "stop_agent"}).status_code == 400
    assert client.post(api, json={"action": "stop_process"}).status_code == 400
    bad = {"action": "stop_process", "process_id": "x; rm -rf /"}
    assert client.post(api, json=bad).status_code == 422
    assert [(d["cmd"], d.get("text")) for d in pending(client)] == [
        ("interrupt", None),
        ("raw", "[web] stop agent abc"),
        ("raw", "[web] tell agent abc: hurry"),
        ("raw", "[web] stop process b8atc6uuv"),
    ]


def test_commands_from_node_and_run(client):
    client.post(f"{N}/register", json={"commands": CMDS})
    m = client.post("/api/hosts/test-node/commands/checkin/run", json={}).json()
    assert m["text"] == "[scheduled] check-in"
    client.post("/api/hosts/test-node/commands/checkin/run", json={"args": "quick"})
    client.post("/api/hosts/test-node/commands/interrupt/run", json={})
    assert client.post("/api/hosts/test-node/commands/nope/run", json={}).status_code == 404
    assert [(d["cmd"], d.get("text")) for d in pending(client)] == [
        ("deliver", "[scheduled] check-in"),
        ("deliver", "[scheduled] check-in quick"),
        ("interrupt", None),
    ]


def test_edit_commands_goes_to_node_and_back(client):
    client.post(f"{N}/register", json={"commands": CMDS})
    new = [{"name": "car", "description": "Car", "icon": "car", "text": "car status"}]
    client.put("/api/hosts/test-node/commands", json={"commands": new})
    [d] = pending(client)
    assert d["cmd"] == "set_commands" and d["commands"][0]["name"] == "car"
    # the node writes its file and confirms with the stored list
    client.put(f"{N}/commands", json={"commands": d["commands"]})
    assert [c["name"] for c in client.get("/api/hosts").json()[0]["commands"]] == ["car"]
    bad = client.put("/api/hosts/test-node/commands", json={"commands": [{"name": "Bad Name"}]})
    assert bad.status_code == 422


def test_voice_upload_transcript_and_prefs(client):
    client.post(f"{N}/register", json={})
    r = client.post(
        "/api/hosts/test-node/voice", files={"file": ("v.webm", b"\x1aE\xdf\xa3", "audio/webm")}
    )
    m = r.json()
    assert m["kind"] == "voice" and m["audio_url"].endswith(".webm")
    assert client.get(m["audio_url"]).content == b"\x1aE\xdf\xa3"
    [d] = pending(client)
    assert d["cmd"] == "voice" and d["audio_url"] == m["audio_url"]
    t = client.post(f"{N}/messages/{m['id']}/transcript", json={"text": "hello there"}).json()
    assert t["text"] == "hello there"
    client.put("/api/hosts/test-node/prefs", json={"voice_replies": True})
    assert client.post(f"{N}/register", json={}).json() == {
        "prefs": {"voice_replies": True},
        "jobs": {},
        "effort": {"main": "low", "agents": "xhigh", "max_agents": 6, "saved": False},
    }
    out = client.post(f"{N}/messages", json={"html": "spoken"}).json()
    a = client.post(
        f"{N}/messages/{out['id']}/audio", files={"file": ("r.m4a", b"abc", "audio/mp4")}
    ).json()
    assert a["audio_url"].endswith(".m4a")


def test_node_attaches_files_to_its_message(client, app, monkeypatch):
    client.post(f"{N}/register", json={})
    out = client.post(f"{N}/messages", json={"html": "report"}).json()
    assert out["files"] is None
    q = app.state.broker.subscribe()
    pdf = {"file": ("Q3 report.pdf", b"%PDF-1.4 x", "application/pdf")}
    m = client.post(f"{N}/messages/{out['id']}/files", files=pdf).json()
    [f] = m["files"]
    assert (f["name"], f["size"], f["type"]) == ("Q3 report.pdf", 10, "application/pdf")
    assert f["url"].startswith("/media/") and f["url"].endswith(".pdf")
    got = client.get(f["url"])
    assert got.content == b"%PDF-1.4 x" and got.headers["content-type"] == "application/pdf"
    assert [d for e, d in drain(q) if e == "message"][-1]["files"] == m["files"]
    # a page or script is kept as .bin (download only), under its plain name
    page = {"file": ("../x.html", b"<script>", "text/html")}
    m = client.post(f"{N}/messages/{out['id']}/files", files=page).json()
    assert m["files"][1]["name"] == "x.html" and m["files"][1]["url"].endswith(".bin")
    assert client.get("/api/hosts/test-node/messages").json()[-1]["files"] == m["files"]
    monkeypatch.setattr("app.routes_ui.MAX_FILE_BYTES", 4)
    big = {"file": ("a.pdf", b"12345", "application/pdf")}
    r = client.post(f"{N}/messages/{out['id']}/files", files=big)
    assert r.status_code == 413 and r.json()["detail"] == "a.pdf is larger than 25 MB"
    monkeypatch.setattr("app.routes_node.MAX_FILES", 2)
    txt = {"file": ("a.txt", b"a", "text/plain")}
    assert client.post(f"{N}/messages/{out['id']}/files", files=txt).status_code == 400
    theirs = client.post("/api/nodes/other/messages", json={"html": "x"}).json()
    r = client.post(f"{N}/messages/{theirs['id']}/files", files=pdf)
    assert r.status_code == 404


def test_images_and_pdfs_served_for_the_viewer(client):
    """Images (SVG too) and PDFs keep their extension and type; an SVG is sandboxed so it can
    never run scripts, a PDF shows inline and only the app may frame it."""
    client.post(f"{N}/register", json={})
    out = client.post(f"{N}/messages", json={"html": "files"}).json()
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    sent = [
        ("chart.svg", svg, "image/svg+xml"),
        ("a.png", b"\x89PNG", "image/png"),
        ("b.jpeg", b"\xff\xd8", "image/jpeg"),
        ("c.webp", b"RIFF", "image/webp"),
        ("d.gif", b"GIF89a", "image/gif"),
        ("e.heic", b"heic", "image/heic"),
        ("f.avif", b"avif", "image/avif"),
        ("g.pdf", b"%PDF-1.7", "application/pdf"),
    ]
    for name, data, ctype in sent:
        m = client.post(f"{N}/messages/{out['id']}/files", files={"file": (name, data, ctype)})
        f = m.json()["files"][-1]
        assert f["url"].endswith(name[name.rindex(".") :]) and f["type"] == ctype
        r = client.get(f["url"])
        assert r.content == data and r.headers["content-type"].split(";")[0] == ctype
        assert r.headers["x-content-type-options"] == "nosniff"
        if ctype == "application/pdf":
            assert r.headers["content-disposition"] == "inline"
            assert r.headers["x-frame-options"] == "SAMEORIGIN"
            assert r.headers["content-security-policy"] == "frame-ancestors 'self'"
        else:
            assert r.headers["x-frame-options"] == "DENY"
            csp = r.headers["content-security-policy"]
            assert "sandbox" in csp and "default-src 'none'" in csp


def test_file_upload_from_composer_queued(client, monkeypatch):
    client.post(f"{N}/register", json={})
    files = [
        ("files", ("Lease contract.pdf", b"%PDF-1.7", "application/pdf")),
        ("files", ("notes.txt", b"hello", "text/plain")),
    ]
    m = client.post("/api/hosts/test-node/files", files=files, data={"text": " sign "}).json()
    assert m["kind"] == "file" and m["text"] == "sign"
    names = [(f["name"], f["size"]) for f in m["files"]]
    assert names == [("Lease contract.pdf", 8), ("notes.txt", 5)]
    assert client.get(m["files"][0]["url"]).content == b"%PDF-1.7"
    [d] = pending(client)
    assert d["cmd"] == "file" and d["files"] == m["files"] and d["text"] == "sign"
    client.post(f"{N}/ack", json={"ids": [d["delivery"]]})
    assert client.get("/api/hosts/test-node/messages").json()[-1]["delivered_at"]
    monkeypatch.setattr("app.routes_ui.MAX_FILE_BYTES", 4)
    big = [("files", ("a.zip", b"12345", "application/zip"))]
    r = client.post("/api/hosts/test-node/files", files=big)
    assert r.status_code == 413 and "a.zip" in r.json()["detail"]
    assert pending(client) == []


def test_markdownish_and_identity(client):
    client.post(f"{N}/register", json={})
    m = client.post(
        "/api/hosts/test-node/messages",
        json={"text": "**hi** `x` 1 < 2"},
        headers={"Tailscale-User-Login": "amin@example.com"},
    ).json()
    assert m["html"] == "<b>hi</b> <code>x</code> 1 &lt; 2"
    assert m["user"] == "amin@example.com"
    assert client.get("/api/me", headers={"Tailscale-User-Login": "a@b"}).json()["login"] == "a@b"


def test_photo_upload_queued_with_caption(client, app):
    client.post(f"{N}/register", json={})
    files = [
        ("files", ("a.jpg", b"\xff\xd8jpeg", "image/jpeg")),
        ("files", ("b.png", b"\x89PNGdata", "image/png")),
    ]
    m = client.post("/api/hosts/test-node/photos", files=files, data={"text": " look "}).json()
    assert m["kind"] == "photo" and m["text"] == "look" and len(m["images"]) == 2
    assert m["images"][0].endswith(".jpg") and m["images"][1].endswith(".png")
    assert client.get(m["images"][0]).content == b"\xff\xd8jpeg"
    [d] = pending(client)
    assert d["cmd"] == "photo" and d["images"] == m["images"] and d["text"] == "look"
    listed = client.get("/api/hosts/test-node/messages").json()
    assert listed[-1]["images"] == m["images"]


def test_gif_photo_kept_as_is_so_it_animates(client):
    """A GIF from the composer is stored byte for byte as .gif and served as image/gif."""
    client.post(f"{N}/register", json={})
    gif = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;" * 3
    files = [("files", ("anim.gif", gif, "image/gif"))]
    m = client.post("/api/hosts/test-node/photos", files=files).json()
    [url] = m["images"]
    r = client.get(url)
    assert url.endswith(".gif") and r.content == gif
    assert r.headers["content-type"] == "image/gif"


def test_photo_upload_rejects_bad_type_and_size(client, app, monkeypatch):
    client.post(f"{N}/register", json={})
    bad = client.post(
        "/api/hosts/test-node/photos", files=[("files", ("x.txt", b"hi", "text/plain"))]
    )
    assert bad.status_code == 415
    monkeypatch.setattr("app.routes_ui.MAX_PHOTO_BYTES", 4)
    big = client.post(
        "/api/hosts/test-node/photos", files=[("files", ("a.jpg", b"12345", "image/jpeg"))]
    )
    assert big.status_code == 413
    assert pending(client) == []


def test_vapid_subject_drops_port():
    from app.push import vapid_subject

    assert vapid_subject("https://h.ts.net:8447/x") == "https://h.ts.net"
    assert vapid_subject("mailto:a@b.nl") == "mailto:a@b.nl"
    assert vapid_subject("").startswith("mailto:")


def test_links_seeded_and_replaced(client, app):
    seeded = client.get("/api/links").json()
    assert [x["name"] for x in seeded] == ["Home Assistant", "Dashboard", "bunqer", "Tasks", "Gist"]
    assert seeded[0] == {
        "name": "Home Assistant",
        "url": "https://amins-macbook-pro.taild6e995.ts.net:8123",
        "icon": "home",
    }
    q = app.state.broker.subscribe()
    new = [
        {"name": "Gist", "url": "https://kb.example:10000", "icon": "book"},
        {"name": "Grafana", "url": "http://grafana.local"},
    ]
    r = client.put("/api/links", json={"links": new})
    assert r.status_code == 200
    assert client.get("/api/links").json() == [new[0], {**new[1], "icon": "globe"}]
    assert any(e == "links" and len(d["links"]) == 2 for e, d in drain(q))
    bad = client.put("/api/links", json={"links": [{"name": "x", "url": "javascript:alert(1)"}]})
    assert bad.status_code == 422
    assert client.put("/api/links", json={"links": []}).json() == []


def test_push_text_drops_quotes():
    from app.render import push_text

    html = "<blockquote>what is the weather</blockquote>\n☀️ <b>Sunny</b>, 18°C"
    assert push_text(html) == "☀️ Sunny, 18°C"


def test_render_keeps_tables_without_gaps():
    from app.render import render

    out = render('<table>\n <tr><th>a</th><td class="best" onclick="x()">1</td></tr>\n</table>')
    assert out == '<table><tbody><tr><th>a</th><td class="best">1</td></tr></tbody></table>'
    out = render("<b>t</b>\n<table><tr><td>1</td></tr></table>\nnext")
    assert out == "<b>t</b><table><tbody><tr><td>1</td></tr></tbody></table>next"


def test_render_turns_markdown_pipe_tables_into_tables():
    from app.render import render

    # t4: results came through as raw pipes or <pre> text; a pipe table is a real table now
    md = (
        "**Runs**\n| Setup | Legs | PnL | Note |\n|---|---|--:|:--|\n"
        "| E alone | 24 | 71.0k | 12 |\n| Fast | - | $5,563 | flat |\n\nnext"
    )
    head = '<tr><th>Setup</th><th>Legs</th><th>PnL</th><th class="l">Note</th></tr>'
    rows = (
        '<tr><td>E alone</td><td>24</td><td>71.0k</td><td class="l">12</td></tr>'
        '<tr><td>Fast</td><td>-</td><td>$5,563</td><td class="l">flat</td></tr>'
    )
    table = f"<table><thead>{head}</thead><tbody>{rows}</tbody></table>"
    assert render(md) == f"<b>Runs</b>{table}\nnext"
    # in an HTML message too, text columns align left, short rows are padded, \\| is a pipe
    out = render("<b>t</b>\na | b\n:-- | ---\nx \\| y | ok\nz\n")
    assert out == (
        '<b>t</b><table><thead><tr><th>a</th><th class="l">b</th></tr></thead><tbody>'
        '<tr><td>x | y</td><td class="l">ok</td></tr></tbody></table>z\n'
    )
    # t4 w43177: a question whose lines end in <br> shows its table too, not raw pipes
    out = render("<b>t</b><br>| a | b |<br>|---|---|<br>| x | y |<br>z<br>w")
    assert out == (
        '<b>t</b><table><thead><tr><th>a</th><th class="l">b</th></tr></thead><tbody>'
        '<tr><td>x</td><td class="l">y</td></tr></tbody></table>z<br>w'
    )
    # no separator row: not a table; inside <pre> it stays text
    assert render("a | b\nc | d") == "a | b\nc | d"
    assert render("<b>a</b> | b<br>c | d") == "<b>a</b> | b<br>c | d"
    pre = "<pre>| a | b |\n|---|---|\n| 1 | 2 |</pre>"
    assert render(f"<b>t</b>{pre}") == f"<b>t</b>{pre}"
    assert render("```\n| a | b |\n|---|---|\n```") == "<pre>| a | b |\n|---|---|</pre>"


def test_render_keeps_colored_highlights_from_a_fixed_class_set():
    from app.render import plain, render

    # a message with only highlights is HTML too, not escaped as markdown
    assert render("VAT <mark>€22,543</mark> due") == "VAT <mark>€22,543</mark> due"
    out = render('<span class="good">up 4%</span> <mark class="bad">failed</mark>')
    assert out == '<span class="good">up 4%</span> <mark class="bad">failed</mark>'
    for c in ("good", "bad", "warn", "info"):
        for tag in ("span", "mark"):
            html = f'<b>x</b><{tag} class="{c}">y</{tag}>'
            assert render(html) == html
    cells = render('<table><tr><th class="l">a</th><td class="warn best">1</td></tr></table>')
    assert cells == (
        '<table><tbody><tr><th class="l">a</th><td class="warn best">1</td></tr></tbody></table>'
    )
    assert plain(out) == "up 4% failed"


def test_render_drops_unknown_classes_styles_and_scripts():
    from app.render import render

    # app classes (an overlay, the layout's own rows) never come through
    assert render('<b>x</b><span class="fixed inset-0 good">y</span>') == (
        '<b>x</b><span class="good">y</span>'
    )
    assert render('<b>x</b><span class="li mk">y</span>') == '<b>x</b><span class="">y</span>'
    assert render('<b>x</b><mark class="z-50">y</mark>') == '<b>x</b><mark class="">y</mark>'
    assert render('<b>x</b><td class="fixed">1</td>') == "<b>x</b>1"
    assert render('<b>x</b><code class="fixed inset-0">c</code>') == "<b>x</b><code>c</code>"
    out = render(
        '<b>x</b><span class="good" style="position:fixed" onclick="x()" id="a">y</span>'
        '<mark style="color:red" onmouseover="x()">z</mark><script>alert(1)</script>'
        '<img src=x onerror="x()"><div class="good">d</div>'
    )
    assert out == '<b>x</b><span class="good">y</span><mark>z</mark>d'


def test_render_turns_lists_into_bullet_lines():
    from app.render import plain, push_text, render

    # check-in w1774: <ul>/<li> were dropped, so title and bullets ran together on one line
    out = render(
        "🔎 <b>Check-in: 2 new</b><ul><li><b>bunq:</b> <b>€70</b> debit</li>"
        '<li>Meet <a href="https://x.test/m">link</a></li>\n<li>No change</li></ul>'
    )
    link = '<a href="https://x.test/m" target="_blank" rel="noopener noreferrer nofollow">link</a>'
    assert (
        out
        == f"🔎 <b>Check-in: 2 new</b>\n• <b>bunq:</b> <b>€70</b> debit\n• Meet {link}\n• No change"
    )
    assert push_text(out) == "🔎 Check-in: 2 new • bunq: €70 debit • Meet link • No change"
    nested = render("<ol><li>a<ul><li>b</li></ul></li><li>c</li></ol>\nnext")
    assert nested == "1. a\n  • b\n2. c\nnext"
    assert render("<p>one</p><p>two</p>") == "one\ntwo"
    # plain-text views keep words of separate blocks and cells apart
    blocks = "<b>t</b><br>b<blockquote>q</blockquote><table><tr><td>x</td><td>1</td></tr></table>"
    assert " ".join(plain(blocks).split()) == "t b q x 1"


def test_literal_backslash_n_from_an_agent_is_a_line_break(client):
    from app.render import real_newlines

    # w12582: "<b>Cause</b>\\nThe ...\\n• x" in a double-quoted shell argument showed "\\n"
    client.post(f"{N}/register", json={})
    m = client.post(f"{N}/messages", json={"html": "🔎 <b>Cause</b>\\nThe x.\\n• y"}).json()
    assert m["html"] == "🔎 <b>Cause</b>\nThe x.\n• y"
    client.put(f"{N}/status", json={"html": "<b>Working on</b>\\n• x"})
    assert client.get("/api/hosts").json()[0]["status_html"] == "<b>Working on</b>\n• x"
    # code keeps it, and an escaped backslash stays as is
    code = "<code>a\\nb</code> <pre>c\\nd</pre> `e\\nf` g\\\\nh"
    assert real_newlines(code) == code


def test_read_receipts_delivered_on_ack_then_seen(client, app):
    client.post(f"{N}/register", json={})
    sent = client.post("/api/hosts/test-node/messages", json={"text": "hi"}).json()
    assert sent["delivered_at"] is None and sent["seen_at"] is None
    [d] = pending(client)
    q = app.state.broker.subscribe()
    client.post(f"{N}/ack", json={"ids": [d["delivery"]]})
    [m] = [x for e, x in drain(q) if e == "message"]
    assert m["id"] == sent["id"] and m["delivered_at"] and m["seen_at"] is None
    r = client.post(f"{N}/messages/{sent['id']}/seen")
    assert r.status_code == 200 and r.json()["seen_at"]
    [m] = client.get("/api/hosts/test-node/messages").json()
    assert m["delivered_at"] and m["seen_at"]
    # only this node's own messages
    client.post("/api/nodes/other/register", json={})
    assert client.post(f"/api/nodes/other/messages/{sent['id']}/seen").status_code == 404


def test_ack_of_a_control_command_marks_no_message(client):
    client.post(f"{N}/register", json={})
    out = client.post(f"{N}/messages", json={"html": "x"}).json()
    client.post("/api/hosts/test-node/control", json={"action": "interrupt"})
    [d] = pending(client)
    client.post(f"{N}/ack", json={"ids": [d["delivery"]]})
    [m] = client.get("/api/hosts/test-node/messages").json()
    assert m["id"] == out["id"] and m["delivered_at"] is None


def test_restart_control_queues_a_short_lived_command(client):
    client.post(f"{N}/register", json={})
    r = client.post("/api/hosts/test-node/control", json={"action": "restart"})
    assert r.status_code == 200
    [d] = pending(client)
    assert d["cmd"] == "restart" and d["ttl"] == 120 and d["at"].endswith("Z")


def test_node_system_stats_sent_with_the_host(client, app):
    client.post(f"{N}/register", json={})
    assert client.get("/api/hosts").json()[0]["system"] is None
    q = app.state.broker.subscribe()
    body = {"cpu": 12.5, "mem": 71.0, "load": [1.2, 1.1, 0.9], "cores": 10}
    body |= {"mem_used_gb": 11.4, "mem_total_gb": 16.0}
    assert client.put(f"{N}/system", json=body).status_code == 200
    host = [d for e, d in drain(q) if e == "host"][-1]
    assert host["system"]["cpu"] == 12.5 and host["system"]["at"].endswith("Z")
    assert client.get("/api/hosts").json()[0]["system"]["mem_total_gb"] == 16.0
    assert client.put(f"{N}/system", json={**body, "cpu": 140}).status_code == 422
    assert client.get("/api/hosts").json()[0]["system"]["battery"] is None
    bat = {"percent": 14, "plugged": False, "secs_left": 1800}
    assert client.put(f"{N}/system", json={**body, "battery": bat}).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["battery"] == bat
    bad = {**body, "battery": {**bat, "percent": 120}}
    assert client.put(f"{N}/system", json=bad).status_code == 422


def test_node_agent_hook_in_capabilities_refreshed_by_system(client):
    hook = {"installed": True, "settings": "/s.json", "model": None, "effort": "high"}
    caps = {"agent": "claude", "agent_hook": {**hook, "session_env": True}}
    client.post(f"{N}/register", json={"capabilities": caps})
    host = client.get("/api/hosts").json()[0]
    assert host["capabilities"]["agent_hook"]["effort"] == "high"
    body = {"cpu": 1.0, "mem": 2.0, "agent_hook": {**hook, "effort": "max", "installed": False}}
    assert client.put(f"{N}/system", json=body).status_code == 200
    host = client.get("/api/hosts").json()[0]
    assert host["capabilities"]["agent_hook"]["effort"] == "max"
    assert host["capabilities"]["agent_hook"]["installed"] is False
    assert host["capabilities"]["agent"] == "claude"
    assert "agent_hook" not in host["system"]


def test_node_usage_stats_sent_with_the_system_stats(client):
    client.post(f"{N}/register", json={})
    stats = {"cost_day": 50.0, "cost_median": 10.0, "compactions_day": None, "spawns_hour": 3}
    stats |= {"spawns_hour_max": 6, "tools_per_turn_p90": 2, "turns": 4, "turns_over_6": 0}
    stats |= {"cost_month": 120.0, "credits_since": "2026-11-17T09:00:00", "cost_credits": 30.0}
    stats["at"] = "2026-11-17T12:00:00"
    body = {"cpu": 1.0, "mem": 2.0, "usage_stats": stats}
    assert client.put(f"{N}/system", json=body).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["usage_stats"] == stats
    bad = {**body, "usage_stats": {**stats, "cost_day": -1}}
    assert client.put(f"{N}/system", json=bad).status_code == 422


def test_node_plan_usage_sent_with_the_system_stats(client):
    client.post(f"{N}/register", json={})
    body = {"cpu": 1.0, "mem": 2.0}
    assert client.put(f"{N}/system", json=body).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["usage"] is None
    usage = {"five_hour": {"used_percentage": 38.5, "resets_at": 1761843600}, "at": 1761830000}
    assert client.put(f"{N}/system", json={**body, "usage": usage}).status_code == 200
    got = client.get("/api/hosts").json()[0]["system"]["usage"]
    assert got == {**usage, "seven_day": None, "day": None}
    bad = {**usage, "five_hour": {"used_percentage": 120, "resets_at": 1761843600}}
    assert client.put(f"{N}/system", json={**body, "usage": bad}).status_code == 422
    # today's share of the weekly quota passes through; out of range is refused
    day = {"budget": 14.29, "used": 2.5, "left": 11.79, "start_used": 20, "start_at": 1761830000}
    week = {"used_percentage": 22.5, "resets_at": 1762300000}
    full = {**usage, "seven_day": week, "day": {**day, "estimated": True}}
    assert client.put(f"{N}/system", json={**body, "usage": full}).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["usage"]["day"] == {
        **day,
        "estimated": True,
    }
    # an older node sends no flag: exact
    old = {**usage, "seven_day": week, "day": day}
    assert client.put(f"{N}/system", json={**body, "usage": old}).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["usage"]["day"] == {
        **day,
        "estimated": False,
    }
    bad = {**usage, "day": {**day, "left": -1}}
    assert client.put(f"{N}/system", json={**body, "usage": bad}).status_code == 422


def test_node_account_sent_with_the_system_stats(client):
    client.post(f"{N}/register", json={})
    body = {"cpu": 1.0, "mem": 2.0}
    assert client.put(f"{N}/system", json=body).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["account"] is None
    acct = {"active": "B", "a_resets": 1761843600}
    assert client.put(f"{N}/system", json={**body, "account": acct}).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["account"] == acct
    acct = {"active": "A"}
    assert client.put(f"{N}/system", json={**body, "account": acct}).status_code == 200
    assert client.get("/api/hosts").json()[0]["system"]["account"] == {**acct, "a_resets": None}
    for bad in ({"active": "C"}, {"active": "A", "a_resets": -1}, {}):
        assert client.put(f"{N}/system", json={**body, "account": bad}).status_code == 422


def test_render_keeps_openui_block():
    from app.render import render

    md = render('hi\n```openui\nroot = Card("T", [a])\na = Text("x < y")\n```')
    assert '<pre class="openui">root = Card("T", [a])' in md
    assert "x &lt; y" in md
    html = render('<b>x</b>\n<pre class="openui" onclick="a()">root = Text("y")</pre>')
    assert '<pre class="openui">root = Text("y")</pre>' in html
    assert "onclick" not in html
    assert "evil" not in render('<b>a</b><pre class="evil">a</pre><script>x</script>')
    assert render("```py\nx\n```") == "<pre>x</pre>"


def test_healthz_reports_db_down(app, anon):
    assert anon.get("/healthz").json() == {"ok": True}

    def broken():
        raise RuntimeError("db gone")

    app.state.Session = broken
    r = anon.get("/healthz")
    assert r.status_code == 503 and r.json() == {"ok": False}
