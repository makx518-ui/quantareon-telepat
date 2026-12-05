from __future__ import annotations

import json
import os
import re

from telepat.config.prompt_loader import load_prompt
from telepat.core.models import ContextPacket


SPOKEN_RULES = (
    "Сейчас ты говоришь вслух, лицом к лицу, в живом видеоразговоре. Твой текст сразу превращается в голос. "
    "Отвечай как вдумчивый психолог: обычно 2–4 коротких предложения, одна главная мысль. "
    "Никаких списков, нумерации, заголовков, звёздочек, эмодзи, ссылок и разметки — только живая речь. "
    "Не перечисляй пункты, а скажи главное своими словами. Если уместно, закончи одним коротким вопросом к собеседнику."
)


def build_context_payload(
    context: ContextPacket,
    *,
    include_history: bool = True,
) -> str:
    payload = {
        "language": context.language,
        "intent": context.intent,
        "psychology": context.psychology,
        "response_style": {k: v for k, v in (context.response_style or {}).items()
                           if k not in ("talk_summary", "talk_started_at", "past_summary", "place",
                                        "weather_here", "found", "known", "astro_notes", "astro_days", "astro_now",
                                        "voice_cues", "psy_notes", "machine_said")},
        "user_memory": context.user_memory,
        "astrofractal_summary": context.astro_summary,
        "current_message": context.current_message,
    }

    if include_history:
        payload["recent_history"] = [
            {"role": turn.role, "content": turn.content}
            for turn in context.conversation_history[-10:]
        ]

    return (
        "INTERNAL CONTEXT PACKET — use it, do not quote its structure:\n"
        + json.dumps(payload, ensure_ascii=False, default=str)
        + "\n\nReply only to the user."
    )


def system_prompt(context: ContextPacket) -> str:
    """07.11.2026 (owner): the live avatar (spoken turns) has its own persona - the Avatar of
    Quantareon, philosopher and sage, astropsychologist; it already contains the spoken rules.
    Text chat and the site voice assistant keep the TELEPAT prompt."""
    if (context.response_style or {}).get("spoken"):
        base = load_prompt("avatar.md")
        if (context.response_style or {}).get("owner"):
            # 09.11 (owner): «с тобой говорит Влад, идут тесты» - only on his admin page
            owner = load_prompt("avatar-owner.md").split("-->", 1)[-1].strip()
            mark = "## Главное: не повторяйся"
            base = base.replace(mark, owner + "\n\n" + mark, 1) if mark in base else base + "\n\n" + owner
        return base
    return load_prompt("telepat.md")


_SOON: dict = {}
SKY_NOW_ASPECTS = os.getenv("TELEPAT_SKY_NOW_ASPECTS", "1") != "0"


def _sky_soon(now) -> str:
    """12.11 (live check): the sky now said «Меркурий ретроградный» but not that it turns direct tomorrow -
    the events of the next two weeks go with it (counted once an hour)."""
    from datetime import timedelta

    from telepat.astro import sky
    key = now.strftime("%Y%m%d%H")
    if key not in _SOON:
        _SOON.clear()
        text = sky.period(now.date(), (now + timedelta(days=14)).date())
        _SOON[key] = "Ближайшие две недели — " + text.split(":", 1)[-1].replace("\n", "; ").strip(" ;")
    return _SOON[key]


def sky_now_text(now) -> str:
    """13.11 (owner): the sky now, ready to be read: each aspect's closeness and when it becomes exact, each
    retrograde planet's turn («Меркурий … ретроградный, выйдет из ретрограда 13.11.2026 19:53»)."""
    from telepat.astro import sky
    soon = _sky_soon(now)
    return _with_stations(_when_exact(sky.moment(now, aspects=SKY_NOW_ASPECTS), soon), soon)


def _with_stations(moment: str, soon: str) -> str:
    """13.11 (Qwen: «Меркурий только-только вылез из ретрограда» - it turns tonight): the planet's own state."""
    import re as _re
    turns = {}
    for m in _re.finditer(r"(\d{2}\.\d{2}\.\d{4} \d{1,2}:\d{2}) — ([А-Яа-яё]+) (выходит из ретрограда|разворачивается назад)", soon):
        turns.setdefault(m.group(2), (m.group(1), m.group(3)))
    for planet, (when, what) in turns.items():
        tail = (", выйдет из ретрограда " if what.startswith("выходит") else ", уйдёт в ретроград ") + when
        moment = _re.sub(r"(\b" + planet + r" в [^;.]*?)(?=[;.])", lambda m: m.group(1) + tail, moment, count=1)
    return moment


def _when_exact(moment: str, soon: str) -> str:
    """13.11 (owner): an aspect of the sky now that becomes exact in the next two weeks says when -
    «Марс — Юпитер: соединение (орб 1.2°; точным станет 16.11.2026 10:23)»."""
    import re as _re
    exact = {}
    for m in _re.finditer(r"(\d{2}\.\d{2}\.\d{4} \d{1,2}:\d{2}) — ([А-Яа-яё ]+?) и ([А-Яа-яё ]+?): точн\w+ (\w+)", soon):
        exact.setdefault((m.group(2).strip(), m.group(3).strip(), m.group(4)), m.group(1))

    def add(m):
        when = exact.get((m.group(1).strip(), m.group(2).strip(), m.group(3)))
        return m.group(0) + (f"; точным станет {when}" if when else "")
    return _re.sub(r"([А-Яа-яё ]+?) — ([А-Яа-яё ]+?): (соединение|оппозиция|квадрат|трин|секстиль) \(орб [\d.,]+°", add, moment)


