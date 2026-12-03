from __future__ import annotations

from .models import TuningName

# MIDI numbers for guitar tuning, string numbers use common tab convention:
# 6 = lowest string, 1 = highest string.
TUNINGS: dict[str, dict[int, int]] = {
    "standard": {6: 40, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64},
    "drop_d": {6: 38, 5: 45, 4: 50, 3: 55, 2: 59, 1: 64},
    "half_step_down": {6: 39, 5: 44, 4: 49, 3: 54, 2: 58, 1: 63},
}

STRING_LABELS = {1: "e", 2: "B", 3: "G", 4: "D", 5: "A", 6: "E"}


def get_tuning(tuning_name: TuningName | str) -> dict[int, int]:
    return TUNINGS.get(str(tuning_name), TUNINGS["standard"])


def possible_positions(pitch: int, tuning_name: TuningName | str = "standard", max_fret: int = 24) -> list[tuple[int, int]]:
    """Return all playable (string, fret) pairs for a MIDI pitch."""

    positions: list[tuple[int, int]] = []
    for string, open_pitch in get_tuning(tuning_name).items():
        fret = pitch - open_pitch
        if 0 <= fret <= max_fret:
            positions.append((string, fret))
    return positions
