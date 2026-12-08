"""
Монофонический движок распознавания (pYIN): одна нота в каждый момент времени.

Хорош для риффов и мелодий одной струной, особенно на выделенной дорожке гитары.
Аккорды и арпеджио с тянущимися нотами он передать не может: для них нужен Basic Pitch.

Два способа нарезки на ноты:
  "onset" (по умолчанию) - ноты начинаются там, где был щипок (рост громкости); высота ноты
          берётся по громкой части звучания, без атаки и затухающего хвоста.
  "pitch" - прежний способ: новая нота там, где изменилась округлённая высота.

Зачем onset: у низких нот высота «плывёт». После щипка она на несколько десятков центов выше,
потом падает, а в хвосте после снятия пальца звучит открытая струна. Нарезка по высоте
превращает это в лишние ноты и путает соседние полутона.
"""
from __future__ import annotations

import logging
import uuid
from pathlib import Path

import librosa
import numpy as np
import pretty_midi
from scipy.signal import medfilt

from .config import WORK_DIR
from .models import NoteEvent

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
HOP = 256
FRAME_LENGTH = 2048

# Параметры нарезки по щипкам
ONSET_RISE_DB = 4.0        # на сколько дБ должна вырасти громкость за lookback, чтобы считаться щипком
ONSET_LOOKBACK = 0.05      # с
ONSET_REFRACTORY = 0.10    # с, минимум между щипками
ONSET_FLOOR = 0.03         # щипки тише 3% от самого громкого игнорируем (шум)
ATTACK_SKIP = 0.04         # с, начало ноты, где высота завышена, при оценке пропускаем
LOUD_RATIO = 0.5           # для высоты берём кадры не тише 50% от пика ноты
END_RATIO = 0.12           # нота кончилась, когда громкость упала ниже 12% от пика
# Хаммер-он/пулл-офф: устойчивая другая высота без нового щипка. Пороги строгие: затухающий хвост
# открытой струны после снятия пальца (короткий и тихий) не должен считаться новой нотой.
LEGATO_MIN = 0.20          # с, другая высота должна держаться не меньше
LEGATO_LOUD = 0.5          # ...и быть не тише 50% от пика ноты
MIN_NOTES_FOR_OFFSET = 6        # меньше нот сдвиг строя оценивать ненадёжно
MIN_OFFSET_CONCENTRATION = 0.5  # насколько дружно дробные части высот должны указывать в одну сторону


# ============ общие функции ============

def _runs(values: np.ndarray) -> list[tuple[int, int, int]]:
    """Серии одинаковых значений: (начало_кадра, конец_кадра, значение)."""
    if len(values) == 0:
        return []
    edges = np.r_[0, np.flatnonzero(np.diff(values) != 0) + 1, len(values)]
    return [(int(a), int(b), int(values[a])) for a, b in zip(edges[:-1], edges[1:])]


def _smooth_short_notes(pitches: np.ndarray, minimum_frames: int) -> np.ndarray:
    """Короткие всплески высоты растворяем в соседних нотах."""
    out = pitches.copy()
    for _ in range(3):
        groups = _runs(out)
        changed = False
        for i, (a, b, midi) in enumerate(groups):
            if midi < 0 or b - a >= minimum_frames:
                continue
            before = groups[i - 1] if i else None
            after = groups[i + 1] if i + 1 < len(groups) else None
            available = [r for r in (before, after) if r and r[2] >= 0]
            if not available:
                out[a:b] = -1
            elif before and after and before[2] == after[2] and before[2] >= 0:
                out[a:b] = before[2]
            else:
                best = min(
                    available,
                    key=lambda r: abs(r[2] - midi) * 2.0 - min(r[1] - r[0], minimum_frames * 4) / minimum_frames,
                )
                out[a:b] = best[2]
            changed = True
        if not changed:
            break
    return out


# ============ нарезка по высоте (прежний способ) ============

def _segment_by_pitch(audio, sr, midi_f, rms, valid, duration, min_note, split_repeats):
    n = len(midi_f)
    midi = np.full(n, -1, dtype=int)
    midi[valid] = np.rint(midi_f[valid]).astype(int)
    midi = medfilt(midi, 5)
    min_frames = max(3, round(min_note * sr / HOP))
    midi = _smooth_short_notes(midi, min_frames)

    notes = [
        (max(0.0, a * HOP / sr), min(duration, b * HOP / sr), pitch)
        for a, b, pitch in _runs(midi)
        if pitch >= 0 and b - a >= min_frames
    ]
    if notes and split_repeats:
        notes = _split_repeated_attacks(audio, sr, notes, min_note)
    return notes


