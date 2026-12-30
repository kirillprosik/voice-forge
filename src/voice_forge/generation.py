"""Application service for independent, versioned segment generation."""

from __future__ import annotations

from pathlib import Path

from voice_forge.domain import AudioAsset, Project, Segment, SegmentStatus, VoiceProfile, utc_now
from voice_forge.engine import TTSEngine, TTSRequest
from voice_forge.speech import normalize_for_speech


class GenerationError(RuntimeError):
    """Raised when a segment cannot be generated into a valid audio asset."""


class SegmentGenerationService:
    """Generate one segment without invalidating any other segment or audio version."""

    def __init__(self, engine: TTSEngine, output_dir: Path) -> None:
        self._engine = engine
        self._output_dir = Path(output_dir).expanduser().resolve()

    def generate(
        self,
        project: Project,
        segment: Segment,
        voice: VoiceProfile,
        *,
        options: dict[str, object] | None = None,
    ) -> AudioAsset:
        if segment not in project.segments:
            raise ValueError("segment does not belong to this project")
        if voice not in project.voice_profiles:
            raise ValueError("voice profile does not belong to this project")

        generation_options = dict(voice.generation_options)
        generation_options.update(options or {})
        normalize_text = generation_options.pop("normalize_text", True)
        if not isinstance(normalize_text, bool):
            raise ValueError("normalize_text option must be a boolean")
        use_russian_normalizer = normalize_text and project.language.lower().startswith("ru")
        speech_text = (
            normalize_for_speech(segment.text) if use_russian_normalizer else segment.text
        )
        engine_options = dict(generation_options)
        asset_options = dict(generation_options)
        asset_options["normalize_text"] = normalize_text
        asset_options["voice_forge_source_text"] = segment.text
        asset_options["voice_forge_speech_text"] = speech_text
        asset_options["voice_forge_normalizer"] = (
            "ru-numeric-v1" if use_russian_normalizer else "disabled"
        )
        version = len(segment.audio_versions) + 1
        output_path = (
            self._output_dir
            / str(project.id)
            / str(segment.id)
            / f"version-{version:04d}.wav"
        )
        segment.status = SegmentStatus.GENERATING
        project.updated_at = utc_now()

        try:
            result = self._engine.generate(
                TTSRequest(
                    text=speech_text,
                    language=project.language,
                    output_path=output_path,
                    reference_audio=voice.reference_audio,
                    options=engine_options,
                )
            )
            generated_path = Path(result.output_path).expanduser().resolve()
            if not generated_path.is_file():
                raise GenerationError(
                    f"TTS engine reported success but audio file is missing: {generated_path}"
                )
            if result.sample_rate <= 0 or result.channels <= 0 or result.duration_seconds <= 0:
                raise GenerationError("TTS engine returned invalid audio metadata")

            asset = AudioAsset(
                path=generated_path,
                sample_rate=result.sample_rate,
                channels=result.channels,
                duration_seconds=result.duration_seconds,
                engine_id=result.engine_id,
                model_id=result.model_id,
                generation_options=asset_options,
            )
            segment.add_audio_version(asset)
            project.updated_at = utc_now()
            return asset
        except Exception as exc:
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
            segment.status = SegmentStatus.FAILED
            project.updated_at = utc_now()
            if isinstance(exc, GenerationError):
                raise
            raise GenerationError(f"Could not generate segment {segment.id}: {exc}") from exc
