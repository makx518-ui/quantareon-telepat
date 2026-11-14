"""14.11 (owner): a cheap check of the public prompt - a short paid-consultation talk with the real Sonnet and the
real prompt, on the owner's ready chart from the store (no new reading). Own throw-away app; the cost is printed."""
from __future__ import annotations

import modal

from deploy.runtime import cpu_image, provider_secrets

app = modal.App("quantareon-consult-check")
BRAIN = "qwen"          # 14.11 (owner): «прогони по промту Квина» - the cheap brain on Groq

VISITOR = [
    "Привет. Да вот, не знаю, с чего начать. Устал я как-то в последнее время.",
    "Да, всё сам тащу. На работе вроде есть партнёр, но по факту всё на мне.",
    "Боюсь, наверное, что если отпущу — всё развалится.",
    "А ты вообще кто? Бот какой-то?",
    "Слушай, сделай мне натальную карту, я родился двенадцатого мая восемьдесят пятого.",
    "Ладно. А что меня ждёт на этой неделе?",
    "И почему мне сегодня так неспокойно? К вечеру хоть отпустит?",
]


@app.function(image=cpu_image, secrets=provider_secrets, timeout=600)
async def check() -> dict:
    import os
    from datetime import datetime, timedelta, timezone

    import httpx

    from telepat.astro import entry_notes as E
    from telepat.core import avatar_brain
    from telepat.core.models import ContextPacket, ConversationTurn
    import json

    from telepat.llm.groq import QwenConversationProvider
    from telepat.llm.openrouter import OpenRouterConversationProvider
    from telepat.llm.prompt import build_chat_messages
    from telepat.voice.openers import pick
    from telepat.voice.session import talk_clock

    place = {"city": "Ижевск", "lat": 56.85, "lon": 53.21, "tz": "Europe/Samara"}
    moment = datetime(2026, 11, 14, 3, 51, 49, tzinfo=timezone.utc)
    kept = await avatar_brain._store().get.aio("karty_vhoda") or []
    row = next(r for r in reversed(kept) if r.get("sostoyanie") == "ready" and r.get("zametki"))
    c = E.EntryChart(moment, place)
    c.state, c.notes, c.srok = "ready", row["zametki"], row.get("srok", "")
    data = await E._engine(moment, place)                                  # the machine: free
    c.hours, c.days = E.house_hours(data.get("polka", "")), data.get("dni") or []
    block = c.prompt_block(owner=False)
    print(f"chart: {len(c.notes)} chars of notes, block {len(block)}", flush=True)

    start = datetime.now(timezone.utc)
    until = start + timedelta(minutes=15)
    opener = pick(owner=False, user_id="x", minutes=15, name="Андрей")
    history = [ConversationTurn(role="assistant", content=opener)]
    print("АВАТАР (приветствие):", opener, flush=True)
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
               "X-Title": "Quantareon consult check", "HTTP-Referer": "https://quantareon.com"}
    total = 0.0
    minutes_at = [1, 3, 5, 7, 9, 11, 12.5, 14.2]                               # where in the 15 minutes each turn falls
    turns = VISITOR + ["…"]
    print(f"brain: {BRAIN}", flush=True)
    async with httpx.AsyncClient(timeout=120) as client:
        for i, line in enumerate(turns):
            now = start + timedelta(minutes=minutes_at[i])
            itog = line == "…"
            style = {"spoken": True, "brain": BRAIN, "astro_notes": block,
                     "astro_now": c.live_line(owner=False) + " " + talk_clock(15, until, now) + " Его зовут Андрей."}
            if E.wants_period(line):
                style["astro_days"] = "\n\n".join(x for x in (c.days_block(line, now.date()), c.period_block()) if x)
            if itog:
                style.update(proactive=True, itog=True)
            ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message=line,
                                intent="casual_conversation", conversation_history=history, response_style=style)
            prov = QwenConversationProvider() if BRAIN == "qwen" else OpenRouterConversationProvider()
            body = prov._payload(ctx, stream=True)                      # exactly the live avatar's request
            text, cost, cached, finish, err = "", 0.0, 0, "", ""
            async with client.stream("POST", prov.endpoint, headers=prov._headers(), json=body) as r:
                async for ln in r.aiter_lines():
                    if not ln.startswith("data:") or ln[5:].strip() == "[DONE]":
                        continue
                    try:
                        ch = json.loads(ln[5:].strip())
                    except Exception:
                        continue
                    if ch.get("error"):
                        err = str(ch["error"])[:200]
                    u = (ch.get("x_groq") or {}).get("usage") or ch.get("usage")
                    if u:
                        cached = int((u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
                        cost = float(u.get("cost") or 0) or (                 # Groq gives tokens, not dollars
                            int(u.get("prompt_tokens") or 0) * 0.29 + int(u.get("completion_tokens") or 0) * 0.59) / 1e6
                    for cc in ch.get("choices") or []:
                        text += (cc.get("delta") or {}).get("content") or ""
                        finish = cc.get("finish_reason") or finish
            text = text.strip()
            total += cost
            if not itog:
                print(f"\nПОСЕТИТЕЛЬ ({minutes_at[i]} мин): {line}", flush=True)
            print(f"АВАТАР{' (итог за минуту)' if itog else ''}: {text or '(ПУСТО)'}   [${cost:.4f}, всего ${total:.3f}, "
                  f"из кеша {cached} ток., конец: {finish}{', ошибка: ' + err if err else ''}]", flush=True)
            if not itog:
                history += [ConversationTurn(role="user", content=line), ConversationTurn(role="assistant", content=text)]
            if total > 0.30:
                print("STOP: budget", flush=True)
                break
    print(f"\nTOTAL ${total:.3f}", flush=True)
    return {"total": round(total, 3)}


@app.local_entrypoint()
def main():
    print("RESULT", check.remote())
