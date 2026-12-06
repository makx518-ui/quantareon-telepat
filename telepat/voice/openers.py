"""09.11 (owner): the live avatar opens the talk himself - a ready phrase, no model, said the moment he
appears. Approved set (docs/LIVE_AVATAR_PLAN.md, section 9): no words of gender, no astrology."""

from __future__ import annotations

import os

OWNER_OPENER = os.getenv("TELEPAT_AVATAR_OWNER_OPENER", "Привет, Влад. Я на месте — продолжаем тесты?")
# 06.12 (owner): three greetings from the greeting clip, in turn - first, second, third, again the first. No words of
# gender (a visitor may be a woman). Their voice (Ermil) is made in advance, so they sound the moment he appears.
OPENERS = [
    "Приветствую тебя, путник! Я Квантареон. Рад, что ты здесь, у моего огонька. Здесь можно говорить открыто. "
    "С чего начнём?",
    "Приветствую тебя, путник! Я Квантареон. Неважно, кто ты и с чем ты пришёл, — здесь можно говорить открыто. "
    "Спрашивай, что тебя волнует.",
    "Приветствую тебя, путник! Я Квантареон. Здесь можно говорить открыто — о самом личном и сокровенном. "
    "С чего начнём?",
]
# 05.12/06.12 (owner): short live words while the brain thinks - in turn; their voice is made in advance too
FILLERS = [w.strip() for w in os.getenv(
    "TELEPAT_FILLERS", "Так, секунду.|Сейчас, дай подумать.|Хм, сейчас скажу.|Секунду.|Дай соберусь с мыслью.").split("|")
    if w.strip()]
_turn = {"n": 0}                    # the greetings go in turn for everyone: 1, 2, 3, 1, ...
_last: dict[str, str] = {}          # the last opener per visitor - never the same twice in a row


PAID_PHRASES = (
    (
        "Рад нашей встрече. О чём тебе хочется поговорить? "
        "Можем начать с того, что для тебя сейчас важнее всего.",
        "Рад был пообщаться. Надеюсь, наш разговор был полезен. "
        "Заглядывай, если захочешь ещё в чём-то разобраться. До новых встреч!",
    ),
    (
        "Здравствуй. Расскажи, что привело тебя сюда. "
        "Можем вместе разобраться в том, что сейчас тебя волнует.",
        "Буду рад снова увидеться, если захочешь продолжить наш разговор. До скорого!",
    ),
)
ZAPIS_OPENER = os.getenv("TELEPAT_ZAPIS_OPENER", PAID_PHRASES[0][0])
_MINUTE_WORDS = {15: "пятнадцать минут", 30: "тридцать минут"}


def pick(*, owner: bool, user_id: str | None, minutes: int | None = None, name: str = "") -> str:
    if owner:
        return OWNER_OPENER
    text = OPENERS[_turn["n"] % len(OPENERS)]
    _turn["n"] += 1
    _last[user_id or ""] = text
    return text


# 09.11 (owner's test): the opener came 2 s after he appeared - he spoke first. The voice of the
# ready phrases is made once per server, in advance (while the greeting clip plays), and replayed.
THINK_PHRASE = os.getenv("TELEPAT_AVATAR_THINK_PHRASE", "Я рядом. Продолжай, когда захочешь.")
# 06.12 (owner: «первый - это естественный его голос… поставь 81 Гц»): on these solemn greetings Ermil sinks to
# 66-77 Hz and sounds rough; each greeting gets its own lift (measured) so it sits at his natural ~81 Hz, as the old
# «Привет, Влад…» did. Answers keep the usual -4.
GREETING_PITCH = dict(zip(OPENERS, (9, 6, 4)))
_voices: dict[str, list[bytes]] = {}
_preparing = False


def pitch_for(text: str) -> int | None:
    from .speech_text import to_spoken

    for greeting, pitch in GREETING_PITCH.items():
        if text in (greeting, to_spoken(greeting)):
            return pitch
    return None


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
            for text in [OWNER_OPENER, THINK_PHRASE, *OPENERS, *FILLERS]:
                phrase = to_spoken(text)
                if phrase in _voices:
                    continue
                try:
                    chunks = [c async for c in yandex_tts.stream_lpcm(
                        phrase, language="ru", sample_rate_hertz=sample_rate_hertz, client=client,
                        pitch_shift=pitch_for(text)) if c]
                except Exception:
                    continue
                if chunks:
                    _voices[phrase] = chunks
    finally:
        _preparing = False
