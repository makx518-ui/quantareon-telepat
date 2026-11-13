"""Проба 13.11: карта секунды входа (13.11.2026 05:18, Ижевск) -> машина движка -> Сонет.

A. Полное чтение натала ровно кодом движка (engine/chitatel.прочитать), только читатель —
   Сонет через OpenRouter вместо Gemini (переключатель движка CHITATEL=openrouter).
B. Рабочие заметки для аватара: та же система правил движка + полная полочка, одно задание.

Ничего не выкладывает. Запуск: modal run trials/sonnet_reading.py (отдельное временное
приложение, живой аватар не трогается).
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

ENGINE = os.environ.get("ENGINE_DIR", "/engine")
MOMENT = (2026, 11, 13, 5, 18, 0)
LAT, LON, TZ, PLACE = 56.85, 53.21, 4, "Ижевск"

AVATAR_TASK = """ЗАДАНИЕ ДЛЯ АВАТАРА (не для читателя-человека).

Перед тобой полная полочка машины: карта, построенная как натальная на секунду входа человека на сайт
(асцендент — на эту секунду), и блок КАРТА ДНЯ (дом = час суток). Прочти ВСЮ полочку по методологии,
как полный натал: ничего не пропускай.

Но пиши не гороскоп для читателя, а РАБОЧИЕ ЗАМЕТКИ для живого собеседника-аватара. Аватар никогда не
пересказывает их и не говорит об астрологии — он держит их в голове, чтобы понимать человека и мягко
попадать в его состояние. Поэтому: без красивостей, без обращений, без вступлений. Только смысл, коротко,
точно, на машинных основаниях.

Формат строго такой (заголовки как есть):

## СУТЬ (держать в голове всегда; 8–12 строк)
Кто этот человек в этот момент; главная тема; главное напряжение; главная опора; как с ним говорить
(темп, тон, что ему сейчас нужно услышать и чего не надо).

## СФЕРЫ (по одной-две строки на дом, 1–12)
Что сейчас в этой сфере жизни: тема, риск, ресурс. С машинным основанием в скобках.

## КЛЮЧЕВЫЕ ТОЧКИ И СВЯЗИ
Главные планеты, узлы, аспекты и цепи диспозиторов — что каждая значит для человека, по строке.

## СЕГОДНЯ ПО ЧАСАМ
Окна домов из блока КАРТА ДНЯ: время — тема — как это может проявиться в разговоре.

## ЗАЦЕПКИ НА НЕДЕЛЮ И МЕСЯЦ
Что из этой карты будет разворачиваться дальше — как темы, без выдуманных дат.

## ЕСЛИ РАЗГОВОР ПОЙДЁТ О…
Работа / деньги / отношения / семья / здоровье-силы / смысл и путь — по 1–2 строки: на что опереться,
что учесть.

