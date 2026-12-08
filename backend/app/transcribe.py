from __future__ import annotations

from typing import Any, cast
import logging

from .audio import save_upload, to_wav
from .bpm import detect_bpm
from .config import DEFAULT_RENDER_STEP_SECONDS, MIN_NOTE_DURATION_SECONDS, WORK_DIR
from .guitar import TUNINGS, playable_range
from .midi import midi_to_hz, midi_to_note_events, run_basic_pitch
from .mono import run_pyin, write_events_midi
from .models import BpmInfo, NoteEvent, PositionStyle, TabNote
from .preprocess import PreparedAudio, prepare_audio
from .positioning import choose_low_riff_positions, choose_positions
from .processing import (
    PROCESSORS, drop_ghost_harmonics, fit_to_range, merge_fragments, process_lead_mode, split_sustained_by_grid,
)
from .renderer import render_ascii_tab

logger = logging.getLogger(__name__)

ENGINES = ("basic_pitch", "pyin")  # basic_pitch: полифония (аккорды); pyin: одна нота за раз


def _detect_bpm_safe(wav) -> dict[str, Any]:
    try:
        data = detect_bpm(str(wav))
        logger.info("BPM: %s", data.get("bpm"))
        return BpmInfo(
            bpm=data.get("bpm"),
            confidence=data.get("confidence"),
            message=data.get("message", "BPM не определён"),
            peaks=data.get("peaks", []),
            tempo_curve=data.get("tempo_curve", []),
            detected_automatically=True,
            offset=data.get("offset") or 0.0,
        ).to_dict()
    except Exception:
        logger.exception("Ошибка определения BPM")
        return BpmInfo(confidence=0, message="Не удалось определить BPM").to_dict()


def transcribe_file(
    original_filename: str,
    data: bytes,
    tuning: str = "standard",
    max_fret: int = 24,
    style: str = "near",
    mode: str = "lead",
    onset_threshold: float = 0.5,
    frame_threshold: float = 0.3,
    quantize_to_bpm: bool = False,
    engine: str = "basic_pitch",
    min_note: float = 0.08,
    preprocess: bool = True,
    segmentation: str = "onset",
    split_to_grid: bool = False,
) -> dict[str, Any]:
    """Full pipeline: bytes -> wav -> MIDI -> cleaned notes -> guitar tab + BPM."""

    if tuning not in TUNINGS:
        raise ValueError(f"Unknown tuning: {tuning}. Available: {list(TUNINGS)}")
    if engine not in ENGINES:
        raise ValueError(f"Unknown engine: {engine}. Available: {list(ENGINES)}")

    uploaded = save_upload(original_filename, data)
    wav = to_wav(uploaded)

    bpm_result = _detect_bpm_safe(wav)

    # Диапазон берём из строя, а не из «магических» чисел
    lo, hi = playable_range(tuning, max_fret)
    # Подготовка аудио: подстройка строя записи, срез гула, нормализация громкости
    fmin_hz = midi_to_hz(lo - 1)
    prep = prepare_audio(wav, fmin_hz) if preprocess else PreparedAudio(wav)

    if engine == "pyin":
        raw_events = run_pyin(
            prep.path, fmin=fmin_hz, fmax=midi_to_hz(hi + 1), min_note=min_note, segmentation=segmentation
        )
        midi = None
    else:
        midi = run_basic_pitch(
            prep.path,
            onset_threshold=onset_threshold,
            frame_threshold=frame_threshold,
            fmin=fmin_hz,
            fmax=midi_to_hz(hi + 1),
        )
        raw_events = midi_to_note_events(midi)

    # Подстройка строя слегка меняет длительность: возвращаем времена на шкалу исходного файла
    if abs(prep.time_scale - 1.0) > 1e-4:
        raw_events = [
            NoteEvent(e.start * prep.time_scale, e.end * prep.time_scale, e.pitch, e.velocity)
            for e in raw_events
        ]
        midi = None
    if midi is None:
        midi = write_events_midi(raw_events, wav)

    # Фильтр по диапазону чуть шире гитарного, чтобы fit_to_range мог сдвинуть ноты на октаву
    pitch_range = (lo - 12, hi + 12)
    if mode == "low_riff_power_chords":
        pitch_range = (lo - 12, min(hi, lo + 32))

    # pYIN уже сглаживает и склеивает ноты сам; склейка фрагментов нужна только Basic Pitch
    if mode == "raw" or engine == "pyin":
        events = raw_events
    else:
        events = merge_fragments(raw_events)
    processor = PROCESSORS.get(mode, process_lead_mode)
    processed_events = processor(events, MIN_NOTE_DURATION_SECONDS, pitch_range=pitch_range)

    # у монофонического движка одновременных нот нет, обертонов-«призраков» тоже
    if mode in ("lead", "clean") and engine == "basic_pitch":
        processed_events = drop_ghost_harmonics(processed_events)
    # Повторные удары, слитые в длинные ноты: делим по сетке темпа (опция, только при уверенном BPM)
    grid_split = False
    if split_to_grid and bpm_result.get("bpm") and (bpm_result.get("confidence") or 0) >= 50:
        processed_events = split_sustained_by_grid(
            processed_events, bpm_result["bpm"], bpm_result.get("offset") or 0.0
        )
        grid_split = True
    if mode != "raw":
        processed_events = fit_to_range(processed_events, tuning, max_fret)

    if mode == "low_riff_power_chords":
        tab_notes: list[TabNote] = choose_low_riff_positions(processed_events, tuning_name=tuning, max_fret=max_fret)
        render_step = 0.125
    else:
        tab_notes = choose_positions(
            processed_events, tuning_name=tuning, max_fret=max_fret, style=cast(PositionStyle, style)
        )
        render_step = DEFAULT_RENDER_STEP_SECONDS

    grid_bpm = bpm_result.get("bpm") if quantize_to_bpm else None
    grid_offset = bpm_result.get("offset", 0.0) if quantize_to_bpm else 0.0

    return {
        "source_file": original_filename,
        "midi_id": midi.name,
        "tuning": tuning,
        "max_fret": max_fret,
        "style": style,
        "mode": mode,
        "engine": engine,
        "grid_split": grid_split,
        "preprocess": prep.to_dict(),
        "raw_note_count": len(raw_events),
        "processed_note_count": len(processed_events),
        "note_count": len(tab_notes),
        "notes": [note.to_dict() for note in tab_notes],
        "ascii_tab": render_ascii_tab(tab_notes, step=render_step, tuning=tuning, bpm=grid_bpm, offset=grid_offset),
        "bpm": bpm_result,
    }


def resolve_midi_download(midi_id: str):
    """Find a generated MIDI file by safe basename only."""
    safe_name = midi_id.split("/")[-1].split("\\")[-1]
    for path in WORK_DIR.glob(f"*/{safe_name}"):
        if path.is_file() and path.suffix.lower() in {".mid", ".midi"}:
            return path
    raise FileNotFoundError(safe_name)