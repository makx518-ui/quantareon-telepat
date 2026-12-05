"""05.12 (owner): «все цифры машинные — опора у мозга только машинная; где нужен точный момент, машина подставляет его
в эту же секунду».

The brain never counts time itself. Every turn the server reads the machine's table of his day (the hours of the 12
houses, the lunar day, the new and full Moons, the positions) for this very minute and gives the brain ready facts:
which house goes now and how long it has left, what comes next and in which part of the day. When he names a moment
(«в семь вечера», «завтра утром», «9 декабря», «новолуние», «асцендент», «какой дом»), the server finds that moment in
the machine's table at once. For Влад (tests) the machine's own numbers are read aloud first - the brain then adds only
the sense; a visitor hears no numbers at all.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from telepat.astro import machine_numbers as M

_WD = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")
_WD_ACC = ("в понедельник", "во вторник", "в среду", "в четверг", "в пятницу", "в субботу", "в воскресенье")
_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября",
           "декабря"]


# ── the machine's table of his day, as moments
def timeline(hours: list, entry: datetime, tz: str | None) -> list[dict]:
    """The 12 houses of the chart's day as real moments (from the entry on, in order)."""
    zone = ZoneInfo(tz or "Europe/Samara")
    base = entry.astimezone(zone).date()
    out, prev = [], None
    for h in hours or []:
        try:
            fh, fm = (int(x) for x in str(h["from"]).split(":")[:2])
            th, tm = (int(x) for x in str(h["to"]).split(":")[:2])
        except (KeyError, ValueError):
            continue
        start = datetime.combine(base + timedelta(days=1 if h.get("next_day") else 0), time(fh, fm), zone)
        if prev is not None and start < prev:
            start += timedelta(days=1)
        end = datetime.combine(start.date(), time(th, tm), zone)
        if end <= start:
            end += timedelta(days=1)
        out.append({"n": int(h["n"]), "theme": str(h.get("theme") or ""), "start": start, "end": end})
        prev = start
    return out


def part_of_day(dt: datetime) -> str:
    h = dt.hour
    return ("ночь" if h < 5 else "утро" if h < 12 else "день" if h < 17 else "вечер" if h < 22 else "поздний вечер")


def when_words(dt: datetime, now: datetime) -> str:
    """«сегодня вечером», «этой ночью», «завтра утром», «в среду рано утром» - the brain's words for a moment."""
    days = (dt.date() - now.date()).days
    part = part_of_day(dt)
    word = {"ночь": "ночью", "утро": "утром", "день": "днём", "вечер": "вечером", "поздний вечер": "поздно вечером"}[part]
    if part == "утро" and dt.hour < 8:
        word = "рано утром"
    if days == 0:
        return "сегодня " + word
    if days == 1 and part == "ночь" and now.hour >= 17:
        return "этой ночью"
    if days == 1:
        return "завтра " + word
    return f"{_WD_ACC[dt.weekday()]} ({dt.day} {_MONTHS[dt.month - 1]}) {word}"


def _left(minutes: int) -> str:
    h, m = divmod(max(0, minutes), 60)
    return (f"{h} ч {m} мин" if h and m else f"{h} ч" if h else f"{m} мин")


def house_at(line: list[dict], moment: datetime) -> dict | None:
    for h in line:
        if h["start"] <= moment < h["end"]:
            return h
    return None


_LUNATION = re.compile(r"^\s*(\d{2})\.(\d{2}) (\d{2}):(\d{2}) · (новолуние|полнолуние) · Луна ([^·\[]+?)\s*(?:\[[^\]]*\])?\s*· "
                       r"(\S+) дом корня \(([^)]*)\)", re.M)
_ORD_WORD = {"первый": 1, "второй": 2, "третий": 3, "четвёртый": 4, "четвертый": 4, "пятый": 5, "шестой": 6,
             "седьмой": 7, "восьмой": 8, "девятый": 9, "десятый": 10, "одиннадцатый": 11, "двенадцатый": 12}


_SIGN_PREP = ["Овне", "Тельце", "Близнецах", "Раке", "Льве", "Деве", "Весах", "Скорпионе", "Стрельце", "Козероге",
              "Водолее", "Рыбах"]
