"""05.12 (owner): «аватар никогда не молчит» — the rules of AVATAR_NEVER_SILENT.md, each on the real spoken-answer code.

The brain (llm_router.stream) and the voice (VoiceSession._voice_of) are fakes driven by the test; everything between
them - the turn, the queue, the phrases, the voice playback, the watchdog - is the avatar's own code. Times are short
(1 s instead of 15 s and 7 s), the logic is the same.
"""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from telepat.core.orchestrator import orchestrator
from telepat.llm import router as R
from telepat.voice import session as S
from telepat.voice.session import VoiceSession

PHRASES = [  # the owner's log 05.12 11:36 - a real long answer, sentence by sentence
    "Сегодняшний день у тебя выстроен вокруг вопроса «зачем».",
    "Ты пришёл с ощущением, что накопил много опыта, ресурсов и знаний, и теперь важно понять, кому это нужно.",
    "Это не про деньги в прямом смысле, а про твоё внутреннее право на то, что ты создал.",
    "Днём может возникнуть сомнение, стоит ли вообще этим делиться.",   # 05.12: its own hours are cut now
    "Это не ошибка, а естественная защита, и её не нужно ломать силой.",
    "Ближе к вечеру внутри станет яснее, и ты поймёшь, что отдача не обесценивает тебя.",
    "Вечер будет насыщенным, особенно в общении, там будет и тепло, и риск резкости.",
    "Если почувствуешь, что хочешь сказать что-то лишнее или обидное, лучше сделать паузу.",
    "Твоё слово сегодня имеет вес, и лучше потратить его на то, что действительно важно.",
]


class WS:
    def __init__(self) -> None:
        self.msgs: list[dict] = []
        self.audio = 0
        self.t0 = time.monotonic()

    async def send_json(self, m: dict) -> None:
        self.msgs.append({**m, "_t": time.monotonic() - self.t0})
        await asyncio.sleep(0.005)                     # a real websocket yields to the loop

    async def send_bytes(self, b: bytes) -> None:
        self.audio += len(b)
        await asyncio.sleep(0)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        pass

    def of(self, kind: str) -> list[dict]:
        return [m for m in self.msgs if m.get("type") == kind]

    def tools(self) -> list[str]:
        return [m["text"] for m in self.of("tool")]


@pytest.fixture
def fast(monkeypatch):
    for k, v in {"TELEPAT_VOICE_FAIL_SECONDS": "1.0", "TELEPAT_VOICE_SECOND_TRY_SECONDS": "0.5",
                 "TELEPAT_VOICE_TROUBLE_SECONDS": "2.0", "TELEPAT_VOICE_TRIES_AT_ONCE": "10",
                 "TELEPAT_ANSWER_WATCH_SECONDS": "1.0", "TELEPAT_SPOKEN_SLOT_WAIT": "0.5",
                 "TELEPAT_CONVERSATION_PROVIDER": "mock",
                 "TELEPAT_VOICE_SHORT_SPOKEN_CHARS": "1800"}.items():   # these tests are about the voice, not length
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(S.yandex_tts, "api_key", "x", raising=False)


def make(monkeypatch, brain, voice):
    """brain(call_no, context) -> list of (delay, piece) or 'hang'; voice(phrase) -> seconds | 'hang' | 'error' | 'break'."""
    ws = WS()
    s = VoiceSession(ws, user_id="u", session_id=f"never-silent-{id(ws)}", language="ru", audio_mode="pcm", owner=True)
    s.turn_judges = False
    calls = {"n": 0}
    calls_of: dict[str, int] = {}

    async def decide(text, **kw):
        s._brain.last_brain = "qwen"
        return SimpleNamespace(brain="qwen", reason="")
    s._brain.decide = decide

    async def stream(context, meta):
        calls["n"] += 1
        plan = brain(calls["n"], context)
        if plan == "hang":
            await asyncio.sleep(3600)
        for delay, piece in plan:
            await asyncio.sleep(delay)
            yield piece
        meta["provider"] = "fake"
    monkeypatch.setattr(R.llm_router, "stream", stream)

    async def voice_of(phrase, language, out, turn_id, client=None):
        calls_of.setdefault(phrase, 0)
        calls_of[phrase] += 1
        what = voice(phrase) if not callable(getattr(voice, "attempt", None)) else voice.attempt(phrase, calls_of[phrase])
        if what == "hang":
            await asyncio.sleep(3600)
        if what == "error":
            raise RuntimeError("yandex 500")
        if what == "break":
            await out.put(b"\0\0" * 2400)
            raise RuntimeError("connection reset")
        await asyncio.sleep(what)
        for _ in range(2):
            await out.put(b"\0\0" * 2400)              # 0.05 s of voice each
    s._voice_of = voice_of
    calls["voice"] = calls_of
    return s, ws, calls


