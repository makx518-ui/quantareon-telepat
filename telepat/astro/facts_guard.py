"""05.12 (owner): «всё, что касается цифр, идёт машинное — не давать модели самой выдумывать».

Every phrase the avatar is about to say is checked against the machine's entry chart before it is voiced, whatever
brain wrote it (Sonnet, Qwen, GPT): times, a body's degree and sign, a body's house, a house's hours, the lunar day.
A number the machine does not have is replaced by the machine's one; a time with nothing to match is dropped.

The 05.12 log that started it: the machine and Sonnet said house 1 runs 11:03–13:13 and house 2 13:13–14:11; Qwen said
«первый дом до одиннадцати тринадцать, потом до одиннадцати сорока трёх второй».
"""
from __future__ import annotations

import re

# ── the machine's text (the reader's «полочка»): «Луна (душа, …) — 2-й градус Скорпиона, дом 8 (00:08–04:42, ночь)»
_SIGNS = ["Овен", "Телец", "Близнецы", "Рак", "Лев", "Дева", "Весы", "Скорпион", "Стрелец", "Козерог", "Водолей", "Рыбы"]
_SIGN_GEN = ["Овна", "Тельца", "Близнецов", "Рака", "Льва", "Девы", "Весов", "Скорпиона", "Стрельца", "Козерога",
             "Водолея", "Рыб"]
_SIGN_STEMS = ["овн", "овен", "тельц", "телец", "близнец", "рак", "льв", "лев", "дев", "весах", "весов", "весы",
               "скорпион", "стрел", "козерог", "водоле", "рыб"]
_SIGN_OF_STEM = {"овн": 0, "овен": 0, "тельц": 1, "телец": 1, "близнец": 2, "рак": 3, "льв": 4, "лев": 4, "дев": 5,
                 "весах": 6, "весов": 6, "весы": 6, "скорпион": 7, "стрел": 8, "козерог": 9, "водоле": 10, "рыб": 11}
_SIGN_WORD = r"(?:" + "|".join(sorted(_SIGN_STEMS, key=len, reverse=True)) + r")[а-яё]*"

# body -> how it is said (stems, any case); the longer names first («Чёрная Луна» before «Луна»)
_BODIES = [
    ("Чёрная Луна", r"ч[её]рн\w*\s+лун\w*|лилит\w*"), ("Белая Луна", r"бел\w*\s+лун\w*|селен\w*"),
    ("Сев.Узел", r"северн\w*\s+узл\w*|сев\.?\s*узл\w*|раху"), ("Юж.Узел", r"южн\w*\s+узл\w*|юж\.?\s*узл\w*|кету"),
    ("Солнце", r"солнц\w*"), ("Луна", r"лун[аеуыо]\w*(?!\s+д[ен])|луне"), ("Меркурий", r"меркури\w*"),
    ("Венера", r"венер\w*"), ("Марс", r"марс\w*"), ("Юпитер", r"юпитер\w*"), ("Сатурн", r"сатурн\w*"),
    ("Уран", r"уран\w*"), ("Нептун", r"нептун\w*"), ("Плутон", r"плутон\w*"), ("Хирон", r"хирон\w*"),
    ("ASC", r"асцендент\w*|\bASC\b"), ("MC", r"\bMC\b|середин\w*\s+неба"), ("IC", r"\bIC\b"),
    ("DS", r"\bDS\b|десцендент\w*"), ("Чёрная Луна", r"\bЧЛ\b"), ("Белая Луна", r"\bБЛ\b"),
]
_BODY_RE = re.compile("|".join(f"(?P<b{i}>{rx})" for i, (_, rx) in enumerate(_BODIES)), re.I)
_ANGLE_NAME = {"Асцендент": "ASC", "MC": "MC", "IC": "IC", "DS": "DS"}

_LINE = re.compile(r"^\s*(?:▶\s*)?([А-ЯЁA-Z][^\n(—]{0,30}?) \([^)\n]{0,60}\) — (\d+)-й градус ([А-ЯЁ][а-яё]+), дом (\d+)",
                   re.M)
