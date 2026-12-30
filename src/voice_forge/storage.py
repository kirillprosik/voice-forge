"""Versioned, atomic JSON persistence for Голосовой цех projects."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from voice_forge.domain import (
    AudioAsset,
    Project,
    Segment,
    SegmentStatus,
    VoiceProfile,
    utc_now,
)

PROJECT_SCHEMA_VERSION = 1


class ProjectStorageError(RuntimeError):
    """Raised when a project file cannot be saved or loaded safely."""


class JsonProjectStore:
    """Persist a complete project snapshot in a portable JSON file."""

    def save(self, project: Project, path: Path) -> Path:
        destination = Path(path).expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        project.updated_at = utc_now()
        payload = {
            "schema_version": PROJECT_SCHEMA_VERSION,
            "project": _project_to_dict(project, base_dir=destination.parent),
        }
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=destination.parent,
                prefix=f".{destination.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                json.dump(payload, temporary, ensure_ascii=False, indent=2)
                temporary.write("\n")
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(temporary_path, destination)
        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise ProjectStorageError(f"Could not save project to {destination}: {exc}") from exc
        return destination

    def load(self, path: Path) -> Project:
        source = Path(path).expanduser().resolve()
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("project document must be a JSON object")
            version = payload.get("schema_version")
            if version != PROJECT_SCHEMA_VERSION:
                raise ValueError(f"unsupported project schema version: {version!r}")
            raw_project = payload.get("project")
            if not isinstance(raw_project, dict):
                raise ValueError("project field must be an object")
            return _project_from_dict(raw_project, base_dir=source.parent)
        except (
            OSError,
            UnicodeError,
            json.JSONDecodeError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            raise ProjectStorageError(f"Could not load project from {source}: {exc}") from exc


def _project_to_dict(project: Project, *, base_dir: Path) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "title": project.title,
        "language": project.language,
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
        "original_script": project.original_script,
        "segments": [
            {
                "id": str(segment.id),
                "text": segment.text,
                "order": segment.order,
                "status": segment.status.value,
                "selected_audio_id": (
                    str(segment.selected_audio_id) if segment.selected_audio_id else None
                ),
                "notes": segment.notes,
                "source_start": segment.source_start,
                "source_end": segment.source_end,
                "audio_versions": [
                    {
                        "id": str(asset.id),
                        "path": _store_path(asset.path, base_dir),
                        "sample_rate": asset.sample_rate,
                        "channels": asset.channels,
                        "duration_seconds": asset.duration_seconds,
                        "format": asset.format,
                        "engine_id": asset.engine_id,
                        "model_id": asset.model_id,
                        "generation_options": asset.generation_options,
                        "created_at": asset.created_at.isoformat(),
                    }
                    for asset in segment.audio_versions
                ],
            }
            for segment in project.segments
        ],
        "voice_profiles": [
            {
                "id": str(voice.id),
                "name": voice.name,
                "language": voice.language,
                "reference_audio": (
                    _store_path(voice.reference_audio, base_dir)
                    if voice.reference_audio
                    else None
                ),
                "notes": voice.notes,
                "generation_options": voice.generation_options,
            }
            for voice in project.voice_profiles
        ],
    }


def _project_from_dict(data: dict[str, Any], *, base_dir: Path) -> Project:
    project = Project(
        id=UUID(data["id"]),
        title=str(data["title"]),
        language=str(data["language"]),
        created_at=_parse_datetime(data["created_at"]),
        updated_at=_parse_datetime(data["updated_at"]),
        original_script=str(data.get("original_script", "")),
    )
    for raw_voice in data.get("voice_profiles", []):
        project.voice_profiles.append(
            VoiceProfile(
                id=UUID(raw_voice["id"]),
                name=str(raw_voice["name"]),
                language=str(raw_voice["language"]),
                reference_audio=(
                    _resolve_stored_path(raw_voice["reference_audio"], base_dir)
                    if raw_voice.get("reference_audio")
                    else None
                ),
                notes=str(raw_voice.get("notes", "")),
                generation_options=dict(raw_voice.get("generation_options", {})),
            )
        )

    stored_updated_at = project.updated_at
    for raw_segment in data.get("segments", []):
        segment = Segment(
            id=UUID(raw_segment["id"]),
            text=str(raw_segment["text"]),
            order=int(raw_segment["order"]),
            status=SegmentStatus(raw_segment["status"]),
            selected_audio_id=(
                UUID(raw_segment["selected_audio_id"])
                if raw_segment.get("selected_audio_id")
                else None
            ),
            notes=str(raw_segment.get("notes", "")),
            source_start=(
                int(raw_segment["source_start"])
                if raw_segment.get("source_start") is not None
                else None
            ),
            source_end=(
                int(raw_segment["source_end"])
                if raw_segment.get("source_end") is not None
                else None
            ),
        )
        for raw_asset in raw_segment.get("audio_versions", []):
            segment.audio_versions.append(
                AudioAsset(
                    id=UUID(raw_asset["id"]),
                    path=_resolve_stored_path(raw_asset["path"], base_dir),
                    sample_rate=int(raw_asset["sample_rate"]),
                    channels=int(raw_asset["channels"]),
                    duration_seconds=float(raw_asset["duration_seconds"]),
                    format=str(raw_asset.get("format", "wav")),
                    engine_id=str(raw_asset.get("engine_id", "")),
                    model_id=str(raw_asset.get("model_id", "")),
                    generation_options=dict(raw_asset.get("generation_options", {})),
                    created_at=_parse_datetime(raw_asset["created_at"]),
                )
            )
        if segment.selected_audio_id and not any(
            asset.id == segment.selected_audio_id for asset in segment.audio_versions
        ):
            raise ValueError("selected audio version does not exist on its segment")
        project.add_segment(segment)
    project.updated_at = stored_updated_at
    return project


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("project timestamps must include a timezone")
    return parsed


def _store_path(value: Path, base_dir: Path) -> str:
    """Store project-local media as relative paths and external media as absolute paths."""
    candidate = Path(value).expanduser()
    root = base_dir.resolve()
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError:
        return str(resolved)


def _resolve_stored_path(value: str, base_dir: Path) -> Path:
    stored = Path(value)
    if stored.is_absolute():
        return stored
    return (base_dir / stored).resolve()
