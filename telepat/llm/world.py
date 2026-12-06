"""12.11 (owner): the live avatar knows the world - exact services besides the internet search.

Hidden marks at the end of an answer (never spoken), the server answers in a moment:
  [[погода: город]]                         now + today + next days (Гидрометцентр observation in Russia,
  [[погода: город, ГГГГ-ММ-ДД]]              Open-Meteo for the rest; forecast up to 16 days, the past
  [[погода: город, ГГГГ-ММ-ДД .. ГГГГ-ММ-ДД]]  from the Open-Meteo archive)
  [[время: город]]                          the time and date in any city
  [[курс: что]]                             the Bank of Russia rates and crypto (CoinGecko)
The same sources as the site (functions/api/pogoda.js): Гидрометцентр first, Open-Meteo where it has no
station. All free, no keys. The internet search itself stays in web_lookup.py (Perplexity).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import httpx

from telepat.llm import say_ru as say

logger = logging.getLogger(__name__)

TIMEOUT = 6.0
_CACHE: dict[str, tuple[float, object]] = {}

_WMO = {0: "ясно", 1: "в основном ясно", 2: "переменная облачность", 3: "пасмурно", 45: "туман",
        48: "туман с изморозью", 51: "слабая морось", 53: "морось", 55: "сильная морось",
        56: "ледяная морось", 57: "сильная ледяная морось", 61: "небольшой дождь", 63: "дождь",
        65: "сильный дождь", 66: "ледяной дождь", 67: "сильный ледяной дождь", 71: "небольшой снег",
        73: "снег", 75: "сильный снег", 77: "снежная крупа", 80: "небольшой ливень", 81: "ливень",
        82: "сильный ливень", 85: "снегопад", 86: "сильный снегопад", 95: "гроза",
        96: "гроза с градом", 99: "сильная гроза с градом"}
_DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
           "октября", "ноября", "декабря"]
_HERE = {"", "здесь", "тут", "у меня", "у нас", "у собеседника", "сейчас", "мой город", "его город"}


def _cached(key: str, ttl: float):
    hit = _CACHE.get(key)
    return hit[1] if hit and time.monotonic() - hit[0] < ttl else None


def _keep(key: str, value):
    _CACHE[key] = (time.monotonic(), value)
    return value


def _t(v) -> str:
    try:
        n = round(float(v))
    except (TypeError, ValueError):
        return "?"
    return ("+" if n > 0 else "−" if n < 0 else "") + str(abs(n)) + "°"


_ONES = ["ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять",
         "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
         "семнадцать", "восемнадцать", "девятнадцать"]
_TENS = {2: "двадцать", 3: "тридцать", 4: "сорок", 5: "пятьдесят"}


def _num(n: int, feminine: bool = False) -> str:
    if n < 20:
        word = _ONES[n]
    else:
        word = _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if feminine:
        word = re.sub(r"\bодин$", "одна", re.sub(r"\bдва$", "две", word))
    return word


def time_words(when) -> str:
    """12.11 (owner's board): Qwen turned «17:22» into «пять минут шестого» - the time is given to him in
    words, the way it is said: «семнадцать двадцать две», «семнадцать ноль пять», «ровно семнадцать»."""
    h, m = when.hour, when.minute
    if m == 0:
        return "ровно " + _num(h)
    return _num(h) + " " + ("ноль " + _num(m, True) if m < 10 else _num(m, True))


def day_words(d: date) -> str:
    """12.11 (owner): in words - «четверг, двенадцатое ноября две тысячи двадцать шестого года»."""
    return f"{_DAYS[d.weekday()]}, {say.date_words(d)}"


# ----- places -----

async def _geocode(name: str, count: int = 5, language: str = "ru") -> list[dict]:
    key = f"geo:{name.lower()}:{count}:{language}"
    hit = _cached(key, 7 * 86400)
    if hit is not None:
        return hit
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.get("https://geocoding-api.open-meteo.com/v1/search",
                                 params={"name": name[:60], "count": count, "language": language, "format": "json"})
            r.raise_for_status()
            return _keep(key, r.json().get("results") or [])
    except Exception as exc:
        logger.warning("Geocoding failed: %s", type(exc).__name__)
        return []


async def place(name: str) -> dict | None:
    """A city by name, in any case («в Ижевске», «в Казани», «в Мадриде») - Open-Meteo geocoding.
    The site's way (web_router._найти_город): the name, then without the last letters, then with the vowel
    put back; an exact name wins over a longer one (Мадрид, not Мадридехос)."""
    name = re.sub(r"\s+", " ", (name or "").strip(" .,!?«»\"'"))
    if len(name) < 2:
        return None
    hit = _cached("place:" + name.lower(), 7 * 86400)
    if hit:
        return hit
    low = name.lower()
    variants = [low]
    # 06.12 (the English page): a name in Latin letters («London», «Lisbon») is looked up in English as it is - the
    # Russian endings below and the Russian names of the answers made «London» a village in Pakistan
    latin = not re.search(r"[а-яё]", low)
    if latin:
        answers = await _geocode(low, 10, "en")
        best = []
        for m in answers:
            got = (m.get("name") or "").lower()
            score = 0 if got == low else 1 if got.startswith(low) else None
            if score is None:
                continue
            town = str(m.get("feature_code") or "").startswith("PPL")
            best.append((score, not town, -(m.get("population") or 0), len(got), m))
        if not best:
            return None
        best.sort(key=lambda b: b[:4])
        m = best[0][4]
        return _keep("place:" + name.lower(), {
            "city": m.get("name") or name, "region": m.get("admin1") or "", "country": m.get("country") or "",
            "country_code": m.get("country_code") or "", "lat": float(m["latitude"]), "lon": float(m["longitude"]),
            "tz": m.get("timezone") or "UTC"})
    if len(low) > 2:          # «в Уфе» → Уфа, «в Дубае» → Дубай, «в Казани» → Казань
        variants += [low[:-1] + "а", low[:-1] + "ь", low[:-1] + "й", low[:-1], low[:-1] + "я"]
    if len(low) > 4:
        variants += [low[:-2], low[:-2] + "а", low[:-2] + "я", low[:-2] + "й"]
    variants = [v for v in dict.fromkeys(variants) if len(v) >= 2]
    # 12.11 (check): «в Казани» found Kazan in Turkey first, «в Перми» a village in Georgia - all the
    # variants are asked at once and among exact names the biggest city wins (Казань, Пермь)
    variants = variants[:10]
    answers = await asyncio.gather(*[_geocode(v) for v in variants])
    best = []
    for i, (v, results) in enumerate(zip(variants, answers)):
        stem = v[:max(3, len(v) - 1)]
        for m in results:
            got = (m.get("name") or "").lower()
            score = 0 if got == v else 1 if got.startswith(v) else 2 if got.startswith(stem) else None
            if score is None:
                continue
            town = str(m.get("feature_code") or "").startswith("PPL")     # a town, not an island or a region
            best.append((score, not town, -(m.get("population") or 0), i, len(got), m))
    if not best:
        return None
    best.sort(key=lambda b: b[:5])
    m = best[0][5]
    return _keep("place:" + name.lower(), {
        "city": m.get("name") or name, "region": m.get("admin1") or "", "country": m.get("country") or "",
        "country_code": m.get("country_code") or "", "lat": float(m["latitude"]), "lon": float(m["longitude"]),
        "tz": m.get("timezone") or "UTC"})


def _where(p: dict) -> str:
    extra = ", ".join(x for x in (p.get("region"), p.get("country")) if x and x != p.get("city"))
    return p.get("city", "") + (f" ({extra})" if extra else "")


# ----- time -----

async def local_time(query: str, here: dict | None = None) -> str | None:
    p = here if (query or "").strip().lower() in _HERE and here else await place(query)
    if not p:
        return None
    try:
        now = datetime.now(ZoneInfo(p.get("tz") or "UTC"))
    except Exception:
        return None
    diff = ""
    if here and here.get("tz") and p is not here:
        try:
            mine = datetime.now(ZoneInfo(here["tz"]))
            delta = ((now.utcoffset() or timedelta(0)) - (mine.utcoffset() or timedelta(0))).total_seconds() / 3600
            whom = here.get("city") or "у собеседника"
            hours = (say.count(int(abs(delta)), "час", "часа", "часов") if abs(delta) == int(abs(delta))
                     else say.cardinal(int(abs(delta))) + " с половиной часа")
            diff = (f" Разница с {'городом ' + whom if here.get('city') else 'собеседником'}: " + (
                "нет, время то же." if delta == 0 else
                f"там на {hours} {'больше' if delta > 0 else 'меньше'}, чем у собеседника "
                f"(у него сейчас {time_words(mine)})."))
        except Exception:
            diff = ""
    return f"{_where(p)}: сейчас {time_words(now)}, {day_words(now.date())}.{diff}"


# ----- weather -----

_MONTHS_GEN = {m: i + 1 for i, m in enumerate(["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
                                                "августа", "сентября", "октября", "ноября", "декабря"])}


def _grab(text: str, pattern: str):
    m = re.search(pattern, text)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ".").replace("−", "-"))
    except ValueError:
        return None


def parse_hydromet(text: str) -> dict | None:
    """13.11 (owner): «надо, чтобы первым из Гидрометцентра брал» - everything the station observes:
    «13 ноября, 04:00 (время местное) Атмосферное давление на уровне станции, мм рт.ст. 747 Температура
    воздуха, °C 0 Относительная влажность, % 94.3 Снег слабый непрерывный Направление ветра юго-восточный
    Средняя скорость ветра, м/с 5 Порывы, м/с 8 Балл общей облачности 10 …»."""
    temp = _grab(text, r"Температура воздуха,\s*°?C\s*([−-]?\d+(?:[.,]\d+)?)")
    if temp is None or not -100 < temp < 65:
        return None
    out = {"temp": temp,
           "humidity": _grab(text, r"Относительная влажность,\s*%\s*(\d+(?:[.,]\d+)?)"),
           "wind": _grab(text, r"Средняя скорость ветра,\s*м/с\s*(\d+(?:[.,]\d+)?)"),
           "gust": _grab(text, r"Порывы,\s*м/с\s*(\d+(?:[.,]\d+)?)"),
           "pressure": _grab(text, r"давление на уровне станции,\s*мм рт\.\s*ст\.\s*(\d+(?:[.,]\d+)?)"),
           "cloud": _grab(text, r"Балл общей облачности\s*(\d+)")}
    m = re.search(r"Относительная влажность,\s*%\s*[\d.,]+\s*(.*?)\s*(?:Направление ветра|Средняя скорость|"
                  r"Порывы|Балл общей|Горизонтальная|$)", text)
    phen = (m.group(1).strip(" .,") if m else "")
    out["phenomenon"] = phen.lower() if phen and not re.search(r"\d|,\s*%", phen) and len(phen) < 60 else ""
    d = re.search(r"Направление ветра\s*([а-яё]+(?:-[а-яё]+)?)", text)
    out["direction"] = d.group(1) if d and d.group(1) not in ("Средняя", "Порывы") else ""
    w = re.search(r"(\d{1,2})\s+([а-я]+),\s*(\d{1,2}):(\d{2})\s*\(время местное\)", text)
    out["when"] = (int(w.group(1)), _MONTHS_GEN.get(w.group(2), 0), int(w.group(3)), int(w.group(4))) if w else None
    return out


def _sky_from_cloud(cloud) -> str:
    if cloud is None:
        return ""
    c = int(cloud)
    return "ясно" if c <= 2 else "переменная облачность" if c <= 6 else "облачно" if c <= 9 else "пасмурно"


def _age_words(when, tz: str) -> tuple[str, float]:
    """How long ago the station looked: «меньше часа назад», «час назад», «три часа назад»."""
    if not when:
        return "", 0.0
    try:
        now = datetime.now(ZoneInfo(tz or "Europe/Moscow"))
        seen = now.replace(month=when[1] or now.month, day=when[0], hour=when[2], minute=when[3], second=0,
                           microsecond=0)
        if seen > now + timedelta(hours=1):
            seen = seen.replace(year=seen.year - 1)
    except Exception:
        return "", 0.0
    hours = (now - seen).total_seconds() / 3600
    if hours < 0.75:
        return "меньше часа назад", hours
    n = max(1, round(hours))
    return ("час назад" if n == 1 else say.count(n, "час", "часа", "часов") + " назад"), hours


async def _hydromet(lat: float, lon: float) -> dict | None:
    """Гидрометцентр's observation near the point (as the site's /api/pogoda) - all the station gives."""
    key = f"hmc:{lat:.2f},{lon:.2f}"
    hit = _cached(key, 900)
    if hit:
        return hit
    try:
        async with httpx.AsyncClient(timeout=3.5) as client:
            r = await client.post("https://meteoinfo.ru/hmc-output/observ/obs.php", data={
                "lang": "ru-RU", "id_city": "russia/moscow-area/moscow", "need_loc": "1",
                "lat_loc": str(lat), "lon_loc": str(lon), "has_db": "1", "lstan": "0"},
                headers={"accept": "application/json"})
            r.raise_for_status()
            data = r.json()
    except Exception as exc:
        logger.info("Hydromet failed: %s", type(exc).__name__)
        return None
    try:
        links = str(data[6][0] or "")
        station = re.search(r'href="/forecasts/(russia/[^"<>]+)"', links)
        html = str(data[5][0] or "")
    except Exception:
        return None
    if not station:
        return None
    text = re.sub(r"<[^>]*>", " ", html).replace("&nbsp;", " ").replace("&#160;", " ")
    text = re.sub(r"&deg;|&#176;", "°", text)
    text = re.sub(r"\s+", " ", text)
    obs = parse_hydromet(text)
    return _keep(key, obs) if obs else None


class _Ready(Exception):
    def __init__(self, data):
        self.data = data


def _parse_weather_query(query: str) -> tuple[str, date | None, date | None]:
    parts = [x.strip() for x in (query or "").split(",")]
    city, rest = parts[0], ",".join(parts[1:])
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", rest or query or "")
    if not rest and dates:
        city = ""
    try:
        start = date.fromisoformat(dates[0]) if dates else None
        end = date.fromisoformat(dates[1]) if len(dates) > 1 else start
    except ValueError:
        start = end = None
    return city, start, end


def _day_line(d: date, code, tmax, tmin, rain, chance, wind) -> str:
    """12.11 (owner): in words, ready to be said - no figures for the avatar to turn into words."""
    bits = [f"минимум {say.degrees(tmin)}, максимум {say.degrees(tmax)}"]
    if rain:
        bits.append("осадки " + say.millimeters(rain)
                    + (f" (вероятность {say.percent(chance)})" if chance is not None else ""))
    if wind is not None:
        bits.append("ветер " + say.meters_per_second(wind))
    cond = _WMO.get(int(code), "погода") if code is not None else "погода"
    return f"{day_words(d)}: {cond}, " + ", ".join(bits)


async def weather(query: str, here: dict | None = None) -> str | None:
    city, start, end = _parse_weather_query(query)
    p = here if city.lower() in _HERE and here else await place(city)
    if not p:
        return None
    tz = p.get("tz") or "auto"
    try:
        today = datetime.now(ZoneInfo(p["tz"])).date() if p.get("tz") else date.today()
    except Exception:
        today = date.today()
    if start and end and end < start:
        start, end = end, start
    if start and (end - start).days > 31:
        end = start + timedelta(days=31)
    daily = "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max"
    lines = []
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            if start and start < today - timedelta(days=90):
                r = await client.get("https://archive-api.open-meteo.com/v1/archive", params={
                    "latitude": p["lat"], "longitude": p["lon"], "start_date": start.isoformat(),
                    "end_date": min(end, today - timedelta(days=2)).isoformat(),
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
                    "timezone": tz, "wind_speed_unit": "ms"})
                r.raise_for_status()
                d = r.json().get("daily") or {}
                for i, day in enumerate(d.get("time") or []):
                    lines.append(_day_line(date.fromisoformat(day), d["weather_code"][i], d["temperature_2m_max"][i],
                                           d["temperature_2m_min"][i], d["precipitation_sum"][i], None,
                                           d["wind_speed_10m_max"][i]))
                head = f"Погода в прошлом (архив Open-Meteo), {_where(p)}:"
                return head + "\n" + "\n".join(lines[:32]) if lines else None
            if start and start > today + timedelta(days=15):
                return (f"{_where(p)}: на {day_words(start)} точного прогноза ещё нет — прогноз погоды бывает "
                        f"самое большее на шестнадцать дней вперёд, до {day_words(today + timedelta(days=15))}.")
            past = max(0, (today - start).days) if start else 0
            fkey = f"fc:{p['lat']:.2f},{p['lon']:.2f}:{min(past, 92)}"
            data = _cached(fkey, 600)
            if data is not None:
                raise _Ready(data)
            r = await client.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": p["lat"], "longitude": p["lon"],
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,"
                           "wind_speed_10m,wind_gusts_10m,precipitation",
                "daily": daily, "timezone": tz, "forecast_days": 16, "past_days": min(past, 92),
                "wind_speed_unit": "ms"})
            r.raise_for_status()
            data = _keep(fkey, r.json())
    except _Ready as ready:
        data = ready.data
    except Exception as exc:
        logger.warning("Weather failed: %s", type(exc).__name__)
        return None
    d = data.get("daily") or {}
    days = [date.fromisoformat(x) for x in d.get("time") or []]
    # 12.11 (owner): only what was asked - «какая погода?» is now and today; the days only when asked
    want_from, want_to = (start, end) if start else (today, today)
    for i, day in enumerate(days):
        if want_from <= day <= want_to:
            lines.append(_day_line(day, d["weather_code"][i], d["temperature_2m_max"][i], d["temperature_2m_min"][i],
                                   d["precipitation_sum"][i], d["precipitation_probability_max"][i],
                                   d["wind_speed_10m_max"][i]))
    head = f"Погода, {_where(p)}."
    if not start or start <= today <= end:
        c = data.get("current") or {}
        hmc = None
        if p.get("country_code", "").upper() in ("RU", "") and p.get("lat") is not None:
            hmc = await _hydromet(p["lat"], p["lon"])
        age, hours = _age_words((hmc or {}).get("when"), p.get("tz") or "")
        # 12.11 (owner's board): no clock times in the weather - Qwen took «17:15 местного» for the time;
        # 13.11 (owner): no «ощущается как» - «-4» was heard as the temperature («если ноль — ноль и всё»)
        if hmc and hours <= 6:
            # 13.11 (owner): «первым из Гидрометцентра» - all the station observed; Open-Meteo only fills a gap
            sky_now = hmc.get("phenomenon") or _sky_from_cloud(hmc.get("cloud")) or _WMO.get(
                int(c.get("weather_code") or 0), "")
            bits = [say.degrees(hmc["temp"])] + ([sky_now] if sky_now else [])
            wind = hmc.get("wind") if hmc.get("wind") is not None else c.get("wind_speed_10m")
            if hmc.get("direction") == "штиль" or (hmc.get("wind") is not None and round(hmc["wind"]) == 0):
                bits.append("штиль")
            elif wind is not None:
                bits.append("ветер " + (hmc["direction"] + ", " if hmc.get("direction") else "")
                            + say.meters_per_second(wind))
            if hmc.get("gust"):
                bits.append("в порывах " + say.meters_per_second(hmc["gust"]))
            hum = hmc.get("humidity") if hmc.get("humidity") is not None else c.get("relative_humidity_2m")
            if hum is not None:
                bits.append("влажность " + say.percent(hum))
            if hmc.get("pressure"):
                bits.append("давление " + say.count(round(hmc["pressure"]), "миллиметр", "миллиметра",
                                                    "миллиметров") + " ртутного столба")
            head += (" Сейчас, по метеостанции Гидрометцентра" + (f" ({age})" if age else "") + ": "
                     + ", ".join(bits) + ".")
        else:
            head += (f" Сейчас (Open-Meteo): {say.degrees(c.get('temperature_2m'))}, "
                     f"{_WMO.get(int(c.get('weather_code') or 0), 'погода')}, "
                     f"ветер {say.meters_per_second(c.get('wind_speed_10m') or 0)}, "
                     f"в порывах {say.meters_per_second(c.get('wind_gusts_10m') or 0)}, "
                     f"влажность {say.percent(c.get('relative_humidity_2m') or 0)}.")
    return (head + ("\nСегодня" if not start else "\nПо дням") + ":\n" + "\n".join(lines) if lines else head).strip()


# ----- rates -----

_FIAT = {"доллар": "USD", "usd": "USD", "бакс": "USD", "евро": "EUR", "eur": "EUR", "юан": "CNY", "cny": "CNY",
         "лари": "GEL", "gel": "GEL", "фунт": "GBP", "gbp": "GBP", "тенге": "KZT", "лир": "TRY", "драм": "AMD",
         "дирхам": "AED", "франк": "CHF", "иен": "JPY", "йен": "JPY", "гривн": "UAH", "белорус": "BYN",
         "сум": "UZS", "рупи": "INR", "бат": "THB", "вон": "KRW", "злот": "PLN", "манат": "AZN", "сом": "KGS"}
_CRYPTO = {"биткоин": "bitcoin", "биткойн": "bitcoin", "btc": "bitcoin", "эфир": "ethereum", "эфириум": "ethereum",
           "eth": "ethereum", "тон": "the-open-network", "ton": "the-open-network", "солан": "solana",
           "sol": "solana", "usdt": "tether", "тезер": "tether", "тетер": "tether", "xrp": "ripple",
           "рипл": "ripple", "догикоин": "dogecoin", "доги": "dogecoin", "doge": "dogecoin"}
_CRYPTO_NAMES = {"bitcoin": "Биткоин", "ethereum": "Эфир", "the-open-network": "TON", "solana": "Solana",
                 "tether": "USDT", "ripple": "XRP", "dogecoin": "Dogecoin"}


async def rates(query: str) -> str | None:
    q = (query or "").lower()
    fiat = [code for word, code in _FIAT.items() if word in q]
    crypto = [cid for word, cid in _CRYPTO.items() if re.search(r"(?<![а-яa-z])" + re.escape(word), q)]
    if not fiat and not crypto:
        fiat, crypto = ["USD", "EUR", "CNY"], ["bitcoin", "ethereum"]
    fiat, crypto = list(dict.fromkeys(fiat)), list(dict.fromkeys(crypto))
    lines = []
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        if fiat:
            try:
                data = _cached("cbr", 1800)
                if data is None:
                    r = await client.get("https://www.cbr-xml-daily.ru/daily_json.js")
                    r.raise_for_status()
                    data = _keep("cbr", r.json())
                when = str(data.get("Date") or "")[:10]
                for code in fiat:
                    v = (data.get("Valute") or {}).get(code)
                    if not v:
                        continue
                    per = float(v["Value"]) / float(v["Nominal"] or 1)
                    was = float(v["Previous"]) / float(v["Nominal"] or 1)
                    lines.append(f"{v.get('Name')}: {say.rubles(per)} ({say.rubles_change(per - was)})")
                if lines:
                    try:
                        when = say.date_words(date.fromisoformat(when))
                    except ValueError:
                        pass
                    lines.insert(0, f"Курс Банка России на {when}:")
            except Exception as exc:
                logger.warning("CBR rates failed: %s", type(exc).__name__)
        if crypto:
            try:
                r = await client.get("https://api.coingecko.com/api/v3/simple/price", params={
                    "ids": ",".join(crypto), "vs_currencies": "usd,rub", "include_24hr_change": "true"})
                r.raise_for_status()
                data = r.json()
                got = []
                for cid in crypto:
                    v = data.get(cid)
                    if v:
                        ch = v.get("usd_24h_change")
                        got.append(f"{_CRYPTO_NAMES.get(cid, cid)}: {say.dollars(v.get('usd'))}, это примерно "
                                   f"{say.rubles_round(v.get('rub'))}"
                                   + (f"; за сутки {say.change_percent(ch)}" if ch is not None else ""))
                if got:
                    lines.append("Криптовалюты сейчас (CoinGecko):")
                    lines += got
            except Exception as exc:
                logger.warning("Crypto rates failed: %s", type(exc).__name__)
    return "\n".join(lines) or None


# ----- the one entry -----

KINDS = {"погода": "weather", "время": "time", "курс": "rate", "курсы": "rate"}
LABELS = {"sky": ("Смотрю небо", "Небо: главные события сегодня и завтра (расчёт движка Керикион)"),
          "weather": ("Смотрю погоду", "Точная погода (Гидрометцентр, Open-Meteo)"),
          "time": ("Смотрю время", "Точное время"),
          "rate": ("Смотрю курсы", "Курсы (Банк России, CoinGecko)")}


_SLOW = {"Марс", "Юпитер", "Сатурн", "Уран", "Нептун", "Плутон", "Хирон"}
_ASPECT_IN = {"точный квадрат": "в точном квадрате", "точный трин": "в точном трине",
              "точный секстиль": "в точном секстиле", "точное соединение": "в точном соединении",
              "точная оппозиция": "в точной оппозиции"}


def period_story(raw: str, long: bool) -> str:
    """13.11 (owner: «чтобы чётко озвучивал всю информацию») - asked about the week, Qwen named 2 events of 6;
    the server tells the period itself, a sentence per event, in order; for a month only the main ones:
    every station, lunation, eclipse and change of sign, and the aspects between Mars and the slow planets."""
    out = []
    for line in (raw or "").splitlines():
        m = re.match(r"(\d{2}\.\d{2}\.\d{4} \d{1,2}:\d{2}) — (.+)$", line.strip())
        if not m:
            continue
        when, what = m.group(1), m.group(2).strip()
        pair = re.match(r"([А-Яа-яё ]+?) и ([А-Яа-яё ]+?): (точн\w+ \w+)$", what)
        if pair:
            if long and not ({pair.group(1).strip(), pair.group(2).strip()} <= _SLOW):
                continue
            what = f"{pair.group(1)} и {pair.group(2)} {_ASPECT_IN.get(pair.group(3), pair.group(3))}"
        what = (what.replace(" (директный)", "").replace("разворачивается назад (ретроград)", "уходит в ретроград")
                .replace("выходит из ретрограда на ", "выходит из ретрограда на ").replace(" (ретроград)", ""))
        out.append(f"{when} — {what}.")
    return "\n".join(out)


_EVENT_AT = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4}) (\d{2}):(\d{2}) — ", re.M)


def mark_past(text: str, now: datetime) -> str:
    """Sky events whose time (local) has passed get «(уже было)» - the avatar does not retell them."""
    out = []
    for line in (text or "").split("\n"):
        m = _EVENT_AT.match(line)
        if m:
            try:
                when = now.replace(year=int(m[3]), month=int(m[2]), day=int(m[1]), hour=int(m[4]), minute=int(m[5]),
                                   second=0, microsecond=0)
            except ValueError:
                when = None
            if when is not None and when <= now and "(уже" not in line:
                # a sign change, a turn of a planet, a new or full moon, an eclipse holds the whole day
                lasting = re.search(r"входит в знак|ретроград|олнолуние|оволуние|атмение", line)
                line = line + (" (уже в силе весь день)" if lasting else " (уже было)")
        out.append(line)
    return "\n".join(out)


async def answer(kind: str, query: str, here: dict | None = None) -> str | None:
    try:
        if kind == "weather":
            return await weather(query, here)
        if kind == "time":
            return await local_time(query, here)
        if kind == "rate":
            return await rates(query)
        if kind == "sky":           # 13.11 (owner): the day's sky, counted by the server, given ready
            from telepat.astro import sky
            from telepat.llm.say_ru import sky_words
            text = await asyncio.to_thread(sky.answer, query)
            if not text:
                return None
            try:
                now = datetime.now(ZoneInfo(sky.DEFAULT_TZ))
                today = now.date()
            except Exception:
                now, today = None, None
            # 13.11 (owner): «беря из блока информационного» - for today the block also holds the sky now
            # (closeness labels, when exact, the planets' turns), so every answer reads from one place
            days = re.findall(r"\d{4}-\d{2}-\d{2}", query)
            is_period = len(days) == 2
            # 13.11 (owner's board): 12-17 December asked by a mark came as a list «name three-four» - Qwen
            # named one event of three; every period is told by the server, a sentence per event
            if is_period and not (now is not None and query.startswith(today.isoformat())):
                span = (date.fromisoformat(days[1]) - date.fromisoformat(days[0])).days
                return sky_words("Готовый рассказ о периоде, по порядку:\n" + period_story(text, span > 10), today)
            if now is not None and query.startswith(today.isoformat()):
                # 23.11 (owner's test): at 16:00 he retold the morning's three aspects («утренняя тройка уже
                # отыграла») - an event that has already passed is marked, and is not told
                text = mark_past(text, now)
                from telepat.llm.prompt import sky_now_text
                long_span = len(days) == 2 and (date.fromisoformat(days[1]) - date.fromisoformat(days[0])).days > 2
                now_text = await asyncio.to_thread(sky_now_text, now)
                # 13.11 (check): asked about the week, Qwen and GPT retold today's sky - for a week or a month
                # the period's events come first and the sky now is only the background after them
                if long_span:
                    span = (date.fromisoformat(days[1]) - date.fromisoformat(days[0])).days
                    text = "Готовый рассказ о периоде, по порядку:\n" + period_story(text, span > 10)
                else:
                    text = now_text + "\n" + text
            return sky_words(text, today)
    except Exception as exc:
        logger.warning("World tool %s failed: %s", kind, type(exc).__name__)
    return None


async def here_now(here: dict | None) -> str:
    """The visitor's place: the weather there now (for the avatar to just know it); '' if unknown."""
    if not here or here.get("lat") is None:
        return ""
    try:
        text = await asyncio.wait_for(weather("здесь", here), 8)
    except Exception:
        return ""
    return (text or "").split("\nПо дням:")[0]


