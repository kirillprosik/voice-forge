from __future__ import annotations

import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from voice_forge.engine import TTSRequest
from voice_forge.moss_engine import MossEngineError, MossTTSNanoEngine


def _write_wav(
    path: Path,
    *,
    rate: int = 48_000,
    channels: int = 2,
    frames: int = 96_000,
) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\x00\x00" * channels * frames)


def test_moss_adapter_invokes_onnx_cpu_and_returns_audio_metadata(tmp_path: Path) -> None:
    executable = tmp_path / "moss-tts-nano"
    executable.write_text("", encoding="utf-8")
    output = tmp_path / "result.wav"

    def fake_run(args, **kwargs):
        staged_path = Path(args[args.index("--output-audio-path") + 1])
        _write_wav(staged_path)
        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""
        return Completed()

    engine = MossTTSNanoEngine(command=[str(executable)])
    request = TTSRequest(
        text="Проверка синтеза.",
        language="ru",
        output_path=output,
        options={"seed": 123},
    )

    with patch("voice_forge.moss_engine.subprocess.run", side_effect=fake_run) as run:
        result = engine.generate(request)

    args = run.call_args.args[0]
    assert args[args.index("--backend") + 1] == "onnx"
    assert args[args.index("--execution-provider") + 1] == "cpu"
    assert args[args.index("--seed") + 1] == "123"
    assert result.output_path == output.resolve()
    assert result.sample_rate == 48_000
    assert result.channels == 2
    assert result.duration_seconds == 2
    assert result.model_id == "MOSS-TTS-Nano-100M-ONNX"


def test_moss_adapter_rejects_missing_reference_audio(tmp_path: Path) -> None:
    executable = tmp_path / "moss-tts-nano"
    executable.write_text("", encoding="utf-8")
    engine = MossTTSNanoEngine(command=[str(executable)])
    request = TTSRequest(
        text="Тест.",
        language="ru",
        output_path=tmp_path / "result.wav",
        reference_audio=tmp_path / "missing.wav",
    )

    with pytest.raises(MossEngineError, match="Reference audio does not exist"):
        engine.generate(request)


def test_moss_adapter_reports_missing_cli(tmp_path: Path) -> None:
    engine = MossTTSNanoEngine(command=["definitely-not-a-real-moss-command"])
    request = TTSRequest(text="Тест.", language="ru", output_path=tmp_path / "result.wav")

    with pytest.raises(MossEngineError, match="MOSS CLI was not found"):
        engine.generate(request)
