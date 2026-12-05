"""05.12 (owner): «всё, что касается цифр, идёт машинное — не давать модели самой выдумывать»."""
from telepat.astro import facts_guard as G

POLKA = """
<угол имя="Асцендент" дом="1" градус="12" знак="Козерог" управитель="Сатурн" часы="11:03–13:13 · утро" />
  ▶ Луна соединение Венера · орб 0.67°
     Луна (душа, чувства) — 2-й градус Скорпиона, дом 8 (00:08–04:42, ночь), [РАЗБИТЫЙ ФЛАКОН/НЕТЛЕННЫЙ СЛЕД]
     Сатурн (структура, форма) — 8-й градус Овна, дом 2 (13:13–14:11, день), [ОГРАДА/ЗАЩИТА]
  15:23 Луна секстиль Марс; 15:37 Луна квадрат Плутон
"""
HOURS = [{"n": 1, "from": "11:03", "to": "13:13"}, {"n": 2, "from": "13:13", "to": "14:11"},
         {"n": 7, "from": "17:39", "to": "00:08"}]
FACTS = G.machine_facts(POLKA, HOURS, 26)


def test_the_machine_facts_are_read_from_its_text():
    assert FACTS["bodies"]["ASC"] == [12, 9, 1]
    assert FACTS["bodies"]["Луна"] == [2, 7, 8]
    assert FACTS["bodies"]["Сатурн"] == [8, 0, 2]
    assert 15 * 60 + 23 in FACTS["times"] and FACTS["lunar_day"] == 26


def test_qwens_house_hours_of_05_12_are_corrected():
    # the owner's log 05.12 11:06: the machine said 13:13 and 14:11
    said = ("Сейчас идёт первый дом, до одиннадцати тринадцать, ты в фокусе на себе. "
            "Потом до одиннадцати сорока трёх будет второй дом, тема денег.")
    text, fixes = G.check(said, FACTS, 11 * 60 + 6)
    assert "первый дом, до 13:13," in text and "Потом до 14:11 будет второй дом" in text
    assert len(fixes) == 2


def test_right_numbers_are_left_as_they_are():
    said = ("Асцендент в двенадцатом градусе Козерога. Луна во втором градусе Скорпиона, в восьмом доме. "
            "Двадцать шестой лунный день. В 15:23 Луна секстиль Марс. Первый дом идёт до 13:13.")
    assert G.check(said, FACTS, 11 * 60 + 6) == (said, [])


def test_wrong_degree_house_lunar_day_and_time_take_the_machines():
    said = ("Асцендент в пятнадцатом градусе Стрельца. Луна в 5° Скорпиона, в третьем доме. "
            "Сегодня двадцатый лунный день. Сатурн во втором градусе Овна. Около 19:47 придёт ясность.")
    text, fixes = G.check(said, FACTS, 11 * 60 + 6)
    assert "Асцендент в двенадцатом градусе Козерога" in text
    assert "Луна в 2° Скорпиона, в восьмом доме" in text
    assert "двадцать шестой лунный день" in text
    assert "Сатурн в восьмом градусе Овна" in text
    assert "19:47" not in text and "Около" not in text           # a time the machine does not have is dropped
    assert len(fixes) == 6


def test_a_sentence_split_between_two_pieces_is_checked_as_one():
    # the live avatar voices an answer in pieces: «Сейчас идёт первый дом,» | «до одиннадцати тринадцать…»
    text, fixes = G.check("до одиннадцати тринадцать, ты в фокусе на себе.", FACTS, 11 * 60 + 6,
                          before="Луна в восьмом доме. Сейчас идёт первый дом,")
    assert text.startswith("до 13:13,") and fixes


def test_an_answer_without_numbers_or_without_a_chart_is_untouched():
    assert G.check("Ты сегодня хочешь разобраться, как всё устроено.", FACTS) == (
        "Ты сегодня хочешь разобраться, как всё устроено.", [])
    assert G.check("До 11:13 ещё есть время.", None) == ("До 11:13 ещё есть время.", [])
