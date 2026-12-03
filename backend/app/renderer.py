from __future__ import annotations

from .guitar import STRING_LABELS
from .models import TabNote


def render_ascii_tab(tab_notes: list[TabNote], step: float = 0.125) -> str:
    """Render TabNote objects as fixed-width ASCII tab.

    The renderer is separated from recognition/positioning so it can later be
    replaced by MusicXML, Guitar Pro, PDF, or an interactive editor without
    changing transcription code.
    """

    if not tab_notes:
        return ""

    max_time = max(n.end for n in tab_notes)
    columns = max(8, int(max_time / step) + 2)
    grid: dict[int, list[str]] = {s: ["--" for _ in range(columns)] for s in range(1, 7)}

    for note in tab_notes:
        col = min(columns - 1, max(0, int(round(note.start / step))))
        fret_text = str(note.fret).rjust(2, "-")[-2:]
        current = grid[note.string][col]
        # If two notes collide on the same string/time, keep the lower fret for
        # riff readability. Future versions can render ties or split columns.
        if current == "--" or int(current.replace("-", "") or "99") > note.fret:
            grid[note.string][col] = fret_text

    lines = []
    for string in range(1, 7):
        lines.append(f"{STRING_LABELS[string]}|" + "".join(grid[string]) + "|")
    return "\n".join(lines)
