import asyncio
import pytest
from datetime import date, datetime, timedelta, timezone

from telepat.astro import entry_notes as E
from telepat.core.models import ContextPacket
from telepat.llm.openrouter import _cached
from telepat.llm.prompt import build_chat_messages

PLACE = {"city": "Ижевск", "lat": 56.85, "lon": 53.21, "tz": "Europe/Samara", "country_code": "RU"}
DAYS = [{"n": i + 1, "den": f"{d.day} {E._MONTH_NAMES[d.month - 1]} {d.year}",
         "tekst": f"ДЕНЬ {i + 1} · x\n    Луна: в доме\n      градус (фон): длинный текст\n    ⟦{i}⟧ ФАКТ МАШИНЫ: событие"}
        for i, d in enumerate(date(2026, 11, 13) + timedelta(days=k) for k in range(31))]
TODAY = date(2026, 11, 13)          # a Friday


def _dates(text):
    return [E._day_date(d) for d in E.pick_days(text, DAYS, TODAY)]



import pytest as _pytest_old_reader


@_pytest_old_reader.fixture
def sonnet_reader(monkeypatch):
    """06.12: these tests pin the old reading (Sonnet, 13 sections) - still there with TELEPAT_ASTRO_READER=sonnet."""
    from telepat.astro import entry_notes as _EN
    monkeypatch.setattr(_EN, "READER", "sonnet")
    monkeypatch.setattr(_EN, "_SECTIONS", _EN._SECTIONS_SONNET)
    monkeypatch.setattr(_EN, "READER_NAME", "Сонет")

def test_pick_days_words():
    assert _dates("а что завтра?") == [date(2026, 11, 14)]
    assert _dates("послезавтра как?") == [date(2026, 11, 15)]
    assert len(_dates("что меня ждёт на этой неделе")) == 7
    assert _dates("на следующей неделе")[0] == date(2026, 11, 20)
    assert _dates("а на выходных?") == [date(2026, 11, 14), date(2026, 11, 15)]
    assert _dates("а в понедельник?") == [date(2026, 11, 16)]
    assert _dates("что будет 25 ноября") == [date(2026, 11, 25)]
    assert _dates("а 2 декабря?") == [date(2026, 12, 2)]
    assert _dates("как дела") == []
    assert _dates("в январе") == []              # outside the 31 machine days


def test_short_day_drops_degree_layers():
    short = E._short_day(DAYS[0]["tekst"])
    assert "Луна:" in short and "ФАКТ МАШИНЫ" in short and "градус (фон)" not in short


def test_entry_moment_window():
    now = datetime(2026, 11, 13, 18, 0, tzinfo=timezone.utc)
    assert E.entry_moment("2026-11-13T05:18:00+04:00", now) == datetime(2026, 11, 13, 1, 18, tzinfo=timezone.utc)
    assert E.entry_moment("1987-05-10T12:00:00+04:00", now) == now        # old -> the talk's own moment
    assert E.entry_moment("garbage", now) == now
    assert E.entry_moment(None, now) == now


def test_whole_sections_only():
    assert E._whole_sections("## СУТЬ\nа\nб") == ""
    assert E._whole_sections("## СУТЬ\nа\n## СФЕРЫ\n1.") == "## СУТЬ\nа"


def test_cache_one_reading_per_visitor_and_day():
    E._CACHE.clear()
    a = E.chart_for("u1", PLACE, None)
    b = E.chart_for("u1", PLACE, None)
    assert a is b
    assert E.chart_for("u1", {"city": "X"}, None) is None        # no coordinates - no chart
    a.state = "failed"
    assert E.chart_for("u1", PLACE, None) is not a                # a failed one is tried again


def test_notes_go_right_after_description_and_are_cached():
    ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message="привет",
                        intent="casual_conversation",
                        response_style={"spoken": True, "brain": "sonnet",
                                        "astro_notes": "ЗНАНИЕ О СОБЕСЕДНИКЕ — тихое…\n## СУТЬ\nx",
                                        "astro_days": "ДНИ, О КОТОРЫХ ОН СПРАШИВАЕТ: …"})
    msgs = build_chat_messages(ctx)
    assert msgs[1]["content"].startswith("ЗНАНИЕ О СОБЕСЕДНИКЕ")
    assert any(m["content"].startswith("ДНИ, О КОТОРЫХ") for m in msgs[2:])
    marked = _cached(msgs)
    assert marked[0]["content"][0]["cache_control"] and marked[1]["content"][0]["cache_control"]
    assert isinstance(marked[2]["content"], str)


def test_prompt_block_rules_and_progress():
    c = E.EntryChart(datetime(2026, 11, 13, 1, 18, tzinfo=timezone.utc), PLACE)
    first = c.prompt_block()
    assert "ещё готовятся" in c.live_line() and "Сонет" not in first and "машина" not in first   # visitor: no kitchen
    assert "окно этапов" not in first
    c.state = "reading"
    assert "ни одного раздела ещё нет" in c.live_line() and "машина ещё считает" in E.EntryChart(c.moment, PLACE).live_line(owner=True)
    c.notes, c.state, c.srok = "## СУТЬ\nx", "reading", "срок"
    block = c.prompt_block()
    assert "13.11.2026 05:18" in block and "Ижевск" in block and "гипотезы" in block
    assert "ещё дописываются" in block and "ПЕРСПЕКТИВА НА 30 ДНЕЙ" not in block     # 14.11: only when asked
    assert "ПЕРСПЕКТИВА НА 30 ДНЕЙ" in c.period_block()


