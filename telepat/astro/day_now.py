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
        out.append({"kind": kind, "at": at, "sign": sign, "house": _ORD_WORD.get(house.lower()), "theme": theme})
    return out


# ── every turn: the brain's ready facts of this minute
def brain_block(chart, now: datetime | None = None) -> str:
    """What the brain knows of his day right now - counted by the server from the machine's table."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    zone = ZoneInfo(tz)
    now = (now or datetime.now(timezone.utc)).astimezone(zone)
    line = timeline(chart.hours, chart.moment, tz)
    if not line:
        return ""
    rows = [f"ПОЛОЖЕНИЕ СЕЙЧАС — посчитано сервером по машинной таблице на эту минуту. Сам время не считай и не "
            f"сравнивай: всё, что про часы, дома и Луну, бери только отсюда. Сейчас у него {now:%H:%M} "
            f"({part_of_day(now)}, {_WD[now.weekday()]} {now.day} {_MONTHS[now.month - 1]})."]
    cur = house_at(line, now)
    if cur is None:
        rows.append("Сутки этой карты (от входа) уже прошли — о часах его дня по ней не говори.")
    else:
        rows.append(f"Идёт {cur['n']}-й дом — {cur['theme']}; он идёт с {cur['start']:%H:%M}, сменится через "
                    f"{_left(int((cur['end'] - now).total_seconds() // 60))}, в {cur['end']:%H:%M} "
                    f"({when_words(cur['end'], now)}).")
        nxt = [h for h in line if h["start"] >= cur["end"]]
        if nxt:
            rows.append("Дальше по его суткам: " + "; ".join(
                f"{h['start']:%H:%M}–{h['end']:%H:%M} {h['n']}-й дом ({h['theme']}) — {when_words(h['start'], now)}"
                for h in nxt) + f". Сутки карты кончаются {when_words(line[-1]['end'], now)} ({line[-1]['end']:%H:%M}).")
    lunar = lunar_words(chart, now)
    if lunar:
        rows.append(lunar)
    events = [e for e in lunations(chart.srok, chart.moment, tz) if e["at"] >= now][:2]
    for e in events:
        days = (e["at"].date() - now.date()).days
        rows.append(f"Ближайшее {e['kind']}: {e['at']:%d.%m} в {e['at']:%H:%M} — через {days} дн., "
                    f"{when_words(e['at'], now)}; Луна в {e['sign']}, {e['house']}-й дом корня ({e['theme']}).")
    rows.append("Говори это смыслом и частями суток («сейчас», «ближе к вечеру», «ночью», «завтра утром»); цифры "
                "вслух — только меткой (см. «ЦИФРЫ — ТОЛЬКО ОТ МАШИНЫ»).")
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
_ASK_TIME = re.compile(r"\b(?:в|к|около|после|до|на)\s+(\d{1,2})(?::(\d{2}))?\b(?:\s*час\w*)?|"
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
    for m in _ASK_DATE.finditer(text or ""):
        mo = next(i for i, x in enumerate(_MONTHS) if m.group(2).lower().startswith(x[:-1])) + 1
        try:
            at = datetime(now.year + (1 if mo < now.month - 1 else 0), mo, int(m.group(1)), 12, tzinfo=now.tzinfo)
        except ValueError:
            continue
        out.append((m.group(0).strip(), at, at + timedelta(hours=12)))
    return out


def moment_facts(chart, text: str, now: datetime | None = None) -> str:
    """For the brain: the machine's answer for every moment he named in these words."""
    tz = (chart.place or {}).get("tz") or "Europe/Samara"
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    line = timeline(chart.hours, chart.moment, tz)
    rows = []
    for said, at, end in asked_moments(text, now):
        if end is None:
            h = house_at(line, at)
            rows.append(f"«{said}» = {at:%d.%m %H:%M}: " + (
                f"идёт {h['n']}-й дом ({h['theme']}), с {h['start']:%H:%M} до {h['end']:%H:%M}." if h else
                "вне суток этой карты — по ней об этом времени не говори."))
        else:
            inside = [h for h in line if h["start"] < end and h["end"] > at]
            if inside:
                rows.append(f"«{said}» = {at:%d.%m %H:%M}–{end:%H:%M}: " + "; ".join(
                    f"{max(h['start'], at):%H:%M}–{min(h['end'], end):%H:%M} {h['n']}-й дом ({h['theme']})"
                    for h in inside) + ".")
            else:
                day = [e for e in lunations(chart.srok, chart.moment, tz) if e["at"].date() == at.date()]
                rows.append(f"«{said}» = {at:%d.%m}: " + ("; ".join(
                    f"{e['kind']} в {e['at']:%H:%M}, Луна в {e['sign']}, {e['house']}-й дом корня ({e['theme']})"
                    for e in day) if day else "вне суток этой карты; по дням — только из перспективы на 30 дней") + ".")
    if not rows:
        return ""
    return ("ОН НАЗВАЛ МОМЕНТ — МАШИНА НАШЛА ЕГО В СВОЕЙ ТАБЛИЦЕ (это и есть ответ; сам не пересчитывай):\n"
            + "\n".join(rows))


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
                           f"Луна в {e['sign']}, {_ord(e['house'] or 0, 'prep')} доме: {e['theme']}.")
                break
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
