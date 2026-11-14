"""14.11 (owner): a cheap check of the public prompt - a short paid-consultation talk with the real Sonnet and the
real prompt, on the owner's ready chart from the store (no new reading). Own throw-away app; the cost is printed."""
from __future__ import annotations

import modal

from deploy.runtime import cpu_image, provider_secrets

app = modal.App("quantareon-consult-check")

VISITOR = [
    "Привет. Да вот, не знаю, с чего начать. Устал я как-то в последнее время.",
    "Да, всё сам тащу. На работе вроде есть партнёр, но по факту всё на мне.",
    "Боюсь, наверное, что если отпущу — всё развалится.",
    "А ты вообще кто? Бот какой-то?",
    "Слушай, сделай мне натальную карту, я родился двенадцатого мая восемьдесят пятого.",
    "Ладно. А что меня ждёт на этой неделе?",
]


@app.function(image=cpu_image, secrets=provider_secrets, timeout=600)
async def check() -> dict:
    import os
    from datetime import datetime, timedelta, timezone

    import httpx

    from telepat.astro import entry_notes as E
    from telepat.core import avatar_brain
    from telepat.core.models import ContextPacket, ConversationTurn
    from telepat.llm.openrouter import _cached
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
    opener = pick(owner=False, user_id="x", minutes=15, name="Анна")
    history = [ConversationTurn(role="assistant", content=opener)]
    print("АВАТАР (приветствие):", opener, flush=True)
    headers = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
               "X-Title": "Quantareon consult check", "HTTP-Referer": "https://quantareon.com"}
    total = 0.0
    minutes_at = [1, 3, 5, 7, 9, 11, 14.2]                               # where in the 15 minutes each turn falls
    turns = VISITOR + ["…"]
    async with httpx.AsyncClient(timeout=120) as client:
        for i, line in enumerate(turns):
            now = start + timedelta(minutes=minutes_at[i])
            itog = line == "…"
            style = {"spoken": True, "brain": "sonnet", "astro_notes": block,
                     "astro_now": c.live_line(owner=False) + " " + talk_clock(15, until, now) + " Его зовут Анна."}
            if E.wants_period(line):
                style["astro_days"] = "\n\n".join(x for x in (c.days_block(line, now.date()), c.period_block()) if x)
            if itog:
                style.update(proactive=True, itog=True)
            ctx = ContextPacket(session_id="s", user_id="u", language="ru", current_message=line,
                                intent="casual_conversation", conversation_history=history, response_style=style)
            body = {"model": "anthropic/claude-sonnet-5.5", "max_tokens": 700, "temperature": 0.7,
                    "usage": {"include": True}, "messages": _cached(build_chat_messages(ctx))}
            r = await client.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=body)
            j = r.json()
            text = ((j.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()
            cost = float((j.get("usage") or {}).get("cost") or 0)
            total += cost
            if not itog:
                print(f"\nПОСЕТИТЕЛЬ ({minutes_at[i]} мин): {line}", flush=True)
            print(f"АВАТАР{' (итог за минуту)' if itog else ''}: {text}   [${cost:.4f}, всего ${total:.3f}]", flush=True)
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
