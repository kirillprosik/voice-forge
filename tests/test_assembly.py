from __future__ import annotations

import wave
from pathlib import Path

import pytest

from voice_forge.assembly import AudioAssemblyError, AudioAssemblyService
from voice_forge.domain import AudioAsset, Project, Segment


def _write_wav(
    path: Path,
    *,
    rate: int = 24_000,
    channels: int = 1,
    width: int = 2,
    frames: int = 24_000,
    value: int = 1,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sample = value.to_bytes(width, byteorder="little", signed=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(sample * channels * frames)
    return path


def _project_with_audio(tmp_path: Path) -> Project:
    project = Project(title="Сборка тест")
    for order, value in [(1, 2), (0, 1)]:
        path = _write_wav(tmp_path / f"part-{order}.wav", value=value)
        segment = Segment(text=f"Фрагмент {order + 1}", order=order)
        segment.add_audio_version(
            AudioAsset(
                path=path,
                sample_rate=24_000,
                channels=1,
                duration_seconds=1,
            )
        )
        project.add_segment(segment)
    return project


def test_assembles_segments_in_project_order_without_reencoding(tmp_path: Path) -> None:
    project = _project_with_audio(tmp_path)
    output = tmp_path / "final.wav"

    result = AudioAssemblyService().assemble(project, output)

    assert result.output_path == output
    assert result.segment_count == 2
    assert result.sample_rate == 24_000
    assert result.channels == 1
    assert result.duration_seconds == 2
    with wave.open(str(output), "rb") as wav:
        assert wav.getnframes() == 48_000
        assert wav.getsampwidth() == 2
        data = wav.readframes(2)
    assert data == (1).to_bytes(2, "little", signed=True) * 2


def test_inserts_requested_silence_between_segments(tmp_path: Path) -> None:
    project = _project_with_audio(tmp_path)
    output = tmp_path / "with-pause.wav"

    result = AudioAssemblyService().assemble(project, output, pause_seconds=0.5)

    assert result.duration_seconds == 2.5
    assert result.inserted_silence_seconds == 0.5
    with wave.open(str(output), "rb") as wav:
        wav.setpos(24_000)
        silence = wav.readframes(12_000)
    assert silence == b"\x00" * len(silence)


def test_refuses_to_assemble_when_a_segment_has_no_selected_audio() -> None:
    project = Project(title="Неполный проект")
    project.add_segment(Segment(text="Без звука", order=0))

    with pytest.raises(AudioAssemblyError, match="no selected audio"):
        AudioAssemblyService().assemble(project, Path("final.wav"))


def test_refuses_incompatible_wav_formats(tmp_path: Path) -> None:
    project = Project(title="Разные частоты")
    first = _write_wav(tmp_path / "first.wav", rate=24_000)
    second = _write_wav(tmp_path / "second.wav", rate=48_000)
    for order, path, rate in [(0, first, 24_000), (1, second, 48_000)]:
        segment = Segment(text=f"Фрагмент {order}", order=order)
        segment.add_audio_version(
            AudioAsset(
                path=path,
                sample_rate=rate,
                channels=1,
                duration_seconds=1,
            )
        )
        project.add_segment(segment)

    with pytest.raises(AudioAssemblyError, match="incompatible formats"):
        AudioAssemblyService().assemble(project, tmp_path / "final.wav")


def test_does_not_overwrite_source_file(tmp_path: Path) -> None:
    project = _project_with_audio(tmp_path)
    source = project.segments[0].selected_audio.path
    original = source.read_bytes()

    with pytest.raises(AudioAssemblyError, match="cannot overwrite"):
        AudioAssemblyService().assemble(project, source)

    assert source.read_bytes() == original


def test_rejects_missing_audio_file(tmp_path: Path) -> None:
    project = Project(title="Потерянный файл")
    segment = Segment(text="Нет файла", order=0)
    segment.add_audio_version(
        AudioAsset(
            path=tmp_path / "missing.wav",
            sample_rate=24_000,
            channels=1,
            duration_seconds=1,
        )
    )
    project.add_segment(segment)

    with pytest.raises(AudioAssemblyError, match="does not exist"):
        AudioAssemblyService().assemble(project, tmp_path / "final.wav")


def test_failed_assembly_does_not_replace_existing_output(tmp_path: Path) -> None:
    project = Project(title="Неполный проект")
    project.add_segment(Segment(text="Без звука", order=0))
    output = tmp_path / "final.wav"
    output.write_bytes(b"previous-good-export")

    with pytest.raises(AudioAssemblyError, match="no selected audio"):
        AudioAssemblyService().assemble(project, output)

    assert output.read_bytes() == b"previous-good-export"


def test_rejects_non_wav_asset(tmp_path: Path) -> None:
    project = Project(title="Не WAV")
    segment = Segment(text="Сжатый файл", order=0)
    segment.add_audio_version(
        AudioAsset(
            path=tmp_path / "audio.mp3",
            sample_rate=24_000,
            channels=1,
            duration_seconds=1,
            format="mp3",
        )
    )
    project.add_segment(segment)

    with pytest.raises(AudioAssemblyError, match="only WAV assets"):
        AudioAssemblyService().assemble(project, tmp_path / "final.wav")


def test_eight_bit_pcm_pause_uses_unsigned_silence_midpoint(tmp_path: Path) -> None:
    project = Project(title="8-bit silence")
    for order, value in [(0, 0), (1, 1)]:
        path = _write_wav(
            tmp_path / f"part-{order}.wav",
            width=1,
            frames=10,
            value=value,
        )
        segment = Segment(text=f"Фрагмент {order}", order=order)
        segment.add_audio_version(
            AudioAsset(
                path=path,
                sample_rate=24_000,
                channels=1,
                duration_seconds=10 / 24_000,
            )
        )
        project.add_segment(segment)

    output = tmp_path / "eight-bit.wav"
    AudioAssemblyService().assemble(project, output, pause_seconds=10 / 24_000)

    with wave.open(str(output), "rb") as wav:
        wav.setpos(10)
        assert wav.readframes(1) == b"\x80"


@pytest.mark.parametrize("pause", [-0.1, float("nan"), float("inf")])
def test_rejects_invalid_pause_duration(tmp_path: Path, pause: float) -> None:
    project = _project_with_audio(tmp_path)

    with pytest.raises(ValueError, match="finite and non-negative"):
        AudioAssemblyService().assemble(project, tmp_path / "final.wav", pause_seconds=pause)
