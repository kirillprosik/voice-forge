# Licensing and third-party components

This document records the initial due-diligence boundaries. It is not legal advice. Re-check the exact license files and model-card terms for the specific version/checkpoint before redistributing or using it commercially.

## Coqui TTS

- The Coqui TTS source repository identifies its code license as **MPL-2.0**.
- MPL-2.0 permits use and modification subject to its file-level copyleft and notice/source-distribution obligations.
- XTTS-v2 model weights are separately licensed under **Coqui Public Model License (CPML)**.
- The CPML text states that the model and its outputs are limited to non-commercial use. Do not bundle XTTS-v2 weights or make them the default engine for a commercial product.

References:
- https://github.com/coqui-ai/TTS
- https://huggingface.co/coqui/XTTS-v2
- https://huggingface.co/coqui/XTTS-v2/blob/main/LICENSE.txt

## MOSS-TTS-Nano

- The upstream source repository includes an Apache License 2.0 license file.
- The upstream project documents Russian language support, voice cloning, CPU inference and an ONNX inference path.
- Source-code license and model-weight license are distinct checks. Before shipping any checkpoint, verify the license and terms on the exact Hugging Face model repository used by the application, including the audio tokenizer.

References:
- https://github.com/OpenMOSS/MOSS-TTS-Nano
- https://huggingface.co/OpenMOSS-Team/MOSS-TTS-Nano
- https://huggingface.co/OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano

## Voice Forge policy

1. Do not copy third-party source files into this repository until their license and required notices have been reviewed.
2. Prefer integration through a documented adapter/API over forking an entire engine.
3. Keep model weights out of Git history.
4. Record engine version, model identifier, model license and attribution in the application.
5. Do not imply that a permissively licensed source repository automatically makes every linked model checkpoint permissively licensed.
6. The Voice Forge project's own license remains undecided until the dependency and distribution model is finalized.
