from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from .guitar import possible_positions
from .models import NoteEvent, PositionStyle, TabNote


def position_cost(candidate: tuple[int, int], previous: tuple[int, int] | None, style: PositionStyle = "near") -> float:
    """Score a possible string/fret position for general lead-style playing."""

    string, fret = candidate

    if style == "low_frets":
        cost = fret * 0.75
    elif style == "high_frets":
        cost = max(0, 12 - fret) * 0.7
    else:
        cost = abs(fret - 5) * 0.25

    # For lead lines, slightly prefer thinner strings unless movement says otherwise.
    cost += string * 0.05

    if previous:
        prev_string, prev_fret = previous
        cost += abs(fret - prev_fret) * 1.4
        cost += abs(string - prev_string) * 0.9

    return cost


def choose_positions(
    notes: Iterable[NoteEvent],
    tuning_name: str = "standard",
    max_fret: int = 24,
    style: PositionStyle = "near",
) -> list[TabNote]:
    """Assign each note to a playable guitar position.

    This function is intentionally generic. Riff/power-chord intelligence lives
    in processing.py and power_chords.py so this file remains reusable for lead
    phrases and future renderers.
    """

    tab_notes: list[TabNote] = []
    previous: tuple[int, int] | None = None

    for note in sorted(notes, key=lambda n: (n.start, n.pitch)):
        positions = possible_positions(note.pitch, tuning_name=tuning_name, max_fret=max_fret)
        if not positions:
            continue

        chosen = min(positions, key=lambda p: position_cost(p, previous, style=style))
        previous = chosen
        string, fret = chosen
        tab_notes.append(
            TabNote(
                start=round(note.start, 3),
                end=round(note.end, 3),
                pitch=note.pitch,
                string=string,
                fret=fret,
                velocity=note.velocity,
            )
        )

    return tab_notes


def choose_low_riff_positions(notes: Iterable[NoteEvent], tuning_name: str = "standard", max_fret: int = 24) -> list[TabNote]:
    """Position notes for palm-muted riffs and power chords.

    Heuristics:
    - Prefer strings 6/5/4/3.
    - Prefer frets 0..12.
    - Penalize jumps heavily because metal/punk/rock riffs often stay in one box.
    """

    tab_notes: list[TabNote] = []
    previous: tuple[int, int] | None = None

    for note in sorted(notes, key=lambda n: (n.start, n.pitch)):
        positions = possible_positions(note.pitch, tuning_name=tuning_name, max_fret=max_fret)
        if not positions:
            continue

        def cost(pos: tuple[int, int]) -> float:
            string, fret = pos
            score = 0.0
            score += abs(fret - 3) * 0.45
            if fret > 12:
                score += (fret - 12) * 3.0
            if string in {6, 5}:
                score -= 2.0
            elif string == 4:
                score -= 0.8
            elif string <= 2:
                score += 4.0
            if previous:
                prev_string, prev_fret = previous
                score += abs(fret - prev_fret) * 1.7
                score += abs(string - prev_string) * 0.8
            return score

        chosen = min(positions, key=cost)
        previous = chosen
        string, fret = chosen
        tab_notes.append(TabNote(round(note.start, 3), round(note.end, 3), note.pitch, string, fret, note.velocity))

    return tab_notes
