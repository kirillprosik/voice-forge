# Voice Forge

**Voice Forge** is a local-first narration studio for long-form Russian and multilingual documentary voiceovers.

The project separates the desktop/workspace experience, text preparation pipeline, audio project management, and speech synthesis engines. TTS engines are adapters, not the application itself.

## Product goals

- Import and work with long scripts.
- Normalize Russian numbers, supported dates, percentages, ruble amounts and common units.
- Split text into editable sentence-based chunks while preserving source offsets.

The current normalizer is intentionally conservative: it spells integers up to 999,999,
handles calendar-valid dotted dates from 2000 through 2030, decimals up to three
fractional digits, percentages, rubles/kopeks and km/kg/g/l units. Ambiguous dates,
long identifiers, zero-padded codes and unsupported numeric forms are preserved.
- Generate and regenerate individual segments without rebuilding the entire narration.
- Keep voice profiles and reference recordings attached to a project.
- Preview, reorder, and manage generated segments.
- Assemble the final narration and export WAV.
- Support multiple replaceable TTS engines.

## Initial technical direction

- Application language: Python.
- Initial engine candidate: [MOSS-TTS-Nano](https://github.com/OpenMOSS/MOSS-TTS-Nano).
- Initial inference target: local CPU / ONNX where practical.
- UI and orchestration remain independent of model-specific APIs.
- Coqui TTS is a research reference; XTTS-v2 weights are not bundled because their CPML terms restrict use to non-commercial purposes.

## Repository status

This repository is at the architecture and foundation stage. No model weights or third-party source code are vendored.

## Planned milestones

1. **Foundation:** architecture, dependency and license boundaries, project structure.
2. **Core data model:** projects, scripts, segments, voice profiles, generation jobs.
3. **Text pipeline:** Russian-aware normalization and semantic chunking.
4. **Engine adapter:** first MOSS-TTS-Nano integration behind a stable interface.
5. **Audio workflow:** preview, per-segment regeneration, timeline/order, WAV export.
6. **Desktop UI:** usable local studio.
7. **Quality and packaging:** tests, reproducible setup, installer and documentation.

## License

The project's own license has not yet been selected. Third-party components and model weights retain their respective licenses. See [docs/licensing.md](docs/licensing.md).
