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
# 06.12 (owner): «Хайку основная модель и на трактовке, и на голосе»: Haiku 5.5 reads the machine's shelf (with its
# cards of meaning) by the short reader's prompt (astro_reader.md) - seconds and kopecks instead of Sonnet's minutes.
# TELEPAT_ASTRO_READER=sonnet brings back the old reading (13 sections, Sonnet).
READER = os.getenv("TELEPAT_ASTRO_READER", "haiku").strip().lower()
NOTES_MODEL = os.getenv("TELEPAT_ASTRO_NOTES_MODEL",
                        "anthropic/claude-haiku-5.5" if READER == "haiku" else "anthropic/claude-sonnet-5.5")
# 14.11 (owner, after the probe of his own chart): medium - all six sections in ~40 s for ~$0.10, the same
# substance as «high» (2 min, $0.23); a new name, so no old «high» setting can linger anywhere
# 23.11 (owner): «ставь high» - the reading by his full scenario (12 sections, the whole 30 days) gets high
# 30.11 (owner): «ставь смело медиум» - «high» thought so long that the 32000 tokens ran out on section 5 of 12
# (5 minutes, $0.46, half a chart); the depth of the talk is the avatar's and the psychologist's, not the notes'.
# A new name, so no old «high» setting can linger anywhere
NOTES_EFFORT = os.getenv("TELEPAT_NOTES_EFFORT_3011", "medium")
NOTES_MAX_TOKENS = int(os.getenv("TELEPAT_ASTRO_NOTES_MAX_TOKENS", "8000" if READER == "haiku" else "32000"))
STALL_SECONDS = int(os.getenv("TELEPAT_ASTRO_NOTES_STALL_SECONDS", "180"))
OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
_METHOD_DIR = Path(__file__).resolve().parent / "method"
# 23.11 (owner): «сквозной сценарий от зарождения асцендента - намерение, откуда кармика, развитие; Луна - главный
# фон суточного; лунный день в той же обойме» - the notes go the way the site's day horoscope reads a chart
_SECTIONS = ("НАМЕРЕНИЕ — АСЦЕНДЕНТ", "КАРМИЧЕСКАЯ ОСЬ", "ЛУНА — ЭМОЦИОНАЛЬНЫЙ ФОН", "СОЛНЦЕ — ЯДРО ЛИЧНОСТИ",
             "ПЛАНЕТЫ", "ДОМА ПО ЧАСАМ", "РЕЗЮМЕ ДНЯ", "НЕРВ ДНЯ", "РАССКАЗ О ДНЕ", "СЦЕНАРИЙ НЕДЕЛИ И МЕСЯЦА",
             "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ И ПОДХОД", "ЕСЛИ РАЗГОВОР ПОЙДЁТ О", "СВОДКА ДЛЯ ЖИВОГО РАЗГОВОРА")
# 06.12 (owner): the reader's sections - the new scheme; «Суть» in plain words, «Основание» in the sky's words
READER_SECTIONS = ("НАМЕРЕНИЕ", "ОТКУДА И КУДА", "ЧУВСТВА", "ЛИЧНОСТЬ", "ПЛАНЕТЫ", "ДЕНЬ", "РЕЗЮМЕ ДНЯ", "НЕРВ ДНЯ",
                   "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ")
_SECTIONS_SONNET = _SECTIONS
if READER == "haiku":
    _SECTIONS = READER_SECTIONS
READER_NAME = "Хайку" if "haiku" in NOTES_MODEL else "Сонет"     # who reads - on the owner's board

def _letters(heading: str) -> str:
    """A section heading reduced to its letters: «Луна – эмоциональный фон…» == «ЛУНА — ЭМОЦИОНАЛЬНЫЙ ФОН»."""
    return re.sub(r"[^А-ЯЁA-Z]", "", (heading or "").upper().replace("Ё", "Е"))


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


_HOURS_GEN = ("полуночи", "часа", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти", "десяти",
              "одиннадцати", "полудня")


def _without_period(notes: str) -> str:
    """The notes without section 10 (week and month) - with a line saying where it is."""
    return re.sub(r"^## 10\.[^\n]*\n.*?(?=^## |\Z)",
                  "## 10. СЦЕНАРИЙ НЕДЕЛИ И МЕСЯЦА\n(придёт, когда он сам спросит о будущем: «что дальше», «на неделе», "
                  "«в декабре», «перспектива»)\n\n", notes, flags=re.M | re.S)


def time_words(hhmm: str) -> str:
    """24.11 (owner: «три минуты двенадцатого» вместо 23:03) - the time as the avatar says it, ready:
    «23:03» -> «около одиннадцати вечера». The model never converts the digits itself."""
    try:
        h, m = (int(x) for x in hhmm.split(":")[:2])
    except (ValueError, AttributeError):
        return ""
    total = (h * 60 + m + 30) // 60 % 24           # the nearest whole hour
    if total == 0:
        return "около полуночи"
    if total == 12:
        return "около полудня"
    part = "ночи" if total < 4 else "утра" if total < 12 else "дня" if total < 17 else "вечера"
    return f"около {_HOURS_GEN[total % 12 or 12]} {part}"


