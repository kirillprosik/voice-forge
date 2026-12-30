from __future__ import annotations

import wave
from pathlib import Path

import pytest

from voice_forge.domain import Project, Segment, SegmentStatus, VoiceProfile
from voice_forge.engine import TTSRequest, TTSResult
from voice_forge.generation import GenerationError, SegmentGenerationService


class FakeEngine:
    engine_id = "fake-engine"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.requests: list[TTSRequest] = []

    def generate(self, request: TTSRequest) -> TTSResult:
        self.requests.append(request)
        if self.fail:
            raise RuntimeError("simulated synthesis failure")
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(request.output_path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(24_000)
            audio.writeframes(b"\x00\x00" * 24_000)
        return TTSResult(
            output_path=request.output_path,
            sample_rate=24_000,
            channels=1,
            duration_seconds=1,
            engine_id=self.engine_id,
            model_id="fake-model-v1",
        )


def _project() -> tuple[Project, Segment, VoiceProfile]:
    project = Project(title="Тестовый проект")
    segment = Segment(text="Тестовая фраза.", order=0)
    voice = VoiceProfile(
        name="Тестовый голос",
        language="ru",
        reference_audio=Path("voice.wav"),
    )
    project.add_segment(segment)
    project.voice_profiles.append(voice)
    return project, segment, voice


def test_generation_creates_version_and_records_provenance(tmp_path: Path) -> None:
    project, segment, voice = _project()
    engine = FakeEngine()
    service = SegmentGenerationService(engine, tmp_path)

    asset = service.generate(project, segment, voice, options={"seed": 42})

    assert asset.path.is_file()
    assert asset.engine_id == "fake-engine"
    assert asset.model_id == "fake-model-v1"
    assert asset.generation_options["seed"] == 42
    assert asset.generation_options["voice_forge_source_text"] == segment.text
    assert asset.generation_options["voice_forge_speech_text"] == segment.text
    assert asset.generation_options["voice_forge_normalizer"] == "ru-numeric-v1"
    assert segment.selected_audio_id == asset.id
    assert segment.status is SegmentStatus.GENERATED
    assert engine.requests[0].reference_audio == voice.reference_audio


def test_regeneration_adds_version_without_deleting_previous_audio(tmp_path: Path) -> None:
    project, segment, voice = _project()
    service = SegmentGenerationService(FakeEngine(), tmp_path)

    first = service.generate(project, segment, voice)
    second = service.generate(project, segment, voice, options={"seed": 7})

    assert first.path.is_file()
    assert second.path.is_file()
    assert first.id != second.id
    assert len(segment.audio_versions) == 2
    assert segment.selected_audio_id == second.id


def test_failed_generation_keeps_existing_audio_version(tmp_path: Path) -> None:
    project, segment, voice = _project()
    first = SegmentGenerationService(FakeEngine(), tmp_path).generate(project, segment, voice)
    service = SegmentGenerationService(FakeEngine(fail=True), tmp_path)

    with pytest.raises(GenerationError, match="simulated synthesis failure"):
        service.generate(project, segment, voice)

    assert len(segment.audio_versions) == 1
    assert segment.selected_audio_id == first.id
    assert segment.status is SegmentStatus.FAILED


def test_generation_rejects_foreign_segment(tmp_path: Path) -> None:
    project, _, voice = _project()
    foreign_segment = Segment(text="Чужой сегмент.", order=1)
    service = SegmentGenerationService(FakeEngine(), tmp_path)

    with pytest.raises(ValueError, match="does not belong"):
        service.generate(project, foreign_segment, voice)


def test_generation_normalizes_speech_but_preserves_original_segment_text(
    tmp_path: Path,
) -> None:
    project, segment, voice = _project()
    segment.text = "Дата 5.03.2026 и пробег 12 км."
    engine = FakeEngine()
    asset = SegmentGenerationService(engine, tmp_path).generate(project, segment, voice)

    assert segment.text == "Дата 5.03.2026 и пробег 12 км."
    assert engine.requests[0].text == (
        "Дата пятого марта две тысячи двадцать шестого года "
        "и пробег двенадцать километров."
    )
    assert asset.generation_options["voice_forge_normalizer"] == "ru-numeric-v1"
    assert asset.generation_options["voice_forge_speech_text"] == engine.requests[0].text


def test_generation_can_disable_voice_forge_text_normalization(tmp_path: Path) -> None:
    project, segment, voice = _project()
    segment.text = "Дата 5.03.2026."
    engine = FakeEngine()

    SegmentGenerationService(engine, tmp_path).generate(
        project,
        segment,
        voice,
        options={"normalize_text": False},
    )

    assert engine.requests[0].text == "Дата 5.03.2026."


def test_generation_rejects_non_boolean_normalization_option(tmp_path: Path) -> None:
    project, segment, voice = _project()

    with pytest.raises(ValueError, match="must be a boolean"):
        SegmentGenerationService(FakeEngine(), tmp_path).generate(
            project,
            segment,
            voice,
            options={"normalize_text": "false"},
        )


def test_failed_engine_removes_partial_output_file(tmp_path: Path) -> None:
    project, segment, voice = _project()

    class PartialFailureEngine(FakeEngine):
        def generate(self, request: TTSRequest) -> TTSResult:
            request.output_path.parent.mkdir(parents=True, exist_ok=True)
            request.output_path.write_bytes(b"partial")
            raise RuntimeError("interrupted synthesis")

    with pytest.raises(GenerationError, match="interrupted synthesis"):
        SegmentGenerationService(PartialFailureEngine(), tmp_path).generate(
            project,
            segment,
            voice,
        )

    assert not list(tmp_path.rglob("version-0001.wav"))



def test_generation_uses_voice_profile_settings_and_allows_overrides(
    tmp_path: Path,
) -> None:
    project, segment, voice = _project()
    voice.generation_options = {
        "seed": 123,
        "voice_clone_max_text_tokens": 88,
        "max_new_frames": 500,
        "normalize_text": False,
    }
    engine = FakeEngine()

    SegmentGenerationService(engine, tmp_path).generate(
        project,
        segment,
        voice,
        options={"seed": 321},
    )

    assert engine.requests[0].options == {
        "seed": 321,
        "voice_clone_max_text_tokens": 88,
        "max_new_frames": 500,
    }
    asset = segment.selected_audio
    assert asset is not None
    assert asset.generation_options["normalize_text"] is False
    assert asset.generation_options["seed"] == 321
