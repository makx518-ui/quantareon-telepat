"""06.12 (owner): the probe of the new avatar - Haiku 5.5 reads a neutral chart (Moscow, now) by the reader's prompt,
then talks with a made-up visitor by the avatar's prompt, as the live page would (the visitor's blocks, labels, a day
asked on demand). Run on Modal with the server's own keys (Actions → Consult check). Own throw-away app; the cost and
the time to the first word are printed. A neutral city and a made-up visitor: these logs are public."""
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
    "И почему мне сегодня так неспокойно? К вечеру хоть отпустит?",
    # 06.12 (owner): his own questions from the live tests
    "Декабрь вообще тяжёлый месяц, напряжённый. Проект тяжёлый, конец близок, но тяжело.",
    "А когда новолуние?",
    "А что будет двадцатого?",
]


class _WS:
    async def send_json(self, m):
        pass

    async def send_bytes(self, b):
        pass

    async def close(self, *a, **k):
        pass


@app.function(image=cpu_image, secrets=provider_secrets, timeout=900)
async def check() -> dict:
    import json
    import os
    import time
    from datetime import datetime, timedelta, timezone

    import httpx

    from telepat.astro import entry_notes as E
    from telepat.core.models import ContextPacket, ConversationTurn
    from telepat.llm.openrouter import OpenRouterConversationProvider
    from telepat.voice.openers import pick
    from telepat.voice.session import VoiceSession, talk_clock

    place = {"city": "Москва", "lat": 55.75, "lon": 37.62, "tz": "Europe/Moscow"}
    moment = datetime.now(timezone.utc).replace(microsecond=0)
    print(f"reader: {E.NOTES_MODEL} · talk: {OpenRouterConversationProvider().model}", flush=True)

    # 1. the machine and the reader - exactly the live way (no store, no other server)
    c = E.chart_for("probe-" + moment.strftime("%H%M%S"), place, moment.isoformat(), exact=True, fixed_moment=moment)
    told = []

    async def notify(text):
        told.append(text)
        print("  карта:", text, flush=True)
    t0 = time.time()
    await c._run(notify)
    print(f"\nЧТЕНИЕ КАРТЫ ({c.state}, {time.time() - t0:.1f} с, ${c.cost or 0:.4f}):\n{c.notes}\n", flush=True)
    print("АВАТАРУ ДАЁТСЯ (КАК ПОНИМАТЬ ЭТОГО ЧЕЛОВЕКА):\n" + E.reader_brief(c.notes) + "\n", flush=True)

    # 2. the talk - the visitor's blocks from the live session code
    s = VoiceSession(_WS(), user_id="probe", session_id="probe-" + moment.strftime("%H%M%S"), language="ru",
                     audio_mode="pcm", owner=False)
    s._entry = c
    start = datetime.now(timezone.utc)
    until = start + timedelta(minutes=10)
    opener = pick(owner=False, user_id="probe")
    history = [ConversationTurn(role="assistant", content=opener)]
    print("АВАТАР (приветствие):", opener, flush=True)
    prov = OpenRouterConversationProvider()
    total = float(c.cost or 0)
    async with httpx.AsyncClient(timeout=120) as client:
        for i, line in enumerate(VISITOR):
            fetched = await c.fetch_days(line)
            meta = s._entry_meta(line)
            style = {"spoken": True, "brain": "sonnet", **{k: v for k, v in meta.items()}}
            style["astro_now"] = (style.get("astro_now") or "") + " " + talk_clock(10, until, start + timedelta(minutes=i))
            ctx = ContextPacket(session_id="probe", user_id="probe", language="ru", current_message=line,
                                intent="casual_conversation", conversation_history=history, response_style=style)
            body = prov._payload(ctx, stream=True)                      # exactly the live avatar's request
            text, cost, err = "", 0.0, ""
            asked, first = time.time(), None
            async with client.stream("POST", prov.endpoint, headers=prov._headers(), json=body) as r:
                if r.status_code != 200:
                    err = f"HTTP {r.status_code}: " + (await r.aread()).decode("utf-8", "replace")[:400]
                async for ln in r.aiter_lines():
                    if ln and not ln.startswith(("data:", ":")) and not err:
                        err = ln[:300]
                    if not ln.startswith("data:") or ln[5:].strip() == "[DONE]":
                        continue
                    try:
                        ch = json.loads(ln[5:].strip())
                    except Exception:
                        continue
                    if ch.get("error"):
                        err = str(ch["error"])[:200]
                    if ch.get("usage"):
                        cost = float(ch["usage"].get("cost") or 0)
                    for cc in ch.get("choices") or []:
                        piece = (cc.get("delta") or {}).get("content") or ""
                        if piece and first is None:
                            first = time.time() - asked
                        text += piece
            text = text.strip()
            said = s._numbers_quiet(text, "ru") if text else ""
            total += cost
            print(f"\nПОСЕТИТЕЛЬ: {line}" + (f"   [машина посчитала день: {', '.join(fetched)}]" if fetched else ""),
                  flush=True)
            print(f"АВАТАР: {said or text or '(ПУСТО)'}   [первое слово {first or 0:.1f} с, ${cost:.4f}"
                  f"{', ошибка: ' + err if err else ''}]", flush=True)
            history += [ConversationTurn(role="user", content=line), ConversationTurn(role="assistant", content=said or text)]
            if total > 0.30:
                print("STOP: budget", flush=True)
                break
    print(f"\nВСЕГО ${total:.4f} (чтение карты + {len(VISITOR)} ответов)", flush=True)
    return {"total": round(total, 4)}


@app.local_entrypoint()
def main():
    print("RESULT", check.remote())