def _with_words(hhmm: str) -> str:
    w = time_words(hhmm)
    return f"{hhmm}, {w}" if w else hhmm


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
        self.lunar_day = None          # 23.11: the lunar day of the entry second (by the Moon's rises there)
        self.lunar_day_till = ""       # ISO UTC: the next moonrise - the next lunar day begins
        self.moon_phase = ""           # 23.11: the Moon's phase in words (the machine)
        self.srok_read = ""            # 23.11 (owner): the whole perspective for Sonnet (each day's sense, transits)
        self.facts: dict = {}          # 05.12 (owner): the machine's numbers - every spoken phrase is checked against them
        self._task: asyncio.Task | None = None
        self.key: tuple[str, str] = ("", "")   # (who, day) - the chart's name in the store
        self.board: list[str] = []             # every line for the board, in order (the reader writes them)

    # ── where the work is now, in the words of the stages window on the owner's page
    def stage(self) -> str:
        if self.state in ("new", "counting"):
            return "машина считает карту входа (этап 1: «Считаю карту входа»)"
        if self.state == "reading" and not self.notes:
            return (f"карта посчитана (этап 2: «Карта входа посчитана»), {READER_NAME} начал писать заметки — "
                    f"готово 0 из {len(_SECTIONS)}")
        if self.state == "reading":
            return (f"{READER_NAME} пишет заметки (этап 3: «{READER_NAME} читает карту») — готово {self.done} из "
                    f"{len(_SECTIONS)}")
        if self.state == "ready":
            return f"всё готово (этап 4: «{READER_NAME} прочитал карту входа»)"
        return "не удалось (на экране: «Карта входа: не удалось») — заметок нет"

    def _stage_block(self, owner: bool) -> str:
        """13.11/14.11: what the notes are and that their state is in the «СЕЙЧАС» line. For a visitor not a word
        of the kitchen (no «Сонет», no «машина»): the avatar must not have it to say."""
        if not owner:
            return ("ЗАМЕТКИ ПО НЕБУ СЕКУНДЫ ЕГО ВХОДА — для тебя одного. Вслух о них, о том, как и кем они пишутся, "
                    "не говори. Готовы ли они — только в строке «СЕЙЧАС» перед его словами; в интернете их нет.")
        return ("КАРТА ВХОДА — КАК ОНА УСТРОЕНА НА САМОМ ДЕЛЕ. Это не картинка и не колесо: машина считает положение "
                f"неба на секунду его входа, потом {READER_NAME} пишет по ней текстовые заметки для тебя, "
                f"{len(_SECTIONS)} разделов. Где она сейчас — в строке «СЕЙЧАС» перед его репликой. У Влада на "
                f"странице окно этапов: «Считаю карту входа» → «Карта входа посчитана» → «{READER_NAME} читает карту: готово "
                f"разделов N из {len(_SECTIONS)}» → «{READER_NAME} прочитал карту входа». Про карту отвечай сразу, по строке "
                "«СЕЙЧАС»; в интернете её нет. Не выдумывай устройства: ни экранов, ни колёс, ни сбоев, которых нет в "
                "строке. Карта построена на уже прошедшую секунду входа: дни до входа не считай.")

    def live_line(self, owner: bool = False, plain: bool = False) -> str:
        if plain:                                    # 05.12: a visitor's talk - no hour, no Moon, no lunar day, no sections
            head = "СЕЙЧАС (верь только этой строке; что говорилось в прошлых разговорах — устарело): "
            if self.state == "ready" and (_section(self.notes, "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ")
                                          or _section(self.notes, "СВОДКА ДЛЯ ЖИВОГО РАЗГОВОРА")
                                          or _section(self.notes, "РАССКАЗ О ДНЕ")):
                return head + "понимание этого человека у тебя есть — оно выше; говори о нём самом."
            return head + "понимание этого человека ещё складывается — опирайся на то, что слышишь от него."
        hour = self.house_now()
        moon = self.moon_now()
        lunar = self.lunar_line()
        return (self._live_state(owner) + ((" " + hour) if hour else "") + ((" " + moon) if moon else "")
                + ((" " + lunar) if lunar else ""))

    def lunar_line(self, now: datetime | None = None) -> str:
        """23.11 (owner): «лунный день учитывать» - which lunar day goes now and till when (the next moonrise)."""
        try:
            n = int(self.lunar_day)
        except (TypeError, ValueError):
            return ""
        tz = ZoneInfo(self.place.get("tz") or "Europe/Samara")
        now = (now or datetime.now(timezone.utc)).astimezone(tz)
        try:
            till = datetime.fromisoformat(self.lunar_day_till).astimezone(tz) if self.lunar_day_till else None
        except ValueError:
            till = None
        phase = f" Фаза Луны: {self.moon_phase}." if self.moon_phase else ""
        if till and now >= till:
            return f"ЛУННЫЙ ДЕНЬ: {n % 30 + 1}-й (начался с восходом Луны в {_with_words(till.strftime('%H:%M'))})." + phase
        return (f"ЛУННЫЙ ДЕНЬ: {n}-й" + (f", до восхода Луны в {_with_words(till.strftime('%H:%M'))}"
                                          + ("" if till.date() == now.date() else f" ({_WD[till.weekday()]})")
                                          + f", потом {n % 30 + 1}-й" if till else "") + "." + phase)

    def lunar_block(self) -> str:
        """The lunar day for Sonnet's reading (the machine's number, the next moonrise)."""
        try:
            n = int(self.lunar_day)
        except (TypeError, ValueError):
            return ""
        tz = ZoneInfo(self.place.get("tz") or "Europe/Samara")
        try:
            till = datetime.fromisoformat(self.lunar_day_till).astimezone(tz) if self.lunar_day_till else None
        except ValueError:
            till = None
        return (f"ЛУННЫЙ ДЕНЬ (машина, по восходам Луны в его месте): {n}-й"
                + (f"; идёт до восхода Луны {_WD[till.weekday()]} {till.strftime('%d.%m %H:%M')}, затем {n % 30 + 1}-й"
                   if till else "") + "." + (f" ФАЗА ЛУНЫ (машина): {self.moon_phase}." if self.moon_phase else ""))

    def moon_now(self, now: datetime | None = None) -> str:
        """14.11 (owner): «по Луне он ориентируется по его настроению» - the Moon of this very minute: degree,
        its meaning (Код-360), the root house it walks and till when, and the next Moon events of the day."""
        tz = ZoneInfo(self.place.get("tz") or "Europe/Samara")
        now = (now or datetime.now(timezone.utc)).astimezone(tz)
        parts = []
        try:
            from telepat.astro import sky
            from telepat.astro.engine import kod360
            sky._ready()
            lon = sky._pos(sky._jd(now), sky.swe.MOON)[0]
            code = kod360.code_by_abs(lon)
            sign = int(lon // 30)
            parts.append(f"Луна {int(lon % 30) + 1}-й градус {sky.SIGNS_OF[sign]} [{code['tag']}]: "
                         f"{code['суть'].rstrip('.')}")
        except Exception:
            pass
        span = _moon_span(self.srok, self.moment, now)
        if span:
            parts.append(span)
        nxt = _moon_next(self.days, now)
        if nxt:
            parts.append("ближайшее: " + nxt)
        return ("ЭМОЦИОНАЛЬНЫЙ ФОН СЕЙЧАС: " + "; ".join(parts) + ".") if parts else ""

    def _live_state(self, owner: bool = False) -> str:
        """14.11 (owner's test): Qwen said «Сонет дочитал все шесть разделов» while 0 of 6 were written - a short
        line right before his words, saying plainly what the avatar has and what it does not."""
        # 23.11 (owner's test): Sonnet wrote «ЛУНА – ЭМОЦИОНАЛЬНЫЙ ФОН» (another dash) and the avatar said the Moon
        # section was missing - a heading is matched by its letters only (dashes, dots, case, «…» do not count)
        names = {_letters(x): x for x in _SECTIONS}
        have = [names.get(_letters(h), h.strip().rstrip("…. "))
                for h in re.findall(r"^## (.+)$", self.notes or "", flags=re.M)]
        written = {_letters(h) for h in have}
        missing = [x for x in _SECTIONS if _letters(x) not in written]
        n = len(_SECTIONS)
        who = READER_NAME if owner else "заметки"
        head = "СЕЙЧАС (верь только этой строке; что говорилось в прошлых разговорах — устарело): "
        if self.state in ("new", "counting"):
            return head + ("машина ещё считает карту, заметок нет." if owner else
                           "заметки по небу ещё готовятся — опирайся на то, что слышишь от него.")
        if self.state == "failed":
            return head + ("посчитать не удалось, заметок нет — так и скажи." if owner else
                           "заметок по небу нет — работай как психолог, по тому, что слышишь.")
        if self.state == "reading":
            got = ("готовы: " + ", ".join(have) + "; ещё нет: " + ", ".join(missing)) if have else "ни одного раздела ещё нет"
            return (head + (f"{READER_NAME} пишет заметки, готово {len(have)} из {n} — {got}. " if owner else
                            f"заметки ещё пишутся ({got}). ")
                    + "Полной картины у тебя нет: опирайся только на готовое и на то, что слышишь.")
        if missing:
            return (head + f"{who}: только {len(have)} из {n} разделов ({', '.join(have)})"
                    + (f", дальше оборвалось — {self.broken or 'без причины'}" if owner else "")
                    + f". Разделов {', '.join(missing)} нет — не выдумывай их.")
        return head + ("заметки готовы, все разделы у тебя выше." if not owner else
                       f"готова: {READER_NAME} прочитал все {n} разделов, они у тебя выше.")

    def machine_facts(self) -> dict:
        """05.12 (owner: «все цифры машинные»): the machine's numbers of this chart, from the machine's text only; an
        older chart (kept before the facts were) - from the machine's hours, lunar day, ascendant and 30 days."""
        from telepat.astro import machine_numbers
        key = (len(self.srok or ""), len(self.hours or []), len(self.days or []), bool(self.facts))
        if getattr(self, "_facts_key", None) != key:
            texts = (self.srok, *[d.get("tekst", "") for d in self.days or []])
            base = machine_numbers.machine_facts("", self.hours, self.lunar_day, texts, asc=self.asc)
            if self.facts and self.facts.get("bodies"):   # the positions read from the machine's shelf
                base = {**base, "bodies": {**base["bodies"], **self.facts["bodies"]},
                        "times": sorted(set(base["times"]) | set(self.facts.get("times") or [])),
                        "dates": sorted(set(base["dates"]) | set(self.facts.get("dates") or []))}
            self._facts_cache, self._facts_key = base, key
        return self._facts_cache

    def labels(self, now: datetime | None = None, words: bool = False) -> dict[str, str]:
        """The labels the brain writes instead of numbers, with the machine's values (machine_numbers); words=True -
        for a visitor: the same facts in words, without numbers."""
        from telepat.astro import day_now, machine_numbers
        tz = self.place.get("tz") or "Europe/Samara"
        when = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
        return machine_numbers.labels(self.machine_facts(), self.moment, tz, self.lunar_day_till, now, words=words,
                                      events=day_now.events_ahead(self, when))

    # ── the knowledge given to the avatar on every turn
    def prompt_block(self, owner: bool = False, with_period: bool = True, brief_only: bool = False) -> str:
        """24.11 (owner's test: dates of the month in every answer about his nerves) - the week and month section
        goes to the avatar only when he asks about the future (with_period). 05.12 (owner: «карта — только фон; психолог
        берёт глубокий смысл, но открыто ею не апеллирует»): brief_only - a visitor's talk sees only Sonnet's brief in
        plain words (section 13), nothing of the sky."""
        stage = self._stage_block(owner)
        if brief_only:
            brief = (reader_brief(self.notes) or _section(self.notes, "СВОДКА ДЛЯ ЖИВОГО РАЗГОВОРА")
                     or _section(self.notes, "РАССКАЗ О ДНЕ"))
            return "\n\n".join([
                "КАК ПОНИМАТЬ ЭТОГО ЧЕЛОВЕКА — глубокий смысл того, что с ним сейчас (это твоя тайная опора: откуда ты "
                "это знаешь, о небе, планетах, домах, днях и часах вслух не говори никогда; говори о нём самом, "
                "простыми словами, как живой психолог):",
                brief or "(ещё готовится — пока опирайся на то, что слышишь от него)"])
        if not self.notes and not self.srok:
            return stage
        local = self.moment.astimezone(ZoneInfo(self.place.get("tz") or "Europe/Samara"))
        parts = [stage, f"Небо секунды его входа: {local.strftime('%d.%m.%Y %H:%M')}, {self.place.get('city') or 'его город'}. "
                        "Это его состояние сейчас, а не биография; всё — гипотезы для проверки."]
        if self.notes:
            notes = self.notes if with_period else _without_period(self.notes)
            parts.append(notes + ("" if self.state == "ready" else "\n(заметки ещё дописываются)"))
        if self.hours:
            parts.append(self.hours_table())
        return "\n\n".join(parts)

    # ── 14.11 (owner): «чтобы он сразу ориентировался по времени, какие дома в какие часы идут»
    def hours_table(self) -> str:
        # 05.12 (owner: «машина даёт данные, он не сочиняет»): the hours are labels - the voice says the machine's own
        from telepat.astro.machine_numbers import _part
        rows = [f"[[дом {h['n']}]] · {'завтра ' if h['next_day'] else ''}{_part(h['from'])} · {h['theme']}"
                for h in self.hours]
        return ("ЕГО СУТКИ ПО ДОМАМ (машина, по его часам; это точнее, чем «Сегодня по часам» в заметках; время и номер "
                "дома вслух — только меткой [[дом N]], [[дом N с]], [[дом N до]], [[дом сейчас]]; их точные значения — "
                "в списке меток; своими цифрами и словами не называй):\n"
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
                return (f"Сейчас у него {_with_words(now.strftime('%H:%M'))} — идёт {h['n']}-й дом ({h['theme']}) "
                        f"до {_with_words(h['to'])}"
                        + (f"; следом {nxt['n']}-й ({nxt['theme']}) с {_with_words(nxt['from'])}" if nxt else "") + ".")
        return f"Сейчас у него {now.strftime('%H:%M')} — сутки этой карты (от входа) уже прошли."

    def period_block(self) -> str:
        """The 30-day perspective - only when he asks about the week, the month, dates or the period."""
        return ("ПЕРСПЕКТИВА НА 30 ДНЕЙ ОТ ЕГО ВХОДА (машина; даты и дома брать только отсюда; день недели — только "
                "тот, что написан в скобках рядом с датой, сам не высчитывай; служебные пометки машины вроде "
                "«для главы» или «не цитируй» — не для тебя, просто говори смысл своими словами):\n"
                + with_weekdays(self.srok, self.moment)) if self.srok else ""

    async def fetch_days(self, text: str, today: date | None = None) -> list[str]:
        """06.12 (owner): «если задан вопрос по определённому дню, тут же идёт запрос машине, машина выдаёт расчёт,
        модель только читает». The days he named that the chart does not hold yet (up to three, at most a month ahead)
        are counted by the engine now and join the chart's days. Returns the dates fetched, in words."""
        if self.state != "ready" or not self.place:
            return []
        tz = ZoneInfo(self.place.get("tz") or "Europe/Samara")
        today = today or datetime.now(timezone.utc).astimezone(tz).date()
        have = {d for day in self.days or [] if (d := _day_date(day))}
        wanted = [w for w in asked_dates(text, today) if w not in have and 0 <= (w - today).days <= 31][:3]
        if not wanted:
            return []
        got = await asyncio.gather(*(day_from_engine(self.moment, self.place, w) for w in wanted), return_exceptions=True)
        fetched = []
        for w, days in zip(wanted, got):
            if isinstance(days, list) and days:
                self.days = sorted([*(self.days or []), *days], key=lambda d: _day_date(d) or date.max)
                fetched.append(days[0].get("den", w.isoformat()))
        return fetched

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
                await notify(("Карта входа: ОБОРВАЛАСЬ — " + self.broken if self.broken else
                              f"Карта входа: уже готова ({READER_NAME} прочитал)") + (f" · ${self.cost:.2f}" if self.cost else ""))
                return
            await notify("Карта входа: " + ("машина ещё считает" if self.state in ("new", "counting")
                                            else f"{READER_NAME} пишет, готово {self.done} из {len(_SECTIONS)}"))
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
            await notify(f"Считаю карту входа: {local.strftime('%d.%m %H:%M:%S')}, {self.place.get('city') or '—'} "
                         + f"({float(self.place.get('lat')):.2f}; {float(self.place.get('lon')):.2f})".replace(".", ",") + " · "
                         + ("секунда входа с сайта" if self.from_page else "секунды входа нет — беру начало разговора"))
            data = await _engine(self.moment, self.place)
            self.asc, self.srok, self.days = data.get("asc", ""), data.get("srok", ""), data.get("dni") or []
            self.hours = house_hours(data.get("polka", ""))      # 14.11 (owner): the day divided by houses
            self.lunar_day, self.lunar_day_till = data.get("lunnyy_den"), data.get("lunnyy_den_do") or ""
            self.moon_phase = data.get("faza") or ""
            self.srok_read = data.get("srok_chtenie") or ""
            from telepat.astro import machine_numbers
            polka = data.get("polka", "")
            day_texts = tuple(d.get("tekst", "") for d in self.days) + (self.srok,)
            self.facts = machine_numbers.machine_facts(polka, self.hours, self.lunar_day, day_texts, asc=self.asc)
            await notify(f"Карта входа посчитана: асцендент {self.asc}")
            self.state = "reading"
            await self._read(data.get("polka", ""), notify)
            await self._guard(data.get("polka", ""), notify)
            # 22.11 (owner): «аватар как суточный» - the notes pass the day's machine check (degrees, aspects,
            # «на асценденте») on the engine; no answer - the notes stay as Sonnet wrote them
            fixed = await _sverka(self.moment, self.place, self.notes)
            if fixed is not None:
                self.notes, n = fixed
                await notify(f"Машина сверила карту входа: правок {n}")
            self.state = "ready"
            await notify(("Карта входа ОБОРВАЛАСЬ — " + self.broken if self.broken else f"{READER_NAME} прочитал карту входа")
                         + (f" · ${self.cost:.2f}" if self.cost else ""))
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

    async def _guard(self, polka: str, notify) -> None:
        """06.12 (owner: «такие ошибки непростительны»): every tie of two points in the notes is checked against the
        machine's own aspects. A wrong section goes back to the reader once with its errors named; what is still wrong
        after that is taken out. Never breaks the reading: any failure leaves the notes as they are."""
        from telepat.astro import aspect_guard
        try:
            aspects = aspect_guard.parse(polka)
            errors = aspect_guard.check(self.notes, aspects)
            n = sum(len(v) for v in errors.values())
            if not errors:
                await notify("Машина проверила связи планет в заметках: ошибок 0")
                return
            await notify(f"Машина проверила связи планет: ошибок {n} в разделах «" + "», «".join(errors)
                         + "» — отдаю на переписку")
            ask = ("МАШИНА ПРОВЕРИЛА ТВОИ ЗАМЕТКИ И НАШЛА ОШИБКИ В СВЯЗЯХ МЕЖДУ ТОЧКАМИ:\n"
                   + "\n".join(f"## {t}\n" + "\n".join("- " + e for e in errs) for t, errs in errors.items())
                   + "\n\nПерепиши ТОЛЬКО эти разделы, целиком, с теми же заголовками «## …» и по тем же правилам. "
                     "О связи двух точек пиши только так, как она есть у машины (список «ГЛАВНЫЕ СВЯЗИ ПО РАЗДЕЛАМ» и "
                     "полочка), и в её характере: секстиль и трин — помощь, квадрат и оппозиция — спор, соединение — "
                     "слияние. Нет аспекта — нет и связи. Больше ничего не пиши.")
            body = {"model": NOTES_MODEL, "max_tokens": 3000, "temperature": 0.4, "usage": {"include": True},
                    "messages": self._reader_messages(polka) + [{"role": "assistant", "content": self.notes},
                                                                {"role": "user", "content": ask}]}
            if READER == "haiku":
                body["reasoning"] = {"effort": os.getenv("TELEPAT_READER_EFFORT", "low")}
            headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
                       "X-Title": "Quantareon avatar entry notes check", "HTTP-Referer": "https://quantareon.com"}
            async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0)) as client:
                r = await client.post(OPENROUTER, headers=headers, json=body)
            data = r.json()
            fresh = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            cost = (data.get("usage") or {}).get("cost")
            if cost:
                self.cost = (self.cost or 0) + cost
            if fresh.strip():
                self.notes = aspect_guard.replace_sections(self.notes, fresh)
            left = aspect_guard.check(self.notes, aspects)
            if left:
                self.notes = aspect_guard.drop_wrong_sentences(self.notes, left)
            await notify(f"Машина: переписано разделов {len(errors)}; ошибок после переписки "
                         f"{sum(len(v) for v in left.values())}" + (" — неверные фразы убраны" if left else ""))
        except Exception as exc:
            logger.warning("Aspect guard failed: %s: %s", type(exc).__name__, str(exc)[:200])

    def _reader_messages(self, polka: str) -> list[dict]:
        """06.12 (owner): the reader's prompt and the machine's shelf - nothing else (the days are asked on demand)."""
        lunar = self.lunar_block()
        from telepat.astro import aspect_guard
        key = aspect_guard.key_block(aspect_guard.parse(polka))      # 06.12 (owner): the machine picks the strongest
        return [{"role": "system", "content": load_prompt("astro_reader.md")},
                {"role": "user", "content": "ПОЛОЧКА МАШИНЫ:\n\n" + polka + ("\n\n" + lunar if lunar else "")
                 + ("\n\n" + key if key else "")}]

    async def _read(self, polka: str, notify) -> None:
        body = {
            "model": NOTES_MODEL,
            "max_tokens": NOTES_MAX_TOKENS,
            "temperature": 0.7,
            "reasoning": {"effort": NOTES_EFFORT},
            "usage": {"include": True},
            "stream": True,
            "messages": self._reader_messages(polka) if READER == "haiku" else [
                {"role": "system", "content": _method_system()},
                {"role": "user", "content": "ПОЛНАЯ ПОЛОЧКА МАШИНЫ:\n\n" + polka
                 + ("\n\nПЕРСПЕКТИВА НА 30 ДНЕЙ ОТ ЕГО ВХОДА (машина: вся развёртка — Луна и Солнце по домам корня, смысл "
                    "каждого дня по асценденту дня, все транзиты к точкам корня с точным временем: ⭐ стержни, • рабочие, "
                    "· фон; лунации, узловые дни, нерв срока, точка выхода):\n"
                    + with_weekdays(self.srok_read or self.srok, self.moment) if (self.srok_read or self.srok) else "")
                 + ("\n\n" + self.lunar_block() if self.lunar_block() else "")
                 + ("\n\nСЕГОДНЯ И ЗАВТРА ПО ЧАСАМ (машина: все события дня по карте корня — точное время и смысл "
                    "градусов; Луна по домам корня):\n"
                    + "\n\n".join(_with_weekday_title(_moon_day(d.get("tekst", "")), d) for d in self.days[:2])
                    if self.days else "")
                 + "\n\n" + load_prompt("astro_notes.md")},
            ],
        }
        if READER == "haiku":
            body["reasoning"] = {"effort": os.getenv("TELEPAT_READER_EFFORT", "low")}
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
                        self.broken = f"{READER_NAME} молчал {STALL_SECONDS} сек (нет ни байта от OpenRouter)"
                        raise RuntimeError(self.broken)
                    self.last_news = time.time()
                    if self.notes and time.time() - self.last_text > STALL_SECONDS:
                        self.broken = f"{READER_NAME} {STALL_SECONDS} сек не писал ни слова (только служебные сигналы)"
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
                            await notify(f"{READER_NAME} читает карту: готово разделов {done} из {len(_SECTIONS)}")
                            await _keep(self)            # progress survives a sleeping or restarted server
        self.notes = text.strip()
        self.section_at.append(round(time.time() - self.read_from))
        have = len(re.findall(r"^## ", self.notes, flags=re.M))
        self.done = have
        if self.finish == "length":
            self.broken = f"у читателя ({READER_NAME}) кончились токены (лимит {NOTES_MAX_TOKENS}) на разделе {have} из {len(_SECTIONS)}"
        elif have < len(_SECTIONS):
            self.broken = f"{READER_NAME} закончил на {have} из {len(_SECTIONS)} разделов"
        if not self.notes:
            raise RuntimeError("Sonnet returned no notes")


