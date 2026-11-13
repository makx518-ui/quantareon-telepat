"""12.11 (owner): the live avatar's own astrology instrument - the sky at any moment and the events of any
period, a year back or forward and more. The same Swiss Ephemeris that Kerykeion (Astro-Fractal, the live
wheel) uses; the western (tropical) zodiac; times in the talk's own time zone.

  moment(when)        - where every planet stands (sign, degree, retrograde), the Moon's phase, the main
                        aspects between the planets;
  period(start, end)  - by date: planets turning retrograde / direct, sign changes, new and full moons,
                        eclipses, exact aspects of the slow planets.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import swisseph as swe

DEFAULT_TZ = os.getenv("TELEPAT_SKY_TZ", "Europe/Samara")      # Ижевск (UTC+4)

try:                                              # the very ephemeris files Kerykeion ships with
    import kerykeion as _k
    _EPHE = os.path.join(os.path.dirname(_k.__file__), "sweph")
except Exception:                                 # without them Swiss Ephemeris uses its own formulas
    _EPHE = ""


def _ready() -> None:
    """The ephemeris path is kept per thread by Swiss Ephemeris - set it in the thread that counts."""
    if _EPHE:
        swe.set_ephe_path(_EPHE)

SIGNS = ["Овен", "Телец", "Близнецы", "Рак", "Лев", "Дева", "Весы", "Скорпион", "Стрелец", "Козерог",
         "Водолей", "Рыбы"]
SIGNS_TO = ["Овен", "Телец", "Близнецы", "Рак", "Лев", "Деву", "Весы", "Скорпион", "Стрелец", "Козерог",
            "Водолей", "Рыбы"]
SIGNS_OF = ["Овна", "Тельца", "Близнецов", "Рака", "Льва", "Девы", "Весов", "Скорпиона", "Стрельца", "Козерога",
            "Водолея", "Рыб"]
SIGNS_IN = ["Овне", "Тельце", "Близнецах", "Раке", "Льве", "Деве", "Весах", "Скорпионе", "Стрельце",
            "Козероге", "Водолее", "Рыбах"]
PLANETS = [("Солнце", swe.SUN), ("Луна", swe.MOON), ("Меркурий", swe.MERCURY), ("Венера", swe.VENUS),
           ("Марс", swe.MARS), ("Юпитер", swe.JUPITER), ("Сатурн", swe.SATURN), ("Уран", swe.URANUS),
           ("Нептун", swe.NEPTUNE), ("Плутон", swe.PLUTO), ("Хирон", swe.CHIRON),
           ("Лунный узел", swe.TRUE_NODE)]
RETRO_ABLE = [p for p in PLANETS if p[0] not in ("Солнце", "Луна", "Лунный узел")]
SLOW = [p for p in PLANETS if p[0] in ("Юпитер", "Сатурн", "Уран", "Нептун", "Плутон")]
ASPECTS = [(0, "соединение"), (60, "секстиль"), (90, "квадрат"), (120, "трин"), (180, "оппозиция")]
MAX_DAYS = int(os.getenv("TELEPAT_SKY_MAX_DAYS", "800"))         # a period of up to ~2 years at once
FAST_DAYS = int(os.getenv("TELEPAT_SKY_FAST_DAYS", "62"))        # the fast planets' aspects: windows up to 2 months


def _jd(moment: datetime) -> float:
    u = moment.astimezone(timezone.utc)
    return swe.julday(u.year, u.month, u.day, u.hour + u.minute / 60 + u.second / 3600)


def _dt(jd: float, tz: ZoneInfo) -> datetime:
    y, m, d, h = swe.revjul(jd)
    base = datetime(y, m, d, tzinfo=timezone.utc) + timedelta(hours=h)
    return base.astimezone(tz)


def _pos(jd: float, body: int) -> tuple[float, float]:
    res = swe.calc_ut(jd, body, swe.FLG_SPEED)[0]
    return res[0] % 360.0, res[3]


def _sign(lon: float) -> tuple[int, str]:
    i = int(lon // 30) % 12
    deg = lon - i * 30
    return i, f"{int(deg)}°{int((deg % 1) * 60):02d}′"


def _when(t: datetime) -> str:
    return t.strftime("%d.%m.%Y %H:%M")


def moment(when: datetime | None = None, tz_name: str | None = None, *, aspects: bool = True) -> str:
    _ready()
    tz = ZoneInfo(tz_name or DEFAULT_TZ)
    when = (when or datetime.now(tz)).astimezone(tz)
    jd = _jd(when)
    lines, lons = [], {}
    for name, body in PLANETS:
        lon, speed = _pos(jd, body)
        lons[name] = lon
        i, deg = _sign(lon)
        retro = ((" ретроградная" if name == "Венера" else " ретроградный")
                 if speed < 0 and name != "Лунный узел" else "")
        lines.append(f"{name} в {SIGNS_IN[i]} {deg}{retro}")
    elong = (lons["Луна"] - lons["Солнце"]) % 360
    phase = ("новолуние" if elong < 12 or elong > 348 else "растущая Луна" if elong < 168
             else "полнолуние" if elong < 192 else "убывающая Луна")
    found_aspects = []
    names = [p[0] for p in PLANETS if p[0] not in ("Лунный узел",)] if aspects else []
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            d = abs(lons[names[a]] - lons[names[b]]) % 360
            d = min(d, 360 - d)
            for angle, title in ASPECTS:
                orb = 6 if "Луна" in (names[a], names[b]) or "Солнце" in (names[a], names[b]) else 4
                if abs(d - angle) <= orb:
                    found_aspects.append(f"{names[a]} — {names[b]}: {title} (орб {abs(d - angle):.1f}°)")
    return (f"Небо на {_when(when)} ({tz.key}): " + "; ".join(lines) + f". Фаза: {phase}."
            + (" Аспекты: " + "; ".join(found_aspects) + "." if found_aspects else ""))


def _bisect(f, a: float, b: float, steps: int = 40) -> float:
    fa = f(a)
    for _ in range(steps):
        m = (a + b) / 2
        fm = f(m)
        if (fa < 0) == (fm < 0):
            a, fa = m, fm
        else:
            b = m
    return (a + b) / 2


def _wrap(x: float) -> float:
    """An angle difference brought into -180..180."""
    return (x + 180.0) % 360.0 - 180.0


def period(start: date, end: date, tz_name: str | None = None) -> str:
    _ready()
    tz = ZoneInfo(tz_name or DEFAULT_TZ)
    if end < start:
        start, end = end, start
    if (end - start).days > MAX_DAYS:
        end = start + timedelta(days=MAX_DAYS)
    jd0 = _jd(datetime(start.year, start.month, start.day, tzinfo=tz))
    jd1 = _jd(datetime(end.year, end.month, end.day, 23, 59, tzinfo=tz))
    events: list[tuple[float, str]] = []

    # planets turning retrograde / direct (the speed changes its sign), to the minute
    for name, body in RETRO_ABLE:
        step = 0.5
        t, prev = jd0, _pos(jd0, body)[1]
        while t < jd1:
            t2 = min(t + step, jd1)
            sp = _pos(t2, body)[1]
            if (prev < 0) != (sp < 0):
                x = _bisect(lambda j: _pos(j, body)[1], t, t2)
                i, deg = _sign(_pos(x, body)[0])
                what = "разворачивается назад (ретроград)" if sp < 0 else "выходит из ретрограда (директный)"
                events.append((x, f"{name} {what} на {deg} {SIGNS_OF[i]}"))
            t, prev = t2, sp

    # sign changes (also back, while retrograde)
    for name, body in PLANETS:
        if name == "Луна":
            continue
        step = 0.5
        t = jd0
        prev = int(_pos(t, body)[0] // 30)
        while t < jd1:
            t2 = min(t + step, jd1)
            cur = int(_pos(t2, body)[0] // 30)
            if cur != prev:
                border = (max(prev, cur) if abs(prev - cur) == 1 else 0) * 30.0
                x = _bisect(lambda j: _wrap(_pos(j, body)[0] - border), t, t2)
                back = _pos(x, body)[1] < 0
                events.append((x, f"{name} {'возвращается' if back else 'входит'} в {SIGNS_TO[cur % 12]}"))
            t, prev = t2, cur

    # new and full moons (the Moon-Sun angle passes 0° / 180°)
    def elong(j: float) -> float:
        return (_pos(j, swe.MOON)[0] - _pos(j, swe.SUN)[0]) % 360.0

    t = jd0
    while t < jd1:
        t2 = min(t + 0.25, jd1)
        for target, title in ((0.0, "Новолуние"), (180.0, "Полнолуние")):
            a, b = _wrap(elong(t) - target), _wrap(elong(t2) - target)
            if a < 0 <= b and abs(a - b) < 90:
                x = _bisect(lambda j, tg=target: _wrap(elong(j) - tg), t, t2)
                i, deg = _sign(_pos(x, swe.MOON)[0])
                events.append((x, f"{title} в {SIGNS_IN[i]} {deg}"))
        t = t2

    # eclipses
    t = jd0
    while t < jd1:
        try:
            res = swe.sol_eclipse_when_glob(t, swe.FLG_SWIEPH, 0)
            x = res[1][0]
        except Exception:
            break
        if x > jd1:
            break
        i, deg = _sign(_pos(x, swe.SUN)[0])
        events.append((x, f"Солнечное затмение в {SIGNS_IN[i]} {deg}"))
        t = x + 20
    t = jd0
    while t < jd1:
        try:
            res = swe.lun_eclipse_when(t, swe.FLG_SWIEPH, 0)
            x = res[1][0]
        except Exception:
            break
        if x > jd1:
            break
        i, deg = _sign(_pos(x, swe.MOON)[0])
        events.append((x, f"Лунное затмение в {SIGNS_IN[i]} {deg}"))
        t = x + 20

    # 12.11 (owner: «он должен видеть всё небо»): exact aspects between ALL the planets (and Chiron).
    # The Moon's aspects - for a short period (3 days or less), otherwise there are hundreds of them.
    # A long period (over FAST_DAYS) keeps the aspects of the slow planets and Mars only, so the answer
    # stays readable - for the fast ones the avatar asks a shorter window.
    days = jd1 - jd0
    bodies = [p for p in PLANETS if p[0] != "Лунный узел" and (p[0] != "Луна" or days <= 3.01)]
    if days > FAST_DAYS:
        bodies = [p for p in bodies if p[0] in ("Марс", "Юпитер", "Сатурн", "Уран", "Нептун", "Плутон", "Хирон")]
    step = 0.04 if any(p[0] == "Луна" for p in bodies) else 0.25
    grid = [jd0 + i * step for i in range(int(days / step) + 2)]
    lon = {name: [_pos(j, body)[0] for j in grid] for name, body in bodies}
    for x_i in range(len(bodies)):
        for y_i in range(x_i + 1, len(bodies)):
            (na, ba), (nb, bb) = bodies[x_i], bodies[y_i]
            la, lb = lon[na], lon[nb]
            for angle, title in ASPECTS:
                for sign in ((1,) if angle in (0, 180) else (1, -1)):
                    ang = angle * sign
                    prev = _wrap(la[0] - lb[0] - ang)
                    for k in range(1, len(grid)):
                        cur = _wrap(la[k] - lb[k] - ang)
                        if (prev < 0) != (cur < 0) and abs(prev - cur) < 30:
                            def gap(j, ba=ba, bb=bb, ang=ang):
                                return _wrap(_pos(j, ba)[0] - _pos(j, bb)[0] - ang)
                            x = _bisect(gap, grid[k - 1], grid[k])
                            if jd0 <= x <= jd1:
                                exact = {"соединение": "точное", "оппозиция": "точная"}.get(title, "точный")
                                events.append((x, f"{na} и {nb}: {exact} {title}"))
                        prev = cur

    events.sort()
    seen, out = set(), []
    for x, text in events:
        when = _dt(x, tz)
        key = (text, when.strftime("%Y%m%d%H"))
        if key in seen:
            continue
        seen.add(key)
        out.append(f"{_when(when)} — {text}")
    head = f"События неба с {start:%d.%m.%Y} по {end:%d.%m.%Y} (время {tz.key}):"
    return head + ("\n" + "\n".join(out) if out else " заметных событий нет.")


_DATE = r"(\d{4})-(\d{1,2})-(\d{1,2})"


def answer(request: str, tz_name: str | None = None) -> str | None:
    """The avatar's request in a hidden mark: «2026-12-10 14:00» (a moment), «2026-12-01 .. 2026-12-31»
    (a period), «сейчас»."""
    text = (request or "").strip().lower()
    if text in ("сейчас", "now", ""):
        return moment(None, tz_name)
    dates = re.findall(_DATE, text)
    try:
        if len(dates) >= 2:
            (y1, m1, d1), (y2, m2, d2) = dates[0], dates[1]
            return period(date(int(y1), int(m1), int(d1)), date(int(y2), int(m2), int(d2)), tz_name)
        if len(dates) == 1:
            y, m, d = (int(v) for v in dates[0])
            hm = re.search(r"(\d{1,2}):(\d{2})", text)
            tz = ZoneInfo(tz_name or DEFAULT_TZ)
            when = datetime(y, m, d, int(hm.group(1)) if hm else 12, int(hm.group(2)) if hm else 0, tzinfo=tz)
            return moment(when, tz_name)
    except (ValueError, OverflowError):
        return None
    return None
