"""Read a message aloud with Gemini TTS.

The hub builds natural text from the message HTML (no emoji, code, links or tags), asks Gemini
for speech (base64 16-bit PCM, 24 kHz mono), wraps it as WAV and caches it on disk per
message, voice and text. GEMINI_API_KEY comes from the hub's .env (see app.vault).
"""

import asyncio
import base64
import hashlib
import html
import io
import json
import os
import re
import urllib.error
import urllib.request
import wave
from pathlib import Path

from sqlalchemy.orm import Session

from .models import Setting
from .vault import secret

DEFAULT_MODEL = "gemini-2.5-pro-preview-tts"
API_BASE = "https://generativelanguage.googleapis.com"
DEFAULT_VOICE = "Kore"
MAX_CHARS = 3000
# Gemini's prebuilt voices and their style
VOICES = {
    "Kore": "Firm",
    "Puck": "Upbeat",
    "Charon": "Informative",
    "Aoede": "Breezy",
    "Zephyr": "Bright",
    "Fenrir": "Excitable",
    "Leda": "Youthful",
    "Orus": "Firm",
    "Callirrhoe": "Easy-going",
    "Autonoe": "Bright",
    "Enceladus": "Breathy",
    "Iapetus": "Clear",
    "Umbriel": "Easy-going",
    "Algieba": "Smooth",
    "Despina": "Smooth",
    "Erinome": "Clear",
    "Algenib": "Gravelly",
    "Rasalgethi": "Informative",
    "Laomedeia": "Upbeat",
    "Achernar": "Soft",
    "Alnilam": "Firm",
    "Schedar": "Even",
    "Gacrux": "Mature",
    "Pulcherrima": "Forward",
    "Achird": "Friendly",
    "Zubenelgenubi": "Casual",
    "Vindemiatrix": "Gentle",
    "Sadachbia": "Lively",
    "Sadaltager": "Knowledgeable",
    "Sulafat": "Warm",
}
EMOJI = re.compile("[\U0001f000-\U0001faff\U0001fc00-\U0001ffff←-⇿⌀-⏿①-⓿" "■-➿⤀-⥿⬀-⯿︎️‍⃣]")
URL = re.compile(r"\b(?:https?://|www\.)\S+", re.I)


def get_voice(s: Session) -> str:
    """The hub-wide voice (Settings > Agent-hub > Voice)."""
    row = s.get(Setting, "tts")
    voice = (row.value if row else {}).get("voice")
    return voice if voice in VOICES else DEFAULT_VOICE


class TTSError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def natural_text(html_text: str, limit: int = MAX_CHARS) -> str:
    """Speakable text: drops quotes, code, link targets, bare URLs, emoji and markup."""
    t = re.sub(r"<br\s*/?>", "\n", html_text, flags=re.I)
    t = re.sub(r"<(blockquote|pre|code)\b[^>]*>.*?</\1>", " ", t, flags=re.S | re.I)

    def link(m: re.Match) -> str:
        label = html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        return "" if URL.fullmatch(label) or not label else label

    t = re.sub(r"<a\b[^>]*>(.*?)</a>", link, t, flags=re.S | re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    t = URL.sub("", t)
    t = EMOJI.sub("", t)
    lines = []
    for line in t.replace("•", "\n").splitlines():
        line = re.sub(r"\s+", " ", line).strip(" -*_|·")
        if not line:
            continue
        # a line break is a pause: end it like a sentence
        lines.append(line if line[-1] in ".!?:;," else line + ".")
    return " ".join(lines)[:limit].strip()


def pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def synthesize(text: str, voice: str, key: str, model: str, base: str = API_BASE) -> bytes:
    """One Gemini generateContent call; returns WAV bytes."""
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    req = urllib.request.Request(
        f"{base.rstrip('/')}/v1beta/models/{model}:generateContent",
        data=json.dumps(body).encode(),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            reason = json.load(e).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            reason = ""
        raise TTSError(502, f"Gemini TTS {e.code}: {reason[:200]}".strip()) from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise TTSError(502, f"Gemini TTS unreachable: {type(e).__name__}") from None
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or {}
            if inline.get("data"):
                raw = base64.b64decode(inline["data"])
                if raw[:4] == b"RIFF":
                    return raw
                rate = re.search(r"rate=(\d+)", inline.get("mimeType", ""))
                return pcm_to_wav(raw, int(rate.group(1)) if rate else 24000)
    raise TTSError(502, "Gemini TTS returned no audio")


class Speech:
    """Disk cache in front of Gemini, one call per (message, voice, text) at a time."""

    def __init__(self, data_dir: Path):
        self.dir = data_dir / "tts"
        self.locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def configured() -> bool:
        return bool(secret("GEMINI_API_KEY"))

    @staticmethod
    def model() -> str:
        return os.getenv("GEMINI_TTS_MODEL") or DEFAULT_MODEL

    async def audio(self, mid: int, html_text: str, voice: str) -> Path:
        text = natural_text(html_text)
        if not text:
            raise TTSError(422, "nothing to read aloud")
        key = secret("GEMINI_API_KEY")
        if not key:
            raise TTSError(409, "GEMINI_API_KEY is not set (task secrets:sync)")
        digest = hashlib.sha256(f"{voice}\n{text}".encode()).hexdigest()[:12]
        path = self.dir / f"{mid}-{voice}-{digest}.wav"
        lock = self.locks.setdefault(path.name, asyncio.Lock())
        async with lock:
            if not path.is_file():
                base = os.getenv("GEMINI_API_BASE") or API_BASE
                wav = await asyncio.to_thread(synthesize, text, voice, key, self.model(), base)
                self.dir.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(wav)
                tmp.replace(path)
        self.locks.pop(path.name, None)
        return path
