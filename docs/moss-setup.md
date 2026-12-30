# MOSS-TTS-Nano engine setup

Voice Forge integrates with MOSS through the upstream `moss-tts-nano` command.
It does not copy MOSS source files or bundle model weights.

## Runtime choice

Use the ONNX backend on CPU first:

- TTS model: `OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX`
- Audio tokenizer: `OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX`
- Backend: ONNX Runtime CPU
- Reference audio: optional; when supplied, MOSS uses it for voice cloning.

The upstream ONNX model card describes the ONNX graph export and its companion audio-tokenizer model. Both model repositories currently declare Apache-2.0. Keep the downloaded model files outside the Voice Forge Git repository.

## Install

Follow the current upstream installation instructions for MOSS-TTS-Nano, then install Voice Forge in the same Python environment so the `moss-tts-nano` executable is visible to the application.

Upstream repository: https://github.com/OpenMOSS/MOSS-TTS-Nano

The upstream project currently recommends Python 3.12. Its project metadata currently lists PyTorch and torchaudio as dependencies even though its ONNX inference documentation describes a torch-free ONNX execution path. Therefore, do not assume the installer is small or PyTorch-free; verify the exact dependency resolution for the target Windows environment before packaging.

## Voice Forge adapter

`MossTTSNanoEngine` invokes the documented CLI with `--backend onnx` and `--execution-provider cpu`. It writes the segment text to a temporary UTF-8 file, asks MOSS to write a temporary WAV, validates the WAV header, then copies the completed audio to the requested output path.

Optional adapter settings:

- `command`: executable name or full path, default `moss-tts-nano`.
- `model_dir`: local ONNX model directory passed as `--onnx-model-dir`.
- `cpu_threads`: ONNX Runtime thread count, default 4.
- `execution_provider`: `cpu` by default; `cuda` only when the matching ONNX Runtime GPU package and hardware are available.

Pass a reference recording using `TTSRequest.reference_audio`. Otherwise, a built-in voice preset can be selected with `TTSRequest.options["voice"]`.

## Important limitations

- The persistent-server adapter and mocked HTTP tests are implemented, but have not yet been validated against a real local MOSS installation or real audio.
- Model downloads and first-run cache creation are performed by the upstream MOSS runtime, not by Voice Forge.
- Voice cloning must only be used with a recording the user owns or has permission to use.
- Voice Forge's own speech normalizer is not yet wired into the generation service. MOSS currently applies its own default text cleanup.
- MOSS's long-text chunking is internal to one generation call. Voice Forge still generates and tracks its own editable segments independently.
