"""Short, non-destructive voice-profile audition service."""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

from voice_forge.domain import VoiceProfile
from voice_forge.engine import TTSResult, TTSEngine, TTSRequest
from voice_forge.speech import normalize_for_speech


class VoicePreviewService:
    """Generate a disposable sample using a voice profile's current settings."""

    def __init__(self, engine: TTSEngine, output_dir: Path) -> None:
        self.engine = engine
        self._output_dir = Path(output_dir).expanduser().resolve()

    def generate(
        self,
        voice: VoiceProfile,
        language: str,
        text: str,
        *,
        options_override: dict[str, object] | None = None,
    ) -> TTSResult:
        if not text.strip():
            raise ValueError("preview text cannot be empty")
        if voice.reference_audio is None:
            raise ValueError("voice profile has no reference recording")
        reference = Path(voice.reference_audio).expanduser().resolve()
        if not reference.is_file():
            raise ValueError(f"voice reference recording does not exist: {reference}")

        options = dict(voice.generation_options)
        normalize_text = options.pop("normalize_text", True)
        if options_override:
            options.update(options_override)
        if not isinstance(normalize_text, bool):
            raise ValueError("normalize_text option must be a boolean")
        speech_text = (
            normalize_for_speech(text)
            if normalize_text and language.lower().startswith("ru")
            else text
        )
        request = TTSRequest(
            text=speech_text,
            language=language,
            output_path=self._output_dir / f"voice-preview-{uuid4().hex}.wav",
            reference_audio=reference,
            options=options,
        )
        result = self.engine.generate(request)
        output_path = Path(result.output_path).expanduser().resolve()
        if not output_path.is_file():
            raise RuntimeError("TTS engine reported success but preview audio is missing")
        if result.sample_rate <= 0 or result.channels <= 0 or result.duration_seconds <= 0:
            raise RuntimeError("TTS engine returned invalid preview audio metadata")
        return result
