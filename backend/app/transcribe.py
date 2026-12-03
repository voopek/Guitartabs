from __future__ import annotations

from typing import Any, cast
import logging

from .audio import save_upload, to_wav
from .config import DEFAULT_RENDER_STEP_SECONDS, MIN_NOTE_DURATION_SECONDS, WORK_DIR
from .midi import midi_to_note_events, run_basic_pitch
from .models import PositionStyle, TabNote, TranscriptionMode
from .positioning import choose_low_riff_positions, choose_positions
from .processing import (  # <-- ТУТ ВСЁ, ЧТО НУЖНО
    process_lead_mode,
    process_low_riff_power_chords,
    process_raw_mode,
    process_clean_mode,  # <-- clean режим здесь
    process_events_for_mode
)
from .renderer import render_ascii_tab
from .bpm import detect_bpm

logger = logging.getLogger(__name__)


def transcribe_file(
        original_filename: str,
        data: bytes,
        tuning: str = "standard",
        max_fret: int = 24,
        style: str = "near",
        mode: str = "lead",
        stem_type: str = "guitar"
) -> dict[str, Any]:
    """Full pipeline: upload bytes -> wav -> MIDI -> cleaned notes -> guitar tab + BPM."""

    uploaded = save_upload(original_filename, data)
    wav = to_wav(uploaded)

    # BPM detection
    bpm_result = None
    try:
        logger.info("Определение BPM...")
        bpm_data = detect_bpm(str(wav))
        logger.info(f"BPM результат: {bpm_data.get('bpm')} BPM")

        bpm_result = {
            "bpm": bpm_data.get("bpm"),
            "confidence": bpm_data.get("confidence"),
            "message": bpm_data.get("message", "BPM не определён"),
            "peaks": bpm_data.get("peaks", []),
            "tempo_curve": bpm_data.get("tempo_curve", []),
            "detected_automatically": True,
            "beat_interval": 60.0 / bpm_data.get("bpm") if bpm_data.get("bpm") else None
        }
    except Exception as e:
        logger.error(f"Ошибка определения BPM: {e}", exc_info=True)
        bpm_result = {
            "bpm": None,
            "confidence": 0,
            "message": f"Ошибка: {str(e)}",
            "peaks": [],
            "tempo_curve": [],
            "detected_automatically": False,
            "beat_interval": None
        }

    midi = run_basic_pitch(wav)
    raw_events = midi_to_note_events(midi)

    # Обработка в зависимости от режима
    if mode == "raw":
        processed_events = process_raw_mode(raw_events, MIN_NOTE_DURATION_SECONDS)
    elif mode == "low_riff_power_chords":
        processed_events = process_low_riff_power_chords(raw_events, MIN_NOTE_DURATION_SECONDS)
    elif mode == "clean":
        processed_events = process_clean_mode(raw_events, MIN_NOTE_DURATION_SECONDS)
    else:  # lead (default)
        processed_events = process_lead_mode(raw_events, MIN_NOTE_DURATION_SECONDS)

    if mode == "low_riff_power_chords":
        tab_notes: list[TabNote] = choose_low_riff_positions(processed_events, tuning_name=tuning, max_fret=max_fret)
        render_step = 0.125
    else:
        tab_notes = choose_positions(processed_events, tuning_name=tuning, max_fret=max_fret,
                                     style=cast(PositionStyle, style))
        render_step = DEFAULT_RENDER_STEP_SECONDS

    midi_id = midi.name

    return {
        "source_file": original_filename,
        "midi_id": midi_id,
        "tuning": tuning,
        "max_fret": max_fret,
        "style": style,
        "mode": mode,
        "raw_note_count": len(raw_events),
        "processed_note_count": len(processed_events),
        "note_count": len(tab_notes),
        "notes": [note.to_dict() for note in tab_notes],
        "ascii_tab": render_ascii_tab(tab_notes, step=render_step),
        "bpm": bpm_result,
    }


def resolve_midi_download(midi_id: str):
    """Find a generated MIDI file by safe basename only."""
    safe_name = midi_id.split("/")[-1].split("\\")[-1]
    for path in WORK_DIR.glob(f"*/{safe_name}"):
        if path.is_file() and path.suffix.lower() in {".mid", ".midi"}:
            return path
    raise FileNotFoundError(safe_name)