_ORD_PREP = {"первом": 1, "втором": 2, "третьем": 3, "четвёртом": 4, "четвертом": 4, "пятом": 5, "шестом": 6,
             "седьмом": 7, "восьмом": 8, "девятом": 9, "десятом": 10, "одиннадцатом": 11, "двенадцатом": 12}


def lunations(srok: str, entry: datetime, tz: str | None) -> list[dict]:
    """The machine's new and full Moons of the chart's 30 days (its section «НОВОЛУНИЯ И ПОЛНОЛУНИЯ СРОКА»)."""
    zone = ZoneInfo(tz or "Europe/Samara")
    start = entry.astimezone(zone)
    out = []
    for d, mo, hh, mm, kind, where, house, theme in _LUNATION.findall(srok or ""):
        year = start.year + (1 if int(mo) < start.month - 1 else 0)
        try:
            at = datetime(year, int(mo), int(d), int(hh), int(mm), tzinfo=zone)
        except ValueError:
            continue
        sign = re.sub(r"[\d°'\"]+", "", where).strip()
        idx = M._sign_index(sign)
        sign = _SIGN_PREP[idx] if idx is not None else sign
        out.append({"kind": kind, "at": at, "sign": sign, "house": _ORD_WORD.get(house.lower()), "theme": theme})
    return out


# ── every turn: the brain's ready facts of this minute
def part_word(dt: datetime) -> str:
    return {"ночь": "ночью", "утро": "утром", "день": "днём", "вечер": "вечером", "поздний вечер": "поздно вечером"}[
        part_of_day(dt)]


def events_ahead(chart, now: datetime) -> list[dict]:
    """The next new and full Moon of the chart's 30 days (one of each)."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    out, kinds = [], set()
    for e in lunations(chart.srok, chart.moment, tz):
        if e["at"] >= now and e["kind"] not in kinds:
            kinds.add(e["kind"])
            out.append(e)
    return out


def brain_block(chart, now: datetime | None = None) -> str:
    """What the brain knows of his day right now - counted from the machine's table; every number is a label (the
    voice says the machine's value in its place), so the brain has nothing to count and nothing to make up."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    zone = ZoneInfo(tz)
    now = (now or datetime.now(timezone.utc)).astimezone(zone)
    line = timeline(chart.hours, chart.moment, tz)
    if not line:
        return ""
    rows = [f"ПОЛОЖЕНИЕ СЕЙЧАС — посчитано на эту минуту. Сам время не считай и не сравнивай: всё про часы, дома и "
            f"Луну бери только отсюда, числа вслух — только метками. Сейчас у него [[сейчас]] ({part_of_day(now)}, "
            f"{_WD[now.weekday()]})."]
    cur = house_at(line, now)
    if cur is None:
        rows.append("Сутки этой карты (от входа) уже прошли — о часах его дня по ней не говори.")
    else:
        rows.append(f"Идёт [[дом сейчас]] — {cur['theme']}; сменится [[дом {cur['n']} до]], "
                    f"{when_words(cur['end'], now)}.")
        nxt = [h for h in line if h["start"] >= cur["end"]]
        if nxt:
            rows.append("Дальше по его суткам: " + "; ".join(
                f"[[дом {h['n']}]] — {h['theme']} — {when_words(h['start'], now)}" for h in nxt)
                + f". Сутки карты кончаются {when_words(line[-1]['end'], now)}.")
    if chart.lunar_day:
        rows.append("Лунный день: [[лунный день]].")
    for e in events_ahead(chart, now):
        rows.append(f"Ближайшее {e['kind']}: [[{e['kind']}]] — {when_words(e['at'], now)}: {e['theme']}.")
    rows.append("Говори это смыслом и частями суток («сейчас», «ближе к вечеру», «ночью», «завтра утром»).")
    return "\n".join(rows)


def lunar_words(chart, now: datetime) -> str:
    try:
        n = int(chart.lunar_day)
    except (TypeError, ValueError):
        return ""
    zone = now.tzinfo
    try:
        till = datetime.fromisoformat(chart.lunar_day_till).astimezone(zone) if chart.lunar_day_till else None
    except ValueError:
        till = None
    if till is not None and now >= till:
        return f"Лунный день: {n % 30 + 1}-й (начался с восходом Луны в {till:%H:%M})."
    return (f"Лунный день: {n}-й" + (f", до восхода Луны в {till:%H:%M} ({when_words(till, now)}), потом "
                                     f"{n % 30 + 1}-й" if till else "") + ".")