# ----- the server knows at once (12.11, owner: «для погоды, времени, курсов сервер же знает») -----
# While he finishes his phrase, the server reads it: a question about the weather, the time in a city or the
# rates is answered by the services at once, and the avatar answers straight with the numbers - no «сейчас
# гляну», no made-up figures. The words are the site's (web_router.py: _ПОГОДА, _ВРЕМЯ, _ВАЛЮТА, _КРИПТА).

_WEATHER_WORDS = re.compile(r"погод|температур|сколько\s+градус|на\s+улице|зонт|"
                            r"(дожд|снег|ливн|мороз|гроз)\w*\s+(будет|пойд|ид[её]т|обещ|ожида|собира)|"
                            r"(будет|пойд|ид[её]т|обещ|ожида)\w*\s+(ли\s+)?(дожд|снег|ливн|мороз|гроз)|"
                            r"холодно\s+ли|тепло\s+ли|жарко\s+ли|как\s+одеться|что\s+надеть", re.I)
_TIME_WORDS = re.compile(r"который\s+(сейчас\s+)?час|сколько\s+(сейчас\s+)?времени|какое\s+(сейчас\s+)?время|"
                         r"время\s+(сейчас\s+)?(в|во)\s+[А-ЯЁA-Z]", re.I)
_RATE_WORDS = re.compile(r"курс\w*\s+(евро|доллар|рубл|юан|фунт|лари|лир|тенге|иен|йен|дирхам|валют|гривн|злот|"
                         r"крипт|биткоин|биткойн)|сколько\s+стоит\s+(доллар|евро|юань|рубль|лари|биткоин)|"
                         r"поч[её]м\s+(доллар|евро)|(евро|доллар)\w*\s+к\s+рубл|обмен\s+валют|"
                         r"биткоин|биткойн|bitcoin|биток|эфириум|ethereum|солан|тонкоин|toncoin|цен\w*\s+крипт", re.I)
