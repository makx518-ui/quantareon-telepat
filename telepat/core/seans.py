"""30.11 (owner): разговор с живым аватаром без записи.

Как задумал Влад:
  * Разговор стоит 500 ₽. Касса даёт номер и банк для перевода после заполнения поля «От кого».
  * После подтверждения перевода посетитель видит шестизначный код. Карта закрепляется за этим сеансом.
  * «Начать» -> с этой секунды считается карта (окно «Ожидайте, готовится ваша карта»), потом аватар.
  * Минуты считаются только пока идёт разговор. Оборвалось -> по коду (этот браузер помнит его сам, с другого
    устройства код вводят руками) можно вернуться и договорить остаток; каждый новый заход - новая карта.
  * Код действует 24 часа после оплаты (06.12, слово владельца: «7 дней слишком много — в течение суток»).
  * Переключатель «Аватар для посетителей: вкл/выкл» у Влада; пока выключен - посетители окна не видят.

Хранится в том же Modal Dict, что мозг и привидение; сервер один, очередь держит asyncio.Lock.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from telepat.core import avatar_brain

logger = logging.getLogger(__name__)

ENGINE_URL = os.getenv("TELEPAT_ENGINE_URL", "https://voice.quantareon.com").rstrip("/")
TARIF = "avatar-10"
PRICE = 500
SECONDS = 10 * 60
CODE_HOURS = 24
PAY_MINUTES = 15          # the cash desk keeps the order this long (engine: ТОЧНЫЕ_ЖИВЁТ_МИНУТ)
OWNER_TZ = "Europe/Samara"
_FIELD = "seans_db"
BAD_TRIES = 20            # wrong codes per address per hour, then «too_many_tries»
BAD_WINDOW = 3600

_lock = asyncio.Lock()
_db: dict | None = None
_bad: dict[str, list[float]] = {}
_connected: set[str] = set()


class SeansError(Exception):
    def __init__(self, reason: str, status: int = 400) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(m: datetime) -> str:
    return m.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _from_iso(s: str) -> datetime:
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def _empty() -> dict:
    return {"on": False, "seansy": []}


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
            logger.warning("Seans store read failed: %s", type(exc).__name__)
    else:
        value = avatar_brain._memory.get(_FIELD)
    db = _empty()
    if isinstance(value, dict):
        db.update(value)
    _db = db
    return db


async def _save(db: dict) -> None:
    db["seansy"] = db["seansy"][-3000:]
    store = avatar_brain._store()
    if store is not None:
        await store.put.aio(_FIELD, db)
    else:
        avatar_brain._memory[_FIELD] = db


def _reset_for_tests() -> None:
    global _db
    _db = None
    _bad.clear()
    _connected.clear()
    avatar_brain._memory.pop(_FIELD, None)


# ── wrong codes per address
def _mark(ip: str) -> str:
    return str(ip or "anonymous")[:60]


def blocked(ip: str) -> bool:
    now = time.monotonic()
    tries = [t for t in _bad.get(_mark(ip), []) if now - t < BAD_WINDOW]
    if tries:
        _bad[_mark(ip)] = tries
    else:
        _bad.pop(_mark(ip), None)
    return len(tries) >= BAD_TRIES


def note_bad(ip: str) -> None:
    if len(_bad) > 20000:
        _bad.clear()
    _bad.setdefault(_mark(ip), []).append(time.monotonic())


def clean_code(kod: str | None) -> str:
    return re.sub(r"\D", "", str(kod or ""))[:6]


def clean_who(text: str | None) -> str:
    return " ".join(str(text or "").split())[:60]


def _new_code(db: dict) -> str:
    taken = {s.get("kod") for s in db["seansy"]}
    while True:
        kod = f"{secrets.randbelow(900000) + 100000}"
        if kod not in taken:
            return kod


def _valid(s: dict, now: datetime) -> bool:
    return (s.get("status") == "oplachen" and bool(s.get("kod")) and int(s.get("sek") or 0) > 0
            and now < _from_iso(s["do"]))


def _public(s: dict) -> dict:
    out = {"id": s["id"], "status": s["status"], "sek": int(s.get("sek") or 0), "minut": SECONDS // 60}
    if s.get("status") == "oplachen":
        out.update({"kod": s.get("kod"), "do": s.get("do"),
                    "progovoreno": max(0, SECONDS - int(s.get("sek") or 0))})
    return out


def _paid(db: dict, s: dict, now: datetime, how: str) -> None:
    s.update({"status": "oplachen", "oplachen_v": _iso(now), "kak": how, "kod": _new_code(db),
              "do": _iso(now + timedelta(hours=CODE_HOURS)), "sek": SECONDS})


# ── the cash desk (the engine)
async def _engine_order(who: str, ip: str) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
        r = await client.post(ENGINE_URL + "/api/oplata/zakaz", json={"tarif": TARIF, "lang": "ru", "ot_kogo": who},
                              headers={"x-pokupatel-ip": ip or "telepat"})
    data = r.json()
    if r.status_code != 200 or not data.get("nomer"):
        raise SeansError("kassa_" + str(data.get("reason") or r.status_code), 503)
    if data.get("summa") != PRICE:
        raise SeansError("kassa_price", 503)
    return data


async def _engine_status(order: str) -> dict:
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        r = await client.get(ENGINE_URL + "/api/oplata/status", params={"nomer": order})
    return r.json() if r.status_code == 200 else {}


def clean_name(text: str | None) -> str:
    """06.12 (owner): «как к вам обращаться» - a first name only: letters, a space or a hyphen, up to 30."""
    name = re.sub(r"[^A-Za-zА-Яа-яЁё \-]", "", str(text or "")).strip(" -")
    return " ".join(name.split())[:30]


async def order(who: str, *, owner: bool, ip: str = "", place: dict | None = None, name: str = "") -> dict:
    """«Оплатить»: the order at the cash desk; the window shows the number and the bank. Влад: paid at once."""
    who = clean_who(who)
    if len(who) < 2:
        raise SeansError("ot_kogo_required")
    now = _now()
    async with _lock:
        db = await _load()
        if not owner and not db["on"]:
            raise SeansError("closed", 403)
    o = None if owner else await _engine_order(who, ip)
    async with _lock:
        db = await _load()
        # 06.12 (owner): «как только нажал „Оплатить" — тут же делается карта»: the chart is of THIS second (karta_v);
        # it is counted the moment he confirms his city, from this second, not from a later one
        s = {"id": secrets.token_hex(8), "kluch": secrets.token_urlsafe(18), "sozdan": _iso(now), "ot_kogo": who,
             "status": "zhdet", "vladelec": bool(owner), "sek": 0, "karta_v": _iso(now)}
        if clean_name(name):                   # 06.12 (owner): how the avatar calls him (optional)
            s["imya"] = clean_name(name)
        if place is not None:                  # 06.12 (owner): the place of the wheel on the wall - no second question
            s["chart_ref"] = {"key": "seans-" + s["id"], "iso": s["karta_v"], "place": place}
        if o:
            s["zakaz"] = o["nomer"]
            s["oplata"] = {"summa": o.get("summa"), "telefon": o.get("telefon"), "bank": o.get("bank"),
                           "imya": o.get("imya")}
        else:
            _paid(db, s, now, "владелец, бесплатно")
        db["seansy"].append(s)
        await _save(db)
        out = _public(s)
        out["kluch"] = s["kluch"]
        if s.get("chart_ref"):
            out["chart_ref"] = s["chart_ref"]
        if s.get("oplata"):
            out["oplata"] = s["oplata"]
        return out


async def status(sid: str, kluch: str | None) -> dict:
    """The window asks while he pays: the cash desk is checked; paid - his code."""
    async with _lock:
        db = await _load()
        s = next((s for s in reversed(db["seansy"]) if s["id"] == str(sid or "")), None)
        if s is None or not kluch or s.get("kluch") != kluch:
            raise SeansError("unknown", 404)
        zakaz = s.get("zakaz")
    if s["status"] == "zhdet" and zakaz:
        try:
            e = await _engine_status(zakaz)
        except Exception:
            e = {}
        async with _lock:
            if e.get("sostoyanie") == "oplachen" and s["status"] == "zhdet":
                _paid(db, s, _now(), "касса")
                await _save(db)
            elif e.get("sostoyanie") in ("istek", "otmenen") and s["status"] == "zhdet":
                s["status"] = "istek"
                await _save(db)
    out = _public(s)
    if s["status"] == "zhdet":
        out["oplata"] = s.get("oplata")
    return out


async def by_code(kod: str) -> dict:
    """«У меня есть код» / the browser's own code: how much is left."""
    kod = clean_code(kod)
    now = _now()
    async with _lock:
        db = await _load()
        s = next((s for s in reversed(db["seansy"]) if kod and s.get("kod") == kod), None)
    if s is None:
        raise SeansError("unknown", 404)
    if now >= _from_iso(s["do"]):
        raise SeansError("istek", 410)
    if int(s.get("sek") or 0) <= 0:
        raise SeansError("vremya_vyshlo", 410)
    return _public(s)


