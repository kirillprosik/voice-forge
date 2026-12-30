"""Core project entities. This module has no dependency on a TTS engine or UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from uuid import UUID, uuid4


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SegmentStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    GENERATING = "generating"
    GENERATED = "generated"
    FAILED = "failed"


@dataclass(slots=True)
class AudioAsset:
    path: Path
    sample_rate: int
    channels: int
    duration_seconds: float
    format: str = "wav"
    engine_id: str = ""
    model_id: str = ""
    generation_options: dict[str, object] = field(default_factory=dict)
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if self.channels <= 0:
            raise ValueError("channels must be positive")
        if self.duration_seconds < 0:
            raise ValueError("duration_seconds cannot be negative")


@dataclass(slots=True)
class VoiceProfile:
    name: str
    language: str
    reference_audio: Path | None = None
    notes: str = ""
    generation_options: dict[str, object] = field(default_factory=dict)
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("voice profile name cannot be empty")
        if not self.language.strip():
            raise ValueError("voice profile language cannot be empty")


@dataclass(slots=True)
class Segment:
    text: str
    order: int
    id: UUID = field(default_factory=uuid4)
    status: SegmentStatus = SegmentStatus.DRAFT
    audio_versions: list[AudioAsset] = field(default_factory=list)
    selected_audio_id: UUID | None = None
    notes: str = ""
    source_start: int | None = None
    source_end: int | None = None

    def __post_init__(self) -> None:
        if self.order < 0:
            raise ValueError("segment order cannot be negative")
        if not self.text.strip():
            raise ValueError("segment text cannot be empty")
        if (self.source_start is None) != (self.source_end is None):
            raise ValueError("source_start and source_end must be set together")
        if self.source_start is not None and (
            self.source_start < 0 or self.source_end is None or self.source_end <= self.source_start
        ):
            raise ValueError("invalid segment source range")

    @property
    def selected_audio(self) -> AudioAsset | None:
        if self.selected_audio_id is None:
            return None
        return next(
            (asset for asset in self.audio_versions if asset.id == self.selected_audio_id),
            None,
        )

    def add_audio_version(self, asset: AudioAsset, *, select: bool = True) -> None:
        if any(existing.id == asset.id for existing in self.audio_versions):
            raise ValueError("audio asset is already attached to this segment")
        self.audio_versions.append(asset)
        if select:
            self.selected_audio_id = asset.id
        self.status = SegmentStatus.GENERATED


@dataclass(slots=True)
class Project:
    title: str
    language: str = "ru"
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    original_script: str = ""
    segments: list[Segment] = field(default_factory=list)
    voice_profiles: list[VoiceProfile] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("project title cannot be empty")
        if not self.language.strip():
            raise ValueError("project language cannot be empty")

    def add_segment(self, segment: Segment) -> None:
        if any(existing.id == segment.id for existing in self.segments):
            raise ValueError("segment is already in this project")
        if any(existing.order == segment.order for existing in self.segments):
            raise ValueError("segment order must be unique within a project")
        self.segments.append(segment)
        self.segments.sort(key=lambda item: item.order)
        self.updated_at = utc_now()