def long_answer(n, context):
    return [(0.02, p + " ") for p in PHRASES]


async def answer(s, text="вопрос", turn_id=1, watch=False, timeout=10.0):
    s._active_turn_id = turn_id
    s._response_task = asyncio.create_task(s._respond_streaming(text, turn_language="ru", turn_id=turn_id,
                                                                heard_at=time.monotonic()))
    if watch:
        s._start_watchdog(text, "ru", turn_id, False, None)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        task = s._response_task
        if task.done() and (s._watchdog is None or s._watchdog.done()):
            break
        await asyncio.sleep(0.05)


def said(ws):
    return [m["text"] for m in ws.of("say")]


# ── rule 6: the voice
def test_long_answer_with_a_working_voice_has_no_text_at_all(fast, monkeypatch):
    s, ws, _ = make(monkeypatch, long_answer, lambda p: 0.3)
    asyncio.run(answer(s))
    assert said(ws) == PHRASES
    assert not ws.of("subtitle") and not any("Голос" in t for t in ws.tools())


def test_long_answer_whose_voice_comes_late_but_in_order_stays_voice(fast, monkeypatch):
    # Yandex gives the late phrases later (0.1 ... 0.9 s): each comes before the 1 s limit - no text
    s, ws, _ = make(monkeypatch, long_answer, lambda p: 0.1 * (PHRASES.index(p) + 1))
    asyncio.run(answer(s))
    assert said(ws) == PHRASES and not ws.of("subtitle")


class Tries:
    """A fake Yandex that answers by the try: plan(phrase, n) -> seconds | 'hang' | 'error'."""
    def __init__(self, plan):
        self.attempt = plan

    def __call__(self, phrase):
        return self.attempt(phrase, 1)


def test_a_late_phrase_is_asked_again_in_parallel_and_the_first_sound_plays(fast, monkeypatch):
    # 05.12 (owner: «убрать окно вообще; никогда не замолкал»): the first try hangs - the second, asked on a new
    # connection, plays; no text on the screen, the answer goes on by voice
    s, ws, calls = make(monkeypatch, long_answer, Tries(lambda p, n: "hang" if p == PHRASES[2] and n == 1 else 0.1))
    t0 = time.monotonic()
    asyncio.run(answer(s))
    assert said(ws) == PHRASES and not ws.of("subtitle") and not ws.of("voice_trouble")
    assert calls["voice"][PHRASES[2]] == 2
    assert any("прошу её ещё раз (попытка 2)" in t for t in ws.tools())
    assert any("Голос пришёл с попытки 2" in t for t in ws.tools())
    assert time.monotonic() - t0 < 6


def test_a_yandex_error_is_asked_again(fast, monkeypatch):
    s, ws, calls = make(monkeypatch, long_answer, Tries(lambda p, n: "error" if p == PHRASES[1] and n == 1 else 0.1))
    asyncio.run(answer(s))
    assert said(ws) == PHRASES and not ws.of("subtitle")
    assert any("Яндекс ответил ошибкой" in t for t in ws.tools())


def test_a_phrase_is_never_dropped_it_is_asked_until_its_voice_comes(fast, monkeypatch):
    # 05.12 (owner: «что, если 2 пропуска и уже ошибка? я сказал — больше минуты, и ша»)
    s, ws, calls = make(monkeypatch, long_answer, Tries(lambda p, n: "hang" if p == PHRASES[2] and n <= 3 else 0.1))
    asyncio.run(answer(s))
    assert said(ws) == PHRASES and not ws.of("subtitle")            # nothing skipped
    assert calls["voice"][PHRASES[2]] == 4
    assert not ws.of("voice_trouble")                                 # less than a minute - no line