def no_chart_block(owner: bool = False) -> str:
    """14.11 (owner's test): with no chart the avatar said «Сонет дочитал все шесть разделов» - he must know."""
    if owner:
        return ("СЕЙЧАС: карты входа в этом разговоре нет — она не считалась (нет места на колесе или карта "
                "выключена). Если спросят — так и скажи; не выдумывай ни этапов, ни содержания.")
    return "СЕЙЧАС: заметок по небу нет — работай как психолог, по тому, что слышишь; ничего о небе не выдумывай."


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
    # 30.11 (owner's test: the card was empty while the avatar had the notes): the chart of his last press is
    # read straight from the store - the same snapshot the avatar follows
    try:
        last = await owner_test_chart()
        if last is not None and last.state not in ("ready", "failed"):
            snap = await _snap_get(last.key)
            if snap:
                last.apply(snap)
    except Exception:
        last = None
    rows = [_row(who, day, c) for (who, day), c in _CACHE.items()]
    if last is not None and last.key and all(c is not last for c in _CACHE.values()):
        rows.append(_row(last.key[0], last.key[1], last))
    try:
        store = avatar_brain._store()
        kept = (await store.get.aio(_KEPT) if store is not None else avatar_brain._memory.get(_KEPT)) or []
    except Exception:
        kept = []
    seen = {(r["kto"], r["vhod"]) for r in rows}
    rows += [r for r in kept if (r.get("kto"), r.get("vhod")) not in seen]
    return sorted(rows, key=lambda r: r.get("_t") or 0, reverse=True)


