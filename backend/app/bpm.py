"""
BPM detection module for guitar audio.
Uses librosa for onset detection and autocorrelation.
"""

import numpy as np
import librosa
from typing import Any, Dict, List, Optional, Tuple
import logging

logger = logging.getLogger(__name__)

# Замените в bpm.py ТОЛЬКО функцию detect_bpm этим кодом (остальные функции файла не трогайте).
# Вверху bpm.py должно быть: import numpy as np, import librosa, import logging,
# from typing import Any, Dict, List, Optional, Tuple

def _fold_bpm(bpm: float, lo: float, hi: float) -> float:
    """Приводит темп к диапазону [lo, hi] умножением/делением на 2."""
    while bpm < lo:
        bpm *= 2
    while bpm > hi:
        bpm /= 2
    return bpm


def detect_bpm(
        audio_path: str,
        min_bpm: int = 60,
        max_bpm: int = 200,
        hop_length: int = 512,
        target_sr: int = 22050,
) -> Dict[str, Any]:
    """
    Определяет BPM через beat tracking librosa.

    Возвращает:
        bpm        - темп (в диапазоне min_bpm..max_bpm)
        confidence - эвристика 0-100 (насколько сильна периодичность на этом темпе)
        peaks      - времена долей (сек)
        offset     - сдвиг сетки: время первой доли внутри одного периода (сек)
        tempo_curve- локальные темпы по окнам из 8 долей
        message    - текст для интерфейса
    """
    try:
        # Для темпа хватает 22 кГц: быстрее в 2 раза и точность не страдает
        y, sr = librosa.load(audio_path, sr=target_sr, mono=True)

        if len(y) < sr * 1.5:
            return {"bpm": None, "confidence": 0, "peaks": [], "offset": 0.0,
                    "tempo_curve": [], "message": "Аудио слишком короткое (минимум 1.5 секунды)"}

        onset_env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop_length)
        if onset_env.max() <= 0:
            return {"bpm": None, "confidence": 0, "peaks": [], "offset": 0.0,
                    "tempo_curve": [], "message": "Не удалось найти ритмическую структуру"}

        # start_bpm=120 задаёт мягкое предпочтение «разумным» темпам и снижает путаницу x2 / x0.5
        tempo, beat_frames = librosa.beat.beat_track(
            onset_envelope=onset_env, sr=sr, hop_length=hop_length, start_bpm=120.0, tightness=100
        )
        tempo = float(np.atleast_1d(tempo)[0])
        beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop_length)

        bpm = _fold_bpm(tempo, min_bpm, max_bpm)

        # Уточняем темп по реальным интервалам между долями, если они согласуются с оценкой
        if len(beat_times) >= 5:
            # Среднее по всей длине (n-1 интервалов / полный отрезок): ошибка квантования
            # кадров (~23 мс) усредняется, в отличие от медианы отдельных интервалов.
            refined = 60.0 * (len(beat_times) - 1) / float(beat_times[-1] - beat_times[0])
            if abs(_fold_bpm(refined, min_bpm, max_bpm) - bpm) / bpm < 0.05:
                bpm = _fold_bpm(refined, min_bpm, max_bpm)

        if not (bpm > 0):
            return {"bpm": None, "confidence": 0, "peaks": [], "offset": 0.0,
                    "tempo_curve": [], "message": "Не удалось определить темп"}

        # Уверенность: нормированная автокорреляция огибающей на периоде доли
        ac = librosa.autocorrelate(onset_env)
        lag = int(round(sr * 60.0 / bpm / hop_length))
        if ac[0] > 0 and 2 < lag < len(ac) - 2:
            strength = float(ac[lag - 2: lag + 3].max() / ac[0])
            confidence = round(min(100.0, strength * 150.0), 1)  # эвристика, не вероятность
        else:
            confidence = 0.0

        interval = 60.0 / bpm
        offset = float(beat_times[0] % interval) if len(beat_times) else 0.0

        # Локальные темпы: окна по 8 интервалов
        tempo_curve: List[float] = []
        if len(beat_times) >= 9:
            diffs = np.diff(beat_times)
            for i in range(0, len(diffs) - 7, 8):
                tempo_curve.append(round(_fold_bpm(60.0 / float(np.median(diffs[i:i + 8])), min_bpm, max_bpm), 1))
        if not tempo_curve:
            tempo_curve = [round(bpm, 1)]

        bpm = round(float(bpm), 1)
        logger.info(f"BPM определён: {bpm} (уверенность {confidence}%), смещение сетки {offset:.3f}с")

        return {
            "bpm": bpm,
            "confidence": confidence,
            "peaks": [round(float(t), 3) for t in beat_times],
            "offset": round(offset, 3),
            "message": f"BPM: {bpm} (уверенность {confidence}%)",
            "tempo_curve": tempo_curve,
        }

    except Exception as e:
        logger.error(f"Ошибка определения BPM: {str(e)}", exc_info=True)
        return {"bpm": None, "confidence": 0, "peaks": [], "offset": 0.0,
                "tempo_curve": [], "message": "Ошибка определения BPM"}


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