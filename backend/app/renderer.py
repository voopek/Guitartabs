from __future__ import annotations

from .guitar import get_string_labels
from .models import TabNote

CELL = 3  # ширина одной колонки: "-5-", "-12"


def _cell(fret: int | None) -> str:
    if fret is None:
        return "-" * CELL
    return f"-{fret}".ljust(CELL, "-")


def render_ascii_tab(
    tab_notes: list[TabNote],
    step: float = 0.125,
    tuning: str = "standard",
    bpm: float | None = None,
    subdivision: int = 4,
    bar_beats: int = 4,
    offset: float = 0.0,
    columns_per_row: int | None = None,
) -> str:
    """Render TabNote objects as fixed-width ASCII tab.

    bpm            - если задан, сетка = 1/subdivision доли (по умолчанию 16-е),
                     а такты разделяются чертой.
    offset         - время (сек) первой доли, сдвигает сетку.
    columns_per_row- переносить длинный таб на несколько систем.
    """
    if not tab_notes:
        return ""

    use_grid = bool(bpm and bpm > 0)
    if use_grid:
        step = 60.0 / bpm / subdivision
    bar_cols = bar_beats * subdivision if use_grid else 0

    # Ноты раньше сетки (отрицательная колонка) сдвигают всё вправо на целое число тактов,
    # чтобы не обрезаться и не терять привязку к сетке.
    lowest = min(int(round((n.start - offset) / step)) for n in tab_notes)
    pad = 0
    if lowest < 0:
        pad = -lowest
        if bar_cols:
            pad = -(-pad // bar_cols) * bar_cols

    def col_of(t: float) -> int:
        return int(round((t - offset) / step)) + pad

    last_col = max(col_of(n.start) for n in tab_notes)
    columns = max(8, last_col + 2)
    if bar_cols:  # дополняем до целого такта
        columns = -(-columns // bar_cols) * bar_cols

    grid: dict[int, list[int | None]] = {s: [None] * columns for s in range(1, 7)}
    for note in tab_notes:
        col = min(columns - 1, col_of(note.start))
        current = grid[note.string][col]
        # две ноты на одной струне в одной колонке: оставляем нижний лад
        if current is None or note.fret < current:
            grid[note.string][col] = note.fret

    labels = get_string_labels(tuning)
    width = max(len(v) for v in labels.values())

    # Границы систем (строк табов): по тактам, если они есть
    row_len = columns_per_row or columns
    if bar_cols and columns_per_row:
        row_len = max(bar_cols, (columns_per_row // bar_cols) * bar_cols)

    blocks: list[str] = []
    for start in range(0, columns, row_len):
        end = min(columns, start + row_len)
        lines = []
        for string in range(1, 7):
            body = ""
            for c in range(start, end):
                if c == start or (bar_cols and c % bar_cols == 0):
                    body += "|"
                body += _cell(grid[string][c])
            lines.append(f"{labels[string].ljust(width)}{body}|")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)