def test_more_than_a_minute_without_voice_one_line_then_it_goes_and_the_answer_goes_on(fast, monkeypatch):
    # TELEPAT_VOICE_TROUBLE_SECONDS is 2 s here (a minute in the talk); tries every 0.5 s - the 7th comes at 3 s
    s, ws, calls = make(monkeypatch, long_answer, Tries(lambda p, n: "hang" if p == PHRASES[0] and n <= 6 else 0.1))
    asyncio.run(answer(s, timeout=20))
    assert [m["on"] for m in ws.of("voice_trouble")] == [True, False]
    assert said(ws) == PHRASES and not ws.of("subtitle")


def test_yandex_down_no_text_ever_the_line_shows_and_he_keeps_asking(fast, monkeypatch):
    s, ws, calls = make(monkeypatch, long_answer, lambda p: "hang")
    asyncio.run(answer(s, timeout=4))
    assert [m["on"] for m in ws.of("voice_trouble")] == [True]
    assert not ws.of("subtitle") and said(ws) == []
    assert calls["voice"][PHRASES[0]] >= 6                            # still asking


def test_the_voice_breaking_in_a_phrase_does_not_stop_the_answer(fast, monkeypatch):
    s, ws, _ = make(monkeypatch, long_answer, lambda p: "break" if p == PHRASES[3] else 0.1)
    asyncio.run(answer(s))
    assert said(ws) == PHRASES and not ws.of("subtitle")
    assert any("оборвался посреди фразы" in t for t in ws.tools())


# ── rules 4 and 5: no silence after an interruption, the watchdog
def test_new_question_after_an_interruption_is_answered_at_once(fast, monkeypatch):
    def brain(n, context):
        if n == 1:
            return [(0.05, "Длинный ответ. "), (0.05, "Ещё фраза. "), (3.0, "Поздняя фраза.")]
        return [(0.05, "Ответ на новый вопрос.")]
    s, ws, _ = make(monkeypatch, brain, lambda p: 0.1)

    async def run():
        s._active_turn_id = 1
        s._response_task = asyncio.create_task(s._respond_streaming("первый", turn_language="ru", turn_id=1,
                                                                    heard_at=time.monotonic()))
        while not ws.of("audio_start"):
            await asyncio.sleep(0.02)
        await s._interrupt("тест")
        t = time.monotonic()
        await answer(s, "второй", turn_id=2)
        return t
    asyncio.run(run())
    second = [m for m in ws.of("audio_start") if m.get("turn_id") == 2]
    assert second and second[0]["_t"] - [m for m in ws.of("barge_in")][0]["_t"] < 1.0


def test_previous_answer_holding_the_queue_does_not_keep_the_new_one_silent(fast, monkeypatch):
    s, ws, _ = make(monkeypatch, lambda n, c: [(0.05, "Ответ.")], lambda p: 0.1)

    async def run():
        session = orchestrator._session_locks
        lock = asyncio.Lock()
        await lock.acquire()                                          # a previous answer never let it go
        session[s.session_id] = lock
        await answer(s)
    asyncio.run(run())
    assert said(ws) == ["Ответ."]
    assert any("Очередь: прошлый ответ не отпустил" in t for t in ws.tools())


def test_watchdog_restarts_a_silent_answer_through_another_brain(fast, monkeypatch):
    s, ws, calls = make(monkeypatch, lambda n, c: "hang" if n == 1 else [(0.05, "Ответил после перезапуска.")],
                        lambda p: 0.1)
    asyncio.run(answer(s, watch=True))
    assert said(ws) == ["Ответил после перезапуска."]
    assert any("Сторож: ответа нет" in t and "Сонет" in t for t in ws.tools())
    assert calls["n"] == 2


def test_watchdog_twice_silent_the_avatar_says_it_is_here_and_tries_again(fast, monkeypatch):
    s, ws, calls = make(monkeypatch, lambda n, c: "hang" if n <= 2 else [(0.05, "Ответ с третьей попытки.")],
                        lambda p: 0.1)
    asyncio.run(answer(s, watch=True, timeout=12))
    assert said(ws)[0] == S.WATCH_PHRASE and said(ws)[-1] == "Ответ с третьей попытки."


