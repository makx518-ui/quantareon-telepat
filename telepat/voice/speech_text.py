"""Turn a chat-style reply into plain speech and split it into sentences for phrase-by-phrase TTS."""
from __future__ import annotations

import re

_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def to_spoken(text: str) -> str:
    out = []
    # 09.11 (live check): the model once put an invisible NUL into «Слышу тебя чётко.\x00»
    for line in _CONTROL.sub("", str(text or "")).replace("\r", "").split("\n"):
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^#{1,6}\s*", "", line)                    # headings
        line = re.sub(r"^(?:[-*•–—]|\d{1,2}[.)])\s+", "", line)   # list markers
        line = re.sub(r"(\*\*|__|\*|_|`)(.+?)\1", r"\2", line)      # bold / italic / code
        line = line.replace("**", "").replace("`", "")
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)        # links -> their text
        line = _EMOJI.sub("", line).strip()
        # 09.11: going on after an interruption he started with «…раздели задачу» - no dots at the start
        line = re.sub(r"^(?:…|\.{2,})\s*", "", line)
        # 08.11: a phrase cut right after a dash («детали —») became «детали —.» - keep the flow with a comma
        line = re.sub(r"\s*[—–-]+\s*$", ",", line)
        if line and line[-1] not in ".!?…:;,":
            line += "."
        if line.endswith(":"):
            line = line[:-1] + "."
        out.append(line)
    spoken = " ".join(out)
    return re.sub(r"\s{2,}", " ", spoken).strip()


def split_sentences(text: str, *, min_chars: int = 25) -> list[str]:
    """Sentences for TTS; very short ones are glued to the next so the voice keeps its flow."""
    parts = [p.strip() for p in re.split(r"(?<=[.!?…])\s+", text.strip()) if p.strip()]
    merged: list[str] = []
    buf = ""
    for part in parts:
        buf = f"{buf} {part}".strip() if buf else part
        if len(buf) >= min_chars:
            merged.append(buf)
            buf = ""
    if buf:
        if merged:
            merged[-1] = f"{merged[-1]} {buf}"
        else:
            merged.append(buf)
    return merged


# ---- Turn-taking helpers, carried over from the site voice assistant (quantareon-engine voice.py:
# _мысль_не_закончена, _ХВОСТЫ_НЕЗАКОНЧЕННОСТИ, _СЛОВА_ПАУЗЫ, _приклеить) ----

_UNFINISHED_TAILS = {
    # conjunctions and links
    "и", "а", "но", "да", "или", "либо", "что", "чтобы", "чтоб", "если",
    "когда", "пока", "хотя", "потому", "поэтому", "затем", "также", "тоже",
    "значит", "то", "как", "чем", "нежели", "будто", "словно", "ведь",
    # prepositions
    "в", "во", "на", "с", "со", "к", "ко", "по", "за", "из", "от", "до",
    "для", "про", "о", "об", "обо", "при", "над", "под", "перед", "между",
    "через", "без", "у", "около", "возле", "среди", "против", "ради",
    # openers that break off
    "это", "вот", "ну", "типа", "короче", "например", "кстати", "давай",
    "давайте", "надо", "нужно", "можно", "хочу", "хотел", "хотела",
    "мне", "тебе", "ему", "им", "нам", "вам", "свой", "своя", "мой", "моя",
    # pronouns at the end - he goes on
    "ты", "я", "он", "она", "оно", "они", "мы", "вы", "меня", "тебя",
    "его", "её", "их", "нас", "вас", "себя", "который", "которая", "которые",
}

_LINK_WORDS = {
    "и", "а", "но", "или", "либо", "что", "чтобы", "чтоб", "если", "когда", "потому",
    "поэтому", "хотя", "чем", "будто", "словно",
    "в", "во", "на", "с", "со", "к", "ко", "по", "за", "из", "от", "до", "для", "про",
    "о", "об", "обо", "при", "над", "под", "перед", "между", "через", "без", "у", "около",
}

# Words after which a person nearly always continues - they outweigh the full stop
# that recognition puts at the end of every phrase ("Подожди." is not the end).
# 29.11 (owner): «выбрось» - no words make him wait longer; the judge by meaning decides
_PAUSE_WORDS: set[str] = set()


def thought_unfinished(text: str) -> bool:
    """Does it look like the person broke off mid-thought?"""
    t = (text or "").strip()
    if not t:
        return False
    words = re.findall(r"[\w'-]+", t.lower())
    if words and words[-1] in _PAUSE_WORDS:
        return True
    if t[-1] in ",-—–:;":
        return True
    # Recognition puts "." or "?" after every phrase, so "Я хотел спросить, что?" still
    # breaks off on a conjunction or preposition - but "Как ты?" (a pronoun) is complete.
    if words and len(words) >= 2 and words[-1] in _LINK_WORDS:
        return True
    if t[-1] in ".!?…":
        return False
    if not words:
        return False
    if words[-1] in _UNFINISHED_TAILS:
        return True
    return len(words) <= 1