Числа, градусы и коды бери ТОЛЬКО с полочки. Не выдумывай фактов о жизни человека — это карта
момента, а не биография."""


def run() -> dict:
    sys.path.insert(0, ENGINE)
    sys.path.insert(0, os.path.join(ENGINE, "engine", "af"))
    os.chdir(ENGINE)
    from engine import dispetcher as D, chitatel as Ч, most, karta_dnya as KD

    y, mo, d, h, mi, s = MOMENT
    itog = D.разобрать(y, mo, d, LAT, LON, TZ, час=h, минута=mi, секунда=s,
                       заказ="натал", имя="гость", место=PLACE)
    out: dict = {"model": Ч.МОДЕЛЬ, "reader": Ч.ЧИТАТЕЛЬ}

    # ── A. полное чтение натала кодом движка
    t0 = time.time()
    a = Ч.прочитать(itog.get("слой1", ""), None, заказ="natal", имя="гость",
                    данные_рождения={"дата": "13.11.2026", "время": "05:18", "место": PLACE},
                    точки=itog["точки"], куспиды=itog["куспиды"], углы=itog["углы"],
                    рождение=itog["рождение"], местное=itog["местное"], место=PLACE, пояс=TZ,
                    широта=LAT, долгота=LON)
    out["full_seconds"] = round(time.time() - t0, 1)
    out["full_text"] = a.get("tekst") or "\n\n".join(f"## {z}\n\n{t}" for z, t in a.get("razdely", []))
    out["full_hologram"] = a.get("gologramma", "")

    # ── B. рабочие заметки для аватара
    moment = datetime(*MOMENT, tzinfo=timezone(timedelta(hours=TZ)))
    day = KD.полочка_дня(moment, LAT, LON, TZ, имя="гость", место=PLACE)
    polka = KD.полка_для_модели(day["полка"])
    t0 = time.time()
    b = Ч._спросить(Ч._система(натал=True),
                    [{"role": "user", "content": f"ПОЛНАЯ ПОЛОЧКА МАШИНЫ:\n\n{polka}\n\n{AVATAR_TASK}"}],
                    максимум=9000)
    out["notes_seconds"] = round(time.time() - t0, 1)
    out["notes_text"] = b
    out["polka_chars"] = len(polka)
    out["spent_usd_gemini"] = round(Ч._ПОТРАЧЕНО.get("$", 0.0), 4)
    return out


def run_notes_high() -> dict:
    """Только заметки: Сонет 5.5, размышление high, лимит 24000, прямой вызов OpenRouter с учётом расхода."""
    import httpx
    sys.path.insert(0, ENGINE)
    sys.path.insert(0, os.path.join(ENGINE, "engine", "af"))
    os.chdir(ENGINE)
    from engine import chitatel as Ч, karta_dnya as KD
    moment = datetime(*MOMENT, tzinfo=timezone(timedelta(hours=TZ)))
    polka = KD.полка_для_модели(KD.полочка_дня(moment, LAT, LON, TZ, имя="гость", место=PLACE)["полка"])
    body = {
        "model": "anthropic/claude-sonnet-5.5",
        "max_tokens": 24000,
        "temperature": Ч.ТЕМПЕРАТУРА,
        "reasoning": {"effort": "high"},
        "usage": {"include": True},
        "messages": [{"role": "system", "content": Ч._система(натал=True)},
                     {"role": "user", "content": f"ПОЛНАЯ ПОЛОЧКА МАШИНЫ:\n\n{polka}\n\n{AVATAR_TASK}"}],
    }
    t0 = time.time()
    r = httpx.post("https://openrouter.ai/api/v1/chat/completions", json=body, timeout=900,
                   headers={"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
                            "X-Title": "QUANTAREON trial notes high"})
    r.raise_for_status()
    data = r.json()
    ch = (data.get("choices") or [{}])[0]
    return {"seconds": round(time.time() - t0, 1), "finish": ch.get("finish_reason"),
            "usage": data.get("usage"), "notes_text": (ch.get("message") or {}).get("content") or ""}


try:
    import modal

    image = (
        modal.Image.debian_slim(python_version="3.12")
        .pip_install("pyswisseph==2.10.3.2", "kerykeion>=5.12,<6", "pytz", "timezonefinder",
                     "geopy", "httpx", "pymorphy3", "pymorphy3-dicts-ru")
        .add_local_dir(os.environ.get("ENGINE_LOCAL", "../quantareon-engine"), "/engine",
                       ignore=["**/.git/**", "**/__pycache__/**", "*.mp3", "*.mp4", "*.zip"])
    )
    app = modal.App("telepat-sonnet-trial")

    @app.function(image=image, secrets=[modal.Secret.from_name("quantareon-telepat-secrets"), modal.Secret.from_name("telepat-openrouter")],
                  timeout=3600, env={"CHITATEL": "openrouter",
                                     "READER_MODEL": "anthropic/claude-sonnet-5.5"})
    def trial() -> dict:
        return run()

    @app.function(image=image, secrets=[modal.Secret.from_name("quantareon-telepat-secrets"),
                                         modal.Secret.from_name("telepat-openrouter")],
                  timeout=3600, env={"CHITATEL": "openrouter", "READER_MODEL": "google/gemini-3.6-flash"})
    def trial_gemini() -> dict:
        return run()

    @app.function(image=image, secrets=[modal.Secret.from_name("telepat-openrouter")], timeout=1800)
    def trial_notes_high() -> dict:
        return run_notes_high()

    @app.local_entrypoint()
    def main() -> None:
        if os.environ.get("TRIAL_READER") == "sonnet-high":
            r = trial_notes_high.remote()
            os.makedirs("trials/out-high", exist_ok=True)
            open("trials/out-high/B-zametki-dlya-avatara-high.md", "w").write(r["notes_text"])
            meta = {k: v for k, v in r.items() if k != "notes_text"}
            meta["notes_chars"] = len(r["notes_text"])
            open("trials/out-high/meta.json", "w").write(json.dumps(meta, ensure_ascii=False, indent=1))
            print(json.dumps(meta, ensure_ascii=False))
            return
        gem = os.environ.get("TRIAL_READER") == "gemini"
        r = (trial_gemini if gem else trial).remote()
        d = "trials/out-gemini" if gem else "trials/out"
        tag = "gemini" if gem else "sonnet"
        os.makedirs(d, exist_ok=True)
        open(f"{d}/A-polnyy-natal-{tag}.md", "w").write(r["full_text"])
        open(f"{d}/A-gologramma.md", "w").write(r["full_hologram"])
        open(f"{d}/B-zametki-dlya-avatara.md", "w").write(r["notes_text"])
        meta = {k: v for k, v in r.items() if not k.endswith("_text") and k != "full_hologram"}
        meta.update(full_chars=len(r["full_text"]), notes_chars=len(r["notes_text"]))
        open(f"{d}/meta.json", "w").write(json.dumps(meta, ensure_ascii=False, indent=1))
        print(json.dumps(meta, ensure_ascii=False))
except ImportError:
    pass