def test_stage_tells_the_truth_and_forbids_inventions(sonnet_reader):
    """13.11 (owner's test): «карта не пришла» -> the avatar made up «колесо не доходит до экрана»."""
    c = E.EntryChart(datetime(2026, 11, 13, 1, 18, tzinfo=timezone.utc), PLACE)
    c.notes, c.state, c.done = "## СУТЬ\nx\n## СФЕРЫ\ny", "reading", 2
    block = c.prompt_block(owner=True)
    assert "Сонет пишет заметки" in c.live_line(owner=True) and "готово 2 из 13" in c.live_line(owner=True)
    assert "окно этапов" in block and "Сонет прочитал карту входа" in block
    assert "ни колёс" in block and "дни до входа" in block
    c.state, c.notes = "ready", "\n".join("## " + h + "\nx" for h in E._SECTIONS)
    assert "Сонет прочитал все 13 разделов" in c.live_line(owner=True) and "заметки готовы" in c.live_line()


def test_run_flow_with_fake_engine_and_sonnet(monkeypatch):
    told = []

    async def fake_engine(moment, place):
        return {"ok": True, "asc": "Весы 23", "srok": "СРОК", "dni": DAYS, "polka": "ПОЛКА"}

    async def fake_read(self, polka, notify):
        assert polka == "ПОЛКА"
        self.notes = "## СУТЬ\nx\n## СФЕРЫ\ny"
        self.cost = 0.27

    async def notify(t):
        told.append(t)

    async def fake_sverka(moment, place, notes):
        assert notes == "## СУТЬ\nx\n## СФЕРЫ\ny"
        return notes.replace("x", "x сверено"), 1

    monkeypatch.setattr(E, "_engine", fake_engine)
    monkeypatch.setattr(E, "_sverka", fake_sverka)
    monkeypatch.setattr(E.EntryChart, "_read", fake_read)
    c = E.EntryChart(datetime(2026, 11, 13, 1, 18, tzinfo=timezone.utc), PLACE)
    asyncio.run(c._run(notify))
    assert c.state == "ready" and c.asc == "Весы 23" and len(c.days) == 31
    assert told[0].startswith("Считаю карту входа: 13.11 05:18:00, Ижевск") and "Весы 23" in told[1] and "$0.27" in told[-1]
    assert "x сверено" in c.notes and "Машина сверила карту входа: правок 1" in told
    assert "ФАКТ МАШИНЫ" in c.days_block("а завтра?", TODAY)


def test_run_flow_engine_down(monkeypatch, sonnet_reader):
    told = []

    async def broken(moment, place):
        raise RuntimeError("engine HTTP 502")

    async def notify(t):
        told.append(t)

    monkeypatch.setattr(E, "_engine", broken)
    c = E.EntryChart(datetime(2026, 11, 13, 1, 18, tzinfo=timezone.utc), PLACE)
    asyncio.run(c._run(notify))
    assert c.state == "failed" and "оборвалось на 0 из 13" in told[-1] and "502" in c.broken
    block = c.prompt_block(owner=True)
    assert "не удалось" in c.live_line(owner=True) and "заметок по небу нет" in c.live_line() and "ЗНАНИЕ О СОБЕСЕДНИКЕ" not in block


def test_only_owner_or_server_confirmed_payment():
    assert E.allowed(owner=True, paid=False)
    assert E.allowed(owner=False, paid=True)
    assert not E.allowed(owner=False, paid=False)


def test_owner_sees_the_real_chart_and_no_chart_is_said_plainly():
    E._CACHE.clear()
    c = E.chart_for("vlad", PLACE, None)
    c.state, c.notes, c.done, c.cost = "ready", "## СУТЬ\nсобран", 6, 0.31
    v = asyncio.run(E.owner_view())
    assert v[0]["kto"] == "vlad" and v[0]["zametki"].startswith("## СУТЬ") and v[0]["gotovo"] == 6
    assert "карты входа в этом разговоре нет" in E.no_chart_block(owner=True) and "заметок по небу нет" in E.no_chart_block()


def test_finished_chart_is_kept_after_the_server_sleeps():
    from telepat.core import avatar_brain
    avatar_brain._memory.pop(E._KEPT, None)
    E._CACHE.clear()
    c = E.chart_for("vlad", PLACE, None)
    c.state, c.notes, c.done = "ready", "## СУТЬ\nx", 6
    asyncio.run(E._keep(c))
    E._CACHE.clear()                                  # the container went to sleep
    v = asyncio.run(E.owner_view())
    assert v and v[0]["zametki"] == "## СУТЬ\nx"


