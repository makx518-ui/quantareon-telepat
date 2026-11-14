"""09.11 (owner): the live avatar opens the talk himself - a ready phrase, no model, said the moment he
appears. Approved set (docs/LIVE_AVATAR_PLAN.md, section 9): no words of gender, no astrology."""

from __future__ import annotations

import os
import random

OWNER_OPENER = os.getenv("TELEPAT_AVATAR_OWNER_OPENER", "Привет, Влад. Я на месте — продолжаем тесты?")
OPENERS = [
    "Рад тебя видеть. Что привело тебя сегодня?",
    "Здравствуй. Расскажи, что тебя сейчас волнует.",
    "Привет. Что у тебя сегодня на душе?",
    "Здравствуй. Устраивайся поудобнее — о чём хочешь поговорить?",
    "Привет. Что для тебя сейчас важнее всего?",
]
_last: dict[str, str] = {}          # the last opener per visitor - never the same twice in a row


# 14.11 (owner): a paid consultation opens with its time - «рад нашей встрече, у нас с тобой N минут»
ZAPIS_OPENER = os.getenv("TELEPAT_ZAPIS_OPENER", "Рад нашей встрече{name}. У нас с тобой {minutes}. Расскажи, что тебя "
                         "сегодня привело, — давай углубимся и разберём то, что тебе сейчас важно.")
_MINUTE_WORDS = {15: "пятнадцать минут", 30: "тридцать минут"}


def pick(*, owner: bool, user_id: str | None, minutes: int | None = None, name: str = "") -> str:
    if minutes:
        return ZAPIS_OPENER.format(minutes=_MINUTE_WORDS.get(minutes, f"{minutes} минут"),
                                   name=(", " + name) if name else "")
    if owner:
        return OWNER_OPENER
    key = user_id or ""
    choices = [o for o in OPENERS if o != _last.get(key)] or OPENERS
    text = random.choice(choices)
    _last[key] = text
    return text


# 09.11 (owner's test): the opener came 2 s after he appeared - he spoke first. The voice of the
# ready phrases is made once per server, in advance (while the greeting clip plays), and replayed.
THINK_PHRASE = os.getenv("TELEPAT_AVATAR_THINK_PHRASE", "Я рядом. Продолжай, когда захочешь.")
_voices: dict[str, list[bytes]] = {}
_preparing = False


def voice_of(text: str) -> list[bytes] | None:
    from .speech_text import to_spoken

    return _voices.get(to_spoken(text)) or _voices.get(text)


async def prepare_voices(sample_rate_hertz: int = 24000) -> None:
    """Make the voice of every ready phrase once (Yandex, ~0.4 s each, kopecks); errors are ignored."""
    global _preparing
    if _preparing:
        return
    _preparing = True
    try:
        import httpx

        from .speech_text import to_spoken
        from .yandex_tts import yandex_tts

        if not yandex_tts.configured:
            return
        async with httpx.AsyncClient(timeout=30.0) as client:
            for text in [OWNER_OPENER, THINK_PHRASE, *OPENERS]:
                phrase = to_spoken(text)
                if phrase in _voices:
                    continue
                try:
                    chunks = [c async for c in yandex_tts.stream_lpcm(
                        phrase, language="ru", sample_rate_hertz=sample_rate_hertz, client=client) if c]
                except Exception:
                    continue
                if chunks:
                    _voices[phrase] = chunks
    finally:
        _preparing = False
