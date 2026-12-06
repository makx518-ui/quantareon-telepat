"""Разговор с аватаром: оплата 500 ₽, код на 7 дней и сохранение остатка."""
import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest

from telepat.core import seans


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    seans._reset_for_tests()
    paid = {}

    async def order(who, ip):
        return {"nomer": "z" + who[:3], "summa": 500, "telefon": "+7 000 000-00-00", "bank": "Т-Банк"}

    async def status(order):
        return {"sostoyanie": "oplachen" if paid.get(order) else "zhdet"}
    monkeypatch.setattr(seans, "_engine_order", order)
    monkeypatch.setattr(seans, "_engine_status", status)
    yield paid
    seans._reset_for_tests()


def run(c):
    return asyncio.run(c)


def test_closed_for_visitors_until_switched_on():
    with pytest.raises(seans.SeansError) as e:
        run(seans.order("Игорь Д., Т-Банк", owner=False))
    assert e.value.reason == "closed"


def test_who_is_required():
    run(seans.owner_set(on=True))
    with pytest.raises(seans.SeansError) as e:
        run(seans.order("  ", owner=False))
    assert e.value.reason == "ot_kogo_required"


def test_pay_code_and_minutes(fresh):
    run(seans.owner_set(on=True))
    o = run(seans.order("Игорь Д., Т-Банк", owner=False))
    assert o["status"] == "zhdet" and o["oplata"]["summa"] == 500
    s = run(seans.status(o["id"], o["kluch"]))
    assert s["status"] == "zhdet" and "kod" not in s
    with pytest.raises(seans.SeansError):
        run(seans.status(o["id"], "wrong"))                 # only the browser that ordered
    fresh["zИго"] = True
    s = run(seans.status(o["id"], o["kluch"]))
    assert s["status"] == "oplachen" and len(s["kod"]) == 6 and s["sek"] == 600
    assert run(seans.talk_of(s["kod"])) is not None
    run(seans.set_left(s["kod"], 240))                       # spoke 6 minutes
    b = run(seans.by_code(s["kod"]))
    assert b["sek"] == 240 and b["progovoreno"] == 360
    run(seans.set_left(s["kod"], 0))
    assert run(seans.talk_of(s["kod"])) is None
    with pytest.raises(seans.SeansError) as e:
        run(seans.by_code(s["kod"]))
    assert e.value.reason == "vremya_vyshlo"


def test_code_lives_seven_days():
    o = run(seans.order("Влад", owner=True))                 # the owner: paid at once, free
    assert o["status"] == "oplachen"
    db = run(seans._load())
    db["seansy"][-1]["do"] = seans._iso(seans._now() - timedelta(seconds=1))
    with pytest.raises(seans.SeansError) as e:
        run(seans.by_code(o["kod"]))
    assert e.value.reason == "istek"


def test_chart_is_bound_to_the_code_after_restarting():
    o = run(seans.order("Влад", owner=True))
    place = {"lat": 56.8, "lon": 53.2, "tz": "Europe/Samara"}
    original = run(seans.chart_ref(o["kod"], place))
    seans._db = None
    assert run(seans.chart_ref(o["kod"], {"lat": 0, "lon": 0})) == original
    assert run(seans.chart_ref(o["kod"])) == original


def test_paid_code_cannot_open_two_voice_connections():
    assert seans.claim("123456")
    try:
        assert not seans.claim("123456")
    finally:
        seans.release("123456")
    assert seans.claim("123456")
    seans.release("123456")


def test_paid_phrases_alternate_across_visitors_and_survive_reconnect(fresh):
    async def paid(who):
        order = await seans.order(who, owner=False)
        fresh["z" + who[:3]] = True
        return (await seans.status(order["id"], order["kluch"]))["kod"]

    async def verify():
        await seans.owner_set(on=True)
        first = await paid("Игорь")
        second = await paid("Анна")
        owner = await seans.order("Влад", owner=True)
        assert await seans.phrase_variant(owner["kod"]) == 0
        assert await asyncio.gather(seans.phrase_variant(first), seans.phrase_variant(second)) == [0, 1]

        # A resumed code keeps the same pair; a new paid talk advances the shared sequence.
        seans._db = None
        await seans.set_left(second, 240)
        assert await seans.phrase_variant(second) == 1
        returning = await paid("Игорь")
        new_visitor = await paid("Мария")
        assert await seans.phrase_variant(returning) == 0
        assert await seans.phrase_variant(new_visitor) == 1

    run(verify())


def test_paid_phrase_pair_is_used_for_open_and_close(monkeypatch):
    from telepat.voice import session as voice

    async def verify():
        offered = []
        spoken = []
        packets = []

        async def variant(code):
            assert code == "123456"
            return 1

        async def greet(text):
            offered.append(text)

        async def say(text, language):
            assert language == "ru"
            spoken.append(text)

        async def send(payload):
            packets.append(payload)

        async def noop(*args):
            pass

        monkeypatch.setattr(voice.seans, "phrase_variant", variant)
        monkeypatch.setattr(voice, "orchestrator", SimpleNamespace(note_opener=lambda **kwargs: None))
        v = object.__new__(voice.VoiceSession)
        v.audio_mode = "pcm"
        v.owner = v._opened = v._said_vy = False
        v._paid_code = "123456"
        v.user_id, v.session_id, v.language = "visitor", "session", "ru"
        v.talk_until = seans._now() - timedelta(seconds=1)
        v._here = lambda: None
        v._trace = lambda *args: None
        v._start_entry_chart = lambda **kwargs: None
        v._open_after_chart = greet
        v._say_fixed, v._send_quiet, v._wait_quiet, v.close = say, send, noop, noop
        v._turn_language = lambda: "ru"
        await v._handle_control('{"type":"open"}')
        await v._opening_task
        monkeypatch.setattr(voice, "asyncio", SimpleNamespace(sleep=noop, CancelledError=asyncio.CancelledError))
        await v._watch_the_clock()
        assert len(offered) == 1 and offered[0] in voice.openers.OPENERS      # 06.12: one of the three greetings
        assert spoken == [voice.openers.PAID_PHRASES[1][1]]
        assert packets[-1] == {"type": "end", "reason": "time"}

    run(verify())


def test_paid_voice_counts_only_after_first_audio(monkeypatch):
    from telepat.voice import session as voice

    moment = 100.0
    monkeypatch.setattr(voice, "monotonic", lambda: moment)

    async def verify():
        nonlocal moment
        v = object.__new__(voice.VoiceSession)
        v._paid_seconds = 234
        v._paid_started = v._paid_stopped = v._talk_timer = None
        v._closed = False
        packets = []

        async def send(payload):
            packets.append(payload)

        async def watch():
            return None

        v._send_quiet = send
        v._watch_the_clock = watch
        moment = 150
        assert not v.clock_started and v.seconds_left() == 234
        await v._start_paid_clock()
        moment = 162.8
        await v._start_paid_clock()
        assert packets == [{"type": "paid_clock", "left": 234}]
        assert v.clock_started and v.seconds_left() == 222
        v._paid_stopped = moment
        moment = 900
        assert v.seconds_left() == 222
        await v._talk_timer

    run(verify())


def test_owner_view_counts_paid(fresh):
    run(seans.owner_set(on=True))
    o = run(seans.order("Анна К., Сбербанк", owner=False))
    fresh["zАнн"] = True
    run(seans.status(o["id"], o["kluch"]))
    v = run(seans.owner_view())
    assert v["on"] is True and v["itogo"]["razgovorov"] == 1 and v["itogo"]["vsego"] == 500
    assert v["seansy"][0]["ot_kogo"] == "Анна К., Сбербанк"