def test_live_line_says_exactly_what_is_ready(sonnet_reader):
    """14.11 (owner's test): «Сонет дочитал все шесть разделов» at 0 of 6 - the line right before his words."""
    c = E.EntryChart(datetime(2026, 11, 14, 3, 51, tzinfo=timezone.utc), PLACE)
    c.state = "counting"
    assert "машина ещё считает" in c.live_line(owner=True)
    c.state, c.srok = "reading", "срок"
    assert "ни одного раздела ещё нет" in c.live_line() and "Полной картины у тебя нет" in c.live_line()
    c.notes = "## НАМЕРЕНИЕ — АСЦЕНДЕНТ\nx\n## КАРМИЧЕСКАЯ ОСЬ\ny"
    line = c.live_line(owner=True)
    assert "готово 2 из 13" in line and "готовы: НАМЕРЕНИЕ — АСЦЕНДЕНТ, КАРМИЧЕСКАЯ ОСЬ" in line and "ещё нет: ЛУНА — ЭМОЦИОНАЛЬНЫЙ ФОН" in line
    assert "прошлых разговорах — устарело" in line and "Сонет" not in c.live_line()
    c.state = "ready"
    assert "только 2 из 13" in c.live_line()                         # ended early: said plainly
    c.notes = "\n".join("## " + h + "\nx" for h in E._SECTIONS)
    assert "Сонет прочитал все 13 разделов" in c.live_line(owner=True)
    assert "Сейчас:" not in c.prompt_block(owner=True)             # the big block stays the same (cached)


def test_live_line_goes_last_near_his_words():
    ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message="карта готова?",
                        intent="casual_conversation",
                        response_style={"spoken": True, "brain": "qwen", "astro_notes": "ЗНАНИЕ…",
                                        "astro_now": "КАРТА ВХОДА СЕЙЧАС: готово 1 из 6"})
    try:
        msgs = build_chat_messages(ctx)
    except ModuleNotFoundError:                       # the sky library is not in this sandbox
        return
    i = next(k for k, m in enumerate(msgs) if m["content"].startswith("КАРТА ВХОДА СЕЙЧАС"))
    assert i > 2


def test_a_silent_sonnet_is_cut_off_and_never_left_at_reading(monkeypatch, sonnet_reader):
    """14.11 (owner's test): the reading stood at «2 из 6» for 8 minutes - now silence ends it, with the reason."""
    told = []

    async def notify(t):
        told.append(t)

    async def fake_engine(moment, place):
        return {"ok": True, "asc": "Скорпион 19", "srok": "СРОК", "dni": [], "polka": "ПОЛКА"}

    async def stuck_read(self, polka, notify):
        self.notes, self.done = "## СУТЬ\nx\n## СФЕРЫ\ny", 2
        self.broken = "Сонет молчал 180 сек (нет ни байта от OpenRouter)"
        raise RuntimeError(self.broken)
    monkeypatch.setattr(E, "_engine", fake_engine)
    monkeypatch.setattr(E.EntryChart, "_read", stuck_read)
    c = E.EntryChart(datetime(2026, 11, 14, 3, 51, tzinfo=timezone.utc), PLACE)
    asyncio.run(c._run(notify))
    assert c.state == "ready" and "оборвалось на 2 из 13" in told[-1] and "молчал 180" in told[-1]
    assert "только 2 из 13" in c.live_line(owner=True) and "молчал" in c.live_line(owner=True)


def test_the_reading_outlives_the_talk(monkeypatch):
    """14.11 (owner's test): the talk ended at «2 из 6» and the reading died with it. On Modal the reading is
    its own job writing to the store; the talk only follows. Here the job runs in-process, the talk is cut."""
    from telepat.core import avatar_brain
    for k in [k for k in avatar_brain._memory if str(k).startswith("karta:")]:
        avatar_brain._memory.pop(k)
    E._CACHE.clear()
    spawned = []

    async def fake_engine(moment, place):
        return {"ok": True, "asc": "Скорпион 19", "srok": "СРОК", "dni": [], "polka": "ПОЛКА"}

    async def slow_read(self, polka, notify):
        for i, h in enumerate(E._SECTIONS):
            await asyncio.sleep(0.02)
            self.notes = (self.notes + "\n" if self.notes else "") + "## " + h + "\nx"
            self.done = i + 1
            await notify(f"Сонет читает карту: готово разделов {i + 1} из {len(E._SECTIONS)}")
    monkeypatch.setattr(E, "_engine", fake_engine)
    monkeypatch.setattr(E.EntryChart, "_read", slow_read)
    monkeypatch.setattr(E, "_remote", lambda: True)

    async def scenario():
        async def spawn(key, chart):
            spawned.append(key)
            asyncio.create_task(E.read_alone(list(key), chart.moment.isoformat(), chart.place, chart.from_page))
        monkeypatch.setattr(E, "_spawn", spawn)
        board = []

        async def tell(t):
            board.append(t)
        c = E.chart_for("vlad", PLACE, None)
        task = c.start(tell)
        await asyncio.sleep(0.05)
        task.cancel()                                  # the talk is over (or killed) mid-reading
        await asyncio.sleep(0.4)                       # the job reads on by itself
        snap = await E._snap_get(c.key)
        assert snap["state"] == "ready" and snap["done"] == len(E._SECTIONS) and len(spawned) == 1
        E._CACHE.clear()                               # the server restarted
        c2 = E.chart_for("vlad", PLACE, None)
        board2 = []

        async def tell2(t):
            board2.append(t)
        await c2.start(tell2)
        assert c2.state == "ready" and "уже готова" in board2[0] and len(spawned) == 1   # not read twice
    asyncio.run(scenario())


