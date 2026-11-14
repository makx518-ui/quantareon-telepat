"""13.11 (owner): the avatar knows the visitor by the second he entered the site.

The engine's machine (voice.quantareon.com /api/avatar/vhod) builds the chart of the entry second - the same
root as the site's day card and period horoscopes - and gives:
  polka - the Astro-Fractal shelf of that chart (as the reader of the day card gets it),
  srok  - a short 30-day unfolding from the root (Moon and Sun through the houses, lunations, key days),
  dni   - the machine's day-by-day layout for 31 days.
Sonnet 5.5 at reasoning «high» reads the whole shelf by the engine's own reading rules (astro/method/, copied
from the engine) and writes working notes for the avatar - no literature, only sense, in six sections. The
notes come in section by section while he writes; the avatar keeps them as quiet knowledge, never as a topic.

Only the live avatar (a talk that really began) asks for it; one visitor and one day = one reading (cached).
Switch off: TELEPAT_ASTRO_NOTES=0.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from telepat.config.prompt_loader import load_prompt

logger = logging.getLogger(__name__)

ENGINE_URL = os.getenv("TELEPAT_ENGINE_URL", "https://voice.quantareon.com").rstrip("/")
NOTES_MODEL = os.getenv("TELEPAT_ASTRO_NOTES_MODEL", "anthropic/claude-sonnet-5.5")
# 14.11 (owner, after the probe of his own chart): medium - all six sections in ~40 s for ~$0.10, the same
# substance as «high» (2 min, $0.23); a new name, so no old «high» setting can linger anywhere
NOTES_EFFORT = os.getenv("TELEPAT_CHART_EFFORT", "medium")
NOTES_MAX_TOKENS = int(os.getenv("TELEPAT_ASTRO_NOTES_MAX_TOKENS", "24000"))
STALL_SECONDS = int(os.getenv("TELEPAT_ASTRO_NOTES_STALL_SECONDS", "180"))
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
_METHOD_DIR = Path(__file__).resolve().parent / "method"
_SECTIONS = ("СУТЬ", "СФЕРЫ", "КЛЮЧЕВЫЕ ТОЧКИ И СВЯЗИ", "СЕГОДНЯ ПО ЧАСАМ", "ЗАЦЕПКИ НА НЕДЕЛЮ И МЕСЯЦ",
             "ЕСЛИ РАЗГОВОР ПОЙДЁТ О")

# one visitor, one day -> one reading (the container keeps it while it lives; the engine caches the machine too)
_CACHE: dict[tuple[str, str], "EntryChart"] = {}
_CACHE_SECONDS = 26 * 3600


def enabled() -> bool:
    return os.getenv("TELEPAT_ASTRO_NOTES", "1") != "0" and bool(os.getenv("OPENROUTER_API_KEY", "").strip())


def allowed(*, owner: bool, paid: bool) -> bool:
    """13.11 (owner): «только когда с сервера пришло, что оплата прошла — с этого момента запускается карта».
    The owner's page (his tests) - always; a visitor - only after the SERVER confirmed the payment
    (never on the browser's word). Until the paid talk exists, visitors get no chart at all."""
    return bool(owner or paid)


def _method_system() -> str:
    """The engine reader's own system (chitatel._система(натал=True)): core + full method + natal rules + facts."""
    def read(name: str) -> str:
        return (_METHOD_DIR / name).read_text(encoding="utf-8")
    return (read("PROMPT_CORE.md") + "\n\n═══ ПОЛНАЯ МЕТОДОЛОГИЯ ═══\n" + read("METODOLOGIYA_II.md")
            + "\n\n" + read("NATAL_READING.md") + "\n\n" + read("MACHINE_FACTS.md"))


def entry_moment(entry_iso: str | None, now: datetime | None = None) -> datetime:
    """The second he entered the site (sent by the page); without it - the moment the talk began."""
    now = now or datetime.now(timezone.utc)
    if entry_iso:
        try:
            m = datetime.fromisoformat(str(entry_iso).replace("Z", "+00:00"))
            if m.tzinfo is not None:
                m = m.astimezone(timezone.utc)
                if now - timedelta(hours=25) <= m <= now + timedelta(minutes=5):
                    return m.replace(microsecond=0)
        except ValueError:
            pass
    return now.replace(microsecond=0)


class EntryChart:
    """The entry chart of one visitor: the machine's data and Sonnet's notes as they come."""

    def __init__(self, moment: datetime, place: dict) -> None:
        self.moment = moment
        self.place = place
        self.state = "new"            # new -> counting -> reading -> ready | failed
        self.asc = ""
        self.srok = ""
        self.days: list[dict] = []
        self.notes = ""               # what Sonnet has written so far (whole sections only)
        self.started = time.time()
        self.cost = None
        self.from_page = False         # the entry second came from the site (the day card's one)
        self.done = 0                  # Sonnet's whole sections so far (of six)
        # 14.11 (owner's test): the reading stood at «2 из 6» for 8 minutes and nobody could tell why -
        # now every step leaves a trace: when each section came, the last word from Sonnet, why it ended
        self.read_from = 0.0           # when Sonnet's reading began
        self.section_at: list[float] = []   # seconds from the start of the reading to each whole section
        self.last_news = 0.0           # the last bytes from OpenRouter (any: thinking, text, keep-alive)
        self.last_text = 0.0           # the last real words of the notes
        self.chars = 0
        self.finish = ""               # how the answer ended: stop / length (ran out of tokens) / ...
        self.tokens = None
        self.broken = ""               # why the reading stopped before six sections, if it did
        self.hours: list[dict] = []    # the machine's houses by the hour: {n, from, to, next_day, theme}
        self._task: asyncio.Task | None = None
        self.key: tuple[str, str] = ("", "")   # (who, day) - the chart's name in the store
        self.board: list[str] = []             # every line for the board, in order (the reader writes them)

    # ── where the work is now, in the words of the stages window on the owner's page
    def stage(self) -> str:
        if self.state in ("new", "counting"):
            return "машина считает карту входа (этап 1: «Считаю карту входа»)"
        if self.state == "reading" and not self.notes:
            return (f"карта посчитана (этап 2: «Карта входа посчитана»), Сонет начал писать заметки — "
                    f"готово 0 из {len(_SECTIONS)}")
        if self.state == "reading":
            return (f"Сонет пишет заметки (этап 3: «Сонет читает карту») — готово {self.done} из "
                    f"{len(_SECTIONS)}")
        if self.state == "ready":
            return "всё готово (этап 4: «Сонет прочитал карту входа»)"
        return "не удалось (на экране: «Карта входа: не удалось») — заметок нет"

    def _stage_block(self, owner: bool) -> str:
        """13.11 (owner's test): the avatar heard «карта не пришла» and made up «колесо не доходит до экрана».
        He must know what really happens and say only that."""
        text = ("КАРТА ВХОДА — КАК ОНА УСТРОЕНА НА САМОМ ДЕЛЕ. Это не картинка и не колесо: машина считает "
                "положение неба на секунду его входа, потом Сонет пишет по ней текстовые заметки для тебя, "
                f"{len(_SECTIONS)} разделов. Ничего не рисуется и никуда не выводится, кроме этих заметок. "
                "Где она сейчас — смотри строку «КАРТА ВХОДА СЕЙЧАС» перед его репликой.\n")
        if owner:
            text += ("С тобой Влад, хозяин. У него на странице есть окно этапов, где он видит те же шаги: "
                     "«Считаю карту входа» → «Карта входа посчитана» → «Сонет читает карту: готово разделов "
                     f"N из {len(_SECTIONS)}» → «Сонет прочитал карту входа». Если он спрашивает про карту — "
                     "назови ровно текущий этап и сколько готово, коротко.\n")
        text += ("Про карту (готова ли, что в ней, какой дом сейчас) отвечай сразу — всё, что есть, у тебя здесь "
                 "и в строке «КАРТА ВХОДА СЕЙЧАС»; в интернете её нет, не ищи и не говори «сейчас гляну». ")
        text += ("Не выдумывай ничего про устройство: ни экранов, ни колёс, ни картинок, ни «не доходит», ни "
                 "сбоев, которых нет в строке «КАРТА ВХОДА СЕЙЧАС». Не знаешь — так и скажи. Карта построена на уже "
                 "прошедшую секунду входа: не считай и не обсуждай дни до входа или от входа как событие.")
        return text

    def live_line(self) -> str:
        hour = self.house_now()
        return self._live_state() + ((" " + hour) if hour else "")

    def _live_state(self) -> str:
        """14.11 (owner's test): Qwen said «Сонет дочитал все шесть разделов» while 0 of 6 were written - the
        state sat deep in a long block and an old talk said «дочитал». Now it is a short line right before his
        words, and it says plainly what the avatar has and what it does not."""
        have = [h.strip().rstrip("…. ") for h in re.findall(r"^## (.+)$", self.notes or "", flags=re.M)]
        missing = [x for x in _SECTIONS if x not in have]
        head = "КАРТА ВХОДА СЕЙЧАС (верь только этой строке; что ты говорил про карту в прошлых разговорах — устарело): "
        if self.state in ("new", "counting"):
            return head + "машина ещё считает. Заметок Сонета у тебя нет. Скажи, что карта считается."
        if self.state == "failed":
            return head + "посчитать не удалось. Заметок нет — так и скажи, ничего не выдумывай."
        if self.state == "reading":
            got = ("готовы разделы: " + ", ".join(have) + "; ещё нет: " + ", ".join(missing)) if have else "ни одного раздела ещё нет"
            return (head + f"Сонет пишет заметки, готово {len(have)} из {len(_SECTIONS)} — {got}. Полной картины у тебя НЕТ: "
                    "не говори «всё готово», «дочитал», «вижу всю карту». Опирайся только на готовые разделы"
                    + (" и перспективу на 30 дней." if self.srok else "."))
        if missing:
            return (head + f"Сонет написал только {len(have)} из {len(_SECTIONS)} разделов ("
                    + ", ".join(have) + "), дальше оборвалось — " + (self.broken or "без причины")
                    + ". Разделов " + ", ".join(missing) + " у тебя нет: так и скажи, если спросят.")
        return head + f"готова: Сонет прочитал все {len(_SECTIONS)} разделов, они у тебя выше."

    # ── the knowledge given to the avatar on every turn
    def prompt_block(self, owner: bool = False) -> str:
        stage = self._stage_block(owner)
        if not self.notes and not self.srok:
            return stage
        local = self.moment.astimezone(ZoneInfo(self.place.get("tz") or "Europe/Samara"))
        parts = [
            stage,
            "ЗНАНИЕ О СОБЕСЕДНИКЕ — тихое, для тебя одного. Это рабочие заметки по карте секунды, когда он "
            f"вошёл на сайт ({local.strftime('%d.%m.%Y %H:%M')}, {self.place.get('city') or 'его город'}). "
            "Это карта его состояния сейчас, а не биография.\n"
            "Как пользоваться: говори обычным живым языком, как чуткий психолог — без астрологических слов "
            "(дома, аспекты, планеты, градусы, карта), если он сам не спросил об астрологии. Сам разговор об "
            "астрологии не заводи. Всё здесь — догадки: проверяй вопросом, не утверждай о его жизни, не пугай и "
            "не предсказывай событий. Не пересказывай заметки — бери из них только то, что сейчас помогает "
            "понять его и ответить точнее. Если он просит полный развёрнутый гороскоп или разбор — скажи, что "
            "его можно заказать на сайте Квантареона, в разделе разборов.",
        ]
        if self.notes:
            parts.append(self.notes + ("" if self.state == "ready" else "\n(заметки ещё дописываются)"))
        if self.hours:
            parts.append(self.hours_table())
        return "\n\n".join(parts)

    # ── 14.11 (owner): «чтобы он сразу ориентировался по времени, какие дома в какие часы идут»
    def hours_table(self) -> str:
        rows = [f"дом {h['n']:>2} · {h['from']}–{h['to']}{' (уже завтра)' if h['next_day'] else ''} · {h['theme']}"
                for h in self.hours]
        return ("ЕГО СУТКИ ПО ДОМАМ (машина, по его часам; это точнее, чем «Сегодня по часам» в заметках):\n"
                + "\n".join(rows))

    def house_now(self, now: datetime | None = None) -> str:
        """Which house of his day is going right now, by his clock, and which comes next."""
        if not self.hours:
            return ""
        tz = ZoneInfo(self.place.get("tz") or "Europe/Samara")
        now = (now or datetime.now(timezone.utc)).astimezone(tz)
        entry_day = self.moment.astimezone(tz).date()
        minute = (now.date() - entry_day).days * 1440 + now.hour * 60 + now.minute
        spans = []
        for h in self.hours:
            a, b = _minutes(h["from"]), _minutes(h["to"])
            if h["next_day"]:
                a, b = a + 1440, b + 1440
            elif b <= a:                                   # runs over midnight («20:49–01:08»)
                b += 1440
            spans.append((a, b, h))
        for i, (a, b, h) in enumerate(spans):
            if a <= minute < b:
                nxt = spans[i + 1][2] if i + 1 < len(spans) else None
                return (f"Сейчас у него {now.strftime('%H:%M')} — идёт {h['n']}-й дом ({h['theme']}) до {h['to']}"
                        + (f"; следом {nxt['n']}-й ({nxt['theme']}) с {nxt['from']}" if nxt else "") + ".")
        return f"Сейчас у него {now.strftime('%H:%M')} — сутки этой карты (от входа) уже прошли."

    def period_block(self) -> str:
        """The 30-day perspective - only when he asks about the week, the month, dates or the period."""
        return ("ПЕРСПЕКТИВА НА 30 ДНЕЙ ОТ ЕГО ВХОДА (машина; даты и дома брать только отсюда; день недели — только "
                "тот, что написан в скобках рядом с датой, сам не высчитывай; служебные пометки машины вроде "
                "«для главы» или «не цитируй» — не для тебя, просто говори смысл своими словами):\n"
                + with_weekdays(self.srok, self.moment)) if self.srok else ""

    def days_block(self, text: str, today: date | None = None) -> str:
        """The machine's days he asked about (tomorrow, this week, the 20th, Friday...)."""
        chosen = pick_days(text, self.days, today or datetime.now(
            ZoneInfo(self.place.get("tz") or "Europe/Samara")).date())
        if not chosen:
            return ""
        return ("ДНИ, О КОТОРЫХ ОН СПРАШИВАЕТ (машина, от его входа; читай для себя, говори простыми словами; "
                "день недели — только тот, что написан):\n"
                + "\n\n".join(_with_weekday_title(_short_day(d["tekst"]), d) for d in chosen))

    # ── the work
    # ── 14.11 (owner's test): the reading died with the talk («2 из 6» forever). On Modal it now runs as its
    # own job (deploy/modal_app.py read_entry_chart) and writes every step to the store; the talk only
    # follows it. A talk that ends, a closed page, a restarted server - the reading goes on to the end.
    def snapshot(self) -> dict:
        return {k: getattr(self, k) for k in _SNAP_FIELDS} | {"moment": self.moment.isoformat(), "place": self.place}

    def apply(self, snap: dict) -> None:
        for k in _SNAP_FIELDS:
            if k in snap:
                setattr(self, k, snap[k])

    def start(self, notify) -> asyncio.Task:
        if _remote():                      # each talk follows with its own board; the reading is elsewhere
            if self._task is not None and not self._task.done():
                self._task.cancel()
            self._task = asyncio.create_task(self._follow(notify))
        elif self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(notify))
        return self._task

    async def _follow(self, notify) -> None:
        """The talk's side: take the reading from the store (start it if there is none), tell the board each
        new step, stop when it is over. Nothing here can stop the reading itself."""
        snap = await _snap_get(self.key)
        if snap is None or snap.get("state") == "failed":
            self.state, self.board = "counting", []
            await _snap_put(self.key, self.snapshot())
            await _spawn(self.key, self)
            seen = 0
        else:
            self.apply(snap)
            seen = len(self.board)
            if self.state == "ready":
                await notify("Карта входа: уже готова (Сонет прочитал)" + (f" · ${self.cost:.2f}" if self.cost else ""))
                return
            await notify("Карта входа: " + ("машина ещё считает" if self.state in ("new", "counting")
                                            else f"Сонет пишет, готово {self.done} из {len(_SECTIONS)}"))
        until = time.time() + 20 * 60
        while time.time() < until:
            snap = await _snap_get(self.key)
            if snap:
                self.apply(snap)
                for line in self.board[seen:]:
                    await notify(line)
                seen = len(self.board)
                if self.state in ("ready", "failed"):
                    return
            await asyncio.sleep(2)
        self.state, self.broken = ("ready" if self.notes else "failed"), "чтение не закончилось за 20 минут"
        await notify("Карта входа: " + self.broken)

    async def _run(self, notify) -> None:
        try:
            self.state = "counting"
            local = self.moment.astimezone(ZoneInfo(self.place.get("tz") or "Europe/Samara"))
            await notify(f"Считаю карту входа: {local.strftime('%d.%m %H:%M:%S')}, {self.place.get('city') or '—'} · "
                         + ("секунда входа с сайта" if self.from_page else "секунды входа нет — беру начало разговора"))
            data = await _engine(self.moment, self.place)
            self.asc, self.srok, self.days = data.get("asc", ""), data.get("srok", ""), data.get("dni") or []
            self.hours = house_hours(data.get("polka", ""))      # 14.11 (owner): the day divided by houses
            await notify(f"Карта входа посчитана: асцендент {self.asc}")
            self.state = "reading"
            await self._read(data.get("polka", ""), notify)
            self.state = "ready"
            await notify("Сонет прочитал карту входа" + (f" · ${self.cost:.2f}" if self.cost else ""))
            await _keep(self)
        except asyncio.CancelledError:
            self.broken = "чтение прервано сервером"                 # never stuck at «reading» again
            self.state = "failed" if not self.notes else "ready"
            asyncio.get_event_loop().create_task(_keep(self))
            raise
        except Exception as exc:
            self.state = "failed" if not self.notes else "ready"
            self.broken = self.broken or (type(exc).__name__ + ": " + str(exc)[:160])
            logger.warning("Entry chart failed: %s: %s", type(exc).__name__, str(exc)[:200])
            await notify(f"Карта входа: оборвалось на {self.done} из {len(_SECTIONS)} — {self.broken}")
            await _keep(self)

    async def _read(self, polka: str, notify) -> None:
        body = {
            "model": NOTES_MODEL,
            "max_tokens": NOTES_MAX_TOKENS,
            "temperature": 0.7,
            "reasoning": {"effort": NOTES_EFFORT},
            "usage": {"include": True},
            "stream": True,
            "messages": [
                {"role": "system", "content": _method_system()},
                {"role": "user", "content": "ПОЛНАЯ ПОЛОЧКА МАШИНЫ:\n\n" + polka + "\n\n" + load_prompt("astro_notes.md")},
            ],
        }
        headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
                   "X-Title": "Quantareon avatar entry notes", "HTTP-Referer": "https://quantareon.com"}
        text, told = "", 0
        self.read_from = self.last_news = self.last_text = time.time()
        async with httpx.AsyncClient(timeout=httpx.Timeout(900.0, connect=10.0)) as client:
            async with client.stream("POST", OPENROUTER, headers=headers, json=body) as response:
                response.raise_for_status()
                lines = response.aiter_lines().__aiter__()
                while True:
                    try:                                  # silence from OpenRouter: give up after STALL_SECONDS
                        line = await asyncio.wait_for(lines.__anext__(), STALL_SECONDS)
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        self.broken = f"Сонет молчал {STALL_SECONDS} сек (нет ни байта от OpenRouter)"
                        raise RuntimeError(self.broken)
                    self.last_news = time.time()
                    if self.notes and time.time() - self.last_text > STALL_SECONDS:
                        self.broken = f"Сонет {STALL_SECONDS} сек не писал ни слова (только служебные сигналы)"
                        raise RuntimeError(self.broken)
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        break
                    try:
                        chunk = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        self.cost = chunk["usage"].get("cost")
                        self.tokens = {k: chunk["usage"].get(k) for k in ("prompt_tokens", "completion_tokens")}
                    for choice in chunk.get("choices") or []:
                        piece = (choice.get("delta") or {}).get("content") or ""
                        if piece:
                            text += piece
                            self.last_text, self.chars = time.time(), len(text)
                        if choice.get("finish_reason"):
                            self.finish = str(choice["finish_reason"])
                    # a section is whole when the next heading has begun
                    whole = _whole_sections(text)
                    if whole and len(whole) > len(self.notes):
                        self.notes = whole
                        done = whole.count("\n## ") + (1 if whole.startswith("## ") else 0)
                        if done > told:
                            told = self.done = done
                            self.section_at.append(round(time.time() - self.read_from))
                            await notify(f"Сонет читает карту: готово разделов {done} из {len(_SECTIONS)}")
                            await _keep(self)            # progress survives a sleeping or restarted server
        self.notes = text.strip()
        self.section_at.append(round(time.time() - self.read_from))
        have = len(re.findall(r"^## ", self.notes, flags=re.M))
        self.done = have
        if self.finish == "length":
            self.broken = f"у Сонета кончились токены (лимит {NOTES_MAX_TOKENS}) на разделе {have} из {len(_SECTIONS)}"
        elif have < len(_SECTIONS):
            self.broken = f"Сонет закончил на {have} из {len(_SECTIONS)} разделов"
        if not self.notes:
            raise RuntimeError("Sonnet returned no notes")


