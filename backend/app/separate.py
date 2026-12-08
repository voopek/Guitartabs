# separate.py
from __future__ import annotations

import logging
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Какие дорожки отдаёт каждая модель Demucs.
MODEL_STEMS: dict[str, tuple[str, ...]] = {
    "htdemucs": ("drums", "bass", "other", "vocals"),
    "htdemucs_ft": ("drums", "bass", "other", "vocals"),
    "htdemucs_6s": ("drums", "bass", "other", "vocals", "guitar", "piano"),
}
DEFAULT_MODEL = "htdemucs"
ALL_STEMS = {s for stems in MODEL_STEMS.values() for s in stems}

# Качество: «fast» вдвое быстрее и заметно легче, «best» чище.
# shifts - сколько раз прогнать трек со случайными сдвигами и усреднить; overlap - перекрытие кусков.
QUALITY: dict[str, dict[str, float]] = {
    "fast": {"shifts": 0, "overlap": 0.1},
    "best": {"shifts": 1, "overlap": 0.25},
}
DEFAULT_QUALITY = "fast"

# Что искать, когда пользователь просит дорожку. В 4-дорожечных моделях
# гитара лежит в 'other'; в htdemucs_6s есть настоящая 'guitar'.
STEM_ALIASES: dict[str, tuple[str, ...]] = {
    "guitar": ("guitar", "other"),
    "bass": ("bass",),
    "drums": ("drums",),
    "vocals": ("vocals",),
    "piano": ("piano",),
    "other": ("other",),
}


def pick_stem(stems: dict[str, Any], wanted: str) -> tuple[str, Any] | None:
    """Возвращает (реальное имя дорожки, значение) или None, если ничего подходящего нет."""
    for name in STEM_ALIASES.get(wanted, (wanted,)):
        if name in stems:
            return name, stems[name]
    return None


class StemSeparator:
    # Два параллельных Demucs легко съедают всю память, поэтому строго по одному.
    _lock = threading.Semaphore(1)
    # Модель держим в памяти между запросами (загрузка занимает секунды); только одну, чтобы не копить ОЗУ.
    _model_cache: dict[str, Any] = {}

    def __init__(self, timeout: int = 1800):
        self.timeout = timeout

    # ---------- подготовка ----------

    @staticmethod
    def _to_wav(src: Path, dst: Path) -> None:
        """Любой аудио/видео файл -> WAV 44.1 кГц стерео."""
        cmd = ["ffmpeg", "-y", "-i", str(src), "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", str(dst)]
        try:
            subprocess.run(cmd, check=True, capture_output=True)
        except FileNotFoundError:
            raise RuntimeError("ffmpeg не найден. Установите ffmpeg и добавьте его в PATH.")
        except subprocess.CalledProcessError as e:
            logger.error("ffmpeg failed: %s", e.stderr.decode(errors="replace")[-500:])
            raise RuntimeError("Не удалось прочитать аудиофайл")

    # ---------- способ 1: Python API (модель остаётся в памяти) ----------

    @classmethod
    def _load_model(cls, name: str):
        from demucs.pretrained import get_model

        model = cls._model_cache.get(name)
        if model is None:
            cls._model_cache.clear()  # старую модель выгружаем
            model = get_model(name)
            model.eval()
            cls._model_cache[name] = model
        return model

    def _separate_api(self, wav: Path, out_dir: Path, model_name: str, shifts: int, overlap: float) -> dict[str, Path]:
        import torch
        from demucs.apply import apply_model
        from demucs.audio import AudioFile, save_audio

        model = self._load_model(model_name)
        track = AudioFile(str(wav)).read(streams=0, samplerate=model.samplerate, channels=model.audio_channels)
        ref = track.mean(0)
        track = (track - ref.mean()) / ref.std()

        devices = ["cuda", "cpu"] if torch.cuda.is_available() else ["cpu"]
        sources = None
        try:
            for device in devices:
                try:
                    with torch.no_grad():
                        sources = apply_model(
                            model, track[None], device=device, shifts=int(shifts), split=True,
                            overlap=float(overlap), progress=False,
                        )[0]
                    break
                except RuntimeError as err:
                    # не хватило видеопамяти: повторяем на процессоре
                    if device == "cuda" and "out of memory" in str(err).lower():
                        logger.warning("Не хватило видеопамяти, повторяю на CPU")
                        torch.cuda.empty_cache()
                        continue
                    raise
        finally:
            model.cpu()  # видеопамять отдаём обратно
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        if sources is None:
            raise RuntimeError("Не удалось разделить трек")

        sources = sources * ref.std() + ref.mean()
        out_dir.mkdir(parents=True, exist_ok=True)
        result: dict[str, Path] = {}
        for name, source in zip(model.sources, sources):
            path = out_dir / f"{name}.wav"
            save_audio(source.cpu(), str(path), samplerate=model.samplerate)
            result[name] = path
        return result

    # ---------- способ 2 (запасной): командная строка ----------

    def _separate_cli(self, wav: Path, work_dir: Path, out_dir: Path, model: str, shifts: int, overlap: float) -> dict[str, Path]:
        # sys.executable -m demucs работает даже если venv не активирован в PATH
        cmd = [
            sys.executable, "-m", "demucs", "-n", model, "-o", str(work_dir),
            "--shifts", str(int(shifts)), "--overlap", str(overlap), str(wav),
        ]
        logger.info("Running: %s", " ".join(cmd))
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError("Разделение заняло слишком много времени")
        except subprocess.CalledProcessError as e:
            logger.error("Demucs failed: %s", (e.stderr or "")[-1000:])
            raise RuntimeError("Ошибка разделения трека (подробности в логе сервера)")

        stems_dir = work_dir / model / wav.stem
        if not stems_dir.is_dir():
            raise RuntimeError(f"Demucs не создал папку с дорожками: {stems_dir}")
        out_dir.mkdir(parents=True, exist_ok=True)
        result: dict[str, Path] = {}
        for path in sorted(stems_dir.glob("*.wav")):
            if path.stem in ALL_STEMS:
                target = out_dir / path.name
                shutil.move(str(path), target)
                result[path.stem] = target
        if not result:
            raise RuntimeError("Demucs не вернул ни одной дорожки")
        return result

    # ---------- публичное API ----------

    def separate_to_files(self, src: Path, out_dir: Path, model: str = DEFAULT_MODEL, quality: str = DEFAULT_QUALITY) -> dict[str, Path]:
        """Аудио/видео файл -> WAV-файлы дорожек в out_dir. Ничего не держит в памяти, кроме модели."""
        if model not in MODEL_STEMS:
            raise ValueError(f"Неизвестная модель: {model}. Доступны: {list(MODEL_STEMS)}")
        if quality not in QUALITY:
            raise ValueError(f"Неизвестное качество: {quality}. Доступны: {list(QUALITY)}")
        params = QUALITY[quality]

        with tempfile.TemporaryDirectory(prefix="stems_") as tmp:
            tmp_dir = Path(tmp)
            wav = tmp_dir / "input.wav"  # фиксированное имя => предсказуемая папка результата
            self._to_wav(Path(src), wav)
            with self._lock:
                try:
                    stems = self._separate_api(wav, Path(out_dir), model, int(params["shifts"]), params["overlap"])
                except Exception:
                    logger.warning("Demucs через Python API не сработал, запускаю командную строку", exc_info=True)
                    stems = self._separate_cli(wav, tmp_dir / "out", Path(out_dir), model, int(params["shifts"]), params["overlap"])
        logger.info("Дорожки: %s", list(stems))
        return stems


stem_separator = StemSeparator()