async def talk_of(kod: str) -> dict | None:
    """For the voice and the face: the paid talk behind a «seans:KOD» pass, while minutes are left."""
    db = await _load()
    s = next((s for s in reversed(db["seansy"]) if s.get("kod") == clean_code(kod)), None)
    return s if s is not None and _valid(s, _now()) else None


async def phrase_variant(kod: str) -> int:
    """Choose one greeting and farewell for the paid talk, including any reconnects."""
    async with _lock:
        db = await _load()
        s = next((s for s in reversed(db["seansy"]) if s.get("kod") == clean_code(kod)), None)
        if s is None or not _valid(s, _now()):
            raise SeansError("talk_over", 410)
        if s.get("vladelec"):
            return 0
        if "phrase_variant" in s:
            return s["phrase_variant"]

        variant = db.get("next_phrase_variant", 0)
        s["phrase_variant"] = variant
        db["next_phrase_variant"] = 1 - variant
        try:
            await _save(db)
        except (Exception, asyncio.CancelledError):
            s.pop("phrase_variant", None)
            db["next_phrase_variant"] = variant
            raise
        return variant


async def chart_ref(kod: str, place: dict | None = None) -> dict | None:
    """Keep the original calculation coordinates and instant attached to the paid order."""
    async with _lock:
        db = await _load()
        s = next((s for s in reversed(db["seansy"]) if s.get("kod") == clean_code(kod)), None)
        if s is None or not _valid(s, _now()):
            raise SeansError("talk_over", 410)
        ref = s.get("chart_ref")
        if ref is None and place is not None:
            ref = {"key": "seans-" + s["id"], "iso": s.get("karta_v") or _iso(_now()), "place": place}
            s["chart_ref"] = ref
            try:
                await _save(db)
            except Exception:
                s.pop("chart_ref", None)
                raise
        return ref


