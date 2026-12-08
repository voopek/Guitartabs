"""
MIDI note cleaning pipelines for different guitar styles.
"""
from __future__ import annotations

import logging
from typing import Callable

from .guitar import possible_positions
from .models import NoteEvent

logger = logging.getLogger(__name__)

PitchRange = tuple[int, int]


# ============ ОБЩИЕ ШАГИ ============

def merge_fragments(events: list[NoteEvent], max_gap: float = 0.05) -> list[NoteEvent]:
    """Склеивает фрагменты одной ноты, которые Basic Pitch разорвал крошечным зазором."""
    out: list[NoteEvent] = []
    last: dict[int, int] = {}
    for e in sorted(events, key=lambda n: (n.start, n.pitch)):
        i = last.get(e.pitch)
        # выросшая velocity = новая атака (повтор ноты), а не продолжение
        if i is not None and e.start - out[i].end <= max_gap and e.velocity <= out[i].velocity:
            p = out[i]
            out[i] = NoteEvent(p.start, max(p.end, e.end), p.pitch, p.velocity)
        else:
            last[e.pitch] = len(out)
            out.append(e)
    return sorted(out, key=lambda n: (n.start, n.pitch))


GHOST_INTERVALS = (12, 19, 24)  # октава, октава+квинта, две октавы: типичные обертоны


def _is_ghost(e: NoteEvent, o: NoteEvent, ratio: float, window: float) -> bool:
    """e - тихий обертон ноты o: стоит на +12/+19/+24 над ней, заметно тише и o ещё звучит."""
    return (
        (e.pitch - o.pitch) in GHOST_INTERVALS
        and o.start <= e.start + window      # o началась раньше или одновременно с e
        and o.end > e.start                  # и в момент начала e ещё звучит
        and e.velocity < o.velocity * ratio
    )


def drop_ghost_harmonics(
    events: list[NoteEvent], window: float = 0.04, ratio: float = 0.6, max_sustain: float = 8.0
) -> list[NoteEvent]:
    """Убирает ложные ноты-обертоны.

    Обертон часто появляется не в момент атаки основной ноты, а позже, пока она тянется,
    поэтому сравниваем с любой ещё звучащей нотой, а не только с одновременной.
    """
    evs = sorted(events, key=lambda n: (n.start, n.pitch))
    keep: list[NoteEvent] = []
    for i, e in enumerate(evs):
        ghost = False
        j = i - 1
        while j >= 0 and e.start - evs[j].start <= max_sustain and not ghost:
            ghost = _is_ghost(e, evs[j], ratio, window)
            j -= 1
        j = i + 1
        while j < len(evs) and evs[j].start - e.start <= window and not ghost:
            ghost = _is_ghost(e, evs[j], ratio, window)
            j += 1
        if not ghost:
            keep.append(e)
    return keep


def fit_to_range(events: list[NoteEvent], tuning: str, max_fret: int) -> list[NoteEvent]:
    """Сдвигает неиграбельные ноты на октаву; если не помогло, отбрасывает."""
    out: list[NoteEvent] = []
    for e in events:
        for shift in (0, 12, -12):
            if possible_positions(e.pitch + shift, tuning_name=tuning, max_fret=max_fret):
                out.append(e if shift == 0 else NoteEvent(e.start, e.end, e.pitch + shift, e.velocity))
                break
    return out


# ============ LEAD ============

def process_lead_mode(
    events: list[NoteEvent], min_duration: float = 0.04, pitch_range: PitchRange | None = None
) -> list[NoteEvent]:
    lo, hi = pitch_range or (30, 96)
    return [e for e in events if e.duration >= min_duration and e.velocity >= 30 and lo <= e.pitch <= hi]


# ============ RAW ============

def process_raw_mode(
    events: list[NoteEvent], min_duration: float = 0.02, pitch_range: PitchRange | None = None
) -> list[NoteEvent]:
    return [e for e in events if e.duration >= min_duration]


