from app.models import NoteEvent
from app.processing import process_low_riff_power_chords
from app.positioning import choose_low_riff_positions


def test_low_riff_mode_removes_upper_octave_harmonics():
    # Same onset: low E plus false upper harmonics. We expect the low note to stay
    # and the very high clutter to disappear.
    notes = [
        NoteEvent(0.0, 0.2, 40, 90),  # E2, real low string
        NoteEvent(0.0, 0.2, 52, 55),  # octave, acceptable but weaker
        NoteEvent(0.0, 0.2, 76, 40),  # high harmonic/clutter
        NoteEvent(0.0, 0.2, 88, 35),  # outside low riff range
    ]

    processed = process_low_riff_power_chords(notes, min_duration=0.04)
    pitches = [n.pitch for n in processed]

    assert 40 in pitches
    assert 88 not in pitches
    assert max(pitches) <= 76


def test_low_riff_positioning_prefers_low_strings():
    notes = [NoteEvent(0.0, 0.2, 40, 100), NoteEvent(0.25, 0.4, 47, 100)]
    tab_notes = choose_low_riff_positions(notes, tuning_name="standard", max_fret=24)

    assert tab_notes[0].string == 6
    assert all(n.string in {6, 5, 4, 3} for n in tab_notes)