def test_watchdog_does_not_touch_an_answer_whose_text_waits_for_its_voice(fast, monkeypatch):
    monkeypatch.setenv("TELEPAT_VOICE_FAIL_SECONDS", "5")
    s, ws, calls = make(monkeypatch, lambda n, c: [(0.05, "Ответ с медленным голосом.")], lambda p: 2.0)
    asyncio.run(answer(s, watch=True))
    assert said(ws) == ["Ответ с медленным голосом."] and calls["n"] == 1
    assert not any("Сторож" in t for t in ws.tools()) and not ws.of("subtitle")


def test_the_board_hears_each_step_of_the_brain_race(fast, monkeypatch):
    from telepat.llm import router

    seen = []
    meta = {"on_event": seen.append}
    router._tell(meta, "Мозг: Квин молчит 2.0 с — спрашиваю второй Квин")
    assert seen == ["Мозг: Квин молчит 2.0 с — спрашиваю второй Квин"]


# ── «ты здесь? продолжим?»
def _quiet_session(monkeypatch):
    monkeypatch.setenv("TELEPAT_IDLE_FIRST_SECONDS", "0.6")
    monkeypatch.setenv("TELEPAT_IDLE_SECOND_SECONDS", "0.8")
    s = VoiceSession(WS(), user_id="u", session_id="quiet", language="ru", audio_mode="pcm", owner=True)
    asked = []

    async def respond(transcript, **kw):
        asked.append((round(time.monotonic() - t0, 1), kw.get("fixed")))
    monkeypatch.setattr(s, "_respond_streaming", respond)
    t0 = time.monotonic()
    s._playback_until = time.monotonic()                              # the avatar has just finished speaking
    return s, asked


def test_quiet_30_then_60_seconds_he_asks_twice_then_waits(fast, monkeypatch):
    s, asked = _quiet_session(monkeypatch)

    async def run():
        task = asyncio.create_task(s._ask_when_quiet())
        await asyncio.sleep(3.5)
        task.cancel()
    asyncio.run(run())
    assert [p for _, p in asked] == [S.IDLE_FIRST_PHRASE, S.IDLE_SECOND_PHRASE]
    assert 0.5 <= asked[0][0] <= 1.3 and asked[1][0] - asked[0][0] >= 0.7


def test_his_voice_resets_the_quiet_count(fast, monkeypatch):
    s, asked = _quiet_session(monkeypatch)

    async def run():
        task = asyncio.create_task(s._ask_when_quiet())
        await asyncio.sleep(0.4)
        s._speech_start_at = s._voice_end_at = time.monotonic()      # he said something
        await asyncio.sleep(0.4)
        early = list(asked)
        await asyncio.sleep(0.6)
        task.cancel()
        return early
    early = asyncio.run(run())
    assert early == [] and [p for _, p in asked] == [S.IDLE_FIRST_PHRASE]


def test_no_question_while_an_answer_is_on_the_way(fast, monkeypatch):
    s, asked = _quiet_session(monkeypatch)

    async def run():
        s._response_task = asyncio.create_task(asyncio.sleep(2.0))   # an answer is being prepared
        task = asyncio.create_task(s._ask_when_quiet())
        await asyncio.sleep(1.5)
        task.cancel()
    asyncio.run(run())
    assert asked == []


def test_a_resumed_line_goes_on_with_one_short_phrase_not_a_greeting(fast, monkeypatch):
    s = VoiceSession(WS(), user_id="u", session_id="resumed", language="ru", audio_mode="pcm", owner=False)
    said = []

    async def open_after(text):
        said.append(text)
    monkeypatch.setattr(s, "_open_after_chart", open_after)
    monkeypatch.setattr(s, "_ask_when_quiet", lambda: asyncio.sleep(0))
    asyncio.run(s._handle_control('{"type": "open", "resume": true}'))
    asyncio.run(asyncio.sleep(0.05))
    assert said == [S.RESUME_BACK_PHRASE]


