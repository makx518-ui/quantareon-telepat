"""06.12 (owner: «такие ошибки непростительны»): the reader (Haiku) wrote «Марс и Венера тянут в разные стороны» while
the machine had them in a sextile (a door between love and will), and left out the tightest aspect of the chart
(Pluto opposite the ascendant, 0.23°). A prompt alone does not hold a small model, so the machine guards it twice:

1. key_block(): for every section the machine itself picks the 3-5 tightest aspects to that section's points, with
   their character and sense - the reader writes from them first;
2. check(): every place where the notes tie two points together (in «Основание» by an aspect word, in the text by
   words of help or of strife) is compared with the machine's own aspects. A tie the machine does not have, or of the
   other character, is an error; the section goes back to the reader with the error named (see entry_notes)."""
from __future__ import annotations

import re

# the machine's names -> one key
_MACHINE = {"Солнце": "Солнце", "Луна": "Луна", "Меркурий": "Меркурий", "Венера": "Венера", "Марс": "Марс",
            "Юпитер": "Юпитер", "Сатурн": "Сатурн", "Уран": "Уран", "Нептун": "Нептун", "Плутон": "Плутон",
            "Хирон": "Хирон", "ASC": "ASC", "Асцендент": "ASC", "MC": "MC", "IC": "IC", "DSC": "DSC", "DS": "DSC",
            "Сев.Узел": "Сев.Узел", "Юж.Узел": "Юж.Узел", "Белая Луна": "Белая Луна", "Чёрная Луна": "Чёрная Луна",
            "Черная Луна": "Чёрная Луна"}
RU = {"ASC": "асцендент", "MC": "середина неба", "IC": "основание неба", "DSC": "десцендент",
      "Сев.Узел": "северный узел", "Юж.Узел": "южный узел"}
KINDS = {"соединение": "слияние", "секстиль": "помощь", "трин": "помощь", "квадрат": "спор", "оппозиция": "спор"}
_KIND_WORDS = {"соединени": "соединение", "слияни": "соединение", "секстил": "секстиль", "трин": "трин", "квадрат": "квадрат",
               "оппозици": "оппозиция"}

_ASPECT_LINE = re.compile(r"▶\s*(.+?)\s+(соединение|секстиль|трин|квадрат|оппозиция)\s+(.+?)\s*·\s*орб\s*([0-9.]+)°")

# names in the reader's Russian text (any case ending); the two «Луны» are found first and taken out
_SPECIAL = [("Белая Луна", re.compile(r"бел\w*\s+лун\w*", re.I)),
            ("Чёрная Луна", re.compile(r"(?:чёрн|черн)\w*\s+лун\w*|лилит\w*", re.I)),
            ("Сев.Узел", re.compile(r"северн\w*\s+узл\w*|северн\w*\s+узел|сев\.?\s*узел\w*", re.I)),
            ("Юж.Узел", re.compile(r"южн\w*\s+узл\w*|южн\w*\s+узел|юж\.?\s*узел\w*", re.I)),
            ("MC", re.compile(r"\bmc\b|середин\w*\s+неба|медиан\w*", re.I)),
            ("IC", re.compile(r"\bic\b|основани\w*\s+неба", re.I)),
            ("ASC", re.compile(r"асцендент\w*|\basc\b", re.I))]
_PLAIN = [("Солнце", r"солнц\w*"), ("Луна", r"лун(?:а|ы|е|у|ой|ою)\b"), ("Меркурий", r"меркури\w*"),
          ("Венера", r"венер\w*"), ("Марс", r"марс\w*"), ("Юпитер", r"юпитер\w*"), ("Сатурн", r"сатурн\w*"),
          ("Уран", r"уран(?:а|у|ом|е)?\b"), ("Нептун", r"нептун\w*"), ("Плутон", r"плутон\w*"),
          ("Хирон", r"хирон\w*")]
_PLAIN = [(k, re.compile(r"\b" + p, re.I)) for k, p in _PLAIN]