# ── the moment he names
_NUM_HOUR = {"час": 1, "одного": 1, "один": 1, "два": 2, "двух": 2, "три": 3, "трёх": 3, "трех": 3, "четыре": 4,
             "четырёх": 4, "четырех": 4, "пять": 5, "пяти": 5, "шесть": 6, "шести": 6, "семь": 7, "семи": 7,
             "восемь": 8, "восьми": 8, "девять": 9, "девяти": 9, "десять": 10, "десяти": 10, "одиннадцать": 11,
             "одиннадцати": 11, "двенадцать": 12, "двенадцати": 12}
_PARTS = {"утр": (8, "утро"), "днём": (14, "день"), "днем": (14, "день"), "дня": (14, "день"), "вечер": (19, "вечер"),
          "ноч": (2, "ночь"), "обед": (13, "день")}
_ASK_TIME = re.compile(r"\b(?:в|к|около|после|до|на)\s+(\d{1,2})(?::(\d{2}))?\b(?!-?(?:го|е|ое|ая|ого|ой|я|й|м)\b)"
                       r"(?!\s*(?:-\s*)?(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр|числ))"
                       r"(?:\s*час\w*)?|"
                       r"\b(?:в|к|около|после|до|на)\s+(" + "|".join(sorted(_NUM_HOUR, key=len, reverse=True)) +
                       r")\b(?:\s+час\w*)?(?:\s+(утра|дня|вечера|ночи))?|\bв\s+(полдень|полночь)\b", re.I)
_ASK_PART = re.compile(r"\b(сегодня|завтра)?\s*(утром|днём|днем|вечером|ночью|к вечеру|к ночи|к утру|в обед)\b", re.I)
_ASK_DATE = re.compile(r"\b(\d{1,2})(?:-?(?:го|е|ое))?\s+(" + "|".join(m[:-1] for m in _MONTHS) + r")[а-я]*", re.I)


