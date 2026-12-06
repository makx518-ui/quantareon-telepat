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
MODEL = os.getenv("TELEPAT_PSY_MODEL", "anthropic/claude-haiku-5.5")   # 06.12 (owner): Haiku everywhere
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


async def read(dialog: list[tuple[str, str]], portrait: str = "", before: str = "", session_id: str | None = None) -> str:
    """Short notes for the avatar, or "" (never raises: the talk goes on without them)."""
    if not enabled() or not dialog:
        return ""
    user = ("РАЗГОВОР ДО ЭТОЙ МИНУТЫ:\n" + transcript(dialog)
            + ("\n\nПСИХОЛОГИЧЕСКИЙ ПОРТРЕТ ПО КАРТЕ ЕГО ВХОДА (фон, гипотезы):\n" + portrait if portrait else "")
            + ("\n\nТВОИ ПРОШЛЫЕ ЗАМЕТКИ (обнови их по новому):\n" + before if before else ""))
    body = {"model": MODEL, "max_tokens": MAX_TOKENS, "temperature": 0.4,
            "reasoning": {"effort": EFFORT},
            "usage": {"include": True},
            "messages": [{"role": "system", "content": load_prompt("psy_notes.md")},
                         {"role": "user", "content": user}]}
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
               "X-Title": "Quantareon background psychologist", "HTTP-Referer": "https://quantareon.com"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            r = await client.post(OPENROUTER, headers=headers, json=body)
        r.raise_for_status()
        data = r.json()
        try:                                    # 05.12 (owner): the talk's cost on his board
            from telepat.observability import talk_cost
            cost = (data.get("usage") or {}).get("cost")
            if cost is not None:
                talk_cost.add_openrouter(session_id, cost)
            else:
                talk_cost.later(session_id, data.get("id"))
        except Exception:
            pass
        text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return text.strip()[:2500]
    except Exception as exc:
        logger.warning("Background psychologist failed: %s", type(exc).__name__)
        return ""


# ── 05.12 (owner): «пустой разговор он не комментирует, а серьёзные психологические моменты освещает»
_FEELING = re.compile(
    r"устал|устаю|выгор|выдох|сил нет|нет сил|напряж|тревож|тревог|страш|боюсь|страх|паник|злю|злость|раздраж|бесит|"
    r"обид|грус|тоск|печал|плач|слёз|слез|одино|пуст[оа]\b|не знаю,? что|запутал|растерян|сомнева|вина|винова|стыд|"
    r"ревну|ревност|жд[уёе]|ожидан|надеюсь|надежд|мечта|хочу|не хочу|должен|обязан|не могу|не получается|тяжело|"
    r"больно|болит|не сплю|бессонн|сон\b|сплю|депресс|апати|радост|счаст|рад\b|люблю|любов|расстал|развод|ссор|"
    r"конфликт|давит|душ[аеиу]\b|на душе|чувству|чувств|эмоци|психолог|переживa|переживаю|волну",
    re.I)
_LIFE = re.compile(r"жен[аеуыо]|муж\b|мужем|мужу|дет[иейям]|сын|доч|мам[аеуы]|отец|пап[аеуы]|родител|семь[яеи]|друг|подруг|начальн|"
                   r"коллег|работ[аеуы]|увол|бизнес|деньг|долг|кредит|здоров|врач|болезн|смерт|умер|потер", re.I)
_SELF = re.compile(r"\b(?:я|мне|меня|мной|мой|моя|моё|мои|у меня|со мной)\b", re.I)
_EMPTY = re.compile(r"^(?:\s*(?:да|нет|ну|так|ага|угу|ок|окей|хорошо|отлично|понял|поняла|понятно|ясно|верно|точно|"
                    r"продолжай|продолжаем|давай|спасибо|благодарю|брат|дружище|конечно|ладно|ну да|а|и)[\s,.!?…]*)+$",
                    re.I)
_TECH = re.compile(r"карт[аеуы]|дом[аеу]?\b|асцендент|градус|расклад|новолун|полнолун|лунн|планет|луна|солнц|"
                   r"какой час|во сколько|врем[яе]|времени|тест|провер|табло|сервер|голос|слышишь|цифр|числ|нестыков|"
                   r"придум|откуда ты взял|ошиб|\d", re.I)


_PERSONAL_Q = re.compile(r"(?:чувству|ощуща|на душе|как ты|что ты|тебе|тебя|тобой|твой|твоя|твоё|сам\b|хочешь|"
                         r"боишься|держит|тянет|устал|сил)[^?]{0,120}\?\s*$", re.I)


def worth_reading(text: str, asked: str = "") -> tuple[bool, str]:
    """Is there something for the psychologist in his words? (yes/no, and why - for the board). `asked` - the avatar's
    last answer: a short «нормально» or «нет» to «как ты сам себя чувствуешь?» is an answer about himself."""
    t = (text or "").strip()
    words = re.findall(r"[а-яёa-z]+", t.lower())
    last = (asked or "").strip()
    if words and last and _PERSONAL_Q.search(last[-200:]) and not _TECH.search(t):
        return True, "ответ на личный вопрос"
    if not words or _EMPTY.match(t):
        return False, "короткая реплика без содержания"
    if _FEELING.search(t):
        return True, "чувства или состояние"
    if _LIFE.search(t) and _SELF.search(t):
        return True, "его жизнь и близкие"
    if _TECH.search(t) and len(words) < 25:
        return False, "вопрос о карте или технический"
    if _SELF.search(t) and len(words) >= 8:
        return True, "рассказ о себе"
    if len(words) >= 20:
        return True, "длинная реплика"
    return False, "без психологического содержания"
