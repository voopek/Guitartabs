from __future__ import annotations

import subprocess
import uuid
from pathlib import Path

from .config import ALLOWED_SUFFIXES, UPLOAD_DIR, WORK_DIR
from .config import TEMP_DIR, ALLOWED_EXTENSIONS, MAX_FILE_SIZE

def save_upload(filename: str, data: bytes) -> Path:
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError(f"Unsupported file type: {suffix}")

    out_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"
    out_path.write_bytes(data)
    return out_path


def to_wav(input_path: Path) -> Path:
    """Convert any supported audio/video file to mono 22.05 kHz WAV via ffmpeg."""

    output_path = WORK_DIR / f"{input_path.stem}.wav"
    command = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-ac",
        "1",
        "-ar",
        "22050",
        str(output_path),
    ]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if result.returncode != 0:
        raise RuntimeError("ffmpeg conversion failed: " + result.stderr[-1200:])
    return output_path