_SKY_WORDS = re.compile(r"неб[оеау]\b|звёзд|звезд|планет|аспект|астролог|гороскоп|ретроград|расклад|"
                        r"движ[оке]к|керикион|кераконин", re.I)
# 29.11 (owner's test: «посмотри, что у меня сегодня там, какой фон дня» did not count as a question about his day,
# so the day's method from the chart never switched on) - his day in plain words
_DAY_ASK = re.compile(r"мо[йеё]м?\s+(дн|день)|день\s+(у\s+меня|мой|сложит|пройд|будет)|у\s+меня\s+(сегодня|завтра|день)|"
                      r"(сегодня|завтра)\s+у\s+меня|фон\s+дня|как\s+(пройд|сложит)|что\s+меня\s+(сегодня\s+)?ждёт|"
                      r"что\s+меня\s+(сегодня\s+)?ждет|карт[аеуы]\b|карта\s+вход|"
                      # 30.11 (owner's test): «расклад на весь день» was not taken for a question about his day
                      r"расклад|(на\s+)?(весь|этот|сегодняшний)\s+день|на\s+сегодня|как\s+день", re.I)


def asks_about_day(text: str) -> bool:
    """29.11: he asks about his day or his chart («что у меня сегодня», «как пройдёт день», «карта готова?»)."""
    return bool(_DAY_ASK.search(text or ""))


