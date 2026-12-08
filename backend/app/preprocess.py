"""
Подготовка аудио перед распознаванием.

1. Подстройка строя: если запись отличается от стандарта 440 Гц на десятки центов, ноты
   оказываются «между» полутонами, и распознавание путает соседние ноты и добавляет лишние.
2. Срез гула ниже самой низкой струны: бас-бочка и шум дают ложные низкие ноты.
3. Нормализация громкости: тихие записи иначе не проходят пороги и теряют ноты.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, asdict
from fractions import Fraction
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import butter, resample_poly, sosfiltfilt

logger = logging.getLogger(__name__)

SAMPLE_RATE = 22050          # родная частота Basic Pitch
MIN_TUNING_SEMITONES = 0.10  # меньше 10 центов не трогаем: оценка точнее не бывает
TARGET_PEAK = 0.9
MAX_GAIN_DB = 20.0


@dataclass
class PreparedAudio:
    path: Path
    time_scale: float = 1.0     # время_в_оригинале = время_в_подготовленном * time_scale
    tuning_cents: float = 0.0   # найденное отклонение записи от 440 Гц
    gain_db: float = 0.0
    highpass_hz: float = 0.0
    applied: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("path")
        return {k: round(v, 3) if isinstance(v, float) else v for k, v in d.items()}


def _estimate_tuning(y: np.ndarray, sr: int) -> float:
    """Отклонение строя в полутонах, в диапазоне [-0.5, 0.5)."""
    try:
        return float(librosa.estimate_tuning(y=y, sr=sr, resolution=0.01))
    except Exception:
        logger.warning("Не удалось оценить строй записи", exc_info=True)
        return 0.0


def _retune(y: np.ndarray, tuning: float) -> tuple[np.ndarray, float]:
    """Сдвигает высоту на -tuning полутонов пересэмплированием.

    Возвращает (новый сигнал, time_scale). Пересэмплирование чуть растягивает/сжимает
    время (не более ~3%), time_scale нужен, чтобы вернуть времена нот на исходную шкалу.
    """
    pitch_scale = 2.0 ** (-tuning / 12.0)                 # во сколько раз нужно изменить частоты
    ratio = Fraction(1.0 / pitch_scale).limit_denominator(1000)  # up/down
    up, down = ratio.numerator, ratio.denominator
    return resample_poly(y, up, down).astype(np.float32), down / up


def prepare_audio(wav_path: Path, fmin_hz: float) -> PreparedAudio:
    """Возвращает подготовленный WAV. При любой ошибке отдаёт исходный файл без изменений."""
    wav_path = Path(wav_path)
    try:
        y, sr = librosa.load(str(wav_path), sr=SAMPLE_RATE, mono=True)
        if len(y) < sr // 4 or float(np.max(np.abs(y))) < 1e-5:
            return PreparedAudio(wav_path)

        out = PreparedAudio(wav_path)

        # 1. Строй
        tuning = _estimate_tuning(y, sr)
        out.tuning_cents = tuning * 100.0
        if abs(tuning) >= MIN_TUNING_SEMITONES:
            y, out.time_scale = _retune(y, tuning)

        # 2. Срез гула ниже диапазона гитары (с запасом: 0.8 от самой низкой ноты)
        cutoff = 0.8 * fmin_hz
        if 20.0 < cutoff < sr / 2 * 0.9:
            sos = butter(4, cutoff / (sr / 2), btype="highpass", output="sos")
            y = sosfiltfilt(sos, y).astype(np.float32)
            out.highpass_hz = cutoff

        # 3. Нормализация по пику, усиление ограничено
        peak = float(np.max(np.abs(y)))
        if peak > 1e-4:
            gain = min(TARGET_PEAK / peak, 10 ** (MAX_GAIN_DB / 20))
            y = (y * gain).astype(np.float32)
            out.gain_db = float(20 * np.log10(gain))

        out.path = wav_path.with_name(f"{wav_path.stem}_prep.wav")
        sf.write(str(out.path), y, sr)
        out.applied = True
        logger.info("Подготовка аудио: %s", out.to_dict())
        return out
    except Exception:
        logger.exception("Подготовка аудио не удалась, используем исходный файл")
        return PreparedAudio(wav_path)