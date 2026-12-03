from __future__ import annotations

from pathlib import Path

import pretty_midi
from basic_pitch import ICASSP_2022_MODEL_PATH
from basic_pitch.inference import predict_and_save

from .config import WORK_DIR
from .models import NoteEvent


def run_basic_pitch(wav_path: Path) -> Path:
    """Run Spotify Basic Pitch and return the generated MIDI path."""

    output_dir = WORK_DIR / wav_path.stem
    output_dir.mkdir(parents=True, exist_ok=True)

    # basic-pitch 0.4.x requires model path as the last positional argument.
    predict_and_save(
        [str(wav_path)],
        str(output_dir),
        True,   # save_midi
        False,  # sonify_midi
        False,  # save_model_outputs
        False,  # save_notes
        ICASSP_2022_MODEL_PATH,
    )

    midi_files = sorted(output_dir.glob("*.mid")) + sorted(output_dir.glob("*.midi"))
    if not midi_files:
        raise RuntimeError("Basic Pitch did not produce a MIDI file")
    return midi_files[0]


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