def no_chart_block() -> str:
    """14.11 (owner's test): with no entry chart in this talk the avatar still said «Сонет дочитал все шесть
    разделов» - he must know there is none, not guess."""
    return ("КАРТА ВХОДА: в этом разговоре её нет — она не считалась (нет места на колесе или карта выключена). "
            "Если спросят про карту — так и скажи. Не выдумывай ни этапов, ни её содержания.")


def _row(who: str, day: str, c: "EntryChart") -> dict:
    tz = ZoneInfo(c.place.get("tz") or "Europe/Samara")
    return {"kto": who, "den": day, "vhod": c.moment.astimezone(tz).strftime("%d.%m.%Y %H:%M:%S"),
            "gorod": c.place.get("city") or "", "s_saita": c.from_page, "sostoyanie": c.state,
            "gotovo": c.done, "iz": len(_SECTIONS), "asc": c.asc, "cena_usd": c.cost,
            "zametki": c.notes, "srok": c.srok, "dney": len(c.days), "_t": c.started,
            "dlya_avatara": c.prompt_block(owner=True),    # word for word what the avatar is given
            "razdely_sek": c.section_at, "pishet_sek": (c.section_at[-1] if c.state in ("ready", "failed") and c.section_at
                                         else round(time.time() - c.read_from) if c.read_from else None),
            "tishina_sek": round(time.time() - c.last_news) if c.read_from and c.state == "reading" else None,
            "simvolov": c.chars, "konec": c.finish, "tokeny": c.tokens, "oborvalos": c.broken,
            "seychas": c.live_line()}