# 08.11 (owner): «дай договорить» - by meaning, not by the clock.
# Short replies that are complete on their own (answer at once if nothing else follows).
_COMPLETE_SHORT = {
    "да", "нет", "ага", "угу", "понял", "поняла", "понятно", "ясно", "согласен", "согласна",
    "спасибо", "привет", "здравствуй", "здравствуйте", "пока", "хорошо", "ладно", "окей", "ок",
    "конечно", "верно", "точно", "отлично", "супер", "класс", "здорово", "именно", "так", "брат",
    "дружище", "давай", "продолжай", "стоп", "хватит",
}
# Confirmation words: he may go on after them, but often doesn't - wait only a little.
_CONFIRM = {"да", "понял", "поняла", "понятно", "ясно", "ладно", "хорошо", "окей", "ок", "ага", "угу",
            "конечно", "верно", "точно", "именно", "согласен", "принято", "добро", "отлично", "супер",
            "класс", "здорово", "так"}


# 09.11 (owner): interruption as in LiveKit / Vapi. Said while the avatar speaks (or prepares the
# answer), nods - «угу», «ага», «да», «понятно» - never stop him: he goes on. Stop words - «стоп»,
# «подожди», «погоди», «хватит» - stop him at once, and he waits silently for what comes next
# (no answer to the word «стоп» itself). The browser keeps the same two lists.
BACKCHANNEL = {
    "угу", "ага", "агась", "мгм", "угум", "да", "ну", "так", "ясно", "ясненько", "понятно", "понял",
    "поняла", "хорошо", "ладно", "окей", "ок", "конечно", "верно", "точно", "именно", "правильно",
    "согласен", "согласна", "интересно", "ого", "вау", "ух", "мм", "ммм", "хм", "хмм", "кхм", "кхе",
    "э", "ээ", "эээ",
    "эм", "а",
    "отлично", "супер", "класс", "здорово", "прекрасно", "замечательно", "чудесно",   # 15.11: «Отлично.» stopped him
    "вот",   # 15.11 (owner's first booked talk): «Вот.» said over him stopped the answer and it began again
}
ADDRESS = {"брат", "братан", "братишка", "дружище", "друг", "влад"}
# 29.11 (owner): «только явные: стоп, стой, подожди, погоди, остановись, дай подумать. Всё. Остальные слова как
# слова» - nothing else stops him or makes him wait («смотри», «посмотри», «слушай», «скажи», «хватит» are words)
STOP_WORDS = {
    "стоп", "стой", "стойте", "подожди", "подождите", "погоди", "погодите", "остановись", "остановитесь",
}
_THINK_STOP = re.compile(r"\bдай(?:те)? подумать\b")
# words that may go with a stop word and still mean only «stop» («нет, стоп», «так, подожди»)
_STOP_COMPANY = {"нет", "ну", "так", "пожалуйста", "одну", "давай", "ой", "все", "минуту", "брат",
                 "дружище", "ка", "меня", "ты", "братан", "братишка", "друг", "влад"}


def speech_words(text: str) -> list[str]:
    """The words of a phrase, lower case, «ё» as «е», split on hyphens («ага-ага»)."""
    return re.findall(r"[^\W\d_]+", (text or "").lower().replace("ё", "е"))


def is_backchannel(text: str) -> bool:
    """Only nods - «угу», «ага, понятно», «да-да». 09.11 (owner's test): «Понял?» with a question
    mark is a question to the avatar, not a nod."""
    if (text or "").strip().endswith("?"):
        return False
    words = speech_words(text)
    # 12.11 (owner's test): «Верно, брат» stopped him - an address word next to a nod is still a nod;
    # an address alone («Брат!») is a call to him
    nods = [w for w in words if w in BACKCHANNEL]
    return bool(nods) and all(w in BACKCHANNEL or w in ADDRESS for w in words)


