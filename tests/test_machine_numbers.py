"""05.12 (owner): «все цифры машинные, ни в коем случае не от аватара» - the brain writes labels, the voice says the
machine's numbers; a number the brain wrote itself is never voiced."""
import re
from datetime import datetime, timezone

from telepat.astro import machine_numbers as M

# the machine's own text, as the engine gives it (05.12, the entry 14:56 in Izhevsk)
POLKA = """
<момент дата="05.12.2026" время="14:56" место="Ижевск" пояс="GMT+4" лунный_день="26" />
<угол имя="Асцендент" дом="1" градус="27" знак="Телец" управитель="Венера" часы="14:56–16:01 · день" />
  Солнце — дух, ядро «Я». Натал: 14-й градус Стрельца, дом 7, управитель 5-го дома; диспозитор Юпитер.
     Луна (душа, чувства) — 4-й градус Скорпиона, дом 6 (23:48–07:13, ночь), [ЗНАК]
  15:23 Луна секстиль Марс
  ДЕНЬ 2 · 06.12 · Луна в седьмом доме
"""
HOURS = [{"n": 1, "from": "14:56", "to": "16:01", "next_day": False},
         {"n": 2, "from": "16:01", "to": "17:05", "next_day": False},
         {"n": 7, "from": "07:13", "to": "09:23", "next_day": True}]
FACTS = M.machine_facts(POLKA, HOURS, 26, asc="Телец 27")
ENTRY = datetime(2026, 12, 5, 10, 56, 9, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 5, 11, 0, 30, tzinfo=timezone.utc)                  # 15:00 in Izhevsk
TABLE = M.labels(FACTS, ENTRY, "Europe/Samara", "2026-12-06T02:10:50+00:00", NOW)

# what Qwen really said on 05.12 at 15:00 (retold from the 11:03 chart of an earlier talk)
QWEN = [
    "Да, всё готово. Карта посчитана на тринадцать ноль три, все двенадцать разделов у меня перед глазами.",
    "Луна в Скорпионе, в восьмом доме. На душе глубоко и серьёзно, двадцать шестой лунный день, фаза старого серпа.",
    "Сейчас идёт первый дом, до одиннадцати тринадцать, ты в фокусе на себе.",
    "Потом до одиннадцати сорока три будет второй дом, тема денег и ресурсов.",
    "Вечером, после шести, день уйдёт в седьмой дом, к людям и близким отношениям.",
    "Ты прав, сейчас три часа дня, а не одиннадцать. Я сейчас в первом доме, который идёт до четырёх.",
    "Асцендент у тебя в Козероге, двенадцатый градус, образ «лекция и законы».",
    "Асцендент был посчитан на момент твоего подключения, это тринадцать ноль три.",
    "Для тебя это означает, что мы смотрим на тот срез дня, который начался в тринадцать ноль три.",
]


def test_the_machine_values_of_the_labels():
    assert TABLE["вход"] == "14:56" and TABLE["сейчас"] == "15:00"
    assert TABLE["дом сейчас"] == "первый дом" and TABLE["дом сейчас до"] == "16:01"
    assert TABLE["дом 7"] == "седьмой дом, завтра с 07:13 до 09:23"
    assert TABLE["Асцендент"] == "в двадцать седьмом градусе Тельца"
    assert TABLE["Луна"] == "в четвёртом градусе Скорпиона, в шестом доме"
    assert TABLE["Солнце"] == "в четырнадцатом градусе Стрельца, в седьмом доме"
    assert TABLE["лунный день"].startswith("двадцать шестой лунный день, до восхода Луны завтра в 06:10")
    assert TABLE["час 15:23"] == "15:23" and TABLE["дата 06.12"].startswith("6 декабря, воскресенье")


def test_labels_are_said_with_the_machines_numbers():
    said, notes = M.render("Карта посчитана на [[вход]]. Сейчас идёт [[дом сейчас]], до [[дом сейчас до]], ты в фокусе на себе. "
                           "Луна [[Луна]]. Сегодня [[лунный день]].", TABLE)
    assert said.startswith("Карта посчитана на 14:56. Сейчас идёт первый дом, до 16:01, ты в фокусе на себе. "
                           "Луна в четвёртом градусе Скорпиона, в шестом доме. Сегодня двадцать шестой лунный день")
    assert notes == []


def test_none_of_qwens_own_numbers_of_05_12_reaches_the_voice():
    for line in QWEN:
        said, notes = M.render(line, TABLE)
        assert notes, line
        low = said.lower()
        for wrong in ("тринадцать ноль три", "одиннадцати", "одиннадцать", "козерог", "двенадцатый градус",
                      "восьмом доме", "двадцать шестой", "первый дом", "второй дом", "седьмой дом", "после шести",
                      "до четырёх", "три часа", "в скорпионе", "лекция и законы"):
            assert wrong not in low, (line, said)
        assert not re.search(r"\d", said), said


