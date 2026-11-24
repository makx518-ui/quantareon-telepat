"""14.11 (owner): консультация по записи - календарь, номер, вход, оплата, время разговора."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from telepat.api import main
from telepat.core import door, zapis as Z

MSK = "Europe/Moscow"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    Z._reset_for_tests()
    monkeypatch.setenv("TELEPAT_LOCK", "1")
    yield
    Z._reset_for_tests()


def run(c):
    return asyncio.run(c)


def at(now):
    return lambda: now


def test_free_times_are_9_to_21_in_his_zone_by_20_minutes(monkeypatch):
    now = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)            # 08:00 in Moscow
    monkeypatch.setattr(Z, "_now", at(now))
    run(Z.owner_set(on=True))
    out = run(Z.free_month(MSK, "2026-11"))
    today = out["days"]["2026-11-14"]
    assert today[0]["hm"] == "09:00" and today[1]["hm"] == "09:20"
    assert today[-1]["hm"] == "20:40" and today[-1]["15"] and not today[-1]["30"]   # 30 min needs two cells
    assert out["ceny"] == {"15": 1000, "30": 2000}
    vlad = run(Z.free_month("Asia/Vladivostok", "2026-11"))["days"]
    assert vlad["2026-11-15"][0]["hm"] == "09:00"


def test_two_people_one_time_first_wins(monkeypatch):
    now = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(Z, "_now", at(now))
    run(Z.owner_set(on=True))
    t = "2026-11-14T12:00:00+00:00"                                     # 15:00 Moscow
    a = run(Z.book(t, 15, MSK, "anya"))
    assert len(a["nomer"]) == 9 and a["nomer"].isdigit() and a["kogda"] == "14.11.2026 15:00" and a["cena"] == 1000
    with pytest.raises(Z.ZapisError) as e:
        run(Z.book(t, 15, MSK, "borya"))
    assert e.value.reason == "taken"
    with pytest.raises(Z.ZapisError):                                   # a 30-min talk from 11:40 would cover 12:00
        run(Z.book("2026-11-14T11:40:00+00:00", 30, MSK, "vova"))
    with pytest.raises(Z.ZapisError) as e:                              # one booking per browser
        run(Z.book("2026-11-14T13:00:00+00:00", 15, MSK, "anya"))
    assert e.value.reason == "already_booked"
    run(Z.owner_set(mest=3))                                            # Влад opened 3 places
    assert run(Z.book(t, 15, MSK, "borya"))["nomer"] != a["nomer"]


def test_closed_for_visitors_until_switched_on(monkeypatch):
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)))
    with pytest.raises(Z.ZapisError) as e:
        run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "x"))
    assert e.value.reason == "closed"
    assert run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "", owner=True))["nomer"]   # Влад tests


def test_entry_payment_and_talk(monkeypatch):
    t0 = datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(Z, "_now", at(t0))
    run(Z.owner_set(on=True))
    b = run(Z.book("2026-11-14T12:00:00+00:00", 30, MSK, "anya"))
    with pytest.raises(Z.ZapisError) as e:                              # too early
        run(Z.enter(b["nomer"], owner=False))
    assert e.value.reason == "early"
    orders = []

    async def fake_order(minutes, ip):
        orders.append(minutes)
        return {"nomer": "ord1", "summa": 2001, "telefon": "+7", "bank": "Т-Банк", "imya": "Александр Г."}
    paid = {"v": False}

    async def fake_status(order):
        return {"sostoyanie": "oplachen" if paid["v"] else "zhdet"}
    monkeypatch.setattr(Z, "_engine_order", fake_order)
    monkeypatch.setattr(Z, "_engine_status", fake_status)
    came = datetime(2026, 11, 14, 12, 2, tzinfo=timezone.utc)
    monkeypatch.setattr(Z, "_now", at(came))
    e1 = run(Z.enter(b["nomer"], owner=False))
    assert e1["status"] == "prishel" and e1["oplata"]["summa"] == 2001 and "pass" not in e1 and e1["kluch"]
    k = e1["kluch"]
    assert run(Z.enter(b["nomer"], owner=False, kluch=k))["oplata"]["summa"] == 2001 and orders == [30]   # one order
    assert run(Z.status(b["nomer"], k))["status"] == "prishel"
    paid["v"] = True
    s = run(Z.status(b["nomer"], k))
    assert s["status"] == "oplachen" and door.check(s["pass"]) == "zapis:" + b["nomer"]
    assert s["konets"] == "2026-11-14T12:32:00+00:00"                   # 30 minutes from the payment
    view = run(Z.owner_view())
    assert view["itogo"]["segodnya"] == 2001 and view["itogo"]["priemov"] == 1


def test_no_show_after_5_minutes_frees_the_time(monkeypatch):
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)))
    run(Z.owner_set(on=True))
    b = run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "anya"))
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 12, 6, tzinfo=timezone.utc)))
    with pytest.raises(Z.ZapisError) as e:
        run(Z.enter(b["nomer"], owner=False))
    assert e.value.reason == "ne_prishel"
    assert run(Z.owner_view())["itogo"]["ne_prishli"] == 1


def test_owner_enters_free(monkeypatch):
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)))
    b = run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "", owner=True))
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)))
    e = run(Z.enter(b["nomer"], owner=True))
    assert e["status"] == "oplachen" and door.check(e["pass"]).startswith("zapis:")
    assert run(Z.owner_view())["itogo"]["segodnya"] == 0                # tests are not money


def test_api_owner_switch_and_voice_needs_running_talk(monkeypatch):
    async def fake_check(key):
        return key == "right"
    from telepat.core import avatar_brain
    monkeypatch.setattr(avatar_brain, "is_owner_key", fake_check)
    c = TestClient(main.app)
    assert c.post("/zapis/vlad", json={"key": "wrong", "on": True}).status_code == 403
    assert c.post("/zapis/vlad", json={"key": "right", "on": True}).json()["on"] is True
    assert c.get("/zapis/vkl").json() == {"on": True}
    stale = door.issue("zapis:9999")
    with c.websocket_connect(f"/ws/voice?audio=pcm&pass={stale}") as ws:
        assert ws.receive_json()["message"] == "talk_over"


def test_clock_warns_a_minute_before_and_says_goodbye(monkeypatch):
    from telepat.voice import session as S
    v = object.__new__(S.VoiceSession)
    v.talk_until = datetime.now(timezone.utc) + timedelta(seconds=80)
    v._closed = False
    sent, said = [], []

    async def quiet(m):
        sent.append(m)

    async def say(text, lang):
        said.append(text)

    async def wait(_):
        return None

    async def close():
        v._closed = True
    slept = []

    async def fast_sleep(s):
        slept.append(round(s))
    summaries = []

    async def summary():
        summaries.append(1)
    v._send_quiet, v._say_fixed, v._wait_quiet, v.close = quiet, say, wait, close
    v._summary_turn, v._said_vy = summary, False
    v._turn_language = lambda: "ru"
    monkeypatch.setattr(S.asyncio, "sleep", fast_sleep)
    asyncio.run(v._watch_the_clock())
    assert summaries == [1]                                             # his own summary a minute before
    assert said == [S.BYE_PHRASE.format(tebe="тебе")] and "Желаю тебе всех благ" in said[0]
    assert slept[0] in (19, 20) and {"type": "end", "reason": "time"} in sent and v._closed


def test_owner_can_book_right_now_for_a_test(monkeypatch):
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 22, 7, 31, tzinfo=timezone.utc)))   # 01:07 Moscow, night
    b = run(Z.book("now", 15, MSK, "", owner=True))
    assert b["start"] == "2026-11-14T22:07:00+00:00"
    assert run(Z.enter(b["nomer"], owner=True))["status"] == "oplachen"
    with pytest.raises(Z.ZapisError):
        run(Z.book("now", 15, MSK, "x"))                               # visitors: never


def test_the_consultation_clock_and_opener():
    from telepat.voice import session as S
    from telepat.voice import openers
    until = datetime(2026, 11, 14, 12, 30, tzinfo=timezone.utc)
    at = lambda m: until - timedelta(minutes=m)
    assert "идёт 1-я, осталось 30 мин — сейчас вход" in S.talk_clock(30, until, at(30))
    assert "сейчас запрос" in S.talk_clock(30, until, at(26))
    assert "сейчас работа и развитие" in S.talk_clock(30, until, at(15))
    assert "сейчас сведение" in S.talk_clock(30, until, at(2.5))
    assert "сейчас итог" in S.talk_clock(30, until, at(0.9))
    assert openers.pick(owner=False, user_id="x", minutes=15).startswith("Рад нашей встрече. У нас с тобой пятнадцать минут.")
    assert "тридцать минут" in openers.pick(owner=True, user_id="x", minutes=30)
    assert openers.pick(owner=True, user_id="x").startswith("Привет, Влад")


def test_an_optional_name_greets_him(monkeypatch):
    from telepat.voice import openers
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)))
    run(Z.owner_set(on=True))
    b = run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "anya", name="  Анна<script> "))
    assert b["imya"] == "Аннаscript"                                     # no markup gets through
    assert Z.clean_name("Анна-Мария  Петрова 123!") == "Анна-Мария Петрова"
    assert openers.pick(owner=False, user_id="x", minutes=15, name="Анна").startswith("Рад нашей встрече, Анна. У нас с тобой пятнадцать") and "привело" in openers.pick(owner=False, user_id="x", minutes=15)
    assert openers.pick(owner=False, user_id="x", minutes=15).startswith("Рад нашей встрече. У нас")


# ── 15.11 (owner, security stage 2): nobody gets into someone else's consultation
def _paid_booking(monkeypatch):
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)))
    run(Z.owner_set(on=True))
    b = run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "anya", ip="1.1.1.1"))

    async def fake_order(minutes, ip):
        return {"nomer": "ord1", "summa": 1001, "telefon": "+7", "bank": "Т-Банк", "imya": "А."}

    async def fake_status(order):
        return {"sostoyanie": "oplachen"}
    monkeypatch.setattr(Z, "_engine_order", fake_order)
    monkeypatch.setattr(Z, "_engine_status", fake_status)
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 12, 1, tzinfo=timezone.utc)))
    return b


def test_a_number_alone_gives_no_pass(monkeypatch):
    b = _paid_booking(monkeypatch)
    k = run(Z.enter(b["nomer"], owner=False))["kluch"]
    for wrong in (None, "", "guess"):
        with pytest.raises(Z.ZapisError) as e:                          # status without the key: «no such booking»
            run(Z.status(b["nomer"], wrong))
        assert e.value.reason == "unknown"
    s = run(Z.status(b["nomer"], k))
    assert s["status"] == "oplachen" and door.check(s["pass"]) == "zapis:" + b["nomer"]
    with pytest.raises(Z.ZapisError) as e:                              # another browser with the number: no
        run(Z.enter(b["nomer"], owner=False))
    assert e.value.reason == "drugoe_ustroystvo"
    again = run(Z.enter(" ".join([b["nomer"][:3], b["nomer"][3:6], b["nomer"][6:]]), owner=False, kluch=k))
    assert again["pass"] == s["pass"]                                    # the same browser comes back


def test_owner_test_booking_can_be_entered_as_a_visitor(monkeypatch):
    """24.11 (owner): «проверить, как посетитель, из другого браузера» - his test booking by its number from any
    browser, free; the first browser in gets the key, another browser then cannot come in."""
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)))
    b = run(Z.book("now", 15, MSK, "", owner=True))
    first = run(Z.enter(b["nomer"], owner=False))
    assert first["status"] == "oplachen" and first["kluch"]
    with pytest.raises(Z.ZapisError) as e:
        run(Z.enter(b["nomer"], owner=False, kluch="another"))
    assert e.value.reason == "drugoe_ustroystvo"


def test_fake_bookings_are_limited_per_address(monkeypatch):
    monkeypatch.setattr(Z, "_now", at(datetime(2026, 11, 14, 5, 0, tzinfo=timezone.utc)))
    run(Z.owner_set(on=True, mest=5))
    run(Z.book("2026-11-14T12:00:00+00:00", 15, MSK, "b1", ip="9.9.9.9"))
    with pytest.raises(Z.ZapisError) as e:                              # a new browser id does not help
        run(Z.book("2026-11-14T13:00:00+00:00", 15, MSK, "b2", ip="9.9.9.9"))
    assert e.value.reason == "already_booked"
    assert run(Z.book("2026-11-14T13:00:00+00:00", 15, MSK, "b3", ip="8.8.8.8"))["nomer"]
    view = run(Z.owner_view())
    assert all("ip" not in r and "kluch" not in r for r in view["zapisi"])


def test_api_wrong_numbers_are_limited_and_status_needs_the_key(monkeypatch):
    b = _paid_booking(monkeypatch)
    monkeypatch.setattr(main, "voice_connect_limit", lambda: 10000)    # the per-minute limit aside: the hourly one
    c = TestClient(main.app)
    first = c.post("/zapis/vhod", json={"nomer": b["nomer"]})
    assert first.status_code == 200 and first.json()["kluch"] and "pervyy" not in first.json()
    k = first.json()["kluch"]
    assert c.get("/zapis/status", params={"nomer": b["nomer"]}).status_code == 405   # no more GET with the number
    assert c.post("/zapis/status", json={"nomer": b["nomer"]}).status_code == 404
    assert c.post("/zapis/status", json={"nomer": b["nomer"], "kluch": k}).json()["pass"]
    for n in range(Z.BAD_TRIES):
        c.post("/zapis/vhod", json={"nomer": str(100000000 + n)})
    r = c.post("/zapis/vhod", json={"nomer": b["nomer"], "kluch": k})
    assert r.status_code == 429 and r.json()["detail"] == "too_many_tries"


def test_session_bootstrap_reads_no_birth_without_a_pass(monkeypatch):
    # 15.11 (security stage 3): a birth date in the open bootstrap started a paid Gemini reading
    from telepat.api import session as sess
    seen = []

    async def fake_bootstrap(req):
        seen.append(req.birth)
        return sess.SessionBootstrapResponse(user_id="u", session_id="s", language="ru", memory_ready=False,
                                             astro_ready=False, astro_status="missing_birth")
    monkeypatch.setattr(main, "bootstrap_session", fake_bootstrap)
    c = TestClient(main.app)
    birth = {"year": 1985, "month": 5, "day": 12, "hour": 10, "minute": 0, "latitude": 55.75, "longitude": 37.62,
             "timezone": "Europe/Moscow"}
    assert c.post("/session/bootstrap", json={"language": "ru", "birth": birth}).status_code == 200
    assert seen[-1] is None                                            # no pass: the birth is dropped
    p = door.issue("owner")
    c.post("/session/bootstrap", json={"language": "ru", "birth": birth}, headers={"x-telepat-pass": p})
    assert seen[-1] is not None                                        # with a pass: as before