# what the text says about a tie
_STRIFE = re.compile(r"в\s+разные\s+стороны|спор|конфликт|противореч|тянут?\s+врозь|борют|борьб|столкн|"
                     r"против\s+друг|мешают\s+друг|не\s+ладят|разрыва", re.I)
_HELP = re.compile(r"помога|поддерж|открыва\w*\s+двер|в\s+лад|ладят|союз|заодно|гармони|усилива\w*\s+друг|"
                   r"дополня", re.I)

# which points each section stands on (the reader's headings)
SECTION_POINTS = {
    "НАМЕРЕНИЕ": ("ASC", "MC"),
    "ОТКУДА И КУДА": ("Сев.Узел", "Юж.Узел", "Белая Луна", "Чёрная Луна", "Хирон"),
    "ЧУВСТВА": ("Луна",),
    "ЛИЧНОСТЬ": ("Солнце", "ASC"),
    "ПЛАНЕТЫ": ("Меркурий", "Венера", "Марс", "Юпитер", "Сатурн", "Уран", "Нептун", "Плутон"),
    "РЕЗЮМЕ ДНЯ": (),
}


def _key(name: str) -> str:
    name = name.strip()
    return _MACHINE.get(name, name)


def parse(polka: str) -> list[dict]:
    """The machine's aspects (one per pair, the tightest), with what each one carries and means."""
    lines = (polka or "").split("\n")
    out: dict[frozenset, dict] = {}
    for i, line in enumerate(lines):
        m = _ASPECT_LINE.search(line)
        if not m:
            continue
        a, kind, b, orb = _key(m.group(1)), m.group(2), _key(m.group(3)), float(m.group(4))
        if a == b:
            continue
        nesyot = smysl = ""
        for nxt in lines[i + 1:i + 8]:
            if "▶" in nxt:
                break
            s = nxt.strip()
            if s.startswith("НЕСЁТ:"):
                nesyot = s[6:].strip()
            elif s.startswith("◆ СМЫСЛ СВЯЗИ:"):
                smysl = s[len("◆ СМЫСЛ СВЯЗИ:"):].strip()
        pair = frozenset((a, b))
        if pair not in out or orb < out[pair]["orb"]:
            out[pair] = {"a": a, "b": b, "kind": kind, "orb": orb, "nesyot": nesyot, "smysl": smysl}
    return sorted(out.values(), key=lambda x: x["orb"])


def _ru(name: str) -> str:
    return RU.get(name, name)


def key_block(aspects: list[dict], per_section: int = 5) -> str:
    """The tightest aspects for each section's points - written by the machine, so nothing strong is lost."""
    if not aspects:
        return ""
    rows = []
    for title, points in SECTION_POINTS.items():
        pick = [x for x in aspects if not points or x["a"] in points or x["b"] in points][:per_section]
        if not pick:
            continue
        rows.append(f"«{title}»:")
        for x in pick:
            rows.append(f"  • {_ru(x['a'])} {x['kind']} {_ru(x['b'])} — {KINDS[x['kind']]}"
                        + (f"; {x['nesyot']}" if x["nesyot"] else "") + (f"; смысл: {x['smysl']}" if x["smysl"] else ""))
    return ("ГЛАВНЫЕ СВЯЗИ ПО РАЗДЕЛАМ (машина выбрала самые точные аспекты; опирайся прежде всего на них, самые первые — "
            "самые сильные):\n" + "\n".join(rows))


def mentions(text: str) -> list[str]:
    """The points named in a piece of the reader's text, in order, once each."""
    found: list[tuple[int, str]] = []
    rest = text
    for name, rx in _SPECIAL:
        for m in rx.finditer(rest):
            found.append((m.start(), name))
        rest = rx.sub(lambda m: " " * len(m.group(0)), rest)
    for name, rx in _PLAIN:
        for m in rx.finditer(rest):
            found.append((m.start(), name))
    seen, out = set(), []
    for _, name in sorted(found):
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def _aspect_of(aspects: list[dict], a: str, b: str) -> dict | None:
    pair = frozenset((a, b))
    return next((x for x in aspects if frozenset((x["a"], x["b"])) == pair), None)