# 15.11 (owner's test): cut mid-answer, then «Ты услышал меня?» / «Что по здоровью, я спросил?» - he wants the
# answer that was cut, not a new one («Я просто ждал, когда твои мысли дойдут до конца»)
_GO_ON = re.compile(r"^(ну\s+)?(и\s+)?(ты\s+)?(меня\s+)?(слышишь|услышал|слышал|тут|здесь)(\s+меня)?\s*\??$|^(алло|ау|ну|и|дальше|продолжай|"
                    r"продолжи|говори|и что|ну и|так и что|что дальше)\s*[?.!…]*$|"
                    # 05.12 (owner's log 20:57: «Да, рассказывай» heard as «Да, рассказывали» - the January answer was
                    # left cut): «да, рассказывай», «давай дальше», «продолжаем, брат»
                    r"^((да|ну|ну да|давай|так|ага|угу)\s+)*(дальше|продолжай\w*|продолжи|продолжаем|говори|рассказыва\w*|"
                    r"расскажи|слушаю|давай дальше|и что дальше|что дальше)(\s+(дальше|брат|дружище|пожалуйста))*\s*$", re.I)


def wants_the_rest(text: str) -> bool:
    """A nod, «продолжай», «ты меня слышишь?» - after a cut answer he wants its rest."""
    t = re.sub(r"[,.!?…]+", " ", (text or "").lower().replace("ё", "е")).strip()
    return is_backchannel(text) or bool(_GO_ON.match(t))


# 24.11 (owner's test): «Понял», «Хорошо» over the avatar - he has heard enough: the avatar stops and waits,
# it does not say the rest («угу», «ага», «да» - he listens on: the avatar goes on)
ACK_ENOUGH = {"понял", "поняла", "понятно", "понятненько", "хорошо", "ясно", "ясненько", "ладно", "окей", "ок",
              "спасибо", "принял", "приняла", "услышал", "услышала", "отлично", "супер", "класс"}


def is_ack_enough(text: str) -> bool:
    """Only «понял / хорошо / ясно» (with «брат», «да», «так»…): he has heard enough."""
    words = speech_words(text)
    return (any(w in ACK_ENOUGH for w in words)
            and all(w in ACK_ENOUGH or w in BACKCHANNEL or w in ADDRESS for w in words))


def is_stop_only(text: str) -> bool:
    """Only «stop» - «Стоп.», «Подожди.», «Нет, погоди, брат», «Дай подумать» (29.11: nothing else)."""
    words = speech_words(_THINK_STOP.sub("стоп", " ".join(speech_words(text))))
    return (any(w in STOP_WORDS for w in words)
            and all(w in STOP_WORDS or w in BACKCHANNEL or w in _STOP_COMPANY for w in words))


def thought_wait(text: str, *, soft: float = 0.8, hard: float = 1.6) -> float:
    """How long to wait for him to go on: 0 - the thought is complete; soft - a confirmation he
    may continue; hard - he clearly broke off (comma, «и», «что», «чтобы», a pronoun, a scrap)."""
    t = (text or "").strip()
    if not t:
        return 0.0
    words = re.findall(r"[\w'-]+", t.lower())
    if thought_unfinished(t):
        if words and words[-1] in _CONFIRM and t[-1] not in ",-—–:;":
            # «Понял, да?», «Согласен?» - a question to him: answer at once
            return 0.0 if t.endswith("?") else soft
        return hard
    # the last piece is a scrap of one or two words that is not a complete reply on its own
    # («Всё.», «Мы с тобой.», «Да, именно так. Все»)
    last = [p for p in re.split(r"(?<=[.!?…])\s+", t) if p.strip()][-1]
    lw = re.findall(r"[\w'-]+", last.lower())
    if len(lw) <= 2 and not t.endswith("?") and not any(w in _COMPLETE_SHORT for w in lw):
        return hard
    return 0.0


def glue_text(old: str, new: str) -> str:
    """Join two pieces of speech without doubling (Deepgram sends overlapping pieces)."""
    old = (old or "").strip()
    new = (new or "").strip()
    if not old:
        return new
    if not new:
        return old
    if new.startswith(old):
        return new
    if old.startswith(new) or old.endswith(new):
        return old
    # 06.12 (owner's log: «Да, пока все так же. Пока все так же. Жду перемен…»): the recognizer sent the end of the
    # last piece again at the start of the next one - the words the two share are said once
    def norm(w: str) -> str:
        return re.sub(r"[^\wё]", "", w.lower().replace("ё", "е"))
    ow, nw = old.split(), new.split()
    on, nn = [norm(w) for w in ow], [norm(w) for w in nw]
    if " ".join(nn).startswith(" ".join(on)):
        return new
    for k in range(min(len(ow), len(nw)), 1, -1):
        if on[-k:] == nn[:k]:
            return " ".join(ow + nw[k:]) if len(nw) > k else old
    return old + " " + new


