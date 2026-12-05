"""05.12 (owner): «прикинь, сколько стоит 10-минутный разговор с картой — голос, OpenRouter, Anam, сервер — и как это
отразится на конечной цене». The cost of one live talk, counted while it goes and shown on Влад's board.

What is measured, and how:
- OpenRouter (Sonnet - the answers, the background psychologist, the summaries): the key's own spend counter
  (openrouter.ai/api/v1/key) at the start of the talk and after each answer - the exact dollars, every call included.
- Groq (Qwen, GPT): the tokens each answer reports × the tariff below (a second Qwen that lost the race and was
  cut off reports nothing - so Groq is «≈»).
- Yandex voice: SpeechKit v3 bills a request of up to 250 letters; letters said ÷ 250, rounded up per phrase.
- Speech recognition (Deepgram Nova-3), the face (Anam), the server (Modal): the minutes of the talk × the tariff.
- The entry chart: the reader's own dollars (chart.cost), once per talk.
Every tariff can be changed without a release (TELEPAT_PRICE_*). Defaults: the price pages as of 05.12.2026.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import time

import httpx


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


# USD per one million tokens on Groq (groq.com/pricing; Qwen-27B preview, GPT-OSS-120B after 01.12.2026)
GROQ = {"qwen/qwen3.6-27b": (_f("TELEPAT_PRICE_QWEN_IN", 0.80), _f("TELEPAT_PRICE_QWEN_OUT", 4.00)),
        "openai/gpt-oss-120b": (_f("TELEPAT_PRICE_GPT_IN", 0.33), _f("TELEPAT_PRICE_GPT_OUT", 0.71))}
YANDEX_RUB_PER_REQUEST = _f("TELEPAT_PRICE_YANDEX_REQUEST_RUB", 0.16)     # SpeechKit API v3, up to 250 letters
DEEPGRAM_USD_PER_MIN = _f("TELEPAT_PRICE_DEEPGRAM_MIN", 0.0048)          # Nova-3 streaming, pay as you go
ANAM_USD_PER_MIN = _f("TELEPAT_PRICE_ANAM_MIN", 49 / 250)                # Explorer: $49 for 250 minutes
SERVER_USD_PER_HOUR = _f("TELEPAT_PRICE_SERVER_HOUR", 0.065)             # Modal: 1 CPU + 2 GiB
USD_RUB = _f("TELEPAT_USD_RUB", 80.0)                                    # the CBR rate replaces it when known
TALK_PRICE_RUB = _f("TELEPAT_PRICE_TALK_RUB", 500)                       # what a visitor pays for 10 minutes

_TOKENS: dict[str, dict[str, list[int]]] = {}      # session -> model -> [input, cached, output]


def note_tokens(session_id: str, model: str, usage) -> None:
    """Called by the usage registry for every answer of a brain (no text is kept, only the numbers)."""
    if not session_id or model not in GROQ:
        return
    row = _TOKENS.setdefault(session_id, {}).setdefault(model, [0, 0, 0])
    row[0] += max(0, int(getattr(usage, "input_tokens", 0) or 0))
    row[1] += max(0, int(getattr(usage, "cached_input_tokens", 0) or 0))
    row[2] += max(0, int(getattr(usage, "output_tokens", 0) or 0) + int(getattr(usage, "thought_tokens", 0) or 0))


async def openrouter_spent() -> float | None:
    """The key's total spend so far, in dollars (None if it could not be read)."""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.get("https://openrouter.ai/api/v1/key", headers={"Authorization": "Bearer " + key})
        data = (r.json() or {}).get("data") or {}
        return float(data.get("usage")) if r.status_code == 200 and data.get("usage") is not None else None
    except Exception:
        return None


async def usd_rub() -> float:
    try:
        from telepat.llm import world
        data = world._cached("cbr", 6 * 3600)
        if not data:
            async with httpx.AsyncClient(timeout=6.0) as client:
                r = await client.get("https://www.cbr-xml-daily.ru/daily_json.js")
            data = world._keep("cbr", r.json())
        return float(data["Valute"]["USD"]["Value"])
    except Exception:
        return USD_RUB


class TalkCost:
    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.started = time.monotonic()
        self.yandex_requests = 0
        self.openrouter_start: float | None = None
        self.openrouter_now: float | None = None
        self.chart_usd = 0.0
        self.rate = USD_RUB
        self._task: asyncio.Task | None = None

    async def begin(self) -> None:
        self.openrouter_start = await openrouter_spent()
        self.openrouter_now = self.openrouter_start
        self.rate = await usd_rub()

    def said(self, phrase: str) -> None:
        self.yandex_requests += max(1, math.ceil(len(phrase or "") / 250))

    async def refresh(self) -> None:
        now = await openrouter_spent()
        if now is not None:
            self.openrouter_now = now

    def parts(self) -> dict:
        minutes = (time.monotonic() - self.started) / 60
        groq = 0.0
        for model, (i, c, o) in (_TOKENS.get(self.session_id) or {}).items():
            pin, pout = GROQ[model]
            groq += ((i + c * 0.5) * pin + o * pout) / 1_000_000
        openrouter = (max(0.0, self.openrouter_now - self.openrouter_start)
                      if self.openrouter_start is not None and self.openrouter_now is not None else None)
        return {"minutes": minutes, "openrouter": openrouter, "groq": groq,
                "yandex_rub": self.yandex_requests * YANDEX_RUB_PER_REQUEST,
                "deepgram": minutes * DEEPGRAM_USD_PER_MIN, "anam": minutes * ANAM_USD_PER_MIN,
                "server": minutes / 60 * SERVER_USD_PER_HOUR, "chart": self.chart_usd}

    def line(self) -> str:
        p = self.parts()
        usd = (p["openrouter"] or 0.0) + p["groq"] + p["deepgram"] + p["anam"] + p["server"]
        talk_rub = usd * self.rate + p["yandex_rub"]
        total_rub = talk_rub + p["chart"] * self.rate
        m = max(p["minutes"], 0.5)
        ten = talk_rub / m * 10 + p["chart"] * self.rate
        rub = lambda x: (f"{x:.1f}".replace(".", ",")) + " ₽"
        r = lambda usd_: rub(usd_ * self.rate)
        return (f"Цена разговора за {rub(p['minutes'])[:-2]} мин: Сонет и всё в OpenRouter "
                + (r(p["openrouter"]) if p["openrouter"] is not None else "не прочитан")
                + f" · Квин и GPT ≈ {r(p['groq'])} · голос Яндекса {rub(p['yandex_rub'])} ({self.yandex_requests} запросов)"
                + f" · распознавание {r(p['deepgram'])} · лицо Anam {r(p['anam'])} · сервер {r(p['server'])}"
                + (f" · карта {r(p['chart'])}" if p["chart"] else "")
                + f" — всего {total_rub:.0f} ₽. За 10 минут в этом темпе ≈ {ten:.0f} ₽ из {TALK_PRICE_RUB:.0f} ₽ "
                + f"(доллар {rub(self.rate)[:-2]} ₽)")
