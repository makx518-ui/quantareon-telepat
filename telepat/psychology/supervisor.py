"""24.11 (owner: «сделать из него полноценного психолога»): the background psychologist.

The avatar answers fast (low reasoning) - it has no time to think deeply about the person. This reader does it in the
background every few of his turns: it reads the whole talk slowly (and the chart's psychological portrait) and leaves
the avatar short working notes - the theme under his words, his feelings, what repeats, how he protects himself,
what he needs now, the next step and what to avoid. The avatar sees them before its next answers (prompt.py).
"""
from __future__ import annotations

import logging
import os
import re

import httpx

from telepat.config.prompt_loader import load_prompt

logger = logging.getLogger(__name__)

OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"
MODEL = os.getenv("TELEPAT_PSY_MODEL", "anthropic/claude-sonnet-5.5")
EFFORT = os.getenv("TELEPAT_PSY_EFFORT", "medium")
MAX_TOKENS = int(os.getenv("TELEPAT_PSY_MAX_TOKENS", "2500"))
TIMEOUT = float(os.getenv("TELEPAT_PSY_TIMEOUT", "60"))


def enabled() -> bool:
    return os.getenv("TELEPAT_PSY", "1") != "0" and bool(os.getenv("OPENROUTER_API_KEY", "").strip())


def section(notes: str, title: str) -> str:
    """One section of the chart reader's notes by its title («ПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ…»)."""
    m = re.search(r"^## [^\n]*" + re.escape(title) + r"[^\n]*\n(.*?)(?=^## |\Z)", notes or "", flags=re.M | re.S)
    return m.group(1).strip()[:3000] if m else ""


def transcript(dialog: list[tuple[str, str]]) -> str:
    return "\n".join(("Он: " if who == "он" else "Аватар: ") + text for who, text in dialog if text)


async def read(dialog: list[tuple[str, str]], portrait: str = "", before: str = "") -> str:
    """Short notes for the avatar, or "" (never raises: the talk goes on without them)."""
    if not enabled() or not dialog:
        return ""
    user = ("РАЗГОВОР ДО ЭТОЙ МИНУТЫ:\n" + transcript(dialog)
            + ("\n\nПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ ПО КАРТЕ ЕГО ВХОДА (фон, гипотезы):\n" + portrait if portrait else "")
            + ("\n\nТВОИ ПРОШЛЫЕ ЗАМЕТКИ (обнови их по новому):\n" + before if before else ""))
    body = {"model": MODEL, "max_tokens": MAX_TOKENS, "temperature": 0.4,
            "reasoning": {"effort": EFFORT},
            "messages": [{"role": "system", "content": load_prompt("psy_notes.md")},
                         {"role": "user", "content": user}]}
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
               "X-Title": "Quantareon background psychologist", "HTTP-Referer": "https://quantareon.com"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(OPENROUTER, headers=headers, json=body)
        r.raise_for_status()
        text = ((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return text.strip()[:2500]
    except Exception as exc:
        logger.warning("Background psychologist failed: %s", type(exc).__name__)
        return ""
