# MOSS-TTS-Nano engine setup

Голосовой цех integrates with the upstream `moss-tts-nano` package. It does not copy MOSS source files or bundle model weights.

## Runtime choice

Use the ONNX backend on CPU first:

- TTS model: `OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX`
- Audio tokenizer: `OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX`
- Backend: ONNX Runtime CPU
- Voice conditioning: reference audio uploaded with each generation request.

The upstream README describes the ONNX export as a standalone inference path that removes the PyTorch dependency during inference. Keep downloaded model files outside the Голосовой цех Git repository.

## Install

Follow the current installation instructions in the upstream repository, then install Голосовой цех in the same Python environment so the `moss-tts-nano` executable is visible.

Upstream repository: https://github.com/OpenMOSS/MOSS-TTS-Nano

The upstream project recommends Python 3.12. Confirm the exact package resolution on the target Windows machine before packaging; do not assume the whole development install is small just because the ONNX inference backend avoids PyTorch at runtime.

## Persistent server adapter

`MossTTSNanoEngine` starts the upstream `moss-tts-nano serve --backend onnx` process once, waits for `/health`, and sends segments to `/api/generate`. The ONNX runtime remains resident between requests. The server returns base64-encoded WAV audio; Голосовой цех validates the WAV metadata before accepting the asset.

The adapter can also connect to an already-running compatible MOSS server at the configured host and port. It only terminates a process that it started itself.

Settings:

- `command`: executable name or full path, default `moss-tts-nano`.
- `model_dir`: local ONNX model directory passed as `--onnx-model-dir`.
- `output_dir`: MOSS server output directory.
- `host` / `port`: local bind address, default `127.0.0.1:18083`.
- `cpu_threads`: ONNX Runtime thread count, default 4.
- `startup_timeout`: maximum time to wait for model/server startup.
- `request_timeout`: maximum time to wait for one synthesis request.

Pass a reference recording using `TTSRequest.reference_audio`. The desktop app accepts uncompressed PCM WAV reference recordings and inspects duration, peak level, RMS level, digital silence and clipping before saving a profile. Duration and level recommendations are warnings, not hard model requirements. The ONNX runtime resamples the reference and converts channel count internally. The desktop app also provides a short voice-profile audition: it synthesizes a user-entered phrase using the selected profile's current reference and generation settings, then plays the result without attaching it to a script segment. The current upstream ONNX server generation endpoint requires reference audio; built-in preset selection is not exposed by this adapter.

## Important limitations

- The persistent-server adapter, mocked HTTP tests, desktop background-generation integration and standalone voice-profile audition are implemented, but have not yet been validated against a real local MOSS installation or real audio.
- The server may download model files on first start if no local model directory is configured.
- Voice cloning must only be used with a recording the user owns or has permission to use.
- The application applies its conservative Russian speech normalizer before synthesis and records the exact synthesis text in generation provenance. The adapter disables MOSS optional text-normalization stages to avoid double normalization.
- MOSS performs internal text chunking; Голосовой цех still tracks its own editable segments independently.
- The upstream server currently returns each generated segment as a complete WAV payload. Streaming playback and incremental WAV writing are future work.


## Per-voice generation controls

Each voice profile stores its own generation settings in the project file. The desktop dialog exposes:

- `seed`: generation seed, allowing the user to keep a setting while comparing alternate seeds.
- `voice_clone_max_text_tokens`: MOSS voice-cloning text-token limit (default 75).
- `max_new_frames`: maximum generated frame count (default 375); this is a technical output limit, not a speaking-rate slider.
- `normalize_text`: enable or disable Голосовой цех's Russian number/date normalization before synthesis.

These controls do not independently change pitch, speaking rate, emotion or timbre. The reference recording remains the main voice identity/conditioning input. Different profiles can use different reference recordings. The desktop comparison workflow generates the same short phrase with three consecutive seeds, lets the user audition each WAV, and can save the selected seed back to the voice profile. It does not claim that a higher seed is better or that every seed will produce a perceptibly different voice. The exact effect of seeds and token/frame limits must be validated against the installed upstream model version before treating them as sound-design controls.
