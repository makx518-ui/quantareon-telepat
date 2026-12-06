"""05.12 (owner): «все цифры машинные, ни в коем случае не от аватара».

The brain (Qwen, Sonnet, GPT) never writes a number of the chart itself. For every number it writes a label - [[вход]],
[[дом 1]], [[Луна]], [[лунный день]], [[час 15:23]], [[дата 12.12]] - and the server puts the machine's own value in
its place before the phrase is voiced. A label the machine has no value for is dropped. A number the brain wrote itself
(a time, a degree, a house, a lunar day, a date, a sign of a body - in digits or in words) never reaches the voice: it
is cut out of the phrase. Nothing here guesses or corrects a number: it is either the machine's or it is not said.

The 05.12 log that started it: the machine counted the entry at 14:56 (Taurus 27, house 1 till 16:01); Qwen retold its
answer of an earlier talk (the 11:03 chart): «карта посчитана на тринадцать ноль три», «Козерог, двенадцатый градус»,
«первый дом до одиннадцати тринадцать».
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

# ── the machine's own text («полочка»): «Луна (душа, …) — 2-й градус Скорпиона, дом 8 (00:08–04:42, ночь)»
SIGNS = ["Овен", "Телец", "Близнецы", "Рак", "Лев", "Дева", "Весы", "Скорпион", "Стрелец", "Козерог", "Водолей", "Рыбы"]
SIGN_GEN = ["Овна", "Тельца", "Близнецов", "Рака", "Льва", "Девы", "Весов", "Скорпиона", "Стрельца", "Козерога",
            "Водолея", "Рыб"]
_SIGN_OF_STEM = {"овн": 0, "овен": 0, "тельц": 1, "телец": 1, "близнец": 2, "рак": 3, "льв": 4, "лев": 4, "дев": 5,
                 "весах": 6, "весов": 6, "весы": 6, "скорпион": 7, "стрел": 8, "козерог": 9, "водоле": 10, "рыб": 11}

# body -> how the machine and the brain name it; the label is the first name
_BODIES = [
    ("Чёрная Луна", r"ч[её]рн\w*\s+лун\w*|лилит\w*"), ("Белая Луна", r"бел\w*\s+лун\w*|селен\w*"),
    ("Сев.Узел", r"северн\w*\s+узл\w*|сев\.?\s*узл\w*|раху"), ("Юж.Узел", r"южн\w*\s+узл\w*|юж\.?\s*узл\w*|кету"),
    ("Солнце", r"солнц\w*"), ("Луна", r"лун[аеуыо]\w*(?!\s+д[ен])|луне"), ("Меркурий", r"меркури\w*"),
    ("Венера", r"венер\w*"), ("Марс", r"марс\w*"), ("Юпитер", r"юпитер\w*"), ("Сатурн", r"сатурн\w*"),
    ("Уран", r"уран\w*"), ("Нептун", r"нептун\w*"), ("Плутон", r"плутон\w*"), ("Хирон", r"хирон\w*"),
    ("Асцендент", r"асцендент\w*|\bASC\b"), ("Середина неба", r"\bMC\b|середин\w*\s+неба"),
]
_BODY_RE = re.compile("|".join(f"(?P<b{i}>{rx})" for i, (_, rx) in enumerate(_BODIES)), re.I)
_LINE = re.compile(r"^\s*(?:▶\s*)?([А-ЯЁA-Z][^\n(—]{0,30}?) \([^)\n]{0,60}\) — (\d+)-й градус ([А-ЯЁ][а-яё]+), дом (\d+)",
                   re.M)
_NATAL = re.compile(r"^\s*([А-ЯЁ][А-Яа-яё.]+(?: [А-ЯЁа-яё.]+)?) — [^\n]{0,60}?Натал: (\d+)-й градус ([А-ЯЁ][а-яё]+), "
                    r"дом (\d+)", re.M)
_TAG = re.compile(r'<угол имя="([^"]+)" дом="(\d+)" градус="(\d+)" знак="([^"]+)"')
_HHMM = re.compile(r"(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
_DDMM = re.compile(r"(?<![\d.:°'])(\d{2})\.(\d{2})(?![\d.°'])")
_MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
               "ноября", "декабря"]
_WD_FULL = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def _sign_index(word: str) -> int | None:
    w = (word or "").lower().replace("ё", "е")
    for stem in sorted(_SIGN_OF_STEM, key=len, reverse=True):
        if w.startswith(stem):
            return _SIGN_OF_STEM[stem]
    return None


def _body_name(text: str) -> str | None:
    m = _BODY_RE.match((text or "").strip())
    return _BODIES[int(m.lastgroup[1:])][0] if m else None


def machine_facts(polka: str = "", hours: list | None = None, lunar_day=None, texts: tuple = (), asc: str = "") -> dict:
    """The machine's numbers of a chart, read from the machine's own text only (kept with the chart in the store)."""
    bodies: dict[str, list[int]] = {}
    for name, deg, sign, house in _LINE.findall(polka or ""):
        body, s = _body_name(name), _sign_index(sign)
        if body and s is not None and body not in bodies:
            bodies[body] = [int(deg), s, int(house)]
    for name, deg, sign, house in _NATAL.findall(polka or ""):
        body, s = _body_name(name), _sign_index(sign)
        if body and s is not None and body not in bodies:
            bodies[body] = [int(deg), s, int(house)]
    for name, house, deg, sign in _TAG.findall(polka or ""):
        body, s = _body_name(name), _sign_index(sign)
        if body and s is not None:
            bodies[body] = [int(deg), s, int(house)]
    m = re.match(r"\s*([А-ЯЁ][а-яё]+)\s+(\d+)", asc or "")        # the machine's own «Телец 27»
    if m and "Асцендент" not in bodies and _sign_index(m.group(1)) is not None:
        bodies["Асцендент"] = [int(m.group(2)), _sign_index(m.group(1)), 1]
    houses = {}
    for h in hours or []:
        try:
            houses[str(int(h["n"]))] = [str(h["from"]), str(h["to"]), bool(h.get("next_day"))]
        except (KeyError, TypeError, ValueError):
            continue
    times, dates = set(), set()
    for t in (polka, *texts):                         # the machine's texts (its shelf, its days, its 30 days)
        for hh, mm in _HHMM.findall(t or ""):
            times.add(f"{int(hh):02d}:{mm}")
        for dd, mo in _DDMM.findall(t or ""):
            if 1 <= int(dd) <= 31 and 1 <= int(mo) <= 12:
                dates.add(f"{dd}.{mo}")
    for frm, to, _next in houses.values():
        times.update((frm, to))
    try:
        lunar = int(lunar_day) if lunar_day is not None else None
    except (TypeError, ValueError):
        lunar = None
    return {"bodies": bodies, "houses": houses, "times": sorted(times), "dates": sorted(dates), "lunar_day": lunar}


# ── numbers in words
_UNITS = {"ноль": 0, "нуля": 0, "один": 1, "одна": 1, "одного": 1, "одной": 1, "одну": 1, "два": 2, "две": 2, "двух": 2,
          "три": 3, "трёх": 3, "трех": 3, "четыре": 4, "четырёх": 4, "четырех": 4, "пять": 5, "пяти": 5, "шесть": 6,
          "шести": 6, "семь": 7, "семи": 7, "восемь": 8, "восьми": 8, "девять": 9, "девяти": 9,
          "одному": 1, "двум": 2, "трём": 3, "трем": 3, "четырём": 4, "четырем": 4}
_TEENS = {"десять": 10, "десяти": 10, "одиннадцать": 11, "одиннадцати": 11, "двенадцать": 12, "двенадцати": 12,
          "тринадцать": 13, "тринадцати": 13, "четырнадцать": 14, "четырнадцати": 14, "пятнадцать": 15,
          "пятнадцати": 15, "шестнадцать": 16, "шестнадцати": 16, "семнадцать": 17, "семнадцати": 17,
          "восемнадцать": 18, "восемнадцати": 18, "девятнадцать": 19, "девятнадцати": 19}
_TENS = {"двадцать": 20, "двадцати": 20, "тридцать": 30, "тридцати": 30, "сорок": 40, "сорока": 40,
         "пятьдесят": 50, "пятидесяти": 50}
_CARD = (rf"(?:(?:{'|'.join(_TENS)})(?:\s+(?:{'|'.join(_UNITS)}))?|{'|'.join(_TEENS)}|{'|'.join(_UNITS)}|"
         r"полудн\w*|полуноч\w*)")
_ORD_STEMS = ["перв", "втор", "трет", "четв[её]рт", "пят", "шест", "седьм", "восьм", "девят", "десят", "одиннадцат",
              "двенадцат", "тринадцат", "четырнадцат", "пятнадцат", "шестнадцат", "семнадцат", "восемнадцат",
              "девятнадцат", "двадцат", "тридцат"]
_ORD = r"(?:(?:двадцать|тридцать)\s+)?(?:" + "|".join(_ORD_STEMS) + r")[а-яё]*"
_NUMBER = rf"(?:\d{{1,2}}(?:-?[а-яё]{{1,3}})?|{_ORD}|{_CARD})"
_PREP = r"(?:до|с|со|от|в|во|к|ко|после|около|на|между|и|это|примерно|где-то)"
_DAYPART = r"(?:утра|дня|вечера|ночи)"
_HOUSE = r"дом(?:а|е|у|ом|ов|ам|ами|ах)?\b"
_MONTH = r"(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)[а-яё]*"
_SIGN_WORD = (r"(?:Овн[еау]|Овен|Тельц[еау]|Телец|Близнец(?:ах|ов|ы|ам)|Рак[еау]?|Льв[еау]|Лев|Дев[еыу]|Дева|"
              r"Вес(?:ах|ов|ы|ам)|Скорпион[еау]?|Стрельц[еау]|Стрелец|Козерог[еау]?|Водоле[еяю]|Водолей|"
              r"Рыб(?:ах|ы|ам)?)\b")

# what the brain may not say itself; each pattern is cut out with the preposition before it
_PART_OF_HOUR = (rf"(?:\b(?:до|после|к|около|в|с|со|примерно|где-то)\s+)?(?:\b(?:примерно|около)\s+)?"
                 rf"(?:(?:в\s+)?половин\w*|(?:в\s+)?начал[еау]|(?:к\s+)?конц[уеа]|(?:в\s+)?середин[еуы]|четверт[иь]|"
                 rf"без\s+(?:четверти|{_CARD}|\d{{1,2}}))\s+(?:{_ORD}|{_CARD})\b"
                 rf"(?!\s+(?:недел|месяц|год|декад|дн[яеи]|половин|разговор|част|этап|раз))")
_OWN_NUMBERS = [
    re.compile(_PART_OF_HOUR + rf"(?:\s+{_DAYPART})?", re.I),                         # до половины восьмого
    re.compile(rf"(?:\b{_PREP}\s+)?\b(?:{_NUMBER}|\d{{1,2}})(?:-?(?:го|е|ое))?\s+(?:числ\w*|{_MONTH})", re.I),  # 12 декабря
    re.compile(rf"(?:\b{_PREP}\s+)?(?<![\d:.])\d{{1,2}}[:.]\d{{2}}(?![\d])(?:\s*{_DAYPART})?", re.I),   # 13:03, 12.12
    re.compile(rf"(?:\b{_PREP}\s+)?\b{_CARD}\s+(?:(?:ноль|нуля)\s+(?:{'|'.join(_UNITS)})|{_CARD})"
               rf"(?=\s*(?:[,.!?…;:]|$|\s+{_DAYPART}|\s+(?:будет|идёт|идет|начн|начал|уйд|перейд|смен)))", re.I),
    re.compile(rf"\b(?:к|ко|около|до|после|в|во|с|со|между)\s+{_CARD}\s*[-–]\s*{_CARD}(?:\s+час\w*)?(?:\s+{_DAYPART})?"
               rf"(?!\s+(?:дн|недел|месяц|год|раз|шаг))|\b{_CARD}\s*[-–]\s*{_CARD}\s+час\w*", re.I),  # к трём-четырём
    re.compile(r"\b(?:с|со|до|к|около|после)\s+час[ау]\b", re.I),                                      # с часа
    re.compile(rf"(?:\b{_PREP}\s+)?\b(?:{_CARD}|\d{{1,2}})\s+час\w*(?:\s+{_CARD}\s+минут\w*)?(?:\s+{_DAYPART})?", re.I),
    re.compile(rf"(?:\b{_PREP}\s+)?\b(?:{_CARD}|\d{{1,2}})\s+(?:утра|вечера|ночи)\b", re.I),               # семи вечера
    # «дня» is a time only after a time preposition: «к трём дня»; «два-три дня» are days (05.12)
    re.compile(rf"\b(?:в|во|к|ко|около|до|после|с|со)\s+(?:{_CARD}|\d{{1,2}})\s+дня\b", re.I),
    re.compile(rf"\b(?:а\s+)?не\s+{_CARD}(?=\s*[,.!?…;]|$)", re.I),                                  # а не одиннадцать
    re.compile(rf"\b(?:в|во)\s+(?:{_CARD}|\d{{1,2}})(?=\s*[,.!?…;]|$)", re.I),                                     # в одиннадцать.
    re.compile(rf"\b(?:до|после|к|ко|около|с|со)\s+(?:{_CARD}|\d{{1,2}}(?![\d.:]))\b(?!\s+(?:раз|шаг|вариант|минут|дн|недел|месяц|год|"
               rf"человек|слов|вопрос|част|сторон|вещ|дел))", re.I),                                     # до четырёх
    re.compile(rf"(?:\b{_PREP}\s+)?\b{_NUMBER}\s*(?:°|градус\w*)(?:\s+{_SIGN_WORD})?", re.I),             # 12-й градус
    re.compile(rf"(?:\b(?:в|во)\s+)?\b{_NUMBER}\s+{_HOUSE}", re.I),                                        # седьмой дом
    re.compile(rf"\b{_HOUSE}\s+(?:номер\s+)?(?:\d{{1,2}}|{_CARD})\b", re.I),                                # дом 7
    re.compile(rf"(?:\b{_PREP}\s+)?\b{_NUMBER}\s+лунн\w*\s+(?:день|дня|дне|дню|сутки|суток)", re.I),       # 26-й лунный
]
# a sign of a body or of the ascendant is the machine's too («Асцендент у тебя в Козероге»)
_BODY_SIGN = re.compile(rf"\b(?:в|во)\s+{_SIGN_WORD}\b", re.I)
# 05.12: the weather, the time of the world and the rates are numbers of their own services (world.py) - a sentence about
# them keeps its numbers unless it is about the sky of the chart
_WORLD = re.compile(r"погод|тепл[аоу]\b|мороз|цельси|\bплюс\b|\bминус\b|ветер|ветр|осадк|снег|дожд|температур|"
                    r"курс|рубл|доллар|евро|юан|процент|м/с|давлен", re.I)
_SKY_BODY = re.compile(r"асцендент|лунн|\bлун[аеуыо]\b|меркури|венер|марс|юпитер|сатурн|уран|нептун|плутон|хирон|"
                       r"знак|\bдом(?:а|е|у|ом|ов)?\b|карт[аеуы]\s+вход|вход", re.I)
# the sky of a sentence: a body, an angle, a degree, the lunar day, the entry chart (05.12: not a plain «дом» - «корни,
# дом, близкие» is his home; the brain's own house number is cut by its own pattern)
_SKY = re.compile(r"асцендент|градус|лунн|\bлун[аеуыо]\b|меркури|венер|марс|юпитер|сатурн|уран|нептун|плутон|хирон|знак|"
                  r"карт[аеуы]\s+вход|вход", re.I)
# 05.12 (owner: «чтобы он не говорил: машина это мне дала — нахуй»): the kitchen is not said aloud
_KITCHEN = re.compile(r"\bпо\s+машине\b|\bмашин(?:а|ы|е|у|ой|ная|ные|ных|ную|ного|ном|ным)\b|\bмашинн\w*|\bметк[аиуеой]\w*\b|"
                      r"\bсервер\w*\b|\bв\s+таблиц\w*\b|\bпо\s+таблиц\w*\b", re.I)
_CAR = re.compile(r"водит|за\s+рул|купил|купить|ремонт|гараж|ехал|еду|поехал|авто|колёс|колес|бензин|парков", re.I)
_ASTRO = re.compile(r"асцендент|солнц|лун[аеуыо]|меркури|венер|марс|юпитер|сатурн|уран|нептун|плутон|хирон|знак|"
                    r"градус|дом", re.I)


def _ord_word(n: int, case: str) -> str:
    """An ordinal in words: nom «двадцать седьмой», prep «двадцать седьмом», gen «двадцать седьмого»."""
    if n > 20 and n % 10:
        return ("двадцать " if n < 30 else "тридцать ") + _ord_word(n % 10, case)
    if n == 3:
        return {"prep": "третьем", "gen": "третьего", "nom": "третий"}[case]
    stems = {1: "перв", 2: "втор", 4: "четвёрт", 5: "пят", 6: "шест", 7: "седьм", 8: "восьм", 9: "девят",
             10: "десят", 11: "одиннадцат", 12: "двенадцат", 13: "тринадцат", 14: "четырнадцат", 15: "пятнадцат",
             16: "шестнадцат", 17: "семнадцат", 18: "восемнадцат", 19: "девятнадцат", 20: "двадцат", 30: "тридцат"}
    stem = stems.get(n, str(n))
    nom = "ой" if n in (2, 6, 7, 8) else "ый"
    return stem + {"prep": "ом", "gen": "ого", "nom": nom}[case]


def _date_words(ddmm: str, year: int) -> str:
    d, mo = (int(x) for x in ddmm.split("."))
    try:
        wd = _WD_FULL[date(year, mo, d).weekday()]
    except ValueError:
        return f"{d} {_MONTHS_GEN[mo - 1]}"
    return f"{d} {_MONTHS_GEN[mo - 1]}, {wd}"


SIGN_PREP = ["Овне", "Тельце", "Близнецах", "Раке", "Льве", "Деве", "Весах", "Скорпионе", "Стрельце", "Козероге",
             "Водолее", "Рыбах"]


def _part(hhmm: str) -> str:
    """«утром», «днём», «вечером», «поздно вечером», «ночью» - a time in words, without a number."""
    h = int(hhmm[:2])
    return ("ночью" if h < 5 else "утром" if h < 12 else "днём" if h < 17 else "вечером" if h < 22 else "поздно вечером")


def labels(facts: dict | None, entry: datetime | None = None, tz: str | None = None, lunar_till: str = "",
           now: datetime | None = None, words: bool = False, events: list | None = None) -> dict[str, str]:
    """Every label the brain may write, with the value the voice will say in its place. 05.12 (owner: «посетителю без
    цифр, мне — точные цифры»): words=True - the same facts said in words, without a single number."""
    facts = facts or {}
    zone = ZoneInfo(tz or "Europe/Samara")
    now = (now or datetime.now(timezone.utc)).astimezone(zone)
    if words:
        return _word_labels(facts, entry, zone, lunar_till, now, events or [])
    out: dict[str, str] = {"сейчас": now.strftime("%H:%M")}
    if entry is not None:
        out["вход"] = entry.astimezone(zone).strftime("%H:%M")
    houses = {int(k): v for k, v in (facts.get("houses") or {}).items()}
    entry_day = entry.astimezone(zone).date() if entry is not None else now.date()
    minute = (now.date() - entry_day).days * 1440 + now.hour * 60 + now.minute
    for n, v in sorted(houses.items()):
        frm, to, nxt = v[0], v[1], (v[2] if len(v) > 2 else False)
        day = "завтра " if nxt else ""
        out[f"дом {n}"] = f"{_ord_word(n, 'nom')} дом, {day}с {frm} до {to}"
        out[f"дом {n} с"] = f"{frm}{' завтра' if nxt else ''}"
        out[f"дом {n} до"] = f"{to}{' завтра' if nxt else ''}"
        a, b = _minutes(frm) + (1440 if nxt else 0), _minutes(to) + (1440 if nxt else 0)
        if b <= a:
            b += 1440
        if a <= minute < b:
            out["дом сейчас"] = f"{_ord_word(n, 'nom')} дом"
            out["дом сейчас до"] = f"{to}{' завтра' if nxt else ''}"
    for body, (deg, sign, house) in (facts.get("bodies") or {}).items():
        where = f"в {_ord_word(deg, 'prep')} градусе {SIGN_GEN[sign]}"
        if body != "Асцендент" and house:
            where += f", {'во' if house == 2 else 'в'} {_ord_word(house, 'prep')} доме"
        out[body] = where
    lunar = facts.get("lunar_day")
    if lunar:
        text = f"{_ord_word(int(lunar), 'nom')} лунный день"
        try:
            till = datetime.fromisoformat(lunar_till).astimezone(zone) if lunar_till else None
        except ValueError:
            till = None
        if till is not None:
            text += (f", до восхода Луны {'сегодня' if till.date() == now.date() else 'завтра'} в "
                     f"{till.strftime('%H:%M')}, потом {_ord_word(int(lunar) % 30 + 1, 'nom')}")
        out["лунный день"] = text
    for t in facts.get("times") or []:
        out[f"час {t}"] = t
    for d in facts.get("dates") or []:
        out[f"дата {d}"] = _date_words(d, entry_day.year + (1 if int(d[3:]) < entry_day.month - 1 else 0))
    for e in events or []:
        out[e["kind"]] = (f"{e['at'].day} {_MONTHS_GEN[e['at'].month - 1]} в {e['at']:%H:%M}, Луна в {e['sign']}, "
                          f"в {_ord_word(e['house'] or 0, 'prep')} доме корня ({e['theme']})")
    return out


def _word_labels(facts: dict, entry, zone, lunar_till: str, now: datetime, events: list) -> dict[str, str]:
    from telepat.astro import day_now
    out: dict[str, str] = {"сейчас": day_now.when_words(now, now).replace("сегодня ", ""),
                           "вход": "момент, когда ты зашёл"}
    entry_day = entry.astimezone(zone).date() if entry is not None else now.date()
    line = day_now.timeline([{"n": int(k), "from": v[0], "to": v[1], "next_day": v[2] if len(v) > 2 else False,
                              "theme": ""} for k, v in (facts.get("houses") or {}).items()], entry or now, zone.key)
    cur = day_now.house_at(line, now)
    for h in line:
        n = h["n"]
        # 06.12 (probe: «четвёртый дом, в субботу (5 декабря) поздно вечером» aloud): a visitor hears the time only -
        # no house, no digits
        out[f"дом {n}"] = re.sub(r"\s*\([^)]*\)", "", day_now.when_words(h['start'], now)).strip()
        out[f"дом {n} с"] = "с " + _gen_when(h["start"], now)
        out[f"дом {n} до"] = "до " + _gen_when(h["end"], now)
    if cur is not None:
        out["дом сейчас"] = "этот отрезок дня"
        out["дом сейчас до"] = "до " + _gen_when(cur["end"], now)
    for body, (deg, sign, house) in (facts.get("bodies") or {}).items():
        where = f"в {SIGN_PREP[sign]}"
        if body != "Асцендент" and house:
            where += f", {'во' if house == 2 else 'в'} {_ord_word(house, 'prep')} доме"
        out[body] = where
    lunar = facts.get("lunar_day")
    if lunar:
        text = f"{_ord_word(int(lunar), 'nom')} лунный день"
        try:
            till = datetime.fromisoformat(lunar_till).astimezone(zone) if lunar_till else None
        except ValueError:
            till = None
        if till is not None:
            text += f", до восхода Луны {day_now.when_words(till, now)}"
        out["лунный день"] = text
    for t in facts.get("times") or []:
        out[f"час {t}"] = _part(t)
    for d in facts.get("dates") or []:
        dd, mo = int(d[:2]), int(d[3:])
        out[f"дата {d}"] = f"{_ord_word(dd, 'gen')} {_MONTHS_GEN[mo - 1]}"
    for e in events:
        # 06.12 (probe: «девятого декабря ночью, в девятом доме корня (дальний путь…)» was said aloud): a visitor hears
        # only the day and the part of the day; the house and its theme stay with the brain's reading
        out[e["kind"]] = f"{_ord_word(e['at'].day, 'gen')} {_MONTHS_GEN[e['at'].month - 1]} {day_now.part_word(e['at'])}"
    return out


def _gen_when(dt: datetime, now: datetime) -> str:
    """«сегодняшнего вечера», «завтрашнего утра», «ночи» - after «с» / «до», without a number."""
    from telepat.astro import day_now
    part = {"ночь": "ночи", "утро": "утра", "день": "дня", "вечер": "вечера", "поздний вечер": "позднего вечера"}[
        day_now.part_of_day(dt)]
    days = (dt.date() - now.date()).days
    if part == "ночи":
        return "ночи"
    if days == 0:
        return {"утра": "сегодняшнего утра", "дня": "сегодняшнего дня", "вечера": "сегодняшнего вечера",
                "позднего вечера": "позднего вечера"}[part]
    if days == 1:
        return {"утра": "завтрашнего утра", "дня": "завтрашнего дня", "вечера": "завтрашнего вечера",
                "позднего вечера": "завтрашнего позднего вечера"}[part]
    return part


_LABELIZE_TIME = re.compile(r"(?<![\d:\[])([0-2]\d):([0-5]\d)(?![\d:])")
_LABELIZE_DATE = re.compile(r"(?<![\d.°'\[])(\d{2})\.(\d{2})(?![\d.°'])")


def labelize(text: str, table: dict[str, str]) -> str:
    """05.12 (owner: «чтобы машина давала ему данные, а он не сочинял»): in the machine's texts the brain reads (its
    notes, the days, the 30 days), every time and date of the machine is shown as its label - the brain copies the
    label, the voice says the machine's number. Text inside a label is not touched."""
    if not text or not table:
        return text
    parts = re.split(r"(\[\[[^\[\]]*\]\])", text)
    for i in range(0, len(parts), 2):
        chunk = _LABELIZE_TIME.sub(lambda m: f"[[час {m.group(1)}:{m.group(2)}]]"
                                   if f"час {m.group(1)}:{m.group(2)}" in table else m.group(0), parts[i])
        parts[i] = _LABELIZE_DATE.sub(lambda m: f"[[дата {m.group(1)}.{m.group(2)}]]"
                                      if f"дата {m.group(1)}.{m.group(2)}" in table else m.group(0), chunk)
    return "".join(parts)


