"""
BPM detection module for guitar audio.
Uses librosa for onset detection and autocorrelation.
"""

import numpy as np
import librosa
from typing import Dict, Optional, List, Tuple
import logging

logger = logging.getLogger(__name__)


def detect_bpm(
        audio_path: str,
        min_bpm: int = 60,
        max_bpm: int = 200,
        hop_length: int = 512
) -> Dict[str, Optional[any]]:
    """
    Определяет BPM аудиофайла.

    Args:
        audio_path: путь к аудиофайлу (WAV, MP3, etc)
        min_bpm: минимальный BPM для поиска
        max_bpm: максимальный BPM для поиска
        hop_length: размер шага для анализа (меньше = точнее, но медленнее)

    Returns:
        {
            "bpm": 120.5,                    # определённый BPM
            "confidence": 85.3,              # уверенность 0-100%
            "peaks": [0.5, 1.0, 1.5, ...],  # времена ударов в секундах
            "message": "BPM определён",      # текстовое сообщение
            "tempo_curve": [120, 121, ...]   # если BPM меняется (опционально)
        }
    """
    try:
        logger.info(f"Загрузка аудио: {audio_path}")

        # 1. Загружаем аудио
        y, sr = librosa.load(audio_path, sr=None, mono=True)

        if len(y) < sr * 1.5:  # меньше 1.5 секунд
            return {
                "bpm": None,
                "confidence": 0,
                "peaks": [],
                "message": "Аудио слишком короткое (минимум 1.5 секунды)"
            }

        logger.info(f"Аудио загружено: {len(y) / sr:.2f} сек, {sr} Гц")

        # 2. Определяем силу атаки (onset strength)
        onset_env = librosa.onset.onset_strength(
            y=y,
            sr=sr,
            hop_length=hop_length,
            aggregate=np.median
        )

        # 3. Автокорреляция для поиска периода
        autocorr = np.correlate(onset_env, onset_env, mode='full')
        autocorr = autocorr[len(autocorr) // 2:]

        # 4. Ищем пики в диапазоне BPM
        bpm_range = np.arange(min_bpm, max_bpm + 0.5, 0.5)
        scores = []

        for bpm in bpm_range:
            # Период в семплах (hop_length уже учтён)
            period_samples = sr * 60 / bpm / hop_length
            if period_samples < len(autocorr):
                score = autocorr[int(period_samples)]
                scores.append(score)
            else:
                scores.append(0)

        # 5. Находим BPM с максимальной корреляцией
        if max(scores) == 0:
            return {
                "bpm": None,
                "confidence": 0,
                "peaks": [],
                "message": "Не удалось найти ритмическую структуру"
            }

        best_idx = np.argmax(scores)
        bpm = bpm_range[best_idx]

        # 6. Вычисляем уверенность
        max_score = max(scores)
        mean_score = np.mean(scores)
        std_score = np.std(scores)

        # Чем больше разница между пиком и средним, тем выше уверенность
        if std_score > 0:
            confidence = min(100, ((max_score - mean_score) / (std_score + 0.01)) * 25)
        else:
            confidence = 50

        # 7. Находим точные моменты ударов
        peaks = librosa.onset.onset_detect(
            y=y,
            sr=sr,
            hop_length=hop_length,
            units='time',
            backtrack=True,
            pre_max=3,
            post_max=3,
            pre_avg=3,
            post_avg=3,
            delta=0.07,
            wait=3
        )

        # 8. Фильтруем слишком близкие пики (минимальный интервал 50 мс)
        if len(peaks) > 0:
            filtered_peaks = [peaks[0]]
            for p in peaks[1:]:
                if p - filtered_peaks[-1] > 0.05:
                    filtered_peaks.append(p)
            peaks = np.array(filtered_peaks)

        # 9. Дополнительная проверка: вычисляем BPM из пиков
        if len(peaks) >= 4:
            # Берём первые 20 пиков для стабильности
            peak_count = min(20, len(peaks))
            intervals = []
            for i in range(1, peak_count):
                interval = peaks[i] - peaks[i - 1]
                if 0.15 < interval < 2.0:  # между 30 и 400 BPM
                    intervals.append(60.0 / interval)

            if intervals:
                # Нормализуем к диапазону 60-180 (умножаем/делим на 2)
                normalized = []
                for b in intervals:
                    while b < 60:
                        b *= 2
                    while b > 180:
                        b /= 2
                    normalized.append(b)

                # Медианное значение
                bpm_from_peaks = np.median(normalized)

                # Если сильно отличается, берём среднее
                if abs(bpm - bpm_from_peaks) > 15:
                    bpm = (bpm + bpm_from_peaks) / 2

        # 10. Округляем до 1 знака
        bpm = round(float(bpm), 1)
        confidence = round(float(confidence), 1)

        logger.info(f"BPM определён: {bpm} (уверенность {confidence}%)")

        return {
            "bpm": bpm,
            "confidence": confidence,
            "peaks": peaks.tolist() if len(peaks) > 0 else [],
            "message": f"BPM: {bpm} (уверенность {confidence}%)",
            "tempo_curve": [bpm]  # пока просто один темп
        }

    except Exception as e:
        logger.error(f"Ошибка определения BPM: {str(e)}", exc_info=True)
        return {
            "bpm": None,
            "confidence": 0,
            "peaks": [],
            "message": f"Ошибка: {str(e)}"
        }


def detect_bpm_simple(
        audio_data: np.ndarray,
        sr: int,
        min_bpm: int = 60,
        max_bpm: int = 180
) -> Optional[float]:
    """
    Упрощённая версия для быстрого определения BPM.
    Использует энергию сигнала вместо onset_strength.

    Args:
        audio_data: numpy массив с аудиоданными
        sr: частота дискретизации
        min_bpm: минимальный BPM
        max_bpm: максимальный BPM

    Returns:
        BPM или None
    """
    try:
        # 1. Разбиваем на окна и считаем энергию
        hop_length = 512
        frame_length = 2048

        energy = np.array([
            np.sum(audio_data[i:i + frame_length] ** 2)
            for i in range(0, len(audio_data) - frame_length, hop_length)
        ])

        # 2. Нормализуем
        if np.max(energy) > 0:
            energy = energy / np.max(energy)
        else:
            return None

        # 3. Порог (топ 20% энергии * 0.7)
        threshold = np.percentile(energy, 80) * 0.7

        # 4. Находим пики
        peaks = []
        for i in range(1, len(energy) - 1):
            if energy[i] > threshold and energy[i] > energy[i - 1] and energy[i] > energy[i + 1]:
                peaks.append(i)

        if len(peaks) < 4:
            return None

        # 5. Считаем интервалы между пиками
        intervals = []
        for i in range(1, len(peaks)):
            diff = peaks[i] - peaks[i - 1]
            time_sec = diff * hop_length / sr
            if 0.15 < time_sec < 2.0:  # между 30 и 400 BPM
                bpm = 60.0 / time_sec
                # Нормализуем
                while bpm < min_bpm:
                    bpm *= 2
                while bpm > max_bpm:
                    bpm /= 2
                if min_bpm <= bpm <= max_bpm:
                    intervals.append(bpm)

        if len(intervals) < 3:
            return None

        # 6. Медианное значение
        bpm = np.median(intervals)

        # 7. Проверяем стабильность (отклонение)
        deviations = [abs(b - bpm) for b in intervals]
        avg_dev = np.mean(deviations)

        # Если разброс слишком большой, возвращаем None
        if avg_dev > 15:
            return None

        return round(float(bpm), 1)

    except Exception as e:
        logger.error(f"Ошибка в detect_bpm_simple: {str(e)}")
        return None


def get_tempo_events(
        peaks: List[float],
        bpm: float,
        beats_per_bar: int = 4
) -> List[Dict]:
    """
    Создаёт события для метронома на основе пиков.

    Args:
        peaks: времена ударов в секундах
        bpm: определённый BPM
        beats_per_bar: количество ударов в такте

    Returns:
        Список событий с информацией о тактах и долях
    """
    if not peaks or not bpm:
        return []

    beat_interval = 60.0 / bpm
    events = []

    for i, peak in enumerate(peaks):
        # Номер удара от начала
        beat_number = int(round(peak / beat_interval))

        # Такт и доля
        bar_number = beat_number // beats_per_bar
        beat_in_bar = beat_number % beats_per_bar
        is_downbeat = beat_in_bar == 0

        events.append({
            "time": peak,
            "beat_number": beat_number,
            "bar_number": bar_number,
            "beat_in_bar": beat_in_bar,
            "is_downbeat": is_downbeat,
            "beat_type": "quarter"  # можно определить по интервалам
        })

    return events


def quantize_notes_to_grid(
        notes: List[Dict],
        bpm: float,
        subdivision: str = "1/16"
) -> List[Dict]:
    """
    Квантует времена нот к ближайшей сетке.

    Args:
        notes: список нот с полями start и end
        bpm: BPM для сетки
        subdivision: "1/4", "1/8", "1/16", "1/32"

    Returns:
        Список нот с квантованными временами
    """
    if not bpm or not notes:
        return notes

    # Длительность четверти в секундах
    quarter_duration = 60.0 / bpm

    # Множители для разных длительностей
    multipliers = {
        "1/1": 4,
        "1/2": 2,
        "1/4": 1,
        "1/8": 0.5,
        "1/16": 0.25,
        "1/32": 0.125,
    }

    grid_step = quarter_duration * multipliers.get(subdivision, 0.25)

    quantized = []
    for note in notes:
        new_note = note.copy()

        # Квантуем начало
        start = note["start"]
        new_note["start"] = round(start / grid_step) * grid_step

        # Квантуем конец (если есть)
        if "end" in note:
            end = note["end"]
            new_note["end"] = round(end / grid_step) * grid_step

            # Если длительность стала 0, ставим минимальную
            if new_note["end"] - new_note["start"] < 0.001:
                new_note["end"] = new_note["start"] + grid_step

        quantized.append(new_note)

    return quantized


# ============ ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ============

def time_to_bars_beats(
        time_sec: float,
        bpm: float,
        beats_per_bar: int = 4
) -> Tuple[int, int, float]:
    """
    Преобразует время в секундах в такты, доли и долю внутри доли.

    Returns:
        (bar_number, beat_number, fraction)
        где fraction - позиция внутри доли (0.0 - 1.0)
    """
    if not bpm or bpm <= 0:
        return (0, 0, 0.0)

    beat_interval = 60.0 / bpm
    beat_index = time_sec / beat_interval

    bar_number = int(beat_index // beats_per_bar)
    beat_in_bar = int(beat_index % beats_per_bar)
    fraction = beat_index - int(beat_index)

    return (bar_number, beat_in_bar, fraction)


def get_beat_grid(
        duration: float,
        bpm: float,
        subdivision: str = "1/16"
) -> List[float]:
    """
    Создаёт сетку времени для указанной длительности.

    Returns:
        Список времен в секундах
    """
    if not bpm:
        return []

    quarter_duration = 60.0 / bpm

    multipliers = {
        "1/1": 4,
        "1/2": 2,
        "1/4": 1,
        "1/8": 0.5,
        "1/16": 0.25,
        "1/32": 0.125,
    }

    step = quarter_duration * multipliers.get(subdivision, 0.25)
    grid = np.arange(0, duration + step, step)
    return grid.tolist()