def sky_note(owner: bool) -> str:
    """12.11 (owner): the avatar's own astrology instrument. 13.11 (owner): «в обычном разговоре не надо его
    грузить небом» - only the instrument and its rules here (~1.5k signs instead of ~15k); the sky itself
    comes as a ready block when the talk is about the sky (world.prefetch_plan → the data at hand)."""
    use = ("С Владом пользуйся им свободно: когда он просит и когда тебе самому нужно."
           if owner else
           "Пользуйся им в фоне, когда это нужно для разговора; не говори, что считаешь.")
    return ("У тебя есть свой астрологический инструмент — движок Керикион (Kerykeion): точный расчёт неба по "
            "эфемеридам (тот же, что в Астро-Фрактале и на живом колесе); «Кераконин» и похожее — это он. Западная "
            "система, время местное. Когда разговор о небе — сегодня, завтра, неделя, выходные, ближайший месяц — "
            "сервер сам считает и кладёт тебе готовый блок словами; бери всё только из него. Про другие даты и "
            "периоды (прошлое, другой месяц или год) поставь в самом конце ответа скрытую пометку "
            "[[небо: ГГГГ-ММ-ДД ЧЧ:ММ]] — положение планет на момент, или [[небо: ГГГГ-ММ-ДД .. ГГГГ-ММ-ДД]] — "
            "события за период; если спрашивают, что будет «около», «ближе к» или «вокруг» даты, — бери период: "
            "пять дней до и пять после. Пометку никто не слышит, расчёт придёт через мгновение. Год со слов переводи "
            "точно: «девяносто восьмого» — 1998, «восемьдесят восьмого» — 1988, «две тысячи пятого» — 2005. "
            + ("Вместе с пометкой — одна короткая живая фраза («Сейчас гляну.»); сказал «гляну», «проверю», "
               "«посмотрю» — пометка обязательна. " if owner else "")
            + use + " Пока нет блока или расчёта — не называй о небе ни одного факта: ни знаков, ни градусов, "
            "ни дат, ни ретроградов; по небу верь только расчёту, не памяти и не интернету. Сам ничего не "
            "считай и не переводи; точность аспекта — только готовой меткой из блока (точный, почти точный, в "
            "силе, широкий) и «точным станет», если так написано. "
            # 15.11 (owner's test): «30 января день рождения» - Qwen said «Козерог»; the sign of a birthday by this table only
            "Знак Солнца по дню рождения — только по этой таблице, не по памяти: Овен 21.03–19.04, Телец 20.04–20.05, "
            "Близнецы 21.05–20.06, Рак 21.06–22.07, Лев 23.07–22.08, Дева 23.08–22.09, Весы 23.09–22.10, Скорпион "
            "23.10–21.11, Стрелец 22.11–21.12, Козерог 22.12–19.01, Водолей 20.01–18.02, Рыбы 19.02–20.03 (на границе "
            "знаков без года и часа скажи, что точнее покажет расчёт). По данным неба не зачитывай списков с "
            "градусами и минутами: главное и его смысл, подробности — если попросят. "
            # 15.11 (owner): «MC — вершина неба, цель призвания, а не кармическая цель. Узлы — кармические.
            # И чтобы больше смысла было, меньше планет»
            "Что значат точки — строго так: MC — вершина неба: цель, призвание, чем человек выходит в мир; IC — корни, "
            "дом, внутренняя опора; асцендент — каким он входит и проявляется; десцендент — другие люди, партнёры. "
            "Кармическое — только узлы: Южный — откуда растёт намерение, привычная опора; Северный — куда оно ведёт, "
            "к чему зовёт. Чёрная Луна — что искушает на этом пути, Белая Луна — что помогает, Хирон — где болит и "
            "как это лечится. Ничего другого кармическим не называй. "
            "Говори смыслом, а не планетами: на одну мысль — не больше одной названной планеты, и только когда без "
            "неё непонятно; главное — что это значит для его жизни. "
            # 22.11 (owner's test): «душа захочет простого, голова потянет копать», «под спудом» - he asked what it means
            "Простыми словами, понятными любому с первого раза: без книжных слов и тёмных образов, которые надо "
            "разгадывать; глубокую мысль объясняй через обычную жизнь — что он почувствует, чего захочется, как это "
            "выглядит в его дне. Дом называй по смыслу, без номера («в доме общения», а не «третий дом»). "
            "Где сейчас Луна и в каком она доме — только из данных, никогда не прикидывай (дом она проходит за два-три "
            "дня, а не за неделю). Перспектива карты входа кончается её последним днём (он в перспективе написан); "
            "про даты после него ничего не говори из головы — поставь пометку расчёта неба на эти дни.")


# 23.11 (owner): «сквозной сценарий: намерение, откуда кармика, развитие; Луна - главный фон; лунный день в той же
# обойме» - asked about his day, the avatar answers by the method from his chart; the day's common sky is background
_DAY_BY_METHOD = (
    " Он спрашивает о своём дне — рассказывай сразу сам, первой же фразой по делу: не отвечай «слушаю», «принято», "
    "«давай расклад», «хорошо, расскажу», не повторяй его просьбу — первое же предложение уже о его дне "
    "(30.11, Влад: Qwen начал «Слушаю. Давай расклад на сегодня.»). Не жди, что расскажет он. Отвечай по методике, из своих заметок, а не пересказом неба: основа — раздел "
    "РАССКАЗ О ДНЕ, сверенный со строкой «СЕЙЧАС». Порядок: с каким намерением он пришёл и в чём смысл дня → откуда "
    "это растёт и куда ведёт → что на душе сейчас (эмоциональный фон этой минуты), какой лунный день и фаза (из строки "
    "«СЕЙЧАС») и как фон сменится к вечеру → какой он сегодня сам → какое окно дня идёт сейчас и чем день выйдет, на "
    "что опереться. Время события и смены дома — только из его строки, как там написано, и одно на событие: "
    "называй его прямо часами и минутами — «в шестнадцать сорок три», «в двадцать один пятнадцать», без «четверти», "
    "«половины», «без двадцати» и без двух вариантов через «то есть» (30.11: «четверть десятого» он сказал как «без "
    "четверти десять», «семнадцать сорок девять» — как «с половины седьмого, то есть с шести»). Всего пять-восемь коротких "
    "фраз, около сорока секунд; подробнее — если попросит. Свои прошлые ответы не повторяй.")
