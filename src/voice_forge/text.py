"""Deterministic, source-preserving script segmentation for narration.

This is a predictable first pass, not an AI semantic splitter. Every chunk
points to its exact character range in the original script.
"""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True, slots=True)
class TextChunk:
    """A narration chunk and its half-open range in the original script."""
    text: str
    source_start: int
    source_end: int
    order: int

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("chunk text cannot be empty")
        if self.source_start < 0 or self.source_end <= self.source_start:
            raise ValueError("invalid source range")
        if self.order < 0:
            raise ValueError("chunk order cannot be negative")


_ABBREVIATIONS = {
    "т. д.", "т. п.", "т. е.", "т. к.", "т. н.", "и. о.",
    "г.", "ул.", "д.", "стр.", "рис.", "им.", "см.", "др.",
    "тыс.", "млн.", "млрд.", "руб.", "коп.", "в.", "вв.",
}
_TERMINAL = ".!?…"
_CLOSERS = '"»”’)]}'


def _is_abbreviation(text: str, dot_index: int) -> bool:
    prefix = text[:dot_index + 1].lower()
    if any(prefix.endswith(item) for item in _ABBREVIATIONS):
        return True
    # The first dot in multi-part forms such as "т. е." is not a boundary.
    remainder = text[dot_index:].lower()
    if any(remainder.startswith(item) for item in _ABBREVIATIONS):
        return True
    before = text[:dot_index]
    if re.search(r"(?:^|\s)[А-ЯЁ]$", before):
        following = text[dot_index + 1:]
        return bool(re.match(r"\s+(?:[А-ЯЁ]\.|[А-ЯЁA-Z][а-яёa-z-]+)", following))
    return False

def _sentence_ranges(text: str, start: int, end: int) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    cursor = start
    i = start
    while i < end:
        if text[i] not in _TERMINAL:
            i += 1
            continue
        if text[i] == ".":
            if i > start and i + 1 < end and text[i - 1].isdigit() and text[i + 1].isdigit():
                i += 1
                continue
            if _is_abbreviation(text[start:end], i - start):
                i += 1
                continue
        boundary = i + 1
        while boundary < end and text[boundary] in _CLOSERS:
            boundary += 1
        if boundary == end or text[boundary].isspace():
            left, right = cursor, boundary
            while left < right and text[left].isspace():
                left += 1
            while right > left and text[right - 1].isspace():
                right -= 1
            if left < right:
                ranges.append((left, right))
            cursor = boundary
        i = boundary
    left, right = cursor, end
    while left < right and text[left].isspace():
        left += 1
    while right > left and text[right - 1].isspace():
        right -= 1
    if left < right:
        ranges.append((left, right))
    return ranges


def split_script(text: str, *, max_chars: int = 700) -> list[TextChunk]:
    """Split by paragraphs and sentence boundaries, preserving source ranges.

    Sentences are grouped up to max_chars where possible. An overlong sentence
    stays intact rather than being cut mid-thought.
    """
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    if not text or not text.strip():
        return []
    paragraph_ranges = [
        (m.start(), m.end())
        for m in re.finditer(r"\S(?:.*?\S)?(?=\s*\n\s*\n|\Z)", text, re.S)
    ]
    sentence_ranges: list[tuple[int, int]] = []
    for start, end in paragraph_ranges:
        sentence_ranges.extend(_sentence_ranges(text, start, end))

    grouped: list[tuple[int, int]] = []
    group_start: int | None = None
    group_end = 0
    for start, end in sentence_ranges:
        candidate_length = end - (group_start if group_start is not None else start)
        paragraph_break = group_start is not None and "\n\n" in text[group_end:start]
        if group_start is not None and (candidate_length > max_chars or paragraph_break):
            grouped.append((group_start, group_end))
            group_start = None
        if group_start is None:
            group_start = start
        group_end = end
    if group_start is not None:
        grouped.append((group_start, group_end))
    return [
        TextChunk(text[start:end], start, end, index)
        for index, (start, end) in enumerate(grouped)
    ]


def normalize_spacing(text: str) -> str:
    """Collapse layout whitespace while preserving words and punctuation."""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n\n".join(line for line in lines if line)