def asked_moments(text: str, now: datetime) -> list[tuple[str, datetime, datetime | None]]:
    """The moments he named: (how he said it, the moment, the end of a part of the day or None)."""
    out = []
    for m in _ASK_TIME.finditer(text or ""):
        if m.group(1):
            h, mi = int(m.group(1)), int(m.group(2) or 0)
            if h > 23 or mi > 59:
                continue
            cands = [h] if h >= 13 or h == 0 else [h, h + 12]
        elif m.group(3):
            h, mi = _NUM_HOUR[m.group(3).lower()], 0
            part = (m.group(4) or "").lower()
            if part in ("дня", "вечера") and h < 12:
                cands = [h + 12]
            elif part in ("утра", "ночи"):
                cands = [h % 12]
            else:
                cands = [h % 12, h % 12 + 12]
        else:
            cands, mi = [12 if m.group(5).lower() == "полдень" else 0], 0
        best = None
        for hh in cands:
            for add in (0, 1):
                at = datetime.combine(now.date() + timedelta(days=add), time(hh % 24, mi), now.tzinfo)
                if at >= now - timedelta(minutes=30) and (best is None or at < best):
                    best = at
        if best is not None:
            out.append((m.group(0).strip(), best, None))
    for m in _ASK_PART.finditer(text or ""):
        day, word = (m.group(1) or "").lower(), m.group(2).lower()
        frm, to = {"утром": (5, 12), "к утру": (5, 12), "днём": (12, 17), "днем": (12, 17), "в обед": (12, 15),
                   "вечером": (17, 22), "к вечеру": (17, 22), "ночью": (22, 29), "к ночи": (22, 29)}[word]
        base = now.date() + timedelta(days=1 if day == "завтра" else 0)
        start = datetime.combine(base, time(frm % 24), now.tzinfo) + timedelta(days=frm // 24)
        end = datetime.combine(base, time(0), now.tzinfo) + timedelta(hours=to)
        if day != "завтра" and end <= now:
            start, end = start + timedelta(days=1), end + timedelta(days=1)
        out.append((m.group(0).strip(), max(start, now) if day != "завтра" else start, end))
    for m in ([] if True else _ASK_DATE.finditer(text or "")):      # dates: asked_dates() below
        mo = next(i for i, x in enumerate(_MONTHS) if m.group(2).lower().startswith(x[:-1])) + 1
        try:
            at = datetime(now.year + (1 if mo < now.month - 1 else 0), mo, int(m.group(1)), 12, tzinfo=now.tzinfo)
        except ValueError:
            continue
        out.append((m.group(0).strip(), at, at + timedelta(hours=12)))
    return out


def moment_facts(chart, text: str, now: datetime | None = None) -> str:
    """For the brain: every moment he named, found in the machine's table - with labels for the numbers."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    line = timeline(chart.hours, chart.moment, tz)
    rows = []
    for said, at, end in asked_moments(text, now):
        if end is None:
            h = house_at(line, at)
            rows.append(f"«{said}» ({when_words(at, now)}): " + (
                f"идёт [[дом {h['n']}]] — {h['theme']}." if h else
                "вне суток этой карты — по ней об этом времени не говори."))
        else:
            inside = [h for h in line if h["start"] < end and h["end"] > at]
            if inside:
                rows.append(f"«{said}»: " + "; ".join(f"[[дом {h['n']}]] — {h['theme']}" for h in inside) + ".")
    from telepat.astro.entry_notes import asked_dates
    first, last = span_of(chart, tz)
    lunar = lunations(chart.srok, chart.moment, tz)
    for d in asked_dates(text, now.date()):
        if d < first or d > last:
            rows.append(f"{d.day} {_MONTHS[d.month - 1]}: ДАННЫХ НЕТ — по дням карта видит с {first.day} "
                        f"{_MONTHS[first.month - 1]} по {last.day} {_MONTHS[last.month - 1]}. Скажи это прямо своими "
                        "словами («на месяц вперёд от твоего входа вижу точно») и предложи посмотреть этот месяц; про "
                        "этот день ничего не придумывай.")
        else:
            for e in lunar:
                if e["at"].date() == d:
                    rows.append(f"{d.day} {_MONTHS[d.month - 1]}: [[{e['kind']}]].")
    for name, hs in topic_hours(chart, text, now):
        rows.append(f"Тема «{name}»: " + "; ".join(
            f"[[дом {h['n']}]] — {h['theme']} — {when_words(h['start'], now)}" for h in hs)
            + ". Смысл — из раздела 12 заметок; время окна — только эти метки.")
    if not rows:
        return ""
    return "ОН НАЗВАЛ МОМЕНТ — ВОТ ОТВЕТ ИЗ РАСЧЁТА (сам не пересчитывай):\n" + "\n".join(rows)


_ASK_NUMBERS = re.compile(r"цифр|числ[аом]|точн\w*\s+(?:врем|час|данн|цифр|дат|градус)|во сколько|в какое время|"
                          r"на какое время|сколько времени|какое время|сверк|сверить|какой градус|в каком градусе|"
                          r"каком знаке|по минутам|до минуты|часы домов|время домов|назови\s+(?:врем|час|дат|градус)|"
                          r"прочитай машин|что (?:говорит|даёт|дает) машина|по машине", re.I)


def asks_numbers(text: str) -> bool:
    """05.12 (owner): the machine's numbers are said aloud only when he asks for them."""
    return bool(_ASK_NUMBERS.search(text or ""))


# ── Влад's tests: the machine's own numbers, read aloud
_READ_ALL = re.compile(r"расклад|по домам|по часам|до конца сут|все дома|каждый дом|расписани", re.I)
_READ_HOUSE = re.compile(r"как(?:ой|ом)\s+(?:сейчас\s+)?дом|дом\w*\s+сейчас|сейчас\s+(?:идёт|идет)", re.I)
_READ_ASC = re.compile(r"асцендент", re.I)
_READ_ENTRY = re.compile(r"(?:на\s+)?како[ей]\s+врем\w+\s+.{0,30}(?:карт|посчита)|врем\w+\s+(?:карты|входа)|"
                         r"карт\w*\s+.{0,20}посчита", re.I)
_READ_LUNAR = re.compile(r"лунн\w+\s+д", re.I)
_READ_LUNATION = re.compile(r"новолун|полнолун", re.I)
_READ_BODY = re.compile(r"\b(солнц\w*|лун[аеуы]\b|меркури\w*|венер\w*|марс\w*|юпитер\w*|сатурн\w*|уран\w*|нептун\w*|"
                        r"плутон\w*|хирон\w*)", re.I)
_BODY_OF = {"солнц": "Солнце", "лун": "Луна", "меркури": "Меркурий", "венер": "Венера", "марс": "Марс",
            "юпитер": "Юпитер", "сатурн": "Сатурн", "уран": "Уран", "нептун": "Нептун", "плутон": "Плутон",
            "хирон": "Хирон"}


def _ord(n: int, case: str = "nom") -> str:
    return M._ord_word(n, case)


def readout(chart, text: str, now: datetime | None = None) -> list[str]:
    """Влад asked about exact numbers: the machine's sentences, said aloud before the brain speaks (or [])."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    zone = ZoneInfo(tz)
    now = (now or datetime.now(timezone.utc)).astimezone(zone)
    line = timeline(chart.hours, chart.moment, tz)
    facts = chart.machine_facts()
    bodies = facts.get("bodies") or {}
    entry = chart.moment.astimezone(zone)
    out: list[str] = []
    asc = bodies.get("Асцендент")
    asc_words = f"{_ord(asc[0])} градус {M.SIGN_GEN[asc[1]]}" if asc else ""
    if _READ_ALL.search(text):
        out.append(f"По машине: карта на {entry:%H:%M}" + (f", асцендент — {asc_words}." if asc_words else "."))
        for h in line:
            out.append(f"{_ord(h['n']).capitalize()} дом, с {h['start']:%H:%M} до {h['end']:%H:%M}"
                       + (" завтра" if h["start"].date() > entry.date() and h["start"].hour >= 5 else "")
                       + f": {h['theme']}.")
        cur = house_at(line, now)
        if cur:
            out.append(f"Сейчас {now:%H:%M}, идёт {_ord(cur['n'])} дом.")
    else:
        if _READ_ENTRY.search(text) or (_READ_ASC.search(text) and asc_words):
            out.append(f"По машине: карта на {entry:%H:%M}" + (f", асцендент — {asc_words}." if asc_words else "."))
        if _READ_HOUSE.search(text):
            cur = house_at(line, now)
            if cur:
                nxt = next((h for h in line if h["start"] >= cur["end"]), None)
                out.append(f"Сейчас {now:%H:%M}, идёт {_ord(cur['n'])} дом, до {cur['end']:%H:%M}: {cur['theme']}."
                           + (f" Следом {_ord(nxt['n'])}, с {nxt['start']:%H:%M}." if nxt else ""))
        for said, at, end in asked_moments(text, now):
            if end is None:
                h = house_at(line, at)
                if h:
                    out.append(f"В {at:%H:%M} идёт {_ord(h['n'])} дом, с {h['start']:%H:%M} до {h['end']:%H:%M}: "
                               f"{h['theme']}.")
    if _READ_LUNAR.search(text):
        lunar = lunar_words(chart, now)
        if lunar:
            out.append(re.sub(r"\s*\([^)]*\)", "", lunar))
    if _READ_LUNATION.search(text):
        for e in lunations(chart.srok, chart.moment, tz):
            if e["at"] >= now and re.search(e["kind"][:5], text, re.I):
                out.append(f"{e['kind'].capitalize()} {e['at'].day} {_MONTHS[e['at'].month - 1]} в {e['at']:%H:%M}, "
                           f"Луна в {e['sign']}, в {_ord(e['house'] or 0, 'prep')} доме корня: {e['theme']}.")
                break
    # 05.12 (owner): «что будет 20 декабря», «на неделю», «на месяц» - the machine's day cards and its unfold
    from telepat.astro.entry_notes import asked_dates, pick_days
    first, last = span_of(chart, tz)
    if _MONTH.search(text):
        out += period_readout(chart, 30, now)
    elif _WEEK.search(text) and not re.search(r"следующ\w* недел|через неделю", text, re.I):
        out += period_readout(chart, 7, now)
    else:
        for card in pick_days(text, chart.days or [], now.date(), limit=3):
            out.append(day_readout(card))
        for d in asked_dates(text, now.date()):
            if d < first or d > last:
                out.append(f"На {d.day} {_MONTHS[d.month - 1]} у машины по этой карте данных нет: по дням она видит "
                           f"с {first.day} {_MONTHS[first.month - 1]} до {last.day} {_MONTHS[last.month - 1]}.")
    for name, hs in topic_hours(chart, text, now):
        out.append(f"{name.capitalize()} — " + "; ".join(
            f"{_ord(h['n'])} дом, с {h['start']:%H:%M} до {h['end']:%H:%M}"
            + (" завтра" if h["start"].date() > now.date() and h["start"].hour >= 5 else "") for h in hs) + ".")
    seen = set()
    for m in _READ_BODY.finditer(text):
        if _READ_LUNAR.search(text[m.start():m.start() + 20]):
            continue
        name = next((v for k, v in _BODY_OF.items() if m.group(1).lower().startswith(k)), None)
        if name and name in bodies and name not in seen:
            seen.add(name)
            deg, sign, house = bodies[name]
            out.append(f"{name} — {_ord(deg)} градус {M.SIGN_GEN[sign]}, {_ord(house)} дом.")
    return out


# ── the days of the 30 (the machine's day cards and its unfold from the root)
_CARD_TITLE = re.compile(r"ДЕНЬ \d+ · (\d{1,2}) ([а-я]+) (\d{4})[^\n]*")
_CARD_MOON = re.compile(r"^\s*Луна: ([^\n]+)", re.M)
_CARD_ASC = re.compile(r"^\s*Асцендент дня \(точка сборки\): (\d{1,2})-й градус ([А-ЯЁ][а-яё]+)", re.M)
_CARD_EVENT = re.compile(r"^\s*(?:⟦\d+⟧\s*)?[·⭐☽]\s*(\d{2})\.(\d{2}) (\d{2}):(\d{2}) · ([^\n—]+?)(?:\s+—[^\n]*)?$", re.M)
_MOON_ROOT = re.compile(r"^\s*(\d{2})\.(\d{2}) (\d{2}):(\d{2}) – (\d{2})\.(\d{2}) (\d{2}):(\d{2}) · Луна в (\S+) доме корня "
                        r"\(([^)]*)\)", re.M)
_NODAL = re.compile(r"^\s*(\d{2})\.(\d{2}) · вес (\d+) · ([^\n]+)", re.M)


def _day_of(card: dict):
    m = _CARD_TITLE.search(card.get("tekst", "") or card.get("den", ""))
    if not m:
        return None
    mo = next((i for i, x in enumerate(_MONTHS) if x.startswith(m.group(2)[:3])), None)
    return date(int(m.group(3)), mo + 1, int(m.group(1))) if mo is not None else None


def span_of(chart, tz: str | None = None) -> tuple[date, date]:
    """The first and the last day the machine laid out for this chart (from the entry on, 30 days)."""
    zone = ZoneInfo(tz or (chart.place or {}).get("tz") or "Europe/Samara")
    first = chart.moment.astimezone(zone).date()
    days = [d for d in (_day_of(c) for c in chart.days or []) if d]
    return first, (max(days) if days else first + timedelta(days=30))


def day_readout(card: dict) -> str:
    """One machine day card said aloud with its own numbers."""
    text = card.get("tekst", "")
    d = _day_of(card)
    parts = [f"{d.day} {_MONTHS[d.month - 1]}, {_WD[d.weekday()]}" if d else card.get("den", "")]
    if "УЗЛОВОЙ ДЕНЬ" in text:
        parts[0] += ", узловой день"
    moon = _CARD_MOON.search(text)
    if moon:
        parts.append("Луна " + re.sub(r"^в ", "в ", moon.group(1).strip()).rstrip("."))
    asc = _CARD_ASC.search(text)
    if asc:
        s = M._sign_index(asc.group(2))
        parts.append(f"асцендент дня — {_ord(int(asc.group(1)))} градус {M.SIGN_GEN[s] if s is not None else asc.group(2)}")
    events, seen = [], set()
    for dd, mo, hh, mi, what in _CARD_EVENT.findall(text):
        key = (hh, mi, what.strip())
        if key in seen:
            continue
        seen.add(key)
        events.append(f"в {hh}:{mi} {what.strip()}")
    out = ". ".join(p[:1].upper() + p[1:] for p in parts) + "."
    if events:
        out += " События: " + "; ".join(events[:6]) + "."
    return out


def period_readout(chart, days: int, now: datetime) -> list[str]:
    """«что на неделе», «на месяц»: the Moon by the root's houses, the nodal days, the new and full Moons - the
    machine's own lines of its unfold, for the next `days` days."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    zone = ZoneInfo(tz)
    end = now + timedelta(days=days)
    year = chart.moment.astimezone(zone).year

    def at(dd, mo, hh="12", mi="00"):
        y = year + (1 if int(mo) < chart.moment.astimezone(zone).month - 1 else 0)
        return datetime(y, int(mo), int(dd), int(hh), int(mi), tzinfo=zone)
    out = []
    if days <= 10:
        moon = []
        for d1, m1, h1, i1, d2, m2, h2, i2, house, theme in _MOON_ROOT.findall(chart.srok or ""):
            a, b = at(d1, m1, h1, i1), at(d2, m2, h2, i2)
            if b > now and a < end:
                n = _ORD_PREP.get(house.lower())
                name = (_ord(n) + " дом") if n else house.lower() + " доме"
                moon.append((f"сейчас и до {b:%d.%m %H:%M}" if a <= now else f"с {a:%d.%m %H:%M} до {b:%d.%m %H:%M}")
                            + f" — {name}: {theme}")
        if moon:
            out.append("Луна по домам корня: " + "; ".join(moon) + ".")
    nodal = [(int(w), f"{int(d)} {_MONTHS[int(mo) - 1]}: {what.strip()}") for d, mo, w, what in _NODAL.findall(chart.srok or "")
             if now.date() <= at(d, mo).date() <= end.date()]
    if nodal:
        out.append("Узловые дни: " + "; ".join(t for _, t in sorted(nodal, key=lambda x: -x[0])[:5]) + ".")
    for e in lunations(chart.srok, chart.moment, tz):
        if now <= e["at"] <= end:
            out.append(f"{e['kind'].capitalize()} {e['at'].day} {_MONTHS[e['at'].month - 1]} в {e['at']:%H:%M}, "
                       f"Луна в {e['sign']}, в {_ord(e['house'] or 0, 'prep')} доме корня: {e['theme']}.")
    if out:
        out.insert(0, f"По машине на {'неделю' if days <= 10 else 'месяц'}, до {end.day} {_MONTHS[end.month - 1]}.")
    return out


_WEEK = re.compile(r"недел|ближайш\w* дн|на днях", re.I)
_MONTH = re.compile(r"месяц|месяч|30 дней|тридцать дней|перспектив", re.I)

# 05.12 (owner): «работа, деньги, отношения» - which houses of his day a topic is, its hours from the machine
TOPICS = [("работ", "работа", (6, 10)), ("деньг", "деньги", (2, 8)), ("финанс", "деньги", (2, 8)),
          ("отношен", "отношения", (7, 5)), ("любов", "любовь", (5, 7)), ("партн", "партнёр", (7,)),
          ("семь[яеиюё]|семейн", "семья", (4,)), ("родител", "семья", (4,)), ("дом\b|домой|домашн", "дом и семья", (4,)),
          ("здоров", "здоровье", (6, 1)), ("сил[аыу]?\b|устал", "силы", (6, 1)), ("дет[иейям]", "дети", (5,)),
          ("друз|друг", "друзья", (11,)), ("учёб|учеб|путешеств|поездк", "учёба и дорога", (9, 3)),
          ("смысл жизни|мой путь|сво[йеё]\\w* путь|призвани", "смысл и путь", (9, 10)), ("карьер|начальств", "карьера", (10,))]


def topic_hours(chart, text: str, now: datetime) -> list[tuple[str, list[dict]]]:
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    line = timeline(chart.hours, chart.moment, tz)
    out, seen = [], set()
    for rx, name, houses in TOPICS:
        if name in seen or not re.search(rx, text or "", re.I):
            continue
        seen.add(name)
        hs = [h for n in houses for h in line if h["n"] == n]
        if hs:
            out.append((name, hs))
    return out


# ── 05.12 (owner: «карта — фон, говорить как человек с человеком»): the day in plain words, no number, no sky
PLAIN = {1: "он сам — как себя чувствует и как его видят", 2: "деньги, свои дела, то, на что он опирается",
         3: "разговоры, переписка, люди рядом", 4: "дом, семья, близкие, покой",
         5: "радость, любимое дело, дети, любовь", 6: "работа, дела по распорядку, здоровье",
         7: "близкий человек, партнёр, договорённости", 8: "общие деньги, долги, то, что глубоко задевает",
         9: "учёба, дорога, вера, взгляд на жизнь", 10: "дело, цели, начальство, как его оценивают",
         11: "друзья, планы, единомышленники", 12: "тишина, одиночество, то, что скрыто от других"}


def plain_block(chart, now: datetime | None = None) -> str:
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    line = timeline(chart.hours, chart.moment, tz)
    cur = house_at(line, now)
    if cur is None:
        return ""
    nxt = [h for h in line if h["start"] >= cur["end"]][:6]
    mood = ""
    try:                                              # 05.12 (owner: «Луна — главный эмоциональный триггер»)
        till = datetime.fromisoformat(chart.lunar_day_till).astimezone(now.tzinfo) if chart.lunar_day_till else None
    except ValueError:
        till = None
    if till is not None and till > now:
        mood = (f" Настроение (главное в его чувствах — из понимания его выше) сменится {when_words(till, now)}: "
                "с этого момента его состояние заметно меняется.")
    return ("КАК ИДЁТ ЕГО ДЕНЬ (для понимания; вслух — только смысл, без часов, дат и неба). Сейчас "
            f"({part_of_day(now)}) на первом месте: {PLAIN[cur['n']]}. Дальше: "
            + "; ".join(f"{when_words(h['start'], now)} — {PLAIN[h['n']]}" for h in nxt) + "." + mood)


def plain_moments(chart, text: str, now: datetime | None = None) -> str:
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    line = timeline(chart.hours, chart.moment, tz)
    rows = []
    for said, at, end in asked_moments(text, now):
        hs = ([house_at(line, at)] if end is None else [h for h in line if h["start"] < end and h["end"] > at])
        hs = [h for h in hs if h]
        if hs:
            rows.append(f"«{said}» ({when_words(at, now)}): " + "; потом ".join(PLAIN[h["n"]] for h in hs) + ".")
    from telepat.astro.entry_notes import asked_dates
    first, last = span_of(chart, tz)
    nodal = {(int(d), int(mo)) for d, mo, _w, _x in _NODAL.findall(chart.srok or "")}
    for d in asked_dates(text, now.date()):
        if d < first or d > last:
            rows.append(f"«{d.day} {_MONTHS[d.month - 1]}»: так далеко не видно — скажи это просто, по-человечески, и "
                        "предложи поговорить о ближайших неделях; ничего не придумывай.")
            continue
        root = _moon_root_on(chart, d, tz)
        rows.append(f"«{d.day} {_MONTHS[d.month - 1]}»: " + (f"на первом месте {PLAIN[root]}" if root else "обычный день")
                    + ("; день напряжённый, лучше не взваливать на себя лишнего" if (d.day, d.month) in nodal else "")
                    + ".")
    for name, hs in topic_hours(chart, text, now):
        rows.append(f"«{name}»: лучшее время — " + ", ".join(when_words(h["start"], now) for h in hs) + ".")
    return ("ОН НАЗВАЛ МОМЕНТ — СМЫСЛ ЭТОГО ВРЕМЕНИ (вслух — словами, без часов и дат):\n" + "\n".join(rows)) if rows else ""


_ORD_ROOT = {"первом": 1, "втором": 2, "третьем": 3, "четвёртом": 4, "четвертом": 4, "пятом": 5, "шестом": 6, "седьмом": 7,
             "восьмом": 8, "девятом": 9, "десятом": 10, "одиннадцатом": 11, "двенадцатом": 12}


def _moon_root_on(chart, d: date, tz: str) -> int | None:
    """Which house of the root the Moon walks at noon of that day (the machine's «Луна по домам корня»)."""
    zone = ZoneInfo(tz)
    year = chart.moment.astimezone(zone).year
    noon = datetime(d.year, d.month, d.day, 12, tzinfo=zone)
    for d1, m1, h1, i1, d2, m2, h2, i2, house, _theme in _MOON_ROOT.findall(chart.srok or ""):
        y1 = year + (1 if int(m1) < chart.moment.astimezone(zone).month - 1 else 0)
        y2 = year + (1 if int(m2) < chart.moment.astimezone(zone).month - 1 else 0)
        a = datetime(y1, int(m1), int(d1), int(h1), int(i1), tzinfo=zone)
        b = datetime(y2, int(m2), int(d2), int(h2), int(i2), tzinfo=zone)
        if a <= noon < b:
            return _ORD_ROOT.get(house.lower())
    return None