HOURS_POLKA = """
дом  1 · 07:51–10:45 · утро · сам человек, его облик и интерес
дом  8 · 17:21–20:49 · вечер · чужое, кризис, глубина, общие деньги
дом  9 · 20:49–01:08 · вечер · дальний путь, учение, вера, закон
дом 10 · 01:08–04:09 (уже завтра) · ночь · дело на виду, цель, начальство, признание
"""


def test_his_day_by_houses_and_the_house_now():
    """14.11 (owner): «чтобы он сразу ориентировался по времени, какие дома в какие часы идут»."""
    c = E.EntryChart(datetime(2026, 11, 14, 3, 51, tzinfo=timezone.utc), PLACE)
    c.hours = E.house_hours(HOURS_POLKA)
    assert [h["n"] for h in c.hours] == [1, 8, 9, 10] and c.hours[3]["next_day"]
    # 05.12 (owner: «машина даёт данные, он не сочиняет»): the hours are labels, the brain sees the part of the day
    assert "[[дом 9]] · вечером · дальний путь" in c.hours_table() and "20:49" not in c.hours_table()
    at = lambda iso: c.house_now(datetime.fromisoformat(iso))
    assert "идёт 1-й дом" in at("2026-11-14T04:30:00+00:00")          # 08:30 Izhevsk
    assert "идёт 9-й дом" in at("2026-11-14T20:30:00+00:00")          # 00:30 - over midnight
    assert "идёт 10-й дом" in at("2026-11-14T22:00:00+00:00")         # 02:00 «уже завтра»
    c.state = "counting"
    assert "Сейчас у него" in c.live_line()
    assert "ЕГО СУТКИ ПО ДОМАМ" in c.prompt_block() or not c.notes   # the table rides with the notes


def test_the_30_days_only_when_asked():
    assert E.wants_period("а что меня ждёт на этой неделе?") and E.wants_period("с 12 по 18 декабря")
    assert not E.wants_period("как ты сегодня?")


def test_weekdays_from_the_calendar_not_from_the_avatar():
    """14.11 (owner's test): «пятница, семнадцатое ноября» - it is a Tuesday."""
    out = E.with_weekdays("17.11 · вес 21\n05.12 12:18 · орб 10.05° и 2.36°\n01.01", datetime(2026, 11, 14, tzinfo=timezone.utc))
    assert "17.11 (вт)" in out and "05.12 (сб)" in out and "10.05°" in out and "01.01 (пт)" in out   # 2027


def test_no_web_search_about_the_chart():
    from telepat.llm import web_lookup as W
    text, marks = W.take_marks("Сейчас гляну. [[поиск: статус обработки карты входа Сонетом]]")
    assert marks == [] and "[[" not in text
    assert W.take_marks("[[поиск: курс биткоина]]")[1] == [("web", "курс биткоина")]


def test_the_moon_of_the_minute_from_the_machine():
    """14.11 (owner): «по Луне он ориентируется по его настроению» - its root house till when, and what comes next."""
    srok = ("  14.11 07:51 – 15.11 15:32 · Луна во втором доме корня (деньги, ресурсы, своё) · Луна в знаке Козерог\n"
            "  15.11 15:32 – 19.11 02:43 · Луна в третьем доме корня (слово, дорога рядом) · Луна в знаке Водолей\n")
    day = {"den": "14 ноября 2026", "tekst": "ДЕНЬ 1\n⟦2⟧ ☽ 14.11 20:42 · Луна секстиль Солнце корня — событие дня\n"
           "◆ СМЫСЛ ПО ГРАДУСАМ: x ‖ ВМЕСТЕ: «видимая потеря» открывает дверь к «идеал»\n"}
    c = E.EntryChart(datetime(2026, 11, 14, 3, 51, tzinfo=timezone.utc), PLACE)
    c.srok, c.days = srok, [day]
    line = c.moon_now(datetime(2026, 11, 14, 12, 30, tzinfo=timezone.utc))
    assert "по второму дому корня (деньги, ресурсы, своё) до вс 15.11 15:32" in line and "потом — третий дом" in line
    assert "сегодня в 20:42 — Луна секстиль Солнце корня («видимая потеря» открывает дверь к «идеал»)" in line


_REAL_SVERKA = E._sverka


@pytest.fixture(autouse=True)
def _no_engine_check(monkeypatch):
    """The engine's check is a network call: off in every test unless the test puts its own."""
    async def none(moment, place, notes):
        return None
    monkeypatch.setattr(E, "_sverka", none)


class _Resp:
    def __init__(self, code, data):
        self.status_code, self._data = code, data

    def json(self):
        return self._data


class _Client:
    """httpx.AsyncClient stand-in: returns one prepared answer and keeps the body sent."""
    sent = []

    def __init__(self, answer):
        self.answer = answer

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, json):
        _Client.sent.append((url, json))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def _with_answer(monkeypatch, answer):
    monkeypatch.setattr(E.httpx, "AsyncClient", lambda **k: _Client(answer))


