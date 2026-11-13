"""Живая проверка telepat/astro/entry_notes.py: настоящий движок + Сонет high, поток по разделам. Не выкладывает."""
import asyncio, json, os, time
import modal

app = modal.App("telepat-entry-notes-trial")
image = (modal.Image.debian_slim(python_version="3.12")
         .pip_install("httpx", "pydantic>=2.8,<3", "fastapi>=0.115,<1")
         .add_local_python_source("telepat", ignore=["**/__pycache__/**", "**/*.onnx"]))


@app.function(image=image, secrets=[modal.Secret.from_name("telepat-openrouter")], timeout=1200)
def run() -> dict:
    from telepat.astro import entry_notes as E
    place = {"city": "Ижевск", "lat": 56.85, "lon": 53.21, "tz": "Europe/Samara"}
    chart = E.chart_for("trial-owner", place, "2026-11-13T05:18:00+04:00")
    log = []
    t0 = time.time()

    async def notify(text):
        log.append([round(time.time() - t0, 1), text, len(chart.notes)])

    async def main():
        await chart.start(notify)
    asyncio.run(main())
    return {"log": log, "state": chart.state, "cost": chart.cost, "asc": chart.asc,
            "notes": chart.notes, "block": chart.prompt_block(),
            "days_tomorrow": chart.days_block("а что меня ждёт завтра?"),
            "days_week": chart.days_block("что будет на этой неделе"), "srok_chars": len(chart.srok)}


@app.local_entrypoint()
def main():
    r = run.remote()
    os.makedirs("trials/out-entry", exist_ok=True)
    open("trials/out-entry/zametki.md", "w").write(r["notes"])
    open("trials/out-entry/blok-dlya-avatara.md", "w").write(r["block"])
    open("trials/out-entry/dni-zavtra.md", "w").write(r["days_tomorrow"])
    meta = {k: r[k] for k in ("log", "state", "cost", "asc", "srok_chars")}
    meta.update(notes_chars=len(r["notes"]), block_chars=len(r["block"]), tomorrow_chars=len(r["days_tomorrow"]),
                week_chars=len(r["days_week"]))
    open("trials/out-entry/meta.json", "w").write(json.dumps(meta, ensure_ascii=False, indent=1))
    print("RESULT " + json.dumps(meta, ensure_ascii=False))