_TAG = re.compile(r'<угол имя="([^"]+)" дом="(\d+)" градус="(\d+)" знак="([^"]+)"')
_NOTE_POS = re.compile(r"(?:\*\*)?([А-ЯЁA-Z][А-ЯЁа-яё.]{1,14}(?: [А-ЯЁа-яё.]{2,10})?)(?: входа)?:(?:\*\*)?\s*(\d+)° "
                       r"([А-ЯЁ][а-яё]+), дом (\d+)")
_HHMM = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")


def _sign_index(word: str) -> int | None:
    w = (word or "").lower().replace("ё", "е")
    for stem in sorted(_SIGN_OF_STEM, key=len, reverse=True):
        if w.startswith(stem):
            return _SIGN_OF_STEM[stem]
    return None


def _body_name(text: str) -> str | None:
    t = (text or "").strip()
    if t in _ANGLE_NAME:
        return _ANGLE_NAME[t]
    m = _BODY_RE.fullmatch(t) or _BODY_RE.match(t)
    if m:
        return _BODIES[int(m.lastgroup[1:])][0]
    return None


def machine_facts(polka: str = "", hours: list | None = None, lunar_day=None, texts: tuple = (), asc: str = "") -> dict:
    """What the machine knows about this chart, compactly (kept with the chart in the store)."""
    bodies: dict[str, list[int]] = {}
    for name, deg, sign, house in _LINE.findall(polka or ""):
        body, s = _body_name(name), _sign_index(sign)
        if body and s is not None and body not in bodies:
            bodies[body] = [int(deg), s, int(house)]
    for name, house, deg, sign in _TAG.findall(polka or ""):
        body, s = _body_name(name), _sign_index(sign)
        if body and s is not None:
            bodies[body] = [int(deg), s, int(house)]
    for t in texts:                                   # Sonnet's notes (they were written from the machine) - a fallback
        for name, deg, sign, house in _NOTE_POS.findall(t or ""):
            body, s = _body_name(name), _sign_index(sign)
            if body and s is not None and body not in bodies:
                bodies[body] = [int(deg), s, int(house)]
    m = re.match(r"\s*([А-ЯЁ][а-яё]+)\s+(\d+)", asc or "")        # the chart's own «Козерог 12»
    if m and "ASC" not in bodies and _sign_index(m.group(1)) is not None:
        bodies["ASC"] = [int(m.group(2)), _sign_index(m.group(1)), 1]
    houses = {}
    for h in hours or []:
        try:
            houses[str(int(h["n"]))] = [str(h["from"]), str(h["to"])]
        except (KeyError, TypeError, ValueError):
            continue
    times = set()
    for t in (polka, *texts, *[f"{a} {b}" for a, b in houses.values()]):
        for hh, mm in _HHMM.findall(t or ""):
            times.add(int(hh) * 60 + int(mm))
    try:
        lunar = int(lunar_day) if lunar_day is not None else None
    except (TypeError, ValueError):
        lunar = None
    return {"bodies": bodies, "houses": houses, "times": sorted(times), "lunar_day": lunar}


# ── numbers said in words
_UNITS = {"ноль": 0, "нуля": 0, "один": 1, "одна": 1, "одного": 1, "одной": 1, "одну": 1, "два": 2, "две": 2, "двух": 2,
          "три": 3, "трёх": 3, "трех": 3, "четыре": 4, "четырёх": 4, "четырех": 4, "пять": 5, "пяти": 5, "шесть": 6,
          "шести": 6, "семь": 7, "семи": 7, "восемь": 8, "восьми": 8, "девять": 9, "девяти": 9}
_TEENS = {"десять": 10, "десяти": 10, "одиннадцать": 11, "одиннадцати": 11, "двенадцать": 12, "двенадцати": 12,
          "тринадцать": 13, "тринадцати": 13, "четырнадцать": 14, "четырнадцати": 14, "пятнадцать": 15,
          "пятнадцати": 15, "шестнадцать": 16, "шестнадцати": 16, "семнадцать": 17, "семнадцати": 17,
          "восемнадцать": 18, "восемнадцати": 18, "девятнадцать": 19, "девятнадцати": 19}
_TENS = {"двадцать": 20, "двадцати": 20, "тридцать": 30, "тридцати": 30, "сорок": 40, "сорока": 40,
         "пятьдесят": 50, "пятидесяти": 50}