_SKY_ELSEWHEN = re.compile(r"январ|феврал|март|апрел|\bма[йяе]\b|июн|июл|август|сентябр|октябр|ноябр|декабр|"
                           r"\b\d{4}\b|\b\d{1,2}[./]\d{1,2}|назад|прошл|было\b|родил|рождени|натал", re.I)
_CITY = re.compile(r"(?:\b|^)(?:в|во|для|по)\s+([А-ЯЁ][а-яё]+(?:[\s-][А-ЯЁ][а-яё]+)?)")
_NOT_CITY = {"Интернете", "Интернет", "Сети", "Ютубе", "Телеграме", "Гугле", "Яндексе", "Боге", "Целом",
             "Общем", "Принципе", "Смысле", "Итоге", "Начале", "Конце", "Субботу", "Воскресенье",
             "Понедельник", "Вторник", "Среду", "Четверг", "Пятницу", "Течение", "Течении", "Плане"}
_WEEKDAYS = {"понедельн": 0, "вторник": 1, "сред": 2, "четверг": 3, "пятниц": 4, "суббот": 5, "воскресен": 6}


def _city_in(text: str) -> str:
    for m in _CITY.finditer(text or ""):
        word = m.group(1).strip()
        if word.split()[0] not in _NOT_CITY:
            return word
    return ""


