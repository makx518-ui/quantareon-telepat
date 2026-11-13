"""12.11 (owner): «пусть пишут ему текстом, а не цифрами» - numbers the way they are said in Russian.

Qwen turned «82,66 ₽» into «восемьдесят два с половиной», «84%» into «почти сто процентов», «17:22» into
«пять минут шестого». The services give the avatar ready words instead of figures, in the right case:
«плюс один градус», «восемьдесят четыре процента», «восемьдесят два рубля шестьдесят шесть копеек».
"""

from __future__ import annotations

_UNITS = {"m": ["ноль", "один", "два"], "f": ["ноль", "одна", "две"], "n": ["ноль", "одно", "два"]}
_ONES = ["", "", "", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять", "одиннадцать",
         "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать", "семнадцать",
         "восемнадцать", "девятнадцать"]
_TENS = ["", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят",
         "девяносто"]
_HUNDREDS = ["", "сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот",
             "девятьсот"]


def plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(int(n)) % 100
    if 11 <= n <= 19:
        return many
    n %= 10
    return one if n == 1 else few if 2 <= n <= 4 else many


def _small(n: int, gender: str) -> list[str]:
    """1..999 in words."""
    words = []
    if n >= 100:
        words.append(_HUNDREDS[n // 100])
        n %= 100
    if n >= 20:
        words.append(_TENS[n // 10])
        n %= 10
    if n >= 3:
        words.append(_ONES[n])
    elif n in (1, 2):
        words.append(_UNITS[gender][n])
    return words


def cardinal(n: int, gender: str = "m") -> str:
    """0 .. 999 999 999 in words: 72485 → «семьдесят две тысячи четыреста восемьдесят пять»."""
    n = int(n)
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + cardinal(-n, gender)
    words = []
    millions, rest = divmod(n, 1_000_000)
    thousands, units = divmod(rest, 1000)
    if millions:
        words += _small(millions, "m") + [plural(millions, "миллион", "миллиона", "миллионов")]
    if thousands:
        words += _small(thousands, "f") + [plural(thousands, "тысяча", "тысячи", "тысяч")]
    if units:
        words += _small(units, gender)
    return " ".join(words)


def count(n: int, one: str, few: str, many: str, gender: str = "m") -> str:
    """«три метра», «восемьдесят четыре процента», «одна тысяча»."""
    return cardinal(n, gender) + " " + plural(n, one, few, many)


def degrees(v) -> str:
    """+1 → «плюс один градус», −3 → «минус три градуса», 0 → «ноль градусов»."""
    try:
        n = round(float(v))
    except (TypeError, ValueError):
        return "неизвестно"
    sign = "плюс " if n > 0 else "минус " if n < 0 else ""
    return sign + count(abs(n), "градус", "градуса", "градусов")


def percent(v) -> str:
    return count(round(float(v)), "процент", "процента", "процентов")


def meters_per_second(v) -> str:
    return count(round(float(v)), "метр", "метра", "метров") + " в секунду"


def millimeters(v) -> str:
    x = float(v)
    if x < 0.75:
        return "меньше миллиметра"
    half = round(x * 2) / 2
    whole = int(half)
    if half == 1.5:
        return "полтора миллиметра"
    if half != whole:            # «два с половиной миллиметра», «семь с половиной миллиметров»
        return cardinal(whole) + " с половиной " + plural(whole, "миллиметра", "миллиметра", "миллиметров")
    return count(whole, "миллиметр", "миллиметра", "миллиметров")


def rubles(v) -> str:
    """82.66 → «восемьдесят два рубля шестьдесят шесть копеек»."""
    kop_total = round(float(v) * 100)
    rub, kop = divmod(abs(kop_total), 100)
    if rub == 0 and kop:
        return count(kop, "копейка", "копейки", "копеек", "f")
    out = count(rub, "рубль", "рубля", "рублей")
    if kop:
        out += " " + count(kop, "копейка", "копейки", "копеек", "f")
    return out


def rubles_change(diff) -> str:
    """+0.11 → «на одиннадцать копеек дороже», −1.05 → «на один рубль пять копеек дешевле»."""
    d = float(diff)
    if round(abs(d) * 100) == 0:
        return "столько же, как в прошлый раз"
    size = rubles(abs(d)).replace("одна копейка", "одну копейку")
    return "на " + size + (" дороже" if d > 0 else " дешевле") + ", чем в прошлый раз"


def rubles_round(v) -> str:
    """A big sum in rubles to the thousand: 6 008 939 → «шесть миллионов девять тысяч рублей»."""
    n = round(float(v) / 1000) * 1000 if float(v) >= 100_000 else round(float(v))
    return count(n, "рубль", "рубля", "рублей")


def dollars(v) -> str:
    x = float(v)
    if x >= 100:
        return count(round(x), "доллар", "доллара", "долларов")
    cents = round(x * 100)
    d, c = divmod(cents, 100)
    out = count(d, "доллар", "доллара", "долларов")
    if c:
        out += " " + count(c, "цент", "цента", "центов")
    return out


def change_percent(v) -> str:
    """−1.6 → «подешевел примерно на полтора процента» (to the half; «на» + accusative)."""
    x = float(v)
    half = round(abs(x) * 2) / 2
    if half == 0:
        return "почти не изменился"
    whole = int(half)
    if half == 0.5:
        size = "на полпроцента"
    elif half == 1.5:
        size = "на полтора процента"
    elif half != whole:
        size = "на " + cardinal(whole) + " с половиной " + plural(whole, "процента", "процента", "процентов")
    else:
        size = "на " + count(whole, "процент", "процента", "процентов")
    return ("подорожал примерно " if x > 0 else "подешевел примерно ") + size


_DAY_ORD = ["", "первое", "второе", "третье", "четвёртое", "пятое", "шестое", "седьмое", "восьмое", "девятое",
            "десятое", "одиннадцатое", "двенадцатое", "тринадцатое", "четырнадцатое", "пятнадцатое",
            "шестнадцатое", "семнадцатое", "восемнадцатое", "девятнадцатое", "двадцатое", "двадцать первое",
            "двадцать второе", "двадцать третье", "двадцать четвёртое", "двадцать пятое", "двадцать шестое",
            "двадцать седьмое", "двадцать восьмое", "двадцать девятое", "тридцатое", "тридцать первое"]
_ORD_UNITS = ["", "первого", "второго", "третьего", "четвёртого", "пятого", "шестого", "седьмого", "восьмого",
              "девятого"]
_ORD_TEENS = ["десятого", "одиннадцатого", "двенадцатого", "тринадцатого", "четырнадцатого", "пятнадцатого",
              "шестнадцатого", "семнадцатого", "восемнадцатого", "девятнадцатого"]
_ORD_TENS = ["", "", "двадцатого", "тридцатого", "сорокового", "пятидесятого", "шестидесятого",
             "семидесятого", "восьмидесятого", "девяностого"]
_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
           "ноября", "декабря"]


def year_genitive(y: int) -> str:
    """2026 → «две тысячи двадцать шестого», 1998 → «тысяча девятьсот девяносто восьмого»."""
    if y == 2000:
        return "двухтысячного"
    head, tail = divmod(y, 100)
    prefix = cardinal(head * 100, "f").replace("одна тысяча", "тысяча")
    if tail == 0:
        return prefix + "-го"
    if tail < 10:
        last = _ORD_UNITS[tail]
    elif tail < 20:
        last = _ORD_TEENS[tail - 10]
    else:
        last = (_TENS[tail // 10] + " " + _ORD_UNITS[tail % 10]) if tail % 10 else _ORD_TENS[tail // 10]
    return prefix + " " + last


def date_words(d) -> str:
    """«двенадцатое ноября две тысячи двадцать шестого года»."""
    return f"{_DAY_ORD[d.day]} {_MONTHS[d.month - 1]} {year_genitive(d.year)} года"


_DAY_GEN = ["", "первого", "второго", "третьего", "четвёртого", "пятого", "шестого", "седьмого", "восьмого",
            "девятого", "десятого", "одиннадцатого", "двенадцатого", "тринадцатого", "четырнадцатого",
            "пятнадцатого", "шестнадцатого", "семнадцатого", "восемнадцатого", "девятнадцатого", "двадцатого",
            "двадцать первого", "двадцать второго", "двадцать третьего", "двадцать четвёртого", "двадцать пятого",
            "двадцать шестого", "двадцать седьмого", "двадцать восьмого", "двадцать девятого", "тридцатого",
            "тридцать первого"]


def _clock(h: int, m: int) -> str:
    """13.11 (check): Qwen turned «двадцать тридцать семь» into «одиннадцать двадцать семь вечера» - the
    sky's times come the way they are said: «восемь тридцать семь вечера», «шесть тринадцать утра»."""
    if m == 0 and h == 12:
        return "полдень"
    if m == 0 and h == 0:
        return "полночь"
    part = "ночи" if h < 4 else "утра" if h < 12 else "дня" if h < 17 else "вечера"
    h12 = h % 12 or 12
    if m == 0:
        return "ровно " + cardinal(h12) + " " + part
    return cardinal(h12) + " " + ("ноль " + cardinal(m, "f") if m < 10 else cardinal(m, "f")) + " " + part


def _day(d, today, genitive: bool) -> str:
    """«сегодня», «завтра», «вчера» or «тринадцатого ноября [две тысячи двадцать седьмого года]»."""
    from datetime import timedelta
    if today is not None:
        if d == today:
            return "сегодня"
        if d == today + timedelta(days=1):
            return "завтра"
        if d == today - timedelta(days=1):
            return "вчера"
    words = (_DAY_GEN if genitive else _DAY_ORD)[d.day] + " " + _MONTHS[d.month - 1]
    if today is None or d.year != today.year:
        words += " " + year_genitive(d.year) + " года"
    return words


def degrees_minutes(deg: int, minutes: int) -> str:
    """5°02′ → «пять градусов и две минуты» (13.11: Qwen took «десять градусов одиннадцать минут» for
    «одиннадцать градусов» - the «и» keeps them apart)."""
    out = count(deg, "градус", "градуса", "градусов")
    if minutes:
        out += " и " + count(minutes, "минута", "минуты", "минут", "f")
    return out


# 13.11 (owner's board): «в Овне» was heard as «вовне» - every sign is said as «в знаке Овна»
_SIGN_IN = {"Овне": "Овна", "Тельце": "Тельца", "Близнецах": "Близнецов", "Раке": "Рака", "Льве": "Льва",
            "Деве": "Девы", "Весах": "Весов", "Скорпионе": "Скорпиона", "Стрельце": "Стрельца",
            "Козероге": "Козерога", "Водолее": "Водолея", "Рыбах": "Рыб"}
_SIGN_TO = {"Овен": "Овна", "Телец": "Тельца", "Близнецы": "Близнецов", "Рак": "Рака", "Лев": "Льва",
            "Деву": "Девы", "Дева": "Девы", "Весы": "Весов", "Скорпион": "Скорпиона", "Стрелец": "Стрельца",
            "Козерог": "Козерога", "Водолей": "Водолея", "Рыбы": "Рыб"}


def signs_in_words(text: str) -> str:
    import re
    text = re.sub(r"\bв(?:о)? (" + "|".join(_SIGN_IN) + r")\b(\s+(?=(?:[а-яё]+ ){1,3}градус))?",
                  lambda m: "в знаке " + _SIGN_IN[m.group(1)] + (", " if m.group(2) else ""), text)
    text = re.sub(r"\bвходит в (" + "|".join(_SIGN_TO) + r")\b", lambda m: "входит в знак " + _SIGN_TO[m.group(1)], text)
    text = re.sub(r"(минут[аы]?|градус(?:а|ов)?) (ретроградн\w+)", r"\1, \2", text)
    text = re.sub(r"\b(минут[аы]?|градус(?:а|ов)?) (" + "|".join(_SIGN_IN.values()) + r")\b", r"\1 знака \2", text)
    return text


def _orb(value: float) -> str:
    total = round(value * 60)
    deg, minutes = divmod(total, 60)
    if deg == 0:
        return count(minutes, "минута", "минуты", "минут", "f")
    return degrees_minutes(deg, minutes)


# 13.11 (owner): «пропиши ему точность по орбисам» - the avatar does not judge closeness itself (Qwen called a
# trine of 1°54′ «точный» and Mars 24°26′ / Jupiter 25°36′ «в одном градусе»); every aspect carries a ready
# label: up to half a degree - exact, up to 1.5° - nearly exact, up to 3° - in force, wider - in the background
ORB_EXACT, ORB_NEAR, ORB_FORCE = 0.5, 1.5, 3.0
_GENDER = {"соединение": "n", "оппозиция": "f", "квадрат": "m", "трин": "m", "секстиль": "m"}


def orb_label(aspect: str, orb: float) -> str:
    g = _GENDER.get(aspect, "m")
    exact = {"m": "точный", "n": "точное", "f": "точная"}[g]
    wide = {"m": "широкий", "n": "широкое", "f": "широкая"}[g]
    if orb <= ORB_EXACT:
        return exact
    if orb <= ORB_NEAR:
        return "почти " + exact
    if orb <= ORB_FORCE:
        return "в силе, не точн" + {"m": "ый", "n": "ое", "f": "ая"}[g]
    return wide + ", на фоне"


def _aspect_orb(m) -> str:
    orb = float(m.group(2).replace(",", "."))
    return f"{m.group(1)} ({orb_label(m.group(1), orb)}, расхождение {_orb(orb)}"


def sky_words(text: str, today=None) -> str:
    """13.11 (owner): the sky in words too - Qwen turned «орб 0.7°» into «ноль градусов семь минут» and
    missed «13.11.2026 19:53 — Меркурий выходит из ретрограда». Dates, times, degrees and orbs - as said:
    «сегодня в девятнадцать пятьдесят три», «пять градусов две минуты», «расхождение сорок две минуты».
    The marks' own format ([[небо: ГГГГ-ММ-ДД ...]]) is left as it is."""
    import re
    from datetime import date

    def dt(m) -> date | None:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None

    text = re.sub(r"\s*\((?:время )?[A-Z][A-Za-z_]+/[A-Za-z_]+\)", " (время местное)", text or "")
    text = text.replace("время местное (время местное)", "время местное")

    def span(m):
        a = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        b = date(int(m.group(6)), int(m.group(5)), int(m.group(4)))
        start = "сегодняшнего дня" if a == today else _day(a, today, True)
        return "с " + start + " по " + _day(b, today, False)
    text = re.sub(r"\bс (\d{2})\.(\d{2})\.(\d{4}) по (\d{2})\.(\d{2})\.(\d{4})", span, text)

    def now_at(m):
        return m.group(1) + " " + _clock(int(m.group(5)), int(m.group(6)))
    text = re.sub(r"\b(Сейчас) (\d{2})\.(\d{2})\.(\d{4}) (\d{1,2}):(\d{2})", now_at, text)

    def on_moment(m):
        d = dt(m)
        if d is None:
            return m.group(0)
        when = _day(d, today, False)
        return "на " + ("сегодня" if when == "сегодня" else when) + ", " + _clock(int(m.group(4)), int(m.group(5)))
    text = re.sub(r"\bна (\d{2})\.(\d{2})\.(\d{4}) (\d{1,2}):(\d{2})", on_moment, text)

    def moment(m):
        d = dt(m)
        if d is None:
            return m.group(0)
        return _day(d, today, True) + " в " + _clock(int(m.group(4)), int(m.group(5)))
    text = re.sub(r"\b(\d{2})\.(\d{2})\.(\d{4}) (\d{1,2}):(\d{2})", moment, text)

    def bare(m):
        d = dt(m)
        return _day(d, today, False) if d else m.group(0)
    text = re.sub(r"\b(\d{2})\.(\d{2})\.(\d{4})\b", bare, text)

    text = re.sub(r"(соединение|оппозиция|квадрат|трин|секстиль)\s*\(орб (\d+(?:[.,]\d+)?)°", _aspect_orb, text)
    text = re.sub(r"\bорб (\d+(?:[.,]\d+)?)°", lambda m: "расхождение " + _orb(float(m.group(1).replace(",", "."))), text)
    text = re.sub(r"\bна (\d{1,2})°(\d{2})′", lambda m: "в точке " + degrees_minutes(int(m.group(1)), int(m.group(2))), text)
    text = re.sub(r"(\d{1,2})°(\d{2})′", lambda m: degrees_minutes(int(m.group(1)), int(m.group(2))), text)
    return signs_in_words(text)
