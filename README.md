# Голосовой цех

**Голосовой цех** (GitHub repository and Python distribution: `voice-forge`; Python import package: `voice_forge`) is a local-first narration studio for long-form Russian and multilingual documentary voiceovers.

The project separates script preparation, segment editing, audio project management, and speech synthesis engines. TTS engines are adapters, not the application itself.

## Product goals

- Import and work with long scripts.
- Normalize supported Russian numbers, dates, percentages, ruble amounts and common units.
- Split text into editable sentence-based chunks while preserving source offsets.
- Generate and regenerate individual segments without rebuilding the entire narration.
- Keep voice profiles and reference recordings attached to a project.
- Preview, reorder, and manage generated segments.
- Assemble the final narration and export WAV.
- Support multiple replaceable TTS engines.

The current normalizer is intentionally conservative: it spells integers up to 999,999; handles calendar-valid dotted dates from 2000 through 2030; decimals up to three fractional digits; percentages; rubles/kopeks; and km/kg/g/l units. Ambiguous dates, long identifiers, zero-padded codes and unsupported numeric forms are preserved.

## Run the desktop interface

On Windows 11 with Python 3.12:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[desktop]"
python -m voice_forge.app
```

The desktop interface supports importing a UTF-8 text script, editing segments, managing voice profiles with reference recordings and saved per-profile synthesis settings, auditioning a profile with a short custom phrase, selecting existing audio versions, previewing a selected WAV, saving/opening `.vfproj` projects, and exporting a combined WAV. It can start MOSS in a background worker, generate or regenerate one segment, or run a cancellable sequential queue for all unfinished segments without freezing the interface. Each completed generation and its provenance are saved to the project automatically. Before using generation, install MOSS-TTS-Nano in the same Python environment as described in [the setup guide](docs/moss-setup.md). The adapter still needs validation on a real Windows installation.

## Initial technical direction

- Application language: Python.
- Initial engine: [MOSS-TTS-Nano](https://github.com/OpenMOSS/MOSS-TTS-Nano).
- Initial inference target: persistent local ONNX CPU server.
- UI and orchestration remain independent of model-specific APIs.
- Coqui TTS is a research reference; XTTS-v2 weights are not bundled because their CPML terms restrict use to non-commercial purposes.

## Current implementation

- Core project, segment, voice-profile and audio-asset domain objects.
- Engine-neutral TTS request/result protocol.
- Russian script splitting, project creation from source text, preserved character offsets and conservative speech-text normalization.
- Persistent MOSS ONNX server adapter with local process lifecycle, health checks, HTTP generation and WAV validation.
- Versioned, atomic JSON project persistence with project-relative media paths.
- Per-segment generation service with independent regeneration, retained prior versions and engine/model provenance. Speech normalization is applied at synthesis time while original editable text remains untouched.
- Sequential batch-generation service for unfinished segments, with progress callbacks, failure isolation and safe cancellation between synthesis requests.
- Lossless WAV assembly in project order, optional pauses, format validation and atomic export.
- PySide6 desktop interface for script import, segment editing, voice-profile setup with PCM WAV reference checks, short voice auditions and three-seed comparison, with persistent MOSS controls (seed, text-token limit, frame limit and speech normalization), background MOSS generation, a progress-tracked batch queue, project persistence, WAV preview and master export.
- Unit tests for domain, text preparation, script import, project persistence, single-segment and batch generation, voice-profile preview, and audio assembly.

The MOSS adapter is not yet verified against a real local model. GitHub Actions has also been queuing jobs without assigning runners, so test and lint results remain unconfirmed. Do not treat this repository as a packaged, ready-to-run desktop application yet.

## Planned milestones

1. **Foundation:** architecture, dependency and license boundaries, project structure.
2. **Core workflow:** project persistence, script import, segment editing and stable generation history.
3. **Text pipeline:** robust Russian normalization and configurable semantic chunking.
4. **Engine runtime:** validate MOSS on Windows, then support additional engines.
5. **Audio workflow:** preview and playback controls; lossless WAV assembly and export are implemented.
6. **Desktop UI:** initial local studio is implemented; improve voice-profile editing, generation settings, progress reporting and usability.
7. **Quality and packaging:** reliable tests, reproducible setup and installer.

## License

The project's own license has not yet been selected. Third-party components and model weights retain their respective licenses. See [docs/licensing.md](docs/licensing.md).
