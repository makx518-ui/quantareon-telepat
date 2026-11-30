import asyncio
from time import monotonic

from telepat.voice import whisper_check


def test_believable_rejects_credits_and_long_tails():
    assert whisper_check.believable("Что ещё можешь добавить?", "Что еще может с отказом?")
    assert not whisper_check.believable("Субтитры создавал DimaTorzok", "нет")
    assert not whisper_check.believable("", "нет")
    assert not whisper_check.believable("раз " * 40, "да нет")


def test_wav_header():
    w = whisper_check.wav16k(b"\x00\x00" * 16000)
    assert w[:4] == b"RIFF" and w[8:12] == b"WAVE" and len(w) == 44 + 32000


class _S:
    """Just the bits of VoiceSession that _hear_again uses."""
    def __init__(self, owner=True):
        from telepat.voice.session import VoiceSession
        self._hear_again = VoiceSession._hear_again.__get__(self)
        self.owner, self.language, self._last_said = owner, "ru", "Рассказать весь день?"
        self._audio_playback_active, self._playback_until, self._answer_ended_at = False, 0.0, 0.0
        self.sent, self.traced = [], []

    def _trace(self, *a):
        self.traced.append(a)

    async def _send_quiet(self, m):
        self.sent.append(m)


def test_unsure_thought_is_heard_again(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    async def fake(pcm, language="ru", hint="", client=None):
        return "Что ещё можешь добавить?"
    monkeypatch.setattr(whisper_check, "recheck", fake)
    s = _S()
    out = asyncio.run(s._hear_again("Что еще может с отказом?", "ru", b"\x00\x00" * 32000, 0.60))
    assert out == "Что ещё можешь добавить?"
    assert s.sent and "Переслушал целиком" in s.sent[0]["text"]


def test_sure_thought_goes_on_without_whisper(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    async def boom(*a, **k):
        raise AssertionError("must not be called")
    monkeypatch.setattr(whisper_check, "recheck", boom)
    assert asyncio.run(_S()._hear_again("Да, брат, продолжаем.", "ru", b"\x00\x00" * 32000, 0.92)) == "Да, брат, продолжаем."


def test_not_rechecked_while_avatar_spoke(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    async def boom(*a, **k):
        raise AssertionError("must not be called")
    monkeypatch.setattr(whisper_check, "recheck", boom)
    s = _S(); s._answer_ended_at = monotonic()
    assert asyncio.run(s._hear_again("Нет.", "ru", b"\x00\x00" * 64000, 0.68)) == "Нет."


def test_made_up_whisper_keeps_heard_text(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    async def fake(*a, **k):
        return "Продолжение следует..."
    monkeypatch.setattr(whisper_check, "recheck", fake)
    assert asyncio.run(_S()._hear_again("Нет.", "ru", b"\x00\x00" * 32000, 0.68)) == "Нет."


def test_other_letters_are_not_taken():
    assert not whisper_check.believable("Придолжаем.", "Продолжаем.")


def test_short_word_not_sent(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "x")
    assert asyncio.run(whisper_check.recheck(b"\x00\x00" * 8000)) == ""     # half a second
