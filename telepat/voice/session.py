from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import uuid

import httpx
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from time import monotonic
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

from telepat.avatar.models import AvatarRenderRequest
from telepat.avatar.service import avatar_service
from telepat.core import seans
from telepat.core.models import ChatRequest
from telepat.core.orchestrator import orchestrator
from telepat.llm.router import ConversationUnavailableError

from .deepgram import DeepgramStreamingSTT
from .speech_text import (STOP_WORDS, drop_cliches, glue_text, is_ack_enough, is_backchannel, is_stop_only, wants_the_rest, speech_words, split_sentences,
                          thought_unfinished, thought_wait, to_spoken)
from . import openers
from .brain_route import BrainRouter
from telepat.llm import web_lookup
from .turn_judge import judge_turn, voice_judge
from .tts_router import tts_router
from .yandex_tts import yandex_tts

PCM_SAMPLE_RATE = 24000
RESUME_WORD = os.getenv("TELEPAT_RESUME_WORD", "Продолжаю.")   # 05.12 (owner): said before the rest
RESUME_BACK_PHRASE = os.getenv("TELEPAT_RESUME_BACK_PHRASE", "Я снова на связи. Продолжаем.")   # 05.12: the line came back
IDLE_FIRST_PHRASE = os.getenv("TELEPAT_IDLE_FIRST_PHRASE", "Ты здесь? Продолжим?")   # 05.12: 30 s of quiet
IDLE_SECOND_PHRASE = os.getenv("TELEPAT_IDLE_SECOND_PHRASE", "Я здесь. Когда захочешь продолжить — просто скажи.")
WATCH_PHRASE = os.getenv("TELEPAT_WATCH_PHRASE", "Секунду, я здесь, сейчас отвечу.")   # 05.12: the watchdog's second time
RESUME_BACK_PHRASE_EN = os.getenv("TELEPAT_RESUME_BACK_PHRASE_EN", "I'm back. Let's go on.")
IDLE_FIRST_PHRASE_EN = os.getenv("TELEPAT_IDLE_FIRST_PHRASE_EN", "Are you there? Shall we go on?")
IDLE_SECOND_PHRASE_EN = os.getenv("TELEPAT_IDLE_SECOND_PHRASE_EN", "I'm here. Whenever you want to go on, just say so.")
# 05.12 (owner's test 20:48): which server process this is - after a dropped line the page tells whether it came back
# to the same one (the network dropped) or to a new one (the old one restarted or fell)
BOOT_ID = os.getenv("MODAL_TASK_ID") or uuid.uuid4().hex[:12]
RESUME_PENDING_PHRASE = os.getenv("TELEPAT_RESUME_PENDING_PHRASE",
                                  "Прости, связь на секунду пропала. Я тебя слышал, сейчас отвечу.")

# 05.12 (owner: «больше 10 секунд тишина — критично, он должен переспросить»): the page heard no voice from the
# face for 10 s after his words - the avatar asks again
SILENCE_PHRASE = os.getenv("TELEPAT_SILENCE_PHRASE", "Прости, я тебя не расслышал. Повтори, пожалуйста.")
SILENCE_PHRASE_EN = os.getenv("TELEPAT_SILENCE_PHRASE_EN", "Sorry, I didn't catch that. Could you say it again?")
WATCH_PHRASE_EN = os.getenv("TELEPAT_WATCH_PHRASE_EN", "One moment, I'm here, answering now.")
_BRAIN_NAME = {"qwen": "Квин", "sonnet": "Сонет", "gpt": "GPT"}
RESUME_WORD_EN = os.getenv("TELEPAT_RESUME_WORD_EN", "Let me continue.")   # the English page
# 22.11 (owner's log): Sonnet's first phrase was ready in 1.2 s, but Yandex gave no voice for 24 s (the kept-open
# connection hung) - the avatar stood silent. The first piece of voice is waited this long, then asked again
# on a fresh connection.
TTS_FIRST_CHUNK_SECONDS = float(os.getenv("TELEPAT_TTS_FIRST_CHUNK_SECONDS", "2.5"))
PCM_IN_BYTES_PER_SECOND = 16000 * 2     # his voice from the browser: 16 kHz, 16 bit, mono
MIC_KEEP_SECONDS = 12
# 14.11 (owner): the end of a paid consultation - a gentle minute's warning and a goodbye
# 14.11 (owner): the last minute is the avatar's own summary (a turn of his, by this talk); the last seconds are
# Влад's goodbye, always the same
BYE_PHRASE = os.getenv("TELEPAT_ZAPIS_BYE", "Наше время консультации подходит к концу. Я был рад нашей встрече и "
                       "знакомству. Желаю {tebe} всех благ и надеюсь на новые встречи.")
_VY = re.compile(r"(?<![а-яё])(вы|вас|вам|вами|ваш\w*)(?![а-яё])", re.I)
_TY = re.compile(r"(?<![а-яё])(ты|тебя|тебе|тобой|твой|твоя|твоё|твои)(?![а-яё])", re.I)


def talk_clock(minutes: int, until: datetime, now: datetime | None = None) -> str:
    """«Консультация 30 минут, идёт 12-я, осталось 18 — сейчас работа»: the stage by the owner's plan."""
    now = now or datetime.now(timezone.utc)
    total = minutes * 60
    left = max(0, int((until - now).total_seconds()))
    passed = max(0, total - left)
    stage = ("итог (последняя минута)" if left <= 60 else "сведение: новых тем не открывай, собирай нить"
             if left <= 180 else "вход: подстройка и одна догадка" if passed < total * 0.10 else
             "запрос: что он на самом деле хочет" if passed < total * 0.25 else "работа и развитие")
    return (f"Консультация {minutes} минут, идёт {min(minutes, passed // 60 + 1)}-я, осталось "
            f"{(left + 59) // 60} мин — сейчас {stage}.")
BROWSER_REDEMPTION_SECONDS = 0.48       # the browser detector says «silence» after 15 frames of it

# Phrase cutting while the reply streams in (as the site assistant does): a point
# between digits ("17,9") is not a sentence end. The first phrase may also be cut
# at a comma once it is long enough, so the voice starts sooner.
_SENTENCE_END = re.compile(r"[.!?…](?=\s)|\n")
_NATURAL_BREAK = re.compile(r"[,;:—–](?=\s)")


# 08.11 (owner): only these questions may get a long answer; anything else is a short, human reply
_WANTS_LONG = re.compile(
    r"расскаж|объясн|поясн|подробн|опиши|разбер|прогноз|гороскоп|натал|карт[ауеы]\b|что так(ое|ая|ой)|"
    r"как (это )?(работает|устроен)|почему|зачем|в чём смысл|что значит|ожида|ждёт|ждет|"
    r"tell me|explain|in detail|why\b", re.I)


VOICE_MAX = int(os.getenv("TELEPAT_VOICE_MAX_LETTERS", "240"))   # 05.12: Yandex v3 refuses more than 250 letters


# 05.12 (owner): he asks about astrology himself - the avatar may answer it (as a wise psychologist who knows it)
_ASKS_SKY = re.compile(r"астролог|гороскоп|натал|карт[аеуы]\b|по звёзд|по звезд|звёзды|звезды|планет|знак\w*\s+(?:зодиак|у меня)|"
                       r"асцендент|\bлун(?:а|е|у|ы|о|ой|ою)\b|солнц|меркури|венер|марс|юпитер|сатурн|уран|нептун|плутон|хирон|"
                       r"ретроград|аспект|транзит|новолун|полнолун|лунн\w*\s+д|\bдом[ае]?\b.{0,12}(?:карт|астролог)", re.I)


def _voice_pieces(text: str, limit: int = VOICE_MAX) -> list[str]:
    """05.12 (owner's log 19:42, «Too long text» checked on Yandex: 240 letters - voice, 260 - error): a phrase longer
    than the limit is said in several pieces - by sentences, then by commas, then by words."""
    text = (text or "").strip()
    if len(text) <= limit:
        return [text] if text else []
    bits: list[str] = []
    for sentence in re.split(r"(?<=[.!?…])\s+", text):
        for clause in ([sentence] if len(sentence) <= limit else re.split(r"(?<=[,;:—–])\s+", sentence)):
            while len(clause) > limit:                     # one very long clause - by words
                cut = clause.rfind(" ", 0, limit)
                cut = cut if cut > limit // 3 else limit
                bits.append(clause[:cut].strip())
                clause = clause[cut:].strip()
            if clause:
                bits.append(clause)
    out: list[str] = []
    for bit in bits:                                       # glued back up to the limit
        if out and len(out[-1]) + 1 + len(bit) <= limit:
            out[-1] = out[-1] + " " + bit
        else:
            out.append(bit)
    return out


def _phrase_cut(text: str, *, first: bool) -> int | None:
    # 07.11 (owner): the first piece is voiced as soon as it is ready - already at a comma,
    # not waiting for the end of the sentence (live avatar only).
    # 09.11 (owner): «отдавать первый кусок» - the first piece goes at the first comma after ~10
    # letters («Спасибо, брат,», «Работать буду так же,»); the next pieces are made in advance
    # while it plays, so the speech does not break into bits
    min_chars = 6 if first else 25
    for m in _SENTENCE_END.finditer(text):
        if m.end() >= min_chars:
            return m.end()
    if first:
        for m in _NATURAL_BREAK.finditer(text):
            if m.end() >= 10:
                return m.end()
        # 12.11 (owner): Sonnet likes a long start («Как тихая подсветка в комнате, …») and the voice waited
        # for its first comma ~0.7 s - the first FIRST_PIECE_WORDS whole words go at once (not ending on
        # «в», «и», «что»…: the next word is waited for)
        if FIRST_PIECE_WORDS > 0:
            count = 0
            for m in re.finditer(r"\S+(?=\s)", text):
                count += 1
                word = m.group().lower().strip(".,!?…:;—–-«»\"")
                # 12.11 (owner's test): «на конец, января», «с 12 по 18, декабря» - not after a number or
                # a word that waits for its month / noun
                # 13.11 (owner's board): «двадцать, седьмого года» - a number said in words is not cut either,
                # nor a month (its year follows)
                nxt = re.match(r"\s*(\S+)", text[m.end():])
                nxt = (nxt.group(1).lower().strip(".,!?…:;—–-«»\"") if nxt else "")
                # 13.11: «на вторую декаду, декабря», «по этой, неделе» - not before a month or a number,
                # not after «этой», «тот», «весь»
                if (count >= FIRST_PIECE_WORDS and word not in _GLUE_WORDS and not word[:1].isdigit()
                        and word not in _WAIT_WORDS and not _NUMBER_WORD.match(word)
                        and not (nxt and (_NUMBER_WORD.match(nxt) or nxt[:1].isdigit()))):
                    return m.end()
    return None


# 06.12 (owner's board: «крутиться, в голове», «сильнее, самих косяков» - the voice paused mid-thought): the first
# sentence is no longer cut after a few words with a made-up comma; it goes at its own comma or its end
FIRST_PIECE_WORDS = int(os.getenv("TELEPAT_FIRST_PIECE_WORDS", "0"))
_NUMBER_WORD = re.compile(
    r"^(ноль|нол[яюе]|один|одна|одно|одну|одного|одной|два|две|двух|три|трёх|трех|четыре|четырёх|пять|шесть|семь|"
    r"восемь|девять|десять|\w*надцат\w*|двадцат\w*|тридцат\w*|сорок\w*|пятьдесят|шестьдесят|семьдесят|"
    r"восемьдесят|девяност\w*|пят\w*десят\w*|сто|ста|\w*сот\w*|двест\w*|трист\w*|четырест\w*|тысяч\w*|"
    r"миллион\w*|перв\w*|втор\w*|трет\w*|четв[её]рт\w*|пят\w*|шест\w*|седьм\w*|восьм\w*|девят\w*|десят\w*|"
    r"полтор\w*|плюс|минус|январ\w*|феврал\w*|март\w*|апрел\w*|ма[йяе]|июн\w*|июл\w*|август\w*|"
    r"сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)$")
_WAIT_WORDS = {"конец", "конце", "начало", "начале", "середину", "середине", "неделю", "неделе", "месяц",
               "день", "ночь", "утро", "вечер", "число", "числа", "года", "году"}
_GLUE_WORDS = {"в", "во", "на", "и", "а", "но", "что", "чтобы", "как", "с", "со", "к", "ко", "по", "о", "об", "у",
               "за", "из", "не", "ни", "же", "ли", "бы", "для", "от", "до", "при", "про", "без", "над", "под",
               "или", "то", "это", "так", "если", "когда", "где", "мне", "меня", "тебе", "тебя", "свой", "свою",
               "его", "её", "ее", "их", "мой", "моя", "твой", "твоя", "очень", "уже", "ещё", "еще", "даже", "только",
               "этой", "этот", "эта", "эту", "этом", "этим", "эти", "этих", "тот", "та", "ту", "той", "том", "тем",
               "те", "весь", "вся", "всю", "всей", "всё", "все", "каждый", "каждую", "каждой", "какой", "какая",
               "какую", "какие", "наш", "наша", "нашу", "ваш", "вашу", "свои", "своей", "своём", "самый", "самую"}


def _heard_part(phrases: list[tuple[float, float, str]], elapsed: float) -> str:
    """What he really said aloud by `elapsed` seconds of his voice (the last phrase cut by time)."""
    said: list[str] = []
    for start, end, text in phrases:
        if start >= elapsed:
            break
        if end <= elapsed or end <= start:
            said.append(text)
            continue
        words = text.split()
        n = int(len(words) * (elapsed - start) / (end - start))
        if n > 0:
            said.append(" ".join(words[:n]))
        break
    return " ".join(said).strip()


async def _replay(chunks: list[bytes]):
    for chunk in chunks:
        yield chunk


def _unsaid_part(planned: list[str], tail: str, heard: str) -> str:
    """09.11 (owner): what he was going to say next when he was interrupted - the rest of the answer
    after the words he really said aloud (so the next answer can go on from that very place)."""
    words = " ".join([*planned, tail or ""]).split()
    cut = len((heard or "").split())
    # 24.11 (owner's test: «…мелочам, отойди минут на десять…») - he goes on from the start of the sentence that
    # was cut, never from a scrap of it
    while 0 < cut < len(words) and not re.search(r"[.!?…]$", words[cut - 1]):
        cut -= 1
    return " ".join(words[cut:]).strip()[:900]


logger = logging.getLogger(__name__)


def entry_notes_wants_period(text: str) -> bool:
    from telepat.astro import entry_notes
    return entry_notes.wants_period(text or "")

# 24.11 (owner: «он же приветствует, когда я захожу, и разговор начинается») - the avatar greets at once and talks
# as a psychologist while the chart comes; no waiting (0). The wait is kept only as an option.
CHART_START_SECTIONS = int(os.getenv("TELEPAT_CHART_START_SECTIONS", "0"))
CHART_WAIT_MAX = float(os.getenv("TELEPAT_CHART_WAIT_MAX", "600"))           # never wait longer than 10 minutes
PSY_EVERY = max(1, int(os.getenv("TELEPAT_PSY_EVERY", "1")))   # 24.11 (owner): from his first turn, every turn     # 24.11: the background psychologist, every N turns
_CUE_SKIP = {"сейчас", "сегодня", "завтра", "который", "которые", "просто", "вообще", "значит", "потому", "только",
             "можно", "нужно", "будет", "делать", "говорю", "скажи", "смотри", "хорошо", "понял", "понятно", "спасибо",
             "давай", "немного", "немножко", "сказать", "думаю", "знаешь", "такой", "такая", "такое", "этого", "этому"}
_HEDGES = ("наверное", "может быть", "не знаю", "как бы", "вроде", "типа", "не уверен", "не уверена")
_ABSOLUTES = ("всегда", "никогда", "должен", "должна", "обязан", "все против", "ничего не")


def voice_cues(text: str, seconds: float, history: list[str]) -> str:
    """24.11 (owner): the avatar hears only words - the server tells it what it can measure: pace, length,
    hedges, «всегда / никогда / должен», the words he keeps coming back to."""
    words = speech_words(text)
    cues = []
    if seconds >= 1.0 and len(words) >= 5:
        rate = len(words) / seconds
        if rate < 1.2:
            cues.append("говорит медленно, с паузами — подбирает слова или ему непросто")
        elif rate > 3.3:
            cues.append("говорит быстро, на одном дыхании")
    if len(words) <= 3:
        cues.append("ответил очень коротко")
    elif len(words) >= 45:
        cues.append("говорит много и развёрнуто")
    low = " " + " ".join(words) + " "
    if sum(low.count(" " + h + " ") for h in _HEDGES) >= 2:
        cues.append("много оговорок («наверное», «не знаю», «как бы»)")
    hard = [a for a in _ABSOLUTES if " " + a + " " in low]
    if hard:
        cues.append("звучит «" + "», «".join(hard[:2]) + "»")
    seen: dict[str, tuple[str, int]] = {}
    for turn in history[-6:]:
        for w in set(speech_words(turn)):
            if len(w) >= 6 and w not in _CUE_SKIP:
                stem = w[:5]
                first, n = seen.get(stem, (w, 0))
                seen[stem] = (first, n + 1)
    again = [w for w, n in seen.values() if n >= 3][:3]
    if again:
        cues.append("не первый раз возвращается к: " + ", ".join(again))
    return "; ".join(cues)


# 15.11: an empty opener with nothing in it («Слушаю тебя.», «Я слышу тебя.», «Слушаю вас»)
# 05.12 (owner): short live words while the brain thinks - in turn, not the same twice in a row
FILLERS = openers.FILLERS


def _next_filler(session) -> str:
    n = getattr(session, "_filler_n", 0)
    session._filler_n = n + 1
    return FILLERS[n % len(FILLERS)] if FILLERS else "Секунду."


_EMPTY_OPENER = re.compile(r"^\s*(я\s+)?(тебя\s+|вас\s+)?(слушаю|слышу)(\s+(тебя|вас))?\s*[.!…]*\s*$", re.I)

class VoiceIdleTimeout(RuntimeError):
    pass


# 12.11 (owner): weather / time / rates are read from his words and asked at once; the answer waits for
# them at most this long (they usually come while he finishes the phrase)
PREFETCH_WAIT = float(os.getenv("TELEPAT_PREFETCH_WAIT", "2.0"))
OWNER_HOME = {"city": "Ижевск", "lat": 56.85, "lon": 53.2, "tz": "Europe/Samara", "country_code": "RU"}

_NUM_WORDS = set(("ноль один одна одно два две три четыре пять шесть семь восемь девять десять одиннадцать "
                  "двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать "
                  "двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто сто двести "
                  "триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот тысяча тысячи тысяч").split())