# 29.11 (owner): «на тестах я ему разрешаю астрологические; без тестов, с пользователем — только словами, не упоминая
# об астрологии, либо если будет запрос пользователя»
_DAY_WORDS_OWNER = (" Это тест Влада: ОБЯЗАТЕЛЬНО называй астрологию из его карты — асцендент, где Луна (знак и дом), "
                    "главные аспекты и какой дом ведёт сейчас, — и из них выводи день, чтобы он слышал, что это его карта.")
_DAY_WORDS_VISITOR = (" Только смыслом, простыми словами: не упоминай астрологию, карту, планеты, знаки, аспекты, "
                      "градусы и дома — если он сам о них не спросил.")


def day_by_method(owner: bool) -> str:
    return _DAY_BY_METHOD + (_DAY_WORDS_OWNER if owner else _DAY_WORDS_VISITOR)


def _span_days(ready) -> int:
    import re as _re
    from datetime import date
    for f in ready:
        if f.get("kind") == "sky":
            days = _re.findall(r"\d{4}-\d{2}-\d{2}", str(f.get("query") or ""))
            if len(days) == 2:
                return (date.fromisoformat(days[1]) - date.fromisoformat(days[0])).days
    return 0


def _span_words(ready) -> str:
    import re as _re
    from datetime import date

    from telepat.llm.say_ru import _day
    for f in ready:
        days = _re.findall(r"\d{4}-\d{2}-\d{2}", str(f.get("query") or ""))
        if f.get("kind") == "sky" and len(days) == 2:
            today = _today_local()
            a, b = date.fromisoformat(days[0]), date.fromisoformat(days[1])
            return "с " + ("сегодняшнего дня" if a == today else _day(a, today, True)) + " по " + _day(b, today, False)
    return ""


def _today_local():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from telepat.astro import sky
    return datetime.now(ZoneInfo(sky.DEFAULT_TZ)).date()


def _sky_text(text: str) -> str:
    from telepat.llm.say_ru import sky_words
    return sky_words(text, _today_local())


