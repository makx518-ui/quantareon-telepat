"""Read-only: where the owner's last entry chart stands in the live store (no notes, no speech printed)."""
from __future__ import annotations

import time
from datetime import datetime, timezone

import modal

store = modal.Dict.from_name("telepat-settings")
now = time.time()


def ago(t):
    return f"{now - t:.0f} с назад" if t else "—"


ptr = store.get("karta:owner-test:pointer")
print("Указатель тестовой карты владельца:", ptr.get("iso") if isinstance(ptr, dict) else ptr)
names = [k for k in store.keys() if isinstance(k, str) and k.startswith("karta:") and not k.endswith(":pointer")]
print("Снимков карт в хранилище:", len(names))
rows = []
for name in names:
    s = store.get(name)
    if isinstance(s, dict):
        rows.append((s.get("started") or 0, name, s))
rows.sort(key=lambda r: r[0], reverse=True)
for started, name, s in rows[:6]:
    print("\n==", name.split(":")[1], "|", name.split(":", 2)[2][:40])
    print("  состояние:", s.get("state"), "| разделов:", s.get("done"), "| знаков:", s.get("chars"),
          "| конец:", s.get("finish") or "—", "| цена $:", s.get("cost"))
    print("  создана:", ago(started), "| Сонет начал:", ago(s.get("read_from")),
          "| последний байт:", ago(s.get("last_news")), "| последнее слово:", ago(s.get("last_text")))
    print("  разделы пришли на секундах:", s.get("section_at"))
    print("  оборвалось:", s.get("broken") or "нет")
    for line in (s.get("board") or [])[-8:]:
        print("  табло:", str(line)[:200])
kept = store.get("karty_vhoda") or []
print("\nПоследние сохранённые карты:")
for r in kept[-5:]:
    print(" ", r.get("vhod"), "|", r.get("sostoyanie"), r.get("gotovo"), "из", r.get("iz"),
          "| $", r.get("cena_usd"), "| оборвалось:", r.get("oborvalos") or "нет")
print("\nСейчас UTC:", datetime.now(timezone.utc).isoformat(timespec="seconds"))