def _was_said(data: str, answer: str) -> bool:
    """13.11: did the answer carry the data's numbers? Pairs like «один градус», «пять двадцать»,
    «восемьдесят два» from the data; one of the first few in the answer is enough."""
    import re as _re
    norm = lambda t: _re.findall(r"[а-я]+", (t or "").lower().replace("ё", "е"))
    words, said = norm(data), " ".join(norm(answer))
    pairs = [words[i] + " " + words[i + 1] for i in range(len(words) - 1) if words[i] in _NUM_WORDS][:6]
    return not pairs or any(p in said for p in pairs)

def _sky_at_hand(query: str) -> bool:
    """13.11: a period inside today..+14 days is already in the sky note (prompt._sky_soon)."""
    import re as _re
    from datetime import date, datetime, timedelta
    from zoneinfo import ZoneInfo

    from telepat.astro import sky as _sky
    days = _re.findall(r"\d{4}-\d{2}-\d{2}", query or "")
    if len(days) != 2 or ":" in (query or ""):
        return False
    try:
        a, b = date.fromisoformat(days[0]), date.fromisoformat(days[1])
    except ValueError:
        return False
    today = datetime.now(ZoneInfo(_sky.DEFAULT_TZ)).date()
    return today <= a <= b <= today + timedelta(days=14)