def world_note(style: dict) -> str:
    """12.11 (owner's test): Qwen said «нет доступа к погоде» and «не знаю, какое число» - the avatar knows
    the date and where he is, and has every tool at hand, and says so to nobody."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from telepat.astro import sky
    from telepat.llm.world import day_words
    owner = bool(style.get("owner"))
    place = style.get("place") if isinstance(style.get("place"), dict) else {}
    try:
        tz = ZoneInfo(place.get("tz") or sky.DEFAULT_TZ)
    except Exception:
        tz = ZoneInfo(sky.DEFAULT_TZ)
    now = datetime.now(tz)
    who = "Влад" if owner else "Собеседник"
    from telepat.llm.world import time_words
    said = time_words(now)          # 12.11 (owner): in words, not figures
    where = (f"{who} сейчас в городе {place['city']}, у него {said}" if place.get("city") else
             f"У него сейчас {said}" if place.get("tz") else
             f"Время в Ижевске {said}")
    weather = str(style.get("weather_here") or "").strip()
    # 12.11 (Qwen's exam): asked about Moscow, he gave Izhevsk's humidity - when the weather of this turn has
    # just come, his own weather is not shown beside it
    if any(isinstance(f, dict) and f.get("kind") == "weather" and f.get("text") for f in (style.get("found") or [])):
        weather = ""
    head = (f"Сегодня {day_words(now.date())} — это точная дата; если спросят, какое сегодня число, называй "
            f"именно её. {where} ({tz.key}). "
            + (f"Погода у него: {weather} (30.11, Влад: называй погоду, только если он сам спросил о погоде, "
               "о том, как одеться или выйти из дома; сам её в разговор не вставляй). " if weather else ""))
    tools = (
        "Ты свободно ориентируешься в мире: у тебя есть интернет и точные сервисы. Чтобы узнать, поставь в самом "
        "конце ответа скрытую пометку — её никто не слышит, ответ придёт через мгновение:\n"
        "[[погода: город]] — точная погода сейчас и на ближайшие дни (Гидрометцентр, Open-Meteo), любой город "
        "мира; [[погода: город, ГГГГ-ММ-ДД]] или [[погода: город, ГГГГ-ММ-ДД .. ГГГГ-ММ-ДД]] — на нужные дни: "
        "прогноз до 16 дней вперёд и архив за прошлые годы; [[погода: здесь]] — там, где он сейчас;\n"
        "[[время: город]] — который час и какое число в любом городе;\n"
        "[[курс: что]] — курсы валют Банка России и криптовалют (например [[курс: доллар, евро]], [[курс: биткоин]]);\n"
        "[[найти: запрос]] — поиск в интернете (Perplexity): новости, события, цены, люди, места, расписания, "
        "спорт, кино, всё, что происходит и меняется.\n"
        "Никогда не говори, что у тебя нет доступа к интернету, погоде, новостям, времени или датам, и не "
        "отправляй смотреть самому — ставь пометку. Запрос составляй по смыслу всего разговора, а не по "
        "последнему обрывку фразы: если говорили о погоде в Ижевске и он сказал «зайди на какой-нибудь сайт», "
        "это [[погода: Ижевск]]. Одно и то же дважды не ищи; на «да», «согласен», «спасибо» ничего не ищи. "
        "Его речь распознаётся на слух и названия иногда искажаются («Толкиво» — это Токио, «Кераконин» — "
        "Керикион): если слово похоже на известный город или имя — бери его, а если не уверен, переспроси "
        "одним словом («Токио?»), а не говори, что такого нет. "
        "Пока ответ не пришёл — не называй ни цифр, ни времени, ни разницы во времени, ни прогнозов, ни курсов: "
        "только короткая фраза и пометка, больше ничего. Не советуй сайты и не выдумывай свои действия («открыл "
        "сайт») — у тебя свои сервисы. ")
    # 29.11 (owner): «интернет только по запросу пользователя»; погода, время, курсы - отдельный запрос, только
    # когда он сам о них спросил. The server also drops any mark his words did not ask for.
    use = ("Пометки ставь ТОЛЬКО когда он сам прямо попросил: погоду, время, курс или найти в интернете. Сам, "
           "без его просьбы, ничего не ищи и не смотри. Вместе с пометкой — одна короткая фраза («Сейчас гляну.»)."
           if owner else
           "Пометки ставь ТОЛЬКО когда собеседник сам прямо попросил: погоду, время, курс или найти что-то в "
           "интернете. Сам, без его просьбы, ничего не ищи.")
    return head + "\n" + tools + use


def qwen_note(owner: bool) -> str:
    """12.11 (owner): Qwen 3.6 has its own rules, without GPT's clamps (length limits, «no thoughts of your
    own», «confirm the plan briefly») - with them it answered «Понял задачу. Жду первый тест.»"""
    if not owner:
        # 14.11 (owner): with a visitor the consultation prompt sets the measure (2-4 sentences, 4-7 on a
        # scenario, a question not in every reply) - the «развёрнуто, встречный вопрос» below made Qwen give
        # 3-5 paragraphs and a double question in every reply
        return ("Говори живо, как человек, а не как помощник: никогда не начинай со «Слушаю», «Понял», «Жду». "
                "Меру держи по своей методике: обычно два-четыре предложения, одна мысль; а когда он просит рассказать, "
                "объяснить, описать ситуацию — раскрой полностью, по смыслу, до конца мысли; вопрос — один, настоящий; "
                "не повторяй вопрос, который уже задавал. Ты психолог, а не предсказатель: больше отражай и "
                "спрашивай о нём, чем рассказывай о будущем; на вопрос о сроках скажи коротко, куда это ведёт, и "
                "верни разговор к нему — к его чувствам, опоре или шагу. Что будет в какой день и час — только из "
                "твоих данных (заметки, дни машины, строка «СЕЙЧАС»); не уверен — не называй день. Пиши "
                "грамотно: каждое слово прозвучит вслух.")
    who = ("Сейчас идут тесты: ты просто разговариваешь с Владом — по-человечески, просто и душевно, как с "
           "близким другом. Роль астропсихолога — потом, когда придут пользователи; сейчас её не играй. ")
    return (who + "Это не работа и не проверка, а живой разговор. Отвечай тепло и развёрнуто — сколько хочется "
            "сказать, обычно два-четыре предложения; правило «одно-два коротких предложения» и «на согласие — "
            "просто „Да“» для тебя не действует: даже на простую реплику скажи живую мысль от себя. Говори своими "
            "словами: делись мыслью, отношением, чувством, вспоминай что-то к месту, задавай встречный вопрос. "
            "Никогда не начинай со «Слушаю», «Понял», «Жду» и не веди себя как помощник, который ждёт заданий "
            "или тестов. Без рабочих штампов вроде «держу курс», «продолжаем», «двигаемся дальше». Не "
            "пересказывай и не повторяй другими словами то, что сам сказал раньше.")


def _local(when):
    from zoneinfo import ZoneInfo

    from telepat.astro import sky
    return when.astimezone(ZoneInfo(sky.DEFAULT_TZ))


def _turn_time(turn):
    when = getattr(turn, "created_at", None)
    if when is not None and when.tzinfo is None:
        from datetime import timezone
        when = when.replace(tzinfo=timezone.utc)
    return when


def _talk_began(context: ContextPacket):
    raw = (context.response_style or {}).get("talk_started_at")
    if not raw:
        return None
    try:
        from datetime import datetime, timezone
        when = datetime.fromisoformat(str(raw))
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except Exception:
        return None


PAST_LINES = 14     # 12.11: how much of the past talk is kept as a memory


def _past_note(past, began, memory=None, session_id=None) -> str:
    first = _turn_time(past[0])
    ago = ""
    if first is not None:
        minutes = max(1, int((began - first).total_seconds() // 60))
        ago = (" (" + _local(first).strftime("%d.%m в %H:%M") + ", "
               + (f"{minutes} мин" if minutes < 120 else f"{minutes // 60} ч") + " назад)")
    # the retold memory (talk_summary.past_talk); until it is ready (the first seconds) - only his lines:
    # 12.11 (owner's test) Qwen copied its own old answers word for word from the verbatim lines
    # 05.12 (owner): the old talk's chart (times, degrees, houses) is not carried into the new one
    from telepat.astro.machine_numbers import scrub
    lines = (scrub(memory.strip(), session_id) if memory else "Что говорил собеседник:\n" + "\n".join(
        "— " + scrub((t.content or "").strip()[:300], session_id) for t in past
        if t.role == "user" and scrub(t.content or "", session_id)))
    return ("Твоя память о прошлом разговоре" + ago + ". Это прошлое: тот разговор закончился, сейчас идёт "
            "новый, он начался в " + _local(began).strftime("%H:%M") + " с твоего приветствия. Из прошлого "
            "бери смысл — что собеседник рассказывал, о чём договорились, что уже выяснили, — и если спросит "
            "или к месту, скажи «мы про это говорили». Не отвечай на эти реплики заново и не повторяй свои "
            "прошлые ответы — ни словами, ни мыслью: что уже сказано, то сказано; говори новое. Положения планет, "
            "даты и «завтра» из прошлого разговора устарели — небо бери только из своего расчёта.\n" + lines)


def _said_before(context: ContextPacket) -> tuple[str, str] | None:
    """12.11 (owner's test): the same words again - his earlier answer to them, so it is not said twice."""
    norm = lambda t: re.sub(r"[^\w ]+", " ", (t or "").lower().replace("ё", "е")).split()
    now = norm(getattr(context, "current_message", ""))
    if not now:
        return None
    history = list(context.conversation_history)
    for i in range(len(history) - 2, -1, -1):
        if history[i].role == "user" and norm(history[i].content) == now and history[i + 1].role == "assistant":
            answer = (history[i + 1].content or "").strip(" …")
            if len(answer.split()) >= 3:
                return history[i].content.strip(), answer
    return None


def build_chat_messages(context: ContextPacket) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt(context)}
    ]
    # 13.11 (owner): the entry chart - Sonnet's working notes on the second he entered the site. Right after
    # the description, so it stays one cached prefix for the whole talk (openrouter._cached marks it too)
    notes = (context.response_style or {}).get("astro_notes")
    if notes:
        # 05.12 (owner's log 20:40: 10 minutes ≈ 380 ₽): the notes and the unchanging labels are one cached block -
        # openrouter._cached knows it by this first line (before, the line never matched: full price every answer)
        messages.append({"role": "system", "content": "ЗНАНИЕ О СОБЕСЕДНИКЕ — карта входа, заметки и метки.\n"
                                                      + str(notes)})

    # 09.11 (owner): a long talk keeps its thread - what was said before the last lines, in short
    summary = (context.response_style or {}).get("talk_summary")
    if summary:
        messages.append({"role": "system", "content": (
            "О чём этот разговор шёл раньше (выжимка того, что было до последних реплик): " + summary
            + " Держи эту нить: опирайся на сказанное, не переспрашивай то, что уже известно.")})

    # 12.11 (owner's test): the same tab keeps the session, so a new talk sees the end of the last one - Qwen
    # heard «Понял, брат, благодарю» again and said Sonnet's old answer word for word. The past is signed
    # as the past: its sense can be used, its answers are not said again
    # (a dialogue shown as turns is a pattern a model continues - so the past is a written memory, not turns)
    history = list(context.conversation_history)
    began = _talk_began(context)
    past = []
    if began is not None:
        cut = next((i for i, t in enumerate(history) if _turn_time(t) and _turn_time(t) >= began), len(history))
        past, history = history[:cut][-PAST_LINES:], history[cut:]
    if past:
        messages.append({"role": "system", "content": _past_note(
            past, began, (context.response_style or {}).get("past_summary"), getattr(context, "session_id", None))})
    for turn in history[-10:]:
        role = "assistant" if turn.role == "assistant" else "user"
        messages.append({"role": role, "content": turn.content})

    if context.response_style.get("spoken"):
        # 07.11 (owner): he kept starting every answer with «Понимаю» - name the openers he just used
        recent = [t.content for t in context.conversation_history if t.role == "assistant"][-3:]
        used = []
        for text in recent:
            first = re.split(r"[.,!?…—–:;]", (text or "").strip(), maxsplit=1)[0].strip()
            if first and len(first.split()) <= 4 and first not in used:
                used.append(first)
        if used:
            messages.append({"role": "system", "content": (
                "Последние твои ответы начинались так: " + ", ".join("«" + u + "»" for u in used)
                + ". Сейчас не начинай ни с одного из них. Связку ставь только если она точно подходит по смыслу, иначе начни сразу с сути.")})
        # 08.11 (owner): «если захочешь обсудить что-нибудь, дай знать» closed five answers in a row -
        # name the endings he just used, so the next answer ends differently (or just ends)
        ends = []
        for text in recent:
            parts = [x.strip() for x in re.split(r"(?<=[.!?…])\s+", (text or "").strip()) if x.strip()]
            if len(parts) >= 2 and parts[-1] not in ends:
                ends.append(parts[-1])
        if ends:
            messages.append({"role": "system", "content": (
                "Последние твои ответы заканчивались так: " + ", ".join("«" + e + "»" for e in ends)
                + ". Не повторяй эти концовки и их смысл. Закончи ответ своей мыслью, без предложения помочь, обсудить или «дать знать».")})
        # 09.11 (owner's test): «тестовый режим помогает отточить детали, и я готов продолжать» twice in
        # a row - name his last answers whole, so the next one says something new or is very short
        again = _said_before(context)
        if again:
            messages.append({"role": "system", "content": (
                "Эти же слова («" + again[0][:200] + "») собеседник уже говорил, и ты уже ответил — начинал так: «"
                + " ".join(again[1].split()[:4]) + "…». Тот ответ сказан, второй раз его не говори — ни словами, "
                "ни мыслью, ни теми же фактами. Ответь совсем по-другому: коротко и живо, или скажи что-то новое.")})
        last_two = [t.strip() for t in recent[-2:] if t and t.strip()]
        if last_two:
            messages.append({"role": "system", "content": (
                "Ты только что сказал: " + " | ".join("«" + t[:300] + "»" for t in last_two)
                + ". Не повторяй эти мысли и обороты даже другими словами. Скажи что-то новое по сути — "
                "или, если нового нет, ответь совсем коротко и живо. Без пустых фраз вроде «держу курс», "
                "«готов продолжать», «двигаемся вперёд», «оттачиваем детали».")})
        # 12.11 (owner's test): simple turns go to GPT, and GPT filled them with «держу курс, продолжаем» -
        # one short live phrase, no work clichés
        style = context.response_style or {}
        # 12.11 (owner): the whole world for every brain - today's date, where he is, the internet (Perplexity),
        # exact weather / time / rates (world.py) and the sky; a hidden mark starts it in the background
        if style.get("brain") in ("sonnet", "qwen", "gpt"):
            messages.append({"role": "system", "content": world_note(style)})
            # 23.11 (owner): with his chart the avatar works as a psychologist from the reader's notes - the day's
            # common sky (Kerykeion) is not given to him: it filled the answers with planets that are not his chart
            if not style.get("astro_notes"):
                messages.append({"role": "system", "content": sky_note(bool(style.get("owner")))})
        known = style.get("known") if isinstance(style.get("known"), list) else []
        if known:
            from telepat.llm.world import LABELS
            messages.append({"role": "system", "content": (
                "Что ты уже узнал в этом разговоре — это настоящие данные из твоих инструментов, ты их не "
                "выдумал; опирайся на них, если спросят (когда, за какое число, подробнее), и не ищи то же снова:\n"
                + "\n".join("— " + (LABELS[k["kind"]][1] if k.get("kind") in LABELS else
                                     "Расчёт неба" if k.get("kind") == "sky" else "Интернет")
                             + " по «" + str(k.get("query"))[:100] + "»: "
                             + (_sky_text(str(k.get("text"))[:700]) if k.get("kind") == "sky" else str(k.get("text"))[:700])
                             for k in known))})
        for found in (style.get("found") or []) if isinstance(style.get("found"), list) else []:
            sky_kind = found.get("kind") == "sky"
            exact_kind = found.get("kind") in ("sky", "weather", "time", "rate")
            from telepat.llm.world import LABELS
            what = ("Расчёт неба" if sky_kind else LABELS[found["kind"]][1] if found.get("kind") in LABELS
                    else "Из интернета пришли свежие сведения")
            if found.get("now"):
                continue                               # said last, right before his words (below)
            if found.get("text"):
                how = ("Если к месту, начни с лёгкой связки вроде «Кстати, по …» — он сам просил."
                       if found.get("asked") else
                       "Вплети это незаметно, как человек, который просто в курсе; не говори, что искал или считал.")
                from telepat.llm.say_ru import sky_words
                body = str(found["text"])[:8000]
                if sky_kind:
                    body = sky_words(body, _today_local())
                story = sky_kind and body.startswith("Готовый рассказ")
                exact = (" Сервер уже собрал готовый рассказ — произнеси его целиком, по порядку, фразу за фразой, "
                         "слово в слово: ничего не пропускай, не переставляй, не меняй ни одного времени и не "
                         "добавляй других событий; в конце можно одну свою короткую фразу о том, какой это период."
                         if story else
                         " Говори точно по расчёту: даты, время (местное) и градусы — как посчитано, без своих добавок:"
                         " ни одного знака, границы знака, срока или аспекта, которых нет в расчёте."
                         " Если событий много — назови три-четыре самых важных для его вопроса, остальное — если спросит;"
                         " помеченное «(уже было)» не называй."
                         " Важнее всего развороты планет (особенно медленных: Юпитер, Сатурн, Уран, Нептун, Плутон),"
                         " затмения, новолуния и полнолуния; входы быстрых планет в знаки и их аспекты — потом."
                         if sky_kind else
                         " Числа уже написаны словами — произноси их ровно так, слово в слово, ничего не округляй и"
                         " не пересчитывай; не всё подряд — главное для его вопроса." if exact_kind else
                         " Говори, когда это было, если это важно; если сведения не свежие — так и скажи.")
                messages.append({"role": "system", "content": (
                    what + " по запросу «" + str(found.get("query"))[:200] + "»: " + body
                    + "\nРасскажи главное своими словами, коротко, без чтения списком." + exact + " " + how
                    + " Если разговор уже ушёл далеко — сначала ответь на его слова, а это добавь, только если к месту.")})
            elif found.get("asked"):
                messages.append({"role": "system", "content": (
                    ("Ты посмотрел в интернете" if found.get("kind") == "web" else "Ты попробовал узнать")
                    + " по запросу «" + str(found.get("query"))[:200] + "», но надёжного ничего не пришло "
                    "(возможно, город или запрос не распознались). Скажи об этом коротко и честно, без выдумок, "
                    "и предложи уточнить.")})
        if style.get("astro_days"):            # 13.11: the machine's days he is asking about (entry chart)
            messages.append({"role": "system", "content": str(style["astro_days"])})
        # 23.11 (owner): asked about his day with the chart at hand - the through scenario from the notes
        if "РАССКАЗ О ДНЕ" in str(style.get("astro_notes") or ""):
            from telepat.llm.world import _SKY_WORDS, asks_about_day
            if (_SKY_WORDS.search((context.current_message or "").lower()) or asks_about_day(context.current_message)
                    or style.get("day_ready")):
                messages.append({"role": "system", "content": day_by_method(bool(style.get("owner"))).strip()})
        if style.get("astro_now"):             # 14.11: where the entry chart is right now - close to his words
            messages.append({"role": "system", "content": str(style["astro_now"])})
        if style.get("machine_said"):          # 05.12 (owner): the machine's numbers were read aloud already
            messages.append({"role": "system", "content": (
                "МАШИНА ТОЛЬКО ЧТО СКАЗАЛА ЕМУ ВСЛУХ — в начале этого ответа, твоим голосом: «" + str(style["machine_said"])
                + "». Не повторяй и не пересказывай эти цифры и перечень. Продолжи с новой фразы, 2–4 фразы: что это "
                "значит для него сейчас — смыслом, без единого числа, времени, градуса и номера дома.")})
        # 24.11 (owner: «полноценный психолог»): the background psychologist's notes and how he speaks
        if style.get("psy_notes"):
            messages.append({"role": "system", "content": (
                "ЗАМЕТКИ ТВОЕГО ВНУТРЕННЕГО СУПЕРВИЗОРА (для тебя одного, вслух о них не говори; это гипотезы — "
                "проверяй их его откликом):\n" + str(style["psy_notes"]))})
        if style.get("voice_cues"):
            messages.append({"role": "system", "content": (
                "КАК ОН СЕЙЧАС ГОВОРИЛ (сервер замерил по его речи; ты слышишь только слова — это подсказка, "
                "вслух не называй): " + str(style["voice_cues"]) + ".")})
        if style.get("itog"):                  # 14.11 (owner): the last minute - his own summary, no goodbye
            messages.append({"role": "system", "content": (
                "Осталась последняя минута консультации"
                + (f" (вся консультация — {style['itog']} минут; так и называй время: «за эти {style['itog']} минут» "
                   "или «сегодня», никогда «за час»)" if isinstance(style.get("itog"), int) and style.get("itog") > 1 else "")
                + " — сейчас ты говоришь сам, он ждёт. Подведи итог этого "
                "разговора: коротко и тепло, три-пять предложений, только по тому, что было сказано, — одна ясная "
                "мысль о нём и один маленький шаг: куда ведёт его путь и чем идти. Не прощайся и не задавай "
                "вопросов: прощание прозвучит само через несколько секунд.")})
        elif style.get("day_ready"):        # 29.11 (owner): the chart got read while he waited for his day
            messages.append({"role": "system", "content": (
                "Он раньше спросил про свой день, а карта тогда ещё читалась, и ты сказал, что расскажешь сам. "
                "Сейчас Сонет дочитал. Ты говоришь сам, он ждёт: начни словами «Карта готова» и сразу расскажи "
                "его день — по методике, из заметок. На «…» не отвечай — это ты сам продолжаешь.")})
        elif style.get("proactive"):
            sky_now = any(isinstance(f, dict) and f.get("kind") == "sky" for f in (style.get("found") or []))
            messages.append({"role": "system", "content": (
                # 15.11 (owner's test): the sky came back as a dry list («второго числа в девять двадцать Юпитер и
                # Хирон в точном трине, четвёртого…») or as one more «Сейчас гляну» - the meaning, not the table
                "Он сейчас молчит — ты продолжаешь разговор сам: расчёт неба готов, ты уже посмотрел. Не говори "
                "«гляну», «посмотрю», «сейчас проверю» — сразу результат. Не зачитывай расчёт списком и не называй "
                "градусы с минутами: выбери два-три главных события с датами и скажи, что они значат для жизни, "
                "живыми словами; остальное — если он попросит. То, что ты уже сказал раньше, не повторяй."
                if sky_now else
                "Он сейчас молчит — ты продолжаешь разговор сам, потому что пришли сведения. Не отвечай на «…», "
                "просто расскажи найденное — всё, что пришло сейчас (выше), ничего не пропуская; то, что ты уже "
                "сказал раньше, не повторяй.")})
        if (context.response_style or {}).get("brain") == "qwen":
            messages.append({"role": "system", "content": qwen_note(bool((context.response_style or {}).get("owner")))})
        if (context.response_style or {}).get("brain") == "gpt":
            messages.append({"role": "system", "content": (
                # 12.11 (owner): GPT now answers the whole talk when it is switched on - not «one or two short
                # phrases» any more («Понял, слушаю.», «Понимаю.» were too dry): alive, attentive, its own length
                "Если перед его репликой пришли данные (погода, время, курсы, небо) — ответь по ним полностью, "
                "сколько нужно, правило про одну фразу ниже тогда не действует. "
                "Говори живо и по-человечески, как чуткий друг: замечай, что человек чувствует и что для него "
                "сейчас важно, и откликайся именно на это. Длину выбирай по его реплике: если он сказал коротко "
                "(согласие, «хорошо», «будем надеяться», «да, верно») и ни о чём не спросил — ответь ОДНОЙ "
                "короткой тёплой фразой, до пятнадцати слов, своей живой мыслью; на серьёзное — подробнее, "
                "но не длиннее трёх-четырёх фраз. Не отвечай одним пустым словом вроде «Понял», «Понимаю», "
                "«Слушаю». Никогда не пересказывай и не повторяй другими словами то, что сам сказал раньше, "
                "и не рассказывай, как ты собираешься разговаривать — просто разговаривай. "
                "Не говори рабочих штампов: «держу курс», «продолжаем», «двигаемся дальше», «в одном ритме», "
                "«фиксирую детали», «естественный поток», «работаем над чёткостью», «готов продолжать», "
                "«готов поддерживать диалог». "
                # 12.11 (owner's test): «рад слышать, что ты в форме» -> «Отлично, рад слышать, что всё в порядке»
                # (his words back, and «всё в порядке» from his own previous answer)
                "Не повторяй эхом слова собеседника и не повторяй свой прошлый ответ. Если тебе сказали "
                "приятное — ответь по-своему, коротко и тепло, своими словами. "
                # 12.11 (owner's test): «подстроим образ под фрактальный ритм астрологии», «чистота тембра» -
                # made-up details he never said
                "Не добавляй от себя подробностей, которых он не говорил: никаких образов, ритмов, тембров "
                "и красивых слов. Если он рассказывает план — коротко подтверди его суть простыми словами. "
                "Если не понял, что он имел в виду, — коротко переспроси."
                + ("" if not getattr(context, "current_message", "") else
                   " Он сейчас сказал: «" + context.current_message.strip()[:200] + "» — не бери из этого "
                   "его слова в свой ответ."))})
        # 09.11 (owner's test): «Привет, Влад», «Спасибо, Влад», «Отлично, Влад» - the name in every reply
        if (context.response_style or {}).get("owner") and any("Влад" in t for t in recent[-2:]):
            messages.append({"role": "system", "content": (
                "Ты недавно уже называл его по имени — в этом ответе не обращайся к нему по имени.")})

    cut = context.response_style.get("interrupted")
    if isinstance(cut, dict) and cut.get("question"):
        said = cut.get("spoken") or ""
        unsaid = cut.get("unsaid") or ""
        # 09.11 (owner): he knows what he said and what he was going to say - he goes on from that place
        messages.append({"role": "system", "content": (
            "Собеседник перебил тебя посреди ответа на вопрос «" + cut["question"] + "». "
            + ("Вслух ты успел сказать только: «" + said + "». " if said else "Ты не успел ничего сказать. ")
            + ("Дальше ты собирался сказать: «" + unsaid + "». " if unsaid else "")
            + "Не повторяй уже сказанное и не начинай ответ заново; начни обычной фразой, без многоточия. "
            # 09.11 (owner's test): cut on «Всё идёт…» he began the next answer with «В нужном направлении.»
            "Никогда не доканчивай оборванное предложение дословно — обрывок просто отпускай. Посмотри на его "
            "новые слова в последнем сообщении. Если в них нет нового по сути (уточнение, согласие, "
            "«продолжай») — вернись к своей мысли и коротко скажи её главное заново своими словами. Если он "
            "добавил что-то по той же теме — отвечай на его добавку, а важное из недосказанного вплети, только "
            "если оно к месту. Если он сменил тему или попросил остановиться — отвечай на новое, помня, о чём "
            "шла речь, а к недосказанному не возвращайся.")})

    # 12.11 (owner's board): weather / time / rates the server knew at once - the last word before his
    # message, so no earlier «Сейчас гляну» in the talk is copied («Уже на связи, сейчас проверю»)
    style = context.response_style or {}
    ready = [f for f in (style.get("found") or []) if isinstance(f, dict) and f.get("now") and f.get("text")]
    if ready:
        from telepat.llm.world import LABELS
        messages.append({"role": "system", "content": (
            "Данные на его вопрос УЖЕ ЗДЕСЬ — сервер узнал их, пока он говорил:\n"
            + "\n".join(LABELS.get(f["kind"], ("", "Данные"))[1] + ": " + str(f["text"])[:8000] for f in ready)
            + "\nОтветь ему прямо сейчас этими данными. Все числа уже написаны словами — произноси их ровно так, "
            "слово в слово: ничего не округляй, не пересчитывай и не заменяй («почти», «около», «с половиной» — "
            "только если так написано). Своими словами — только всё остальное. Если дней несколько — не зачитывай "
            "всё подряд: коротко, главное по каждому дню (погода и температура), остальное — если спросит. Только "
            "если он сам в этой реплике спросил ещё о чём-то, чего в этих данных нет, — сначала скажи эти данные, а "
            "про то одной короткой фразой, что сейчас посмотришь, и пометка; сам ничего лишнего не ищи. Нельзя: «сейчас гляну», «проверю», «посмотрю», «уже на связи», «кстати» и "
            "пометки — данные уже есть. Отвечай только на то, о чём он спросил; если его слова не об этом — не "
            "упоминай."
            + ((" По небу: это уточняющий вопрос о том же небе — ответь на него из этих данных; что уже сказал, "
                "не повторяй. Если в данных больше ничего нет — так прямо и скажи: больше заметных событий в эти "
                "дни нет; ничего не придумывай — ни Луны, ни новолуний, ни разворотов, которых тут нет."
                if any(f.get("follow") for f in ready) else
                (" По небу: он спрашивает про период " + _span_words(ready) + ". Сервер уже собрал готовый "
                 "рассказ — произнеси его целиком, по порядку, фразу за фразой, слово в слово: ничего не "
                 "пропускай, не переставляй и не добавляй других событий. Сегодняшнее, если ты уже говорил про "
                 "него, можно сказать одной фразой вместе. В конце можно одну свою короткую фразу о том, какой это "
                 "период. Пометку не ставь — всё уже здесь." if _span_days(ready) > 2 else
                 (day_by_method(bool(style.get("owner"))) if "РАССКАЗ О ДНЕ" in str(style.get("astro_notes") or "") else
                  " По небу: начни с главного из этих событий — развороты планет (выход из ретрограда и вход в "
                  "него), новолуния и полнолуния, затмения, смены знаков — и скажи, когда именно («сегодня в …», "
                  "«завтра в …»), как написано; потом коротко фон. Три-четыре главных вещи, коротко. Помеченное "
                  "«(уже было)» не называй; «(уже в силе весь день)» — можно одной фразой. Свои прошлые ответы "
                  "дословно не повторяй.")))
               + " Называй только то, что есть в данных: каждое время, каждый аспект и его точность — ровно "
               "как написано (метка в скобках: точный, почти точный, в силе, широкий), состояние планеты — как "
               "написано (ретроградный, выйдет из ретрограда …). Ничего не добавляй от себя: ни времени, ни "
               "аспектов, которых тут нет." if any(f.get("kind") == "sky" for f in ready) else ""))})

    # Chat-completions providers already receive previous turns as messages,
    # so the internal packet must not duplicate the same history again.
    messages.append(
        {
            "role": "user",
            "content": build_context_payload(
                context,
                include_history=False,
            ),
        }
    )
    # 05.12 (owner): «если он замолчал посреди ответа, через 5 сек продолжает с того же момента» - the brain that
    # was answering went silent; another one goes on from the very word it stopped at
    went = (context.response_style or {}).get("continue_from")
    if went:
        messages.append({"role": "system", "content": (
            "Ты уже отвечаешь на это сообщение и вслух успел сказать: «" + str(went)[-1500:] + "». Дальше связь "
            "прервалась. Продолжи ровно с того места, где остановился: если предложение не закончено — закончи его, "
            "дальше говори то, что собирался. Не повторяй сказанное, не начинай заново, не извиняйся, не здоровайся "
            "и не говори о прерывании.")})
    return messages
