"""12.11 (owner): the live avatar can look something up on the internet - without stopping the talk.

How it works:
1. Sonnet, when it needs fresh facts (with Влад on tests - only when he asks), answers at once as a person
   and puts a hidden mark at the end of its answer: [[найти: короткий запрос]]. The voice never says it.
2. The server sends the request to Perplexity (through the OpenRouter key we already have) in the
   background; the talk goes on.
3. What is found is given to the avatar for its next answer; if both are silent, the avatar goes on by
   itself («Кстати, по декабрю…» with Влад; with visitors it just weaves it in, no «я поискал»).
One look-up costs about half a rouble.
"""

from __future__ import annotations

import logging
import os
import re

import httpx

logger = logging.getLogger(__name__)

MODEL = os.getenv("TELEPAT_WEB_MODEL", "perplexity/sonar")
TIMEOUT = float(os.getenv("TELEPAT_WEB_TIMEOUT", "20"))
_MARK = re.compile(r"\[\[\s*(найти|поиск|найди|небо|погода|время|курсы|курс)\s*:\s*(.*?)\s*\]\]", re.S | re.I)
# 12.11 (owner): besides the internet and the sky - exact weather, time and rates (world.py)
_KIND = {"небо": "sky", "погода": "weather", "время": "time", "курс": "rate", "курсы": "rate"}


def strip_marks(text: str) -> str:
    """The text without hidden marks (and without a mark left unfinished at its end)."""
    text = _MARK.sub("", text or "")
    cut = text.find("[[")
    if cut >= 0 and "]]" not in text[cut:]:
        text = text[:cut]
    return re.sub(r"[ \t]{2,}", " ", text).strip() if text.strip() else ""


def take_marks(buf: str) -> tuple[str, list[tuple[str, str]]]:
    """Finished marks are taken out of the text being written; their (kind, request) are returned:
    kind «web» - the internet, «sky» - our own sky calculation (12.11)."""
    found = [(_KIND.get(m.group(1).lower(), "web"), m.group(2).strip())
             for m in _MARK.finditer(buf or "")
             if m.group(2).strip() or m.group(1).lower() in ("погода", "время", "курс", "курсы")]
    # 14.11 (owner's test): «Сделал он, нет?» about the entry chart -> a web search «статус обработки карты
    # входа Сонетом» and «Сейчас гляну» twice. The chart is never on the internet: the mark is dropped.
    found = [(k, q) for k, q in found if not (k == "web" and _ABOUT_CHART.search(q))]
    return (_MARK.sub("", buf) if _MARK.search(buf or "") else buf), found


_ABOUT_CHART = re.compile(r"карт\w* вход|сонет|квантареон", re.I)


def safe_length(buf: str) -> int:
    """How much of the text can already be spoken: not a mark that has begun but not ended yet."""
    # 05.12 (owner's log 19:42: one 600-letter piece, Yandex «Too long text», the text window): a finished label
    # ([[вход]], [[дом 1]]) stays in the text till the voice - only a mark still being written holds the cut
    cut = buf.rfind("[[")
    if cut >= 0 and "]]" not in buf[cut:]:
        return cut
    return len(buf) - 1 if buf.endswith("[") else len(buf)


def _today() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from telepat.llm.world import day_words
    return day_words(datetime.now(ZoneInfo("Europe/Samara")).date())


async def look_up(query: str, session_id: str | None = None) -> str | None:
    """Fresh facts on the request, in Russian, a few short points (or None if nothing / failed)."""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key or not (query or "").strip():
        return None
    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": (
                "Ты помогаешь собеседнику-аватару: найди в интернете самые свежие сведения по запросу и ответь "
                "по-русски, коротко: три-пять главных фактов простыми словами. Сегодня " + _today() + ". У "
                "каждого факта укажи, когда это было (число и месяц); старое, если есть свежее, не бери. Без "
                "ссылок, без сносок вида [1], без вступлений. Если надёжного ничего нет — ответь одним словом: НЕТ.")},
            {"role": "user", "content": query.strip()[:300]},
        ],
        "max_tokens": 450,
        "temperature": 0.2,
    }
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.post(
                "https://openrouter.ai/api/v1/chat/completions", json=payload,
                headers={"Authorization": f"Bearer {key}", "X-Title": "Quantareon live avatar",
                         "HTTP-Referer": "https://quantareon.com"})
            response.raise_for_status()
            data = response.json()
            try:                                # 05.12 (owner): the talk's cost on his board
                from telepat.observability import talk_cost
                talk_cost.later(session_id, data.get("id"))
            except Exception:
                pass
            text = (data["choices"][0]["message"].get("content") or "").strip()
    except Exception as exc:
        logger.warning("Web look-up failed: %s", type(exc).__name__)
        return None
    text = re.sub(r"\[\d+\]", "", text).strip()          # footnote numbers are not spoken
    text = text.replace("**", "").replace("__", "")      # 12.11: no markdown bold in what is retold
    if not text or text.upper().startswith("НЕТ"):
        return None
    return text[:1500]


# 29.11 (owner): «интернет только по запросу пользователя» - a mark runs only when his own words asked for it
_ASK_WEB = re.compile(r"найд|поищ|ищи|поиск|интернет|загугл|погугл|новост|узнай|выясн", re.I)


def asked_for(kind: str, his_words: str) -> bool:
    """Did his words ask for this kind of look-up? The sky is ours (no internet) and always allowed."""
    if kind == "sky":
        return True
    from telepat.llm import world
    t = his_words or ""
    if kind == "weather":
        return bool(world._WEATHER_WORDS.search(t))
    if kind == "time":
        return bool(world._TIME_WORDS.search(t))
    if kind == "rate":
        return bool(world._RATE_WORDS.search(t))
    return bool(_ASK_WEB.search(t))