_KEPT = "karty_vhoda"     # the last finished charts, kept in the brain's Modal Dict (the server sleeps after 10 min)


async def _keep(chart: "EntryChart") -> None:
    from telepat.core import avatar_brain
    try:
        key = next((k for k, c in _CACHE.items() if c is chart), ("?", ""))
        row = _row(key[0], key[1], chart)
        store = avatar_brain._store()
        kept = (await store.get.aio(_KEPT) if store is not None else avatar_brain._memory.get(_KEPT)) or []
        kept = [r for r in kept if not (r.get("kto") == row["kto"] and r.get("vhod") == row["vhod"])][-9:] + [row]
        if store is not None:
            await store.put.aio(_KEPT, kept)
        else:
            avatar_brain._memory[_KEPT] = kept
    except Exception as exc:
        logger.warning("Entry chart keep failed: %s", type(exc).__name__)


async def owner_view() -> list[dict]:
    """14.11 (owner): «проверь настоящую карту» - the charts the server holds now and the last kept ones."""
    from telepat.core import avatar_brain
    for c in list(_CACHE.values()):                   # the reading runs as its own job: take its latest step
        if _remote() and c.state not in ("ready", "failed"):
            snap = await _snap_get(c.key)
            if snap:
                c.apply(snap)
    rows = [_row(who, day, c) for (who, day), c in _CACHE.items()]
    try:
        store = avatar_brain._store()
        kept = (await store.get.aio(_KEPT) if store is not None else avatar_brain._memory.get(_KEPT)) or []
    except Exception:
        kept = []
    seen = {(r["kto"], r["vhod"]) for r in rows}
    rows += [r for r in kept if (r.get("kto"), r.get("vhod")) not in seen]
    return sorted(rows, key=lambda r: r.get("_t") or 0, reverse=True)


