"""
Ручной редактор табов: сериализация, рендер, экспорт в MIDI, сохранение.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

import pretty_midi

from .config import DEFAULT_RENDER_STEP_SECONDS, WORK_DIR
from .guitar import TUNINGS, get_tuning
from .models import TabNote
from .renderer import render_ascii_tab

TABS_DIR = WORK_DIR / "tabs"
TABS_DIR.mkdir(exist_ok=True, parents=True)


def _safe_id(value: Any) -> str:
    return "".join(c for c in str(value) if c.isalnum() or c in "-_")


def _check_tuning(tuning: str) -> str:
    if tuning not in TUNINGS:
        raise ValueError(f"Неизвестный строй: {tuning}. Доступны: {list(TUNINGS)}")
    return tuning


# ============ СЕРИАЛИЗАЦИЯ ============

def note_from_dict(d: dict[str, Any]) -> TabNote:
    """Восстанавливает TabNote из JSON-словаря (с фронта) с проверкой значений."""
    note = TabNote(
        start=float(d["start"]),
        end=float(d["end"]),
        pitch=int(d["pitch"]),
        string=int(d["string"]),
        fret=int(d["fret"]),
        velocity=int(d.get("velocity", 80)),
    )
    if not 1 <= note.string <= 6:
        raise ValueError(f"Струна должна быть от 1 до 6, получено {note.string}")
    if note.fret < 0:
        raise ValueError(f"Лад не может быть отрицательным: {note.fret}")
    return note


def notes_from_dicts(items: list[dict]) -> list[TabNote]:
    return [note_from_dict(x) for x in items]


# ============ РЕНДЕР ASCII ============

def render_from_payload(payload: dict) -> str:
    """Пересобирает ASCII-таб из отредактированных нот."""
    notes = notes_from_dicts(payload.get("notes", []))
    tuning = _check_tuning(payload.get("tuning", "standard"))
    step = float(payload.get("step", DEFAULT_RENDER_STEP_SECONDS))

    bpm = payload.get("bpm") if payload.get("use_bpm_grid") else None
    return render_ascii_tab(
        notes,
        step=step,
        tuning=tuning,
        bpm=float(bpm) if bpm else None,
        offset=float(payload.get("offset") or 0.0),
    )


# ============ ЭКСПОРТ В MIDI ============

def write_midi_from_notes(
        notes: list[TabNote],
        tuning: str = "standard",
        bpm: float | None = None,
        output_name: str | None = None,
) -> Path:
    """Генерирует MIDI из отредактированных нот.

    Высота берётся из строя + струны + лада, а не из поля pitch: если пользователь
    передвинул ноту на другую струну/лад, MIDI должен звучать так, как написано в табе.
    """
    open_pitches = get_tuning(_check_tuning(tuning))

    midi = pretty_midi.PrettyMIDI(initial_tempo=float(bpm) if bpm else 120.0)
    instrument = pretty_midi.Instrument(program=24, name="Guitar")  # nylon guitar

    for n in notes:
        if n.end <= n.start:
            continue
        pitch = open_pitches[n.string] + n.fret
        instrument.notes.append(
            pretty_midi.Note(
                velocity=max(1, min(127, int(n.velocity))),
                pitch=max(0, min(127, pitch)),
                start=float(n.start),
                end=float(n.end),
            )
        )

    midi.instruments.append(instrument)

    if output_name is None:
        output_name = f"edited_{uuid.uuid4().hex[:12]}.mid"
    if not output_name.endswith((".mid", ".midi")):
        output_name += ".mid"

    out_path = TABS_DIR / Path(output_name).name  # только имя файла, без путей
    midi.write(str(out_path))
    return out_path


# ============ СОХРАНЕНИЕ / ЗАГРУЗКА ============

def save_tab_payload(payload: dict) -> dict:
    """Сохраняет отредактированный таб в JSON-файл."""
    safe_id = _safe_id(payload.get("id") or uuid.uuid4().hex[:12])
    if not safe_id:
        raise ValueError("Некорректный id")

    notes = notes_from_dicts(payload.get("notes", []))  # заодно валидируем
    tuning = _check_tuning(payload.get("tuning", "standard"))
    open_pitches = get_tuning(tuning)  # pitch пересчитываем: на фронте его могли не обновить

    record = {
        "id": safe_id,
        "saved_at": time.time(),
        "source_file": payload.get("source_file"),
        "tuning": tuning,
        "max_fret": int(payload.get("max_fret", 24)),
        "mode": payload.get("mode", "lead"),
        "bpm": payload.get("bpm"),
        "offset": float(payload.get("offset") or 0.0),
        "use_bpm_grid": bool(payload.get("use_bpm_grid", False)),
        "step": float(payload.get("step", DEFAULT_RENDER_STEP_SECONDS)),
        "notes": [{**n.to_dict(), "pitch": open_pitches[n.string] + n.fret} for n in notes],
    }

    path = TABS_DIR / f"{safe_id}.json"
    tmp = path.with_suffix(".json.tmp")  # пишем во временный файл, чтобы не получить обрезанный JSON
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return {"id": safe_id, "saved_at": record["saved_at"]}


def load_tab_payload(tab_id: str) -> dict:
    safe_id = _safe_id(tab_id)
    path = TABS_DIR / f"{safe_id}.json"
    if not safe_id or not path.is_file():
        raise FileNotFoundError(tab_id)
    return json.loads(path.read_text(encoding="utf-8"))