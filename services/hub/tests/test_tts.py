import base64
import io
import json
import urllib.error
import wave

import pytest

from app import tts
from app.core import now
from app.models import Host, Message
from app.tts import natural_text, pcm_to_wav
from tests.conftest import drain

PCM = b"\x01\x00\x02\x00" * 240  # 480 samples of 16-bit mono


class FakeGemini:
    """Stands in for urllib.request.urlopen: records requests, answers like generateContent."""

    def __init__(self, monkeypatch, status=200, data=None, mime="audio/L16;codec=pcm;rate=24000"):
        self.calls = []
        self.status = status
        self.data = PCM if data is None else data
        self.mime = mime
        monkeypatch.setattr(tts.urllib.request, "urlopen", self)

    def __call__(self, req, timeout=None):
        self.calls.append(
            {
                "url": req.full_url,
                "headers": {k.lower(): v for k, v in req.header_items()},
                "body": json.loads(req.data),
            }
        )
        if self.status != 200:
            body = io.BytesIO(json.dumps({"error": {"message": "quota exceeded"}}).encode())
            raise urllib.error.HTTPError(req.full_url, self.status, "err", {}, body)
        part = {"inlineData": {"mimeType": self.mime, "data": base64.b64encode(self.data).decode()}}
        payload = {"candidates": [{"content": {"parts": [part]}}]}
        return io.BytesIO(json.dumps(payload).encode())


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / "hub.env"
    path.write_text("GEMINI_API_KEY=fake-key-123\n")
    monkeypatch.setenv("HUB_ENV_FILE", str(path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_TTS_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_API_BASE", raising=False)
    return path


def add_message(app, html="<b>Done</b> 🚀 deployed", direction="out", host="mac") -> int:
    with app.state.Session() as s:
        h = s.query(Host).filter_by(name=host).first()
        if not h:
            h = Host(name=host, created_at=now(), agents={}, activity={}, commands=[], prefs={})
            s.add(h)
            s.flush()
        m = Message(host_id=h.id, direction=direction, kind="text", html=html, created_at=now())
        s.add(m)
        s.commit()
        return m.id


def wav_info(data: bytes) -> tuple[int, int, int, int]:
    with wave.open(io.BytesIO(data)) as w:
        return w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()


def test_natural_text_skips_emoji_code_links_and_quotes():
    html = (
        "📬 <b>Mail</b>\n• VAT Q3 <code>€22,543</code> due 31 Oct ✅\n"
        '• see <a href="https://x.test/a">the invoice</a> https://raw.example/u\n'
        "<pre>ls -la</pre><blockquote>you said</blockquote>Thanks &amp; bye 👋"
    )
    assert natural_text(html) == "Mail. VAT Q3 due 31 Oct. see the invoice. Thanks & bye."
    assert natural_text('<a href="https://a.b">https://a.b</a>') == ""
    assert natural_text("🚀✅") == ""
    assert len(natural_text("word " * 2000)) <= tts.MAX_CHARS


def test_pcm_to_wav_is_24k_mono_16bit():
    assert wav_info(pcm_to_wav(PCM)) == (1, 2, 24000, 480)


def test_speech_calls_gemini_and_caches_per_message_and_voice(app, client, env_file, monkeypatch):
    gem = FakeGemini(monkeypatch)
    mid = add_message(app)
    r = client.post(f"/api/messages/{mid}/speech")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert wav_info(r.content) == (1, 2, 24000, 480)
    call = gem.calls[0]
    assert call["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        "gemini-2.5-pro-preview-tts:generateContent"
    )
    assert call["headers"]["x-goog-api-key"] == "fake-key-123"
    assert "key=" not in call["url"]
    assert call["body"] == {
        "contents": [{"parts": [{"text": "Done deployed."}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": "Kore"}}},
        },
    }
    # second play: from the disk cache
    assert client.post(f"/api/messages/{mid}/speech").content == r.content
    assert len(gem.calls) == 1
    # another voice is another file and another call
    assert client.put("/api/settings/tts", json={"voice": "Puck"}).status_code == 200
    client.post(f"/api/messages/{mid}/speech")
    assert len(gem.calls) == 2
    assert gem.calls[1]["body"]["generationConfig"]["speechConfig"]["voiceConfig"] == {
        "prebuiltVoiceConfig": {"voiceName": "Puck"}
    }
    assert len(list((env_file.parent / "tts").glob(f"{mid}-*.wav"))) == 2


def test_speech_model_and_base_from_env(app, client, env_file, monkeypatch):
    monkeypatch.setenv("GEMINI_TTS_MODEL", "gemini-x-tts")
    monkeypatch.setenv("GEMINI_API_BASE", "http://127.0.0.1:9/")
    gem = FakeGemini(monkeypatch, data=pcm_to_wav(PCM, 16000), mime="audio/wav")
    r = client.post(f"/api/messages/{add_message(app)}/speech")
    assert gem.calls[0]["url"] == "http://127.0.0.1:9/v1beta/models/gemini-x-tts:generateContent"
    assert wav_info(r.content)[2] == 16000  # already WAV: kept as is


def test_speech_without_key_or_text_or_gemini(app, client, env_file, monkeypatch):
    gem = FakeGemini(monkeypatch, status=429)
    mid = add_message(app)
    r = client.post(f"/api/messages/{mid}/speech")
    assert r.status_code == 502 and "quota exceeded" in r.json()["detail"]
    assert "fake-key" not in r.text
    assert client.post(f"/api/messages/{add_message(app, '🚀')}/speech").status_code == 422
    env_file.write_text("OTHER=1\n")
    assert client.post(f"/api/messages/{mid}/speech").status_code == 409
    assert client.post("/api/messages/9999/speech").status_code == 404
    assert len(gem.calls) == 1


def test_speech_needs_a_session(app, client, anon, env_file, monkeypatch):
    FakeGemini(monkeypatch)
    mid = add_message(app)
    assert anon.post(f"/api/messages/{mid}/speech").status_code == 401
    assert anon.get("/api/settings/tts").status_code == 401


def test_tts_settings_default_voice_list_and_publish(app, client, env_file):
    out = client.get("/api/settings/tts").json()
    assert out["voice"] == "Kore" and out["configured"] is True
    assert out["model"] == "gemini-2.5-pro-preview-tts"
    names = [v["name"] for v in out["voices"]]
    assert {"Kore", "Puck", "Charon", "Aoede"} <= set(names) and len(names) == 30
    assert "fake-key" not in json.dumps(out)
    q = app.state.broker.subscribe()
    assert client.put("/api/settings/tts", json={"voice": "Aoede"}).json()["voice"] == "Aoede"
    assert [e for e, d in drain(q) if e == "tts" and d["voice"] == "Aoede"]
    assert client.get("/api/settings/tts").json()["voice"] == "Aoede"
    assert client.put("/api/settings/tts", json={"voice": "Nobody"}).status_code == 422
    env_file.write_text("")
    assert client.get("/api/settings/tts").json()["configured"] is False


def test_node_speak_attaches_audio_to_its_message(app, client, env_file, monkeypatch):
    gem = FakeGemini(monkeypatch)
    mid = add_message(app, host="mac")
    q = app.state.broker.subscribe()
    r = client.post(f"/api/nodes/mac/messages/{mid}/speak")
    assert r.status_code == 200
    url = r.json()["audio_url"]
    assert url.startswith("/media/") and url.endswith(".wav")
    assert wav_info(client.get(url).content)[2] == 24000
    assert [e for e, d in drain(q) if e == "message" and d["audio_url"] == url]
    assert len(gem.calls) == 1
    # another node's message: refused
    assert client.post(f"/api/nodes/other/messages/{mid}/speak").status_code == 404
    env_file.write_text("")
    assert client.post(f"/api/nodes/mac/messages/{mid}/speak").status_code == 409