# ── 05.12 (owner): «все цифры машинные, ни в коем случае не от аватара»
def test_the_voice_says_only_the_machines_numbers(fast, monkeypatch):
    from datetime import datetime, timezone
    from telepat.astro import machine_numbers as M
    facts = M.machine_facts('<угол имя="Асцендент" дом="1" градус="27" знак="Телец" />',
                            [{"n": 1, "from": "14:56", "to": "16:01"}, {"n": 2, "from": "16:01", "to": "17:05"}], 26)
    entry = datetime.now(timezone.utc).replace(microsecond=0)
    lines = ["Карта посчитана на [[вход]], асцендент [[Асцендент]].",
             "Сейчас идёт первый дом, до одиннадцати тринадцать, ты в фокусе на себе.",
             "Потом [[дом 2]], тема денег и ресурсов.",
             "Днём, примерно с часа до двух, может возникнуть сомнение, стоит ли этим делиться.",
             "Ближе к трём-четырём часам внутри станет яснее."]
    s, ws, _ = make(monkeypatch, lambda n, c: [(0.02, x + " ") for x in lines], lambda p: 0.1)
    s._entry = SimpleNamespace(labels=lambda now=None, words=False: M.labels(facts, entry, "Europe/Samara", "", now),
                               live_line=lambda owner=False, plain=False: "", prompt_block=lambda **k: "", days=[], place={})
    asyncio.run(answer(s))
    voiced = " ".join(said(ws))
    hhmm = entry.astimezone(__import__("zoneinfo").ZoneInfo("Europe/Samara")).strftime("%H:%M")
    assert f"Карта посчитана на {hhmm}, асцендент в двадцать седьмом градусе Тельца." in voiced
    assert "Потом второй дом, с 16:01 до 17:05, тема денег и ресурсов." in voiced
    for own in ("одиннадцати", "первый дом", "с часа", "до двух", "трём", "четырём", "[["):
        assert own not in voiced, voiced
    assert "Днём, может возникнуть сомнение, стоит ли этим делиться. Внутри станет яснее." in voiced
    assert any(t.startswith("Цифры не от машины:") for t in ws.tools())


def test_vlad_hears_the_machine_first_then_the_brain(fast, monkeypatch):
    # 05.12 (owner): «мне точные цифры для сверки» - the machine's lines are said first, in the same voice
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    from datetime import timedelta
    c = T.chart()

    def brain(n, context):
        return [(0.02, "Главное — вечер про тебя самого. ")]
    s, ws, _ = make(monkeypatch, brain, lambda p: 0.05)
    s._entry = c
    monkeypatch.setattr(S.VoiceSession, "_machine_readout",
                        lambda self, t: __import__("telepat.astro.day_now", fromlist=["x"]).readout(
                            c, t, c.moment + timedelta(minutes=10)))
    asyncio.run(answer(s, text="Сделай расклад по домам до конца суток"))
    voiced = said(ws)
    assert voiced[0].startswith("По машине: карта на 18:00")
    assert any(f"с {c.hours[0]['from']} до {c.hours[0]['to']}" in p for p in voiced)
    assert voiced[-1] == "Главное — вечер про тебя самого."
    assert any(t.startswith("Цифры говорит машина:") for t in ws.tools())


def test_a_long_answer_with_labels_goes_by_phrases_never_too_long_for_yandex(fast, monkeypatch):
    # 05.12 (owner's log 19:42): after the first label the answer was not cut into phrases - one 600-letter piece,
    # Yandex «Too long text» (checked: 240 letters - voice, 260 - error), the text window came up
    from datetime import timedelta
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    c = T.chart()
    long = ("Остаток суток идёт от асцендента [[Асцендент]], и это время про тебя самого. "
            + " ".join(PHRASES) + " " + " ".join(PHRASES))
    s, ws, _ = make(monkeypatch, lambda n, ctx: [(0.01, w + " ") for w in long.split(" ")],
                    lambda p: "error" if len(p) > 250 else 0.02)
    s._entry = c
    monkeypatch.setattr(S.VoiceSession, "_machine_readout", lambda self, t: [])
    asyncio.run(answer(s, text="Как будет остаток суток?"))
    voiced = said(ws)
    assert len(voiced) > 10 and all(len(p) <= 240 for p in voiced)
    assert not ws.of("subtitle"), "no text window"
    assert "[[" not in " ".join(voiced) and "в двадцать" not in voiced[0].split("асцендента")[0]


