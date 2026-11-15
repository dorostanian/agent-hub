from app.main import install_script


def test_install_script_is_open_and_has_the_hub_url(anon):
    r = anon.get("/install.sh")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert r.headers["cache-control"] == "no-store"
    assert 'HUB_URL="${HUB_URL:-http://127.0.0.1:8790}"' in r.text
    assert "__HUB_URL__" not in r.text
    assert r.text.startswith("#!/usr/bin/env bash")


def test_install_script_uses_https_behind_tailscale_serve(anon):
    r = anon.get("/install.sh", headers={"x-forwarded-proto": "https"})
    assert 'HUB_URL="${HUB_URL:-https://127.0.0.1:8790}"' in r.text


def test_install_script_refuses_an_odd_host():
    # nothing from the Host header lands in the script unless it is host[:port]
    for host in ('evil"$(id)', "a b", "x`y`", "h:99999999", ""):
        text = install_script("http", host, False)
        assert 'HUB_URL="${HUB_URL:-__HUB_URL__}"' in text


def test_install_script_holds_no_secrets(anon):
    text = anon.get("/install.sh").text.lower()
    for word in ("bearer", "password", "api_key", "claude", "—"):
        assert word not in text


def test_install_script_adds_the_compact_timer_on_linux(anon):
    # launchd jobs are macOS only: Linux gets the assistant compact timer as a systemd unit
    text = anon.get("/install.sh").text
    linux = text.split('local unit_dir="$HOME/.config/systemd/user"')[1]
    assert 'bash "$DIR/assistant/install.sh" compact' in linux
    mac = text.split('local unit_dir="$HOME/.config/systemd/user"')[0]
    assert "assistant/install.sh\" compact" not in mac
