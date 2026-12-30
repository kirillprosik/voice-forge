"""Reference-audio inspection for voice-cloning profiles."""

from __future__ import annotations

import math
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ReferenceAudioReport:
    path: Path
    duration_seconds: float
    sample_rate: int
    channels: int
    sample_width_bytes: int
    peak_level: float
    rms_level: float
    warnings: tuple[str, ...]

    @property
    def peak_dbfs(self) -> float:
        return _to_dbfs(self.peak_level)

    @property
    def rms_dbfs(self) -> float:
        return _to_dbfs(self.rms_level)

    @property
    def is_silent(self) -> bool:
        return self.peak_level <= 1e-6


class ReferenceAudioError(ValueError):
    """Raised when a reference recording cannot be safely inspected or used."""


def inspect_reference_audio(
    path: Path,
    *,
    min_recommended_seconds: float = 5.0,
    max_recommended_seconds: float = 30.0,
) -> ReferenceAudioReport:
    """Inspect an uncompressed PCM WAV without loading the entire file into memory."""
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ReferenceAudioError(f"Файл не найден: {source}")
    if source.stat().st_size <= 44:
        raise ReferenceAudioError("WAV-файл пустой или слишком мал для аудиозаписи.")

    try:
        with wave.open(str(source), "rb") as audio:
            channels = audio.getnchannels()
            sample_rate = audio.getframerate()
            sample_width = audio.getsampwidth()
            frame_count = audio.getnframes()
            compression = audio.getcomptype()
            if compression != "NONE":
                raise ReferenceAudioError("Поддерживается только несжатый PCM WAV.")
            if channels < 1 or sample_rate < 1 or frame_count < 1:
                raise ReferenceAudioError("В WAV отсутствуют корректные аудиоданные.")
            if sample_width not in (1, 2, 3, 4):
                raise ReferenceAudioError(
                    f"Неподдерживаемая разрядность PCM: {sample_width * 8} бит."
                )

            peak = 0.0
            sum_squares = 0.0
            sample_count = 0
            while True:
                block = audio.readframes(16_384)
                if not block:
                    break
                values = _decode_pcm(block, sample_width)
                if not values:
                    continue
                block_peak = max(abs(value) for value in values)
                peak = max(peak, block_peak)
                sum_squares += sum(value * value for value in values)
                sample_count += len(values)
    except ReferenceAudioError:
        raise
    except (wave.Error, EOFError, OSError) as exc:
        raise ReferenceAudioError(
            "Не удалось прочитать WAV. Нужен целый файл с несжатым PCM-аудио."
        ) from exc

    if sample_count == 0:
        raise ReferenceAudioError("В WAV нет аудиосэмплов.")
    if sample_count != frame_count * channels:
        raise ReferenceAudioError(
            "WAV повреждён или обрезан: фактическое число аудиосэмплов "
            "не совпадает с заголовком файла."
        )
    duration = frame_count / sample_rate
    rms = math.sqrt(sum_squares / sample_count)
    warnings: list[str] = []

    if duration < min_recommended_seconds:
        warnings.append(
            f"Запись короткая: {duration:.1f} с. Для более устойчивого клонирования "
            f"лучше использовать примерно {min_recommended_seconds:.0f}–"
            f"{max_recommended_seconds:.0f} секунд чистой речи."
        )
    elif duration > max_recommended_seconds:
        warnings.append(
            f"Запись длинная: {duration:.1f} с. Для референса обычно достаточно "
            f"{min_recommended_seconds:.0f}–{max_recommended_seconds:.0f} секунд."
        )

    if peak <= 1e-6:
        warnings.append("В записи обнаружена цифровая тишина.")
    elif rms < 0.01:
        warnings.append(
            f"Очень низкий средний уровень ({_to_dbfs(rms):.1f} dBFS). "
            "Голос может быть слишком тихим."
        )
    elif rms < 0.03:
        warnings.append(
            f"Низкий средний уровень ({_to_dbfs(rms):.1f} dBFS). "
            "Проверь, хорошо ли слышна речь."
        )

    if peak >= 0.999:
        warnings.append(
            "Есть клиппинг: сигнал достигает цифрового максимума. "
            "Лучше использовать запись без перегрузки микрофона."
        )
    elif peak < 0.05 and peak > 1e-6:
        warnings.append(
            f"Пиковый уровень низкий ({_to_dbfs(peak):.1f} dBFS). "
            "Проверь громкость исходной записи."
        )

    return ReferenceAudioReport(
        path=source,
        duration_seconds=duration,
        sample_rate=sample_rate,
        channels=channels,
        sample_width_bytes=sample_width,
        peak_level=peak,
        rms_level=rms,
        warnings=tuple(warnings),
    )


def _decode_pcm(block: bytes, sample_width: int) -> list[float]:
    if sample_width == 1:
        return [(value - 128) / 128.0 for value in block]
    if sample_width == 2:
        usable = len(block) - len(block) % 2
        values = memoryview(block[:usable]).cast("h")
        return [value / 32768.0 for value in values]
    if sample_width == 3:
        usable = len(block) - len(block) % 3
        values: list[float] = []
        for offset in range(0, usable, 3):
            raw = int.from_bytes(block[offset : offset + 3], "little", signed=False)
            if raw & 0x800000:
                raw -= 0x1000000
            values.append(raw / 8388608.0)
        return values
    usable = len(block) - len(block) % 4
    values = memoryview(block[:usable]).cast("i")
    return [value / 2147483648.0 for value in values]


def _to_dbfs(level: float) -> float:
    return -math.inf if level <= 0 else 20.0 * math.log10(level)