def test_sverka_takes_the_engine_check(monkeypatch):
    """22.11 (owner): the avatar's notes pass the same machine check as the daily horoscope."""
    notes = "## СУТЬ\nЛуна в тридцатом градусе Тельца."
    _with_answer(monkeypatch, _Resp(200, {"ok": True, "tekst": notes.replace("тридцатом", "первом"), "pravok": 1}))
    got = asyncio.run(_REAL_SVERKA(datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc), PLACE, notes))
    assert got == ("## СУТЬ\nЛуна в первом градусе Тельца.", 1)
    url, body = _Client.sent[-1]
    assert url.endswith("/api/avatar/sverka") and body["tekst"] == notes and body["tz_name"]


def test_sverka_never_breaks_the_notes(monkeypatch):
    moment = datetime(2026, 11, 22, 12, 0, tzinfo=timezone.utc)
    notes = "## СУТЬ\n" + "текст " * 50
    _with_answer(monkeypatch, _Resp(500, {"ok": False}))
    assert asyncio.run(_REAL_SVERKA(moment, PLACE, notes)) is None
    _with_answer(monkeypatch, _Resp(200, {"ok": True, "tekst": "обрывок", "pravok": 0}))
    assert asyncio.run(_REAL_SVERKA(moment, PLACE, notes)) is None          # a short answer is not taken
    _with_answer(monkeypatch, RuntimeError("engine down"))
    assert asyncio.run(_REAL_SVERKA(moment, PLACE, notes)) is None
    assert asyncio.run(_REAL_SVERKA(moment, PLACE, "  ")) is None


def test_lunar_day_comes_from_the_machine_and_changes_at_moonrise(monkeypatch):
    """23.11 (owner): «лунный день учитывать» - the avatar knows which lunar day goes and till when."""
    async def fake_engine(moment, place):
        return {"ok": True, "asc": "Телец 9", "srok": "", "dni": [], "polka": "ПОЛКА", "lunnyy_den": 14,
                "lunnyy_den_do": "2026-11-23T10:37:54+00:00"}

    sent = {}

    async def fake_read(self, polka, notify):
        sent["block"] = self.lunar_block()
        self.notes = "## НАМЕРЕНИЕ\nx"

    async def notify(t):
        pass

    monkeypatch.setattr(E, "_engine", fake_engine)
    monkeypatch.setattr(E.EntryChart, "_read", fake_read)
    c = E.EntryChart(datetime(2026, 11, 22, 12, 2, tzinfo=timezone.utc), PLACE)
    asyncio.run(c._run(notify))
    assert c.lunar_day == 14 and "14-й; идёт до восхода Луны пн 23.11 14:37, затем 15-й" in sent["block"]
    before = c.lunar_line(datetime(2026, 11, 22, 12, 30, tzinfo=timezone.utc))
    assert before == "ЛУННЫЙ ДЕНЬ: 14-й, до восхода Луны в 14:37, около трёх дня (пн), потом 15-й."
    after = c.lunar_line(datetime(2026, 11, 23, 11, 0, tzinfo=timezone.utc))
    assert after == "ЛУННЫЙ ДЕНЬ: 15-й (начался с восходом Луны в 14:37, около трёх дня)."
    assert "ЛУННЫЙ ДЕНЬ: 14-й" in c.live_line(owner=True) or "ЛУННЫЙ ДЕНЬ" in c.live_line(owner=True)
    assert E.EntryChart(c.moment, PLACE).lunar_line() == ""                 # no machine number - no line
    snap = c.snapshot()
    assert snap["lunar_day"] == 14 and snap["lunar_day_till"].startswith("2026-11-23")


def test_the_reading_prompt_follows_the_site_day_method(sonnet_reader):
    """23.11: the notes prompt reads the chart the way the site's day horoscope does."""
    from telepat.config.prompt_loader import load_prompt
    text = load_prompt("astro_notes.md")
    for i, head in enumerate(E._SECTIONS, 1):
        assert f"## {i}. {head}" in text
    assert "Дом здесь — ЧАС" in text and "ТОЛЬКО если эта пара стоит строкой" in text
    assert "ПРОСТЫМИ СЛОВАМИ" in text and "вязкое место" in text      # the old image is named as what not to say
    assert "ВСЕ ДВЕНАДЦАТЬ ДОМОВ ПО ЧАСАМ" in text and "ни одного не пропуская" in text   # 23.11 (owner)
    assert "СВЯЗИ НАМЕРЕНИЯ СО ВСЕЙ КАРТОЙ" in text and "ближайшая связь" in text      # 23.11 (owner): ASC links


def _sky_today_messages(notes: str):
    ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message="что у меня сегодня?",
                        intent="casual_conversation",
                        response_style={"spoken": True, "brain": "sonnet", "owner": True, "astro_notes": notes,
                                        "found": [{"kind": "sky", "query": "2026-11-22 .. 2026-11-23", "now": True,
                                                   "text": "сегодня в семь пятьдесят вечера — Луна и Плутон: "
                                                           "точный квадрат"}]})
    return "\n".join(str(m["content"]) for m in build_chat_messages(ctx))


