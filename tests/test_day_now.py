"""05.12 (owner): «опора у мозга только машинная; где нужен точный момент — машина подставляет его сразу; мне — точные
цифры для сверки, посетителю — без цифр». Checked on the machine's real answer (a neutral chart: Moscow, 05.12 18:00)."""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from telepat.astro import day_now as D
from telepat.astro import machine_numbers as M
from telepat.astro.entry_notes import EntryChart, house_hours

DATA = json.loads((Path(__file__).parent / "data" / "vhod_2026-12-05_1500_moscow.json").read_text(encoding="utf-8"))
ZONE = ZoneInfo("Europe/Moscow")


def chart() -> EntryChart:
    c = EntryChart(datetime.fromisoformat(DATA["moment"]), DATA["place"])
    c.hours, c.srok, c.days, c.asc = house_hours(DATA["polka"]), DATA["srok"], DATA["dni"], DATA["asc"]
    c.lunar_day, c.lunar_day_till, c.state = DATA["lunnyy_den"], DATA["lunnyy_den_do"], "ready"
    c.facts = M.machine_facts(DATA["polka"], c.hours, c.lunar_day,
                              tuple(d["tekst"] for d in c.days) + (c.srok,), asc=c.asc)
    return c


def machine_house(hhmm_day: int, hhmm: str, hours: list[dict]) -> int | None:
    """Straight from the machine's own strings: which house holds this minute (day 0 / day 1 after the entry)."""
    t = int(hhmm[:2]) * 60 + int(hhmm[3:])
    for h in hours:
        a = int(h["from"][:2]) * 60 + int(h["from"][3:]) + (1440 if h["next_day"] else 0)
        b = int(h["to"][:2]) * 60 + int(h["to"][3:]) + (1440 if h["next_day"] else 0)
        if b <= a:
            b += 1440
        m = hhmm_day * 1440 + t
        if a <= m < b or a <= m + 1440 < b:
            return h["n"]
    return None


def test_every_minute_of_the_day_is_the_machines_house():
    c = chart()
    line = D.timeline(c.hours, c.moment, "Europe/Moscow")
    start = c.moment.astimezone(ZONE).replace(second=0)
    for k in range(0, 24 * 60 - 5):
        now = start + timedelta(minutes=k)
        got = D.house_at(line, now)
        want = machine_house((now.date() - start.date()).days, now.strftime("%H:%M"), c.hours)
        assert got is not None and got["n"] == want, (now, got, want)


def test_the_brain_gets_this_minute_counted_by_the_server():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    block = D.brain_block(c, now)
    first = c.hours[0]
    assert f"Идёт 1-й дом — {first['theme']}" in block and f"в {first['to']}" in block
    assert "Лунный день: " in block and "Ближайшее новолуние: 09.12" in block


def test_vlad_hears_the_machines_own_numbers():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    said = " ".join(D.readout(c, "Сделай расклад по домам до конца суток", now))
    for h in c.hours:
        assert f"с {h['from']} до {h['to']}" in said
    asc_sign, asc_deg = DATA["asc"].split()
    assert f"асцендент — {M._ord_word(int(asc_deg), 'nom')} градус {M.SIGN_GEN[M._sign_index(asc_sign)]}" in said


def test_a_day_of_the_month_is_its_machine_card():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    said = " ".join(D.readout(c, "А что будет 20 декабря? Какие события?", now))
    card = next(d for d in c.days if d["den"].startswith("20 декабря"))
    assert said.startswith("20 декабря, воскресенье")
    for hh, mm in re.findall(r"[·⭐☽]\s*20\.12 (\d{2}):(\d{2})", card["tekst"]):
        assert f"в {hh}:{mm}" in said


def test_a_day_out_of_the_30_has_no_data_and_nothing_made_up():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    said = " ".join(D.readout(c, "А 20 января что?", now))
    assert said.startswith("На 20 января у машины по этой карте данных нет")
    facts = D.moment_facts(c, "А 20 января что?", now)
    assert "У МАШИНЫ ДАННЫХ НЕТ" in facts and "ничего не придумывай" in facts


def test_the_week_and_the_month_are_the_machines_unfold():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    week = " ".join(D.readout(c, "Что у меня на неделе?", now))
    assert week.startswith("По машине на неделю") and "Луна по домам корня" in week and "Новолуние 9 декабря" in week
    month = " ".join(D.readout(c, "А на месяц что?", now))
    assert month.startswith("По машине на месяц") and "Узловые дни" in month and "Полнолуние 24 декабря" in month


def test_a_topic_gets_its_houses_hours_from_the_machine():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    facts = D.moment_facts(c, "Как у меня с работой?", now)
    six = next(h for h in c.hours if h["n"] == 6)
    assert "Тема «работа» = 6-й дом" in facts and f"{six['from']}–{six['to']}" in facts


def test_the_times_of_all_30_days_are_labels_of_the_machine():
    c = chart()
    table = c.labels(c.moment + timedelta(minutes=10))
    card = next(d for d in c.days if d["den"].startswith("20 декабря"))
    for hh, mm in re.findall(r"[·⭐☽]\s*20\.12 (\d{2}):(\d{2})", card["tekst"]):
        assert table[f"час {hh}:{mm}"] == f"{hh}:{mm}"
    assert table["дата 20.12"].startswith("20 декабря")


def test_a_named_time_is_found_in_the_machines_table():
    c = chart()
    now = c.moment + timedelta(minutes=10)
    facts = D.moment_facts(c, "Что у меня в семь вечера?", now)
    at = now.astimezone(ZONE).replace(hour=19, minute=0)
    h = D.house_at(D.timeline(c.hours, c.moment, "Europe/Moscow"), at)
    assert f"«в семь вечера» = {at:%d.%m} 19:00: идёт {h['n']}-й дом" in facts
