"""Create projects and editable segments from an imported narration script."""

from __future__ import annotations

from voice_forge.domain import Project, Segment
from voice_forge.text import split_script


class ScriptImportError(ValueError):
    """Raised when an imported script cannot form a project."""


class ScriptImportService:
    """Import source text while retaining exact character offsets for each segment."""

    def create_project(
        self,
        title: str,
        source_text: str,
        *,
        language: str = "ru",
        max_chars: int = 700,
    ) -> Project:
        if not source_text.strip():
            raise ScriptImportError("script text cannot be empty")
        chunks = split_script(source_text, max_chars=max_chars)
        if not chunks:
            raise ScriptImportError("script did not produce any narration segments")

        project = Project(
            title=title,
            language=language,
            original_script=source_text,
        )
        for chunk in chunks:
            project.add_segment(
                Segment(
                    text=chunk.text,
                    order=chunk.order,
                    source_start=chunk.source_start,
                    source_end=chunk.source_end,
                )
            )
        return project
