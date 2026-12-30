"""Engine-neutral contracts for speech synthesis adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class TTSRequest:
    text: str
    language: str
    output_path: Path
    reference_audio: Path | None = None
    options: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("TTS text cannot be empty")
        if not self.language.strip():
            raise ValueError("language cannot be empty")


@dataclass(frozen=True, slots=True)
class TTSResult:
    output_path: Path
    sample_rate: int
    channels: int
    duration_seconds: float
    engine_id: str
    model_id: str


class TTSEngine(Protocol):
    """Contract implemented by each speech synthesis engine adapter."""

    @property
    def engine_id(self) -> str:
        """Stable machine-readable engine identifier."""

    def generate(self, request: TTSRequest) -> TTSResult:
        """Generate one audio segment and return metadata for the resulting file."""
