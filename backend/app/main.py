from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
import os
import traceback
import logging

from .transcribe import resolve_midi_download, transcribe_file, ENGINES
from .config import ALLOWED_EXTENSIONS, SUPPORTED_MODES
from .separate import pick_stem, MODEL_STEMS, QUALITY
from .stems import jobs as stem_jobs
from .guitar import TUNINGS

from .tab_editor import (
    render_from_payload,
    write_midi_from_notes,
    notes_from_dicts,
    save_tab_payload,
    load_tab_payload,
)

app = FastAPI(title="Guitar Tab MVP", version="0.3")
logger = logging.getLogger(__name__)

# Подробный traceback в ответе клиенту: только для отладки (DEBUG_TRACEBACK=1)
DEBUG_TRACEBACK = os.getenv("DEBUG_TRACEBACK") == "1"
# Максимальный размер загружаемого файла
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "100")) * 1024 * 1024
STYLES = ("near", "low_frets", "high_frets", "one_string")

# ============ НАСТРОЙКА CORS ============
# Любой порт на localhost/127.0.0.1 (Vite может занять 5173, 5174, ...)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============ ОБЩИЕ ПРОВЕРКИ ============
def validate_upload(file: UploadFile) -> None:
    if not file.filename:
        raise HTTPException(400, "Файл не выбран")
    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Неподдерживаемый формат. Разрешены: {ALLOWED_EXTENSIONS}")


async def read_upload(file: UploadFile) -> bytes:
    content = await file.read()
    if not content:
        raise HTTPException(400, "Файл пустой")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"Файл слишком большой (максимум {MAX_UPLOAD_BYTES // 1024 // 1024} МБ)")
    return content


def validate_model(model: str) -> None:
    if model not in MODEL_STEMS:
        raise HTTPException(400, f"Неизвестная модель разделения: {model}. Доступны: {list(MODEL_STEMS)}")


def validate_quality(quality: str) -> None:
    if quality not in QUALITY:
        raise HTTPException(400, f"Неизвестное качество разделения: {quality}. Доступны: {list(QUALITY)}")


# ============ РАЗДЕЛЕНИЕ НА ДОРОЖКИ (фоновое задание) ============
@app.post("/api/separate")
async def separate_start(
        file: UploadFile = File(...),
        model: str = Form("htdemucs"),
        quality: str = Form("fast"),
):
    """
    Запускает разделение в фоне и сразу возвращает задание.
    Статус: GET /api/separate/{job_id}. Тот же файл, модель и качество берутся из кеша.
    """
    validate_upload(file)
    validate_model(model)
    validate_quality(quality)
    content = await read_upload(file)
    try:
        job = await run_in_threadpool(stem_jobs.submit, content, file.filename, model, quality)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return job.public()


@app.get("/api/separate/{job_id}")
async def separate_status(job_id: str):
    job = stem_jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "Задание не найдено (возможно, истёк срок хранения). Разделите трек заново.")
    return job.public()


@app.get("/api/stems/{job_id}/{stem}")
async def get_stem(job_id: str, stem: str, download: bool = False):
    """Отдаёт WAV дорожки. Для прослушивания в плеере без download, для скачивания download=true."""
    path = stem_jobs.stem_path(job_id, stem)
    if path is None:
        raise HTTPException(404, "Дорожка не найдена")
    return FileResponse(path, media_type="audio/wav", filename=f"{stem}.wav" if download else None)


@app.get("/api/separate/{job_id}/zip")
async def get_stems_zip(job_id: str):
    """Архив со всеми дорожками."""
    job = stem_jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "Задание не найдено")
    if job.status != "done":
        raise HTTPException(409, "Разделение ещё не завершено")
    path = await run_in_threadpool(stem_jobs.zip_path, job)
    return FileResponse(path, media_type="application/zip", filename=f"{Path(job.filename).stem}_stems.zip")


