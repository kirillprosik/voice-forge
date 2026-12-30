"""Compare voice-profile samples across deterministic MOSS seeds."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from voice_forge.domain import VoiceProfile
from voice_forge.engine import TTSResult, TTSEngine
from voice_forge.preview import VoicePreviewService


@dataclass(frozen=True, slots=True)
class VoiceVariant:
    seed: int
    result: TTSResult


class VoiceVariantComparisonService:
    """Generate the same phrase with several seeds, preserving all other settings."""

    def __init__(self, engine: TTSEngine, output_dir: Path) -> None:
        self._preview = VoicePreviewService(engine, output_dir)

    def generate(
        self,
        voice: VoiceProfile,
        language: str,
        text: str,
        seeds: list[int],
    ) -> list[VoiceVariant]:
        if not seeds:
            raise ValueError("at least one seed is required")
        if len(seeds) > 5:
            raise ValueError("no more than five variants can be compared at once")
        if len(set(seeds)) != len(seeds):
            raise ValueError("variant seeds must be unique")
        if any(seed < 0 or seed > 2_147_483_647 for seed in seeds):
            raise ValueError("seeds must be between 0 and 2147483647")

        variants: list[VoiceVariant] = []
        for seed in seeds:
            result = self._preview.generate(
                voice,
                language,
                text,
                options_override={"seed": seed},
            )
            variants.append(VoiceVariant(seed=seed, result=result))
        return variants