def _minutes(hhmm: str) -> int:
    h, m = (int(x) for x in hhmm.split(":")[:2])
    return h * 60 + m


_NOW_LABELS = ("сейчас", "дом сейчас", "дом сейчас до")


def label_list(table: dict[str, str], part: str = "all") -> str:
    """The labels for the brain's prompt, each with its value (so it knows which one to write). part="static" - all but
    the labels of this minute (they live in the cached block of the talk); part="now" - only those of this minute."""
    if not table:
        return ""
    if part == "now":
        return "МЕТКИ ЭТОЙ МИНУТЫ: " + "; ".join(f"[[{k}]] = {table[k]}" for k in _NOW_LABELS if k in table)
    keys = [k for k in table if part == "all" or k not in _NOW_LABELS]
    rows = [f"[[{k}]] = {table[k]}" for k in keys if not k.startswith(("час ", "дата "))]
    times = [k[4:] for k in keys if k.startswith("час ")]
    dates = [k[5:] for k in keys if k.startswith("дата ")]
    return ("ЦИФРЫ — ТОЛЬКО ИЗ РАСЧЁТА. Любое время, градус, номер дома, лунный день, дату и знак планеты пиши ТОЛЬКО "
            "меткой в двойных квадратных скобках, ровно как здесь; голос скажет на её месте точное значение. "
            "Слова «машина», «метка», «расчёт», «сервер», «таблица» вслух не говори никогда — говори от себя, как "
            "живой человек. Своё число — цифрами или словами («тринадцать ноль три», «до четырёх», «до половины "
            "восьмого», «двенадцатый градус», «двадцать шестой лунный день») — не пиши никогда: оно будет вырезано. "
            "НОМЕР ДОМА СЛОВАМИ («первый дом», «во втором доме», «двенадцатый дом») — ТОЖЕ своё число: пиши метку. "
            "Метки нет — число не называй, скажи смыслом («утром», «к вечеру»).\n"
            "Как правильно: «Карта на [[вход]], асцендент [[Асцендент]]». «Сейчас идёт [[дом сейчас]], до [[дом "
            "сейчас до]]: ты в фокусе на себе». «Следом [[дом 2]]: деньги и своё». «С [[дом 4 с]] до [[дом 4 до]] — "
            "дом и близкие». «Луна [[Луна]]». «Новолуние [[новолуние]]».\n"
            "Как НЕЛЬЗЯ (вырежется): «сейчас идёт первый дом», «до восьми вечера», «примерно до половины восьмого», "
            "«в начале второго».\n"
            + "\n".join(rows)
            + (("\nЛюбое время из заметок и расписания — меткой [[час ЧЧ:ММ]], только из этого списка: "
                + ", ".join(times)) if times else "")
            + (("\nЛюбая дата — меткой [[дата ДД.ММ]], только из этого списка: " + ", ".join(dates))
               if dates else ""))