_SNAP_FIELDS = ("state", "asc", "srok", "days", "notes", "started", "cost", "from_page", "done", "read_from",
                "section_at", "last_news", "last_text", "chars", "finish", "tokens", "broken", "board", "hours",
                "lunar_day", "lunar_day_till", "moon_phase", "srok_read", "facts")


def _remote() -> bool:
    return bool(os.getenv("MODAL_TASK_ID")) and os.getenv("TELEPAT_CHART_REMOTE", "1") != "0"


# 23.11: the reading method changed (the site's day method, the lunar day) - charts read the old way are read anew
_METHOD = "7" if READER == "haiku" else "6"   # 06.12: the Haiku reader by the new scheme - every chart read anew
_METHOD_OLD = "6"   # 05.12: + the brief for the live talk (section 13) - a chart read before is read anew


def _snap_name(key: tuple[str, str]) -> str:
    return "karta:" + key[0] + ":" + key[1] + (":m" + _METHOD if _METHOD != "1" else "")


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
    rows, seen = [], set()
    for m in _HOUR_ROW.finditer(polka or ""):        # 23.11: the shelf by the scenario names house 1 twice
        if int(m.group(1)) in seen:
            continue
        seen.add(int(m.group(1)))
        rows.append({"n": int(m.group(1)), "from": m.group(2), "to": m.group(3), "next_day": bool(m.group(4)),
                     "theme": m.group(5).strip()})
    return rows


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