# 12.11 (owner): GPT in simple turns kept saying work clichés («Слушаю, держу курс, продолжаем», «будем
# двигаться в одном ритме, фиксируя детали и поддерживая естественный поток») although the prompt forbids
# them. A clause that is only such a cliché is cut out before it is spoken; the rest of the phrase stays.
_CLICHES = [
    r"(держу|держим|держать) (курс|линию|фокус|ритм)",
    r"(продолжаем|продолжим|будем продолжать)( работать| работу| тесты| тестировать| дальше| в том же духе| двигаться)?",
    r"(двигаемся|движемся|будем двигаться|двигаться) (вперед|дальше|в одном ритме|вместе)( вместе| дальше)?",
    r"в одном ритме", r"(я )?готов (продолжать|продолжить|работать|слушать|двигаться)( дальше)?",
    r"(отта?чива\w*|шлифу\w*|фиксиру\w*|фиксиру\w*) (детал\w*|процесс\w*)",
    r"(поддержива\w* )?естественн\w* поток\w*", r"фиксиру\w* (детал\w*|точк\w*|момент\w*)",
    r"((продолжаем|будем) )?работа\w* над (естественност\w*|четкост\w*|детал\w*)( и (естественност\w*|четкост\w*|детал\w*))?",
    # 12.11 (live check): «Всё идёт по плану», «чувствуем синхрон»
    r"(все|всё) (идет|идёт|движется) (по плану|как надо|своим чередом)", r"(все|всё) (под контролем|по плану)",
    r"(чувствуем|чувствую|держим|ловим|поймали) (синхрон\w*|ритм|волну)", r"(мы )?(в синхроне|на одной волне|на связи)",
    r"(работаем|работаю) дальше", r"(давай )?(проверять|проверим) детали",
]
_CLICHE_RE = [re.compile(r"^(и |а |но |да |так что )?" + c + r"$") for c in _CLICHES]
# 12.11 (owner's test): «держу фокус на текущих настройках» - a clause that begins with these is filler whole
_CLICHE_START = [re.compile(r"^(и |а |так что )?(держу|держим) (курс|фокус|линию|ритм)\b"),
                 re.compile(r"^(я )?готов (продолжать|продолжить|двигаться)\b")]


# 12.11 (check): GPT kept sending him to sites («Попробуй открыть gismeteo.ru») though it has its own
# services - a sentence with a site address is not said aloud
_SITE = re.compile(r"\b[\w-]+\.(ru|com|org|net|рф|io|info|me|tv)\b|яндекс[\s.-]*погод|gismeteo|гисметео|"
                   r"weather\.com|википеди|wikipedia", re.I)


def drop_cliches(phrase: str) -> str:
    """«Слушаю, держу курс, продолжаем.» -> «Слушаю.»; a phrase made only of clichés -> "".
    A phrase without clichés comes back exactly as it was."""
    text = (phrase or "").strip()
    if not text:
        return ""
    if _SITE.search(text):
        text = " ".join(x for x in re.split(r"(?<=[.!?…])\s+", text) if not _SITE.search(x)).strip()
        if not text:
            return ""
    parts = re.split(r"([,;:.!?…—–]+\s*)", text)       # clause, separator, clause, separator, ...
    kept: list[tuple[str, str]] = []
    dropped = False
    for i in range(0, len(parts), 2):
        clause = parts[i]
        sep = parts[i + 1] if i + 1 < len(parts) else ""
        norm = re.sub(r"\s+", " ", clause.lower().replace("ё", "е")).strip(" ,.;:!?…—–-")
        bits = [b.strip() for b in re.split(r"\s+и\s+", norm) if b.strip()]
        if norm and (any(r.match(norm) for r in _CLICHE_RE) or any(r.match(norm) for r in _CLICHE_START)
                     or (len(bits) > 1 and all(any(r.match(b) for r in _CLICHE_RE) for b in bits))):
            dropped = True
            if kept and sep.strip()[:1] in ".!?…" and sep.strip():   # the sentence end stays
                kept[-1] = (kept[-1][0], sep)
            continue
        if clause.strip():
            kept.append((clause.strip(), sep))
    if not dropped:
        return text
    # «Всё по плану, брат.» -> not «Брат.»: a bare address word is not a phrase
    if all(c.lower().replace("ё", "е").strip(" ,.!?…") in {"брат", "влад", "дружище", "друг", "слушай"}
           for c, _ in kept):
        kept = []
    if not kept:
        return ""
    out = "".join(c + (sep if sep.strip() else " ") for c, sep in kept).strip()
    out = out.rstrip(" ,;:—–-")
    if out and out[-1] not in ".!?…":
        out += text[-1] if text[-1] in ".!?…" else "."
    return out[0].upper() + out[1:]
