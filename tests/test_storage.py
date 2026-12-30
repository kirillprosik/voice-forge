from __future__ import annotations

import json
from pathlib import Path

import pytest

from voice_forge.domain import AudioAsset, Project, Segment, VoiceProfile
from voice_forge.storage import JsonProjectStore, ProjectStorageError


def _sample_project() -> Project:
    project = Project(
        title="Документальный выпуск",
        original_script="Первый абзац.\n\nВторой абзац.",
    )
    project.voice_profiles.append(
        VoiceProfile(
            name="Основной голос",
            language="ru",
            reference_audio=Path("voices/narrator.wav"),
            notes="Спокойная подача",
            generation_options={
                "seed": 17,
                "voice_clone_max_text_tokens": 90,
                "max_new_frames": 420,
                "normalize_text": False,
            },
        )
    )
    first = Segment(
        text="Первый абзац.",
        order=0,
        notes="Вступление",
        source_start=0,
        source_end=13,
    )
    first.add_audio_version(
        AudioAsset(
            path=Path("audio/segment-001.wav"),
            sample_rate=48_000,
            channels=2,
            duration_seconds=3.25,
            engine_id="moss-tts-nano-onnx-server",
            model_id="MOSS-TTS-Nano-100M-ONNX",
            generation_options={"seed": 42},
        )
    )
    project.add_segment(first)
    project.add_segment(
        Segment(text="Второй абзац.", order=1, source_start=15, source_end=28)
    )
    return project


def test_project_round_trip_preserves_ids_versions_and_voice_profiles(tmp_path: Path) -> None:
    store = JsonProjectStore()
    original = _sample_project()
    destination = store.save(original, tmp_path / "episode.vfproj")
    restored = store.load(destination)

    assert restored.id == original.id
    assert restored.updated_at == original.updated_at
    assert restored.title == original.title
    assert restored.original_script == original.original_script
    assert restored.voice_profiles[0].name == "Основной голос"
    assert restored.voice_profiles[0].generation_options == {
        "seed": 17,
        "voice_clone_max_text_tokens": 90,
        "max_new_frames": 420,
        "normalize_text": False,
    }
    assert (
        restored.voice_profiles[0].reference_audio
        == (tmp_path / "voices/narrator.wav").resolve()
    )
    assert [segment.order for segment in restored.segments] == [0, 1]
    assert (restored.segments[0].source_start, restored.segments[0].source_end) == (0, 13)
    assert (restored.segments[1].source_start, restored.segments[1].source_end) == (15, 28)
    assert restored.segments[0].selected_audio is not None
    assert (
        restored.segments[0].selected_audio.path
        == (tmp_path / "audio/segment-001.wav").resolve()
    )
    assert restored.segments[0].selected_audio.duration_seconds == 3.25
    assert restored.segments[0].selected_audio.engine_id == "moss-tts-nano-onnx-server"
    assert restored.segments[0].selected_audio.model_id == "MOSS-TTS-Nano-100M-ONNX"
    assert restored.segments[0].selected_audio.generation_options == {"seed": 42}


def test_store_rejects_unknown_schema_version(tmp_path: Path) -> None:
    path = tmp_path / "future.vfproj"
    path.write_text(json.dumps({"schema_version": 999, "project": {}}), encoding="utf-8")

    with pytest.raises(ProjectStorageError, match="unsupported project schema"):
        JsonProjectStore().load(path)


def test_store_rejects_timezone_naive_timestamps(tmp_path: Path) -> None:
    project = _sample_project()
    path = JsonProjectStore().save(project, tmp_path / "episode.vfproj")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["project"]["created_at"] = "2026-01-01T12:00:00"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProjectStorageError, match="must include a timezone"):
        JsonProjectStore().load(path)


def test_store_creates_parent_directory_and_portable_json(tmp_path: Path) -> None:
    path = JsonProjectStore().save(_sample_project(), tmp_path / "nested" / "episode.vfproj")
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert path.is_file()
    assert payload["schema_version"] == 1
    assert "Документальный выпуск" in path.read_text(encoding="utf-8")


def test_store_writes_absolute_media_inside_project_folder_as_relative_paths(
    tmp_path: Path,
) -> None:
    project = _sample_project()
    project.voice_profiles[0].reference_audio = (
        tmp_path / "voice_references" / "narrator.wav"
    ).resolve()
    project.segments[0].audio_versions[0].path = (
        tmp_path / "audio" / "segment-001.wav"
    ).resolve()

    path = JsonProjectStore().save(project, tmp_path / "episode.vfproj")
    payload = json.loads(path.read_text(encoding="utf-8"))

    voice_path = payload["project"]["voice_profiles"][0]["reference_audio"]
    audio_path = payload["project"]["segments"][0]["audio_versions"][0]["path"]
    assert voice_path == "voice_references/narrator.wav"
    assert audio_path == "audio/segment-001.wav"

    restored = JsonProjectStore().load(path)
    assert restored.voice_profiles[0].reference_audio == (
        tmp_path / "voice_references" / "narrator.wav"
    ).resolve()
    assert restored.segments[0].audio_versions[0].path == (
        tmp_path / "audio" / "segment-001.wav"
    ).resolve()


def test_store_keeps_external_media_as_absolute_paths(tmp_path: Path) -> None:
    project = _sample_project()
    external_path = (tmp_path.parent / "external-reference.wav").resolve()
    project.voice_profiles[0].reference_audio = external_path

    path = JsonProjectStore().save(project, tmp_path / "episode.vfproj")
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["project"]["voice_profiles"][0]["reference_audio"] == str(external_path)