_NUM_WORD = "|".join(sorted([*_UNITS, *_TEENS, *_TENS], key=len, reverse=True))
_NUM = rf"(?:(?:{'|'.join(_TENS)})(?:\s+(?:{'|'.join(_UNITS)}))?|{'|'.join(_TEENS)}|{'|'.join(_UNITS)})"


def _words_value(text: str) -> int | None:
    words = text.lower().split()
    if not words:
        return None
    if len(words) == 1:
        w = words[0]
        return _UNITS.get(w, _TEENS.get(w, _TENS.get(w)))
    if len(words) == 2 and words[0] in _TENS and words[1] in _UNITS:
        return _TENS[words[0]] + _UNITS[words[1]]
    if len(words) == 2 and words[0] in ("ноль", "нуля") and words[1] in _UNITS:
        return _UNITS[words[1]]
    return None


# «до одиннадцати тринадцать», «в тринадцать ноль три», «с четырнадцати одиннадцати» - an hour and minutes in words
_PREP = r"(?:до|с|со|от|в|во|к|ко|после|около|на|между|и)"
_WORD_TIME = re.compile(rf"\b(?P<prep>{_PREP})\s+(?P<h>{_NUM})\s+(?P<m>(?:ноль|нуля)\s+(?:{'|'.join(_UNITS)})|{_NUM})\b",
                        re.I)
_DIGIT_TIME = re.compile(rf"(?:\b(?P<prep>{_PREP})\s+)?(?<![\d:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\d:])", re.I)

# ordinals: «двенадцатом градусе», «во втором доме», «двадцать шестой лунный день»
_ORD_STEMS = [("перв", 1), ("втор", 2), ("трет", 3), ("четв[её]рт", 4), ("пят", 5), ("шест", 6), ("седьм", 7),
              ("восьм", 8), ("девят", 9), ("десят", 10), ("одиннадцат", 11), ("двенадцат", 12), ("тринадцат", 13),
              ("четырнадцат", 14), ("пятнадцат", 15), ("шестнадцат", 16), ("семнадцат", 17), ("восемнадцат", 18),
              ("девятнадцат", 19), ("двадцат", 20), ("тридцат", 30)]
_ORD = r"(?:(?:двадцать|тридцать)\s+)?(?:" + "|".join(s for s, _ in _ORD_STEMS) + r")[а-яё]*"
_ORD_OR_DIGIT = rf"(?:\d{{1,2}}(?:-?[а-яё]{{1,3}})?|{_ORD})"


def _ord_value(text: str) -> int | None:
    t = text.lower().replace("ё", "е").strip()
    m = re.match(r"^(\d{1,2})", t)
    if m:
        return int(m.group(1))
    base = 0
    if t.startswith("двадцать "):
        base, t = 20, t[len("двадцать "):]
    elif t.startswith("тридцать "):
        base, t = 30, t[len("тридцать "):]
    for stem, n in sorted(_ORD_STEMS, key=lambda s: -len(s[0])):
        if re.match(stem.replace("[её]", "е"), t):
            return base + n
    return None


def _ord_word(n: int, like: str) -> str:
    """The ordinal n in the same case as the word it replaces (ом/ем - prepositional, ого/его - genitive, else nominative)."""
    end = like.lower()
    case = "prep" if re.search(r"(ом|ем)$", end) else "gen" if re.search(r"(ого|его)$", end) else "nom"
    if re.fullmatch(r"\d{1,2}", like.strip()):
        return str(n)
    if re.match(r"^\d", like):
        return f"{n}-{'м' if case == 'prep' else 'го' if case == 'gen' else 'й'}"
    if n > 20 and n % 10:
        return ("двадцать " if n < 30 else "тридцать ") + _ord_word(n % 10, like)
    stems = {1: "перв", 2: "втор", 3: "трет", 4: "четвёрт", 5: "пят", 6: "шест", 7: "седьм", 8: "восьм", 9: "девят",
             10: "десят", 11: "одиннадцат", 12: "двенадцат", 13: "тринадцат", 14: "четырнадцат", 15: "пятнадцат",
             16: "шестнадцат", 17: "семнадцат", 18: "восемнадцат", 19: "девятнадцат", 20: "двадцат", 30: "тридцат"}
    stem = stems.get(n, str(n))
    if n == 3:
        return {"prep": "третьем", "gen": "третьего", "nom": "третий"}[case]
    nom = "ой" if n in (2, 6, 7, 8) else "ый"
    return stem + {"prep": "ом", "gen": "ого", "nom": nom}[case]


