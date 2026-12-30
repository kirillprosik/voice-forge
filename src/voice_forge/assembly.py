"""Lossless assembly of selected segment WAV files."""

from __future__ import annotations

import math
import os
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

from voice_forge.domain import Project


class AudioAssemblyError(RuntimeError):
    """Raised when project audio cannot be assembled into one WAV file."""


@dataclass(frozen=True, slots=True)
class AssemblyResult:
    output_path: Path
    sample_rate: int
    channels: int
    sample_width_bytes: int
    duration_seconds: float
    segment_count: int
    inserted_silence_seconds: float


@dataclass(frozen=True, slots=True)
class _WavInfo:
    path: Path
    sample_rate: int
    channels: int
    sample_width: int
    frame_count: int


class AudioAssemblyService:
    """Concatenate selected PCM WAV versions in project order without re-encoding."""

    def assemble(
        self,
        project: Project,
        output_path: Path,
        *,
        pause_seconds: float = 0.0,
    ) -> AssemblyResult:
        if not math.isfinite(pause_seconds) or pause_seconds < 0:
            raise ValueError("pause_seconds must be finite and non-negative")
        if not project.segments:
            raise AudioAssemblyError("project has no segments")

        destination = Path(output_path).expanduser().resolve()
        source_paths: set[Path] = set()
        infos: list[_WavInfo] = []

        for segment in sorted(project.segments, key=lambda item: item.order):
            asset = segment.selected_audio
            if asset is None:
                raise AudioAssemblyError(
                    f"segment {segment.order + 1} has no selected audio version"
                )
            if asset.format.lower() != "wav":
                raise AudioAssemblyError(
                    f"only WAV assets can be assembled without re-encoding: {asset.format}"
                )
            source = Path(asset.path).expanduser().resolve()
            if source == destination:
                raise AudioAssemblyError("output path cannot overwrite a source segment")
            if source in source_paths:
                raise AudioAssemblyError(
                    f"the same audio file is selected more than once: {source}"
                )
            source_paths.add(source)
            if not source.is_file():
                raise AudioAssemblyError(f"audio file does not exist: {source}")
            try:
                with wave.open(str(source), "rb") as wav:
                    if wav.getcomptype() != "NONE":
                        raise AudioAssemblyError(
                            f"compressed WAV is not supported: {source.name}"
                        )
                    info = _WavInfo(
                        path=source,
                        sample_rate=wav.getframerate(),
                        channels=wav.getnchannels(),
                        sample_width=wav.getsampwidth(),
                        frame_count=wav.getnframes(),
                    )
            except (wave.Error, OSError, EOFError) as exc:
                raise AudioAssemblyError(
                    f"cannot read WAV file {source}: {exc}"
                ) from exc
            if info.frame_count <= 0 or info.sample_rate <= 0 or info.channels <= 0:
                raise AudioAssemblyError(f"WAV file contains invalid audio metadata: {source}")
            if info.sample_rate != asset.sample_rate or info.channels != asset.channels:
                raise AudioAssemblyError(
                    f"project metadata does not match WAV header: {source.name}"
                )
            infos.append(info)

        reference = infos[0]
        for info in infos[1:]:
            if (
                info.sample_rate != reference.sample_rate
                or info.channels != reference.channels
                or info.sample_width != reference.sample_width
            ):
                raise AudioAssemblyError(
                    "selected WAV files have incompatible formats; "
                    "all files must use the same sample rate, channels and sample width"
                )

        pause_frames = round(pause_seconds * reference.sample_rate)
        silence_sample = b"\x80" if reference.sample_width == 1 else b"\x00"
        silence = silence_sample * pause_frames * reference.channels
        total_frames = sum(info.frame_count for info in infos)
        total_frames += pause_frames * max(0, len(infos) - 1)
        destination.parent.mkdir(parents=True, exist_ok=True)

        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)

            with wave.open(str(temporary_path), "wb") as output:
                output.setnchannels(reference.channels)
                output.setsampwidth(reference.sample_width)
                output.setframerate(reference.sample_rate)
                for index, info in enumerate(infos):
                    with wave.open(str(info.path), "rb") as source:
                        while frames := source.readframes(65_536):
                            output.writeframesraw(frames)
                    if index < len(infos) - 1 and silence:
                        output.writeframesraw(silence)
                output.writeframes(b"")

            with temporary_path.open("rb+") as assembled:
                os.fsync(assembled.fileno())
            os.replace(temporary_path, destination)
        except (OSError, wave.Error, EOFError, ValueError) as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise AudioAssemblyError(f"could not assemble project audio: {exc}") from exc

        duration = total_frames / reference.sample_rate
        return AssemblyResult(
            output_path=destination,
            sample_rate=reference.sample_rate,
            channels=reference.channels,
            sample_width_bytes=reference.sample_width,
            duration_seconds=duration,
            segment_count=len(infos),
            inserted_silence_seconds=pause_frames
            * max(0, len(infos) - 1)
            / reference.sample_rate,
        )