_MOON_HOUSE = re.compile(r"(\d{2})\.(\d{2})(?: \(\S+\))? (\d{2}):(\d{2}) – (\d{2})\.(\d{2})(?: \(\S+\))? (\d{2}):(\d{2}) · "
                         r"Луна (?:в|во) (\S+) доме корня \(([^)]*)\)")
_MOON_EVENT = re.compile(r"☽ (\d{2})\.(\d{2}) (\d{2}):(\d{2}) · (Луна [^—\n]+?)\s+—")
_MOON_SENSE = re.compile(r"СМЫСЛ ПО ГРАДУСАМ: (.+?)(?:\n|$)")


def _local(start: datetime, tz, d: int, mo: int, h: int, mi: int) -> datetime:
    year = start.year + (1 if mo < start.astimezone(tz).month - 1 else 0)
    return datetime(year, mo, d, h, mi, tzinfo=tz)


_ORD = {w + "ом": (w + "ому", n) for w, n in (("перв", "первый"), ("втор", "второй"), ("пят", "пятый"),
                                             ("шест", "шестой"), ("седьм", "седьмой"), ("восьм", "восьмой"),
                                             ("девят", "девятый"), ("десят", "десятый"), ("одиннадцат", "одиннадцатый"),
                                             ("двенадцат", "двенадцатый"))}
