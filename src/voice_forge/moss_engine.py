"""MOSS-TTS-Nano adapter using its documented command-line interface.

The model package and weights are installed separately. Voice Forge does not
vendor upstream code or download model files implicitly.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from pathlib import Path
from collections.abc import Sequence

from voice_forge.engine import TTSRequest, TTSResult


class MossEngineError(RuntimeError):
    """Raised when the MOSS runtime is unavailable or synthesis fails."""


class MossTTSNanoEngine:
    """Run MOSS-TTS-Nano through its supported CLI, defaulting to ONNX CPU."""

    def __init__(
        self,
        *,
        command: Sequence[str] = ("moss-tts-nano",),
        model_dir: Path | None = None,
        cpu_threads: int = 4,
        execution_provider: str = "cpu",
    ) -> None:
        if not command:
            raise ValueError("MOSS command cannot be empty")
        if cpu_threads < 1:
            raise ValueError("cpu_threads must be positive")
        if execution_provider not in {"cpu", "cuda"}:
            raise ValueError("execution_provider must be 'cpu' or 'cuda'")
        self._command = tuple(str(part) for part in command)
        self._model_dir = Path(model_dir).expanduser() if model_dir else None
        self._cpu_threads = cpu_threads
        self._execution_provider = execution_provider

    @property
    def engine_id(self) -> str:
        return "moss-tts-nano"

    def generate(self, request: TTSRequest) -> TTSResult:
        output_path = Path(request.output_path).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)

        reference = request.reference_audio
        if reference is not None:
            reference = Path(reference).expanduser().resolve()
            if not reference.is_file():
                raise MossEngineError(f"Reference audio does not exist: {reference}")

        executable = self._command[0]
        if shutil.which(executable) is None and not Path(executable).is_file():
            raise MossEngineError(
                "MOSS CLI was not found. Install MOSS-TTS-Nano in the selected "
                "Python environment or configure the command path."
            )

        with tempfile.TemporaryDirectory(prefix="voice-forge-moss-") as temp_dir:
            work_dir = Path(temp_dir)
            text_path = work_dir / "segment.txt"
            staged_audio = work_dir / "segment.wav"
            text_path.write_text(request.text, encoding="utf-8")

            args = [
                *self._command,
                "generate",
                "--backend",
                "onnx",
                "--execution-provider",
                self._execution_provider,
                "--cpu-threads",
                str(self._cpu_threads),
                "--text-file",
                str(text_path),
                "--output-audio-path",
                str(staged_audio),
                "--disable-wetext-processing",
                "--disable-normalize-tts-text",
            ]
            if self._model_dir is not None:
                args.extend(["--model-dir", str(self._model_dir.resolve())])
            if reference is not None:
                args.extend(["--prompt-speech", str(reference)])
            elif request.options.get("voice"):
                args.extend(["--voice", str(request.options["voice"])])
            if request.options.get("seed") is not None:
                args.extend(["--seed", str(int(request.options["seed"]))])

            try:
                completed = subprocess.run(
                    args,
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
            except OSError as exc:
                raise MossEngineError(f"Could not start MOSS runtime: {exc}") from exc

            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout).strip()
                raise MossEngineError(
                    f"MOSS synthesis failed with exit code {completed.returncode}: "
                    f"{detail[-2000:]}"
                )
            if not staged_audio.is_file():
                raise MossEngineError("MOSS finished without creating the expected WAV file")

            try:
                with wave.open(str(staged_audio), "rb") as audio:
                    sample_rate = audio.getframerate()
                    channels = audio.getnchannels()
                    frames = audio.getnframes()
                if sample_rate <= 0 or channels <= 0:
                    raise ValueError("invalid WAV metadata")
                duration = frames / sample_rate
            except (wave.Error, OSError, ValueError) as exc:
                raise MossEngineError(f"MOSS produced an invalid WAV file: {exc}") from exc

            shutil.copy2(staged_audio, output_path)

        return TTSResult(
            output_path=output_path,
            sample_rate=sample_rate,
            channels=channels,
            duration_seconds=duration,
            engine_id=self.engine_id,
            model_id="MOSS-TTS-Nano-100M-ONNX",
        )
