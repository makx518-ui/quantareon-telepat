"""Read-only: the owner's entry charts as the avatar holds them (encrypted by the workflow - the repo is public)."""
import json
from datetime import datetime, timezone

import modal

store = modal.Dict.from_name("telepat-settings")
ptr = store.get("karta:owner-test:pointer")
out = {"pointer": ptr, "charts": {}, "kept": store.get("karty_vhoda")}
for name in store.keys():
    if isinstance(name, str) and name.startswith("karta:owner-test:2026-12-05"):
        snap = store.get(name)
        if isinstance(snap, dict):
            out["charts"][name] = {k: snap.get(k) for k in ("state", "asc", "done", "cost", "broken", "lunar_day",
                                                            "lunar_day_till", "moon_phase", "hours", "notes", "board",
                                                            "place", "moment", "from_page")}
print(json.dumps(out, ensure_ascii=False, default=str))