_ORD["третьем"] = ("третьему", "третий")
_ORD["четвёртом"] = ("четвёртому", "четвёртый")


def _moon_span(srok: str, start: datetime, now: datetime) -> str:
    """«идёт по 2-му дому корня (деньги, ресурсы, своё) до вс 15:32, потом — 3-й (слово…)» from the 30 days."""
    spans = [(_local(start, now.tzinfo, int(m[1]), int(m[2]), int(m[3]), int(m[4])),
              _local(start, now.tzinfo, int(m[5]), int(m[6]), int(m[7]), int(m[8])), m[9], m[10])
             for m in _MOON_HOUSE.finditer(srok or "")]
    for i, (a, b, house, theme) in enumerate(spans):
        if a <= now < b:
            nxt = spans[i + 1] if i + 1 < len(spans) else None
            till = f"{_WD[b.weekday()]} {b.strftime('%d.%m %H:%M')}"
            return (f"идёт по {_ORD.get(house, (house, house))[0]} дому корня ({theme}) до {till}"
                    + (f", потом — {_ORD.get(nxt[2], (nxt[2], nxt[2]))[1]} дом ({nxt[3]})" if nxt else ""))
    return ""


def _moon_next(days: list[dict], now: datetime, limit: int = 2) -> str:
    """The next Moon events by the clock (from the machine's days), with what the degrees mean."""
    out = []
    for day in days[:3]:
        text = day.get("tekst", "")
        for m in _MOON_EVENT.finditer(text):
            when = _local(now, now.tzinfo, int(m[1]), int(m[2]), int(m[3]), int(m[4]))
            if when <= now:
                continue
            sense = _MOON_SENSE.search(text[m.end():m.end() + 2500])
            together = ""
            if sense and "ВМЕСТЕ:" in sense[1]:
                together = sense[1].split("ВМЕСТЕ:", 1)[1].strip()
            out.append(f"{'сегодня' if when.date() == now.date() else _WD[when.weekday()]} в {when.strftime('%H:%M')} — "
                       f"{m[5].strip()}" + (f" ({together})" if together else ""))
            if len(out) >= limit:
                return "; ".join(out)
    return "; ".join(out)


def _moon_day(text: str) -> str:
    """A machine day for Sonnet: the Moon's house and EVERY timed event of the day with its degree meanings.
    23.11 (owner's critique): only lines with the word «Луна» were kept - «в 13:31 Меркурий встаёт в оппозицию к Луне»
    (the case «Луне») and «в 23:09 Венера к узлам» never reached Sonnet; now nothing timed is dropped."""
    keep = []
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith(("ДЕНЬ ", "Луна:", "⟦", "ФАКТ МАШИНЫ", "◆ СМЫСЛ ПО ГРАДУСАМ", "▸ СМЫСЛ ДНЯ", "•", "·", "◉")):
            keep.append(s if len(s) <= 900 else s[:900].rsplit(" ", 1)[0] + "…")
    return "\n".join(keep)


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