_SNAP_FIELDS = ("state", "asc", "srok", "days", "notes", "started", "cost", "from_page", "done", "read_from",
                "section_at", "last_news", "last_text", "chars", "finish", "tokens", "broken", "board", "hours")


def _remote() -> bool:
    return bool(os.getenv("MODAL_TASK_ID")) and os.getenv("TELEPAT_CHART_REMOTE", "1") != "0"


def _snap_name(key: tuple[str, str]) -> str:
    return "karta:" + key[0] + ":" + key[1]


async def _snap_get(key: tuple[str, str]) -> dict | None:
    from telepat.core import avatar_brain
    store = avatar_brain._store()
    try:
        value = await store.get.aio(_snap_name(key)) if store is not None else avatar_brain._memory.get(_snap_name(key))
    except Exception:
        return None
    return value if isinstance(value, dict) else None


async def _snap_put(key: tuple[str, str], snap: dict) -> None:
    from telepat.core import avatar_brain
    store = avatar_brain._store()
    if store is not None:
        await store.put.aio(_snap_name(key), snap)
    else:
        avatar_brain._memory[_snap_name(key)] = snap


async def _spawn(key: tuple[str, str], chart: "EntryChart") -> None:
    import modal
    fn = modal.Function.from_name(os.getenv("TELEPAT_MODAL_APP", "quantareon-telepat"), "read_entry_chart")
    await fn.spawn.aio(list(key), chart.moment.isoformat(), chart.place, chart.from_page)