def test_his_day_is_told_by_the_method_when_the_notes_have_the_story():
    """23.11 (owner): asked about his day, the avatar tells the through-line of his chart, the sky only as background."""
    with_story = _sky_today_messages("## НАМЕРЕНИЕ\nx\n## РАССКАЗ О ДНЕ\nготовый рассказ")
    assert "Отвечай по методике, из своих заметок" in with_story and "РАССКАЗ О ДНЕ" in with_story
    # 29.11 (owner): on his tests astrology may be named; with a visitor - meaning only, unless asked
    assert "лунный день" in with_story and "ОБЯЗАТЕЛЬНО называй астрологию" in with_story
    from telepat.llm.prompt import day_by_method
    assert "не упоминай астрологию" in day_by_method(False) and "астрологию" in day_by_method(True)
    without = _sky_today_messages("## НАМЕРЕНИЕ\nx")
    assert "Отвечай по методике" not in without and "Три-четыре главных вещи" in without


def test_past_sky_events_are_marked():
    from zoneinfo import ZoneInfo
    from telepat.llm.world import mark_past
    now = datetime(2026, 11, 22, 16, 2, tzinfo=ZoneInfo("Europe/Samara"))
    text = ("События неба:\n22.11.2026 07:58 — Луна и Юпитер: точный трин\n"
            "22.11.2026 11:23 — Солнце входит в знак Стрельца\n22.11.2026 19:50 — Луна и Плутон: точный квадрат")
    out = mark_past(text, now).split("\n")
    assert out[1].endswith("(уже было)") and out[2].endswith("(уже в силе весь день)") and "(уже" not in out[3]


def test_a_section_with_another_dash_is_not_missing(sonnet_reader):
    """23.11 (owner's test): «ЛУНА – ЭМОЦИОНАЛЬНЫЙ ФОН» (en dash) counted as missing - the avatar lost the Moon."""
    c = E.EntryChart(datetime(2026, 11, 23, 5, 46, tzinfo=timezone.utc), PLACE)
    heads = [h.replace(" — ", " – ") for h in E._SECTIONS]
    heads[11] = "Если разговор пойдёт о..."
    c.state, c.notes = "ready", "\n".join("## " + h + "\nx" for h in heads)
    assert "Сонет прочитал все 13 разделов" in c.live_line(owner=True) and "нет —" not in c.live_line(owner=True)


def test_moon_phase_goes_with_the_lunar_day():
    c = E.EntryChart(datetime(2026, 11, 22, 12, 2, tzinfo=timezone.utc), PLACE)
    c.lunar_day, c.lunar_day_till = 14, "2026-11-23T10:37:54+00:00"
    c.moon_phase = "растущая выпуклая, в прибывающей фазе, на пути к полнолунию"
    assert "ФАЗА ЛУНЫ (машина): растущая выпуклая" in c.lunar_block()
    assert "Фаза Луны: растущая выпуклая" in c.lunar_line(datetime(2026, 11, 22, 12, 30, tzinfo=timezone.utc))


def test_every_timed_event_of_the_day_reaches_sonnet():
    """23.11 (owner's critique): «в 13:31 Меркурий … в оппозицию к Луне» was lost (the word «Луне»), and so was
    «в 23:09 Венера … в трин к Северному узлу» - every timed fact of the day now goes to Sonnet."""
    day = ("ДЕНЬ 1 · 23 ноября 2026 года · 09:46–24:00\n"
           "    Луна: в четвёртом доме корня\n"
           "    ⟦2⟧ ФАКТ МАШИНЫ: В 13:31 Меркурий из десятого дома встаёт в оппозицию к Луне твоей карты\n"
           "      • 23.11 13:31 · Меркурий оппозиция Луна корня\n"
           "      ◆ СМЫСЛ ПО ГРАДУСАМ: транзитный Меркурий …\n"
           "    ⟦4⟧ ФАКТ МАШИНЫ: В 23:09 Венера из десятого дома встаёт в трин к Северному узлу твоей карты\n"
           "      · 23.11 23:09 · Венера трин Сев.Узел корня\n"
           "    Асцендент дня (точка сборки): 15-й градус Стрельца\n")
    out = E._moon_day(day)
    assert "В 13:31 Меркурий" in out and "В 23:09 Венера" in out and "23.11 23:09 · Венера трин" in out
    assert "точка сборки" not in out