def _fmt(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _known(t: int, times: list[int], tolerance: int = 1) -> bool:
    return any(abs(t - k) <= tolerance or abs(t - k) >= 1440 - tolerance for k in times)


_HOUSE_IN = re.compile(rf"(?P<n>{_ORD_OR_DIGIT})\s+дом\w*|дом\w*\s+(?P<n2>\d{{1,2}})\b", re.I)


def _house_of(sentence: str) -> int | None:
    found = _bodies_in(sentence)
    for m in _HOUSE_IN.finditer(sentence):
        if _nearest_body(found, m.start()) is None:          # «Луна в восьмом доме» is the Moon's house, not hours
            return _ord_value(m.group("n") or m.group("n2") or "")
    return None


def _sentences(text: str):
    start = 0
    for m in re.finditer(r"[.!?…]+(?:\s+|$)", text):
        yield start, m.end()
        start = m.end()
    if start < len(text):
        yield start, len(text)


def check(text: str, facts: dict | None, now_minutes: int | None = None, before: str = "") -> tuple[str, list[str]]:
    """The phrase with every number the machine does not have replaced by the machine's one; and what was fixed.
    `before` - what was already said of the same answer: the live avatar voices an answer in pieces, and the start of
    a sentence («Сейчас идёт первый дом,») may be in the piece before («до одиннадцати тринадцать…»)."""
    if not text or not facts:
        return text, []
    times = list(facts.get("times") or [])
    if now_minutes is not None:
        times.append(now_minutes)
    houses = {int(k): v for k, v in (facts.get("houses") or {}).items()}
    bodies = facts.get("bodies") or {}
    fixes: list[str] = []
    out = []
    lead = re.split(r"[.!?…]\s", before or "")[-1] if before else ""
    for a, b in _sentences(text):
        s = text[a:b]
        ctx = (lead + " ") if a == 0 and lead else ""            # the unfinished sentence of the previous piece
        s = _fix_times(s, times, houses, fixes, ctx)
        s = _fix_degrees(s, bodies, fixes, ctx)
        s = _fix_body_houses(s, bodies, fixes, ctx)
        s = _fix_lunar_day(s, facts.get("lunar_day"), fixes)
        if fixes:
            s = _prepositions(s)
        out.append(s)
    return "".join(out), fixes


_ORD_NOT_VTOR = ("перв|трет|четв|пят|шест|седьм|восьм|девят|десят|одиннадц|двенадц|тринадц|четырнадц|пятнадц|шестнадц|"
                 "семнадц|восемнадц|девятнадц|двадц|тридц")


def _prepositions(s: str) -> str:
    """«во восьмом» -> «в восьмом», «в втором» -> «во втором» after a number was replaced."""
    s = re.sub(rf"\b([Вв])о (?=(?:{_ORD_NOT_VTOR})[а-яё]*\s+(?:градус|дом))", r"\1 ", s)
    return re.sub(r"\b([Вв]) (?=втор[а-яё]*\s+(?:градус|дом))", r"\1о ", s)


def _fix_times(s: str, times: list[int], houses: dict, fixes: list[str], ctx: str = "") -> str:
    if not times and not houses:
        return s
    house = _house_of(ctx + s)
    found = [(m, "w") for m in _WORD_TIME.finditer(s)] + [(m, "d") for m in _DIGIT_TIME.finditer(s)]
    for m, kind in sorted(found, key=lambda x: -x[0].start()):
        if kind == "w":
            h, mi = _words_value(m.group("h")), _words_value(m.group("m"))
        else:
            h, mi = int(m.group("h")), int(m.group("m"))
        if h is None or mi is None or not (0 <= h <= 23 and 0 <= mi <= 59):
            continue
        t = h * 60 + mi
        prep = (m.group("prep") or "").lower()
        new = None
        if house in houses and prep in ("до", "с", "со", "от", "после"):
            # 05.12: «первый дом, до одиннадцати тринадцать» - a house's own time is its bound, nothing else
            frm, to = houses[house]
            bound = frm if prep in ("с", "со", "от") else to
            hh, mm = (int(x) for x in bound.split(":"))
            if abs(hh * 60 + mm - t) <= 1:
                continue
            new = bound
        elif _known(t, times):
            continue
        if new is None and times and not _known(t, times):
            near = min(times, key=lambda k: min(abs(t - k), 1440 - abs(t - k)))
            if min(abs(t - near), 1440 - abs(t - near)) <= 20:
                new = _fmt(near)
        said = m.group(0)
        if new is None:
            fixes.append(f"время «{said.strip()}» — у машины его нет, убрано")
            capital = said[:1].isupper()
            s = s[:m.start()] + (s[m.end():].lstrip() if m.start() == 0 else s[m.end():])
            s = re.sub(r"\s+([,.!?…])", r"\1", re.sub(r"\s{2,}", " ", s))
            if capital:                                       # «Около 19:47 придёт…» -> «Придёт…»
                s = re.sub(r"^(\s*)([а-яё])", lambda x: x.group(1) + x.group(2).upper(), s)
            continue
        lead = (m.group("prep") + " ") if m.group("prep") else ""
        fixes.append(f"время «{said.strip()}» → «{lead}{new}» (машина)")
        s = s[:m.start()] + lead + new + s[m.end():]
    return s


_DEGREE = re.compile(rf"(?P<n>{_ORD_OR_DIGIT})\s*(?:°|градус\w*)\s+(?P<sign>{_SIGN_WORD})", re.I)


def _bodies_in(s: str):
    return [(m.start(), _BODIES[int(m.lastgroup[1:])][0]) for m in _BODY_RE.finditer(s)]


def _nearest_body(found, pos: int):
    before = [(p, name) for p, name in found if p < pos]
    return before[-1][1] if before else None


def _fix_degrees(s: str, bodies: dict, fixes: list[str], ctx: str = "") -> str:
    if not bodies:
        return s
    found = _bodies_in(ctx + s)
    for m in reversed(list(_DEGREE.finditer(s))):
        body = _nearest_body(found, len(ctx) + m.start())
        if body not in bodies:
            continue
        deg, sign, _house = bodies[body]
        said_deg, said_sign = _ord_value(m.group("n")), _sign_index(m.group("sign"))
        if said_deg == deg and said_sign == sign:
            continue
        word = m.group(0)
        n_part = _ord_word(deg, m.group("n"))
        rest = word[len(m.group("n")):m.start("sign") - m.start()]
        new = n_part + rest + (_SIGN_GEN[sign] if said_sign != sign else m.group("sign"))
        fixes.append(f"{body}: «{word}» → «{new}» (машина)")
        s = s[:m.start()] + new + s[m.end():]
    return s


_BODY_HOUSE = re.compile(rf"\b(?:в|во)\s+(?P<n>{_ORD_OR_DIGIT})\s+дом(?:е|у)\b", re.I)


def _fix_body_houses(s: str, bodies: dict, fixes: list[str], ctx: str = "") -> str:
    if not bodies:
        return s
    found = _bodies_in(ctx + s)
    for m in reversed(list(_BODY_HOUSE.finditer(s))):
        body = _nearest_body(found, len(ctx) + m.start())
        if body not in bodies:
            continue
        house = bodies[body][2]
        said = _ord_value(m.group("n"))
        if said == house:
            continue
        word = m.group("n")
        new_n = _ord_word(house, word)
        prep = "во" if new_n.startswith("втор") else "в"
        new = f"{prep} {new_n} доме"
        fixes.append(f"{body}: «{m.group(0)}» → «{new}» (машина)")
        s = s[:m.start()] + new + s[m.end():]
    return s


_LUNAR = re.compile(rf"(?P<n>{_ORD_OR_DIGIT})\s+лунн\w*\s+(?:день|дня|дне|сутки|суток)", re.I)


def _fix_lunar_day(s: str, lunar_day, fixes: list[str]) -> str:
    if not lunar_day:
        return s
    allowed = {int(lunar_day), int(lunar_day) % 30 + 1}          # the next one begins at the next moonrise
    for m in reversed(list(_LUNAR.finditer(s))):
        said = _ord_value(m.group("n"))
        if said in allowed or said is None:
            continue
        new_n = _ord_word(int(lunar_day), m.group("n"))
        fixes.append(f"лунный день «{m.group('n')}» → «{new_n}» (машина)")
        s = s[:m.start("n")] + new_n + s[m.end("n"):]
    return s
