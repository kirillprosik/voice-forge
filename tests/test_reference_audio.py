from __future__ import annotations

import math
import wave
from pathlib import Path

import pytest

from voice_forge.reference_audio import ReferenceAudioError, inspect_reference_audio


def _write_wav(
    path: Path,
    samples: list[int],
    *,
    rate: int = 16_000,
    channels: int = 1,
    width: int = 2,
) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(width)
        audio.setframerate(rate)
        frames = (
            int(sample).to_bytes(width, "little", signed=width != 1)
            for sample in samples
        )
        audio.writeframes(b"".join(frames))


def test_inspects_clean_reference_and_reports_metadata(tmp_path: Path) -> None:
    path = tmp_path / "voice.wav"
    _write_wav(path, [5000, -5000] * 80_000)

    report = inspect_reference_audio(path)

    assert report.duration_seconds == 10
    assert report.sample_rate == 16_000
    assert report.channels == 1
    assert report.sample_width_bytes == 2
    assert report.peak_level == pytest.approx(5000 / 32768)
    assert report.rms_dbfs == pytest.approx(20 * math.log10(5000 / 32768))
    assert report.warnings == ()


def test_warns_about_silence_and_short_duration(tmp_path: Path) -> None:
    path = tmp_path / "silent.wav"
    _write_wav(path, [0] * 16_000)

    report = inspect_reference_audio(path)

    assert report.is_silent
    assert any("короткая" in warning for warning in report.warnings)
    assert any("тишина" in warning for warning in report.warnings)


def test_warns_about_clipping(tmp_path: Path) -> None:
    path = tmp_path / "clipped.wav"
    _write_wav(path, [32767, -32768] * 80_000)

    report = inspect_reference_audio(path)

    assert any("клиппинг" in warning for warning in report.warnings)


def test_warns_about_low_level_audio(tmp_path: Path) -> None:
    path = tmp_path / "quiet.wav"
    _write_wav(path, [10, -10] * 80_000)

    report = inspect_reference_audio(path)

    assert any("средний уровень" in warning for warning in report.warnings)


def test_rejects_non_wav_or_invalid_audio(tmp_path: Path) -> None:
    path = tmp_path / "not-audio.wav"
    path.write_bytes(b"not an audio file")

    with pytest.raises(ReferenceAudioError):
        inspect_reference_audio(path)


def test_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ReferenceAudioError, match="не найден"):
        inspect_reference_audio(tmp_path / "missing.wav")


def test_rejects_truncated_wav(tmp_path: Path) -> None:
    path = tmp_path / "truncated.wav"
    _write_wav(path, [5000, -5000] * 80_000)
    path.write_bytes(path.read_bytes()[:-100])

    with pytest.raises(ReferenceAudioError, match="обрезан"):
        inspect_reference_audio(path)


def test_stereo_audio_is_supported(tmp_path: Path) -> None:
    path = tmp_path / "stereo.wav"
    _write_wav(path, [4000, -4000] * 80_000, channels=2)

    report = inspect_reference_audio(path)

    assert report.channels == 2
    assert report.duration_seconds == 5
    assert report.warnings == ()
