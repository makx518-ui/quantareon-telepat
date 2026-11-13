"""09.11 (owner): the live avatar keeps the thread of a long talk.

The model sees only the last 10 lines of the talk word for word. Everything earlier is kept as a
short summary «о чём говорим» - what was discussed, what matters to him, what was decided, what is
still open. A fast model on Groq refreshes it in the background every couple of exchanges, so it
never holds up the answer. Costs fractions of a kopeck per refresh.
"""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)

VISIBLE_LINES = 10          # what the model sees word for word (telepat/llm/prompt.py)
START_AFTER = int(os.getenv("TELEPAT_TALK_SUMMARY_START", "6"))      # the 6th exchange: lines start leaving the view
EVERY = int(os.getenv("TELEPAT_TALK_SUMMARY_EVERY", "2"))            # refresh every N exchanges
MODEL = os.getenv("TELEPAT_TALK_SUMMARY_MODEL", "openai/gpt-oss-120b")
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"

_PROMPT = (
    "Ты ведёшь короткую выжимку живого голосового разговора, чтобы собеседник-аватар не потерял нить. "
    "Тебе дают прежнюю выжимку (если есть) и более ранние реплики разговора. Напиши новую выжимку: "
    "3–6 коротких предложений, простым языком. О чём говорили и к чему пришли; что важно человеку — "
    "факты о нём, его чувства, решения; что осталось открытым или недосказанным. Только то, что есть "
    "в тексте, ничего не выдумывай. Без вступлений и списков — просто текст выжимки."
)


_PAST_PROMPT = (
    "Это закончившийся разговор голосового аватара с человеком. Напиши память аватара о нём: 3–6 коротких "
    "предложений, простым языком, от третьего лица («Влад рассказал…», «аватар объяснил…»). Что человек "
    "рассказал и чего хотел; о чём договорились и что выяснили; что аватар уже успел сообщить — только суть, "
    "своими словами, без цитат и без его фраз. Про небо и планеты называй только тему (например: «аватар "
    "рассказал о сегодняшнем небе и ближайших разворотах планет»), без самих положений, дат и времени — "
    "точное небо у аватара всегда есть в расчёте. «Кераконин», «Кираконин» и похожее — это Керикион, "
    "астрологический движок аватара. Ничего не выдумывай. Без вступлений и списков — просто текст."
)


async def past_talk(previous: str, lines: list[tuple[str, str]]) -> str | None:
    """12.11 (owner's test): a new talk in the same tab - the last talk retold as a memory, not word for
    word: Qwen copied its old answers from the verbatim lines."""
    return await refresh(previous, lines, prompt=_PAST_PROMPT)


def due(exchanges: int) -> bool:
    """Is it time to refresh? (older lines have left the visible part of the talk)"""
    return exchanges >= START_AFTER and (exchanges - START_AFTER) % EVERY == 0


async def refresh(previous: str, older_lines: list[tuple[str, str]], *, prompt: str = _PROMPT) -> str | None:
    """A new summary from the previous one and the lines the model no longer sees."""
    key = os.getenv("GROQ_API_KEY")
    if not key or not older_lines:
        return None
    talk = "\n".join(("Человек: " if role == "user" else "Аватар: ") + text.strip()[:800]
                     for role, text in older_lines[-50:])
    user = (f"Прежняя выжимка: {previous.strip()}\n\n" if previous.strip() else "") + \
        f"Ранние реплики разговора:\n{talk}\n\nНовая выжимка:"
    payload = {
        "model": MODEL,
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": user}],
        "temperature": 0.2,
        "max_completion_tokens": 700,
    }
    if "gpt-oss" in MODEL:
        payload["reasoning_effort"] = "low"
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(ENDPOINT, json=payload, headers={"Authorization": f"Bearer {key}"})
            response.raise_for_status()
            text = (response.json()["choices"][0]["message"].get("content") or "").strip()
    except Exception as exc:
        logger.warning("Talk summary failed: %s", type(exc).__name__)
        return None
    return text[:1500] or None