class VoiceSession:
    """One browser voice connection.

    Current pipeline:
      browser PCM16 -> Deepgram -> Orchestrator -> TTS -> browser audio

    Avatar integration will replace only the final delivery stage:
      TTS -> Avatar GPU -> browser media
    """

    def __init__(
        self,
        websocket: WebSocket,
        *,
        user_id: str | None,
        session_id: str | None,
        language: str,
        audio_mode: str | None = None,
        browser_vad: bool = False,
        owner: bool = False,
        place: dict | None = None,
        entry_iso: str | None = None,
        entry_at: tuple[float, float] | None = None,
        talk_until: datetime | None = None,
        talk_minutes: int | None = None,
        talk_name: str = "",
        paid_chart=None,
        paid_seconds: int = 0,
        paid_code: str | None = None,
        as_visitor: bool = False,
    ) -> None:
        self.websocket = websocket
        self._as_visitor = bool(as_visitor)
        # 14.11 (owner): a paid consultation by booking - the talk lasts exactly the paid minutes;
        # a minute before the end the avatar gently warns, at the end he says goodbye (telepat/core/seans.py)
        self.talk_until = talk_until
        self.talk_minutes = talk_minutes
        self.talk_name = talk_name or ""      # 14.11 (owner): «если аватару приходит имя, он приветствует по имени»
        self._talk_timer: asyncio.Task | None = None
        self._paid_seconds = paid_seconds
        self._paid_code = paid_code
        self._paid_farewell: str | None = None
        self._paid_started: float | None = None
        self._paid_stopped: float | None = None
        self._itog = False            # 14.11: the next turn is the last-minute summary
        self._said_vy = False         # he speaks to the avatar on «вы» - the goodbye follows him
        # 13.11 (owner): the chart of the second he entered the site - read by Sonnet in the background,
        # kept by the avatar as quiet knowledge (telepat/astro/entry_notes.py)
        self.entry_iso = entry_iso
        self.entry_at = entry_at
        self._entry = paid_chart
        # 12.11 (owner): where the visitor is (the site's wheel: city, coordinates, time zone) - for the
        # avatar's sense of the world: his local time, the weather there, «здесь» for the tools
        self.place = place or None
        self._weather_here = ""
        self._weather_task: asyncio.Task | None = None
        self._prefetch_tasks: dict[tuple[str, str], tuple[float, asyncio.Task]] = {}
        self._now_items: list[dict] = []    # 13.11: the data given at once - to see that it was said
        self._sky_asked: set[str] = set()   # 13.11: the sky already counted in this talk
        self._sky_follow: tuple[int, str] = (0, "")   # 13.11: the day's sky stays at hand for follow-ups
        # "pcm": live avatar (Anam) mode - Ermil as raw PCM 24 kHz, phrase by phrase, plain speech
        self.audio_mode = "pcm" if (audio_mode or "").lower() in {"pcm", "anam", "avatar"} else "mp3"
        self.user_id = user_id
        self.session_id = session_id
        self.language = language or "ru"
        self.idle_timeout_seconds = float(
            os.getenv("TELEPAT_VOICE_IDLE_TIMEOUT_SECONDS", "120")
        )
        self.max_session_seconds = float(
            os.getenv("TELEPAT_VOICE_MAX_SESSION_SECONDS", "1800")
        )
        # 15.11: a booked talk is never cut by the general limit - its own clock ends it (30 min + room for the greeting)
        if talk_minutes:
            self.max_session_seconds = max(self.max_session_seconds, talk_minutes * 60 + 600)
        self.max_frame_bytes = int(
            os.getenv("TELEPAT_VOICE_MAX_FRAME_BYTES", "65536")
        )
        self.max_control_chars = int(
            os.getenv("TELEPAT_VOICE_MAX_CONTROL_CHARS", "4096")
        )
        self.max_audio_realtime_factor = float(
            os.getenv("TELEPAT_VOICE_MAX_REALTIME_FACTOR", "2.0")
        )
        self.audio_burst_seconds = float(
            os.getenv("TELEPAT_VOICE_AUDIO_BURST_SECONDS", "3.0")
        )
        self.avatar_render_timeout_seconds = float(
            os.getenv("TELEPAT_AVATAR_RENDER_TIMEOUT_SECONDS", "90")
        )

        self._audio_bytes_received = 0
        self._audio_started_at: float | None = None
        self._transcripts: asyncio.Queue[
            tuple[str, str, int]
        ] = asyncio.Queue(maxsize=20)
        self._processor_task: asyncio.Task | None = None
        self._response_task: asyncio.Task | None = None
        self._audio_playback_active = False
        self._playback_turn_id: int | None = None
        self._turn_counter = 0
        self._resume_task: asyncio.Task | None = None     # 05.12: goes on after 5 s of quiet
        self._force_brain: str | None = None              # 05.12: the watchdog's restart
        self._idle_task: asyncio.Task | None = None        # 05.12: «ты здесь? продолжим?»
        self._watchdog: asyncio.Task | None = None
        self._active_turn_id: int | None = None
        self._connection_id = uuid4().hex
        self._closed = False
        # Turn-taking like the site voice assistant (live avatar mode):
        # the browser speech detector decides interruptions and "he finished";
        # an unfinished thought waits a moment; speech during an answer is glued
        # to the question instead of being answered as a scrap.
        self.browser_vad = bool(browser_vad)
        self.owner = bool(owner) and self.audio_mode == "pcm"   # 09.11: the owner's admin page (tests, Влад)

        self.thought_grace_seconds = float(os.getenv("TELEPAT_VOICE_THOUGHT_GRACE_SECONDS", "1.4"))
        if self.audio_mode == "pcm":   # 07.11 (owner): the live avatar waits 0.8 s for an unfinished thought
            self.thought_grace_seconds = float(os.getenv("TELEPAT_AVATAR_THOUGHT_GRACE_SECONDS", "0.8"))
        self.broken_thought_seconds = float(os.getenv("TELEPAT_AVATAR_BROKEN_THOUGHT_SECONDS", "1.6"))
        # what the live avatar has said aloud in the current answer: (start, end, phrase) on his voice clock
        self._spoken_turn: dict | None = None
        self._pending_interrupt: dict | None = None
        self.glue_after_answer_seconds = float(os.getenv("TELEPAT_VOICE_GLUE_AFTER_ANSWER_SECONDS", "3.5"))
        # 15.11 (owner): «зачем эти ограничения? спросил — он должен описать полную ситуацию по смыслу» - a plain
        # answer was cut after 200 characters (two sentences) and the voice went silent mid-thought. The length is
        # the prompt's business now; this is only a safety net against a runaway monologue.
        self.max_spoken_chars = int(os.getenv("TELEPAT_VOICE_MAX_SPOKEN_CHARS", "3000"))
        self.short_spoken_chars = int(os.getenv("TELEPAT_VOICE_SHORT_SPOKEN_CHARS", "380"))   # 05.12 (owner): short, live
        self._last_question = ""
        self._answer_ended_at = 0.0
        self._playback_until = 0.0     # when his voice really stops (audio is played in real time)
        self._interrupted = False      # he spoke over the answer: his next words continue the question
        self._last_interim_at = 0.0    # recognizer still hears words
        self._last_words_at = 0.0      # 12.11: when the recognizer last gave real words (not just «voice»)
        self._http = None
        self._heard_at: dict[int, float] = {}
        self._last_heard_at = 0.0       # 12.11: when the last piece of the phrase being answered was heard
        self._found: list[dict] = []    # 12.11: found on the internet / counted in the sky, waiting to be told
        self._known: list[dict] = []    # 12.11: what was found and told in this talk - kept for the next turns
        self._lookup_task: asyncio.Task | None = None
        self._looked_up: set[str] = set()
        # 09.11 (owner): the pause is decided by meaning - two judges (voice and words), time is a safety net
        self.turn_judges = self.audio_mode == "pcm" and os.getenv("TELEPAT_TURN_JUDGES", "1") != "0"
        self.think_phrase = os.getenv("TELEPAT_AVATAR_THINK_PHRASE", "Я рядом. Продолжай, когда захочешь.")
        self._mic = bytearray()        # the last seconds of his voice (16 kHz, 16 bit) for the voice judge
        self._mic_total = 0            # bytes of his voice received so far
        self._turn_mic_from: int | None = None   # where the current thought began in his voice
        self._turn_low = 1.0           # 30.11: the least sure piece of this thought (Whisper hears it again below 0.88)
        self._speech_start_at = 0.0
        self._voice_end_at = 0.0       # when he really fell silent (by the browser detector)
        self._last_said = ""           # what the avatar said last (the meaning judge reads it)
        # 24.11 (owner: «полноценный психолог»): the talk for the background psychologist and the voice cues
        self._dialog: list[tuple[str, str]] = []
        self._his_texts: list[str] = []
        self._thought_from = 0.0       # when this thought of his began (his first speech of it)
        self._voice_cues = ""
        self._psy_notes = ""
        self._trouble_shown = False                  # 05.12: «Неполадки со звуком» - only after a minute without voice
        self._cost = None                      # 05.12 (owner): the talk's cost on his board (talk_cost.TalkCost)
        if owner:
            from telepat.observability.talk_cost import TalkCost
            self._cost = TalkCost(session_id or "")
        self._psy_task: asyncio.Task | None = None
        self._holding = False          # 24.11: the chart's first sections are not written yet - his words wait
        self._day_waiting = False      # 29.11: he asked about his day before the chart was read - told when ready
        self._day_watch = None
        self._cancel_why = ""          # 29.11: why the last answer was cancelled (shown on the board)
        self._opening_task: asyncio.Task | None = None
        self._decided_at = 0.0         # when the pause was judged over and the answer started
        self._opened = False           # the opening phrase was said
        self._warm_task: asyncio.Task | None = None
        self._segment_at = 0.0         # when the recognizer last gave a piece
        # 09.11 (owner): GPT for simple turns, Sonnet when the talk goes deep (brain_route.py)
        self._brain = BrainRouter()
        self._prev_user_text = ""
        self.interrupt_memory_seconds = float(os.getenv("TELEPAT_AVATAR_INTERRUPT_MEMORY_SECONDS", "60"))
        self.talk_trace = self.audio_mode == "pcm" and os.getenv("TELEPAT_TALK_TRACE", "1") != "0"

        self.stt = DeepgramStreamingSTT(
            language=self.language,
            on_transcript=self._on_transcript,
            on_interim=self._on_interim,
            on_speech_start=self._on_speech_start,
            on_disconnect=self._on_stt_disconnect,
            on_dropped=self._on_dropped,
            on_segment=self._on_segment if self.audio_mode == "pcm" else None,
        )

    async def run(self) -> None:
        try:
            await self.websocket.accept()
        except RuntimeError as exc:
            # A browser may disconnect while the ASGI handshake is still
            # pending. Treat that as a normal client abort, not a server error.
            if "websocket.disconnect" in str(exc):
                return
            raise

        if not self.stt.configured:
            await self.websocket.send_json(
                {
                    "type": "error",
                    "stage": "stt",
                    "message": "Deepgram is not configured",
                }
            )
            await self.websocket.close(code=1011)
            return

        try:
            await self.stt.connect()
            from . import turn_judge as _tj
            if self.turn_judges and _tj.VOICE_JUDGE_ON and voice_judge._session is None and voice_judge.available:
                # load the voice judge while he says hello (~0.4 s once per server)
                asyncio.get_running_loop().run_in_executor(voice_judge._pool, voice_judge.warm_up)
            self._processor_task = asyncio.create_task(
                self._process_transcripts()
            )
            await self.websocket.send_json(
                {
                    "type": "ready",
                    "sample_rate": 16000,
                    "encoding": "linear16",
                    "language": self.language,
                    "stt_language": self.stt.language,
                    "idle_timeout_seconds": self.idle_timeout_seconds,
                    "max_session_seconds": self.max_session_seconds,
                    "max_frame_bytes": self.max_frame_bytes,
                }
            )

            if self.max_session_seconds > 0:
                try:
                    await asyncio.wait_for(
                        self._browser_receive_loop(),
                        timeout=self.max_session_seconds,
                    )
                except asyncio.TimeoutError:
                    await self._end_by_policy("max_duration")
            else:
                await self._browser_receive_loop()

        except VoiceIdleTimeout:
            await self._end_by_policy("idle_timeout")
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.exception("Voice session failed")
            try:
                await self.websocket.send_json(
                    {
                        "type": "error",
                        "stage": "session",
                        "message": type(exc).__name__,
                        "turn_id": self._active_turn_id,
                    }
                )
            except Exception:
                pass
        finally:
            await self.close()

    def _speaking_now(self) -> bool:
        return (self._audio_playback_active or monotonic() < self._playback_until
                or bool(self._response_task and not self._response_task.done()))

    async def _wait_quiet(self, at_most: float) -> None:
        until = monotonic() + at_most
        while self._speaking_now() and monotonic() < until and not self._closed:
            await asyncio.sleep(0.25)

    async def _watch_the_clock(self) -> None:
        """14.11 (owner): «к концу приёма за минуту аватар мягко предупреждает и прощается»."""
        try:
            left = (self.talk_until - datetime.now(timezone.utc)).total_seconds()
            if left > 75:
                await asyncio.sleep(left - 60)
                await self._wait_quiet(20.0)          # not over his own answer
                await self._send_quiet({"type": "zapis", "left": 60})
                await self._summary_turn()            # his own summary of this talk
            left = (self.talk_until - datetime.now(timezone.utc)).total_seconds()
            if left > 0:
                await asyncio.sleep(left)
            await self._wait_quiet(25.0)              # let him finish the sentence
            await self._send_quiet({"type": "zapis", "left": 0})
            goodbye = self._paid_farewell or BYE_PHRASE.format(tebe="вам" if self._said_vy else "тебе")
            await self._say_fixed(goodbye, self._turn_language())
            await asyncio.sleep(1.0)
            await self._wait_quiet(20.0)
            await self._send_quiet({"type": "end", "reason": "time"})
            await asyncio.sleep(1.0)
            await self.close()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.warning("Talk clock failed: %s", type(exc).__name__)

    async def _summary_turn(self) -> None:
        """14.11 (owner): «в конце за минуту подводить итог» - a turn of the avatar himself, by this talk."""
        if self._response_task and not self._response_task.done():
            return
        self._itog = True
        self._turn_counter += 1
        self._active_turn_id = self._turn_counter
        self._decided_at = monotonic()
        self._trace(f"answer #{self._turn_counter} (the last minute: summary)")
        self._response_task = asyncio.create_task(self._respond_streaming(
            "…", turn_language=self._turn_language(), turn_id=self._turn_counter,
            heard_at=monotonic(), proactive=True))
        await asyncio.gather(self._response_task, return_exceptions=True)
        self._itog = False

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if getattr(self, "_cost", None) is not None:     # 05.12: late dollars of cut-off calls still come in
            asyncio.get_running_loop().call_later(90, self._cost.close)
        if self._paid_started is not None:
            self._paid_stopped = monotonic()
        self._audio_playback_active = False
        if self._talk_timer is not None and self._talk_timer is not asyncio.current_task():
            self._talk_timer.cancel()

        current = asyncio.current_task()
        tasks = [
            task
            for task in (self._response_task, self._processor_task, self._opening_task, self._psy_task,
                         self._resume_task, self._watchdog, self._idle_task)
            if task is not None and task is not current
        ]

        for task in tasks:
            if not task.done():
                task.cancel()

        await self.stt.close()
        if self._http is not None:
            try:
                await self._http.aclose()
            except Exception:
                pass
            self._http = None

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        self._response_task = None
        self._processor_task = None

        try:
            await self.websocket.close()
        except Exception:
            pass

    async def _browser_receive_loop(self) -> None:
        while not self._closed:
            try:
                if self.idle_timeout_seconds > 0:
                    event = await asyncio.wait_for(
                        self.websocket.receive(),
                        timeout=self.idle_timeout_seconds,
                    )
                else:
                    event = await self.websocket.receive()
            except asyncio.TimeoutError as exc:
                raise VoiceIdleTimeout from exc

            kind = event.get("type")

            if kind == "websocket.disconnect":
                raise WebSocketDisconnect()

            audio = event.get("bytes")
            if audio:
                violation = self._audio_policy_violation(len(audio))
                if violation:
                    await self._end_by_policy(
                        violation,
                        code=(
                            1009
                            if violation == "frame_too_large"
                            else 1008
                        ),
                    )
                    return
                await self.stt.send_audio(audio)
                if self.turn_judges:
                    self._keep_mic(audio)
                continue

            text = event.get("text")
            if text:
                if len(text) > self.max_control_chars:
                    await self._end_by_policy(
                        "control_too_large",
                        code=1009,
                    )
                    return
                await self._handle_control(text)

    def _audio_policy_violation(
        self,
        frame_size: int,
        *,
        now: float | None = None,
    ) -> str | None:
        if frame_size > self.max_frame_bytes:
            return "frame_too_large"

        current = monotonic() if now is None else float(now)
        if self._audio_started_at is None:
            self._audio_started_at = current

        self._audio_bytes_received += max(0, int(frame_size))
        elapsed = max(0.0, current - self._audio_started_at)

        # PCM16 mono 16 kHz = 32,000 bytes of audio per second.
        allowed_bytes = 32000.0 * (
            max(0.0, self.audio_burst_seconds)
            + elapsed * max(0.0, self.max_audio_realtime_factor)
        )

        if self._audio_bytes_received > allowed_bytes:
            return "audio_rate_limit"
        return None

    async def _end_by_policy(
        self,
        reason: str,
        *,
        code: int = 1000,
    ) -> None:
        if self._closed:
            return

        try:
            await self.websocket.send_json(
                {
                    "type": "session_end",
                    "reason": reason,
                }
            )
        except Exception:
            pass

        try:
            await self.websocket.close(
                code=code,
                reason=reason,
            )
        except Exception:
            pass

    async def _handle_control(self, text: str) -> None:
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            return

        kind = message.get("type")
        if kind in {"finalize", "speech_end"}:
            if kind == "speech_end":
                # the browser says «silence» after ~0.48 s of it (redemption) - he stopped that long ago
                self._voice_end_at = monotonic() - BROWSER_REDEMPTION_SECONDS
            await self.stt.finalize()
        elif kind == "speech_cancel":
            # 12.11: the page's detector heard a cough or a click, not a voice - he is not speaking
            self._speech_start_at = 0.0
        elif kind in {"barge_in", "stop"}:
            # 06.12 (owner's log 20:45: «хочется» over the answer, then «Хочется, чтобы правильно двигаться» was never
            # answered - 13 s of silence): the page's «he speaks over it» came after the server had already begun the
            # answer to his NEW words and cancelled that one. A signal about the old answer never touches a new one
            # that is still being thought (no voice of it yet): only the old voice stops.
            if kind == "barge_in" and self._new_answer_thinking():
                self._trace("barge_in about the old answer - the new one is kept")
                self._audio_playback_active = False
                self._playback_turn_id = None
                self._playback_until = 0.0
                await self._send_quiet({"type": "tool", "text": "Старый ответ остановлен; ответ на твои новые слова "
                                                                "не трогаю"})
            else:
                await self._interrupt("сайт сообщил, что ты заговорил поверх него")
        elif kind == "speech_start":
            # the browser detector hears him again (faster than the recognizer's words)
            self._last_interim_at = monotonic()
            self._speech_start_at = monotonic()
            if not self._thought_from:
                self._thought_from = self._speech_start_at
            if self._turn_mic_from is None:            # a new thought: its voice starts here (and 0.5 s before)
                self._turn_mic_from = max(0, self._mic_total - PCM_IN_BYTES_PER_SECOND // 2)
                self._turn_low = 1.0
        elif kind == "open" and self.audio_mode == "pcm" and not self._opened:
            # 09.11 (owner): he appeared - he greets first, a ready phrase (on the admin page: by name)
            self._opened = True
            await self._send_quiet({"type": "server", "boot": BOOT_ID})
            if self._paid_code:
                try:
                    variant = await seans.phrase_variant(self._paid_code)
                except seans.SeansError as exc:
                    await self._send_quiet({"type": "error", "stage": "pass", "message": exc.reason})
                    await self.close()
                    return
                # 06.12 (owner): «аватар выходит — одно из этих трёх приветствий», for the paying visitor too;
                # the farewell stays the paired one
                text = openers.pick(owner=False, user_id=self.user_id)
                self._paid_farewell = openers.PAID_PHRASES[variant][1]
            else:
                text = openers.pick(owner=self.persona_owner, user_id=self.user_id,
                                    minutes=self.talk_minutes if self.talk_until is not None else None,
                                    name=self.talk_name)
            # 05.12 (owner): the line dropped and the page connected again by itself - the same talk goes on: no
            # greeting, one short phrase, and the chart of this talk is kept whatever its age
            resumed = bool(message.get("resume"))
            pending = ""
            if resumed:
                text = RESUME_BACK_PHRASE if self.language.lower().startswith("ru") else RESUME_BACK_PHRASE_EN
                self._trace("resumed after a dropped line")
                # 05.12 (owner's test 20:48: «Ты разве не понял, что я сказал?»): the page gives the talk back - the
                # last exchanges (if this process lost them) and his words the line took away; they are answered
                restored = self._restore_talk(message.get("talk"))
                pending = str(message.get("pending") or "").strip()[:600]
                if pending and self.language.lower().startswith("ru"):
                    text = RESUME_PENDING_PHRASE
                await self._send_quiet({"type": "tool", "text": "Связь вернулась: "
                                        + (f"разговор восстановлен со страницы ({restored} реплик)" if restored
                                           else "разговор сервер помнит сам")
                                        + (f"; твои слова, пропавшие при обрыве, — отвечаю: «{pending}»" if pending
                                           else "")})
            try:
                orchestrator.note_opener(session_id=self.session_id, user_id=self.user_id,
                                         language=self.language, text=text)
            except Exception:
                logger.warning("Could not note the opener")
            self._last_said = text
            self._trace("opener", text)
            # 30.11 (owner): «карту только при нажатии оракула» - the chart is the one counted the second he pressed
            # the avatar (the page asked for it then); a press that left no chart - it is counted now. Nothing is
            # taken from an earlier talk, even of the same day.
            test = None
            if self.owner:
                from telepat.astro import entry_notes as _en
                test = await _en.owner_test_chart()
                if test is not None and not resumed and (datetime.now(timezone.utc) - test.moment).total_seconds() > 15 * 60:
                    test = None                          # an earlier press: this talk gets its own chart
                if test is None and _en.enabled():
                    test = await _en.owner_test_start({k: OWNER_HOME[k] for k in ("city", "lat", "lon", "tz")})
            self._start_entry_chart(paid=self.talk_until is not None, preset=test)
            # 05.12: after the chart - the weather of the city the chart was confirmed for
            if self._here() and not self._weather_task:        # 12.11: the weather where he is, in advance
                from telepat.llm import world

                async def know_weather() -> None:
                    self._weather_here = await world.here_now(self._here())
                self._weather_task = asyncio.create_task(know_weather())
            # 24.11: the wait for the chart runs aside - the browser's messages (his microphone) keep flowing
            self._opening_task = asyncio.create_task(self._open_after_chart(text))
            if pending:
                asyncio.create_task(self._answer_after_opening(pending))
            if getattr(self, "_cost", None) is not None and not message.get("resume"):   # 05.12: the talk minutes start
                self._cost.started = monotonic()
                asyncio.create_task(self._cost.begin())
            idle = getattr(self, "_idle_task", None)
            if idle is None or idle.done():
                self._idle_task = asyncio.create_task(self._ask_when_quiet())
        elif kind == "silence_rescue":
            await self._silence_rescue(bool(message.get("measured")))
        elif kind == "ping":
            await self.websocket.send_json({"type": "pong"})
        elif kind == "playback_end":
            turn_id = message.get("turn_id")
            if (
                turn_id is None
                or self._playback_turn_id is None
                or int(turn_id) == self._playback_turn_id
            ):
                self._audio_playback_active = False
                self._playback_turn_id = None
                self._answer_ended_at = monotonic()

    def _keep_mic(self, audio: bytes) -> None:
        self._mic += audio
        self._mic_total += len(audio)
        extra = len(self._mic) - MIC_KEEP_SECONDS * PCM_IN_BYTES_PER_SECOND
        if extra > 0:
            del self._mic[:extra]

    def _turn_audio(self) -> bytes:
        """His voice of the current thought (at most the last 8 s) - what the voice judge hears."""
        start_total = self._mic_total - len(self._mic)
        frm = self._turn_mic_from if self._turn_mic_from is not None else start_total
        frm = max(frm, start_total, self._mic_total - 8 * PCM_IN_BYTES_PER_SECOND)
        data = bytes(self._mic[frm - start_total:])
        return data[: len(data) // 2 * 2]

    def _thought_audio(self) -> bytes:
        """30.11: his whole voice of this thought (from its start), or b"" if its start is no longer kept."""
        if self._turn_mic_from is None:
            return b""
        start_total = self._mic_total - len(self._mic)
        if self._turn_mic_from < start_total:
            return b""
        data = bytes(self._mic[self._turn_mic_from - start_total:])
        return data[: len(data) // 2 * 2]

    async def _hear_again(self, transcript: str, language: str | None, voice: bytes, low: float) -> str:
        """30.11 (owner, phone test): an unsurely heard thought is heard once more by Whisper (like the bot)."""
        from telepat.voice import whisper_check
        if low >= whisper_check.UNSURE or not voice or not whisper_check.enabled():
            return transcript
        began = monotonic() - len(voice) / PCM_IN_BYTES_PER_SECOND + 0.5   # the voice is kept from 0.5 s before he began
        if (self._audio_playback_active and self._playback_until > began) or self._answer_ended_at > began:
            self._trace(f"whisper recheck skipped ({low:.2f})", "he spoke while the avatar's voice was in the air")
            return transcript
        t0 = monotonic()
        again = await whisper_check.recheck(voice, language or self.language or "ru", hint=self._last_said[-300:])
        took = monotonic() - t0
        if not whisper_check.believable(again, transcript):
            self._trace(f"whisper recheck ({low:.2f}, {took:.1f}s): nothing better", again)
            return transcript
        if again.strip(" .,!?…").lower() == transcript.strip(" .,!?…").lower():
            return transcript
        self._trace(f"whisper recheck ({low:.2f}, {took:.1f}s)", f"{transcript} -> {again}")
        if self.owner:
            await self._send_quiet({"type": "tool", "text": (
                f"Переслушал целиком (кусок был неуверенный, {low:.2f}; {took:.1f} сек): «{again}»").replace(".", ",", 1)})
        return again

    async def _wait_by_meaning(self, transcript: str, turn_language: str | None, turn_id: int,
                               heard_at: float) -> tuple[str, str | None, int] | None:
        """09.11 (owner): wait until he finished his thought. The order (see turn_judge.py):
        his word «подожди / дай подумать» (up to 20 s) -> an obvious break (up to 3 s) ->
        two judges by one table (0.5 / 1.5 / 3 s). New speech glues and starts over.
        None = nothing to answer (he asked to wait and said nothing more)."""
        waited_from = monotonic()
        latest = heard_at
        prompted = False
        shown = None
        verdict = None
        judged = None
        while True:
            # 12.11 (owner's test, server log): while he spoke on, his new pieces only waited in the queue
            # and after he finished they were judged one by one (3 s) - now every piece that came is
            # glued into the phrase at once, and the judge sees only the whole phrase
            while True:
                try:
                    more, turn_language, turn_id = self._transcripts.get_nowait()
                except asyncio.QueueEmpty:
                    break
                latest = self._heard_at.pop(turn_id, monotonic())
                transcript = glue_text(transcript, more)
                waited_from = monotonic()          # the 10 s limit counts from his latest words
            # 12.11 (owner's test): while he still spoke the same phrase was sent to the judge again every
            # 0.3 s (5 times in 8 s) - the judge got slow, «судья не успел» twice, the answer came in 4 s.
            # One phrase = one question to the judge; only new words (a glued piece) ask again.
            if verdict is None or transcript != judged:
                verdict = await judge_turn(transcript, self._turn_audio(), before=self._last_said)
                judged = transcript
            # 09.11 (owner's test): the same pause line 4-7 times in a row - show it once per change
            key = (verdict.mode, verdict.wait, transcript)
            if key != shown:
                shown = key
                await self._send_quiet({"type": "turn_wait", "text": transcript, "turn_id": turn_id,
                                        **verdict.board()})
                self._trace(f"pause {verdict.mode} {verdict.wait}s voice={verdict.voice} "
                            f"meaning={verdict.meaning}", transcript)
            stop_at = self._voice_end_at if self._voice_end_at >= self._speech_start_at and self._voice_end_at else latest
            remaining = verdict.wait - (monotonic() - stop_at)
            try:
                if remaining <= 0:
                    raise asyncio.TimeoutError
                more, turn_language, turn_id = await asyncio.wait_for(self._transcripts.get(), timeout=remaining)
            except asyncio.TimeoutError:
                if not self._transcripts.empty():      # new words just came: glue them, decide again
                    continue
                # he still speaks = NEW speech after this piece was heard (the browser detector or new
                # words); the recognizer's own early words of this same piece do not count (they added
                # ~0.7 s to every answer in the 9.11 live check)
                still = self._last_interim_at > latest and monotonic() - self._last_interim_at < 1.2
                cap = 10.0 if verdict.mode != "think" else verdict.wait + 10.0
                if still and monotonic() - waited_from < cap:
                    await asyncio.sleep(0.3)           # he is still speaking: listen on, then decide again
                    continue
                if verdict.mode == "think" and not prompted:
                    # he asked for time and said nothing for 20 s: one soft phrase, then wait on
                    prompted = True
                    await self._say_fixed(self.think_phrase, turn_language)
                    try:
                        more, turn_language, turn_id = await self._transcripts.get()
                    except asyncio.CancelledError:
                        raise
                else:
                    self._last_heard_at = latest
                    return transcript, turn_language, turn_id
            latest = self._heard_at.pop(turn_id, monotonic())
            transcript = glue_text(transcript, more)
            waited_from = monotonic()

    def _depth_context(self) -> dict:
        topic = ""
        try:
            from telepat.core.session_service import session_store
            state = session_store.get(self.session_id) if self.session_id else None
            topic = str((state.metadata or {}).get("talk_summary") or "") if state else ""
        except Exception:
            topic = ""
        return {"before": self._last_said, "earlier": self._prev_user_text, "topic": topic}

    def _start_lookup(self, query: str) -> None:
        """12.11 (owner): look it up on the internet in the background - the talk goes on meanwhile."""
        if self._lookup_task and not self._lookup_task.done():
            return                                   # one look-up at a time
        key = " ".join(sorted(set(re.findall(r"[a-zа-яё0-9]+", query.lower()))))
        if key in self._looked_up:
            self._trace("web look-up again - skipped", query)
            return                                   # 12.11: the same thing is not looked up twice in a talk
        self._looked_up.add(key)
        asked = self.persona_owner                   # with Влад: he asked for it (tests); visitors: its own need
        self._trace("web look-up", query)

        async def job() -> None:
            await self._send_quiet({"type": "web", "state": "search", "query": query})
            text = await web_lookup.look_up(query, session_id=self.session_id)
            self._trace("web found" if text else "web nothing", (text or "")[:200])
            await self._send_quiet({"type": "web", "state": "found" if text else "none", "query": query})
            if not text and not asked:
                return                               # with visitors: nothing found - nothing is said
            self._found.append({"kind": "web", "query": query, "text": text or "", "asked": asked})
            await self._tell_found_when_quiet()

        self._lookup_task = asyncio.create_task(job())

    def _start_sky(self, query: str) -> None:
        """12.11 (owner): our own sky calculation (Swiss Ephemeris, as Kerykeion / Astro-Fractal) - any
        moment or period; a fraction of a second, no internet."""
        from telepat.astro import sky
        # 13.11 (owner): «то, что у него перед глазами, не пересчитывал» - the sky now and the next two weeks
        # are already in his rules; the same sky is not counted twice in a talk
        if query.strip() in self._sky_asked:
            self._trace("sky already at hand - not counted", query)
            return
        self._sky_asked.add(query.strip())
        self._trace("sky", query)

        async def job() -> None:
            await self._send_quiet({"type": "sky", "state": "count", "query": query})
            try:
                from telepat.llm import world as _w          # 13.11: the same ready words as the server's blocks
                text = await _w.answer("sky", query, self._here())
            except Exception as exc:
                logger.warning("Sky calculation failed: %s", type(exc).__name__)
                text = None
            await self._send_quiet({"type": "sky", "state": "done" if text else "none", "query": query})
            if not text:
                return
            self._found.append({"kind": "sky", "query": query, "text": text, "asked": self.persona_owner})
            self._sky_follow = (3, query)        # 13.11: the follow-up questions go on with this sky
            await self._tell_found_when_quiet()

        asyncio.create_task(job())

    def _start_world(self, kind: str, query: str) -> None:
        """12.11 (owner): exact weather / time / rates (world.py) - a moment, free, the talk goes on."""
        from telepat.llm import world
        doing, _ = world.LABELS.get(kind, ("Смотрю", ""))
        self._trace("world " + kind, query)

        async def job() -> None:
            await self._send_quiet({"type": "tool", "text": doing + ": «" + (query or "здесь") + "»"})
            text = await world.answer(kind, query, self._here())
            await self._send_quiet({"type": "tool", "text": ("Готово — расскажет к месту" if text else
                                                             "Не получилось — скажет честно")})
            if not text and not self.persona_owner:
                return
            self._found.append({"kind": kind, "query": query, "text": text or "", "asked": self.persona_owner})
            await self._tell_found_when_quiet()

        asyncio.create_task(job())

    def _start_watchdog(self, transcript: str, turn_language: str | None, turn_id: int, glued: bool,
                        cut: dict | None, attempt: int = 1) -> None:
        if self._watchdog is not None and not self._watchdog.done():
            self._watchdog.cancel()
        self._watchdog = asyncio.create_task(self._watch_answer(transcript, turn_language, turn_id, glued, cut, attempt))

    async def _watch_answer(self, transcript: str, turn_language: str | None, turn_id: int, glued: bool,
                            cut: dict | None, attempt: int) -> None:
        """05.12 (owner): «он никогда не должен молчать, и я не должен ждать». He finished, and not one phrase of the
        answer is there WATCH seconds later (he is not speaking now) - whatever the reason (the queue, the brain, the
        network), the answer is started again with another brain; the second time the avatar says it is here and the
        answer comes. Not when the answer's text is there and waits for its voice - that is the voice rules' case."""
        wait = float(os.getenv("TELEPAT_ANSWER_WATCH_SECONDS", "7"))
        started = monotonic()
        while not self._closed:
            await asyncio.sleep(0.25)
            if self._active_turn_id != turn_id:
                return                                    # a new turn of his - not ours to watch any more
            task = self._response_task
            if task is None or task.done():
                return
            turn = self._spoken_turn
            # 05.12: the short live word while the brain thinks («Так, секунду.») is not the answer - still watched
            if turn is not None and turn.get("turn_id") == turn_id and (
                    turn.get("planned") or (turn.get("t0") is not None and not turn.get("filler"))):
                return                                    # the answer is there - the voice rules take it from here
            if self._he_speaks_now(monotonic()) or not self._transcripts.empty():
                started = monotonic()                     # he speaks: his words decide, the wait starts again
                continue
            if monotonic() - started < wait:
                continue
            nxt = {"qwen": "sonnet", "gpt": "sonnet", "sonnet": "qwen"}.get(self._brain.last_brain, "sonnet")
            self._trace(f"watchdog #{turn_id}: no phrase in {wait:.0f}s (try {attempt})", transcript)
            self._cancel_why = f"сторож: {wait:.0f} с ни одной фразы"
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self._active_turn_id != turn_id or self._closed:
                return
            self._turn_counter += 1
            new_id = self._active_turn_id = self._turn_counter
            self._decided_at = monotonic()
            if attempt == 1:
                await self._send_quiet({"type": "tool", "text": f"Сторож: ответа нет {wait:.0f} с — перезапускаю "
                                                                f"через {_BRAIN_NAME.get(nxt, nxt)}"})
                self._force_brain = nxt
                self._response_task = asyncio.create_task(self._respond_streaming(
                    transcript, turn_language=turn_language, turn_id=new_id, heard_at=monotonic(), glued=glued,
                    interrupted=cut))
                self._start_watchdog(transcript, turn_language, new_id, glued, cut, attempt=2)
            else:
                # the second restart is silent too: the avatar says it is here, and tries once more
                await self._send_quiet({"type": "tool", "text": f"Сторож: и со второго раза ответа нет — аватар "
                                                                "говорит, что отвечает, и пробует ещё раз"})
                self._response_task = asyncio.create_task(self._respond_streaming(
                    "", turn_language=turn_language, turn_id=new_id, heard_at=monotonic(),
                    fixed=WATCH_PHRASE if turn_language.lower().startswith("ru") else WATCH_PHRASE_EN))
                await asyncio.gather(self._response_task, return_exceptions=True)
                if self._active_turn_id == new_id and not self._closed:
                    self._turn_counter += 1
                    last_id = self._active_turn_id = self._turn_counter
                    self._response_task = asyncio.create_task(self._respond_streaming(
                        transcript, turn_language=turn_language, turn_id=last_id, heard_at=monotonic(), glued=glued,
                        interrupted=cut))
            return

    async def _ask_when_quiet(self) -> None:
        """05.12 (owner): «если я молчу 30 секунд, он сам должен спросить: продолжим? Через 60 — ещё». After the avatar
        has finished and both are silent IDLE_FIRST s - «Ты здесь? Продолжим?»; still silent IDLE_SECOND s more - once
        more, then he waits quietly. His voice starts it all again. Never while an answer, a cut answer's rest or his
        words are on the way."""
        first = float(os.getenv("TELEPAT_IDLE_FIRST_SECONDS", "30"))
        second = float(os.getenv("TELEPAT_IDLE_SECOND_SECONDS", "60"))
        asked, asked_at = 0, 0.0
        while not self._closed:
            await asyncio.sleep(0.5)
            if self._playback_until <= 0:
                continue                                  # he has not spoken yet (the greeting is still coming)
            now = monotonic()
            busy = ((self._response_task is not None and not self._response_task.done())
                    or self._pending_interrupt is not None or self._he_speaks_now(now)
                    or not self._transcripts.empty() or now < self._playback_until)
            last = max(self._playback_until, self._last_interim_at, self._voice_end_at, self._speech_start_at)
            if busy or (asked and last > asked_at):
                if not busy and asked and last > asked_at:
                    asked = 0                             # he spoke again - the counting starts anew
                continue
            quiet = now - max(last, asked_at)
            ru = self._turn_language().lower().startswith("ru")
            if asked == 0 and quiet >= first:
                phrase, why = (IDLE_FIRST_PHRASE if ru else IDLE_FIRST_PHRASE_EN), f"тишина {first:.0f} с"
            elif asked == 1 and quiet >= second:
                phrase, why = (IDLE_SECOND_PHRASE if ru else IDLE_SECOND_PHRASE_EN), f"ещё {second:.0f} с тишины"
            else:
                continue
            asked += 1
            self._turn_counter += 1
            self._active_turn_id = self._turn_counter
            self._trace(f"answer #{self._turn_counter} ({why}: asks)", phrase)
            await self._send_quiet({"type": "tool", "text": f"Ты молчишь ({why}) — спрашивает сам"})
            self._response_task = asyncio.create_task(self._respond_streaming(
                "", turn_language=self._turn_language(), turn_id=self._turn_counter, heard_at=now, fixed=phrase))
            await asyncio.gather(self._response_task, return_exceptions=True)
            asked_at = max(monotonic(), self._playback_until)

    async def _resume_when_quiet(self, cut: dict) -> None:
        """05.12 (owner): the avatar was stopped (a stop word, a stray word, a noise) and then both are silent
        RESUME_AFTER_QUIET seconds - it goes on by itself from where it stopped. His new words first: they answer."""
        quiet = float(os.getenv("TELEPAT_RESUME_AFTER_QUIET", "5"))
        while not self._closed:
            await asyncio.sleep(0.25)
            if self._pending_interrupt is not cut:
                return                               # a new turn took it (his words, or a nod: he goes on)
            now = monotonic()
            if now - cut.get("at", now) > self.interrupt_memory_seconds:
                return
            last = max(cut.get("at", 0.0), self._last_interim_at, self._voice_end_at, self._speech_start_at)
            busy = ((self._response_task is not None and not self._response_task.done())
                    or self._he_speaks_now(now) or not self._transcripts.empty())
            if busy or now - last < quiet:
                continue
            self._pending_interrupt = None
            self._turn_counter += 1
            self._active_turn_id = self._turn_counter
            self._decided_at = now
            self._trace(f"answer #{self._turn_counter} (quiet {quiet:.0f}s after the stop: goes on)", cut["unsaid"])
            await self._send_quiet({"type": "tool", "text": f"Тишина {quiet:.0f} сек после остановки — "
                                                            "договаривает с того места"})
            # 05.12 (owner): «через 5 секунд он говорит слово "продолжаю" и продолжает с того момента, где был обрыв
            # по смыслу» - the rest starts at the beginning of the sentence that was cut (_unsaid_part)
            self._response_task = asyncio.create_task(self._respond_streaming(
                "", turn_language=self._turn_language(), turn_id=self._turn_counter, heard_at=now,
                fixed=(RESUME_WORD if self._turn_language().lower().startswith("ru") else RESUME_WORD_EN) + " "
                + cut["unsaid"]))
            return

    async def _tell_found_when_quiet(self) -> None:
        """When both are silent, the avatar goes on by itself with what was found; if a new turn starts
        first, the facts go into that answer instead (it takes self._found)."""
        if getattr(self, "_telling", False):
            return                                   # one watcher tells everything found
        self._telling = True
        try:
            await self._tell_found_when_quiet_inner()
        finally:
            self._telling = False

    async def _tell_found_when_quiet_inner(self) -> None:
        until = monotonic() + 40.0
        while monotonic() < until:
            if not self._found or self._closed:
                return                               # already told inside an answer
            busy = ((self._response_task is not None and not self._response_task.done())
                    or monotonic() < self._playback_until + 1.2
                    or monotonic() - self._last_interim_at < 1.5
                    or self._he_speaks_now(monotonic())
                    or not self._transcripts.empty())
            if not busy:
                break
            await asyncio.sleep(0.3)
        else:
            return                                   # the talk went on: kept for the next answer
        self._turn_counter += 1
        self._active_turn_id = self._turn_counter
        self._decided_at = monotonic()
        self._trace(f"answer #{self._turn_counter} (found facts, by himself)")
        self._response_task = asyncio.create_task(self._respond_streaming(
            "…", turn_language=self._turn_language(), turn_id=self._turn_counter,
            heard_at=monotonic(), proactive=True))

    def _chart_not_ready_text(self) -> str:
        chart = self._entry
        from telepat.astro import entry_notes
        n = len(entry_notes._SECTIONS)
        done = getattr(chart, "done", 0) or 0
        if self.persona_owner:
            if chart is None or chart.state in ("new", "counting"):
                return "Карту ещё считаю. Как Сонет её прочитает — сам скажу и расскажу про твой день."
            return (f"Карта ещё читается: готово {done} из {n}. Как Сонет дочитает — сам скажу и расскажу "
                    "про твой день.")
        return "Я ещё собираю картину твоего дня — пару минут. Как будет готово, сам расскажу."

    async def _tell_day_when_ready(self) -> None:
        """29.11 (owner): «карта готова» comes from the avatar itself, and then the day by the method."""
        chart = self._entry
        while not self._closed and chart is not None and chart.state not in ("ready", "failed"):
            await asyncio.sleep(1.0)
        if self._closed or chart is None or not self._day_waiting:
            return
        until = monotonic() + 120.0
        while monotonic() < until and not self._closed:
            busy = ((self._response_task is not None and not self._response_task.done())
                    or monotonic() < self._playback_until + 1.2
                    or monotonic() - self._last_interim_at < 1.5
                    or self._he_speaks_now(monotonic())
                    or not self._transcripts.empty())
            if not busy:
                break
            await asyncio.sleep(0.3)
        else:
            return
        if not self._day_waiting or self._closed:
            return                                   # he asked again meanwhile and got the day already
        self._day_waiting = False
        if chart.state == "failed":
            await self._say_fixed("Карту прочитать не получилось. Давай поговорим без неё.", self._turn_language())
            return
        self._turn_counter += 1
        self._active_turn_id = self._turn_counter
        self._decided_at = monotonic()
        self._trace(f"answer #{self._turn_counter} (the chart is read - the day, by himself)")
        self._response_task = asyncio.create_task(self._respond_streaming(
            "…", turn_language=self._turn_language(), turn_id=self._turn_counter,
            heard_at=monotonic(), proactive=True, day_ready=True))

    async def _silence_rescue(self, measured: bool) -> None:
        """05.12 (owner's test 20:17: 17 s of silence after his question, «пришлось вытаскивать»): the page heard
        no voice from the face for 10 s after his words. Whatever is under way stops; a ready phrase asks him again."""
        if self._closed or not self._opened:
            return
        self._trace("silence rescue", "measured" if measured else "by voice start")
        await self._send_quiet({"type": "tool", "text": "Тишина 10 сек — аватар переспрашивает"
                                + ("" if measured else " (звук лица не измерить — по началу голоса)")})
        self._audio_playback_active = False
        self._playback_turn_id = None
        self._playback_until = 0.0
        self._answer_ended_at = monotonic()
        language = self._turn_language()
        # the answer he did not hear is not «said» for the brain: next time it does not say «как я уже говорил»
        question = (self._spoken_turn or {}).get("question") or ""
        if question.strip(" …"):
            try:
                orchestrator.note_interrupted(session_id=self.session_id, user_id=self.user_id, language=language,
                                              question=question, spoken="", cut_off=True)
            except Exception:
                logger.warning("Could not mark the unheard answer")
        await self._say_fixed(SILENCE_PHRASE if language.lower().startswith("ru") else SILENCE_PHRASE_EN, language)

    async def _say_fixed(self, text: str, language: str | None) -> None:
        """A ready phrase (no model): «Я рядом. Продолжай, когда захочешь.»"""
        if self._response_task and not self._response_task.done():
            self._response_task.cancel()
            await asyncio.gather(self._response_task, return_exceptions=True)
        self._turn_counter += 1
        self._active_turn_id = self._turn_counter
        self._response_task = asyncio.create_task(self._respond_streaming(
            "", turn_language=language, turn_id=self._turn_counter, heard_at=monotonic(), fixed=text))

    async def _hold_while_he_speaks(self, since: float, turn_id: int) -> None:
        """09.11 (live check): the answer is ready, but he started speaking again after the pause was
        judged over («Привет, Телепат.» ... «Скажи коротко…») - do not start the voice, listen on:
        his next words come as a new piece and the whole thought gets one answer."""
        held = False
        # 09.11 (owner's test): an 8 s limit ran out while he was still speaking and the avatar talked
        # over him - now it waits as long as he speaks (a minute at most)
        until = monotonic() + 60.0
        # 09.11 (owner's test): his new phrase was already recognized but still in the recognizer's
        # basket (not passed on yet) - the voice must wait for it too, not only for his voice
        while ((self._last_interim_at > since and monotonic() - self._last_interim_at < 1.2)
               or self._words_waiting(since) or self._he_speaks_now(since)) \
                and monotonic() < until and turn_id == self._active_turn_id:
            if not held:
                held = True
                self._trace(f"hold #{turn_id} (he speaks again)")
                await self._send_quiet({"type": "hold", "turn_id": turn_id})
            await asyncio.sleep(0.1)

    async def _send_quiet(self, message: dict) -> None:
        try:
            await self.websocket.send_json(message)
        except Exception:
            pass

    def _new_answer_thinking(self) -> bool:
        """An answer is being made for his latest words and none of its voice has been sent yet (the voice playing,
        if any, belongs to an older turn)."""
        if self._response_task is None or self._response_task.done():
            return False
        playing = self._playback_turn_id if self._audio_playback_active else None
        return playing is None or playing != self._active_turn_id

    async def _interrupt(self, why: str = "перебивание") -> None:
        """Stop the current answer (generation and voice) and tell the browser."""
        response_active = self._response_task is not None and not self._response_task.done()
        if response_active:
            self._cancel_why = why
            self._response_task.cancel()
        # 23.11: the voice may be all sent yet still heard (until _playback_until) - keep where it stops then too
        if self.audio_mode == "pcm" and (response_active or self._audio_playback_active
                                         or monotonic() < self._playback_until):
            self._remember_interruption()
        if response_active or self._audio_playback_active:
            interrupted = self._playback_turn_id if self._audio_playback_active else self._active_turn_id
            self._trace(f"interrupted #{interrupted}")
            self._audio_playback_active = False
            self._playback_turn_id = None
            self._answer_ended_at = monotonic()
            self._playback_until = 0.0
            self._interrupted = True
            try:
                await self.websocket.send_json({"type": "barge_in", "turn_id": interrupted})
            except Exception:
                pass

    async def _stop_voice_now(self) -> None:
        """23.11: a stop word over the avatar - stop the answer here and the face in the browser, always."""
        active = (self._response_task is not None and not self._response_task.done()) or self._audio_playback_active
        await self._interrupt()
        if not active:
            self._playback_until = 0.0
            try:
                await self.websocket.send_json({"type": "barge_in", "turn_id": self._active_turn_id})
            except Exception:
                pass

    def _restore_talk(self, talk) -> int:
        """05.12: after a dropped line the page brings the last exchanges back; they are put into the brain's history
        only if this process does not have them (a new server process). Plain text only, short."""
        if not isinstance(talk, list) or not self.session_id:
            return 0
        lines = [(str(x.get("who") or ""), str(x.get("text") or "").strip()[:400]) for x in talk[-8:]
                 if isinstance(x, dict)]
        lines = [(who, text) for who, text in lines if who in ("он", "ты") and text]
        if not lines:
            return 0
        from telepat.core.session_service import session_store
        session = session_store.get_or_create(session_id=self.session_id, user_id=self.user_id, language=self.language)
        if session.history:
            return 0
        for who, text in lines:
            session_store.append(session.session_id, "user" if who == "он" else "assistant", text)
            self._dialog.append((who, text))
        return len(lines)

    async def _answer_after_opening(self, pending: str) -> None:
        """05.12: his words lost in the dropped line - answered right after the short «связь вернулась» phrase."""
        try:
            if self._opening_task is not None:
                await asyncio.gather(self._opening_task, return_exceptions=True)
            task = self._response_task
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
            if not self._closed:
                await self._on_transcript(pending)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Could not answer the words lost in the dropped line")

    async def _open_after_chart(self, text: str) -> None:
        """The greeting once the chart's first sections are there; the paid clock starts with it."""
        try:
            await self._wait_for_chart_start()
            if self._closed:
                return
            if self.talk_until is not None and self._talk_timer is None and not self._paid_seconds:
                self._talk_timer = asyncio.create_task(self._watch_the_clock())
            await self._say_fixed(text, self._turn_language())
            # 09.11 (owner): while he hears the greeting, Sonnet reads (and caches) its description
            # 12.11: only when the owner's switch is on Sonnet
            from telepat.core import avatar_brain
            if await avatar_brain.get_brain() == "sonnet":
                from telepat.llm import openrouter
                self._warm_task = asyncio.create_task(self._warm_and_tell(openrouter))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Opening after the chart failed")

    async def _warm_and_tell(self, openrouter) -> None:
        """06.12 (owner): the warm-up on the board - which server holds the avatar description now."""
        t0 = monotonic()
        res = await openrouter.warm(owner=self.persona_owner, session_id=self.session_id)
        await self._send_quiet({"type": "tool", "text": (
            f"Прогрев Хайку: готово за {monotonic() - t0:.1f} с ({openrouter.server_ru(res.get('server'))})" if res.get("ok")
            else f"Прогрев Хайку не удался ({res.get('status') or res.get('error') or 'нет ключа'})")})

    async def _wait_for_chart_start(self) -> None:
        """24.11 (owner): «аватар включается, когда пришли первые разделы карты; 10 минут — с его включения».
        Until the chart's first sections (intention, karma, Moon) are written, the page shows «Готовлю вашу карту…»,
        his words wait, and the paid time is moved by the wait."""
        # 30.11 (owner): «Квантареон появляется, когда уже всё готово» - the whole chart, not its first sections
        chart = self._entry
        if chart is None or chart.state in ("ready", "failed"):
            return
        # 06.12 (owner: «убрать всю старую хуйню», no «Ожидайте»): the avatar greets at once; Haiku reads the chart
        # meanwhile (~45 s) and the understanding of him joins the talk when it is ready. TELEPAT_WAIT_FOR_CHART=1 - wait.
        if os.getenv("TELEPAT_WAIT_FOR_CHART", "0") != "1":
            return
        self._holding = True
        began = monotonic()
        await self._send_quiet({"type": "chart_wait", "state": "start"})
        try:
            while monotonic() - began < CHART_WAIT_MAX and not self._closed:
                if chart.state in ("ready", "failed"):
                    break
                await asyncio.sleep(1.0)
        finally:
            self._holding = False
            waited = monotonic() - began
            if self.talk_until is not None:
                self.talk_until = self.talk_until + timedelta(seconds=waited)
            await self._send_quiet({"type": "chart_wait", "state": "done", "seconds": round(waited)})

    def _note_his_turn(self, text: str, heard_at: float) -> None:
        """24.11 (owner): «считывать человека» - what the server can measure of how he speaks, and the background
        psychologist every few of his turns."""
        seconds = max(0.0, heard_at - self._thought_from) if self._thought_from else 0.0
        self._thought_from = 0.0
        self._his_texts.append(text)
        self._dialog.append(("он", text))
        self._voice_cues = voice_cues(text, seconds, self._his_texts)
        if self.audio_mode != "pcm":
            return
        # 05.12 (owner): «пустой разговор он не комментирует, а серьёзные психологические моменты освещает» - the
        # background psychologist wakes on feelings, his life, a story about himself, a long reply; «да», «понял» and
        # questions about the chart are skipped. A safety: four skipped replies with enough said - read anyway.
        from telepat.psychology.supervisor import worth_reading
        last_said = next((x for who, x in reversed(self._dialog[:-1]) if who != "он"), "")
        worth, why = worth_reading(text, last_said)
        # 05.12 (owner's log 20:36: the safety pass woke it on questions about the chart) - no safety pass
        if not worth:
            if self.owner:
                asyncio.create_task(self._send_quiet({"type": "tool", "text": f"Психолог в фоне: пропуск — {why}"}))
            return
        if self._psy_task is None or self._psy_task.done():
            self._psy_why = why
            self._psy_task = asyncio.create_task(self._psy_read())

    async def _psy_read(self) -> None:
        """24.11 (owner): the background psychologist - reads the whole talk (and the chart's portrait) slowly
        and leaves the avatar short notes: the theme under his words, feelings, what repeats, the next step."""
        from telepat.psychology import supervisor
        portrait = ""
        if self._entry is not None and self._entry.notes:
            # 05.12 (self-check): a visitor's talk - the psychologist reads the brief in plain words, not the sky
            portrait = (supervisor.section(self._entry.notes, "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ") if self.persona_owner else
                        supervisor.section(self._entry.notes, "ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ")
                        or supervisor.section(self._entry.notes, "СВОДКА ДЛЯ ЖИВОГО РАЗГОВОРА")
                        or supervisor.section(self._entry.notes, "РАССКАЗ О ДНЕ"))
        began = monotonic()
        notes = await supervisor.read(self._dialog[-30:], portrait, self._psy_notes, session_id=self.session_id)
        took = monotonic() - began
        if notes:
            self._psy_notes = notes
            self._trace("psychologist notes", notes)
        if self.owner:                         # 24.11: the board shows how fast the notes come
            await self._send_quiet({"type": "tool", "text": (
                f"Психолог в фоне пересмотрел разговор за {took:.0f} сек ({getattr(self, '_psy_why', '')})" if notes else
                f"Психолог в фоне не ответил ({took:.0f} сек)").replace(".", ",")})

    def _remember_interruption(self) -> None:
        """He spoke over the live avatar: keep where it stopped (only what was really heard)."""
        turn = self._spoken_turn
        if not turn or turn.get("turn_id") != self._active_turn_id or turn.get("t0") is None:
            return
        self._spoken_turn = None
        heard = _heard_part(turn["phrases"], monotonic() - turn["t0"])
        unsaid = _unsaid_part(turn.get("planned") or [], turn.get("buf") or "", heard)
        self._pending_interrupt = {"question": turn["question"], "spoken": heard, "unsaid": unsaid,
                                   "at": monotonic()}
        # 05.12 (owner): «стоп, подожди - если тишина больше 5 сек, продолжает сам, с того же места»
        if unsaid.strip():
            if self._resume_task is not None and not self._resume_task.done():
                self._resume_task.cancel()
            self._resume_task = asyncio.create_task(self._resume_when_quiet(self._pending_interrupt))
        try:
            orchestrator.note_interrupted(session_id=self.session_id, user_id=self.user_id,
                                          language=self.language, question=turn["question"], spoken=heard)
        except Exception:
            logger.warning("Could not note the interrupted answer")

    def _trace(self, what: str, text: str = "") -> None:
        """09.11 (owner's tests): one line per step of the talk in the server log - what was heard,
        glued, waited, answered - so a lost piece can be found. Off: TELEPAT_TALK_TRACE=0."""
        if self.talk_trace:
            logger.warning("talk %s %s: %s", self._connection_id[:6], what, (text or "")[:300])

    def _he_speaks_now(self, since: float) -> bool:
        """12.11 (owner's test): the page's detector says he is speaking right now (speech_start came after
        the last speech_end). A pause of a second between his words released the voice and the avatar
        talked over him for 3 s - while his voice is heard, the answer does not start.
        12.11 (owner's next test): a sound with no words («голос был, слов не распознано») held a ready
        answer 13 s - the detector holds it only while the recognizer gives words (1.5 s after the last
        ones), or for the first 1.5 s of his voice (the words come a moment later), 3 s at most."""
        if not self._speech_start_at > self._voice_end_at + BROWSER_REDEMPTION_SECONDS:
            return False
        now = monotonic()
        if now - self._last_words_at < 1.5:
            return True
        return now - self._speech_start_at < 1.5 and now - since < 3.0

    def _words_waiting(self, since: float) -> bool:
        """Words he said after `since` are recognized but not yet passed on to the talk."""
        return self._segment_at > since and bool(getattr(self.stt, "_final_segments", None))

    async def _on_segment(self, text: str) -> None:
        self._segment_at = monotonic()
        self._last_words_at = self._segment_at
        self._last_interim_at = self._segment_at          # recognized words = he is speaking
        """09.11 (owner): every piece the recognizer gave - on the board and in the log, so a lost
        beginning shows whether the recognizer never heard it or it was lost on our side."""
        self._trace("piece", text)
        m = re.search(r"\((\d+(?:\.\d+)?)\)\s*$", text or "")
        if m:
            self._turn_low = min(self._turn_low, float(m.group(1)))
        await self._send_quiet({"type": "piece", "text": text})

    async def _on_dropped(self, text: str) -> None:
        self._trace("dropped (unsure)", text)
        await self._send_quiet({"type": "dropped", "text": text})

    async def _on_interim(self, transcript: str) -> None:
        self._last_interim_at = monotonic()
        if (transcript or "").strip():
            self._last_words_at = self._last_interim_at
        try:
            await self.websocket.send_json(
                {
                    "type": "transcript",
                    "text": transcript,
                    "final": False,
                }
            )
        except Exception:
            pass

    def _turn_language(self) -> str:
        requested = (self.language or "ru").strip()
        if requested.lower() not in {"auto", "multi"}:
            return requested

        return self.stt.detected_language or "ru"

    def _start_entry_chart(self, *, paid: bool = False, preset=None) -> None:
        """13.11 (owner): the machine counts the chart of his entry second and Sonnet (high) reads it in the
        background; the board shows each step. One visitor, one day - one reading.
        Who gets it: the owner's page at the greeting (tests); a visitor ONLY after the server confirmed the
        payment - the payment flow (later) calls self.on_paid(); a browser message never starts it."""
        from telepat.astro import entry_notes

        def board(text: str) -> None:            # 14.11 (owner): the board always says whether there is a chart
            if self.owner or paid:
                asyncio.create_task(self._send_quiet({"type": "tool", "text": "Карта входа: " + text}))
        if self._entry is not None or self.audio_mode != "pcm":
            return
        if not entry_notes.enabled():
            board("нет — выключена на сервере (нет ключа OpenRouter или TELEPAT_ASTRO_NOTES=0)")
            return
        if not entry_notes.allowed(owner=self.owner, paid=paid):
            return
        if self.owner:
            # 23.11 (owner): «карта только по кнопке Тест» - his page never counts a chart by itself
            if preset is None:
                board("нет — не получилось посчитать карту (сервер не дал места или времени)")
                return
            self._entry = preset
            where = None
        else:
            where = dict(self._here() or {})
        # 23.11 (owner, VPN test: the wheel said Ижевск, the chart was read for Frankfurt): the place is the
        # wheel's - the browser's exact place, the one the owner sees. The point saved with the day card is taken
        # only when the wheel gave no coordinates.
        if where is not None:
            if self.entry_at and (where.get("lat") is None or where.get("lon") is None):
                where["lat"], where["lon"] = self.entry_at
                where.setdefault("tz", "Europe/Samara")
            # 30.11 (owner): the chart of his press (the booking number), never the site entry second
            pressed = entry_notes.pressed_here(self.user_id) if self.user_id else None
            self._entry = pressed or entry_notes.chart_for(self.user_id, where or None, None, exact=True)
        if self._entry is None:
            board("нет — не известно, где ты (колесо на сайте не дало города и координат)")
            return
        async def tell(text: str) -> None:
            self._trace("entry chart", text)
            await self._send_quiet({"type": "tool", "text": text})
        if self._entry.state == "ready":
            self._trace("entry chart already at hand", self._entry.state)
            board(("ОБОРВАЛАСЬ — " + self._entry.broken if self._entry.broken else f"уже готова ({entry_notes.READER_NAME} прочитал)")
                  + (f" · ${self._entry.cost:.2f}" if self._entry.cost else ""))
            return
        if self._entry.state in ("reading", "counting"):
            # 14.11: the reading goes on by itself; this talk just follows it (and tells the board each step)
            self._trace("entry chart already at hand", self._entry.state)
        self._entry.start(tell)

    def on_paid(self) -> None:
        """13.11: the hook for the paid talk (to be wired later): call it ONLY from the server side, after the
        cash desk confirmed the payment - from that moment the entry chart is counted and read."""
        self._start_entry_chart(paid=True)

    @property
    def clock_started(self) -> bool:
        """30.11: the paid clock began (the greeting was said) - only then his minutes are spent."""
        return self._paid_started is not None if self._paid_seconds else self._talk_timer is not None

    def seconds_left(self) -> int:
        if self._paid_started is None:
            return self._paid_seconds
        end = self._paid_stopped if self._paid_stopped is not None else monotonic()
        return max(0, self._paid_seconds - int(end - self._paid_started))

    async def _start_paid_clock(self) -> None:
        if not self._paid_seconds or self._paid_started is not None or self._closed:
            return
        self._paid_started = monotonic()
        self.talk_until = datetime.now(timezone.utc) + timedelta(seconds=self._paid_seconds)
        self._talk_timer = asyncio.create_task(self._watch_the_clock())
        await self._send_quiet({"type": "paid_clock", "left": self._paid_seconds})

    def _clock_tail(self) -> str:
        name = f" Имя: {self.talk_name}." if self.talk_name else ""      # 06.12 (owner): «как к вам обращаться»
        if self.talk_until is None or not self.talk_minutes:
            return name
        return " " + talk_clock(self.talk_minutes, self.talk_until) + name

    def _entry_meta(self, transcript: str) -> dict:
        if transcript and _VY.search(transcript) and not _TY.search(transcript):
            self._said_vy = True
        if self._entry is None:
            if self.audio_mode == "pcm" and (self.owner or self.talk_until is not None):
                from telepat.astro import entry_notes
                return self._with_labels({"astro_now": entry_notes.no_chart_block(self.persona_owner) + self._clock_tail()})
            return {}
        visitor = not self.persona_owner
        out = {"astro_now": self._entry.live_line(owner=self.persona_owner, plain=visitor) + self._clock_tail()}
        # 05.12 (owner): «опора — только машинная»: this minute of his day and every moment he named, found by the
        # server in the machine's table (the brain counts nothing itself). A visitor's talk (or Влад «как посетитель»):
        # the same, in plain words - no hour, no house, no sky
        try:
            from telepat.astro import day_now
            if visitor:
                found = day_now.plain_moments(self._entry, transcript)
                ready = [x for x in (day_now.plain_block(self._entry), found) if x]
            else:
                found = day_now.moment_facts(self._entry, transcript)
                ready = [x for x in (day_now.brain_block(self._entry), found) if x]
            if ready:
                out["astro_now"] += "\n\n" + "\n\n".join(ready)
            if self.owner:                                # 05.12 (owner): «чтобы всё было видно» - on the board
                with contextlib.suppress(RuntimeError):   # (no running loop - nothing to tell)
                    asyncio.create_task(self._tell_given(found))
        except Exception as exc:
            logger.warning("Day position failed: %s", type(exc).__name__)
        block = self._entry.prompt_block(owner=self.persona_owner, with_period=entry_notes_wants_period(transcript),
                                         brief_only=not self.persona_owner)
        from telepat.astro import entry_notes, machine_numbers
        try:
            table = self._number_labels()
        except Exception:
            table = {}
        # 05.12 (owner: «машина даёт ему данные, он не сочиняет»): in every machine text the brain reads, the
        # machine's times and dates are its labels - the brain copies them, the voice says the machine's numbers
        if block:
            out["astro_notes"] = machine_numbers.labelize(block, table)
        now_hhmm = datetime.now(timezone.utc).astimezone(ZoneInfo((self._entry.place or {}).get("tz") or "Europe/Samara"))
        out["astro_now"] = machine_numbers.labelize(out["astro_now"], table).replace(
            now_hhmm.strftime("%H:%M"), "[[сейчас]]")
        # 05.12 (owner: «если спросят про астрологию — не ограничивать, отвечать как мудрый психолог»): he asked about the
        # sky himself - this turn the brain gets the astrological part of Sonnet's reading to answer from (nothing made up)
        self._sky_ok = bool(visitor and _ASKS_SKY.search(transcript or ""))
        if self._sky_ok:
            # 06.12: the Haiku reader's sections (with their «Основание» in the sky's words), else the old ones
            titles = (("НАМЕРЕНИЕ", "ОТКУДА И КУДА", "ЧУВСТВА", "ЛИЧНОСТЬ", "ПЛАНЕТЫ", "РЕЗЮМЕ ДНЯ", "НЕРВ ДНЯ")
                      if entry_notes._section(self._entry.notes, "ОТКУДА И КУДА") else
                      ("НАМЕРЕНИЕ", "КАРМИЧЕСКАЯ ОСЬ", "ЛУНА", "СОЛНЦЕ", "ПЛАНЕТЫ", "НЕРВ ДНЯ", "СЦЕНАРИЙ НЕДЕЛИ"))
            astro = "\n\n".join(f"{t}: {x}" for t in titles if (x := entry_notes._section(self._entry.notes, t)))
            if astro:
                out["astro_days"] = ("АСТРОЛОГИЯ — ОН САМ СПРОСИЛ (разбор его карты; отвечай по нему понятно и коротко, "
                                     "время и даты — только метками, ничего сверх этого не придумывай; потом — к нему):\n" + astro)
        days = self._entry.days_block(transcript) if self._entry.days and not visitor else ""
        if entry_notes.wants_period(transcript) and not visitor:   # 14.11: the 30 days only when he asks about them
            days = "\n\n".join(x for x in (days, self._entry.period_block()) if x)
        if days:
            out["astro_days"] = machine_numbers.labelize(days, table)
        return self._with_labels(out)

    def _with_labels(self, out: dict) -> dict:
        note = getattr(self, "_retry_note", "")
        if note:                                          # 05.12: the answer again - once
            self._retry_note = ""
            out["astro_now"] = (out.get("astro_now", "") + "\n\n" + note).strip()
        return self._with_labels_list(out)

    def _with_labels_list(self, out: dict) -> dict:
        """05.12 (owner: «все цифры машинные»): the brain gets the labels it writes instead of any number of the sky."""
        if not self._turn_language().lower().startswith("ru"):
            return out
        from telepat.astro import machine_numbers
        try:
            table = self._number_labels()
        except Exception:
            return out
        if not self.persona_owner:
            # 06.12 (owner: «никаких цифр надо убрать»): the visitor's brain gets the machine's labels too - asked «когда?»,
            # it writes the label and the voice says the machine's time in words («в ночь на среду, девятого декабря»)
            note = machine_numbers.label_list(table)
        elif self._entry is None:
            note = ("ЦИФРЫ — ТОЛЬКО ИЗ РАСЧЁТА. Карты у тебя нет — ни времени по небу, ни градусов, ни домов, ни "
                    "лунного дня, ни дат не называй, своими цифрами и словами тоже. Время сейчас — только меткой "
                    "[[сейчас]] = " + table.get("сейчас", "") + ".")
        elif out.get("astro_notes"):
            # 05.12 (owner's log 20:40, cost): the unchanging labels ride in the cached notes; only this minute's here
            out["astro_notes"] = out["astro_notes"] + "\n\n" + machine_numbers.label_list(table, "static")
            note = machine_numbers.label_list(table, "now")
        else:
            note = machine_numbers.label_list(table)
        out["astro_now"] = (out.get("astro_now", "") + "\n\n" + note).strip()
        return out

    def _here(self) -> dict | None:
        """Where he is: the city confirmed for his chart («Ваш город … ? Верно»), else the site's wheel; for Влад
        without either - Izhevsk. 05.12 (owner): under a VPN the wheel may stand in another country."""
        chart_place = getattr(self._entry, "place", None) if self._entry is not None else None
        if isinstance(chart_place, dict) and chart_place.get("lat") is not None:
            return chart_place
        if self.place:
            return self.place
        return OWNER_HOME if self.owner else None

    def _prefetch(self, text: str) -> list[tuple[str, str, asyncio.Task]]:
        """12.11 (owner): «для погоды, времени, курсов сервер же знает» - read his words at once and ask the
        services while he finishes; the answer then comes straight with the numbers."""
        from telepat.llm import world
        now = monotonic()
        for key in [k for k, (at, _) in self._prefetch_tasks.items() if now - at > 90]:
            self._prefetch_tasks.pop(key, None)
        here = self._here()
        out = []
        for kind, query in world.prefetch_plan(text, here):
            if kind == "sky" and self._sky_follow[0] > 0 and not world.sky_time_named(text):
                continue                  # 13.11: no time named - the sky being talked about goes on (produce)
            key = (kind, query.lower())
            if key not in self._prefetch_tasks:
                self._prefetch_tasks[key] = (now, asyncio.create_task(world.answer(kind, query, here)))
                self._trace("prefetch " + kind, query)
            out.append((kind, query, self._prefetch_tasks[key][1]))
        return out

    async def _on_transcript(self, transcript: str) -> None:
        try:
            self._prefetch(transcript)                   # 12.11: the services start before the pause ends
        except Exception:
            logger.warning("Prefetch failed", exc_info=True)
        if self._transcripts.full():
            try:
                self._transcripts.get_nowait()
            except asyncio.QueueEmpty:
                pass

        self._turn_counter += 1
        turn_id = self._turn_counter
        self._heard_at[turn_id] = monotonic()
        self._trace(f"heard #{turn_id}", transcript)
        self._transcripts.put_nowait(
            (transcript, self._turn_language(), turn_id)
        )

    async def _on_stt_disconnect(self) -> None:
        """22.11 (owner's launch log, «зависания»): Deepgram's stream dropping used to close the whole talk -
        the face stayed on the screen, deaf. Now the recognizer is reconnected (three tries: 0.5, 1.5, 3 s) and
        the board is told; only if all fail is the talk closed as before."""
        if self._closed:
            return
        lost_at = monotonic()
        await self._send_quiet({"type": "stt", "state": "lost"})
        for attempt, pause in enumerate((0.5, 1.5, 3.0), start=1):
            await asyncio.sleep(pause)
            if self._closed:
                return
            try:
                await self.stt.close()
                await self.stt.connect()
            except Exception as exc:
                logger.warning("Deepgram reconnect %s failed: %s", attempt, type(exc).__name__)
                continue
            await self._send_quiet({"type": "stt", "state": "back", "attempt": attempt,
                                    "ms": round((monotonic() - lost_at) * 1000)})
            return

        try:
            await self.websocket.send_json(
                {
                    "type": "error",
                    "stage": "stt",
                    "message": "Deepgram disconnected",
                }
            )
        except Exception:
            pass

        try:
            await self.websocket.close(
                code=1011,
                reason="upstream stt disconnected",
            )
        except Exception:
            pass

    async def _on_speech_start(self) -> None:
        """Barge-in cancels generation and any browser-side playback."""
        if self.browser_vad:
            # The browser's speech detector (Silero, as in the site assistant) decides;
            # Deepgram's raw voice-activity event also fires on a cough or the avatar's echo.
            return
        response_active = (
            self._response_task is not None
            and not self._response_task.done()
        )
        if response_active:
            self._response_task.cancel()

        if response_active or self._audio_playback_active:
            interrupted_turn_id = (
                self._playback_turn_id
                if self._audio_playback_active
                else self._active_turn_id
            )
            self._audio_playback_active = False
            self._playback_turn_id = None
            try:
                await self.websocket.send_json(
                    {
                        "type": "barge_in",
                        "turn_id": interrupted_turn_id,
                    }
                )
            except Exception:
                pass

    async def _process_transcripts(self) -> None:
        if self.audio_mode == "pcm":
            await self._process_spoken_turns()
            return
        while not self._closed:
            transcript, turn_language, turn_id = await self._transcripts.get()

            if self._response_task and not self._response_task.done():
                self._response_task.cancel()

            self._active_turn_id = turn_id
            self._response_task = asyncio.create_task(
                self._respond(
                    transcript,
                    turn_language=turn_language,
                    turn_id=turn_id,
                )
            )
            try:
                await self._response_task
            except asyncio.CancelledError:
                continue

    async def _process_spoken_turns(self) -> None:
        """Live avatar turns: wait for an unfinished thought, glue speech that came
        during an answer, answer by streaming (first sentence speaks at once)."""
        while not self._closed:
            transcript, turn_language, turn_id = await self._transcripts.get()
            heard_at = self._heard_at.pop(turn_id, monotonic())
            if self._holding:                  # 24.11: «Готовлю вашу карту…» - the talk has not begun yet
                continue

            # 0. said over the avatar (09.11 owner): a nod is not a turn; a stop word stops him at once
            preparing = self._response_task is not None and not self._response_task.done()
            playing_now = self._audio_playback_active and monotonic() < self._playback_until
            over_him = preparing or playing_now or heard_at <= self._playback_until + 0.5
            # 23.11 (owner): «любые слова должны его останавливать… он должен остановиться и потом продолжить,
            # если я молчу» - a nod over the avatar stops him too; if that was all he said, the avatar goes on from
            # where it stopped (the cut answer's rest, below), not a new answer
            if over_him and is_backchannel(transcript):
                self._trace("nod over him (stops, then goes on)", transcript)
                await self._stop_voice_now()
            # 23.11 (owner's test): «брат, подожди» came after his voice ended while the avatar still spoke
            # (the voice had all been sent, so «playing» was already off) - his voice is stopped whenever
            # the words came during it, and the browser is told even if nothing is left to cancel here
            if over_him and (is_stop_only(transcript) or any(w in STOP_WORDS for w in speech_words(transcript))):
                await self._stop_voice_now()
            # he goes on while the answer is still being prepared (nothing voiced yet): that answer was
            # for half a thought - drop it now, the whole thought is answered after the pause
            early_glue = False
            if self.turn_judges and preparing and not playing_now and not (
                    self._spoken_turn and self._spoken_turn.get("turn_id") == self._active_turn_id
                    and self._spoken_turn.get("t0") is not None):
                self._response_task.cancel()
                await asyncio.gather(self._response_task, return_exceptions=True)
                early_glue = True

            if self.turn_judges:
                # 1. 09.11 (owner): by meaning - his «подожди», an obvious break, then the two judges
                waited = await self._wait_by_meaning(transcript, turn_language, turn_id, heard_at)
                voice, low = self._thought_audio(), self._turn_low
                self._turn_mic_from = None
                self._turn_low = 1.0
                if waited is None:
                    continue
                transcript, turn_language, turn_id = waited
                transcript = await self._hear_again(transcript, turn_language, voice, low)
                # 12.11 (owner's test): «первая фраза готова: 11,1» - the timings counted from his FIRST
                # piece of a long glued thought; they count from his last words now
                heard_at = max(heard_at, self._last_heard_at)
            else:
                # 1. "...и", "...что", a comma, "подожди" - he goes on: wait a moment
                #    (and keep waiting while the recognizer still hears his words, up to 10 s)
                waited_from = monotonic()
                # 08.11 (owner): by meaning - a finished sentence is answered at once, a confirmation
                # waits a little, a phrase broken off on a comma / «и» / «что» / a scrap waits longer
                while self.thought_grace_seconds > 0:
                    wait = thought_wait(transcript, soft=self.thought_grace_seconds,
                                        hard=self.broken_thought_seconds)
                    if wait <= 0:
                        break
                    try:
                        more, turn_language, turn_id = await asyncio.wait_for(
                            self._transcripts.get(), timeout=wait)
                    except asyncio.TimeoutError:
                        if monotonic() - self._last_interim_at < 1.2 and monotonic() - waited_from < 10:
                            continue
                        break
                    self._heard_at.pop(turn_id, None)
                    transcript = glue_text(transcript, more)


            # 2. he spoke while the answer was being prepared or voiced (or right after it):
            #    answer the whole thought, not the scrap
            now = monotonic()
            playing = self._audio_playback_active and now < self._playback_until
            ended_at = self._playback_until if self._audio_playback_active else self._answer_ended_at
            answering = (
                (self._response_task is not None and not self._response_task.done())
                or playing
                or (now - ended_at) <= self.glue_after_answer_seconds
                or self._interrupted
            )
            # 09.11 (owner): interruption by the scheme - a nod said over the avatar («угу», «ага»,
            # «да») is not a turn: he goes on as if nothing happened; a bare stop word («стоп»,
            # «подожди») stops him and he waits silently - no answer to the word «стоп» itself
            preparing = self._response_task is not None and not self._response_task.done()
            over_him = preparing or playing or heard_at <= self._playback_until + 0.5
            if (over_him or self._interrupted) and is_stop_only(transcript):
                self._trace("stop word (he waits)", transcript)
                await self._interrupt()
                await self._send_quiet({"type": "stopped", "text": transcript, "turn_id": turn_id})
                continue
            if playing:
                await self._interrupt()
            # 07.11 (owner): if he already heard part of the answer, the next answer knows where it
            # stopped (history keeps only what was said) and goes on with his new words in mind;
            # if nothing was heard yet, the words are glued to the question as before.
            cut = self._pending_interrupt
            self._pending_interrupt = None
            # 09.11 (owner): 60 s - with «дай подумать» he may be silent 20 s and more and still go on
            if cut and monotonic() - cut.get("at", 0) > self.interrupt_memory_seconds:
                cut = None                                    # he went quiet long ago: a new conversation
            if cut:
                cut = {"question": cut["question"], "spoken": cut["spoken"], "unsaid": cut.get("unsaid", "")}
            # 08.11 (owner): no more re-asking the old question - glue only while he has not started
            # to speak the answer (his words are the rest of the same phrase); once the answer was
            # voiced, the new words are a new turn (an interruption carries what he managed to say)
            voiced = bool(self._spoken_turn and self._spoken_turn.get("t0") is not None) or playing \
                or (now - ended_at) <= self.glue_after_answer_seconds and not (self._response_task and not self._response_task.done())
            thinking = (self._response_task is not None and not self._response_task.done() and not voiced) \
                or (self.turn_judges and early_glue)
            glued = bool(self._last_question) and thinking and not cut
            self._interrupted = False
            if glued:
                transcript = glue_text(self._last_question, transcript)
            if self._response_task and not self._response_task.done():
                self._cancel_why = "пришла твоя новая фраза"
                self._response_task.cancel()
                await asyncio.gather(self._response_task, return_exceptions=True)
            self._interrupted = False
            self._audio_playback_active = False
            self._last_question = transcript
            self._active_turn_id = turn_id
            self._decided_at = monotonic()
            self._trace(f"answer #{turn_id}" + (" glued" if glued else "") + (" after cut" if cut else ""), transcript)
            self._note_his_turn(transcript, heard_at)
            # 15.11 (owner's first booked talk): cut by a stray word, then only «Вот.» / «угу» - the model said the
            # whole answer again from its start. Nothing new in his words: the avatar simply goes on from where it stopped.
            # 29.11 (owner): the «понял / хорошо / ясно - stops and waits» rule is gone; they are nods like «угу»
            if cut and cut.get("unsaid") and wants_the_rest(transcript):
                self._trace("goes on after the cut", cut["unsaid"])
                # 30.11 (owner's test): «Отлично, брат» over him vanished from the board («не расслышал») - his
                # words are shown, and why the avatar answers them by simply going on
                await self._send_quiet({"type": "transcript", "text": transcript, "final": True,
                                        "language": turn_language or self._turn_language(), "turn_id": turn_id})
                await self._send_quiet({"type": "tool", "text": f"«{transcript}» — кивок поверх него: "
                                                                "остановился и договаривает с того места"})
                self._response_task = asyncio.create_task(
                    self._respond_streaming("", turn_language=turn_language, turn_id=turn_id, heard_at=heard_at,
                                            fixed=cut["unsaid"]))
                continue
            # 29.11 (owner's test): the chart was 3 of 12 and Qwen said «Сонет дочитал» - until the chart is read,
            # a question about his day gets the server's own honest phrase; when it is read, he tells the day himself
            from telepat.llm.world import asks_about_day
            chart = self._entry
            if chart is not None and chart.state not in ("ready", "failed") and asks_about_day(transcript):
                text = self._chart_not_ready_text()
                self._trace("day asked before the chart is read - the server answers", text)
                await self._send_quiet({"type": "transcript", "text": transcript, "final": True,
                                        "language": turn_language or self._turn_language(), "turn_id": turn_id,
                                        "glued": glued})
                await self._send_quiet({"type": "tool", "text": "Карта ещё читается — ответил сам сервер, без мозга"})
                self._day_waiting = True
                if self._day_watch is None or self._day_watch.done():
                    self._day_watch = asyncio.create_task(self._tell_day_when_ready())
                self._response_task = asyncio.create_task(self._respond_streaming(
                    "", turn_language=turn_language, turn_id=turn_id, heard_at=heard_at, fixed=text))
                continue
            self._response_task = asyncio.create_task(
                self._respond_streaming(transcript, turn_language=turn_language,
                                        turn_id=turn_id, heard_at=heard_at, glued=glued, interrupted=cut))
            self._start_watchdog(transcript, turn_language, turn_id, glued, cut)

    async def _respond_streaming(self, transcript: str, *, turn_language: str | None,
                                 turn_id: int, heard_at: float, glued: bool = False,
                                 interrupted: dict | None = None, fixed: str | None = None,
                                 proactive: bool = False, day_ready: bool = False) -> None:
        try:
            await self._respond_streaming_inner(transcript, turn_language=turn_language, turn_id=turn_id,
                                                heard_at=heard_at, glued=glued, interrupted=interrupted,
                                                fixed=fixed, proactive=proactive, day_ready=day_ready)
        except asyncio.CancelledError:
            # 29.11 (owner: «почему фраза потерялась?») - an answer cancelled before it began is shown on the board
            if not getattr(self, "_begun", {}).get(turn_id) and transcript and transcript != "…":
                why, self._cancel_why = self._cancel_why or "без причины", ""
                await self._send_quiet({"type": "tool", "text": f"Не ответил на «{transcript[:80]}»: ответ отменён — {why}"})
            raise

    async def _respond_streaming_inner(self, transcript: str, *, turn_language: str | None,
                                       turn_id: int, heard_at: float, glued: bool = False,
                                       interrupted: dict | None = None, fixed: str | None = None,
                                       proactive: bool = False, day_ready: bool = False) -> None:
        language = turn_language or self._turn_language()
        decided = self._decided_at
        timings: dict = {}
        meta: dict = {}
        route = None

        def gpt_clean(text: str) -> str:
            # 12.11 (owner): the cliché filter is GPT's (also when GPT stood in for a failed Sonnet)
            gpt = (route is not None and route.brain in ("gpt", "qwen")) or meta.get("fallback_from") == "openrouter" \
                or (meta.get("provider") not in (None, "openrouter"))
            return drop_cliches(text) if gpt else text

        if fixed is None:
            route = await self._brain.decide(transcript, **self._depth_context())
            forced, self._force_brain = self._force_brain, None
            if forced:                                     # 05.12: the watchdog's second try - another brain
                route.brain, route.reason = forced, "сторож: перезапуск другим мозгом"
            if not proactive:
                self._prev_user_text = transcript
            if route.reason:
                meta["route"] = route.reason
            if proactive:
                kinds = {f.get("kind") for f in self._found}
                meta["route"] = ("сам, с расчётом неба" if kinds == {"sky"} else
                                 "сам, с найденным в интернете" if kinds == {"web"} else
                                 "сам, с погодой" if kinds == {"weather"} else
                                 "сам, с точным временем" if kinds == {"time"} else
                                 "сам, с курсами" if kinds == {"rate"} else "сам, с найденным")
                if day_ready:
                    meta["route"] = "сам: карта готова — рассказ о дне"
            self._trace(f"brain #{turn_id} {route.brain} ({route.reason})", transcript)
        try:
            if fixed is None and not proactive:
                await self.websocket.send_json({"type": "transcript", "text": transcript, "final": True,
                                                "language": language, "turn_id": turn_id, "glued": glued})
            self._begun = {turn_id: True}
            await self.websocket.send_json({"type": "state", "state": "thinking", "turn_id": turn_id})
            voice_ok = yandex_tts.configured and language.lower().startswith("ru")
            phrases: asyncio.Queue = asyncio.Queue()

            # 08.11 (owner): he lectured for six sentences nobody asked for - an ordinary answer is
            # short (it stops at the end of the sentence that crosses the limit); long only when asked
            limit = self.max_spoken_chars if _WANTS_LONG.search(transcript or "") else self.short_spoken_chars

            spoken_turn = {"turn_id": turn_id, "question": transcript, "t0": None, "phrases": [],
                           "planned": [], "buf": ""}

            async def produce() -> None:
                if fixed is not None:                  # a ready phrase: no model, no history
                    meta["reply"] = fixed
                    for piece in _voice_pieces(fixed) or [fixed]:
                        await phrases.put(piece)
                    await phrases.put(None)
                    return
                buf = ""
                stream = None
                spoken_total = 0
                first = True
                closed = False         # the limit is reached and the sentence is finished
                written = ""           # all the model wrote (to know an answer of only clichés)
                # 12.11 (owner): facts found on the internet go into this answer (once)
                found, self._found = self._found, []
                # 12.11 (owner): weather / time / rates the server already asked for while he spoke
                now_kinds = set()
                if not proactive:
                    ready = self._prefetch(transcript)
                    if self._entry is not None:
                        # 23.11 (owner): with his chart the common sky is not fetched - the avatar answers from the
                        # reader's notes (the day question gets the through scenario in the prompt)
                        ready = [(k, q, t) for k, q, t in ready if k != "sky"]
                        self._sky_follow = (0, "")
                    # 13.11 (owner): «чтобы чётко озвучивал всю информацию, беря из блока» - while the talk is
                    # about the sky, the day's block stays at hand for the follow-up questions (3 turns)
                    kinds = {k for k, _, _ in ready}
                    follow = False
                    from telepat.llm import world as _w
                    if (self._sky_follow[0] > 0 and not _w.sky_time_named(transcript)
                            and any(k == "sky" for k, _ in _w.prefetch_plan(transcript, self._here()))):
                        # 13.11 (owner's board): «Какие ещё аспекты?» after 30 January 2027 got today's sky -
                        # a question without a time goes on with the sky that was being talked about
                        left, sky_query = self._sky_follow
                        self._sky_follow = (left - 1, sky_query)
                        ready = [(k, q, t) for k, q, t in ready if k != "sky"]
                        ready.append(("sky", sky_query, asyncio.create_task(_w.answer("sky", sky_query, self._here()))))
                        kinds = {k for k, _, _ in ready}
                        follow = True
                    elif "sky" in kinds:
                        self._sky_follow = (3, next(q for k, q, _ in ready if k == "sky"))
                    elif not kinds and self._sky_follow[0] > 0:
                        left, sky_query = self._sky_follow
                        self._sky_follow = (left - 1, sky_query)
                        ready.append(("sky", sky_query, asyncio.create_task(_w.answer("sky", sky_query, self._here()))))
                        follow = True
                    elif kinds:
                        self._sky_follow = (0, "")
                    if ready:
                        await asyncio.wait([t for _, _, t in ready], timeout=PREFETCH_WAIT)
                        for kind, query, task in ready:
                            text = task.result() if task.done() and not task.cancelled() and not task.exception() else None
                            if text:
                                found.append({"kind": kind, "query": query, "text": text, "asked": self.persona_owner,
                                              "now": True, **({"follow": True} if follow and kind == "sky" else {})})
                                now_kinds.add(kind)
                            from telepat.llm import world as _world
                            if not (follow and kind == "sky"):
                                await self._send_quiet({"type": "tool", "text": (
                                    "Сразу узнал: " + _world.LABELS.get(kind, ("", kind))[1].lower() + " — «" + query[:60] + "»"
                                    if text else "Не успел узнать сразу: «" + query[:60] + "»")})
                        self._now_items = [f for f in found if f.get("now")]
                        if now_kinds:
                            meta["route"] = "сразу с данными: " + ", ".join(
                                {"weather": "погода", "time": "время", "rate": "курсы", "sky": "небо"}[k]
                                for k in sorted(now_kinds))
                # 12.11 (owner's test): asked «за какое число?» after the news, Sonnet no longer saw them and
                # said «я выдал, не дождавшись ответа» - what was found stays known for the talk (last 4)
                known = [k for k in self._known if k not in found][-4:]
                self._known = (self._known + [f for f in found if f.get("text")])[-6:]
                # 22.11 (owner's launch log): the board's watchdog names the stage an answer is stuck on
                await self._send_quiet({"type": "stage", "turn_id": turn_id, "stage": "think",
                                        "brain": route.brain if route else ""})
                # 05.12 (owner): Влад asked about exact numbers - the machine's own sentences are said first, in the
                # same voice; the brain then adds only the sense
                machine_said = ""
                lines = self._machine_readout(transcript) if not proactive else []
                if lines:
                    machine_said = " ".join(lines)
                    meta["machine_said"] = machine_said
                    self._trace(f"machine said #{turn_id}", machine_said)
                    await self._send_quiet({"type": "tool", "text": "Цифры говорит машина: " + machine_said[:200]})
                    for line in lines:
                        for piece in _voice_pieces(line):
                            spoken_turn["planned"].append(piece)
                            await phrases.put(piece)
                    timings["first_phrase_ms"] = round((monotonic() - heard_at) * 1000)
                    await self._send_quiet({"type": "stage", "turn_id": turn_id, "stage": "phrase",
                                            "ms": timings["first_phrase_ms"]})
                    first = False
                # 05.12 (owner): where an answer waits is written on the board - the brain race and the queue
                meta["on_event"] = lambda text, _t=turn_id: (asyncio.get_event_loop().create_task(
                    self._send_quiet({"type": "tool", "text": text})) if _t == self._active_turn_id else None)
                # 06.12 (owner): «спросил про день — тут же запрос машине»: a day he named that the chart does not hold
                # is counted by the engine now (a second or two), before the brain is asked
                if transcript and self._entry is not None and getattr(self._entry, "state", "") == "ready":
                    try:
                        fetched = await asyncio.wait_for(self._entry.fetch_days(transcript), 8.0)
                        if fetched:
                            await self._send_quiet({"type": "tool", "text": "Машина посчитала день по запросу: "
                                                                            + ", ".join(fetched)})
                    except Exception as exc:
                        logger.warning("Day on request failed: %s", type(exc).__name__)
                stream = orchestrator.stream_chat(
                    ChatRequest(message=transcript, user_id=self.user_id, session_id=self.session_id,
                                language=language, request_id=f"voice-{self._connection_id}-{turn_id}",
                                metadata={"spoken": True, "channel": "live-avatar",
                                          **({"brain": route.brain} if route else {}),
                                          **({"owner": True} if self.persona_owner else {}),
                                          **({"interrupted": interrupted} if interrupted else {}),
                                          **({"found": found} if found else {}),
                                          **({"known": known} if known else {}),
                                          **({"place": self.place} if self.place else {}),
                                          **({"weather_here": self._weather_here} if self._weather_here else {}),
                                          **self._entry_meta(transcript),
                                          **({"voice_cues": self._voice_cues} if self._voice_cues else {}),
                                          **({"psy_notes": self._psy_notes} if self._psy_notes else {}),
                                          **({"machine_said": machine_said} if machine_said else {}),
                                          **({"proactive": True} if proactive else {}),
                                          **({"day_ready": True} if day_ready else {}),
                                          **({"itog": self.talk_minutes or True} if self._itog else {})}),
                    meta)
                try:
                    async for piece in stream:
                        buf += piece
                        written += piece
                        # 12.11 (owner): a hidden «look it up» mark is taken out (never spoken) and the look-up
                        # starts in the background; a mark still being written is not cut into a phrase
                        buf, marks = web_lookup.take_marks(buf)
                        if proactive and marks:              # 12.11: telling what was found starts nothing new
                            self._trace("marks in a found-facts turn - skipped", str(marks)[:200])
                            marks = []
                        marks = [(k, q) for k, q in marks if k not in now_kinds]   # already answered
                        # 29.11 (owner): only what he himself asked for - the brain's own wish is dropped
                        asked = " ".join(x for x in (transcript, self._prev_user_text) if x)
                        for k, q in [m for m in marks if not web_lookup.asked_for(m[0], asked)]:
                            self._trace("mark he did not ask for - dropped", f"{k}: {q}")
                        marks = [m for m in marks if web_lookup.asked_for(m[0], asked)]
                        for kind, query in marks:
                            if kind == "sky":
                                self._start_sky(query)
                            elif kind == "web":
                                self._start_lookup(query)
                            else:
                                self._start_world(kind, query)
                        while True:
                            cut = _phrase_cut(buf[:web_lookup.safe_length(buf)], first=first)
                            if cut is None:
                                break
                            piece = buf[:cut].rstrip()
                            # 09.11 (owner's test): «Месяц — срок хороший:» became «…хороший.» (a falling
                            # voice mid-thought, then «как раз…» in small letters) - a piece cut on «:», «;»
                            # or a dash goes on: it ends with a comma
                            if piece[-1:] in ":;—–":
                                piece = piece[:-1].rstrip() + ","
                            elif first and piece[-1:].isalnum():
                                piece += ","          # 12.11: first words cut mid-sentence - the voice goes on
                            # 12.11 (owner's test): «Слушаю, держу курс, продолжаем.» - empty work clichés
                            # are cut out on the server; a phrase made only of them is not said at all
                            # 05.12 (owner): «все цифры машинные» - the brain's labels get the machine's numbers,
                            # its own numbers are cut out, before the voice
                            piece = await self._numbers(piece, turn_id, language, " ".join(spoken_turn["planned"]))
                            phrase, buf = gpt_clean(to_spoken(piece)), buf[cut:]
                            # 15.11 (owner's first booked talk): Qwen opened with «Слушаю тебя.» though its note
                            # forbids it - with a visitor such an empty opener is not said at all
                            if first and not self.persona_owner and _EMPTY_OPENER.match(phrase or ""):
                                phrase = ""
                            if phrase and not closed:
                                pieces = _voice_pieces(phrase)
                                spoken_turn["planned"].extend(pieces)
                                if first:
                                    timings["first_phrase_ms"] = round((monotonic() - heard_at) * 1000)
                                    await self._send_quiet({"type": "stage", "turn_id": turn_id, "stage": "phrase",
                                                            "ms": timings["first_phrase_ms"]})
                                first = False
                                spoken_total += len(phrase)
                                for piece in pieces:
                                    await phrases.put(piece)
                                if spoken_total >= limit and phrase.rstrip()[-1:] in ".!?…":
                                    closed = True
                        spoken_turn["buf"] = "" if closed else to_spoken(self._numbers_quiet(     # not yet a phrase
                            web_lookup.strip_marks(buf), language, " ".join(spoken_turn["planned"])))
                    tail = await self._numbers(web_lookup.strip_marks(buf), turn_id, language,
                                               " ".join(spoken_turn["planned"]))
                    tail = gpt_clean(to_spoken(tail))
                    spoken_turn["buf"] = ""
                    if not tail and first and not closed and written.strip():
                        if getattr(self, "_cut_turn", None) == turn_id:
                            # 05.12: the whole answer was the brain's own numbers or «машина» - nothing true to say;
                            # it answers again (once), reminded how numbers are said
                            meta["cut_all"] = True
                        else:
                            tail = "Договорились."     # the whole answer was clichés: one short live word instead
                    if tail and not closed:
                        for piece in _voice_pieces(tail):
                            spoken_turn["planned"].append(piece)
                            await phrases.put(piece)
                finally:
                    if stream is not None:                 # 05.12: interrupted - the session is free at once
                        with contextlib.suppress(BaseException):
                            await stream.aclose()
                    await phrases.put(None)

            producer = asyncio.create_task(produce())
            started = False
            if fixed is None:
                self._spoken_turn = spoken_turn
            # 09.11 (owner): each phrase's voice starts being made the moment the phrase is written,
            # in parallel - the next one is ready while the current one plays (no gaps between pieces)
            voices: asyncio.Queue = asyncio.Queue()
            makers: list[asyncio.Task] = []
            if self._http is None:
                self._http = httpx.AsyncClient(timeout=45.0)   # kept open: no new handshake per phrase

            async def make_voice(phrase: str, out: asyncio.Queue) -> None:
                try:
                    ready = openers.voice_of(phrase) if (fixed is not None or phrase == spoken_turn.get("filler")) else None
                    if ready:
                        async for chunk in _replay(ready):
                            await out.put(chunk)
                    else:
                        await self._voice_of(phrase, language, out, turn_id)
                except Exception as exc:
                    await out.put(exc)
                finally:
                    await out.put(None)

            async def dispatch() -> None:
                while True:
                    phrase = await phrases.get()
                    if phrase is None:
                        await voices.put(None)
                        return
                    if not voice_ok or turn_id != self._active_turn_id:
                        continue
                    out: asyncio.Queue = asyncio.Queue()
                    makers.append(asyncio.create_task(make_voice(phrase, out)))
                    await voices.put((phrase, out, monotonic()))

            # 05.12 (owner: «чтобы не терял контакта… какой-то филлер, живой разговор»): his words are heard and the
            # first phrase of the answer is still not written FILLER s later - a short live word first («Так, секунду.»),
            # the answer follows it. Once per turn, never over him, never in a ready phrase.
            async def filler() -> None:
                # 06.12 (owner: «он теперь везде её вставляет»): only after 5 s, and once per talk
                wait = float(os.getenv("TELEPAT_FILLER_SECONDS", "5"))
                if fixed is not None or proactive or not voice_ok or wait <= 0 or getattr(self, "_filler_n", 0) >= 1:
                    return
                await asyncio.sleep(max(0.0, wait - (monotonic() - heard_at)))
                while self._he_speaks_now(monotonic()) and turn_id == self._active_turn_id:
                    await asyncio.sleep(0.2)
                if turn_id != self._active_turn_id or self._closed or spoken_turn["planned"]:
                    return
                word = spoken_turn["filler"] = _next_filler(self)
                phrases.put_nowait(word)                 # no await between the check and the put: nothing slips in
                await self._send_quiet({"type": "tool", "text": f"Мозг думает дольше {wait:.1f} с — аватар "
                                                                f"говорит «{word}», ответ следом"})

            makers.append(asyncio.create_task(filler()))
            dispatcher = asyncio.create_task(dispatch())

            async def chunks_of(out: asyncio.Queue, first_sound: bytes):
                yield first_sound
                while True:
                    chunk = await out.get()
                    if chunk is None:
                        return
                    if isinstance(chunk, Exception):
                        raise chunk
                    yield chunk

            async def make_voice_fresh(phrase: str, out: asyncio.Queue) -> None:
                """05.12 (owner: «убрать окно вообще»): the phrase asked once more on its own new connection - the
                kept-open one and the other phrases are not touched."""
                fresh = httpx.AsyncClient(timeout=45.0)
                try:
                    await self._voice_of(phrase, language, out, turn_id, client=fresh)
                except Exception as exc:
                    await out.put(exc)
                finally:
                    await out.put(None)
                    with contextlib.suppress(Exception):
                        await fresh.aclose()

            async def play(phrase: str, out: asyncio.Queue, first_sound: bytes) -> str:
                """The phrase's voice to the page: «played», «nothing» (broke before any sound) or «stop»."""
                nonlocal started
                ph_start = None
                try:
                    async for audio in chunks_of(out, first_sound):
                        if turn_id != self._active_turn_id:
                            return "stop"
                        if not audio:
                            continue
                        if not started and fixed is None and self.turn_judges:
                            await self._hold_while_he_speaks(decided, turn_id)
                            if turn_id != self._active_turn_id:
                                return "stop"
                        if not started:
                            started = True
                            timings["first_tts_ms"] = round((monotonic() - t0) * 1000)
                            timings["first_audio_ms"] = round((monotonic() - heard_at) * 1000)
                            self._audio_playback_active = True
                            self._playback_turn_id = turn_id
                            self._playback_until = monotonic()
                            if spoken_turn["t0"] is None:
                                spoken_turn["t0"] = self._playback_until
                            await self.websocket.send_json({
                                "type": "audio_start", "format": "pcm_s16le", "sample_rate": PCM_SAMPLE_RATE,
                                "channels": 1, "provider": yandex_tts.name,
                                "avatar_state": meta.get("avatar_state") or "speaking", "turn_id": turn_id})
                        # the voice plays in real time: keep our own clock of when it really ends
                        begin = max(self._playback_until, monotonic())
                        self._playback_until = begin + len(audio) / (PCM_SAMPLE_RATE * 2)
                        if ph_start is None:
                            ph_start = [begin - spoken_turn["t0"], 0.0, phrase]
                            spoken_turn["phrases"].append(ph_start)
                            # 07.11 (owner's board): the words of each phrase as he starts saying it, so
                            # the board shows the whole answer, also the part said before an interruption
                            await self.websocket.send_json({"type": "say", "text": phrase, "turn_id": turn_id})
                        ph_start[1] = self._playback_until - spoken_turn["t0"]
                        step = PCM_SAMPLE_RATE * 2 // 2          # at most ~0.5 s per frame
                        for i in range(0, len(audio), step):
                            await self.websocket.send_bytes(audio[i:i + step])
                            if self._paid_seconds and self._paid_started is None:
                                await self._start_paid_clock()
                except Exception as exc:
                    # 05.12: the voice broke in the middle of a phrase - this phrase is cut, the answer goes on
                    self._trace(f"voice broke #{turn_id}", type(exc).__name__)
                    await self._send_quiet({"type": "tool", "text": f"Голос оборвался посреди фразы "
                                                                    f"({type(exc).__name__}) — ответ идёт дальше"})
                return "played" if ph_start is not None else "nothing"

            async def get_sound(phrase: str, out: asyncio.Queue, ordered_at: float):
                """05.12 (owner: «никогда не замолкал и не зависал; окно убрать; ошибка — только больше минуты, и ша»):
                the first sound of the phrase. No sound in SECOND_TRY s (Yandex gives it in 0.6-0.9 s) or an error -
                the phrase is asked once more on its own new connection, IN PARALLEL (nothing is cut, the first sound
                wins), and again, until it comes. The phrase is never dropped: more than a minute without any voice -
                one line «Неполадки со звуком» on the screen, and the asking goes on. (None, why) only when the turn
                is over (he interrupted) or the talk is closed."""
                second = float(os.getenv("TELEPAT_VOICE_SECOND_TRY_SECONDS", "3"))
                queues = [out]
                getters = {asyncio.create_task(out.get()): 0}
                next_try = ordered_at + second
                silent_from = max(ordered_at, monotonic())
                why = ""

                async def take(done):
                    nonlocal why
                    for task in done:
                        i = getters.pop(task)
                        got = task.result()
                        if isinstance(got, (bytes, bytearray)):
                            if got:
                                return i, bytes(got)
                            getters[asyncio.create_task(queues[i].get())] = i
                        elif isinstance(got, Exception):
                            code = str(getattr(getattr(got, "response", None), "status_code", "") or "")
                            why = "Яндекс ответил ошибкой (" + type(got).__name__ + (" " + code if code else "") + ")"
                            self._trace(f"voice error #{turn_id}", why)
                        else:
                            why = "Яндекс не дал голоса"
                    return None

                async def got_it(hit):
                    if hit[0]:
                        await self._send_quiet({"type": "tool", "text": f"Голос пришёл с попытки {hit[0] + 1}"})
                    await voice_trouble(True)
                    return queues[hit[0]], hit[1], ""

                try:
                    while True:
                        if turn_id != self._active_turn_id or self._closed:
                            return None, None, "ответ прерван"
                        # a sound already there is taken first - before a new try
                        if getters:
                            ready, _ = await asyncio.wait(set(getters), timeout=0)
                            hit = await take(ready) if ready else None
                            if hit:
                                return await got_it(hit)
                        now = monotonic()
                        if now - silent_from >= float(os.getenv("TELEPAT_VOICE_TROUBLE_SECONDS", "60")):
                            await voice_trouble(False, since=silent_from)
                        at_once = int(os.getenv("TELEPAT_VOICE_TRIES_AT_ONCE", "6"))
                        if len(getters) < at_once and now >= next_try:
                            q: asyncio.Queue = asyncio.Queue()
                            makers.append(asyncio.create_task(make_voice_fresh(phrase, q)))
                            queues.append(q)
                            getters[asyncio.create_task(q.get())] = len(queues) - 1
                            # after a minute without voice - a try every SECOND_TRY s, not more often
                            next_try = now + second
                            self._trace(f"voice again #{turn_id}", why or "задерживается")
                            await self._send_quiet({"type": "tool", "text": (
                                f"Голос: {why or 'фраза задерживается'} — прошу её ещё раз (попытка {len(queues)})")})
                            continue
                        wake = next_try if len(getters) < at_once else now + second
                        if not getters:
                            await asyncio.sleep(max(0.01, wake - now))
                            continue
                        done, _ = await asyncio.wait(set(getters), timeout=max(0.01, wake - now),
                                                     return_when=asyncio.FIRST_COMPLETED)
                        hit = await take(done) if done else None
                        if hit:
                            return await got_it(hit)
                        if done and not getters:                 # every try ended in an error - the next one soon
                            next_try = min(next_try, monotonic() + 1.0)
                finally:
                    for task in getters:
                        task.cancel()

            async def voice_trouble(ok: bool, since: float | None = None) -> None:
                """05.12 (owner): «если голоса нет больше минуты — тогда пишется, что неполадки» - one line, it goes
                when the voice is back. No text of the answer is ever shown."""
                if ok:
                    if getattr(self, "_trouble_shown", False):
                        self._trouble_shown = False
                        await self._send_quiet({"type": "voice_trouble", "on": False})
                        await self._send_quiet({"type": "tool", "text": "Голос вернулся — строка «Неполадки» убрана"})
                    return
                if not getattr(self, "_trouble_shown", False):
                    self._trouble_shown = True
                    await self._send_quiet({"type": "voice_trouble", "on": True})
                    await self._send_quiet({"type": "tool", "text": "Голоса нет больше минуты — на экране «Неполадки "
                                                                    "со звуком»; голос прошу дальше"})

            try:
                while True:
                    item = await voices.get()
                    if item is None:
                        break
                    phrase, out, t0 = item
                    if turn_id != self._active_turn_id:
                        return
                    # 05.12 (owner: «убрать нахуй это окно вообще», «никогда не замолкал»): no text on the screen;
                    # a phrase whose voice is late is asked again in parallel, the first sound plays
                    q, first_sound, why = await get_sound(phrase, out, t0)
                    while True:
                        if first_sound is None:                  # he interrupted / the talk closed
                            return
                        result = await play(phrase, q, first_sound)
                        if result in ("stop", "played"):
                            if result == "stop":
                                return
                            break
                        # the voice broke before its first sound reached him - the phrase is asked again
                        fresh: asyncio.Queue = asyncio.Queue()
                        makers.append(asyncio.create_task(make_voice_fresh(phrase, fresh)))
                        q, first_sound, why = await get_sound(phrase, fresh, monotonic())
                await producer
                await dispatcher
                # 08.11: the answer was shortened - the history keeps only what he actually said
                said = " ".join(p[2] for p in spoken_turn["phrases"]).strip()
                # 12.11: the clichés cut on the server were never meant to be said - they are not «unsaid»
                full = gpt_clean(to_spoken(meta.get("reply") or "")) or to_spoken(meta.get("reply") or "")
                self._last_said = said or full
                self._trace(f"said #{turn_id}", said or full)
                if (meta.get("cut_all") and fixed is None and not proactive and turn_id == self._active_turn_id
                        and not self._closed and getattr(self, "_retry_of", None) != transcript):
                    self._retry_of = transcript
                    self._retry_note = ("ТВОЙ ПРОШЛЫЙ ОТВЕТ НА ЭТОТ ВОПРОС НЕ ПРОЗВУЧАЛ: в нём были числа не метками "
                                        "или слово «машина». Ответь на тот же вопрос снова: каждое число — только меткой "
                                        "из списка, слово «машина» не говори.")
                    await self._send_quiet({"type": "tool", "text": "Ответ целиком вырезан (свои числа) — мозг "
                                                                    "отвечает заново, с метками"})
                    asyncio.create_task(self._answer_again(transcript, language, turn_id, asyncio.current_task()))
                if said or full:
                    self._dialog.append(("ты", said or full))
                # 13.11 (owner's board): weather and time were at hand, but he said only «Сейчас гляну»
                # (the news needed a search) and the news never came - what was not said goes into the next
                # telling, with the news
                now_items, self._now_items = self._now_items, []
                if now_items and fixed is not None:
                    now_items = []
                missed = [f for f in now_items if not _was_said(f.get("text") or "", said or full)]
                if missed and not (said and full and len(full) > len(said) + 20):
                    self._trace("data not said - told next", ", ".join(f["kind"] for f in missed))
                    self._found.extend({**f, "now": False, "asked": self.persona_owner} for f in missed)
                    asyncio.create_task(self._tell_found_when_quiet())
                if fixed is not None:
                    said = full = ""
                if said and full and len(full) > len(said) + 20:
                    orchestrator.note_interrupted(session_id=self.session_id, user_id=self.user_id,
                                                  language=language, question=transcript, spoken=said,
                                                  cut_off=False)
            finally:
                for task in (producer, dispatcher, *makers):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(producer, dispatcher, *makers, return_exceptions=True)

            if meta.get("user_id"):
                self.user_id = meta["user_id"]
            if meta.get("session_id"):
                self.session_id = meta["session_id"]
                if getattr(self, "_cost", None) is not None and self._cost.session_id != self.session_id:
                    from telepat.observability import talk_cost
                    talk_cost._METERS[self.session_id] = self._cost
                    self._cost.session_id = self.session_id
            if fixed is None and meta.get("reply"):
                # 05.12 (owner): the board and the talk's history keep what the voice said - the machine's numbers
                said = self._numbers_quiet(web_lookup.strip_marks(meta["reply"]), language)
                if meta.get("machine_said"):
                    said = meta["machine_said"] + " " + said
                if said != meta["reply"]:
                    orchestrator.note_checked_reply(session_id=self.session_id, user_id=self.user_id,
                                                    language=language, written=meta["reply"], checked=said)
                    meta["reply"] = said
            if self.owner and getattr(self, "_cost", None) is not None:
                asyncio.create_task(self._tell_cost())
            if self.owner:                                    # 05.12: the old day left out of his memory
                from telepat.astro import machine_numbers as _mn
                gone = _mn.scrubbed(self.session_id)
                if gone > getattr(self, "_scrub_seen", 0):
                    self._scrub_seen = gone
                    asyncio.create_task(self._send_quiet({"type": "tool", "text": (
                        f"Память: из прошлых бесед не взято фраз старой суточной карты — {gone}")}))
            await self.websocket.send_json({
                # 12.11: the board shows the answer without the cut clichés (what the voice really says)
                "type": "reply", "text": (meta.get("reply") if fixed is not None else
                                          gpt_clean(to_spoken(meta.get("reply") or "")) or to_spoken(meta.get("reply") or "")),
                "user_id": self.user_id,
                "session_id": self.session_id, "intent": meta.get("intent"),
                "avatar_state": meta.get("avatar_state"), "provider": meta.get("provider"),
                # 09.11 (owner): who answered - Sonnet or GPT, and when Sonnet failed and GPT took over
                "model": meta.get("model"), "fallback_from": meta.get("fallback_from"), "route": meta.get("route"),
                "fallback_reason": meta.get("fallback_reason"),
                "language": language, "turn_id": turn_id})
            if started:
                await self.websocket.send_json({"type": "audio_end", "turn_id": turn_id})
            else:
                await self.websocket.send_json({"type": "audio_unavailable",
                                                "reason": "pcm_voice_ru_only" if not voice_ok else "tts_failed",
                                                "turn_id": turn_id})
            timings.update({k: meta[k] for k in ("memory_ms", "first_token_ms", "llm_ms", "memory_late",
                                                 "cached_tokens", "provider") if k in meta})
            timings["total_ms"] = round((monotonic() - heard_at) * 1000)
            await self.websocket.send_json({"type": "timing", "turn_id": turn_id, **timings})
        except asyncio.CancelledError:
            raise
        except ConversationUnavailableError:
            await self._send_turn_error("llm", "conversation_provider_unavailable", turn_id)
        except Exception as exc:
            logger.warning("Spoken response failed: %s", type(exc).__name__)
            await self._send_turn_error("response", type(exc).__name__, turn_id)

    async def _tell_given(self, found: str) -> None:
        """The board: what the brain was given from the calculation this turn - the house now and every moment he named,
        with the real values (the brain sees them as labels)."""
        try:
            from telepat.astro import machine_numbers
            table = self._number_labels()
            now = "Мозгу дано из расчёта: сейчас " + table.get("дом сейчас", "—") + (
                ", " + table["дом сейчас до"] if table.get("дом сейчас до") else "")   # 06.12: «до до» on the board
            lines = [now]
            index = {machine_numbers._norm(k): v for k, v in table.items()}
            for row in (found or "").split("\n")[1:]:           # labels -> values, his words untouched
                lines.append(machine_numbers._LABEL.sub(lambda m: index.get(machine_numbers._norm(m.group(1)),
                                                                            m.group(0)), row))
            await self._send_quiet({"type": "tool", "text": " | ".join(x for x in lines if x)[:600]})
        except Exception as exc:
            logger.warning("Board given failed: %s", type(exc).__name__)

    async def _tell_cost(self) -> None:
        """05.12 (owner): after each answer - what the talk has cost so far and what 10 minutes would cost."""
        try:
            await asyncio.sleep(1.5)                      # OpenRouter counts the answer's dollars a moment later
            await asyncio.sleep(1.5)                      # a cut-off call's dollars are asked by its id
            if self._entry is not None and getattr(self._entry, "cost", None):
                self._cost.chart_usd = float(self._entry.cost or 0)
            await self._send_quiet({"type": "tool", "text": self._cost.line()})
        except Exception as exc:
            logger.warning("Talk cost failed: %s", type(exc).__name__)

    async def _answer_again(self, transcript: str, language: str, turn_id: int, task) -> None:
        """05.12: the whole answer was cut (the brain's own numbers) - once this turn has finished its bookkeeping, the
        same question is answered again, reminded how numbers are said. Nothing new from him in between."""
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        if self._closed or self._active_turn_id != turn_id:
            return
        self._turn_counter += 1
        self._active_turn_id = self._turn_counter
        self._response_task = asyncio.create_task(self._respond_streaming(
            transcript, turn_language=language, turn_id=self._turn_counter, heard_at=monotonic()))

    def _machine_readout(self, transcript: str) -> list[str]:
        """05.12 (owner): «мне точные цифры для сверки» - Влад asked about the hours, the houses, the ascendant, the
        Moon, the lunar day or a moment: the machine's sentences to say first. A visitor hears no numbers (none)."""
        if not self.persona_owner or self._entry is None or getattr(self._entry, "state", "") != "ready" or not transcript:
            return []
        # 05.12 (owner's log 19:42: «зачем машинное он читает? это же в фоне идёт… чтобы не как попугай: машина мне
        # дала»): the machine is never read aloud - its facts are the brain's background, its numbers come only
        # through the labels, in the brain's own sentence
        if os.getenv("TELEPAT_MACHINE_READOUT", "0") != "1":
            return []
        from telepat.astro import day_now
        if not day_now.asks_numbers(transcript):
            return []
        if not self._turn_language().lower().startswith("ru"):
            return []
        try:
            from telepat.astro import day_now
            return day_now.readout(self._entry, transcript)
        except Exception as exc:
            logger.warning("Machine readout failed: %s", type(exc).__name__)
            return []

    @property
    def persona_owner(self) -> bool:
        """05.12 (owner): «на админке — как будто я посетитель»: the avatar talks to him exactly as to a visitor (the
        psychologist, no numbers, no kitchen); his board, test chart and the talk's cost stay his."""
        return bool(getattr(self, "owner", False)) and not getattr(self, "_as_visitor", False)

    def _number_labels(self) -> dict[str, str]:
        """05.12 (owner: «все цифры машинные»): the labels the brain writes instead of numbers, with the machine's
        values; without a chart - only the time now (no number of a sky is said at all)."""
        from telepat.astro import machine_numbers
        # 05.12 (owner: «посетителю без цифр, мне — точные цифры»)
        if self._entry is not None:
            try:
                return self._entry.labels(words=not self.persona_owner)
            except Exception as exc:
                logger.warning("Machine labels failed: %s", type(exc).__name__)
        here = self._here() or OWNER_HOME
        return machine_numbers.labels(None, tz=here.get("tz"), words=not self.persona_owner)

    def _numbers_quiet(self, text: str, language: str, lead: str = "") -> str:
        if not text or not (language or "ru").lower().startswith("ru"):
            return text
        from telepat.astro import machine_numbers
        try:
            return machine_numbers.render(text, self._number_labels(), lead,
                                          no_sky=not self.persona_owner and not getattr(self, "_sky_ok", False),
                                          signs_ok=getattr(self, "_sky_ok", False))[0]
        except Exception as exc:                       # never stops the voice; the text then goes without numbers
            logger.warning("Machine numbers failed: %s", type(exc).__name__)
            return re.sub(r"\[\[[^\]]*\]\]|\d+", "", text)

    async def _numbers(self, text: str, turn_id: int, language: str, lead: str = "") -> str:
        """The piece for the voice: the brain's labels -> the machine's numbers, its own numbers cut out (the board
        says what was cut). Whatever brain wrote it."""
        if not text or not (language or "ru").lower().startswith("ru"):
            return text
        from telepat.astro import machine_numbers
        used: list[str] = []
        try:
            said, notes = machine_numbers.render(text, self._number_labels(), lead, used,
                                                 no_sky=not self.persona_owner and not getattr(self, "_sky_ok", False),
                                                 signs_ok=getattr(self, "_sky_ok", False))
        except Exception as exc:
            logger.warning("Machine numbers failed: %s", type(exc).__name__)
            return re.sub(r"\[\[[^\]]*\]\]|\d+", "", text)
        if used and self.owner:                           # 05.12 (owner): «чтобы всё было видно»
            await self._send_quiet({"type": "tool", "text": "Цифры из расчёта в речи: " + "; ".join(used)[:400]})
        if notes:
            self._cut_turn = turn_id
            self._trace(f"numbers #{turn_id}", "; ".join(notes))
            await self._send_quiet({"type": "tool", "text": "Цифры не от машины: " + "; ".join(notes)})
        return said

    async def _voice_of(self, phrase: str, language: str, out: asyncio.Queue, turn_id: int,
                        client: httpx.AsyncClient | None = None) -> None:
        """The voice of one phrase from Yandex. 23.11 (owner: «верни, как было раньше») - one request on the
        kept-open connection, waited for as long as it takes. 05.12 (Yandex v3: «Too long text» over 250 letters) -
        a longer phrase goes in pieces, one after another, into the same voice."""
        if client is None:
            if self._http is None:
                self._http = httpx.AsyncClient(timeout=45.0)
            client = self._http
        for piece in _voice_pieces(phrase) or [phrase]:
            if getattr(self, "_cost", None) is not None:
                self._cost.said(piece)
            async for chunk in yandex_tts.stream_lpcm(piece, language=language, sample_rate_hertz=PCM_SAMPLE_RATE,
                                                      client=client, pitch_shift=openers.pitch_for(phrase)):
                await out.put(chunk)

    async def _send_turn_error(self, stage: str, message: str, turn_id: int) -> None:
        self._audio_playback_active = False
        self._playback_turn_id = None
        try:
            await self.websocket.send_json({"type": "error", "stage": stage, "message": message, "turn_id": turn_id})
        except Exception:
            pass

    async def _deliver_pcm(self, response, *, language: str, turn_id: int) -> None:
        """Live avatar: plain speech, Ermil PCM 24 kHz sentence by sentence (first words start early)."""
        spoken = to_spoken(response.reply)
        await self.websocket.send_json(
            {
                "type": "reply",
                "text": spoken,
                "user_id": response.user_id,
                "session_id": response.session_id,
                "intent": response.intent,
                "avatar_state": response.avatar_state,
                "provider": response.provider,
                "language": language,
                "turn_id": turn_id,
            }
        )
        if not yandex_tts.configured or not language.lower().startswith("ru"):
            await self.websocket.send_json(
                {"type": "audio_unavailable", "reason": "pcm_voice_ru_only", "turn_id": turn_id}
            )
            return
        started = False
        for sentence in split_sentences(spoken):
            audio = await yandex_tts.synthesize_lpcm(
                sentence, language=language, sample_rate_hertz=PCM_SAMPLE_RATE
            )
            if turn_id != self._active_turn_id:
                return
            if not audio:
                continue
            if not started:
                started = True
                self._audio_playback_active = True
                self._playback_turn_id = turn_id
                await self.websocket.send_json(
                    {
                        "type": "audio_start",
                        "format": "pcm_s16le",
                        "sample_rate": PCM_SAMPLE_RATE,
                        "channels": 1,
                        "provider": yandex_tts.name,
                        "avatar_state": response.avatar_state,
                        "turn_id": turn_id,
                    }
                )
            # ~0.5 s slices keep WebSocket frames small and let the avatar start at once
            step = PCM_SAMPLE_RATE * 2 // 2
            for i in range(0, len(audio), step):
                await self.websocket.send_bytes(audio[i:i + step])
                if self._paid_seconds and self._paid_started is None:
                    await self._start_paid_clock()
        if started:
            await self.websocket.send_json({"type": "audio_end", "turn_id": turn_id})
        else:
            await self.websocket.send_json(
                {"type": "audio_unavailable", "reason": "tts_failed", "turn_id": turn_id}
            )

    async def _respond(
        self,
        transcript: str,
        *,
        turn_language: str | None = None,
        turn_id: int | None = None,
    ) -> None:
        if turn_id is None:
            self._turn_counter += 1
            turn_id = self._turn_counter
            self._active_turn_id = turn_id

        language = turn_language or self._turn_language()
        try:
            await self.websocket.send_json(
                {
                    "type": "transcript",
                    "text": transcript,
                    "final": True,
                    "language": language,
                    "turn_id": turn_id,
                }
            )
            await self.websocket.send_json(
                {
                    "type": "state",
                    "state": "thinking",
                    "turn_id": turn_id,
                }
            )

            response = await orchestrator.handle_chat(
                ChatRequest(
                    message=transcript,
                    user_id=self.user_id,
                    session_id=self.session_id,
                    language=language,
                    request_id=(
                        f"voice-{self._connection_id}-{turn_id}"
                    ),
                    metadata=(
                        {"spoken": True, "channel": "live-avatar"}
                        if self.audio_mode == "pcm"
                        else {}
                    ),
                )
            )
            if turn_id != self._active_turn_id:
                return

            self.user_id = response.user_id
            self.session_id = response.session_id

            if self.audio_mode == "pcm":
                await self._deliver_pcm(response, language=language, turn_id=turn_id)
                return

            await self.websocket.send_json(
                {
                    "type": "reply",
                    "text": response.reply,
                    "user_id": response.user_id,
                    "session_id": response.session_id,
                    "intent": response.intent,
                    "avatar_state": response.avatar_state,
                    "provider": response.provider,
                    "language": language,
                    "turn_id": turn_id,
                }
            )

            audio, tts_provider = await tts_router.synthesize(
                response.reply,
                language=language,
            )
            if turn_id != self._active_turn_id:
                return
            if not audio:
                await self.websocket.send_json(
                    {
                        "type": "audio_unavailable",
                        "reason": "tts_not_configured_or_failed",
                        "turn_id": turn_id,
                    }
                )
                return

            if avatar_service.configured:
                try:
                    avatar_result = await asyncio.wait_for(
                        avatar_service.render(
                            audio=audio,
                            request=AvatarRenderRequest(
                                turn_id=turn_id,
                                state=response.avatar_state,
                                user_id=response.user_id,
                                session_id=response.session_id,
                                metadata={
                                    "intent": response.intent,
                                    "language": language,
                                },
                            ),
                        ),
                        timeout=self.avatar_render_timeout_seconds,
                    )
                except Exception as exc:
                    avatar_result = None
                    logger.warning(
                        "Avatar render unavailable: %s",
                        type(exc).__name__,
                    )
                    try:
                        await self.websocket.send_json(
                            {
                                "type": "avatar_unavailable",
                                "reason": type(exc).__name__,
                                "turn_id": turn_id,
                            }
                        )
                    except Exception:
                        pass

                if turn_id != self._active_turn_id:
                    return

                if avatar_result is not None:
                    await self.websocket.send_json(
                        {
                            "type": "avatar_start",
                            "turn_id": turn_id,
                            "media_type": avatar_result.media_type,
                            "engine": avatar_result.engine,
                            "latency_ms": avatar_result.latency_ms,
                        }
                    )
                    await self.websocket.send_bytes(avatar_result.data)
                    await self.websocket.send_json(
                        {
                            "type": "avatar_end",
                            "turn_id": turn_id,
                        }
                    )

            self._audio_playback_active = True
            self._playback_turn_id = turn_id
            await self.websocket.send_json(
                {
                    "type": "audio_start",
                    "format": "mp3",
                    "provider": tts_provider,
                    "avatar_state": response.avatar_state,
                    "turn_id": turn_id,
                }
            )
            await self.websocket.send_bytes(audio)
            await self.websocket.send_json(
                {
                    "type": "audio_end",
                    "turn_id": turn_id,
                }
            )

        except asyncio.CancelledError:
            raise
        except ConversationUnavailableError:
            self._audio_playback_active = False
            self._playback_turn_id = None
            try:
                await self.websocket.send_json(
                    {
                        "type": "error",
                        "stage": "llm",
                        "message": "conversation_provider_unavailable",
                        "turn_id": turn_id,
                    }
                )
            except Exception:
                pass
        except Exception as exc:
            self._audio_playback_active = False
            self._playback_turn_id = None
            logger.warning(
                "Voice response failed: %s",
                type(exc).__name__,
            )
            try:
                await self.websocket.send_json(
                    {
                        "type": "error",
                        "stage": "response",
                        "message": type(exc).__name__,
                        "turn_id": turn_id,
                    }
                )
            except Exception:
                pass


async def _close_quietly(source) -> None:
    try:
        await source.aclose()
    except BaseException:
        pass


async def _close_later(client, delay: float = 60.0) -> None:
    """A dropped connection is closed a minute later (other phrases may still be reading from it)."""
    try:
        await asyncio.sleep(delay)
        await client.aclose()
    except BaseException:
        pass