_LABEL = re.compile(r"\[\[\s*([^\[\]]{1,40}?)\s*\]\]")


def _norm(key: str) -> str:
    k = re.sub(r"\s+", " ", key.strip().lower().replace("ё", "е"))
    return k


# 05.12 (owner: «карта — только фон, ни в коем случае не апеллировать ею открыто»): what a visitor never hears
_SKY_TALK = re.compile(r"асцендент|\bградус|\bзнак\w*\s+зодиак|лунн\w*\s+(?:день|дня|цикл)|новолун|полнолун|\bпланет|"
                       r"\bсолнц\w*\s+(?:в|во|стоит|проходит|идёт|идет)\b|\bлун[аеуы]\s+(?:в|во|стоит|идёт|идет|проходит|уходит|"
                       r"возвращается)\b|меркури|венер\w*|\bмарс\w*|юпитер|сатурн|\bуран\w*|нептун|плутон|хирон|"
                       r"квадрат\w*\s+(?:к|с)\b|\bтрин\w*|секстил|оппозици|\bаспект|транзит|гороскоп|\bкарт[аеуыо]\w*\s+вход|"
                       r"\bпо\s+карте\b|\bв\s+карте\b|\bрасклад|\bнебо\b|\bнеба\b|\bдом[ае]?\s+корня|"
                       r"(?:перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|одиннадцат|двенадцат)\w*\s+дом", re.I)


