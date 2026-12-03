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

from .config import WORK_DIR, TUNINGS
from .models import TabNote
from .renderer import render_ascii_tab

TABS_DIR = WORK_DIR / "tabs"
TABS_DIR.mkdir(exist_ok=True, parents=True)


# ============ СЕРИАЛИЗАЦИЯ ============

def note_from_dict(d: dict[str, Any]) -> TabNote:
    """Восстанавливает TabNote из JSON-словаря (с фронта)."""
    return TabNote(
        start=float(d["start"]),
        end=float(d["end"]),
        pitch=int(d["pitch"]),
        string=int(d["string"]),
        fret=int(d["fret"]),
        velocity=int(d.get("velocity", 80)),
    )


def notes_from_dicts(items: list[dict]) -> list[TabNote]:
    return [note_from_dict(x) for x in items]


# ============ РЕНДЕР ASCII ============

def render_from_payload(payload: dict) -> str:
    """Пересобирает ASCII-таб из отредактированных нот."""
    notes = notes_from_dicts(payload.get("notes", []))
    step = float(payload.get("step", 0.0625))
    return render_ascii_tab(notes, step=step)


# ============ ЭКСПОРТ В MIDI ============

def write_midi_from_notes(
        notes: list[TabNote],
        tuning: str = "standard",
        bpm: float | None = None,
        output_name: str | None = None,
) -> Path:
    """Генерирует MIDI из отредактированных нот."""
    midi = pretty_midi.PrettyMIDI(initial_tempo=float(bpm) if bpm else 120.0)
    instrument = pretty_midi.Instrument(program=24, name="Guitar")  # nylon guitar

    for n in notes:
        if n.end <= n.start:
            continue
        note = pretty_midi.Note(
            velocity=max(1, min(127, int(n.velocity))),
            pitch=max(0, min(127, int(n.pitch))),
            start=float(n.start),
            end=float(n.end),
        )
        instrument.notes.append(note)

    midi.instruments.append(instrument)

    if output_name is None:
        output_name = f"edited_{uuid.uuid4().hex[:12]}.mid"
    if not output_name.endswith((".mid", ".midi")):
        output_name += ".mid"

    out_path = TABS_DIR / output_name
    midi.write(str(out_path))
    return out_path


# ============ СОХРАНЕНИЕ / ЗАГРУЗКА ============

def save_tab_payload(payload: dict) -> dict:
    """Сохраняет отредактированный таб в JSON-файл."""
    tab_id = payload.get("id") or uuid.uuid4().hex[:12]
    safe_id = "".join(c for c in tab_id if c.isalnum() or c in "-_")
    if not safe_id:
        raise ValueError("Некорректный id")

    record = {
        "id": safe_id,
        "saved_at": time.time(),
        "source_file": payload.get("source_file"),
        "tuning": payload.get("tuning", "standard"),
        "max_fret": int(payload.get("max_fret", 24)),
        "mode": payload.get("mode", "lead"),
        "bpm": payload.get("bpm"),
        "step": float(payload.get("step", 0.0625)),
        "notes": payload.get("notes", []),
    }

    path = TABS_DIR / f"{safe_id}.json"
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"id": safe_id, "saved_at": record["saved_at"]}


def load_tab_payload(tab_id: str) -> dict:
    safe_id = "".join(c for c in tab_id if c.isalnum() or c in "-_")
    path = TABS_DIR / f"{safe_id}.json"
    if not path.is_file():
        raise FileNotFoundError(tab_id)
    return json.loads(path.read_text(encoding="utf-8"))