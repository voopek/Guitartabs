"""
MIDI note cleaning pipelines for different guitar styles.
"""

from typing import List
import logging
from app.models import NoteEvent, TranscriptionMode

logger = logging.getLogger(__name__)


# ============ LEAD MODE ============

def process_lead_mode(
        events: List[NoteEvent],
        min_duration: float = 0.04
) -> List[NoteEvent]:
    """Standard cleaning for lead guitar / melodies."""
    if not events:
        return []

    # Фильтруем по длительности
    filtered = [e for e in events if e.duration >= min_duration]

    # Фильтруем слишком тихие ноты
    filtered = [e for e in filtered if e.velocity >= 30]

    # Удаляем очевидные артефакты (слишком высокие/низкие)
    filtered = [e for e in filtered if 30 <= e.pitch <= 96]

    return filtered


# ============ RAW MODE ============

def process_raw_mode(
        events: List[NoteEvent],
        min_duration: float = 0.02
) -> List[NoteEvent]:
    """Minimal processing for debugging."""
    if not events:
        return []

    # Только самые базовые фильтры
    filtered = [e for e in events if e.duration >= min_duration]
    return filtered


# ============ LOW RIFF / POWER CHORDS ============

def process_low_riff_power_chords(
        events: List[NoteEvent],
        min_duration: float = 0.04
) -> List[NoteEvent]:
    """Processing for distorted low riffs and power chords."""
    if not events:
        return []

    # Фильтруем по длительности
    filtered = [e for e in events if e.duration >= min_duration]

    # Фильтруем слишком тихие
    filtered = [e for e in filtered if e.velocity >= 40]

    # Ограничиваем диапазон для риффов (низкие ноты)
    filtered = [e for e in filtered if 28 <= e.pitch <= 72]

    # Группировка для power chords
    # (упрощённая версия)
    grouped = []
    i = 0
    while i < len(filtered):
        current = filtered[i]
        chord_notes = [current]

        # Ищем ноты, начавшиеся почти одновременно
        j = i + 1
        while j < len(filtered) and (filtered[j].start - current.start) < 0.05:
            chord_notes.append(filtered[j])
            j += 1

        if len(chord_notes) >= 3:
            # Оставляем только root, fifth, octave
            roots = sorted(chord_notes, key=lambda x: x.pitch)
            # Берём самую низкую, пятую и октаву
            if len(roots) >= 3:
                grouped.append(roots[0])
                # Ищем пятую (7 полутонов от root)
                fifth_pitch = roots[0].pitch + 7
                for note in roots:
                    if note.pitch == fifth_pitch:
                        grouped.append(note)
                        break
                # Ищем октаву (12 полутонов)
                octave_pitch = roots[0].pitch + 12
                for note in roots:
                    if note.pitch == octave_pitch:
                        grouped.append(note)
                        break
            else:
                grouped.extend(chord_notes)
        else:
            grouped.extend(chord_notes)

        i = j

    return grouped


# ============ CLEAN MODE (НОВЫЙ!) ============

def process_clean_mode(
        events: List[NoteEvent],
        min_duration: float = 0.04,
        min_velocity: int = 20
) -> List[NoteEvent]:
    """
    Clean mode for acoustic/classical guitar.
    Сохраняет все ноты, минимальная фильтрация.
    """
    if not events:
        return []

    logger.info(f"Clean mode: начальная обработка {len(events)} нот")

    # 1. Фильтруем по длительности
    filtered = [e for e in events if e.duration >= min_duration]
    logger.info(f"После фильтра по длительности: {len(filtered)} нот")

    # 2. Фильтруем по velocity (низкий порог!)
    filtered = [e for e in filtered if e.velocity >= min_velocity]
    logger.info(f"После фильтра по velocity: {len(filtered)} нот")

    # 3. Удаляем ноты вне гитарного диапазона
    filtered = [e for e in filtered if 28 <= e.pitch <= 96]
    logger.info(f"После фильтра по диапазону: {len(filtered)} нот")

    # 4. Нормализация velocity для тихих записей
    if filtered:
        velocities = [e.velocity for e in filtered]
        avg_vel = sum(velocities) / len(velocities)

        if avg_vel < 40:
            boost = 50 - avg_vel
            filtered = [
                NoteEvent(
                    start=e.start,
                    end=e.end,
                    pitch=e.pitch,
                    velocity=min(127, int(e.velocity + boost))
                )
                for e in filtered
            ]
            logger.info(f"Velocity поднят на {boost:.1f}")

    logger.info(f"Clean mode: итого {len(filtered)} нот")
    return filtered


# ============ ОБРАБОТЧИК РЕЖИМОВ ============

def process_events_for_mode(events, mode: str):
    """Factory function for mode processing."""
    if mode == "raw":
        return process_raw_mode(events)
    if mode == "low_riff_power_chords":
        return process_low_riff_power_chords(events)
    if mode == "clean":
        return process_clean_mode(events)
    return process_lead_mode(events)  # default