def render(text: str, table: dict[str, str], lead: str = "", used: list | None = None,
           no_sky: bool = False, signs_ok: bool = False) -> tuple[str, list[str]]:
    """The brain's text for the voice: its own numbers cut out, the labels replaced by the machine's values.
    Returns the text and the board's notes about what was cut or dropped. `lead` - the start of the sentence said in
    the piece before (the live avatar voices an answer in pieces: «Асцендент у тебя в Козероге,» | «двенадцатый…»)."""
    if not text:
        return text, []
    lead = (lead or "").rstrip()
    lead = "" if not lead or lead[-1] in ".!?…" else re.split(r"[.!?…]\s", lead)[-1]   # a finished sentence: no lead
    notes: list[str] = []
    index = {_norm(k): v for k, v in (table or {}).items()}
    out = []
    for n, sentence in enumerate(re.split(r"(?<=[.!?…])(?=\s)", text)):
        plain = _LABEL.sub(" ", ((lead + " ") if n == 0 and lead else "") + sentence)
        world = bool(_WORLD.search(plain)) and not _SKY_BODY.search(plain)
        # 05.12: he asked about astrology himself - a sign from the reading may be said (numbers still may not)
        astro = (bool(_ASTRO.search(plain)) or bool(_LABEL.search(sentence))) and not signs_ok
        before = len(notes)
        start = len(out)
        pos = 0
        for m in _LABEL.finditer(sentence):           # the brain's own words between the labels
            out.append(sentence[pos:m.start()] if world else _cut_own(sentence[pos:m.start()], notes, astro))
            value = index.get(_norm(m.group(1)))
            if value and re.match(r"(?:с|со|до|после|к|в|во)\s", value) and out:
                out[-1] = re.sub(r"\s*\b(?:[Сс]|[Сс]о|[Дд]о|[Пп]осле|[Кк]|[Вв]|[Вв]о)\s*$", " ", out[-1])
            if value is None:
                notes.append(f"метка [[{m.group(1)}]] — у машины её нет, не сказана")
            out.append(value or " ")
            if value and used is not None:                # 05.12 (owner): the board shows what was put in
                used.append(f"{m.group(1).strip()} → {value}")
            pos = m.end()
        out.append(sentence[pos:] if world else _cut_own(sentence[pos:], notes, astro))
        own = _LABEL.sub(" ", sentence)
        if no_sky and _SKY_TALK.search(own) and not world:
            del out[start:]                           # a visitor: nothing of the sky aloud
            out.append(" " if sentence[:1].isspace() else "")
            notes.append("фраза про небо — посетителю не сказана")
            continue
        if _KITCHEN.search(own) and not _CAR.search(own):
            del out[start:]                           # «машина посчитала», «по машине», «метка» - not said
            out.append(" " if sentence[:1].isspace() else "")
            notes.append("фраза про «машину» — не сказана")
            continue
        left = "".join(out[start:])
        # 06.12 (probe: «…легче отпускать. С сегодняшнего дня» - a dangling piece): a sentence that is nothing but
        # time words («С позднего вечера до ночи.») says nothing - not said
        if _only_time(left):
            del out[start:]
            out.append(" " if sentence[:1].isspace() else "")
            notes.append("от фразы осталось одно время — не сказана")
            continue
        if len(notes) > before and len(re.findall(r"[а-яёa-z0-9]+", left, re.I)) <= 3:
            del out[start:]                           # the cut left no sense: not said
            out.append(" " if sentence[:1].isspace() else "")
        elif len(notes) > before and _SKY.search(plain) and not _LABEL.search(sentence):
            # the brain named the sky with its own numbers: what it says around them is about a sky it made up
            # (05.12: «Асцендент у тебя в Козероге, двенадцатый градус, образ «лекция и законы»») - not said at all
            del out[start:]
            out.append(" " if sentence[:1].isspace() else "")
            notes.append("фраза о небе со своими числами — не сказана")
    said = "".join(out)
    said = re.sub(r"\b([Вв])о?\s+(?=(?:в|во)\s+(?:\S+\s+)?градус|(?:в|во)\s+\S+ом\s+(?:градус|доме))", "", said)
    if notes:                                         # what the cut left hanging: «примерно,», «Ближе внутри…»
        said = re.sub(r"\b(?:примерно|приблизительно|где-то|ориентировочно)\s*(?=[,.!?…;:])", "", said, flags=re.I)
        said = re.sub(r"\b[Бб]лиже\s+(?!к\b|ко\b)", "", said)
    said = re.sub(r"\s+([,.!?…;:])", r"\1", re.sub(r"[ \t]{2,}", " ", said))
    said = re.sub(r"([,;:])\s*([,;:.!?…])", r"\2", said)
    said = re.sub(r"(^|[.!?…]\s+)([а-яё])", lambda x: x.group(1) + x.group(2).upper() if x.group(1) or not lead
                  and not text[:1].islower() else x.group(0), said.strip())
    said = re.sub(r"^[,;:]\s*", "", said)
    return said, notes


