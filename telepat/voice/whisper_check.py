"""30.11 (owner, phone test: «Что ещё может с отказом?» 0,60 - «с Квантариком разговариваю нормально»):
the bot hears a whole voice message with Groq Whisper and gets it right; the avatar hears pieces on the fly
(Deepgram) and on a phone a short or quiet piece comes out wrong. When a piece of his thought was heard
unsurely, the whole thought (its voice is kept) is heard once more by Whisper, the way the bot does, and the
answer goes to Whisper's words. A surely heard thought goes on at once, as before."""
from __future__ import annotations

import difflib
import io
import os
import re
import wave

import httpx

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MODEL = os.getenv("TELEPAT_RECHECK_MODEL", "whisper-large-v3-turbo")
# below this the recognizer was unsure of a piece (on the phone test: 0,60 / 0,68 / 0,70 wrong; 0,92+ right)
UNSURE = float(os.getenv("TELEPAT_RECHECK_BELOW", "0.80"))
# 30.11 (owner's phone test): «Продолжаем.» (0,86, under a second) came back from Whisper as «Придолжаем.» - a lone
# short word is not heard again, and Whisper's words are taken only when they are other words, not other letters
MIN_SECONDS = float(os.getenv("TELEPAT_RECHECK_MIN_SECONDS", "1.0"))
SAME = 0.75
TIMEOUT = float(os.getenv("TELEPAT_RECHECK_TIMEOUT", "3.0"))

# Whisper makes up film credits on silence and noise - such an answer is never taken
_CREDITS = ("субтитр", "subtitles by", "subs by", "amara.org", "transcription by", "продолжение следует",
            "спасибо за просмотр", "подписывайтесь", "ставьте лайки", "thanks for watching")


def enabled() -> bool:
    return bool(os.getenv("GROQ_API_KEY")) and os.getenv("TELEPAT_RECHECK", "1") != "0"


def wav16k(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return buf.getvalue()


def believable(text: str, before: str) -> bool:
    """Whisper's words are taken only if they look like speech: not a made-up credit, not far longer than
    what was heard on the fly (a made-up tail), not empty."""
    t = (text or "").strip()
    if len(t.strip(" .,!?…-—\"'«»")) < 2:
        return False
    low = t.lower()
    if any(c in low for c in _CREDITS):
        return False
    words, had = len(t.split()), max(1, len((before or "").split()))
    if words > had * 3 + 6:
        return False
    norm = lambda x: re.sub(r"[^\w ]", "", x.lower().replace("ё", "е")).strip()
    return difflib.SequenceMatcher(None, norm(t), norm(before or "")).ratio() < SAME   # same words - keep what was heard


async def recheck(pcm: bytes, language: str = "ru", hint: str = "", client: httpx.AsyncClient | None = None) -> str:
    """Whisper's words for this voice, or "" (no key, too short, timeout, error, made-up text)."""
    if not enabled() or len(pcm) < 16000 * 2 * MIN_SECONDS:   # a lone short word - Whisper hears it no better
        return ""
    data = {"model": MODEL, "response_format": "json", "temperature": "0"}
    if language:
        data["language"] = language[:2]
    if hint:
        data["prompt"] = hint[-400:]                         # what was being talked about - names and words
    files = {"file": ("voice.wav", wav16k(pcm), "audio/wav")}
    headers = {"Authorization": "Bearer " + os.environ["GROQ_API_KEY"].strip()}
    own = client is None
    c = client or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        r = await c.post(GROQ_STT_URL, headers=headers, files=files, data=data, timeout=TIMEOUT)
        r.raise_for_status()
        return str(r.json().get("text") or "").strip()
    except Exception:
        return ""
    finally:
        if own:
            await c.aclose()