def _when(text: str, today: date) -> str:
    t = (text or "").lower()
    if "послезавтра" in t:
        d = today + timedelta(days=2)
        return d.isoformat()
    if "завтра" in t:
        return (today + timedelta(days=1)).isoformat()
    if "выходн" in t:
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        return f"{sat.isoformat()} .. {(sat + timedelta(days=1)).isoformat()}"
    if re.search(r"(на|всю|эту|следующую)\s+недел|на\s+(7|семь)\s+дней", t):
        return f"{today.isoformat()} .. {(today + timedelta(days=6)).isoformat()}"
    if re.search(r"(год|года)\s+назад|в\s+прошлом\s+году", t):
        try:
            return today.replace(year=today.year - 1).isoformat()
        except ValueError:
            return (today - timedelta(days=365)).isoformat()
    for stem, wd in _WEEKDAYS.items():
        if re.search(r"\bв(о)?\s+" + stem, t):
            ahead = (wd - today.weekday()) % 7
            return (today + timedelta(days=ahead)).isoformat()
    return ""


_SKY_TIME = re.compile(r"сегодн|завтра|недел|выходн|месяц|сейчас|на\s+день|этот\s+день", re.I)


def sky_time_named(text: str) -> bool:
    """13.11: did he name the time of the sky he asks about (today, tomorrow, the week, the month)?"""
    return bool(_SKY_TIME.search(text or ""))


