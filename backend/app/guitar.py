from __future__ import annotations

from .models import TuningName

# Номера струн: 6 = самая низкая, 1 = самая высокая (стандартная табулатурная нотация).
FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]

# MIDI-высоты открытых струн, от 6-й к 1-й.
_RAW: dict[str, list[int]] = {
    "standard":       [40, 45, 50, 55, 59, 64],
    "drop_d":         [38, 45, 50, 55, 59, 64],
    "half_step_down": [39, 44, 49, 54, 58, 63],
    "full_step_down": [38, 43, 48, 53, 57, 62],
    "drop_c":         [36, 43, 48, 53, 57, 62],
}

TUNINGS: dict[str, dict[int, int]] = {
    name: dict(zip(range(6, 0, -1), pitches)) for name, pitches in _RAW.items()
}

# Оставлено для обратной совместимости (renderer.py). Верно только для standard.
STRING_LABELS = {1: "e", 2: "B", 3: "G", 4: "D", 5: "A", 6: "E"}


def get_tuning(tuning_name: TuningName | str, capo: int = 0) -> dict[int, int]:
    key = str(tuning_name)
    if key not in TUNINGS:
        raise ValueError(f"Unknown tuning: {key}. Available: {list(TUNINGS)}")
    return {string: pitch + capo for string, pitch in TUNINGS[key].items()}


def get_string_labels(tuning_name: TuningName | str) -> dict[int, str]:
    """Подписи струн для конкретного строя, например {6: 'D', 5: 'A', ..., 1: 'e'}."""
    labels: dict[int, str] = {}
    for string, pitch in get_tuning(tuning_name).items():
        name = FLAT_NAMES[pitch % 12]
        labels[string] = name.lower() if string == 1 else name
    return labels


def playable_range(tuning_name: TuningName | str, max_fret: int) -> tuple[int, int]:
    """(самая низкая, самая высокая) MIDI-нота, которую можно сыграть в этом строе."""
    tuning = get_tuning(tuning_name)
    return min(tuning.values()), max(tuning.values()) + max_fret


def possible_positions(
    pitch: int, tuning_name: TuningName | str = "standard", max_fret: int = 24
) -> list[tuple[int, int]]:
    """Return all playable (string, fret) pairs for a MIDI pitch."""
    positions: list[tuple[int, int]] = []
    for string, open_pitch in get_tuning(tuning_name).items():
        fret = pitch - open_pitch
        if 0 <= fret <= max_fret:
            positions.append((string, fret))
    return positions