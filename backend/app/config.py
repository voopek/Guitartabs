"""
Configuration and constants for the Guitar Tab MVP.
"""
import os
from pathlib import Path
import tempfile

# ============ РАБОЧИЕ ДИРЕКТОРИИ ============

WORK_DIR = Path(tempfile.gettempdir()) / "guitar_tabs"
WORK_DIR.mkdir(exist_ok=True, parents=True)

UPLOAD_DIR = WORK_DIR / "uploads"  # Добавлено для совместимости с audio.py
UPLOAD_DIR.mkdir(exist_ok=True)

TEMP_DIR = WORK_DIR / "uploads"  # Оставляем для обратной совместимости
TEMP_DIR.mkdir(exist_ok=True)

# ============ НАСТРОЙКИ АУДИО ============

# Разрешённые расширения файлов (основное имя)
ALLOWED_EXTENSIONS = {
    ".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac",
    ".mp4", ".mov", ".webm", ".avi", ".mkv"
}
TEMP_DIR = os.getenv("TEMP_DIR", "/tmp")

MAX_STEMS = 4  # Максимум дорожек для разделения

# Алиас для обратной совместимости (чтобы audio.py мог импортировать ALLOWED_SUFFIXES)
ALLOWED_SUFFIXES = ALLOWED_EXTENSIONS

# Максимальный размер файла (50 МБ)
MAX_FILE_SIZE = 50 * 1024 * 1024

# ============ НАСТРОЙКИ MIDI ============

MIN_NOTE_DURATION_SECONDS = 0.04  # 40ms
DEFAULT_RENDER_STEP_SECONDS = 0.0625  # 1/16 нота при 60 BPM

# ============ НАСТРОЙКИ ГИТАРЫ ============

# Стандартная настройка (от 6-й к 1-й)
TUNINGS = {
    "standard": [40, 45, 50, 55, 59, 64],  # E2 A2 D3 G3 B3 E4
    "drop_d": [38, 45, 50, 55, 59, 64],    # D2 A2 D3 G3 B3 E4
    "half_step_down": [39, 44, 49, 54, 58, 63],  # Eb2 Ab2 Db3 Gb3 Bb3 Eb4
}

# ============ ПОДДЕРЖИВАЕМЫЕ РЕЖИМЫ ============

SUPPORTED_MODES = ["lead", "raw", "low_riff_power_chords", "clean"]

# ============ ЛОГИРОВАНИЕ ============

LOG_LEVEL = "INFO"