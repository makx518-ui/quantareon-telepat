"""06.12 (owner: «такие ошибки непростительны»): the machine guards the reader's ties between points."""
from telepat.astro import aspect_guard as G

POLKA = """
  ▶ Венера секстиль Марс · орб 2.41°
     НЕСЁТ: ВОЗМОЖНОСТЬ — открытая дверь: «любовь» ↔ «воля»
     ◆ СМЫСЛ СВЯЗИ: Венера открывает дверь к Марс
  ▶ Плутон оппозиция ASC · орб 0.23°
     НЕСЁТ: ОСЬ — качели к осознанию
  ▶ Марс квадрат Уран · орб 0.71°
  ▶ Венера квадрат ASC · орб 2.38°
"""


def test_parse_and_key_block_put_the_tightest_first():
    asp = G.parse(POLKA)
    assert (asp[0]["a"], asp[0]["kind"], asp[0]["b"]) == ("Плутон", "оппозиция", "ASC")
    block = G.key_block(asp)
    assert "«НАМЕРЕНИЕ»:" in block and block.index("Плутон оппозиция асцендент") < block.index("Венера квадрат асцендент")


def test_check_catches_strife_where_the_machine_has_help_and_ties_it_does_not_have():
    notes = ("## ПЛАНЕТЫ\n**Суть:** Марс и Венера сейчас тянут в разные стороны. Сатурн и Луна спорят.\n"
             "**Основание:** квадрат Марса и Урана, трин Венеры к асценденту.\n\n## НАМЕРЕНИЕ\n"
             "**Суть:** Всё спокойно.\n**Основание:** квадрат Венеры к асценденту.\n")
    errs = G.check(notes, G.parse(POLKA))
    assert list(errs) == ["ПЛАНЕТЫ"]
    text = " | ".join(errs["ПЛАНЕТЫ"])
    assert "секстиль" in text and "это помощь, а не спор" in text         # Марс–Венера
    assert "Сатурн" in text and "аспекта нет" in text                    # a tie the machine does not have
    assert "не трин, а квадрат" in text                                  # Венера–асцендент in the basis


def test_rewrite_replaces_only_the_wrong_section_and_the_rest_stays():
    notes = "## НАМЕРЕНИЕ\nА.\n\n## ПЛАНЕТЫ\nМарс и Венера тянут в разные стороны.\n\n## ДЕНЬ\nБ.\n"
    fixed = G.replace_sections(notes, "## ПЛАНЕТЫ\nВенера открывает дверь Марсу.\n")
    assert "А." in fixed and "Б." in fixed and "открывает дверь" in fixed and "разные стороны" not in fixed
    assert G.check(fixed, G.parse(POLKA)) == {}