def test_the_machine_speaks_only_when_he_asks_for_numbers():
    from telepat.astro.day_now import asks_numbers
    assert not asks_numbers("Остаток суток вот с этой минуты и до 12 ночи, как будет расклад")
    assert not asks_numbers("Не надо всё это. Просто события, а по смыслу")
    assert asks_numbers("Назови точное время домов") and asks_numbers("Во сколько сменится дом?")


def test_an_answer_cut_whole_is_answered_again_with_labels(fast, monkeypatch):
    # 05.12 (critic): the brain wrote only its own numbers - everything was cut; not «Договорились.», but once more
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    c = T.chart()
    answers = {1: [(0.01, "Машина посчитала карту на девятнадцать ноль ноль. ")],
               2: [(0.01, "Карта на [[вход]], сейчас идёт [[дом сейчас]]. ")]}
    s, ws, calls = make(monkeypatch, lambda n, ctx: answers.get(n, []), lambda p: 0.05)
    s._entry = c

    async def run():
        await answer(s, text="На какое время карта?")
        for _ in range(100):
            if calls["n"] >= 2 and s._response_task.done():
                break
            await asyncio.sleep(0.05)
    asyncio.run(run())
    voiced = said(ws)
    assert calls["n"] == 2 and "Договорились." not in voiced
    entry = c.moment.astimezone(T.ZONE).strftime("%H:%M")
    assert voiced and voiced[0].startswith(f"Карта на {entry}, сейчас идёт") and "машин" not in " ".join(voiced).lower()
    assert any("отвечает заново" in t for t in ws.tools())


def test_the_board_shows_what_the_brain_got_and_what_was_put_in(fast, monkeypatch):
    # 05.12 (owner): «и в табло, чтобы всё было видно»
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    c = T.chart()
    s, ws, _ = make(monkeypatch, lambda n, ctx: [(0.01, "Карта на [[вход]], сейчас идёт [[дом сейчас]]. ")],
                    lambda p: 0.05)
    s._entry = c

    async def run():
        s._entry_meta("Что у меня в семь вечера и как с работой?")
        await answer(s, text="Что у меня в семь вечера и как с работой?")
        await asyncio.sleep(0.2)
    asyncio.run(run())
    tools = ws.tools()
    given = next(t for t in tools if t.startswith("Мозгу дано из расчёта: сейчас "))
    assert "«в семь вечера»" in given and "Тема «работа»" in given and "[[" not in given
    put = next(t for t in tools if t.startswith("Цифры из расчёта в речи: "))
    assert "вход → " in put and "дом сейчас → " in put


def test_as_a_visitor_the_brain_sees_only_the_brief_in_plain_words(fast, monkeypatch):
    # 05.12 (owner): «на админке — как будто я посетитель; карта — только фон, говорить как человек с человеком»
    import re
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    c = T.chart()
    c.notes = ("## 1. НАМЕРЕНИЕ — АСЦЕНДЕНТ\nАсцендент 14° Рака, Венера в квадрате к Марсу.\n"
               "## 13. СВОДКА ДЛЯ ЖИВОГО РАЗГОВОРА\n1. С ЧЕМ ПРИШЁЛ НА САМОМ ДЕЛЕ: устал держать всё на себе.\n")
    ws = WS()
    s = VoiceSession(ws, user_id="u", session_id="vis", language="ru", audio_mode="pcm", owner=True, as_visitor=True)
    s._entry = c
    meta = s._entry_meta("Что у меня вечером и как с работой?")
    seen = "\n".join(str(meta.get(k, "")) for k in ("astro_now", "astro_notes", "astro_days"))
    assert "устал держать всё на себе" in seen
    # 06.12 (owner: «никаких цифр надо убрать»): the machine's labels are there - asked «когда?», he names the machine's time;
    # the reading itself stays plain
    data, _, rule = seen.partition("ЦИФРЫ — ТОЛЬКО ИЗ РАСЧЁТА")
    assert rule and "[[новолуние]]" in rule
    assert not re.search(r"\d+°|Венер|Асцендент|\[\[|\d{1,2}:\d{2}", data), data
    assert "на первом месте" in seen                                    # the day in plain words
    assert s.owner and not s.persona_owner                              # his board stays, the persona is a visitor's
    said, notes = __import__("telepat.astro.machine_numbers", fromlist=["x"]).render(
        "Похоже, ты устал. Меркурий против Урана дёргает нервы. Что давит сильнее всего?", s._number_labels(),
        no_sky=not s.persona_owner)
    assert said == "Похоже, ты устал. Что давит сильнее всего?"