def test_a_label_the_machine_has_not_is_not_said():
    said, notes = M.render("Перелом придёт в [[час 19:47]], держись.", TABLE)
    assert "19:47" not in said and notes


def test_ordinary_speech_keeps_its_words():
    for line in ("Давай сделаем первый шаг: одна маленькая вещь на сегодня.",
                 "С одной стороны тебе хочется покоя, а с другой — движения.",
                 "Это бывает в два раза чаще, чем кажется.",
                 "Через пару недель станет легче, похоже, ты уже на пути."):
        assert M.render(line, TABLE) == (line, [])


def test_the_weather_keeps_its_own_numbers():
    line = "В Ижевске сейчас минус семь градусов, ветер три метра в секунду."
    assert M.render(line, TABLE)[0] == line


def test_a_sentence_split_between_two_pieces():
    said, notes = M.render("двенадцатый градус, образ «лекция и законы».", TABLE, lead="Луна сильна. Асцендент у тебя,")
    assert "лекция" not in said and notes


def test_the_memory_of_an_old_talk_keeps_no_sky():
    old = ("Влад тестирует аватара. Аватар сказал: карта посчитана на 11:03, асцендент в Козероге, двенадцатый "
           "градус. Первый дом до одиннадцати тринадцать. Договорились продолжить тесты вечером.")
    assert M.scrub(old) == "Влад тестирует аватара. Договорились продолжить тесты вечером."


def test_the_talks_stay_in_memory_only_the_old_day_goes():
    old = ("Влад рассказал, что транзитный Уран идёт по его натальному Солнцу, а дирекция Марса точная в 2027 году. "
           "Сегодня Луна в Скорпионе, вечером сменится настроение. Первый дом до восьми вечера.")
    assert M.scrub(old) == ("Влад рассказал, что транзитный Уран идёт по его натальному Солнцу, а дирекция Марса "
                            "точная в 2027 году.")


def test_a_year_is_not_a_number_of_the_chart():
    line = "Ты говорил, что в 2027 году у тебя большой переход."
    assert M.render(line, TABLE) == (line, [])


def test_he_never_says_the_machine():
    # 05.12 (owner: «чтобы он не говорил: машина это мне дала»)
    said, notes = M.render("Машина посчитала карту на [[вход]]. Ты сегодня в фокусе на себе.", TABLE)
    assert said == "Ты сегодня в фокусе на себе." and "машину" in notes[0]
    said, _ = M.render("По машине выходит так. Главное — не спеши.", TABLE)
    assert said == "Главное — не спеши."
    line = "Ты говорил, что купил машину и устал за рулём."
    assert M.render(line, TABLE)[0] == line                             # a car is a car


def test_the_memory_keeps_his_home_drops_the_house_of_the_old_day():
    old = "Влад переезжает в новый дом в январе. Первый дом до восьми вечера. Дом корня пятый, Луна в нём."
    assert M.scrub(old) == "Влад переезжает в новый дом в январе."


def test_the_board_counts_the_old_day_left_out_of_memory_once():
    old = "Влад переезжает в новый дом. Первый дом до восьми вечера. Лунный день был двадцать шестой."
    M.scrub(old, "s-mem")
    M.scrub(old, "s-mem")                                                 # the same memory every turn - counted once
    assert M.scrubbed("s-mem") == 2 and M.scrubbed("other") == 0


def test_the_log_of_05_12_20_36_phrases():
    # the owner's log 20:36-20:39 (Sonnet): own house numbers left holes, two own times slipped through
    T2 = {"дом 1 до": "22:06", "дом 12 с": "17:36 завтра"}
    assert M.render("Сейчас идёт первый дом, где человек выходит показать себя, он длится до [[дом 1 до]].", T2)[0] == (
        "Сейчас идёт время, где человек выходит показать себя, он длится до 22:06.")
    assert M.render("Ночь и рассвет, примерно до половины восьмого: корни, дом, близкие.", T2)[0] == (
        "Ночь и рассвет: корни, дом, близкие.")
    assert M.render("Самое плотное из них в начале второго: давит ответственность.", T2)[0] == (
        "Самое плотное из них: давит ответственность.")
    assert M.render("В начале второй недели станет легче.", T2) == ("В начале второй недели станет легче.", [])


def test_a_sentence_left_with_time_only_is_not_said_and_a_visitor_hears_no_house():
    # 06.12 (Haiku probe: «…легче отпускать. С сегодняшнего дня», «четвёртый дом, в субботу (5 декабря)»)
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import test_day_now as T
    from telepat.astro import machine_numbers as M
    tab = T.chart().labels(words=True)
    said = M.render("Напряжение будет легче отпускать. С [[дом 4 с]] до [[дом 4 до]].", tab, no_sky=True)[0]
    assert said == "Напряжение будет легче отпускать."
    assert M.render("Напряжение уйдёт. С сегодняшнего дня", tab, no_sky=True)[0] == "Напряжение уйдёт."
    assert "дом" not in tab["дом 4"] and "(" not in tab["дом 4"] and "дом" not in tab["дом сейчас"]
