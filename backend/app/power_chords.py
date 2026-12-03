from __future__ import annotations

from .models import NoteEvent


def group_by_onset(notes: list[NoteEvent], window: float = 0.045) -> list[list[NoteEvent]]:
    """Group notes that start almost together.

    Basic Pitch may place notes from one guitar attack a few milliseconds apart.
    Treating them as a group lets us detect power chords and remove harmonics.
    """

    groups: list[list[NoteEvent]] = []
    for note in sorted(notes, key=lambda n: (n.start, n.pitch)):
        if not groups or abs(note.start - groups[-1][0].start) > window:
            groups.append([note])
        else:
            groups[-1].append(note)
    return groups


def normalize_group_timing(group: list[NoteEvent]) -> list[NoteEvent]:
    """Align chord tones to one onset for cleaner ASCII tab columns."""

    if not group:
        return group
    onset = min(n.start for n in group)
    return [NoteEvent(onset, n.end, n.pitch, n.velocity) for n in group]


def compress_to_power_chord(group: list[NoteEvent]) -> list[NoteEvent]:
    """Keep the musically useful tones from a power-chord-like group.

    For distorted guitar, octave/harmonic notes are often detected above the real
    notes. A readable tab usually needs root, fifth, and optional octave only.
    """

    if len(group) <= 1:
        return group

    group = sorted(group, key=lambda n: (n.pitch, -n.velocity))
    root = group[0]
    allowed_intervals = {0, 7, 12, 19}
    selected: list[NoteEvent] = []
    seen_intervals: set[int] = set()

    for note in group:
        interval = note.pitch - root.pitch
        # Also accept equivalent intervals caused by octave doubling.
        canonical = interval % 12
        if interval in allowed_intervals or canonical in {0, 7}:
            if interval not in seen_intervals and len(selected) < 3:
                selected.append(note)
                seen_intervals.add(interval)

    return selected or [root]
