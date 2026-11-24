"""14.11 (owner): консультация с живым аватаром по записи.

Как задумал Влад:
  * Аватар принимает с 9:00 до 21:00 по часам посетителя (по его браузеру).
  * Нажал на аватара -> «Записаться на консультацию»: месяц, день, время; галочкой 15 минут (1000 ₽)
    или 30 минут (2000 ₽). Данных не берём никаких - только номер записи «сохраните» (браузер его помнит).
  * Пришёл в своё время, ввёл номер -> считается карта входа -> оплата по СБП (касса движка) ->
    аватар говорит ровно оплаченные минуты, за минуту до конца мягко предупреждает и прощается.
  * Не ввёл номер за 5 минут от начала - запись отменяется. Не оплатил за 10 минут - тоже.
  * Время идёт клетками по 20 минут: 15 минут = одна клетка, 30 минут = две (вход и оплата внутри).
  * Мест на одно время - цифра у Влада на админке (сейчас 1; при спросе 3-5).
  * Переключатель «Запись: вкл/выкл» у Влада; до Нового года выключен - посетители записи не видят,
    Влад проверяет всё у себя бесплатно (его ключ админа = без оплаты).

Хранится в том же Modal Dict, что мозг и привидение (одна запись на всё), сервер один (max_containers=1),
поэтому очередь записей держит asyncio.Lock: двое в одну секунду - первый получает время, второй «занято».
Время везде в UTC, посетителю показываем в его поясе.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from telepat.core import avatar_brain

logger = logging.getLogger(__name__)

ENGINE_URL = os.getenv("TELEPAT_ENGINE_URL", "https://voice.quantareon.com").rstrip("/")
CELL = timedelta(minutes=20)
OPEN_HOUR, CLOSE_HOUR = 9, 21
TARIFS = {15: ("konsult-15", 1000, 1), 30: ("konsult-30", 2000, 2)}    # минут -> (тариф кассы, цена, клеток)
NAMES = {15: "Поговорить", 30: "Полный глубокий разбор ситуации"}
LATE_MINUTES = 5          # не ввёл номер за 5 минут от начала - запись отменяется
EARLY_MINUTES = 5         # войти можно за 5 минут до начала
PAY_MINUTES = 10          # оплата - до 10 минут после входа
HORIZON_DAYS = 62         # записаться можно на два месяца вперёд
OWNER_TZ = "Europe/Samara"
ACTIVE = ("zapisan", "prishel", "oplachen")
_FIELD = "zapis_db"
# 15.11 (owner, security stage 2): a 4-digit number could be guessed in an hour and the status call handed out the
# talk's pass to anyone who knew it. Now: a 9-digit number; the first entry gets a secret key, kept by that browser;
# the pass and the payment details go only with that key; wrong numbers are limited per address.
NOMER_DIGITS = 9
BAD_TRIES = 20            # wrong numbers per address per hour, then «too_many_tries»
BAD_WINDOW = 3600
DAY_BOOKINGS = 3          # new bookings per address per day (fake bookings)

_lock = asyncio.Lock()
_db: dict | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(m: datetime) -> str:
    return m.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _from_iso(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def zone(tz: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(str(tz or "")[:60])
    except Exception:
        return ZoneInfo("Europe/Moscow")


def _empty() -> dict:
    return {"on": False, "mest": 1, "closed_days": [], "closed_cells": [], "zapisi": []}


async def _load() -> dict:
    global _db
    if _db is not None:
        return _db
    value = None
    store = avatar_brain._store()
    if store is not None:
        try:
            value = await store.get.aio(_FIELD)
        except Exception as exc:
            logger.warning("Zapis store read failed: %s", type(exc).__name__)
    else:
        value = avatar_brain._memory.get(_FIELD)
    db = _empty()
    if isinstance(value, dict):
        db.update(value)
    _db = db
    return db


async def _save(db: dict) -> None:
    db["zapisi"] = db["zapisi"][-3000:]
    store = avatar_brain._store()
    if store is not None:
        await store.put.aio(_FIELD, db)
    else:
        avatar_brain._memory[_FIELD] = db


def _reset_for_tests() -> None:
    global _db
    _db = None
    _bad.clear()
    avatar_brain._memory.pop(_FIELD, None)


# ── the schedule
def _expire(db: dict, now: datetime) -> bool:
    """Lazy clock: who did not come, who did not pay, whose talk is over."""
    changed = False
    for z in db["zapisi"]:
        start = _from_iso(z["start"])
        if z["status"] == "zapisan" and now > start + timedelta(minutes=LATE_MINUTES):
            z["status"], changed = "ne_prishel", True
        elif z["status"] == "prishel" and now > _from_iso(z["prishel_v"]) + timedelta(minutes=PAY_MINUTES):
            z["status"], changed = "ne_oplatil", True
        elif z["status"] == "oplachen" and z.get("konets") and now > _from_iso(z["konets"]) + timedelta(minutes=2):
            z["status"], changed = "zaversheno", True
    return changed


def _cells(start: datetime, minutes: int) -> list[datetime]:
    return [start + CELL * i for i in range(TARIFS[minutes][2])]


def _busy(db: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for z in db["zapisi"]:
        if z["status"] in ACTIVE:
            for c in _cells(_from_iso(z["start"]), z["minut"]):
                out[_iso(c)] = out.get(_iso(c), 0) + 1
    return out


def _closed(db: dict, cell: datetime) -> bool:
    if _iso(cell) in db["closed_cells"]:
        return True
    return cell.astimezone(ZoneInfo(OWNER_TZ)).date().isoformat() in db["closed_days"]


def _fits(db: dict, busy: dict, start: datetime, minutes: int, tz: ZoneInfo, now: datetime) -> bool:
    if start.minute % 20 or start.second:
        return False
    if start < now + timedelta(minutes=EARLY_MINUTES) or start > now + timedelta(days=HORIZON_DAYS):
        return False
    local = start.astimezone(tz)
    end = (start + CELL * TARIFS[minutes][2]).astimezone(tz)
    opens = local.replace(hour=OPEN_HOUR, minute=0, second=0)
    closes = local.replace(hour=CLOSE_HOUR, minute=0, second=0)
    if local < opens or end > closes:
        return False
    return all(not _closed(db, c) and busy.get(_iso(c), 0) < max(1, int(db["mest"]))
               for c in _cells(start, minutes))


async def free_month(tz_name: str | None, month: str | None = None) -> dict:
    """Free times of a month, in his time zone: {день: [{t, hm, 15: bool, 30: bool}]}."""
    tz = zone(tz_name)
    now = _now()
    async with _lock:
        db = await _load()
        if _expire(db, now):
            await _save(db)
        busy = _busy(db)
        today = now.astimezone(tz).date()
        try:
            y, m = (int(x) for x in str(month or "").split("-")[:2])
            first = date(y, m, 1)
        except Exception:
            first = today.replace(day=1)
        days: dict[str, list] = {}
        d = max(first, today)
        last = min(date(first.year + (first.month == 12), first.month % 12 + 1, 1) - timedelta(days=1),
                   (now + timedelta(days=HORIZON_DAYS)).astimezone(tz).date())
        while d <= last:
            local9 = datetime(d.year, d.month, d.day, OPEN_HOUR, tzinfo=tz).astimezone(timezone.utc)
            cell = local9.replace(minute=local9.minute - local9.minute % 20, second=0, microsecond=0)
            if cell < local9:
                cell += CELL
            row = []
            while cell.astimezone(tz).hour < CLOSE_HOUR and cell.astimezone(tz).date() == d:
                ok15 = _fits(db, busy, cell, 15, tz, now)
                ok30 = _fits(db, busy, cell, 30, tz, now)
                if ok15 or ok30:
                    row.append({"t": _iso(cell), "hm": cell.astimezone(tz).strftime("%H:%M"), "15": ok15, "30": ok30})
                cell += CELL
            if row:
                days[d.isoformat()] = row
            d += timedelta(days=1)
        return {"on": bool(db["on"]), "tz": str(tz), "month": first.strftime("%Y-%m"), "days": days,
                "ceny": {str(k): v[1] for k, v in TARIFS.items()}, "nazvaniya": {str(k): v for k, v in NAMES.items()}}


class ZapisError(Exception):
    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason, self.status = reason, status


def _nomer(db: dict) -> str:
    taken = {z["nomer"] for z in db["zapisi"]}
    low = 10 ** (NOMER_DIGITS - 1)
    for _ in range(200):
        n = str(secrets.randbelow(9 * low) + low)
        if n not in taken:
            return n
    raise ZapisError("no_numbers", 503)


def clean_nomer(nomer: str | None) -> str:
    """Digits only: «472 190 831», «472-190-831» and «472190831» are the same number."""
    return re.sub(r"\D", "", str(nomer or ""))[:12]


def _ip_mark(ip: str) -> str:
    return hashlib.sha256(("zapis|" + str(ip or "")).encode()).hexdigest()[:16] if ip else ""


_bad: dict[str, list[float]] = {}


def blocked(ip: str) -> bool:
    """Too many wrong numbers from this address in the last hour."""
    mark = _ip_mark(ip)
    now = time.monotonic()
    tries = [t for t in _bad.get(mark, []) if now - t < BAD_WINDOW]
    if tries:
        _bad[mark] = tries
    else:
        _bad.pop(mark, None)
    return len(tries) >= BAD_TRIES


def note_bad(ip: str) -> None:
    if len(_bad) > 20000:
        _bad.clear()
    _bad.setdefault(_ip_mark(ip), []).append(time.monotonic())


def _key_ok(z: dict, kluch: str | None) -> bool:
    return bool(z.get("kluch")) and bool(kluch) and secrets.compare_digest(str(kluch)[:64].encode(), z["kluch"].encode())


def _public(z: dict, tz: ZoneInfo | None = None) -> dict:
    tz = tz or zone(z.get("tz"))
    start = _from_iso(z["start"]).astimezone(tz)
    out = {"nomer": z["nomer"], "start": z["start"], "kogda": start.strftime("%d.%m.%Y %H:%M"),
           "minut": z["minut"], "cena": TARIFS[z["minut"]][1], "status": z["status"], "imya": z.get("imya", "")}
    if z.get("konets"):
        out["konets"] = z["konets"]
    return out


_NAME = re.compile(r"[^A-Za-zА-Яа-яЁё \-]")


def clean_name(name: str | None) -> str:
    """14.11 (owner): an optional «как к тебе обращаться» - letters, a space or a hyphen, up to 30."""
    return " ".join(_NAME.sub("", str(name or "")).split())[:30]


async def book(start_iso: str, minutes: int, tz_name: str | None, browser: str, *, owner: bool = False,
               name: str | None = None, ip: str = "") -> dict:
    if minutes not in TARIFS:
        raise ZapisError("bad_minutes")
    tz = zone(tz_name)
    test_now = owner and str(start_iso) == "now"      # Влад's test: a talk right now, outside the grid
    try:
        start = _now().replace(second=0, microsecond=0) if test_now else _from_iso(start_iso)
    except Exception as exc:
        raise ZapisError("bad_time") from exc
    browser = str(browser or "")[:64]
    now = _now()
    async with _lock:
        db = await _load()
        _expire(db, now)
        if not db["on"] and not owner:
            raise ZapisError("closed", 403)
        if not owner and browser and any(z.get("brauzer") == browser and z["status"] == "zapisan"
                                          for z in db["zapisi"]):
            raise ZapisError("already_booked", 409)
        mark = _ip_mark(ip)
        if not owner and mark:
            mine = [z for z in db["zapisi"] if z.get("ip") == mark]
            if any(z["status"] == "zapisan" for z in mine):           # one waiting booking per address
                raise ZapisError("already_booked", 409)
            if sum(1 for z in mine if now - _from_iso(z["sozdana"]) < timedelta(days=1)) >= DAY_BOOKINGS:
                raise ZapisError("too_many", 429)
        if not test_now and not _fits(db, _busy(db), start, minutes, tz, now):
            raise ZapisError("taken", 409)                    # someone was a second faster - choose another
        z = {"nomer": _nomer(db), "start": _iso(start), "minut": minutes, "tz": str(tz), "brauzer": browser,
             "sozdana": _iso(now), "status": "zapisan", "vladelec": bool(owner), "imya": clean_name(name),
             "ip": mark}
        db["zapisi"].append(z)
        await _save(db)
        return _public(z, tz)


async def _engine_order(minutes: int, ip: str) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        r = await client.post(ENGINE_URL + "/api/oplata/zakaz", json={"tarif": TARIFS[minutes][0], "lang": "ru"},
                              headers={"x-pokupatel-ip": ip or "telepat"})
    data = r.json()
    if r.status_code != 200 or not data.get("nomer"):
        raise ZapisError("kassa_" + str(data.get("reason") or r.status_code), 503)
    return data


async def _engine_status(order: str) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        r = await client.get(ENGINE_URL + "/api/oplata/status", params={"nomer": order})
    return r.json() if r.status_code == 200 else {}


def _payment(z: dict) -> dict:
    o = z.get("oplata") or {}
    return {k: o.get(k) for k in ("summa", "telefon", "bank", "imya")}


async def enter(nomer: str, *, owner: bool, ip: str = "", kluch: str | None = None) -> dict:
    """He came and typed his number: the payment (or, for Влад, straight to the talk).
    15.11: the first entry gets the booking's secret key (only that browser keeps it); coming back needs the key."""
    from telepat.core import door
    nomer = clean_nomer(nomer)
    now = _now()
    async with _lock:
        db = await _load()
        _expire(db, now)
        z = next((z for z in reversed(db["zapisi"]) if z["nomer"] == nomer), None) if nomer else None
        # 24.11 (owner: «проверить, как посетитель, из другого браузера»): Влад's own test booking may be entered
        # from any browser by its number - free, like his own entry; the first browser in gets the key
        if z is None:
            raise ZapisError("unknown", 404)
        start = _from_iso(z["start"])
        if z["status"] == "zapisan" and now < start - timedelta(minutes=EARLY_MINUTES):
            raise ZapisError("early", 409)
        if z["status"] not in ACTIVE:
            raise ZapisError(z["status"], 410)                  # не пришёл / не оплатил / уже было
        first = z["status"] == "zapisan"
        if first:
            z["status"], z["prishel_v"] = "prishel", _iso(now)
            z["kluch"] = secrets.token_urlsafe(18)
            if owner or z.get("vladelec"):
                _paid(z, now, "владелец, бесплатно" if owner else "тест владельца как посетитель, бесплатно")
            await _save(db)
        elif not owner and not _key_ok(z, kluch):
            raise ZapisError("drugoe_ustroystvo", 409)          # already came in from another browser
        if z["status"] == "prishel" and not z.get("oplata"):
            try:
                order = await _engine_order(z["minut"], ip)
            except ZapisError:
                raise
            except Exception as exc:
                raise ZapisError("kassa_unavailable", 503) from exc
            z["oplata"] = {"zakaz": order["nomer"], "summa": order.get("summa"), "telefon": order.get("telefon"),
                           "bank": order.get("bank"), "imya": order.get("imya")}
            await _save(db)
        out = _public(z)
        out["kluch"] = z["kluch"]
        out["pervyy"] = first
        if z["status"] == "oplachen":
            out["pass"] = z.get("pass") or ""
            if not door.check(out["pass"]):
                out["pass"] = z["pass"] = door.issue("zapis:" + z["nomer"])
        else:
            out["oplata"] = _payment(z)
            out["oplatit_do"] = _iso(_from_iso(z["prishel_v"]) + timedelta(minutes=PAY_MINUTES))
        return out


