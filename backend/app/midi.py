from __future__ import annotations

import uuid
from functools import lru_cache
from pathlib import Path

import pretty_midi
from basic_pitch import ICASSP_2022_MODEL_PATH
from basic_pitch.inference import predict

from .config import WORK_DIR
from .models import NoteEvent


def midi_to_hz(midi_note: float) -> float:
    return 440.0 * 2 ** ((midi_note - 69) / 12)


@lru_cache(maxsize=1)
def _model():
    """Модель грузится один раз на процесс, а не на каждый запрос."""
    try:
        from basic_pitch.inference import Model
        return Model(ICASSP_2022_MODEL_PATH)
    except ImportError:  # старые версии basic-pitch
        return ICASSP_2022_MODEL_PATH


def run_basic_pitch(
    wav_path: Path,
    onset_threshold: float = 0.5,
    frame_threshold: float = 0.3,
    min_note_ms: float = 80.0,
    fmin: float | None = None,
    fmax: float | None = None,
) -> Path:
    """Запускает Basic Pitch и возвращает путь к MIDI с уникальным именем."""
    output_dir = WORK_DIR / wav_path.stem
    output_dir.mkdir(parents=True, exist_ok=True)

    _, midi_data, _ = predict(
        str(wav_path),
        _model(),
        onset_threshold=onset_threshold,
        frame_threshold=frame_threshold,
        minimum_note_length=min_note_ms,
        minimum_frequency=fmin,
        maximum_frequency=fmax,
        melodia_trick=True,
    )
    midi_path = output_dir / f"{wav_path.stem}_{uuid.uuid4().hex[:8]}.mid"
    midi_data.write(str(midi_path))
    return midi_path


def midi_to_note_events(midi_path: Path) -> list[NoteEvent]:
    """Convert MIDI instruments into normalized NoteEvent objects."""
    midi = pretty_midi.PrettyMIDI(str(midi_path))
    events: list[NoteEvent] = []
    for instrument in midi.instruments:
        if instrument.is_drum:
            continue
        for note in instrument.notes:
            if note.end <= note.start:
                continue
            events.append(NoteEvent(float(note.start), float(note.end), int(note.pitch), int(note.velocity)))
    return sorted(events, key=lambda n: (n.start, n.pitch))