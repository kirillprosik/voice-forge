# Голосовой цех architecture

## Product boundary

Голосовой цех owns the authoring workflow and project data. A TTS engine only converts a text segment plus voice-conditioning data into audio. The UI must not call a model implementation directly.

## High-level components

```text
PySide6 desktop UI (initial shell)
  |
Application services
  |-- Project service
  |-- Script import service
  |-- Text preparation service
  |-- Segment generation service
  |-- Audio assembly/export service
  |
Domain model
  |-- Project
  |-- Script
  |-- Segment
  |-- VoiceProfile
  |-- GenerationJob
  |-- AudioAsset
  |
Ports / interfaces
  |-- TTS engine
  |-- Audio renderer
  |-- Versioned JSON project storage
  |
Adapters
  |-- MOSS-TTS-Nano (first candidate)
  |-- Future engines
  |-- Local filesystem
```

## Core workflow

1. Create a project and import a script.
2. Normalize text at synthesis time without destroying the original.
3. Split text into editable segments while preserving order and source offsets; the import service stores these ranges in the project.
4. Assign a voice profile and engine configuration; audition the profile with a short standalone sample before a long batch.
5. Generate each segment as an independent asset.
6. Allow a segment to be regenerated without invalidating unrelated assets.
7. Queue unfinished segments in project order; continue after individual failures and allow cancellation between requests.
8. Assemble selected segment versions in project order.
9. Export a WAV master and retain project metadata.

## Initial domain entities

- **Project:** project identity, title, language, settings, ordered scripts and segments.
- **Script:** original imported text and normalized representation.
- **Segment:** stable ID, order, text, status, selected audio version, optional notes.
- **VoiceProfile:** display name, reference audio path, language and persistent per-profile synthesis settings.
- **GenerationJob:** engine ID, segment ID, parameters, timestamps and result/error state.
- **AudioAsset:** file path, sample rate, channels, duration, format and provenance.

## Design rules

- Stable IDs: changing segment text must not change its identity.
- Immutable generation history: a new generation creates a new audio version.
- Local-first: project files and generated audio remain on the user's machine by default.
- Engine isolation: model-specific options live inside the engine adapter.
- Reproducibility: store engine/model version and generation parameters with every asset.
- Safe failure: a failed segment must not corrupt completed segments or the project.
- Explicit consent: voice cloning workflows must require the user to confirm they have rights to use the reference voice.

## Persistence

Segment generation is orchestrated by an application service. Each run creates a new versioned WAV asset and records engine ID, model ID and JSON-safe generation options. A failed regeneration does not remove previously generated audio.

Imported segment text remains unchanged in the project; the Russian speech normalizer produces a separate synthesis string and records it with generation provenance.

Projects are stored as versioned UTF-8 JSON files with the `.vfproj` extension. Saves use a temporary file and atomic replacement. Media stored inside the project folder is serialized as relative paths and resolves from the project file's directory, allowing a project folder to move as a unit. The desktop app copies voice-reference recordings into `voice_references/`, stores MOSS generation defaults on each voice profile, and writes generated segments into `audio/`; media outside the project folder remains an absolute path. Model weights and generated media are not embedded in the project file.

## Desktop shell

The PySide6 UI handles text-script import, segment editing, voice-profile creation with an explicit voice-rights confirmation and a PCM WAV reference-quality check (duration, peak, RMS, silence and clipping), standalone short voice auditions and side-by-side seed comparison with optional profile seed selection, project open/save, selected-version WAV preview, and lossless master export. Voice auditions use the profile's saved generation options but do not create or alter script segments or their version history. MOSS startup and per-segment generation run in a background QThread so long model loads do not freeze the window. The UI calls application services rather than model APIs directly, keeping the runtime replaceable. The internal Python package remains `voice_forge`.

## First implementation slice

Build the domain model and a minimal engine protocol before building the UI. Then add a fake/deterministic engine for tests, followed by the real MOSS adapter. This keeps project management testable without downloading model weights.


## Batch generation

`BatchGenerationService` selects draft, ready and failed segments in their project order. Segments already marked generated are skipped. A failed request is recorded against its segment and does not stop later work. Cancellation is checked between requests, so an in-flight model request is allowed to finish before the queue stops. Progress callbacks report the number attempted, total eligible segments and the segment just processed. The desktop worker atomically checkpoints the project after every attempted segment, so successful work and failure states are persisted incrementally rather than only at the end of a long queue.
