from pathlib import Path

import pytest

from voice_forge.domain import AudioAsset, Project, Segment, SegmentStatus, VoiceProfile


def test_project_sorts_segments_by_order() -> None:
    project = Project("Documentary")
    project.add_segment(Segment("Second sentence.", order=1))
    project.add_segment(Segment("First sentence.", order=0))

    assert [segment.order for segment in project.segments] == [0, 1]


def test_segment_keeps_generation_versions_and_selects_latest() -> None:
    segment = Segment("A test sentence.", order=0)
    first = AudioAsset(Path("first.wav"), 48_000, 2, 2.5)
    second = AudioAsset(Path("second.wav"), 48_000, 2, 2.7)

    segment.add_audio_version(first)
    segment.add_audio_version(second)

    assert len(segment.audio_versions) == 2
    assert segment.selected_audio == second
    assert segment.status is SegmentStatus.GENERATED


def test_can_keep_previous_version_without_selecting_it() -> None:
    segment = Segment("A test sentence.", order=0)
    first = AudioAsset(Path("first.wav"), 48_000, 2, 2.5)
    second = AudioAsset(Path("second.wav"), 48_000, 2, 2.7)

    segment.add_audio_version(first)
    segment.add_audio_version(second, select=False)

    assert segment.selected_audio == first
    assert len(segment.audio_versions) == 2


def test_project_rejects_duplicate_segment_order() -> None:
    project = Project("Documentary")
    project.add_segment(Segment("First.", order=0))

    with pytest.raises(ValueError, match="order must be unique"):
        project.add_segment(Segment("Also first.", order=0))


def test_voice_profile_requires_name() -> None:
    with pytest.raises(ValueError, match="name cannot be empty"):
        VoiceProfile("  ", "ru")
