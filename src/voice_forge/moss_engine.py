"""Persistent local MOSS-TTS-Nano ONNX server adapter.

The model is loaded once by the upstream FastAPI server. Voice Forge sends
one segment per HTTP request and receives WAV bytes encoded in the JSON reply.
"""
from __future__ import annotations

import base64
import json
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Sequence

from voice_forge.engine import TTSRequest, TTSResult


class MossEngineError(RuntimeError):
    """Raised when the MOSS runtime is unavailable or synthesis fails."""


class MossTTSNanoEngine:
    """Manage a persistent upstream MOSS ONNX server on the local machine."""

    def __init__(
        self,
        *,
        command: Sequence[str] = ("moss-tts-nano",),
        model_dir: Path | None = None,
        output_dir: Path | None = None,
        host: str = "127.0.0.1",
        port: int = 18083,
        cpu_threads: int = 4,
        startup_timeout: float = 900.0,
        request_timeout: float = 900.0,
    ) -> None:
        if not command:
            raise ValueError("MOSS command cannot be empty")
        if not 1 <= port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if cpu_threads < 1:
            raise ValueError("cpu_threads must be positive")
        if startup_timeout <= 0 or request_timeout <= 0:
            raise ValueError("timeouts must be positive")
        self._command = tuple(str(part) for part in command)
        self._model_dir = Path(model_dir).expanduser().resolve() if model_dir else None
        default_output_dir = Path.cwd() / "voice-forge-moss"\n        self._output_dir = Path(output_dir or default_output_dir).expanduser().resolve()
        self._host = host
        self._port = port
        self._cpu_threads = cpu_threads
        self._startup_timeout = startup_timeout
        self._request_timeout = request_timeout
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def engine_id(self) -> str:
        return "moss-tts-nano-onnx-server"

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}"

    def start(self) -> None:
        """Start MOSS once; its ONNX model remains resident until stop()."""
        if self._health_is_ready():
            return
        executable = self._command[0]
        if shutil.which(executable) is None and not Path(executable).is_file():
            raise MossEngineError(
                "MOSS CLI was not found. Install MOSS-TTS-Nano in this Python "
                "environment or configure the executable path."
            )
        if self._port_is_in_use():
            raise MossEngineError(
                f"Port {self._port} is already in use, but no MOSS health endpoint "
                "answered. Choose another port or stop the other service."
            )

        self._output_dir.mkdir(parents=True, exist_ok=True)
        args = [
            *self._command,
            "serve",
            "--backend",
            "onnx",
            "--host",
            self._host,
            "--port",
            str(self._port),
            "--cpu-threads",
            str(self._cpu_threads),
            "--execution-provider",
            "cpu",
            "--output-dir",
            str(self._output_dir),
        ]
        if self._model_dir is not None:
            args.extend(["--onnx-model-dir", str(self._model_dir)])
        try:
            self._process = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            raise MossEngineError(f"Could not start MOSS server: {exc}") from exc

        deadline = time.monotonic() + self._startup_timeout
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                code = self._process.returncode
                self._process = None
                raise MossEngineError(f"MOSS server exited during startup (code {code})")
            if self._health_is_ready():
                return
            time.sleep(0.5)
        self.stop()
        raise MossEngineError(
            f"MOSS server did not become ready within {self._startup_timeout:g} seconds"
        )

    def stop(self) -> None:
        """Stop only the server process started by this engine instance."""
        process = self._process
        self._process = None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    def generate(self, request: TTSRequest) -> TTSResult:
        if request.reference_audio is None:
            raise MossEngineError(
                "The MOSS ONNX server API currently requires reference audio for "
                "voice cloning. Choose a voice reference recording."
            )
        reference = Path(request.reference_audio).expanduser().resolve()
        if not reference.is_file():
            raise MossEngineError(f"Reference audio does not exist: {reference}")
        if not self._health_is_ready():
            self.start()

        fields = {
            "text": request.text,
            "enable_text_normalization": "0",
            "enable_normalize_tts_text": "0",
            "cpu_threads": str(self._cpu_threads),
            "seed": str(int(request.options.get("seed", 0))),
            "voice_clone_max_text_tokens": str(
                int(request.options.get("voice_clone_max_text_tokens", 75))
            ),
            "max_new_frames": str(int(request.options.get("max_new_frames", 375))),
        }
        body, content_type = _encode_multipart(fields, reference)
        http_request = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=body,
            headers={"Content-Type": content_type},
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self._request_timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise MossEngineError(f"MOSS server returned HTTP {exc.code}: {detail[:2000]}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise MossEngineError(f"Could not complete MOSS request: {exc}") from exc

        if "error" in payload:
            raise MossEngineError(str(payload["error"]))
        try:
            audio_bytes = base64.b64decode(payload["audio_base64"], validate=True)
            sample_rate = int(payload["sample_rate"])
        except (KeyError, ValueError, TypeError) as exc:
            raise MossEngineError("MOSS server returned an invalid audio response") from exc

        output_path = Path(request.output_path).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(audio_bytes)
        try:
            with wave.open(str(output_path), "rb") as audio:
                channels = audio.getnchannels()
                frames = audio.getnframes()
                actual_rate = audio.getframerate()
            if actual_rate != sample_rate or channels <= 0 or actual_rate <= 0:
                raise ValueError("inconsistent WAV metadata")
            duration = frames / actual_rate
        except (wave.Error, OSError, ValueError) as exc:
            output_path.unlink(missing_ok=True)
            raise MossEngineError(f"MOSS returned an invalid WAV file: {exc}") from exc

        return TTSResult(
            output_path=output_path,
            sample_rate=sample_rate,
            channels=channels,
            duration_seconds=duration,
            engine_id=self.engine_id,
            model_id="MOSS-TTS-Nano-100M-ONNX",
        )

    def _health_is_ready(self) -> bool:
        try:
            with urllib.request.urlopen(f"{self.base_url}/health", timeout=2) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload.get("status") == "ok"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
            return False

    def _port_is_in_use(self) -> bool:
        with socket.socket() as sock:
            return sock.connect_ex((self._host, self._port)) == 0

    def __enter__(self) -> MossTTSNanoEngine:
        self.start()
        return self

    def __exit__(self, *_: object) -> None:
        self.stop()


def _encode_multipart(fields: dict[str, str], audio_path: Path) -> tuple[bytes, str]:
    boundary = f"voice-forge-{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode(),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )
    chunks.extend(
        [
            f"--{boundary}\r\n".encode(),
            (
                'Content-Disposition: form-data; name="prompt_audio"; '
                f'filename="{audio_path.name}"\r\n'
            ).encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            audio_path.read_bytes(),
            b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
    )
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"