# ============ LOW RIFF / POWER CHORDS ============

def _reduce_power_chord(cluster: list[NoteEvent]) -> list[NoteEvent]:
    if len(cluster) < 3:
        return cluster
    by_pitch = {n.pitch: n for n in cluster}
    pitches = sorted(by_pitch)
    root = next((p for p in pitches if p + 7 in by_pitch), pitches[0])  # корень с квинтой
    chosen = [by_pitch[root]]
    for offset in (7, 12):
        if root + offset in by_pitch:
            chosen.append(by_pitch[root + offset])
    return chosen


POWER_INTERVALS = (0, 7, 12)  # корень, квинта, октава


def _power_chord_roots(pitches: set[int]) -> dict[int, float]:
    """Корни пауэр-аккордов, которым могут принадлежать эти ноты, и «цена» гипотезы.

    Самая низкая нота чаще всего корень (цена 0), реже она квинта (0.6) или октава (1.2).
    """
    lowest = min(pitches)
    options: dict[int, float] = {}
    for shift, cost in ((0, 0.0), (7, 0.6), (12, 1.2)):
        root = lowest - shift
        if pitches <= {root + i for i in POWER_INTERVALS}:
            options[root] = cost
    return options


def complete_power_chords(
    events: list[NoteEvent], cluster_window: float = 0.05, max_gap: float = 0.6, switch_cost: float = 1.5
) -> list[NoteEvent]:
    """Достраивает неполные пауэр-аккорды по соседним ударам.

    Basic Pitch на искажённых риффах часто отдаёт по 1-2 ноты из трёх (корень, квинта, октава).
    Подряд идущие удары обычно играют один и тот же аккорд, поэтому выбираем для каждого удара
    аккорд, который согласуется с соседями (Витерби: смена аккорда стоит дорого), и дописываем
    недостающие ноты. Удары, которые не похожи на пауэр-аккорд, остаются как есть.
    """
    ordered = sorted(events, key=lambda n: (n.start, n.pitch))
    clusters: list[list[NoteEvent]] = []
    for e in ordered:
        if clusters and e.start - clusters[-1][0].start < cluster_window:
            clusters[-1].append(e)
        else:
            clusters.append([e])
    if len(clusters) < 2:
        return ordered

    pitch_sets = [{n.pitch for n in c} for c in clusters]
    options = [_power_chord_roots(S) or {min(S): 3.0} for S in pitch_sets]

    cost = [dict(options[0])]
    back: list[dict[int, int]] = []
    for i in range(1, len(clusters)):
        gap = clusters[i][0].start - clusters[i - 1][0].start
        row: dict[int, float] = {}
        ptr: dict[int, int] = {}
        for root, own in options[i].items():
            best_prev, best_cost = None, None
            for prev_root, prev_cost in cost[-1].items():
                switch = 0.0 if prev_root == root else (switch_cost if gap <= max_gap else 0.0)
                total = prev_cost + switch
                if best_cost is None or total < best_cost:
                    best_prev, best_cost = prev_root, total
            row[root] = best_cost + own
            ptr[root] = best_prev
        cost.append(row)
        back.append(ptr)

    root = min(cost[-1], key=cost[-1].get)
    roots = [root]
    for ptr in reversed(back):
        root = ptr[root]
        roots.append(root)
    roots.reverse()

    out: list[NoteEvent] = list(ordered)
    for cluster, S, root in zip(clusters, pitch_sets, roots):
        chord = {root + i for i in POWER_INTERVALS}
        if not S <= chord:
            continue  # не пауэр-аккорд: ничего не добавляем
        start = cluster[0].start
        end = sorted(n.end for n in cluster)[len(cluster) // 2]
        velocity = max(1, int(max(n.velocity for n in cluster) * 0.8))
        out.extend(NoteEvent(start, end, p, velocity) for p in sorted(chord - S))
    return sorted(out, key=lambda n: (n.start, n.pitch))


def process_low_riff_power_chords(
    events: list[NoteEvent], min_duration: float = 0.04, pitch_range: PitchRange | None = None,
    complete: bool = True,
) -> list[NoteEvent]:
    lo, hi = pitch_range or (28, 72)
    filtered = sorted(
        (e for e in events if e.duration >= min_duration and e.velocity >= 40 and lo <= e.pitch <= hi),
        key=lambda n: (n.start, n.pitch),
    )
    out: list[NoteEvent] = []
    i = 0
    while i < len(filtered):
        j = i + 1
        while j < len(filtered) and filtered[j].start - filtered[i].start < 0.05:
            j += 1
        out.extend(_reduce_power_chord(filtered[i:j]))
        i = j
    return complete_power_chords(out) if complete else out


# ============ CLEAN ============

def process_clean_mode(
    events: list[NoteEvent], min_duration: float = 0.04, pitch_range: PitchRange | None = None,
    min_velocity: int = 20,
) -> list[NoteEvent]:
    """Акустика/классика: минимальная фильтрация."""
    lo, hi = pitch_range or (28, 96)
    filtered = [e for e in events if e.duration >= min_duration and lo <= e.pitch <= hi]
    if not filtered:
        return []

    # Сначала поднимаем тихие записи, и только потом применяем порог
    avg_vel = sum(e.velocity for e in filtered) / len(filtered)
    if avg_vel < 40:
        boost = 50 - avg_vel
        filtered = [NoteEvent(e.start, e.end, e.pitch, min(127, int(e.velocity + boost))) for e in filtered]
        logger.info("Clean mode: velocity поднят на %.1f", boost)

    filtered = [e for e in filtered if e.velocity >= min_velocity]
    logger.info("Clean mode: итого %d нот", len(filtered))
    return filtered


# ============ ПОВТОРНЫЕ УДАРЫ ПО СЕТКЕ ТЕМПА ============

def split_sustained_by_grid(
    events: list[NoteEvent], bpm: float, offset: float = 0.0, subdivision: int = 2, min_len: float = 1.6
) -> list[NoteEvent]:
    """Делит длинные ноты на повторные удары по сетке темпа.

    Палм-мьют и искажение на повторяющихся аккордах: Basic Pitch слышит несколько ударов подряд
    как одну длинную ноту. Если риф идёт ровными долями (subdivision=2 - восьмые), то ноту длиной
    от min_len долей делим на удары по линиям сетки. Включать стоит только для ровных риффов:
    настоящие тянущиеся ноты тоже будут разрезаны.
    """
    if not bpm or bpm <= 0:
        return list(events)
    step = 60.0 / bpm / subdivision
    out: list[NoteEvent] = []
    for e in events:
        if e.end - e.start < min_len * step:
            out.append(e)
            continue
        first = int((e.start - offset) / step) + 1
        last = int((e.end - offset) / step)
        cuts = [
            offset + k * step for k in range(first, last + 1)
            if e.start + 0.5 * step < offset + k * step < e.end - 0.5 * step
        ]
        edges = [e.start, *cuts, e.end]
        out.extend(NoteEvent(a, b, e.pitch, e.velocity) for a, b in zip(edges[:-1], edges[1:]))
    return sorted(out, key=lambda n: (n.start, n.pitch))


# ============ ДИСПЕТЧЕР ============

Processor = Callable[..., list[NoteEvent]]

PROCESSORS: dict[str, Processor] = {
    "raw": process_raw_mode,
    "low_riff_power_chords": process_low_riff_power_chords,
    "clean": process_clean_mode,
    "lead": process_lead_mode,
}


def process_events_for_mode(events, mode: str, min_duration: float = 0.04, pitch_range: PitchRange | None = None):
    return PROCESSORS.get(mode, process_lead_mode)(events, min_duration, pitch_range=pitch_range)