def _paid(z: dict, now: datetime, how: str) -> None:
    from telepat.core import door
    z["status"], z["oplachen_v"], z["kak_oplacheno"] = "oplachen", _iso(now), how
    z["konets"] = _iso(now + timedelta(minutes=z["minut"]))
    z["pass"] = door.issue("zapis:" + z["nomer"])


async def status(nomer: str, kluch: str | None = None) -> dict:
    """The page asks while he pays: the cash desk is checked, the talk opens when the money came.
    15.11: only the browser that came in (it holds the booking's key) gets an answer - a number alone says nothing."""
    from telepat.core import door
    nomer = clean_nomer(nomer)
    now = _now()
    async with _lock:
        db = await _load()
        if _expire(db, now):
            await _save(db)
        z = next((z for z in reversed(db["zapisi"]) if z["nomer"] == nomer), None) if nomer else None
        if z is None or not _key_ok(z, kluch):
            raise ZapisError("unknown", 404)
        order = (z.get("oplata") or {}).get("zakaz")
    if z["status"] == "prishel" and order:
        try:
            s = await _engine_status(order)
        except Exception:
            s = {}
        if s.get("sostoyanie") == "oplachen":
            async with _lock:
                if z["status"] == "prishel":
                    _paid(z, _now(), "касса")
                    await _save(db)
    out = _public(z)
    if z["status"] == "oplachen":
        if not door.check(z.get("pass")):
            z["pass"] = door.issue("zapis:" + z["nomer"])
        out["pass"] = z["pass"]
    elif z["status"] == "prishel":
        out["oplata"] = _payment(z)
    return out