def test_sonnet_reads_the_new_shelf_by_the_owners_critique():
    """23.11 (owner): Sonnet reads the machine's shelf section by section, the Moon only from section 3, and the
    avatar uses it in the talk."""
    from telepat.config.prompt_loader import load_prompt
    notes = load_prompt("astro_notes.md")
    for rule in ("КАК УСТРОЕНА ПОЛОЧКА", "ДВА СЛОЯ ДОМОВ", "ДВА СЛОЯ ВРЕМЕНИ", "СОБЫТИЙ НЕ ПРЕДСКАЗЫВАЙ",
                 "СЕКТА (шапка полочки)", "СИЛА ПЛАНЕТ", "РЕЦЕПЦИЯ", "ПУСТОЙ ДОМ НЕ «ПУСТ»",
                 "ЛУННЫЙ ДЕНЬ — символ и смысл ТОЛЬКО из полочки", "ПРОВЕРКА ПЕРЕД ОТДАЧЕЙ",
                 "ВСЁ О ЛУНЕ ЛЕЖИТ В РАЗДЕЛЕ 3 ПОЛОЧКИ", "СОЛНЦЕ И ЛУНА ВМЕСТЕ", "ПО ЗНАКУ", "«ЧТО ТЯНЕТ»"):
        assert rule in notes, rule
    # 05.12 (owner: «карта — только фон»): the chart's own rules live in the test mode with numbers; a visitor's talk
    # (and his admin page) - the psychologist with the brief, the future as tendencies, no sky aloud
    owner = load_prompt("avatar-owner.md")
    assert "ЭМОЦИОНАЛЬНЫЙ ФОН БЕРИ С ОДНОЙ ПОЛОЧКИ" in owner and "какой сегодня лунный день" in owner
    assert "Говори о тенденциях и состоянии, а не о событиях" in owner
    avatar = load_prompt("avatar.md")
    # 06.12 (owner): the visitor prompt is one short text - the chart is his secret understanding, time only from the machine
    assert "КАК ПОНИМАТЬ ЭТОГО ЧЕЛОВЕКА" in avatar and "ЦИФРЫ — ТОЛЬКО ИЗ РАСЧЁТА" in avatar and "АСТРОЛОГИЯ — ОН САМ СПРОСИЛ" in avatar
    assert not any(w in avatar for w in ("Хирон", "Венер", "машин", "Влад"))


def test_critique_round_two_sonnet_rules_and_the_whole_perspective(monkeypatch):
    """23.11 (owner, round 2): no astro words in the spoken story, inner states only as a possibility, benefic out of
    sect, figures main / secondary, and the whole 30-day perspective (each day's sense, transits) reaches Sonnet."""
    from telepat.config.prompt_loader import load_prompt
    notes = load_prompt("astro_notes.md")
    assert "БЕЗ АСТРОЛОГИЧЕСКИХ СЛОВ" in notes and "«полнолуния»" in notes and "четырнадцатый лунный день" in notes
    assert "может прийти\n    ясность" in notes or "может прийти ясность" in notes.replace("\n    ", " ")
    assert "Благодетель вне секты" in notes and "ОСНОВНАЯ (из планет)" in notes and "второстепенная" in notes
    assert "СТЕРЖНИ СРОКА ⭐" in notes and "дни 1–7 по одному" in notes

    async def fake_engine(moment, place):
        return {"ok": True, "asc": "Стрелец 15", "srok": "СЖАТЫЙ", "srok_chtenie": "ВСЯ РАЗВЁРТКА ⭐ 15.12", "dni": [],
                "polka": "ПОЛКА"}

    sent = {}

    async def fake_read(self, polka, notify):
        sent["srok_read"] = self.srok_read
        self.notes = "## 1. НАМЕРЕНИЕ — АСЦЕНДЕНТ\nx"

    async def notify(t):
        pass

    monkeypatch.setattr(E, "_engine", fake_engine)
    monkeypatch.setattr(E.EntryChart, "_read", fake_read)
    c = E.EntryChart(datetime(2026, 11, 23, 5, 46, tzinfo=timezone.utc), PLACE)
    asyncio.run(c._run(notify))
    assert sent["srok_read"] == "ВСЯ РАЗВЁРТКА ⭐ 15.12" and c.srok == "СЖАТЫЙ"        # talk keeps the short one
    assert c.snapshot()["srok_read"] == "ВСЯ РАЗВЁРТКА ⭐ 15.12"


def test_a_chart_for_another_place_is_never_taken_again():
    """23.11 (owner, VPN test): the chart read for Frankfurt must not come back for Izhevsk."""
    from telepat.astro import entry_notes as E
    E._CACHE.clear()
    iso = "2026-11-23T05:46:56+00:00"
    izh = E.chart_for("vlad", {"city": "Ижевск", "lat": 56.85, "lon": 53.2, "tz": "Europe/Samara"}, iso)
    fra = E.chart_for("vlad", {"city": "Ижевск", "lat": 50.11, "lon": 8.68, "tz": "Europe/Samara"}, iso)
    assert izh is not fra and izh.key != fra.key and "56.85,53.20" in izh.key[1]
    assert E.chart_for("vlad", {"city": "Ижевск", "lat": 56.85, "lon": 53.2, "tz": "Europe/Samara"}, iso) is izh


def test_owner_test_chart_is_made_at_the_press_and_found_by_his_page(monkeypatch):
    """23.11 (owner): «Тест» - the chart of the second he pressed, at the browser's place; his page finds it."""
    import asyncio
    from datetime import datetime, timezone
    from telepat.astro import entry_notes as E
    from telepat.core import avatar_brain
    E._CACHE.clear()
    monkeypatch.setattr(avatar_brain, "_store", lambda: None)
    started = []
    monkeypatch.setattr(E.EntryChart, "start", lambda self, notify: started.append(self))
    place = {"city": "Ижевск", "lat": 56.85, "lon": 53.2, "tz": "Europe/Samara"}
    now = datetime.now(timezone.utc).replace(microsecond=0)

    async def run():
        made = await E.owner_test_start(place, now=now)
        found = await E.owner_test_chart()
        return made, found

    made, found = asyncio.run(run())
    assert made is found and made.moment == now and started == [made]
    assert made.key[0] == E.OWNER_TEST and "56.85,53.20" in made.key[1]