def claim(kod: str) -> bool:
    if kod in _connected:
        return False
    _connected.add(kod)
    return True


def release(kod: str) -> None:
    _connected.discard(kod)


async def set_left(kod: str, seconds: float) -> None:
    """The talk ended: what is left of his minutes."""
    async with _lock:
        db = await _load()
        s = next((s for s in reversed(db["seansy"]) if s.get("kod") == clean_code(kod)), None)
        if s is None:
            return
        left = max(0, min(int(s.get("sek") or 0), int(seconds)))
        if left != s.get("sek"):
            s["sek"] = left
            await _save(db)


# ── the owner
async def owner_view() -> dict:
    now = _now()
    tz = ZoneInfo(OWNER_TZ)
    async with _lock:
        db = await _load()
        rows = []
        for s in reversed(db["seansy"][-500:]):
            when = _from_iso(s["sozdan"]).astimezone(tz).strftime("%d.%m %H:%M")
            state = s["status"]
            if state == "zhdet" and now - _from_iso(s["sozdan"]) > timedelta(minutes=PAY_MINUTES):
                state = "istek"
            rows.append({"kogda": when, "ot_kogo": s.get("ot_kogo", ""), "status": state, "kod": s.get("kod", ""),
                         "ostalos_min": round(int(s.get("sek") or 0) / 60, 1), "vladelec": bool(s.get("vladelec")),
                         "summa": (s.get("oplata") or {}).get("summa") if s.get("kak") == "касса" else None})
        paid = [s for s in db["seansy"] if s.get("kak") == "касса"]

        def total(since: datetime) -> int:
            return sum(int((s.get("oplata") or {}).get("summa") or 750) for s in paid
                       if _from_iso(s["oplachen_v"]) >= since)
        day0 = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0)
        return {"on": bool(db["on"]), "seansy": rows,
                "itogo": {"segodnya": total(day0), "mesyac": total(day0.replace(day=1)),
                          "vsego": total(datetime.min.replace(tzinfo=timezone.utc)), "razgovorov": len(paid)}}


async def owner_set(*, on: bool | None = None) -> dict:
    async with _lock:
        db = await _load()
        if on is not None:
            db["on"] = bool(on)
            logger.warning("Visitor avatar switched by the owner: %s", "on" if on else "off")
            await _save(db)
    return await owner_view()


async def is_on() -> bool:
    async with _lock:
        return bool((await _load())["on"])