_PERIOD = re.compile(r"недел|месяц|месяч|период|перспектив|декабр|январ|ближайш|на днях|что (меня )?ждёт|впереди|"
                     r"что дальше|нов(ый|ого|ому) год|до конца года|"
                     r"что будет|\d{1,2}[-–]?(го|е|ое)? (ноябр|декабр)|числ", re.I)


def wants_period(text: str) -> bool:
    return bool(_PERIOD.search((text or "").lower().replace("ё", "е").replace("ждет", "ждёт")))


def _whole_sections(text: str) -> str:
    cut = text.rfind("\n## ")
    return text[:cut].strip() if cut > 0 else ""


async def day_from_engine(moment: datetime, place: dict, day: date) -> list[dict]:
    """06.12: one day counted by the engine from the chart of entry (POST /api/avatar/den) - the same day texts as
    the chart's own days."""
    body = {"iso": moment.isoformat(), "lat": place.get("lat"), "lon": place.get("lon"),
            "tz_name": place.get("tz") or "Europe/Samara", "mesto": place.get("city") or "", "den": day.isoformat()}
    async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=5.0)) as client:
        r = await client.post(ENGINE_URL + "/api/avatar/den", json=body)
    data = r.json()
    if r.status_code != 200 or not data.get("ok"):
        raise RuntimeError(f"engine day HTTP {r.status_code}")
    return list(data.get("dni") or [])


async def _engine(moment: datetime, place: dict) -> dict:
    body = {"iso": moment.isoformat(), "lat": place.get("lat"), "lon": place.get("lon"),
            "tz_name": place.get("tz") or "Europe/Samara", "mesto": place.get("city") or ""}
    # 06.12 (owner): «30 дней заранее не писать; спросил про день — тут же запрос машине»: the chart of entry comes
    # with today and tomorrow and the month's new/full Moons; any other day - day_from_engine() when he asks
    if os.getenv("TELEPAT_ENGINE_FAST", "1") != "0":
        body["bystro"] = True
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


async def _sverka(moment: datetime, place: dict, notes: str) -> tuple[str, int] | None:
    """22.11: the engine's machine check of the daily horoscope, run on the avatar's notes (/api/avatar/sverka)."""
    if not (notes or "").strip():
        return None
    body = {"iso": moment.isoformat(), "lat": place.get("lat"), "lon": place.get("lon"),
            "tz_name": place.get("tz") or "Europe/Samara", "mesto": place.get("city") or "", "tekst": notes}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
            r = await client.post(ENGINE_URL + "/api/avatar/sverka", json=body)
        data = r.json()
        text = data.get("tekst") if r.status_code == 200 and data.get("ok") else None
        if not text or len(text) < len(notes) * 0.9:     # a broken answer never replaces the notes
            logger.warning("Entry chart check skipped: HTTP %s", r.status_code)
            return None
        return text, int(data.get("pravok") or 0)
    except Exception as exc:
        logger.warning("Entry chart check failed: %s", type(exc).__name__)
        return None


def chart_for(user_id: str | None, place: dict | None, entry_iso: str | None,
              exact: bool = False, *, fixed_moment: datetime | None = None) -> EntryChart | None:
    """The visitor's entry chart for today - the cached one, or a new one (not started yet).
    30.11 (owner): «карту только при нажатии оракула» - exact=True: the chart of this very second, its own
    reading; nothing is taken from an earlier chart of the same day."""
    if not place or place.get("lat") is None or place.get("lon") is None:
        return None
    moment = fixed_moment if fixed_moment is not None else entry_moment(entry_iso)
    tz = place.get("tz") or "Europe/Samara"
    try:
        day = moment.astimezone(ZoneInfo(tz)).date().isoformat()
    except Exception:
        day = moment.date().isoformat()
    # 23.11 (owner, VPN test): a chart read for another place is never taken again - the place is in its name
    try:
        at = f"{float(place['lat']):.2f},{float(place['lon']):.2f}"
    except (TypeError, ValueError):
        return None
    key = (user_id or at, f"{moment.isoformat() if exact else day}@{at}")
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


async def paid_chart(ref: dict, *, start: bool = False) -> EntryChart:
    """Restore the same chart until the paid code expires, including across browsers and restarts."""
    moment = datetime.fromisoformat(ref["iso"])
    chart = chart_for(ref["key"], ref["place"], ref["iso"], exact=True, fixed_moment=moment)
    chart.from_page = True

    if chart.state != "ready":
        snap = await _snap_get(chart.key)
        if snap:
            chart.apply(snap)
    if start and chart.state != "ready" and (chart._task is None or chart._task.done()):
        async def keep_progress(_text: str) -> None:
            if not _remote():
                await _snap_put(chart.key, chart.snapshot())
        chart.start(keep_progress)
    return chart


# ── 23.11 (owner): «Тест» on his panel - the chart is made the second he presses it, at the browser's place
OWNER_TEST = "owner-test"
_TEST_POINTER = "karta:owner-test:pointer"


async def _store_get(name: str):
    from telepat.core import avatar_brain
    store = avatar_brain._store()
    try:
        return await store.get.aio(name) if store is not None else avatar_brain._memory.get(name)
    except Exception:
        return None


async def _store_put(name: str, value) -> None:
    from telepat.core import avatar_brain
    store = avatar_brain._store()
    if store is not None:
        await store.put.aio(name, value)
    else:
        avatar_brain._memory[name] = value


async def press_start(who: str, place: dict, now: datetime | None = None) -> EntryChart | None:
    """30.11 (owner): «карта только при нажатии на аватара» - the chart of this very second (the press); the
    reading starts at once; the talk that follows takes it by press_chart(who)."""
    moment = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    chart = chart_for(who, place, moment.isoformat(), exact=True)
    if chart is None:
        return None
    chart.from_page = True
    await _store_put(_TEST_POINTER if who == OWNER_TEST else "karta:" + who + ":pointer",
                     {"iso": moment.isoformat(), "place": place})
    if chart.state == "new":
        async def quiet(_text: str) -> None:
            return None
        chart.start(quiet)
    return chart


async def owner_test_start(place: dict, now: datetime | None = None) -> EntryChart | None:
    """His press of the avatar on the admin page: the chart of this very second at home."""
    return await press_start(OWNER_TEST, place, now)


async def owner_test_off() -> None:
    """23.11 (owner): «Тест» pressed again - red: his page has no test chart until the next press."""
    await _store_put(_TEST_POINTER, None)


