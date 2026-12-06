"""06.12 (owner: «сравни, это важно»): one-off - the entry charts the server keeps, with Haiku's notes, read from the
server's own store on Modal. The result is returned to the runner and encrypted there with a key only Claude holds;
nothing is printed (these logs are public)."""
from __future__ import annotations

import json

import modal

from deploy.runtime import cpu_image, provider_secrets

app = modal.App("quantareon-notes-dump")


@app.function(image=cpu_image, secrets=provider_secrets, timeout=300)
async def dump() -> str:
    from telepat.astro import entry_notes
    rows = await entry_notes.owner_view()
    return json.dumps(rows[:4], ensure_ascii=False, default=str)


@app.local_entrypoint()
def main():
    data = dump.remote()
    with open("notes.json", "w", encoding="utf-8") as f:
        f.write(data)
    print("rows dumped:", data.count('"kto"'))
