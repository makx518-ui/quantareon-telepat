"""06.12 (owner: «сделай все правки и прогони хотя бы 5 карт»): each chart is read twice by Haiku on Modal - the old way
(no machine help) and the new way (the machine picks the strongest aspects and checks every tie). The result goes back
to the runner and is encrypted there; nothing about the charts is printed (one of them is the owner's)."""
from __future__ import annotations

import json

import modal

from deploy.runtime import cpu_image, provider_secrets

app = modal.App("quantareon-reader-probe-gpt")
MODEL = "openai/gpt-oss-120b"     # 06.12 (owner): the same five charts read by GPT-120

CHARTS = [
    ("Ижевск (владелец, 19:40)", "2026-12-06T19:40:50+04:00", {"city": "Ижевск", "lat": 56.8498, "lon": 53.2045, "tz": "Europe/Samara"}),
    ("Москва, вечер", "2026-12-06T18:20:00+03:00", {"city": "Москва", "lat": 55.7558, "lon": 37.6173, "tz": "Europe/Moscow"}),
    ("Новосибирск, утро", "2026-12-06T08:15:00+07:00", {"city": "Новосибирск", "lat": 55.0084, "lon": 82.9357, "tz": "Asia/Novosibirsk"}),
    ("Сочи, день", "2026-12-06T13:30:00+03:00", {"city": "Сочи", "lat": 43.6028, "lon": 39.7342, "tz": "Europe/Moscow"}),
    ("Калининград, ночь", "2026-12-06T02:10:00+02:00", {"city": "Калининград", "lat": 54.7104, "lon": 20.4522, "tz": "Europe/Kaliningrad"}),
]


@app.function(image=cpu_image, secrets=provider_secrets, timeout=1800)
async def probe() -> str:
    import asyncio
    from datetime import datetime
    from telepat.astro import aspect_guard, entry_notes
    entry_notes.NOTES_MODEL = MODEL

    async def no_keep(_c):
        return None
    entry_notes._keep = no_keep

    async def one(name, iso, place, guarded):
        lines = []

        async def note(t):
            lines.append(t)
        c = entry_notes.EntryChart(datetime.fromisoformat(iso), place)
        real_kb, real_guard = aspect_guard.key_block, entry_notes.EntryChart._guard
        before = {}
        if not guarded:
            aspect_guard.key_block = lambda *_a, **_k: ""
            async def skip(self, polka, notify):
                before["notes"] = self.notes
            entry_notes.EntryChart._guard = skip
        else:
            async def wrap(self, polka, notify):
                before["notes"] = self.notes
                await real_guard(self, polka, notify)
            entry_notes.EntryChart._guard = wrap
        try:
            data = await entry_notes._engine(c.moment, place)
            await c._run(note)
        finally:
            aspect_guard.key_block, entry_notes.EntryChart._guard = real_kb, real_guard
        aspects = aspect_guard.parse(data.get("polka", ""))
        return {"name": name, "way": "new" if guarded else "old", "model": MODEL, "asc": c.asc, "cost": c.cost,
                "errors_first": aspect_guard.check(before.get("notes", c.notes), aspects),
                "errors_final": aspect_guard.check(c.notes, aspects),
                "notes_first": before.get("notes", ""), "notes": c.notes, "board": lines,
                "top": [(x["a"], x["kind"], x["b"], x["orb"]) for x in aspects[:8]]}

    out = []
    for name, iso, place in CHARTS:
        for guarded in (False, True):
            try:
                out.append(await one(name, iso, place, guarded))
            except Exception as exc:
                out.append({"name": name, "way": "new" if guarded else "old", "fail": f"{type(exc).__name__}: {exc}"[:300]})
    return json.dumps(out, ensure_ascii=False, default=str)


@app.local_entrypoint()
def main():
    data = probe.remote()
    with open("probe.json", "w", encoding="utf-8") as f:
        f.write(data)
    print("runs:", data.count('"way"'))