async def owner_test_chart() -> EntryChart | None:
    """The chart of his last press (it lives 25 hours, like any entry chart), or None."""
    return await press_chart(OWNER_TEST)


def pressed_here(who: str, within: float = 60 * 60) -> EntryChart | None:
    """30.11: this visitor's last press chart held by this server (the last hour), or None."""
    mine = [c for k, c in _CACHE.items() if k[0] == who and c.state != "failed"
            and (datetime.now(timezone.utc) - c.moment).total_seconds() <= within]
    return max(mine, key=lambda c: c.moment) if mine else None


async def press_chart(who: str) -> EntryChart | None:
    """30.11: the chart of this visitor's last press of the avatar, or None."""
    pointer = await _store_get(_TEST_POINTER if who == OWNER_TEST else "karta:" + who + ":pointer")
    if not isinstance(pointer, dict) or not pointer.get("iso") or not isinstance(pointer.get("place"), dict):
        return None
    moment = entry_moment(pointer["iso"])
    if moment.isoformat() != datetime.fromisoformat(pointer["iso"]).astimezone(timezone.utc).replace(
            microsecond=0).isoformat():
        return None                                  # older than a day: a new «Тест» is needed
    return chart_for(who, pointer["place"], pointer["iso"], exact=True)


# ── the days he asks about
_MONTHS = {"январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5, "июн": 6, "июл": 7, "август": 8,
           "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12}
_WEEKDAYS = {"понедельник": 0, "вторник": 1, "сред": 2, "четверг": 3, "пятниц": 4, "суббот": 5, "воскресень": 6}
_DAY_RU = re.compile(r"(\d{1,2})(?:-?(?:го|е|ое))?\s+(январ\w*|феврал\w*|март\w*|апрел\w*|ма[йя]\w*|июн\w*|июл\w*|август\w*|"
                     r"сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)")
_MONTH_NAMES = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября",
                "октября", "ноября", "декабря"]


def _day_date(day: dict) -> date | None:
    m = re.match(r"(\d{1,2}) ([а-я]+) (\d{4})", day.get("den", ""))
    if not m or m.group(2) not in _MONTH_NAMES:
        return None
    return date(int(m.group(3)), _MONTH_NAMES.index(m.group(2)) + 1, int(m.group(1)))


def reader_brief(notes: str) -> str:
    """06.12 (owner): what the avatar is given from the reader - the «Суть» of every section in plain words and the
    psychological portrait whole; the «Основание» lines (the sky's words) only when he asks about astrology."""
    if not _section(notes, "ОТКУДА И КУДА"):           # an old reading (Sonnet, 13 sections) - its own brief
        return ""
    rows = []
    for title in READER_SECTIONS[:-1]:
        part = _section(notes, title)
        m = re.search(r"Суть:\**\s*(.+?)(?=\n\s*\**Основание|\Z)", part, flags=re.S)
        # 06.12 (probe): «ДЕНЬ», «РЕЗЮМЕ», «НЕРВ» came without the «Суть:» mark - the section itself, without «Основание»
        text = m.group(1) if m else re.split(r"\n\s*\**Основание", part)[0]
        text = re.sub(r"\s+", " ", text.replace("**", "")).strip(" *")
        if text:
            rows.append(title.capitalize() + ": " + text)
    portrait = _section(notes, "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ")
    if portrait:
        rows.append("Психологический портрет: " + re.sub(r"\s+", " ", portrait).strip())
    return "\n".join(rows)


def _section(notes: str, title: str) -> str:
    """One section of Sonnet's notes by its title, without the heading."""
    m = re.search(r"^## [^\n]*" + re.escape(title) + r"[^\n]*\n(.*?)(?=^## |\Z)", notes or "", flags=re.M | re.S)
    return m.group(1).strip() if m else ""


def pick_days(text: str, days: list[dict], today: date, limit: int = 7) -> list[dict]:
    seen, out = set(), []
    by_date = {d: day for day in days if (d := _day_date(day))}
    for w in asked_dates(text, today):                  # in the order of the calendar
        if w in by_date and w not in seen:
            seen.add(w)
            out.append(by_date[w])
        if len(out) >= limit:
            break
    return out


def asked_dates(text: str, today: date) -> list[date]:
    """05.12: the days he named («20 декабря», «в пятницу», «завтра», «на неделе»), in the order of the calendar."""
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
    # 05.12 (owner's log 20:56-20:57: «15-ая», «до 5-го, до 6-го. Января.»): a day without its month beside it - the
    # month he named somewhere in these words, else the nearest such day from today on
    months = {v for k, v in _MONTHS.items() for mm in re.finditer(r"\b(" + k + r")\w*", t) if mm}
    named = {int(m.group(1)) for m in _DAY_RU.finditer(t)}
    bare = [int(m.group(1)) for m in re.finditer(r"(?<![\d:.])\b(\d{1,2})-?(?:го|е|ое|ая|ого|ой|я)\b", t)]
    bare += [n for w, n in _ORD_DAYS if re.search(r"\b" + w + r"(?:ое|ого|ая|ое|ым|ом)\b", t)]
    for day in bare:
        if day in named or not 1 <= day <= 31:
            continue
        if len(months) == 1:
            month = next(iter(months))
            year = today.year + (1 if month < today.month - 1 else 0)
        else:
            month, year = (today.month, today.year) if day >= today.day else (
                (today.month % 12) + 1, today.year + (1 if today.month == 12 else 0))
        try:
            wanted.append(date(year, month, day))
        except ValueError:
            pass
    return sorted(set(wanted))


_ORD_DAYS = [("двадцать перв", 21), ("двадцать втор", 22), ("двадцать трет", 23), ("двадцать четв[её]рт", 24),
             ("двадцать пят", 25), ("двадцать шест", 26), ("двадцать седьм", 27), ("двадцать восьм", 28),
             ("двадцать девят", 29), ("тридцать перв", 31), ("тридцат", 30), ("двадцат", 20), ("девятнадцат", 19),
             ("восемнадцат", 18), ("семнадцат", 17), ("шестнадцат", 16), ("пятнадцат", 15), ("четырнадцат", 14),
             ("тринадцат", 13), ("двенадцат", 12), ("одиннадцат", 11), ("десят", 10)]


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
