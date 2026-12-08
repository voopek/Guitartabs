from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal, Optional, List, Dict, Any

TuningName = Literal["standard", "drop_d", "half_step_down", "full_step_down", "drop_c"]
PositionStyle = Literal["near", "low_frets", "high_frets", "one_string"]
TranscriptionMode = Literal["lead", "raw", "low_riff_power_chords", "clean"]


@dataclass(frozen=True)
class NoteEvent:
    """A raw note extracted from MIDI before guitar-specific cleanup."""

    start: float
    end: float
    pitch: int
    velocity: int = 80

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass(frozen=True)
class TabNote:
    """A guitar note after assigning MIDI pitch to string/fret."""

    start: float
    end: float
    pitch: int
    string: int
    fret: int
    velocity: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "TabNote":
        return cls(
            start=float(d["start"]),
            end=float(d["end"]),
            pitch=int(d["pitch"]),
            string=int(d["string"]),
            fret=int(d["fret"]),
            velocity=int(d.get("velocity", 80)),
        )


# ============ BPM ============

@dataclass
class BpmInfo:
    """BPM information for a transcription."""

    bpm: Optional[float] = None
    confidence: Optional[float] = None
    message: str = "BPM не определён"
    peaks: List[float] = field(default_factory=list)
    tempo_curve: List[float] = field(default_factory=list)
    detected_automatically: bool = False
    offset: float = 0.0  # сдвиг BPM-сетки (сек)

    @property
    def has_bpm(self) -> bool:
        return self.bpm is not None and self.bpm > 0

    @property
    def beat_interval(self) -> Optional[float]:
        if self.bpm:
            return 60.0 / self.bpm
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bpm": self.bpm,
            "confidence": self.confidence,
            "message": self.message,
            "peaks": self.peaks[:50],
            "tempo_curve": self.tempo_curve[:20],
            "detected_automatically": self.detected_automatically,
            "offset": self.offset,
            "beat_interval": self.beat_interval,
        }