# figures of several points and aspects «по знаку» (the machine lists them apart) are not one exact aspect - skipped
_T_SQUARE = re.compile(r"т-образн|тау\w*-?\s*квадрат|т-?\s*квадрат|\bтау\w*\b|больш\w*\s+трин|бисекстил|йод|"
                       r"стеллиум|конфигурац|кольц\w*|по\s+знаку|к\s+узлам|с\s+узлами", re.I)


def basis_ties(basis: str) -> list[tuple[str, str | None, str, str | None]]:
    """(the words, point, point, aspect or None) for every tie «Основание» names:
    «квадрат Венеры к асценденту и Плутону» -> Венера–ASC, Венера–Плутон (the points before «к» tie to those after it);
    «квадрат Марса и Урана» -> Марс–Уран; «квадрат Плутона и трин к середине неба» -> two aspects of the point the line
    is about (the last point named before: «асцендент во Льве, …»); «Сатурн в падении, оппозиция Белой Луны» ->
    Сатурн–Белая Луна; «квадрат и оппозиция Чёрной Луны и Сатурна» - two aspect words for two points: only that some
    aspect ties them (None). A T-square is a figure, not one aspect - skipped."""
    out: list[tuple] = []
    last = None                                         # the point the line spoke of most recently
    first = (mentions(basis) or [None])[0]               # the point the line is about
    for clause in re.split(r"[,;]", basis or ""):
        names_here = mentions(clause)
        if _T_SQUARE.search(clause):
            last = names_here[-1] if names_here else last
            continue
        kinds = [k for w, k in _KIND_WORDS.items() if w in clause.lower()]
        pieces = [clause]
        bits = re.split(r"\s+и\s+", clause)
        if len(kinds) > 1 and len(bits) > 1 and all(
                any(w in b.lower() for w in _KIND_WORDS) and mentions(b) for b in bits):
            pieces = bits                               # «квадрат Плутона и трин к середине неба»
        for piece in pieces:
            low = piece.lower()
            found = [k for w, k in _KIND_WORDS.items() if w in low]
            names = mentions(piece)
            if not found:
                last = names[-1] if names else last
                continue
            kind = found[0] if len(found) == 1 else None
            to = re.search(r"\sк\s+(.+)$", piece)
            if to and mentions(to.group(1)):
                targets = mentions(to.group(1))
                subjects = [n for n in mentions(piece[:to.start()]) if n not in targets]
                if subjects:
                    for a in subjects:
                        for b in targets:
                            out.append((piece.strip(), a, b, kind))
                else:
                    cands = [c for c in dict.fromkeys([last, first]) if c]
                    for b in targets:
                        if [c for c in cands if c != b]:
                            out.append((piece.strip(), [c for c in cands if c != b], b, kind))
            elif len(names) >= 2:
                out.append((piece.strip(), names[0], names[1], kind))
            elif len(names) == 1 and (last or first):
                cands = [c for c in dict.fromkeys([last, first]) if c and c != names[0]]
                if cands:
                    out.append((piece.strip(), cands, names[0], kind))
            if names:
                last = last if (len(names) == 1 and not to) else names[-1] if not to else last
    return out