def prefetch_plan(text: str, here: dict | None) -> list[tuple[str, str]]:
    """What the services can answer at once from his words: [(kind, query)] for answer()."""
    plan = []
    city = _city_in(text)
    try:
        today = datetime.now(ZoneInfo((here or {}).get("tz") or "Europe/Samara")).date()
    except Exception:
        today = date.today()
    if _WEATHER_WORDS.search(text or "") and (city or here):
        when = _when(text, today)
        plan.append(("weather", (city or "здесь") + (", " + when if when else "")))
    if _TIME_WORDS.search(text or "") and city:
        plan.append(("time", city))
    if _RATE_WORDS.search(text or ""):
        plan.append(("rate", text))
    # 13.11 (owner's board): «что нам звёзды готовят на сегодня» - Qwen missed Mercury's station tonight;
    # the server counts the day's sky and gives it ready («он сам ничего не должен считать»)
    # 13.11 (owner): «по мере необходимости подгружать» - any talk about the sky gets the block; the time
    # from his words (today, tomorrow, the week, the weekend, the month); other dates are the brain's marks
    low = (text or "").lower()
    if _SKY_WORDS.search(low) and not _WEATHER_WORDS.search(low) and not _SKY_ELSEWHEN.search(low):
        try:
            d0 = datetime.now(ZoneInfo("Europe/Samara")).date()
        except Exception:
            d0 = today
        if "выходн" in low:
            a = d0 + timedelta(days=(5 - d0.weekday()) % 7)
            b = a + timedelta(days=1)
        elif re.search(r"две\s+недел|2\s+недел", low):
            a, b = d0, d0 + timedelta(days=14)
        elif "недел" in low:
            a, b = d0, d0 + timedelta(days=7)
        elif re.search(r"месяц", low):
            a, b = d0, d0 + timedelta(days=30)
        elif re.search(r"\bзавтра", low) and not re.search(r"\bсегодня", low):
            a = d0 + timedelta(days=1)
            b = a + timedelta(days=1)
        else:
            a, b = d0, d0 + timedelta(days=1)
        plan.append(("sky", f"{a.isoformat()} .. {b.isoformat()}"))
    return plan
