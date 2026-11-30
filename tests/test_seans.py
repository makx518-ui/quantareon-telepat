"""30.11 (owner): разговор с аватаром без записи - оплата 750 ₽, код на 7 дней, остаток минут."""
import asyncio
from datetime import timedelta

import pytest

from telepat.core import seans


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    seans._reset_for_tests()
    paid = {}

    async def order(who, ip):
        return {"nomer": "z" + who[:3], "summa": 750, "telefon": "+7 962 881-39-56", "bank": "Т-Банк", "imya": "А. Г."}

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
    assert o["status"] == "zhdet" and o["oplata"]["summa"] == 750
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


def test_new_chart_each_entry_but_not_twice_a_minute():
    o = run(seans.order("Влад", owner=True))
    assert run(seans.chart_due(o["kod"])) is True
    assert run(seans.chart_due(o["kod"])) is False           # «Продолжить» pressed again at once - same chart
    db = run(seans._load())
    db["seansy"][-1]["karta_v"] = seans._iso(seans._now() - timedelta(minutes=20))
    assert run(seans.chart_due(o["kod"])) is True             # came back later - a new chart


def test_owner_view_counts_paid(fresh):
    run(seans.owner_set(on=True))
    o = run(seans.order("Анна К., Сбербанк", owner=False))
    fresh["zАнн"] = True
    run(seans.status(o["id"], o["kluch"]))
    v = run(seans.owner_view())
    assert v["on"] is True and v["itogo"]["razgovorov"] == 1 and v["itogo"]["vsego"] == 750
    assert v["seansy"][0]["ot_kogo"] == "Анна К., Сбербанк"