async def read_alone(key: list, moment_iso: str, place: dict, from_page: bool) -> dict:
    """The reading as its own job: every step goes to the store, so any talk can follow it."""
    chart = EntryChart(datetime.fromisoformat(moment_iso), place)
    chart.key, chart.from_page = (str(key[0]), str(key[1])), bool(from_page)

    async def note(line: str) -> None:
        chart.board.append(line)
        await _snap_put(chart.key, chart.snapshot())
    await chart._run(note)
    await _snap_put(chart.key, chart.snapshot())
    return {"state": chart.state, "done": chart.done, "cost": chart.cost, "broken": chart.broken}


_HOUR_ROW = re.compile(r"^\s*дом\s+(\d{1,2})\s+·\s+(\d\d:\d\d)[–-](\d\d:\d\d)(\s*\(уже завтра\))?\s+·\s+[^·]+·\s+(.+)$", re.M)


def house_hours(polka: str) -> list[dict]:
    """The day card's table «дом 1 · 07:51–10:45 · утро · сам человек…» from the machine's shelf."""
    return [{"n": int(m.group(1)), "from": m.group(2), "to": m.group(3), "next_day": bool(m.group(4)),
             "theme": m.group(5).strip()} for m in _HOUR_ROW.finditer(polka or "")]


_WD = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
_WD_FULL = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def with_weekdays(text: str, start: datetime) -> str:
    """14.11 (owner's test): «пятница, семнадцатое ноября» - 17.11.2026 is a Tuesday. Every «dd.mm» of the
    machine gets its weekday from the calendar, so the avatar never counts it himself."""
    def put(m: re.Match) -> str:
        d, mo = int(m.group(1)), int(m.group(2))
        year = start.year + (1 if mo < start.month - 1 else 0)
        try:
            return f"{m.group(0)} ({_WD[date(year, mo, d).weekday()]})"
        except ValueError:
            return m.group(0)
    return re.sub(r"(?<![\d.°'])(\d{2})\.(\d{2})(?![\d.°'])", put, text or "")   # not orbs like 10.05°


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