def test_he_asks_about_astrology_himself_and_gets_a_real_answer(fast, monkeypatch):
    # 05.12 (owner): «если спросят по астрологии — не ограничивать; отвечать как мудрый психолог»
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    from telepat.astro import machine_numbers as Mn
    c = T.chart()
    c.notes = ("## 3. ЛУНА — ЭМОЦИОНАЛЬНЫЙ ФОН\nЛуна в Скорпионе: чувства глубокие, тянет разобраться до конца.\n"
               "## 13. СВОДКА ДЛЯ ЖИВОГО РАЗГОВОРА\nустал держать всё на себе.\n")
    s = VoiceSession(WS(), user_id="u", session_id="sky", language="ru", audio_mode="pcm", owner=True, as_visitor=True)
    s._entry = c
    meta = s._entry_meta("А что у меня с Луной сейчас?")
    assert "АСТРОЛОГИЯ — ОН САМ СПРОСИЛ" in meta.get("astro_days", "") and "Луна в Скорпионе" in meta["astro_days"]
    said, _ = Mn.render("Луна у тебя в Скорпионе: чувства глубокие. А как это у тебя сейчас ощущается?",
                        s._number_labels(), no_sky=not s.persona_owner and not s._sky_ok, signs_ok=s._sky_ok)
    assert said.startswith("Луна у тебя в Скорпионе")                  # asked - answered
    meta = s._entry_meta("Мне тяжело, всё валится из рук.")
    assert "АСТРОЛОГИЯ" not in meta.get("astro_days", "") and not s._sky_ok   # not asked - the chart stays behind


# ── 05.12 (owner's test 20:17: 17 s of silence after his question): «больше 10 секунд — он должен переспросить»
def test_ten_seconds_of_silence_the_avatar_asks_again_and_it_is_heard(fast, monkeypatch):
    def brain(n, context):
        return [(0.05, "Ответ, который лицо не произнесло. "), (5.0, "Поздний хвост.")]
    s, ws, _ = make(monkeypatch, brain, lambda p: 0.1)
    s._opened = True
    marked = []
    monkeypatch.setattr(type(S.orchestrator), "note_interrupted", lambda self, **kw: marked.append(kw))

    async def run():
        s._turn_counter = s._active_turn_id = 1
        s._response_task = asyncio.create_task(s._respond_streaming("вопрос", turn_language="ru", turn_id=1,
                                                                    heard_at=time.monotonic()))
        while not ws.of("audio_start"):
            await asyncio.sleep(0.02)
        await s._handle_control('{"type": "silence_rescue", "measured": true}')
        for _ in range(100):
            if any(m.get("text") == S.SILENCE_PHRASE for m in ws.of("say")):
                break
            await asyncio.sleep(0.05)
        await asyncio.gather(s._response_task, return_exceptions=True)
    asyncio.run(run())
    assert S.SILENCE_PHRASE in said(ws)
    assert "Поздний хвост." not in said(ws)                  # the lost answer is stopped, not mixed in
    assert any("Тишина 10 сек" in (m.get("text") or "") for m in ws.of("tool"))
    rescue = [m for m in ws.of("audio_start") if m.get("turn_id") == s._active_turn_id]
    assert rescue and s._active_turn_id != 1
    assert marked and marked[0]["question"] == "вопрос" and marked[0]["spoken"] == ""   # the brain knows he did not hear it


def test_no_rescue_before_the_talk_opened(fast, monkeypatch):
    s, ws, _ = make(monkeypatch, long_answer, lambda p: 0.1)
    asyncio.run(s._handle_control('{"type": "silence_rescue"}'))
    assert not ws.of("say")


# ── 05.12 (owner: «не терял контакта… какой-то филлер»): the brain thinks long - a short live word first
def test_a_slow_brain_gets_a_short_live_word_first_then_the_answer(fast, monkeypatch):
    monkeypatch.setenv("TELEPAT_FILLER_SECONDS", "0.3")
    s, ws, _ = make(monkeypatch, lambda n, c: [(0.8, "Вот мой ответ.")], lambda p: 0.05)
    asyncio.run(answer(s))
    words = said(ws)
    assert words[0] in S.FILLERS and words[-1] == "Вот мой ответ."
    assert len([w for w in words if w in S.FILLERS]) == 1