# ============ ОСНОВНОЙ ЭНДПОИНТ ТРАНСКРИПЦИИ ============
@app.post("/api/transcribe")
async def transcribe(
        file: UploadFile | None = File(None),
        stem_job: str = Form(""),
        tuning: str = Form("standard"),
        style: str = Form("near"),
        mode: str = Form("lead"),
        max_fret: int = Form(24),
        use_stem_separation: bool = Form(False),
        selected_stem: str = Form("guitar"),
        separation_model: str = Form("htdemucs"),
        separation_quality: str = Form("fast"),
        engine: str = Form("basic_pitch"),
        onset_threshold: float = Form(0.5, ge=0.05, le=0.95),
        frame_threshold: float = Form(0.3, ge=0.05, le=0.95),
        min_note: float = Form(0.08, ge=0.03, le=1.0),
        segmentation: str = Form("onset"),
        quantize_to_bpm: bool = Form(False),
        preprocess: bool = Form(True),
        split_to_grid: bool = Form(False),
):
    """
    Транскрибирует аудио/видео в табулатуру с BPM.

    Источник звука, один из трёх:
      - stem_job: готовая дорожка из задания разделения (без повторной загрузки и пересчёта);
      - file + use_stem_separation: сервер сам разделит (результат кешируется);
      - file: распознавание целого трека.
    Режимы: lead, raw, low_riff_power_chords, clean. Движки: basic_pitch (аккорды) и pyin (одна мелодия).
    """
    if max_fret < 12 or max_fret > 30:
        raise HTTPException(400, "max_fret должен быть от 12 до 30")
    if tuning not in TUNINGS:
        raise HTTPException(400, f"Неизвестный строй: {tuning}. Доступны: {list(TUNINGS)}")
    if mode not in SUPPORTED_MODES:
        raise HTTPException(400, f"Неподдерживаемый режим: {mode}. Доступны: {SUPPORTED_MODES}")
    if style not in STYLES:
        raise HTTPException(400, f"Неизвестный стиль аппликатуры: {style}. Доступны: {list(STYLES)}")
    if engine not in ENGINES:
        raise HTTPException(400, f"Неизвестный движок: {engine}. Доступны: {list(ENGINES)}")
    if segmentation not in ("onset", "pitch"):
        raise HTTPException(400, "segmentation должен быть onset или pitch")
    if not stem_job:
        if file is None:
            raise HTTPException(400, "Файл не выбран")
        validate_upload(file)
        if use_stem_separation:
            validate_model(separation_model)
            validate_quality(separation_quality)

    try:
        used_stem = None
        separation_used = False
        job = None

        if stem_job:
            job = stem_jobs.get(stem_job)
            if job is None:
                raise HTTPException(404, "Задание разделения не найдено (возможно, истёк срок хранения). Разделите трек заново.")
            if job.status != "done":
                raise HTTPException(409, "Разделение ещё не завершено")
            source_name = job.filename
        else:
            source_name = file.filename
            content = await read_upload(file)
            if use_stem_separation:
                logger.info("Разделяем трек моделью %s (%s), нужна дорожка: %s", separation_model, separation_quality, selected_stem)
                job = await run_in_threadpool(stem_jobs.submit, content, file.filename, separation_model, separation_quality)
                await run_in_threadpool(stem_jobs.wait, job, 1800)

        upload_name = source_name
        if job is not None:
            found = pick_stem(job.stems, selected_stem)
            if found is None:
                # Не подсовываем «первую попавшуюся» дорожку: пользователь получил бы табы ударных
                raise HTTPException(400, f"Дорожка '{selected_stem}' не найдена. Есть: {list(job.stems)}")
            used_stem, stem_path = found
            content = await run_in_threadpool(stem_path.read_bytes)
            upload_name = f"{Path(source_name).stem}_{used_stem}.wav"
            separation_used = True
            logger.info("Используется дорожка %s, %d байт", used_stem, len(content))

        # === ТРАНСКРИПЦИЯ ===
        result = await run_in_threadpool(
            transcribe_file,
            original_filename=upload_name,
            data=content,
            tuning=tuning,
            max_fret=max_fret,
            style=style,
            mode=mode,
            onset_threshold=onset_threshold,
            frame_threshold=frame_threshold,
            quantize_to_bpm=quantize_to_bpm,
            engine=engine,
            min_note=min_note,
            preprocess=preprocess,
            segmentation=segmentation,
            split_to_grid=split_to_grid,
        )
        result["source_file"] = source_name

        if separation_used:
            result["stem_used"] = selected_stem
            result["stem_actual"] = used_stem
            result["separation_model"] = job.model
            result["separation_used"] = True

        return JSONResponse(result)

    except HTTPException:
        raise
    except ValueError as e:
        # понятные пользователю ошибки: пустой файл, неизвестный параметр и т.п.
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(500, str(e))
    except Exception:
        logger.exception("Ошибка обработки")
        raise HTTPException(
            status_code=500,
            detail=traceback.format_exc() if DEBUG_TRACEBACK else "Внутренняя ошибка обработки. Подробности в логе сервера.",
        )


