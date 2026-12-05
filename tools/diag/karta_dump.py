"""Read-only: the owner's last entry chart as the avatar holds it (encrypted by the workflow - the repo is public)."""
import json
import modal

store = modal.Dict.from_name("telepat-settings")
ptr = store.get("karta:owner-test:pointer")
out = {"pointer": ptr}
if isinstance(ptr, dict):
    lat, lon = float(ptr["place"]["lat"]), float(ptr["place"]["lon"])
    from datetime import datetime, timezone
    iso = datetime.fromisoformat(ptr["iso"]).astimezone(timezone.utc).replace(microsecond=0).isoformat()
    for name in store.keys():
        if isinstance(name, str) and name.startswith("karta:owner-test:" + iso):
            snap = store.get(name)
            out["name"] = name
            out["snap"] = {k: snap.get(k) for k in ("state", "asc", "done", "cost", "finish", "broken", "lunar_day",
                                                    "lunar_day_till", "moon_phase", "hours", "notes", "srok", "board",
                                                    "place", "moment")}
print(json.dumps(out, ensure_ascii=False, default=str))