_PERIOD = re.compile(r"недел|месяц|месяч|период|перспектив|декабр|январ|ближайш|на днях|что (меня )?ждёт|"
                     r"что будет|\d{1,2}[-–]?(го|е|ое)? (ноябр|декабр)|числ", re.I)


def wants_period(text: str) -> bool:
    return bool(_PERIOD.search((text or "").lower().replace("ё", "е").replace("ждет", "ждёт")))


def _whole_sections(text: str) -> str:
    cut = text.rfind("\n## ")
    return text[:cut].strip() if cut > 0 else ""


async def _engine(moment: datetime, place: dict) -> dict:
    body = {"iso": moment.isoformat(), "lat": place.get("lat"), "lon": place.get("lon"),
            "tz_name": place.get("tz") or "Europe/Samara", "mesto": place.get("city") or ""}
    last = None
    for attempt in range(2):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
                r = await client.post(ENGINE_URL + "/api/avatar/vhod", json=body)
            data = r.json()
            if r.status_code == 200 and data.get("ok"):
                return data
            last = RuntimeError(f"engine HTTP {r.status_code}: {str(data.get('oshibka', ''))[:120]}")
        except Exception as exc:          # the engine on Render may be waking up
            last = exc
        await asyncio.sleep(5)
    raise last or RuntimeError("engine")