def _split_repeated_attacks(audio, sr, notes, min_note):
    """Делит одну длинную ноту на повторные удары (одна и та же нота сыграна несколько раз)."""
    onset_env = librosa.onset.onset_strength(y=audio, sr=sr, hop_length=HOP)
    frames = librosa.onset.onset_detect(
        onset_envelope=onset_env, sr=sr, hop_length=HOP, backtrack=False, units="frames"
    )
    if not len(frames):
        return notes
    strength = onset_env[np.minimum(frames, len(onset_env) - 1)]
    limit = max(float(np.quantile(strength, 0.20)), 0.15 * float(np.max(onset_env)))
    onsets = [int(f) * HOP / sr for f, s in zip(frames, strength) if s >= limit]

    split = []
    for start, end, pitch in notes:
        barriers = [start]
        for onset in onsets:
            if onset - barriers[-1] >= max(0.20, min_note * 1.25) and end - onset >= min_note * 0.8:
                if onset < end - 0.07:
                    barriers.append(onset)
        barriers.append(end)
        for s, e in zip(barriers[:-1], barriers[1:]):
            if e - s >= min_note * 0.70:
                split.append((s, e, pitch))
    return split


# ============ нарезка по щипкам ============

def _fast_envelope(audio: np.ndarray, sr: int, win_s: float = 0.023, hop_s: float = 0.0058):
    """Быстрая огибающая громкости (RMS) для поиска щипков. Возвращает (огибающая, шаг в секундах)."""
    win = max(8, int(win_s * sr))
    hop = max(1, int(hop_s * sr))
    padded = np.r_[np.zeros(win // 2), audio.astype(np.float64), np.zeros(win)]
    cs = np.r_[0.0, np.cumsum(padded ** 2)]
    starts = np.arange(0, len(audio), hop)
    env = np.sqrt(np.maximum(cs[starts + win] - cs[starts], 0.0) / win)
    return env, hop / sr


def _find_onsets(env: np.ndarray, dt: float) -> list[float]:
    """Моменты щипков: резкий рост громкости, не чаще чем раз в ONSET_REFRACTORY."""
    db = 20 * np.log10(env + 1e-9)
    lb = max(1, int(ONSET_LOOKBACK / dt))
    refractory = int(ONSET_REFRACTORY / dt)
    floor = env.max() * ONSET_FLOOR
    out: list[int] = []
    for i in range(lb, len(env)):
        if env[i] <= floor or db[i] - db[i - lb:i].min() < ONSET_RISE_DB:
            continue
        if out and i - out[-1] < refractory:
            continue
        out.append(i - lb + int(np.argmin(db[i - lb:i + 1])))  # начало подъёма = начало атаки
    return [o * dt for o in out]


def _note_pitch(times, midi_f, rms, s, e):
    """Высота ноты (дробная, в полутонах) по громким кадрам без атаки; None, если высоты нет."""
    sel = (times >= s + ATTACK_SKIP) & (times < e) & np.isfinite(midi_f)
    if not sel.any():
        sel = (times >= s) & (times < e) & np.isfinite(midi_f)
    if not sel.any():
        return None
    loud = rms[sel]
    keep = loud >= LOUD_RATIO * loud.max()
    return float(np.median(midi_f[sel][keep]))


def _pitch_offset(pitches: list[float], durations: list[float]) -> float:
    """Общий сдвиг строя записи по самим нотам, в полутонах (от -0.4 до +0.4).

    Берём дробные части высот всех нот как углы на окружности (период = полутон) и ищем их
    среднее направление. Если ноты стабильно сидят «на 20 центов выше», сдвиг это покажет, и
    округление перестанет путать соседние полутона. Если дробные части разбросаны (концентрация
    низкая), сдвиг не применяется.
    """
    if len(pitches) < MIN_NOTES_FOR_OFFSET:
        return 0.0
    angles = 2 * np.pi * (np.asarray(pitches) % 1.0)
    weights = np.asarray(durations, dtype=float)
    z = np.sum(weights * np.exp(1j * angles))
    concentration = abs(z) / np.sum(weights)
    if concentration < MIN_OFFSET_CONCENTRATION:
        return 0.0
    return float(np.clip(np.angle(z) / (2 * np.pi), -0.4, 0.4))


def _split_legato(times, midi_f, rms, s, e, min_note):
    """Внутри одного щипка находит устойчивую другую высоту (хаммер-он / пулл-офф)."""
    idx = np.flatnonzero((times >= s + ATTACK_SKIP) & (times < e) & np.isfinite(midi_f))
    if len(idx) == 0:
        return [(s, e)]
    peak = rms[idx].max()
    loud_idx = idx[rms[idx] >= LEGATO_LOUD * peak]
    if len(loud_idx) == 0:
        return [(s, e)]
    rounded = np.rint(midi_f[loud_idx]).astype(int)
    need = max(3, int(LEGATO_MIN * SAMPLE_RATE / HOP))

    runs, start = [], 0
    for k in range(1, len(loud_idx) + 1):
        if k == len(loud_idx) or rounded[k] != rounded[start] or loud_idx[k] - loud_idx[k - 1] > 2:
            if k - start >= need:
                runs.append((float(times[loud_idx[start]]), float(times[loud_idx[k - 1]]) + HOP / SAMPLE_RATE, int(rounded[start])))
            start = k
    if len(runs) < 2:
        return [(s, e)]

    # первая устойчивая высота - основная; делим там, где она сменилась на другую устойчивую
    cuts = [s]
    for prev, cur in zip(runs[:-1], runs[1:]):
        if cur[2] != prev[2]:
            cuts.append(cur[0])
    cuts.append(e)
    pieces = [(a, b) for a, b in zip(cuts[:-1], cuts[1:]) if b - a >= min_note]
    return pieces or [(s, e)]


def _segment_by_onsets(audio, sr, times, midi_f, rms, min_note, legato=True):
    env, dt = _fast_envelope(audio, sr)
    onsets = _find_onsets(env, dt)
    duration = len(audio) / sr
    notes = []
    for k, s in enumerate(onsets):
        nxt = onsets[k + 1] if k + 1 < len(onsets) else duration
        i0, i1 = int(s / dt), max(int(nxt / dt), int(s / dt) + 1)
        seg = env[i0:i1]
        if len(seg) == 0:
            continue
        peak_i = int(np.argmax(seg))
        quiet = np.flatnonzero(seg[peak_i:] < END_RATIO * seg[peak_i])
        e = min(nxt, s + (peak_i + quiet[0]) * dt) if len(quiet) else nxt
        if e - s < min_note:
            continue
        pieces = _split_legato(times, midi_f, rms, s, e, min_note) if legato else [(s, e)]
        for a, b in pieces:
            pitch = _note_pitch(times, midi_f, rms, a, b)
            if pitch is not None:
                notes.append((a, b, pitch))
    return notes


# ============ основной вход ============

def run_pyin(
    wav_path: Path,
    fmin: float,
    fmax: float,
    min_note: float = 0.08,
    split_repeats: bool = True,
    segmentation: str = "onset",
) -> list[NoteEvent]:
    """WAV -> список нот. Бросает ValueError, если файл пустой или высота не найдена."""
    if segmentation not in ("onset", "pitch"):
        raise ValueError(f"Неизвестный способ нарезки: {segmentation}")

    audio, sr = librosa.load(str(wav_path), sr=SAMPLE_RATE, mono=True)
    if len(audio) < sr // 4 or np.max(np.abs(audio)) < 1e-5:
        raise ValueError("Файл слишком короткий или беззвучный")
    duration = len(audio) / sr

    f0, voiced, _ = librosa.pyin(
        audio, sr=sr, fmin=fmin, fmax=fmax, hop_length=HOP, frame_length=FRAME_LENGTH
    )
    rms = librosa.feature.rms(y=audio, frame_length=FRAME_LENGTH, hop_length=HOP)[0]
    n = min(len(f0), len(rms))
    f0, voiced, rms = f0[:n], voiced[:n], rms[:n]
    if not np.any(np.isfinite(f0)):
        raise ValueError("Не удалось определить высоту нот. Попробуйте выделить дорожку гитары")

    level = max(0.003 * np.max(rms), 0.055 * np.quantile(rms, 0.95))
    valid = np.isfinite(f0) & voiced & (rms > level)
    midi_f = np.full(n, np.nan)
    midi_f[valid] = librosa.hz_to_midi(f0[valid])
    times = np.arange(n) * HOP / sr

    if segmentation == "onset":
        notes = _segment_by_onsets(audio, sr, times, midi_f, rms, min_note)
        offset = _pitch_offset([p for _, _, p in notes], [e - s for s, e, _ in notes])
        if offset:
            logger.info("Сдвиг строя по нотам: %+.0f центов", offset * 100)
        notes = [(s, e, int(np.rint(p - offset))) for s, e, p in notes]
    else:
        notes = _segment_by_pitch(audio, sr, midi_f, rms, valid, duration, min_note, split_repeats)
    if not notes:
        return []

    # Громкость по огибающей RMS, чтобы дальше работали фильтры по velocity
    ref = float(np.quantile(rms, 0.95)) or 1.0
    events: list[NoteEvent] = []
    for start, end, pitch in notes:
        a = int(start * sr / HOP)
        b = max(a + 1, int(end * sr / HOP))
        level_ratio = float(np.mean(rms[a:b])) / ref if a < n else 0.0
        velocity = int(np.clip(45 + 75 * level_ratio, 40, 120))
        events.append(NoteEvent(round(start, 3), round(end, 3), int(pitch), velocity))
    return events


def write_events_midi(events: list[NoteEvent], wav_path: Path) -> Path:
    """Сохраняет ноты в MIDI (нужен для кнопки «Скачать MIDI»)."""
    output_dir = WORK_DIR / wav_path.stem
    output_dir.mkdir(parents=True, exist_ok=True)

    midi = pretty_midi.PrettyMIDI()
    instrument = pretty_midi.Instrument(program=24, name="Guitar")
    for e in events:
        instrument.notes.append(
            pretty_midi.Note(velocity=int(e.velocity), pitch=int(e.pitch), start=float(e.start), end=float(e.end))
        )
    midi.instruments.append(instrument)

    path = output_dir / f"{wav_path.stem}_pyin_{uuid.uuid4().hex[:8]}.mid"
    midi.write(str(path))
    return path