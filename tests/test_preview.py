from __future__ import annotations

from pathlib import Path

import pytest

from voice_forge.domain import VoiceProfile
from voice_forge.engine import TTSRequest, TTSResult
from voice_forge.preview import VoicePreviewService


class FakeEngine:
    engine_id = "fake"

    def __init__(self) -> None:
        self.request: TTSRequest | None = None

    def generate(self, request: TTSRequest) -> TTSResult:
        self.request = request
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        request.output_path.write_bytes(b"preview")
        return TTSResult(
            output_path=request.output_path,
            sample_rate=24_000,
            channels=1,
            duration_seconds=1.5,
            engine_id=self.engine_id,
            model_id="fake-model",
        )


def test_preview_uses_profile_settings_and_speech_normalization(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference")
    voice = VoiceProfile(
        name="Документальный",
        language="ru",
        reference_audio=reference,
        generation_options={
            "seed": 77,
            "voice_clone_max_text_tokens": 88,
            "normalize_text": True,
        },
    )
    engine = FakeEngine()
    service = VoicePreviewService(engine, tmp_path / "previews")

    result = service.generate(voice, "ru", "В 2026 году вышло 3 фильма.")

    assert result.output_path.is_file()
    assert engine.request is not None
    assert engine.request.text != "В 2026 году вышло 3 фильма."
    assert engine.request.options == {
        "seed": 77,
        "voice_clone_max_text_tokens": 88,
    }
    assert engine.request.reference_audio == reference.resolve()


def test_preview_options_override_profile_seed(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference")
    voice = VoiceProfile(
        name="Seed",
        language="ru",
        reference_audio=reference,
        generation_options={"seed": 12, "normalize_text": False},
    )
    engine = FakeEngine()

    VoicePreviewService(engine, tmp_path / "previews").generate(
        voice, "ru", "Проверка.", options_override={"seed": 13}
    )

    assert engine.request is not None
    assert engine.request.options["seed"] == 13
    assert voice.generation_options["seed"] == 12


def test_preview_can_disable_normalization(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference")
    voice = VoiceProfile(
        name="Raw",
        language="ru",
        reference_audio=reference,
        generation_options={"normalize_text": False},
    )
    engine = FakeEngine()

    VoicePreviewService(engine, tmp_path / "previews").generate(
        voice, "ru", "В 2026 году."
    )

    assert engine.request is not None
    assert engine.request.text == "В 2026 году."


def test_preview_rejects_missing_reference(tmp_path: Path) -> None:
    voice = VoiceProfile(
        name="Missing",
        language="ru",
        reference_audio=tmp_path / "missing.wav",
    )
    with pytest.raises(ValueError, match="does not exist"):
        VoicePreviewService(FakeEngine(), tmp_path / "previews").generate(
            voice, "ru", "Проверка."
        )


def test_preview_rejects_empty_text(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference")
    voice = VoiceProfile(name="Test", language="ru", reference_audio=reference)

    with pytest.raises(ValueError, match="cannot be empty"):
        VoicePreviewService(FakeEngine(), tmp_path / "previews").generate(
            voice, "ru", "   "
        )
