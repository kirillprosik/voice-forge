from voice_forge.text import normalize_spacing, split_script


def test_split_script_preserves_exact_source_ranges() -> None:
    source = "Первая фраза. Вторая фраза!"
    chunks = split_script(source, max_chars=20)
    assert [chunk.text for chunk in chunks] == ["Первая фраза.", "Вторая фраза!"]
    assert all(source[c.source_start:c.source_end] == c.text for c in chunks)
    assert [chunk.order for chunk in chunks] == [0, 1]


def test_abbreviations_and_initials_do_not_split_sentences() -> None:
    source = "А. С. Пушкин жил в XIX в. Это известно. Он изучал т. е. историю."
    chunks = split_script(source, max_chars=45)
    assert [chunk.text for chunk in chunks] == [
        "А. С. Пушкин жил в XIX в. Это известно.",
        "Он изучал т. е. историю.",
    ]


def test_decimal_number_is_not_a_sentence_boundary() -> None:
    chunks = split_script("Температура была 3.5 градуса. Потом похолодало.")
    assert [chunk.text for chunk in chunks] == [
        "Температура была 3.5 градуса.", "Потом похолодало."
    ]


def test_blank_lines_start_new_chunks() -> None:
    chunks = split_script("Первый абзац.\n\nВторой абзац.")
    assert [chunk.text for chunk in chunks] == ["Первый абзац.", "Второй абзац."]


def test_long_sentence_is_not_cut_mid_sentence() -> None:
    source = "Очень длинное предложение без точки в конце"
    chunks = split_script(source, max_chars=5)
    assert len(chunks) == 1
    assert chunks[0].text == source


def test_empty_input_and_invalid_limit() -> None:
    assert split_script("  \n ") == []
    try:
        split_script("Текст", max_chars=0)
    except ValueError as error:
        assert "positive" in str(error)
    else:
        raise AssertionError("expected ValueError")


def test_normalize_spacing_keeps_paragraphs() -> None:
    assert normalize_spacing("  Первая   строка  \n\tвторая\n\n  Новый   абзац ") == (
        "Первая строка вторая\n\nНовый абзац"
    )
