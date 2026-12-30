import pytest

from voice_forge.speech import normalize_for_speech, number_to_words


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "ноль"),
        (21, "двадцать один"),
        (42, "сорок два"),
        (105, "сто пять"),
        (2000, "две тысячи"),
        (2026, "две тысячи двадцать шесть"),
    ],
)
def test_integer_spelling(value: int, expected: str) -> None:
    assert number_to_words(value) == expected


def test_integer_gender_for_thousands_group() -> None:
    assert number_to_words(2000) == "две тысячи"


def test_date_percent_currency_and_units() -> None:
    assert normalize_for_speech("5.03.2026") == "пятого марта две тысячи двадцать шестого года"
    assert normalize_for_speech("21%") == "двадцать один процент"
    assert normalize_for_speech("1,5%") == "одна целая пять десятых процента"
    assert normalize_for_speech("12,50 руб.") == "двенадцать рублей пятьдесят копеек"
    assert normalize_for_speech("5 руб.") == "пять рублей"
    assert normalize_for_speech("12 км") == "двенадцать километров"
    assert normalize_for_speech("2 кг") == "два килограмма"


def test_decimal_and_negative_integer() -> None:
    assert normalize_for_speech("3,5") == "три целых пять десятых"
    assert normalize_for_speech("1,2") == "одна целая две десятых"
    assert normalize_for_speech("2020-2026") == "2020-2026"
    assert normalize_for_speech("код 0042") == "код 0042"
    assert normalize_for_speech("-12") == "минус двенадцать"


def test_unknown_date_year_and_large_number_are_preserved() -> None:
    assert normalize_for_speech("31.12.1985") == "31.12.1985"
    assert normalize_for_speech("31.02.2026") == "31.02.2026"
    assert normalize_for_speech("3,1415") == "3,1415"
    assert normalize_for_speech("1000000") == "1000000"


def test_text_without_numbers_is_unchanged() -> None:
    source = "Обычный русский текст без цифр."
    assert normalize_for_speech(source) == source