# ============ СКАЧИВАНИЕ MIDI ============
@app.get("/api/download-midi/{midi_id}")
async def download_midi(midi_id: str):
    """Скачивает сгенерированный MIDI файл."""
    if "/" in midi_id or "\\" in midi_id or ".." in midi_id:
        raise HTTPException(400, "Некорректное имя файла")

    try:
        midi_path = resolve_midi_download(midi_id)
        return FileResponse(
            midi_path,
            media_type="audio/midi",
            filename=midi_id
        )
    except FileNotFoundError:
        raise HTTPException(404, "MIDI файл не найден")


# ============ РУЧНОЙ РЕДАКТОР ТАБОВ ============

@app.post("/api/tabs/render")
async def render_tabs(payload: dict):
    """Пересобирает ASCII-таб из отредактированных нот (с учётом строя и BPM-сетки)."""
    try:
        ascii_tab = render_from_payload(payload)
        return {"ascii_tab": ascii_tab}
    except Exception as e:
        logger.exception("Ошибка рендера табов")
        raise HTTPException(400, f"Ошибка рендера: {e}")


@app.post("/api/tabs/export-midi")
async def export_midi(payload: dict):
    """Генерирует MIDI из отредактированных нот и возвращает ссылку."""
    try:
        notes = notes_from_dicts(payload.get("notes", []))
        midi_path = write_midi_from_notes(
            notes,
            tuning=payload.get("tuning", "standard"),
            bpm=payload.get("bpm"),
        )
        return {"midi_id": midi_path.name}
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, f"Некорректные данные: {e}")
    except Exception as e:
        logger.exception("Ошибка экспорта MIDI")
        raise HTTPException(500, f"Ошибка экспорта MIDI: {e}")


@app.post("/api/tabs/save")
async def save_tabs(payload: dict):
    """Сохраняет отредактированный таб на сервере."""
    try:
        result = save_tab_payload(payload)
        return {"success": True, **result}
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(400, f"Некорректные данные: {e}")
    except Exception as e:
        logger.exception("Ошибка сохранения табов")
        raise HTTPException(500, f"Ошибка сохранения: {e}")


@app.get("/api/tabs/{tab_id}")
async def get_tabs(tab_id: str):
    """Загружает сохранённый таб по id."""
    try:
        return load_tab_payload(tab_id)
    except FileNotFoundError:
        raise HTTPException(404, "Таб не найден")
    except Exception as e:
        logger.exception("Ошибка загрузки табов")
        raise HTTPException(500, f"Ошибка загрузки: {e}")


# ============ HEALTH CHECK ============
@app.get("/health")
async def health():
    return {"status": "ok"}


# ============ TEST ENDPOINT ============
@app.get("/api/test")
async def test():
    return {"message": "API работает!", "status": "ok"}