def test_a_quick_brain_gets_no_filler(fast, monkeypatch):
    monkeypatch.setenv("TELEPAT_FILLER_SECONDS", "0.5")
    s, ws, _ = make(monkeypatch, lambda n, c: [(0.05, "Быстрый ответ.")], lambda p: 0.05)
    asyncio.run(answer(s))
    assert said(ws) == ["Быстрый ответ."]


def test_the_fillers_take_turns():
    o = SimpleNamespace()
    assert S._next_filler(o) != S._next_filler(o)


def test_an_ordinary_answer_stays_short_it_ends_on_the_sentence_past_380(fast, monkeypatch):
    monkeypatch.delenv("TELEPAT_VOICE_SHORT_SPOKEN_CHARS")
    s, ws, _ = make(monkeypatch, long_answer, lambda p: 0.05)
    asyncio.run(answer(s))
    total = " ".join(said(ws))
    assert said(ws) and len(total) < len(" ".join(PHRASES)) and len(total) - len(said(ws)[-1]) < 380


def test_the_live_word_does_not_fool_the_watchdog(fast, monkeypatch):
    monkeypatch.setenv("TELEPAT_FILLER_SECONDS", "0.3")
    s, ws, calls = make(monkeypatch, lambda n, c: "hang" if n == 1 else [(0.05, "Ответ со второго мозга.")],
                        lambda p: 0.05)
    asyncio.run(answer(s, watch=True, timeout=6.0))
    assert "Ответ со второго мозга." in said(ws)


# ── 05.12 (owner's test 20:48): the line dropped while he spoke; back - «Ты разве не понял, что я сказал?»
def test_after_a_dropped_line_the_talk_is_given_back_and_his_lost_words_are_answered(fast, monkeypatch):
    from telepat.core.session_service import session_store
    s = VoiceSession(WS(), user_id="u-drop", session_id="dropped-line-1", language="ru", audio_mode="pcm", owner=False)
    said, heard = [], []

    async def open_after(text):
        said.append(text)
    async def on_transcript(text):
        heard.append(text)
    monkeypatch.setattr(s, "_open_after_chart", open_after)
    monkeypatch.setattr(s, "_on_transcript", on_transcript)
    monkeypatch.setattr(s, "_ask_when_quiet", lambda: asyncio.sleep(0))
    msg = {"type": "open", "resume": True,
           "talk": [{"who": "ты", "text": "Здравствуй. О чём хочешь поговорить?"},
                    {"who": "он", "text": "О напряжении."}, {"who": "ты", "text": "Расскажи, где сильнее всего?"},
                    {"who": "кто-то", "text": "чужое"}],
           "pending": "В декабре очень сложный период. И интересно, что к новому году все"}

    async def run():
        import json
        await s._handle_control(json.dumps(msg, ensure_ascii=False))
        await asyncio.sleep(0.1)
    asyncio.run(run())
    assert said == [S.RESUME_PENDING_PHRASE]
    assert heard == [msg["pending"]]
    history = session_store.get_or_create(session_id="dropped-line-1", user_id="u-drop", language="ru").history
    assert [(t.role, t.content) for t in history][:3] == [("assistant", "Здравствуй. О чём хочешь поговорить?"),
                                                          ("user", "О напряжении."),
                                                          ("assistant", "Расскажи, где сильнее всего?")]
    assert s.websocket.of("server") and s.websocket.of("server")[0]["boot"] == S.BOOT_ID


def test_a_server_that_remembers_the_talk_keeps_its_own(fast, monkeypatch):
    from telepat.core.session_service import session_store
    session = session_store.get_or_create(session_id="dropped-line-2", user_id="u-drop2", language="ru")
    session_store.append(session.session_id, "user", "своё")
    s = VoiceSession(WS(), user_id="u-drop2", session_id="dropped-line-2", language="ru", audio_mode="pcm")
    assert s._restore_talk([{"who": "он", "text": "со страницы"}]) == 0
    assert [t.content for t in session_store.get_or_create(session_id="dropped-line-2", user_id="u-drop2",
                                                           language="ru").history] == ["своё"]
