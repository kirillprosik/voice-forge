"""Sequential batch generation for unfinished project segments."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable
from uuid import UUID

from voice_forge.domain import Project, Segment, SegmentStatus, VoiceProfile
from voice_forge.generation import SegmentGenerationService


ProgressCallback = Callable[[int, int, Segment], None]
CancelCheck = Callable[[], bool]


@dataclass(frozen=True, slots=True)
class SegmentFailure:
    segment_id: UUID
    message: str


@dataclass(frozen=True, slots=True)
class BatchGenerationResult:
    total: int
    attempted: int
    succeeded: int
    skipped: int
    failures: tuple[SegmentFailure, ...]
    cancelled: bool


class BatchGenerationService:
    """Generate every unfinished segment in order, preserving successful work."""

    _PENDING_STATUSES = {
        SegmentStatus.DRAFT,
        SegmentStatus.READY,
        SegmentStatus.FAILED,
    }

    def __init__(self, generation: SegmentGenerationService) -> None:
        self._generation = generation

    def generate_pending(
        self,
        project: Project,
        voice: VoiceProfile,
        *,
        on_progress: ProgressCallback | None = None,
        should_cancel: CancelCheck | None = None,
    ) -> BatchGenerationResult:
        if voice not in project.voice_profiles:
            raise ValueError("voice profile does not belong to this project")

        pending = sorted(
            (
                segment
                for segment in project.segments
                if segment.status in self._PENDING_STATUSES
            ),
            key=lambda segment: segment.order,
        )
        total = len(pending)
        attempted = 0
        succeeded = 0
        failures: list[SegmentFailure] = []
        cancelled = False

        for segment in pending:
            if should_cancel is not None and should_cancel():
                cancelled = True
                break
            try:
                self._generation.generate(
                    project, segment, voice, options=voice.generation_options
                )
            except Exception as exc:
                failures.append(SegmentFailure(segment.id, str(exc)))
            else:
                succeeded += 1
            attempted += 1
            if on_progress is not None:
                on_progress(attempted, total, segment)

        return BatchGenerationResult(
            total=total,
            attempted=attempted,
            succeeded=succeeded,
            skipped=len(project.segments) - total,
            failures=tuple(failures),
            cancelled=cancelled,
        )
