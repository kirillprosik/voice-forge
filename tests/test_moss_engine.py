from __future__ import annotations

import base64
import io
import json
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from voice_forge.engine import TTSRequest
from voice_forge.moss_engine import (
    MossEngineError,
    MossTTSNanoEngine,
    _encode_multipart,
)


def _wav_bytes(*, rate: int = 48_000, channels: int = 2, frames: int = 96_000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(channels)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        audio.writeframes(b"\x00\x00" * channels * frames)
    return buffer.getvalue()


def test_multipart_payload_contains_text_and_reference_audio(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference-audio")
    body, content_type = _encode_multipart({"text": "Привет, мир!"}, reference)

    assert content_type.startswith("multipart/form-data; boundary=")
    assert "Привет, мир!".encode() in body
    assert b'name="prompt_audio"' in body
    assert b"reference-audio" in body


def test_server_adapter_posts_segment_and_returns_wav_metadata(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference-audio")
    output = tmp_path / "segment.wav"
    wav_data = _wav_bytes()
    response_data = json.dumps(
        {"audio_base64": base64.b64encode(wav_data).decode(), "sample_rate": 48_000}
    ).encode()

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return response_data

    engine = MossTTSNanoEngine()
    request = TTSRequest(
        text="Проверка синтеза.",
        language="ru",
        output_path=output,
        reference_audio=reference,
        options={
            "seed": 123,
            "voice_clone_max_text_tokens": 91,
            "max_new_frames": 480,
        },
    )

    with (
        patch.object(engine, "_health_is_ready", return_value=True),
        patch(
            "voice_forge.moss_engine.urllib.request.urlopen",
            return_value=FakeResponse(),
        ) as urlopen,
    ):
        result = engine.generate(request)

    sent_request = urlopen.call_args.args[0]
    assert sent_request.full_url.endswith("/api/generate")
    assert b"Проверка синтеза.".decode().encode() in sent_request.data
    assert b"123" in sent_request.data
    assert b"91" in sent_request.data
    assert b"480" in sent_request.data
    assert output.read_bytes() == wav_data
    assert result.sample_rate == 48_000
    assert result.channels == 2
    assert result.duration_seconds == 2
    assert result.model_id == "MOSS-TTS-Nano-100M-ONNX"


def test_server_adapter_requires_reference_audio(tmp_path: Path) -> None:
    engine = MossTTSNanoEngine()
    request = TTSRequest(
        text="Тест.",
        language="ru",
        output_path=tmp_path / "result.wav",
    )

    with pytest.raises(MossEngineError, match="requires reference audio"):
        engine.generate(request)


def test_server_adapter_rejects_missing_reference_file(tmp_path: Path) -> None:
    engine = MossTTSNanoEngine()
    request = TTSRequest(
        text="Тест.",
        language="ru",
        output_path=tmp_path / "result.wav",
        reference_audio=tmp_path / "missing.wav",
    )

    with pytest.raises(MossEngineError, match="Reference audio does not exist"):
        engine.generate(request)


def test_server_adapter_rejects_invalid_wav_response(tmp_path: Path) -> None:
    reference = tmp_path / "voice.wav"
    reference.write_bytes(b"reference-audio")
    output = tmp_path / "segment.wav"
    response_data = json.dumps(
        {"audio_base64": base64.b64encode(b"not-a-wav").decode(), "sample_rate": 48_000}
    ).encode()

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self):
            return response_data

    engine = MossTTSNanoEngine()
    request = TTSRequest(
        text="Тест.",
        language="ru",
        output_path=output,
        reference_audio=reference,
    )

    with (
        patch.object(engine, "_health_is_ready", return_value=True),
        patch("voice_forge.moss_engine.urllib.request.urlopen", return_value=FakeResponse()),
    ):
        with pytest.raises(MossEngineError, match="invalid WAV"):
            engine.generate(request)

    assert not output.exists()