def chart_for(user_id: str | None, place: dict | None, entry_iso: str | None) -> EntryChart | None:
    """The visitor's entry chart for today - the cached one, or a new one (not started yet)."""
    if not place or place.get("lat") is None or place.get("lon") is None:
        return None
    moment = entry_moment(entry_iso)
    tz = place.get("tz") or "Europe/Samara"
    try:
        day = moment.astimezone(ZoneInfo(tz)).date().isoformat()
    except Exception:
        day = moment.date().isoformat()
    key = (user_id or f"{place.get('lat')},{place.get('lon')}", day)
    now = time.time()
    for k in [k for k, c in _CACHE.items() if now - c.started > _CACHE_SECONDS]:
        _CACHE.pop(k, None)
    known = _CACHE.get(key)
    if known and known.state != "failed":
        return known
    chart = EntryChart(moment, place)
    chart.from_page = bool(entry_iso) and abs((moment - datetime.now(timezone.utc)).total_seconds()) > 1
    chart.key = (str(key[0]), str(key[1]))
    _CACHE[key] = chart
    return chart


# ── the days he asks about
_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8,
           "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}
_WEEKDAYS = {"понедельник": 0, "вторник": 1, "сред": 2, "четверг": 3, "пятниц": 4, "суббот": 5, "воскресень": 6}
_DAY_RU = re.compile(r"(\d{1,2})\s+(январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]\w*|июн\w*|июл\w*|август\w*|"
                     r"сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)")
