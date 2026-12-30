from __future__ import annotations

from pathlib import Path

from voice_forge.batch_generation import BatchGenerationService
from voice_forge.domain import (
    Project,
    Segment,
    SegmentStatus,
    VoiceProfile,
)
from voice_forge.engine import TTSRequest, TTSResult
from voice_forge.generation import SegmentGenerationService


class FakeEngine:
    engine_id = "fake"

    def __init__(self, failing_texts: set[str] | None = None) -> None:
        self.failing_texts = failing_texts or set()
        self.calls: list[str] = []

    def generate(self, request: TTSRequest) -> TTSResult:
        self.calls.append(request.text)
        if request.text in self.failing_texts:
            raise RuntimeError("synthetic failure")
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        request.output_path.write_bytes(b"fake audio")
        return TTSResult(
            output_path=request.output_path,
            sample_rate=48_000,
            channels=2,
            duration_seconds=1.0,
            engine_id=self.engine_id,
            model_id="fake-model",
        )


def _project() -> tuple[Project, VoiceProfile]:
    project = Project(title="Batch test")
    voice = VoiceProfile(name="Narrator", language="ru", reference_audio=Path("voice.wav"))
    project.voice_profiles.append(voice)
    for index, text in enumerate(("first", "already done", "third", "fourth")):
        segment = Segment(text=text, order=index)
        if text == "already done":
            from voice_forge.domain import AudioAsset

            segment.add_audio_version(
                AudioAsset(
                    path=Path("existing.wav"),
                    sample_rate=48_000,
                    channels=2,
                    duration_seconds=1.0,
                )
            )
        project.add_segment(segment)
    return project, voice


def test_batch_generates_pending_segments_in_order_and_skips_generated(
    tmp_path: Path,
) -> None:
    project, voice = _project()
    engine = FakeEngine()
    service = BatchGenerationService(
        SegmentGenerationService(engine, tmp_path / "audio")
    )
    progress: list[tuple[int, int, str]] = []

    result = service.generate_pending(
        project,
        voice,
        on_progress=lambda done, total, segment: progress.append(
            (done, total, segment.text)
        ),
    )

    assert engine.calls == ["first", "third", "fourth"]
    assert (result.total, result.attempted, result.succeeded, result.skipped) == (
        3,
        3,
        3,
        1,
    )
    assert not result.failures
    assert not result.cancelled
    assert progress == [(1, 3, "first"), (2, 3, "third"), (3, 3, "fourth")]


def test_batch_continues_after_a_segment_failure(tmp_path: Path) -> None:
    project, voice = _project()
    engine = FakeEngine({"third"})
    service = BatchGenerationService(
        SegmentGenerationService(engine, tmp_path / "audio")
    )

    result = service.generate_pending(project, voice)

    assert engine.calls == ["first", "third", "fourth"]
    assert result.succeeded == 2
    assert len(result.failures) == 1
    assert result.failures[0].message.startswith("Could not generate segment")
    assert project.segments[2].status is SegmentStatus.FAILED
    assert project.segments[3].status is SegmentStatus.GENERATED


def test_batch_can_be_cancelled_between_segments(tmp_path: Path) -> None:
    project, voice = _project()
    engine = FakeEngine()
    service = BatchGenerationService(
        SegmentGenerationService(engine, tmp_path / "audio")
    )
    checks = iter((False, True))

    result = service.generate_pending(
        project,
        voice,
        should_cancel=lambda: next(checks),
    )

    assert engine.calls == ["first"]
    assert result.attempted == 1
    assert result.succeeded == 1
    assert result.cancelled


def test_batch_rejects_voice_from_another_project(tmp_path: Path) -> None:
    project, voice = _project()
    other_project = Project(title="Other")
    service = BatchGenerationService(
        SegmentGenerationService(FakeEngine(), tmp_path / "audio")
    )

    try:
        service.generate_pending(other_project, voice)
    except ValueError as exc:
        assert "does not belong" in str(exc)
    else:
        raise AssertionError("foreign voice profile should be rejected")


def test_batch_with_no_pending_segments_returns_empty_result(tmp_path: Path) -> None:
    project, voice = _project()
    for segment in project.segments:
        segment.status = SegmentStatus.GENERATED
    engine = FakeEngine()
    service = BatchGenerationService(
        SegmentGenerationService(engine, tmp_path / "audio")
    )

    result = service.generate_pending(project, voice)

    assert result.total == 0
    assert result.attempted == 0
    assert result.skipped == len(project.segments)
    assert engine.calls == []