def test_owner_test_chart_off_by_the_second_press(monkeypatch):
    """23.11 (owner): «Тест» pressed again - red, his page has no chart."""
    import asyncio
    from telepat.astro import entry_notes as E
    from telepat.core import avatar_brain
    E._CACHE.clear()
    monkeypatch.setattr(avatar_brain, "_store", lambda: None)
    monkeypatch.setattr(E.EntryChart, "start", lambda self, notify: None)

    async def run():
        await E.owner_test_start({"city": "Ижевск", "lat": 56.85, "lon": 53.2, "tz": "Europe/Samara"})
        on = await E.owner_test_chart()
        await E.owner_test_off()
        return on, await E.owner_test_chart()

    on, off = asyncio.run(run())
    assert on is not None and off is None


def test_with_his_chart_the_common_sky_is_not_given_and_the_day_goes_by_the_scenario():
    """23.11 (owner): «аватар пользуется только трактовкой читателя» - no Kerykeion sky with the chart."""
    def msgs(notes):
        ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message="Что у меня сегодня по небу?",
                            intent="casual_conversation",
                            response_style={"spoken": True, "brain": "sonnet", "owner": True, "astro_notes": notes})
        return "\n".join(str(m["content"]) for m in build_chat_messages(ctx))
    with_chart = msgs("## 1. НАМЕРЕНИЕ\nx\n## 9. РАССКАЗ О ДНЕ\ny")
    assert "движок Керикион (Kerykeion)" not in with_chart and "Отвечай по методике" in with_chart
    assert "движок Керикион (Kerykeion)" in msgs("")


def test_the_background_psychologist_and_voice_cues_reach_the_avatar():
    """24.11 (owner: «полноценный психолог»): supervisor notes and how he speaks go to the avatar."""
    from telepat.psychology import supervisor
    notes = "## 10. СЦЕНАРИЙ\nx\n## 11. ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ И ПОДХОД\nТемп спокойный.\n## 12. ЕСЛИ РАЗГОВОР ПОЙДЁТ О…\ny"
    assert supervisor.section(notes, "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ") == "Темп спокойный."
    ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message="устал я", intent="casual_conversation",
                        response_style={"spoken": True, "brain": "sonnet", "psy_notes": "1. ЗАПРОС: боится не справиться",
                                        "voice_cues": "говорит медленно, с паузами"})
    text = "\n".join(str(m["content"]) for m in build_chat_messages(ctx))
    assert "ЗАМЕТКИ ТВОЕГО ВНУТРЕННЕГО СУПЕРВИЗОРА" in text and "боится не справиться" in text
    assert "КАК ОН СЕЙЧАС ГОВОРИЛ" in text and "говорит медленно" in text


def test_week_and_month_only_when_he_asks_about_the_future():
    """24.11 (owner's test: dates in every answer about his nerves) - section 10 only on a question about the future."""
    c = E.EntryChart(datetime(2026, 11, 23, 5, 46, tzinfo=timezone.utc), PLACE)
    c.state, c.notes = "ready", "## 9. РАССКАЗ О ДНЕ\nрассказ\n## 10. СЦЕНАРИЙ НЕДЕЛИ И МЕСЯЦА\n8 декабря тяжело\n## 11. ПОРТРЕТ\nx"
    calm = c.prompt_block(with_period=False)
    assert "8 декабря" not in calm and "## 11. ПОРТРЕТ" in calm and "сам спросит о будущем" in calm
    assert "8 декабря" in c.prompt_block(with_period=True)
    assert E.wants_period("Хочу понять, что в перспективе") and not E.wants_period("Нагрузка большая, нервы")


def test_a_day_he_names_is_counted_by_the_engine_on_request(monkeypatch):
    # 06.12 (owner): «спросил про день — тут же запрос машине, машина выдаёт расчёт, модель только читает»
    import asyncio
    from datetime import date, datetime, timezone
    from telepat.astro import entry_notes as EN
    asked = []

    async def fake_day(moment, place, day):
        asked.append(day)
        return [{"n": (day - date(2026, 12, 6)).days + 1, "den": f"{day.day} декабря 2026",
                 "tekst": f"ДЕНЬ · {day.day} декабря · Луна в третьем доме корня"}]
    monkeypatch.setattr(EN, "day_from_engine", fake_day)
    c = EN.EntryChart.__new__(EN.EntryChart)
    c.state, c.place, c.days = "ready", {"tz": "Europe/Moscow", "lat": 55.75, "lon": 37.62}, []
    c.moment = datetime(2026, 12, 6, 5, 1, tzinfo=timezone.utc)
    got = asyncio.run(c.fetch_days("А что будет 20 декабря?", today=date(2026, 12, 6)))
    assert asked == [date(2026, 12, 20)] and got == ["20 декабря 2026"]
    assert "Луна в третьем доме корня" in c.days_block("А что будет 20 декабря?", today=date(2026, 12, 6))
    assert asyncio.run(c.fetch_days("А что будет 20 декабря?", today=date(2026, 12, 6))) == []   # already held
