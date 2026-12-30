from __future__ import annotations

from pathlib import Path

import pytest

from voice_forge.domain import VoiceProfile
from voice_forge.engine import TTSRequest, TTSResult
from voice_forge.variants import VoiceVariantComparisonService


class RecordingEngine:
    engine_id = "fake"

    def __init__(self) -> None:
        self.requests: list[TTSRequest] = []

    def generate(self, request: TTSRequest) -> TTSResult:
        self.requests.append(request)
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        request.output_path.write_bytes(b"sample")
        return TTSResult(
            output_path=request.output_path,
            sample_rate=24_000,
            channels=1,
            duration_seconds=1.0,
            engine_id=self.engine_id,
            model_id="fake-model",
        )


def _voice(reference: Path) -> VoiceProfile:
    reference.write_bytes(b"reference")
    return VoiceProfile(
        name="Narrator",
        language="ru",
        reference_audio=reference,
        generation_options={
            "seed": 10,
            "voice_clone_max_text_tokens": 90,
            "max_new_frames": 400,
            "normalize_text": False,
        },
    )


def test_generates_same_phrase_with_distinct_seeds_and_same_settings(
    tmp_path: Path,
) -> None:
    voice = _voice(tmp_path / "voice.wav")
    engine = RecordingEngine()
    service = VoiceVariantComparisonService(engine, tmp_path / "variants")

    variants = service.generate(voice, "ru", "Один и тот же текст.", [10, 11, 12])

    assert [variant.seed for variant in variants] == [10, 11, 12]
    assert len({variant.result.output_path for variant in variants}) == 3
    assert [request.options["seed"] for request in engine.requests] == [10, 11, 12]
    assert all(request.text == "Один и тот же текст." for request in engine.requests)
    assert all(request.options["voice_clone_max_text_tokens"] == 90 for request in engine.requests)
    assert all(request.options["max_new_frames"] == 400 for request in engine.requests)


@pytest.mark.parametrize(
    ("seeds", "message"),
    [
        ([], "at least one"),
        ([1, 1], "unique"),
        ([1, -1], "between 0"),
        ([1, 2, 3, 4, 5, 6], "no more than five"),
    ],
)
def test_rejects_invalid_seed_sets(
    tmp_path: Path, seeds: list[int], message: str
) -> None:
    voice = _voice(tmp_path / "voice.wav")
    with pytest.raises(ValueError, match=message):
        VoiceVariantComparisonService(RecordingEngine(), tmp_path / "variants").generate(
            voice, "ru", "Проверка.", seeds
        )
