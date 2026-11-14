"""14.11 (owner): free - print what the ready chart's notes and the machine's period say about the week
(to check the avatar's week answer against them). No model is called."""
from __future__ import annotations

import modal

from deploy.runtime import cpu_image, provider_secrets

app = modal.App("quantareon-notes-dump")


@app.function(image=cpu_image, secrets=provider_secrets, timeout=300)
async def dump() -> None:
    from datetime import datetime, timezone

    from telepat.astro import entry_notes as E
    from telepat.core import avatar_brain

    place = {"city": "Ижевск", "lat": 56.85, "lon": 53.21, "tz": "Europe/Samara"}
    moment = datetime(2026, 11, 14, 3, 51, 49, tzinfo=timezone.utc)
    kept = await avatar_brain._store().get.aio("karty_vhoda") or []
    row = next(r for r in reversed(kept) if r.get("sostoyanie") == "ready" and r.get("zametki"))
    notes = row["zametki"]
    c = E.EntryChart(moment, place)
    c.state, c.notes, c.srok = "ready", notes, row.get("srok", "")
    data = await E._engine(moment, place)
    c.hours, c.days = E.house_hours(data.get("polka", "")), data.get("dni") or []
    now = datetime.now(timezone.utc)
    i = notes.find("НЕДЕЛ")
    print("=== ЗАМЕТКИ: раздел о неделе ===\n" + (notes[i - 4:i + 3500] if i >= 0 else "(нет раздела)"), flush=True)
    print("\n=== МАШИНА: что даётся на вопрос о неделе ===\n"
          + "\n\n".join(x for x in (c.days_block("что меня ждёт на этой неделе", now.date()), c.period_block()) if x),
          flush=True)
    print("\n=== СЕЙЧАС ===\n" + c.live_line(owner=False), flush=True)


@app.local_entrypoint()
def main():
    dump.remote()
