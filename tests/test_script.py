from __future__ import annotations

from voice_forge.script import ScriptImportError, ScriptImportService


def test_import_creates_project_and_preserves_exact_source_ranges() -> None:
    source = "Первая фраза. Вторая фраза!\n\nТретий абзац."
    project = ScriptImportService().create_project(
        "Документальный выпуск",
        source,
        max_chars=20,
    )

    assert project.title == "Документальный выпуск"
    assert project.original_script == source
    assert [segment.order for segment in project.segments] == [0, 1, 2]
    for segment in project.segments:
        assert source[segment.source_start:segment.source_end] == segment.text


def test_import_does_not_change_original_script_text() -> None:
    source = "  Важный   текст.  \n\nВторой абзац."
    project = ScriptImportService().create_project("Пробелы", source)

    assert project.original_script == source
    assert project.segments[0].text == "Важный   текст."


def test_import_rejects_empty_script() -> None:
    try:
        ScriptImportService().create_project("Пусто", " \n ")
    except ScriptImportError as error:
        assert "cannot be empty" in str(error)
    else:
        raise AssertionError("expected ScriptImportError")