_TIME_WORDS = set("""с со до после к ко в во на и а около ближе примерно сегодня завтра послезавтра вчера сейчас
утро утра утром утру день дня днём днем вечер вечера вечером вечеру ночь ночи ночью поздно позднего позднем поздним
поздний рано раннего раннем раннее ранним сегодняшнего сегодняшнем завтрашнего завтрашнем вчерашнего этого этой
следующего следующей конца начала середины время время понедельник понедельника вторник вторника среда среды среду
четверг четверга пятница пятницы пятницу суббота субботы субботу воскресенье воскресенья полдень полудня полуночи
полночь""".split())


def _only_time(text: str) -> bool:
    words = re.findall(r"[а-яё]+", (text or "").lower())
    return bool(words) and all(w in _TIME_WORDS for w in words)


_HOUSE_CUT = re.compile(rf"\b{_HOUSE}", re.I)


def _cut_own(chunk: str, notes: list[str], astro: bool) -> str:
    for rx in _OWN_NUMBERS:
        def cut(m: re.Match) -> str:
            said = m.group(0).strip()
            notes.append(f"своё число «{said}» — вырезано")
            # 05.12 (owner's log 20:36: «Сейчас идёт, где человек…»): a house named by the brain itself leaves
            # «время» in its place - the sentence keeps its shape, no number is said
            if _HOUSE_CUT.search(said) and not re.match(r"дом", said, re.I):
                return " в это время " if re.match(r"(?:в|во)\s", said, re.I) else " время "
            return " "
        chunk = rx.sub(cut, chunk)
    if astro:
        def cut_sign(m: re.Match) -> str:
            notes.append(f"свой знак «{m.group(0).strip()}» — вырезан")
            return " "
        chunk = _BODY_SIGN.sub(cut_sign, chunk)
    return chunk


