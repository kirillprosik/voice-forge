"""Russian speech-oriented text normalization.

The first version intentionally supports a documented set of common numeric
patterns. Unknown or ambiguous forms are preserved instead of being guessed.
"""
from __future__ import annotations

import re
from datetime import date


_ONES_M = ("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
_ONES_F = ("ноль", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
_TEENS = ("десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
          "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать")
_TENS = ("", "", "двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят",
         "семьдесят", "восемьдесят", "девяносто")
_HUNDREDS = ("", "сто", "двести", "триста", "четыреста", "пятьсот",
             "шестьсот", "семьсот", "восемьсот", "девятьсот")
_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня",
           "июля", "августа", "сентября", "октября", "ноября", "декабря")
_DAY_ORDINALS = {
    1:"первого", 2:"второго", 3:"третьего", 4:"четвёртого", 5:"пятого",
    6:"шестого", 7:"седьмого", 8:"восьмого", 9:"девятого", 10:"десятого",
    11:"одиннадцатого", 12:"двенадцатого", 13:"тринадцатого",
    14:"четырнадцатого", 15:"пятнадцатого", 16:"шестнадцатого",
    17:"семнадцатого", 18:"восемнадцатого", 19:"девятнадцатого",
    20:"двадцатого", 21:"двадцать первого", 22:"двадцать второго",
    23:"двадцать третьего", 24:"двадцать четвёртого", 25:"двадцать пятого",
    26:"двадцать шестого", 27:"двадцать седьмого", 28:"двадцать восьмого",
    29:"двадцать девятого", 30:"тридцатого", 31:"тридцать первого",
}
_YEAR_ORDINALS = {
    2000:"двухтысячного", 2001:"две тысячи первого", 2002:"две тысячи второго",
    2003:"две тысячи третьего", 2004:"две тысячи четвёртого",
    2005:"две тысячи пятого", 2006:"две тысячи шестого",
    2007:"две тысячи седьмого", 2008:"две тысячи восьмого",
    2009:"две тысячи девятого", 2010:"две тысячи десятого",
    2011:"две тысячи одиннадцатого", 2012:"две тысячи двенадцатого",
    2013:"две тысячи тринадцатого", 2014:"две тысячи четырнадцатого",
    2015:"две тысячи пятнадцатого", 2016:"две тысячи шестнадцатого",
    2017:"две тысячи семнадцатого", 2018:"две тысячи восемнадцатого",
    2019:"две тысячи девятнадцатого", 2020:"две тысячи двадцатого",
    2021:"две тысячи двадцать первого", 2022:"две тысячи двадцать второго",
    2023:"две тысячи двадцать третьего", 2024:"две тысячи двадцать четвёртого",
    2025:"две тысячи двадцать пятого", 2026:"две тысячи двадцать шестого",
    2027:"две тысячи двадцать седьмого", 2028:"две тысячи двадцать восьмого",
    2029:"две тысячи двадцать девятого", 2030:"две тысячи тридцатого",
}


def _under_thousand(value: int, feminine: bool = False) -> list[str]:
    words: list[str] = []
    hundreds, rest = divmod(value, 100)
    if hundreds:
        words.append(_HUNDREDS[hundreds])
    if 10 <= rest <= 19:
        words.append(_TEENS[rest - 10])
    else:
        tens, ones = divmod(rest, 10)
        if tens:
            words.append(_TENS[tens])
        if ones:
            words.append((_ONES_F if feminine else _ONES_M)[ones])
    return words


def number_to_words(value: int, *, feminine: bool = False) -> str:
    """Spell an integer from 0 through 999,999 in Russian."""
    if not 0 <= value <= 999_999:
        raise ValueError("supported integer range is 0..999999")
    if value < 1000:
        return " ".join(_under_thousand(value, feminine))
    thousands, remainder = divmod(value, 1000)
    thousand_words = _under_thousand(thousands, feminine=True)
    last_two = thousands % 100
    last = thousands % 10
    noun = "тысяча" if last == 1 and last_two != 11 else (
        "тысячи" if 2 <= last <= 4 and not 12 <= last_two <= 14 else "тысяч"
    )
    result = thousand_words + [noun]
    if remainder:
        result.extend(_under_thousand(remainder, feminine))
    return " ".join(result)


def _plural(value: int, one: str, few: str, many: str) -> str:
    last_two = value % 100
    last = value % 10
    if last == 1 and last_two != 11:
        return one
    if 2 <= last <= 4 and not 12 <= last_two <= 14:
        return few
    return many


def _year_words(year: int) -> str | None:
    return _YEAR_ORDINALS.get(year)


def _date(match: re.Match[str]) -> str:
    day, month, year = map(int, match.groups())
    try:
        date(year, month, day)
    except ValueError:
        return match.group(0)
    year_words = _year_words(year)
    if year_words is None:
        return match.group(0)
    return f"{_DAY_ORDINALS[day]} {_MONTHS[month - 1]} {year_words} года"


def _decimal_words(raw: str) -> str:
    sign = "минус " if raw.startswith("-") else ""
    raw = raw.lstrip("+-")
    whole, fraction = re.split(r"[,.]", raw)
    digits = len(fraction)
    if digits > 3:
        return sign + raw
    denominator = ("десятая", "сотая", "тысячная")[digits - 1]
    denominator_plural = ("десятых", "сотых", "тысячных")[digits - 1]
    numerator = int(fraction)
    fraction_noun = _plural(numerator, denominator, denominator_plural, denominator_plural)
    whole_value = int(whole)
    whole_noun = "целая" if whole_value % 10 == 1 and whole_value % 100 != 11 else "целых"
    return (
        sign + number_to_words(whole_value, feminine=True) + " " + whole_noun + " "
        + number_to_words(numerator, feminine=True) + " " + fraction_noun
    )


def normalize_for_speech(text: str) -> str:
    """Expand supported Russian dates, decimals, percentages, units and integers.

    Unknown date years and out-of-range numbers are left untouched. This
    conservative behavior avoids silently inventing a pronunciation.
    """
    result = re.sub(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)", _date, text)

    def replace_decimal_percent(match: re.Match[str]) -> str:
        return _decimal_words(match.group(1)) + " процента"

    result = re.sub(
        r"(?<![\w.])([-+]?\d+[,.]\d+)\s*%(?!\w)",
        replace_decimal_percent,
        result,
    )

    def replace_decimal_currency(match: re.Match[str]) -> str:
        raw_whole, raw_fraction = match.groups()
        whole = int(raw_whole)
        kopeks = int(raw_fraction.ljust(2, "0"))
        ruble_form = _plural(whole, "рубль", "рубля", "рублей")
        kopek_form = _plural(kopeks, "копейка", "копейки", "копеек")
        return (
            f"{number_to_words(whole)} {ruble_form} "
            f"{number_to_words(kopeks, feminine=True)} {kopek_form}"
        )

    result = re.sub(
        r"(?<![\w.])(\d{1,6})[,.](\d{1,2})\s*(?:₽|руб\.?) (?!\w)".replace(" ", ""),
        replace_decimal_currency,
        result,
    )

    def replace_decimal(match: re.Match[str]) -> str:
        return _decimal_words(match.group(0))

    result = re.sub(r"(?<![\w.])[-+]?\d+[,.]\d+(?![\w.])", replace_decimal, result)

    def replace_percent(match: re.Match[str]) -> str:
        value = int(match.group(1))
        if value > 999_999:
            return match.group(0)
        noun = _plural(value, "процент", "процента", "процентов")
        return f"{number_to_words(value)} {noun}"

    result = re.sub(r"(?<!\w)(\d{1,6})\s*%", replace_percent, result)

    def replace_currency(match: re.Match[str]) -> str:
        value = int(match.group(1))
        if value > 999_999:
            return match.group(0)
        noun = _plural(value, "рубль", "рубля", "рублей")
        return f"{number_to_words(value)} {noun}"

    result = re.sub(r"(?<!\w)(\d{1,6})\s*(?:₽|руб\.?)(?!\w)", replace_currency, result)

    unit_forms = {
        "км": ("километр", "километра", "километров"),
        "кг": ("килограмм", "килограмма", "килограммов"),
        "г": ("грамм", "грамма", "граммов"),
        "л": ("литр", "литра", "литров"),
    }

    def replace_unit(match: re.Match[str]) -> str:
        value, unit = int(match.group(1)), match.group(2).lower()
        if value > 999_999:
            return match.group(0)
        return f"{number_to_words(value)} {_plural(value, *unit_forms[unit])}"

    result = re.sub(r"(?<!\w)(\d{1,6})\s*(км|кг|г|л)(?!\w)", replace_unit, result, flags=re.I)

    def replace_integer(match: re.Match[str]) -> str:
        raw = match.group(0)
        value = int(raw)
        if value > 999_999:
            return raw
        if len(raw.lstrip("-+")) > 1 and raw.lstrip("-+").startswith("0"):
            return raw
        return ("минус " if raw.startswith("-") else "") + number_to_words(value)

    return re.sub(r"(?<![\w.,])[-+]?\d{1,6}(?![\w.,])", replace_integer, result)