def _sections(notes: str) -> list[tuple[str, str]]:
    parts = re.split(r"^##\s+(.+?)\s*$", notes or "", flags=re.M)
    return [(parts[i].strip(), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def check(notes: str, aspects: list[dict]) -> dict[str, list[str]]:
    """{section title: [errors]} - every tie of two points in the notes compared with the machine's aspects."""
    if not aspects:
        return {}
    errors: dict[str, list[str]] = {}
    for title, body in _sections(notes):
        errs: list[str] = []
        basis = ""
        m = re.search(r"\*\*Основание:\*\*(.*)", body)
        if m:
            basis = m.group(1)
        # 1) «Основание»: every aspect it names, with the two points it ties
        anchors = list(SECTION_POINTS.get(title, ()))[:2]
        for clause, a, b, kind in basis_ties(basis):
            if isinstance(a, list):           # «секстиль Урана» after «асцендент…, управитель Солнце…»: whose?
                cands = [c for c in dict.fromkeys(a + anchors) if c != b]
                fits = [c for c in cands if (x := _aspect_of(aspects, c, b)) and (not kind or x["kind"] == kind)]
                if fits:
                    continue
                near = next((c for c in cands if _aspect_of(aspects, c, b)), None)
                a = near or (cands[0] if cands else None)
                if a is None:
                    continue
            real = _aspect_of(aspects, a, b)
            if real is None:
                errs.append(f"в «Основании» «{clause}»: у машины между {_ru(a)} и {_ru(b)} аспекта нет")
            elif kind and real["kind"] != kind and not (kind == "квадрат" and _T_SQUARE.search(clause)
                                                and real["kind"] in ("квадрат", "оппозиция")):
                errs.append(f"в «Основании» «{clause}»: у машины между {_ru(a)} и {_ru(b)} не {kind}, "
                            f"а {real['kind']} ({KINDS[real['kind']]})")
        # 2) the text: two points tied by words of strife or of help
        text = body.replace(m.group(0), "") if m else body
        for sentence in re.split(r"(?<=[.!?…])\s+", text):
            names = [n for n in mentions(sentence)]
            if len(names) < 2:
                continue
            strife, help_ = bool(_STRIFE.search(sentence)), bool(_HELP.search(sentence))
            if not (strife or help_):
                continue
            for i in range(len(names)):
                for j in range(i + 1, len(names)):
                    a, b = names[i], names[j]
                    real = _aspect_of(aspects, a, b)
                    said = "спор" if strife and not help_ else "помощь" if help_ and not strife else None
                    if real is None:
                        errs.append(f"«{sentence.strip()[:160]}»: у машины между {_ru(a)} и {_ru(b)} аспекта нет — "
                                    f"связь между ними писать нельзя")
                    elif said and KINDS[real["kind"]] not in (said, "слияние"):
                        errs.append(f"«{sentence.strip()[:160]}»: у машины {_ru(a)} {real['kind']} {_ru(b)} — это "
                                    f"{KINDS[real['kind']]}, а не {said}")
        if errs:
            errors[title] = errs
    return errors


def drop_wrong_sentences(notes: str, errors: dict[str, list[str]]) -> str:
    """The last resort after a rewrite that is still wrong: the wrong sentences (and the wrong pieces of «Основание»)
    are taken out of the notes."""
    out = notes
    for errs in errors.values():
        for e in errs:
            b = re.match(r"в «Основании» «(.+?)»: ", e)
            if b:
                piece = b.group(1)
                out = re.sub(r"(,\s*|\s+и\s+)?" + re.escape(piece), "", out, count=1)
                continue
            m = re.match(r"«(.+?)»: ", e)
            if m:
                piece = m.group(1)
                idx = out.find(piece)
                if idx >= 0:
                    end = out.find(".", idx + len(piece) - 1)
                    out = out[:idx] + out[(end + 1 if end >= 0 else idx + len(piece)):].lstrip()
    return out


def replace_sections(notes: str, fresh: str) -> str:
    """The rewritten sections take the place of the old ones; the rest stays as it was."""
    new = dict(_sections(fresh))
    parts = re.split(r"^(##\s+.+?\s*)$", notes, flags=re.M)
    for i in range(1, len(parts) - 1, 2):
        title = re.sub(r"^##\s+", "", parts[i]).strip()
        if title in new:
            parts[i + 1] = "\n" + new[title].strip("\n") + "\n\n"
    return "".join(parts).strip()