# 05.12 (owner): «наши беседы в памяти остаются; главное — чтобы суточный не брал из старого». The memory keeps the
# talks (what he told, the Uranus and the directions he gave himself, what was agreed); only the day of an old chart goes
_DAY_WORDS = re.compile(r"лунн|фаз[аеуы]\s+лун|карт\w*\s+вход|\bвход\w*|посчита\w*|асцендент|сутк|суточ|"
                        r"(?:перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|одиннадцат|двенадцат)\w*\s+дом|"
                        r"\bдом\w*\s+(?:корня|\d)|\d{1,2}-?[йм]?\s+дом", re.I)
_NOW_WORDS = re.compile(r"сегодня|сейчас|завтра|утр|вечер|ноч|днём|днем|этот день|этого дня|к обеду", re.I)
_LIFE_WORDS = re.compile(r"натал|дирекц|прогресс|рожден|соляр|в жизни|по жизни|\b(?:19|20)\d{2}\b", re.I)


_SCRUBBED: dict[str, set] = {}          # session -> the old-day sentences left out of its memory (the board counts)


def scrubbed(session_id: str | None) -> int:
    return len(_SCRUBBED.get(session_id or "", ()))


def scrub(text, session_id: str | None = None):
    """05.12 (owner: «суточный из старого не брать; беседы в памяти остаются»): a memory without the day of an older
    chart. A sentence with a time, a house, a lunar day, the entry chart, or a body of the sky with «сегодня / сейчас /
    вечером…» is left out; the rest of the talks (his life, the natal facts he gave himself) stays."""
    if not isinstance(text, str) or not text:
        return text
    kept = []
    for sentence in re.split(r"(?<=[.!?…\n])\s+", text):
        notes: list[str] = []
        _cut_own(_LABEL.sub(" ", sentence), notes, False)
        life = bool(_LIFE_WORDS.search(sentence))
        day = (_DAY_WORDS.search(sentence) or _LABEL.search(sentence)
               or (_ASTRO.search(sentence) and _NOW_WORDS.search(sentence) and not life)
               or (notes and not life))
        if day:
            if session_id:
                _SCRUBBED.setdefault(session_id, set()).add(hash(sentence.strip()))
            continue
        kept.append(sentence)
    return " ".join(kept).strip()
