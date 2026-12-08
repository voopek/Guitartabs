from __future__ import annotations

from itertools import product
from typing import Callable, Iterable

from .guitar import possible_positions
from .models import NoteEvent, PositionStyle, TabNote

Position = tuple[int, int]            # (string, fret)
Combo = tuple[Position, ...]          # позиции для группы одновременных нот
CostFn = Callable[[Position], float]

MAX_STRINGS = 6
CHORD_SPAN = 4        # максимальное растяжение руки в ладах
KEEP_CANDIDATES = 24  # сколько лучших раскладок на группу держим для Витерби
ONE_STRING_WEIGHT = 2.2  # цена смены струны в стиле one_string (обычно 0.6)


# ---------------- стоимость одной позиции ----------------

def position_cost(candidate: Position, previous: Position | None, style: PositionStyle = "near") -> float:
    """Совместимо со старой версией: стоимость позиции (+ переход от previous)."""
    string, fret = candidate

    if style == "low_frets":
        cost = fret * 0.75
    elif style == "high_frets":
        cost = max(0, 12 - fret) * 0.7
    else:
        cost = abs(fret - 5) * 0.25

    cost += string * 0.05

    if previous:
        prev_string, prev_fret = previous
        cost += abs(fret - prev_fret) * 1.4
        cost += abs(string - prev_string) * 0.9
    return cost


def riff_position_cost(pos: Position) -> float:
    """Статическая стоимость для палм-мьют риффов и пауэр-аккордов."""
    string, fret = pos
    score = abs(fret - 3) * 0.45
    if fret > 12:
        score += (fret - 12) * 3.0
    if string in (6, 5):
        score -= 2.0
    elif string == 4:
        score -= 0.8
    elif string <= 2:
        score += 4.0
    return score


# ---------------- группы одновременных нот ----------------

def group_by_onset(notes: list[NoteEvent], tol: float = 0.04) -> list[list[NoteEvent]]:
    groups: list[list[NoteEvent]] = []
    cur: list[NoteEvent] = []
    for n in notes:
        if cur and n.start - cur[0].start > tol:
            groups.append(cur)
            cur = []
        cur.append(n)
    if cur:
        groups.append(cur)
    return groups


def chord_candidates(
    group: list[NoteEvent], tuning_name: str, max_fret: int, cost_fn: CostFn,
    max_span: int = CHORD_SPAN, keep: int = KEEP_CANDIDATES,
) -> list[Combo]:
    options = [possible_positions(n.pitch, tuning_name, max_fret) for n in group]
    if any(not o for o in options):
        return []
    for span in (max_span, 99):  # сначала строгое растяжение, потом без ограничения
        out: list[Combo] = []
        for combo in product(*options):
            if len({s for s, _ in combo}) < len(combo):
                continue  # две ноты на одной струне
            fretted = [f for _, f in combo if f > 0]
            if fretted and max(fretted) - min(fretted) > span:
                continue
            out.append(combo)
        if out:
            out.sort(key=lambda c: sum(cost_fn(p) for p in c))
            return out[:keep]
    return []


def solve_group(
    group: list[NoteEvent], tuning_name: str, max_fret: int, cost_fn: CostFn
) -> tuple[list[NoteEvent], list[Combo]]:
    """Находит раскладку; если её нет, выбрасывает самые тихие ноты по одной."""
    g = sorted(
        (n for n in group if possible_positions(n.pitch, tuning_name, max_fret)),
        key=lambda n: n.pitch,
    )
    while len(g) > MAX_STRINGS:
        quietest = min(g, key=lambda n: n.velocity)
        g.remove(quietest)
    while g:
        cands = chord_candidates(g, tuning_name, max_fret, cost_fn)
        if cands:
            return g, cands
        quietest = min(g, key=lambda n: n.velocity)
        g.remove(quietest)
    return [], []


# ---------------- переходы между группами ----------------

def hand_pos(combo: Combo) -> float | None:
    fretted = [f for _, f in combo if f > 0]
    return sum(fretted) / len(fretted) if fretted else None  # пустые струны руку не двигают


def mean_string(combo: Combo) -> float:
    return sum(s for s, _ in combo) / len(combo)


def transition_cost(prev: Combo, cur: Combo, gap: float, jump_weight: float, string_weight: float = 0.6) -> float:
    w = 1.0 if gap < 0.25 else 0.4  # после паузы рука двигается свободнее
    cost = abs(mean_string(prev) - mean_string(cur)) * string_weight * w
    a, b = hand_pos(prev), hand_pos(cur)
    if a is not None and b is not None:
        cost += abs(a - b) * jump_weight * w
    return cost


def _solve(
    notes: Iterable[NoteEvent], tuning_name: str, max_fret: int,
    cost_fn: CostFn, jump_weight: float, string_weight: float = 0.6,
) -> list[TabNote]:
    ordered = sorted(notes, key=lambda n: (n.start, n.pitch))
    groups: list[list[NoteEvent]] = []
    layers: list[list[Combo]] = []
    for raw in group_by_onset(ordered):
        g, cands = solve_group(raw, tuning_name, max_fret, cost_fn)
        if cands:
            groups.append(g)
            layers.append(cands)
    if not layers:
        return []

    static = [[sum(cost_fn(p) for p in c) for c in layer] for layer in layers]
    cost = [static[0][:]]
    back: list[list[int]] = []
    for t in range(1, len(layers)):
        gap = min(n.start for n in groups[t]) - max(n.end for n in groups[t - 1])
        row, ptr = [], []
        for ci, c in enumerate(layers[t]):
            opts = [
                cost[-1][k] + transition_cost(p, c, gap, jump_weight, string_weight)
                for k, p in enumerate(layers[t - 1])
            ]
            k = min(range(len(opts)), key=opts.__getitem__)
            row.append(opts[k] + static[t][ci])
            ptr.append(k)
        cost.append(row)
        back.append(ptr)

    k = min(range(len(cost[-1])), key=cost[-1].__getitem__)
    path = [k]
    for ptr in reversed(back):
        k = ptr[k]
        path.append(k)
    path.reverse()

    result: list[TabNote] = []
    for g, layer, k in zip(groups, layers, path):
        for n, (s, f) in zip(g, layer[k]):
            result.append(TabNote(round(n.start, 3), round(n.end, 3), n.pitch, s, f, n.velocity))
    return result


# ---------------- публичное API ----------------

def choose_positions(
    notes: Iterable[NoteEvent], tuning_name: str = "standard",
    max_fret: int = 24, style: PositionStyle = "near",
) -> list[TabNote]:
    # one_string: тот же вкус, что и «near», но смена струны стоит дорого: рифф остаётся на одной струне
    string_weight = ONE_STRING_WEIGHT if style == "one_string" else 0.6
    return _solve(notes, tuning_name, max_fret,
                  cost_fn=lambda p: position_cost(p, None, style), jump_weight=1.4, string_weight=string_weight)


def choose_low_riff_positions(
    notes: Iterable[NoteEvent], tuning_name: str = "standard", max_fret: int = 24
) -> list[TabNote]:
    return _solve(notes, tuning_name, max_fret, cost_fn=riff_position_cost, jump_weight=1.7)