async def talk_of(nomer: str) -> dict | None:
    """For the voice: the paid booking behind a «zapis:N» pass, if its time is still running."""
    db = await _load()
    z = next((z for z in reversed(db["zapisi"]) if z["nomer"] == clean_nomer(nomer)), None)
    if not z or z["status"] != "oplachen" or not z.get("konets") or _now() >= _from_iso(z["konets"]):
        return None
    return z


async def note_place(nomer: str, user_id: str) -> None:
    """Remember whose talk it is (the entry chart is cached by the visitor's id)."""
    async with _lock:
        db = await _load()
        z = next((z for z in reversed(db["zapisi"]) if z["nomer"] == clean_nomer(nomer)), None)
        if z is not None and user_id and z.get("user_id") != user_id:
            z["user_id"] = user_id[:80]
            await _save(db)


# ── the owner
async def owner_view() -> dict:
    now = _now()
    async with _lock:
        db = await _load()
        if _expire(db, now):
            await _save(db)
        rows = []
        tz = ZoneInfo(OWNER_TZ)
        for z in reversed(db["zapisi"][-500:]):
            r = _public(z, tz)
            r.update({"sozdana": z.get("sozdana"), "oplachen_v": z.get("oplachen_v"),
                      "kak_oplacheno": z.get("kak_oplacheno", ""), "summa": (z.get("oplata") or {}).get("summa"),
                      "vladelec": bool(z.get("vladelec")), "tz": z.get("tz")})
            rows.append(r)
        paid = [z for z in db["zapisi"] if z.get("kak_oplacheno") == "касса"]

        def total(since: datetime) -> int:
            return sum(int((z.get("oplata") or {}).get("summa") or 0) for z in paid
                       if _from_iso(z["oplachen_v"]) >= since)
        local_now = now.astimezone(tz)
        day0 = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        month0 = day0.replace(day=1)
        return {"on": bool(db["on"]), "mest": db["mest"], "closed_days": db["closed_days"],
                "closed_cells": db["closed_cells"], "zapisi": rows,
                "itogo": {"segodnya": total(day0), "mesyac": total(month0), "vsego": total(datetime.min.replace(tzinfo=timezone.utc)),
                          "priemov": len(paid),
                          "ne_prishli": sum(1 for z in db["zapisi"] if z["status"] == "ne_prishel")}}


async def owner_set(*, on: bool | None = None, mest: int | None = None, close_day: str | None = None,
                    open_day: str | None = None, cancel: str | None = None) -> dict:
    async with _lock:
        db = await _load()
        if on is not None:
            db["on"] = bool(on)
            logger.warning("Zapis switched by the owner: %s", "on" if on else "off")
        if mest is not None:
            db["mest"] = max(1, min(10, int(mest)))
        if close_day and close_day not in db["closed_days"]:
            db["closed_days"].append(str(close_day)[:10])
        if open_day and open_day in db["closed_days"]:
            db["closed_days"].remove(open_day)
        if cancel:
            for z in db["zapisi"]:
                if z["nomer"] == clean_nomer(cancel) and z["status"] in ACTIVE:
                    z["status"] = "otmenena"
        await _save(db)
    return await owner_view()


async def is_on() -> bool:
    async with _lock:
        return bool((await _load())["on"])
