"""
Задания на разделение трека: фоновая работа, кеш на диске, очистка.

Дорожки лежат файлами в WORK_DIR/stems/<job_id>/stems/*.wav и отдаются по ссылкам, а не в JSON.
Идентификатор задания = хеш содержимого + модель + качество, поэтому повторное разделение того же
файла (или разделение перед распознаванием) берётся из кеша и не пересчитывается.
"""
from __future__ import annotations

import hashlib
import logging
import re
import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from .config import WORK_DIR
from .separate import ALL_STEMS, DEFAULT_QUALITY, MODEL_STEMS, QUALITY, StemSeparator, stem_separator

logger = logging.getLogger(__name__)

STEMS_ROOT = WORK_DIR / "stems"
TTL_SECONDS = 3 * 3600   # через 3 часа неиспользуемые дорожки удаляются
MAX_JOBS = 4             # и держим не больше стольких готовых заданий (дорожки весят десятки МБ)
JOB_ID = re.compile(r"^[A-Za-z0-9_\-]+$")


@dataclass
class StemJob:
    id: str
    model: str
    quality: str
    filename: str
    status: str = "queued"          # queued -> running -> done | error
    error: str = ""
    stems: dict[str, Path] = field(default_factory=dict)
    created: float = field(default_factory=time.time)
    started: float | None = None
    finished: float | None = None
    done_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def public(self) -> dict:
        """Данные для клиента: без путей на диске, только ссылки."""
        now = time.time()
        begin = self.started or self.created
        elapsed = (self.finished or now) - begin if self.status != "queued" else 0.0
        return {
            "job_id": self.id,
            "status": self.status,
            "error": self.error,
            "model": self.model,
            "quality": self.quality,
            "filename": self.filename,
            "elapsed": round(elapsed, 1),
            "stems": {
                name: {"url": f"/api/stems/{self.id}/{name}", "size": path.stat().st_size}
                for name, path in self.stems.items() if path.exists()
            } if self.status == "done" else {},
        }


class StemJobs:
    def __init__(self, root: Path, separator: StemSeparator, ttl: float = TTL_SECONDS, max_jobs: int = MAX_JOBS):
        self.root = root
        self.separator = separator
        self.ttl = ttl
        self.max_jobs = max_jobs
        self._jobs: dict[str, StemJob] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stems")
        self.root.mkdir(parents=True, exist_ok=True)

    # ---------- создание ----------

    @staticmethod
    def make_id(audio: bytes, model: str, quality: str) -> str:
        return f"{hashlib.sha256(audio).hexdigest()[:16]}-{model}-{quality}"

    def submit(self, audio: bytes, filename: str, model: str, quality: str = DEFAULT_QUALITY) -> StemJob:
        if model not in MODEL_STEMS:
            raise ValueError(f"Неизвестная модель: {model}. Доступны: {list(MODEL_STEMS)}")
        if quality not in QUALITY:
            raise ValueError(f"Неизвестное качество: {quality}. Доступны: {list(QUALITY)}")
        job_id = self.make_id(audio, model, quality)

        with self._lock:
            existing = self._jobs.get(job_id) or self._restore(job_id, model, quality, filename)
            if existing and existing.status != "error":
                existing_dir = self.root / job_id
                if existing_dir.exists():
                    existing_dir.touch()  # продлеваем жизнь кешу
                return existing
            self._purge_locked(keep=job_id)

            job = StemJob(job_id, model, quality, filename)
            job_dir = self.root / job_id
            shutil.rmtree(job_dir, ignore_errors=True)
            job_dir.mkdir(parents=True)
            src = job_dir / f"source{Path(filename).suffix.lower() or '.bin'}"
            src.write_bytes(audio)
            self._jobs[job_id] = job
        self._pool.submit(self._run, job, src)
        return job

    def _run(self, job: StemJob, src: Path) -> None:
        job.status, job.started = "running", time.time()
        try:
            job.stems = self.separator.separate_to_files(src, self.root / job.id / "stems", job.model, job.quality)
            job.status = "done"
        except Exception as err:
            logger.exception("Разделение не удалось (%s)", job.id)
            job.status, job.error = "error", str(err) if isinstance(err, (RuntimeError, ValueError)) else "Ошибка разделения"
        finally:
            job.finished = time.time()
            src.unlink(missing_ok=True)  # исходник больше не нужен
            job.done_event.set()

    # ---------- доступ ----------

    def _restore(self, job_id: str, model: str | None = None, quality: str | None = None, filename: str = "") -> StemJob | None:
        """Задание, пережившее перезапуск сервера: дорожки уже лежат на диске."""
        stems_dir = self.root / job_id / "stems"
        files = {p.stem: p for p in sorted(stems_dir.glob("*.wav")) if p.stem in ALL_STEMS} if stems_dir.is_dir() else {}
        if not files:
            return None
        parts = job_id.split("-", 1)
        if model is None or quality is None:
            tail = parts[1].rsplit("-", 1) if len(parts) == 2 else ["htdemucs", DEFAULT_QUALITY]
            model, quality = tail[0], tail[1]
        job = StemJob(job_id, model, quality, filename or "track", status="done", stems=files,
                      finished=time.time())
        job.done_event.set()
        self._jobs[job_id] = job
        return job

    def get(self, job_id: str) -> StemJob | None:
        if not JOB_ID.match(job_id or ""):
            return None
        with self._lock:
            return self._jobs.get(job_id) or self._restore(job_id)

    def wait(self, job: StemJob, timeout: float | None = None) -> StemJob:
        """Дождаться завершения (для распознавания, которое запросило разделение само)."""
        if not job.done_event.wait(timeout):
            raise RuntimeError("Разделение заняло слишком много времени")
        if job.status == "error":
            raise RuntimeError(job.error or "Ошибка разделения")
        return job

    def stem_path(self, job_id: str, stem: str) -> Path | None:
        job = self.get(job_id)
        if job is None or job.status != "done":
            return None
        path = job.stems.get(stem)
        return path if path and path.exists() else None

    def zip_path(self, job: StemJob) -> Path:
        """Архив со всеми дорожками. WAV почти не сжимается, поэтому без сжатия: быстро и без нагрузки."""
        path = self.root / job.id / "stems.zip"
        if not path.exists():
            tmp = path.with_suffix(".tmp")
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as archive:
                for name, file in job.stems.items():
                    archive.write(file, f"{name}.wav")
            tmp.replace(path)
        return path

    # ---------- очистка ----------

    def _purge_locked(self, keep: str = "") -> None:
        now = time.time()
        busy = {j.id for j in self._jobs.values() if j.status in ("queued", "running")}
        dirs = [d for d in self.root.iterdir() if d.is_dir() and d.name not in busy and d.name != keep]
        for d in dirs:
            if now - d.stat().st_mtime > self.ttl:
                self._drop(d)
        dirs = sorted((d for d in self.root.iterdir() if d.is_dir() and d.name not in busy and d.name != keep),
                      key=lambda d: d.stat().st_mtime)
        for d in dirs[: max(0, len(dirs) - (self.max_jobs - 1))]:
            self._drop(d)

    def _drop(self, directory: Path) -> None:
        self._jobs.pop(directory.name, None)
        shutil.rmtree(directory, ignore_errors=True)


jobs = StemJobs(STEMS_ROOT, stem_separator)