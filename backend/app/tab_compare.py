"""
Сравнение табов: что выдал алгоритм и что должно быть.

Запуск из папки backend:
    python -m app.tab_compare tab_алгоритма.txt tab_эталон.txt --tuning standard

Читает ASCII-табы (6 строк на систему, с тактовыми чертами или без), превращает их в
последовательности событий (нота или аккорд) и выравнивает последовательности, чтобы
показать, какие ноты пропущены, какие лишние и какие распознаны с неверной высотой.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

from .guitar import get_tuning

LINE = re.compile(r"^\s*([A-Ga-g][b#]?)\|(.*)$")
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(pitch: int) -> str:
    return f"{NAMES[pitch % 12]}{pitch // 12 - 1}"


LETTERS = {1: "e", 2: "B", 3: "G", 4: "D", 5: "A", 6: "E"}  # подписи для вывода


def pos_name(position: tuple[int, int]) -> str:
    return f"{LETTERS[position[0]]}{position[1]}"


def parse_tab(text: str, tuning: str) -> list[tuple[int, frozenset[int], frozenset[tuple[int, int]]]]:
    """Возвращает события (колонка, высоты, позиции (струна, лад)), упорядоченные по времени."""
    rows = [m.group(2) for line in text.splitlines() if (m := LINE.match(line))]
    if not rows or len(rows) % 6:
        raise ValueError(f"Ожидалось число строк таба, кратное 6, найдено {len(rows)}")

    open_pitches = get_tuning(tuning)
    strings = {s: "" for s in range(1, 7)}
    for i, row in enumerate(rows):
        strings[i % 6 + 1] += row.replace("|", "")  # такты убираем одинаково для всех струн

    events: dict[int, tuple[set[int], set[tuple[int, int]]]] = {}
    for s, content in strings.items():
        for m in re.finditer(r"\d+", content):
            fret = int(m.group())
            pitches, positions = events.setdefault(m.start(), (set(), set()))
            pitches.add(open_pitches[s] + fret)
            positions.add((s, fret))
    return [(col, frozenset(p), frozenset(q)) for col, (p, q) in sorted(events.items())]


def align(a: list[frozenset[int]], b: list[frozenset[int]]):
    """Выравнивание последовательностей событий (расстояние редактирования по Жаккару)."""
    def sub_cost(x, y):
        return 1 - len(x & y) / len(x | y)

    n, m = len(a), len(b)
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        D[i][0] = i
    for j in range(1, m + 1):
        D[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i][j] = min(D[i - 1][j] + 1, D[i][j - 1] + 1, D[i - 1][j - 1] + sub_cost(a[i - 1], b[j - 1]))

    i, j, ops = n, m, []
    while i or j:
        if i and j and abs(D[i][j] - (D[i - 1][j - 1] + sub_cost(a[i - 1], b[j - 1]))) < 1e-9:
            ops.append(("pair", i - 1, j - 1)); i -= 1; j -= 1
        elif i and abs(D[i][j] - (D[i - 1][j] + 1)) < 1e-9:
            ops.append(("extra", i - 1, None)); i -= 1
        else:
            ops.append(("missed", None, j - 1)); j -= 1
    ops.reverse()
    return ops


def compare(ours_text: str, truth_text: str, tuning: str = "standard", truth_repeat: int = 1) -> str:
    ours = parse_tab(ours_text, tuning)
    truth = parse_tab(truth_text, tuning) * max(1, truth_repeat)
    a = [p for _, p, _ in ours]
    b = [p for _, p, _ in truth]
    ops = align(a, b)

    tp = fp = fn = 0
    pure_extra = pure_missed = wrong = 0
    pos_ok = pos_diff = 0
    pos_lines: list[str] = []
    intervals: Counter = Counter()
    confusion: Counter = Counter()
    lines: list[str] = []

    for kind, i, j in ops:
        if kind == "extra":
            fp += len(a[i]); pure_extra += 1
            lines.append(f"  ЛИШНЯЯ     {'+'.join(note_name(p) for p in sorted(a[i]))}  (колонка {ours[i][0]})")
        elif kind == "missed":
            fn += len(b[j]); pure_missed += 1
            lines.append(f"  ПРОПУЩЕНА  {'+'.join(note_name(p) for p in sorted(b[j]))}  (эталон, колонка {truth[j][0]})")
        else:
            common = a[i] & b[j]
            tp += len(common)
            if a[i] == b[j]:  # высоты верны: сравниваем, на какой струне и ладу сыграно
                if ours[i][2] == truth[j][2]:
                    pos_ok += 1
                else:
                    pos_diff += 1
                    pos_lines.append(
                        f"  ПОЗИЦИЯ    {'+'.join(note_name(p) for p in sorted(a[i]))}: должно "
                        f"{'+'.join(pos_name(q) for q in sorted(truth[j][2]))}, получено "
                        f"{'+'.join(pos_name(q) for q in sorted(ours[i][2]))}  (колонка {ours[i][0]})"
                    )
            only_a, only_b = sorted(a[i] - b[j]), sorted(b[j] - a[i])
            if only_a or only_b:
                fp += len(only_a); fn += len(only_b); wrong += 1
                if len(only_a) == 1 and len(only_b) == 1:
                    d = only_a[0] - only_b[0]
                    intervals[d] += 1
                    confusion[(note_name(only_b[0]), note_name(only_a[0]))] += 1
                lines.append(
                    f"  НЕВЕРНО    должно {'+'.join(note_name(p) for p in only_b) or '-'}, "
                    f"получено {'+'.join(note_name(p) for p in only_a) or '-'}  (колонка {ours[i][0]})"
                )

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    out = [
        f"Событий (нота или аккорд): алгоритм {len(a)}, эталон {len(b)}",
        f"Нот верно: {tp}. Событий с неверной высотой: {wrong}, лишних: {pure_extra}, пропущено: {pure_missed}",
        f"Точность {precision:.0%} · Полнота {recall:.0%} · F1 {f1:.0%}",
        "",
        "Ошибки по порядку:",
    ] + (lines or ["  нет"])

    if pos_ok + pos_diff:
        out += [
            "",
            f"Позиции (струна и лад) при верной высоте: совпали {pos_ok} из {pos_ok + pos_diff}"
            f" ({pos_ok / (pos_ok + pos_diff):.0%})",
        ]
        out += pos_lines[:40] + ([f"  ... и ещё {len(pos_lines) - 40}"] if len(pos_lines) > 40 else [])
    if confusion:
        out += ["", "Путаница высот (эталон → алгоритм):"]
        out += [f"  {t} → {g}: {n} раз(а)" for (t, g), n in confusion.most_common()]
    out += ["", "Вывод:"] + _advice(intervals, pure_extra, pure_missed, len(b), pos_diff, pos_ok + pos_diff)
    return "\n".join(out)


def _advice(intervals: Counter, extra: int, missed: int, truth_events: int, pos_diff: int = 0, pos_total: int = 0) -> list[str]:
    tips = []
    semitone = sum(n for d, n in intervals.items() if abs(d) == 1)
    octave = sum(n for d, n in intervals.items() if abs(d) % 12 == 0)
    other = sum(intervals.values()) - semitone - octave
    if semitone:
        tips.append(f"  • Ошибок на полтона: {semitone}. Частая причина: низкие ноты (разрешение по частоте "
                    "хуже), вибрато/слайд или расстроенная запись. Попробуйте движок pYIN и включённую "
                    "подготовку аудио.")
    if octave:
        tips.append(f"  • Октавных ошибок: {octave}. Обычно обертоны или субгармоники; проверьте режим и дорожку.")
    if other:
        tips.append(f"  • Других ошибок высоты: {other}.")
    if extra > truth_events * 0.1:
        tips.append(f"  • Лишних нот: {extra}. Посмотрите их громкость: если они тихие и короткие, поднимите "
                    "порог начала ноты или минимальную длину.")
    if missed > truth_events * 0.1:
        tips.append(f"  • Пропущено нот: {missed}. Понизьте порог начала ноты или минимальную длину.")
    if pos_total and pos_diff > pos_total * 0.1:
        tips.append(f"  • Ноты верные, но на другой струне/ладу: {pos_diff} из {pos_total}. Это вопрос подбора "
                    "аппликатуры: попробуйте другой стиль («Выше по ладам» / «Ниже по ладам»).")
    return tips or ["  • Серьёзных расхождений не найдено."]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Сравнение ASCII-табов: результат алгоритма и эталон")
    ap.add_argument("ours", type=Path, help="таб, который выдал алгоритм")
    ap.add_argument("truth", type=Path, help="правильный таб")
    ap.add_argument("--tuning", default="standard", help="строй обоих табов (standard, drop_d, ...)")
    ap.add_argument("--truth-repeat", type=int, default=1,
                    help="сколько раз повторить эталон (если в записи рифф сыгран несколько раз)")
    args = ap.parse_args(argv)
    try:
        print(compare(args.ours.read_text(encoding="utf-8"), args.truth.read_text(encoding="utf-8"), args.tuning, args.truth_repeat))
    except (ValueError, OSError) as err:
        print("Ошибка:", err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())