_MONTH_NAMES = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
                "октября", "ноября", "декабря"]


def _day_date(day: dict) -> date | None:
    m = re.match(r"(\d{1,2}) ([а-я]+) (\d{4})", day.get("den", ""))
    if not m or m.group(2) not in _MONTH_NAMES:
        return None
    return date(int(m.group(3)), _MONTH_NAMES.index(m.group(2)) + 1, int(m.group(1)))


def pick_days(text: str, days: list[dict], today: date, limit: int = 7) -> list[dict]:
    t = (text or "").lower().replace("ё", "е")
    wanted: list[date] = []
    if "послезавтра" in t:
        wanted.append(today + timedelta(days=2))
    elif "завтра" in t:
        wanted.append(today + timedelta(days=1))
    if "сегодня" in t or "этот день" in t:
        wanted.append(today)
    if re.search(r"следующ\w* недел|через неделю", t):           # \b: not «понедельник»
        wanted += [today + timedelta(days=7 + i) for i in range(7)]
    elif re.search(r"\bнедел|ближайш\w* дн|на днях", t):
        wanted += [today + timedelta(days=i) for i in range(7)]
    if "выходн" in t:
        sat = today + timedelta(days=(5 - today.weekday()) % 7)
        wanted += [sat, sat + timedelta(days=1)]
    for stem, wd in _WEEKDAYS.items():
        if re.search(r"\b(в|во|на|к)\s+" + stem, t):
            wanted.append(today + timedelta(days=(wd - today.weekday()) % 7 or 7))
    for m in _DAY_RU.finditer(t):
        month = next(v for k, v in _MONTHS.items() if m.group(2).startswith(k))
        year = today.year + (1 if month < today.month - 1 else 0)
        try:
            wanted.append(date(year, month, int(m.group(1))))
        except ValueError:
            pass
    seen, out = set(), []
    by_date = {d: day for day in days if (d := _day_date(day))}
    for w in sorted(set(wanted)):                       # in the order of the calendar
        if w in by_date and w not in seen:
            seen.add(w)
            out.append(by_date[w])
        if len(out) >= limit:
            break
    return out


def _with_weekday_title(text: str, day: dict) -> str:
    d = _day_date(day)
    if not d:
        return text
    return re.sub(r"(\d{1,2} [а-я]+ \d{4} года)", lambda m: m.group(1) + ", " + _WD_FULL[d.weekday()], text, count=1)


def _short_day(text: str) -> str:
    """A day of the machine without the three-layer degree texts: the moon's house, the facts, the sense."""
    keep = []
    for line in text.splitlines():
        s = line.strip()
        if (s.startswith(("ДЕНЬ ", "Луна:", "▸ СМЫСЛ ДНЯ", "ФАКТ МАШИНЫ")) or s.startswith("⟦")):
            keep.append(s if len(s) <= 700 else s[:700].rsplit(" ", 1)[0] + "…")   # never cut a word in half
    return "\n".join(keep)
