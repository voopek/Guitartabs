from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional, List
import os
import traceback
import logging
import io
import zipfile
from tempfile import NamedTemporaryFile
from .transcribe import resolve_midi_download, transcribe_file
from .config import ALLOWED_EXTENSIONS, TEMP_DIR, SUPPORTED_MODES
from .separate import stem_separator

from .tab_editor import (
    render_from_payload,
    write_midi_from_notes,
    notes_from_dicts,
    save_tab_payload,
    load_tab_payload,
)

app = FastAPI(title="Guitar Tab MVP", version="0.2")
logger = logging.getLogger(__name__)

# ============ НАСТРОЙКА CORS ============
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:5176",
        "http://127.0.0.1:5176",
        "http://localhost:5175",
        "http://127.0.0.1:5175",
        # Для разработки можно разрешить все:
        # "*"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============ ЭНДПОИНТ ДЛЯ РАЗДЕЛЕНИЯ ============
@app.post("/api/separate")
async def separate_stems(
        file: UploadFile = File(...),
        model: str = Form("htdemucs"),
        return_stems: List[str] = Form(["guitar", "bass", "drums", "vocals"])
):
    """
    Разделяет аудио/видео на отдельные дорожки (вокал, гитара, бас, ударные).
    Возвращает ссылки на каждую дорожку или сами файлы.
    """
    if not file.filename:
        raise HTTPException(400, "Файл не выбран")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Неподдерживаемый формат. Разрешены: {ALLOWED_EXTENSIONS}")

    try:
        content = await file.read()

        # Разделяем на дорожки
        stems_data = stem_separator.separate_and_return_audio(
            audio_data=content,
            filename=file.filename
        )

        # Маппинг для пользовательских названий
        stem_mapping = {
            'guitar': ['guitar', 'other', 'guitar_clean'],
            'bass': ['bass'],
            'drums': ['drums'],
            'vocals': ['vocals'],
            'other': ['other']
        }

        # Возвращаем только запрошенные дорожки
        result = {}
        for stem in return_stems:
            found = False
            possible_names = stem_mapping.get(stem, [stem])

            for name in possible_names:
                if name in stems_data:
                    result[stem] = {
                        "data": stems_data[name].hex(),
                        "size": len(stems_data[name]),
                        "available": True,
                        "actual_name": name
                    }
                    found = True
                    break

            if not found:
                result[stem] = {"available": False}

        return JSONResponse({
            "success": True,
            "stems": result,
            "available_stems": list(stems_data.keys()),
            "message": f"Разделено на {len(stems_data)} дорожек"
        })

    except Exception as e:
        logger.exception("Ошибка разделения")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка разделения: {str(e)}"
        )


# ============ ОСНОВНОЙ ЭНДПОИНТ ТРАНСКРИПЦИИ ============
@app.post("/api/transcribe")
async def transcribe(
        file: UploadFile = File(...),
        tuning: str = Form("standard"),
        style: str = Form("near"),
        mode: str = Form("lead"),
        max_fret: int = Form(24),
        use_stem_separation: bool = Form(False),
        selected_stem: str = Form("guitar")
):
    """
    Транскрибирует аудио/видео в табулатуру с BPM.
    Поддерживаемые режимы: lead, raw, low_riff_power_chords, clean

    Новые параметры:
    - use_stem_separation: true/false - использовать ли разделение на дорожки
    - selected_stem: guitar/bass/vocals/drums - какую дорожку транскрибировать
    """
    if not file.filename:
        raise HTTPException(400, "Файл не выбран")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Неподдерживаемый формат. Разрешены: {ALLOWED_EXTENSIONS}")

    if max_fret < 12 or max_fret > 30:
        raise HTTPException(400, "max_fret должен быть от 12 до 30")

    from .config import SUPPORTED_MODES
    if mode not in SUPPORTED_MODES:
        raise HTTPException(400, f"Неподдерживаемый режим: {mode}. Доступны: {SUPPORTED_MODES}")

    try:
        content = await file.read()

        # === ЛОГИКА РАЗДЕЛЕНИЯ ===
        if use_stem_separation:
            logger.info(f"Разделяем трек, выбираем дорожку: {selected_stem}")
            stems_data = stem_separator.separate_and_return_audio(
                audio_data=content,
                filename=file.filename
            )

            logger.info(f"Доступные дорожки: {list(stems_data.keys())}")

            # Маппинг для поиска правильной дорожки
            stem_mapping = {
                'guitar': ['guitar', 'other', 'guitar_clean'],
                'bass': ['bass'],
                'drums': ['drums'],
                'vocals': ['vocals'],
                'other': ['other']
            }

            # Ищем дорожку
            possible_names = stem_mapping.get(selected_stem, [selected_stem])
            content = None
            used_stem = None

            for name in possible_names:
                if name in stems_data:
                    content = stems_data[name]
                    used_stem = name
                    logger.info(f"Найдена дорожка: {name}")
                    break

            # Если не нашли, берем первую доступную
            if content is None and stems_data:
                first_key = list(stems_data.keys())[0]
                content = stems_data[first_key]
                used_stem = first_key
                logger.warning(f"Дорожка {selected_stem} не найдена, используем: {first_key}")

            if content is None:
                raise HTTPException(400, "Не удалось найти ни одной дорожки после разделения")

            logger.info(f"Разделение выполнено, используется дорожка: {used_stem}, размер: {len(content)} байт")

        # === ТРАНСКРИПЦИЯ ===
        result = transcribe_file(
            original_filename=file.filename,
            data=content,
            tuning=tuning,
            max_fret=max_fret,
            style=style,
            mode=mode
        )

        # Добавляем информацию о разделении в результат
        if use_stem_separation:
            result["stem_used"] = selected_stem
            result["stem_actual"] = used_stem if 'used_stem' in locals() else None
            result["separation_used"] = True

        return JSONResponse(result)

    except HTTPException:
        raise
    except Exception:
        logger.exception("Ошибка обработки")
        raise HTTPException(
            status_code=500,
            detail=traceback.format_exc()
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


# ============ СТРИМИНГ STEM'ОВ В ZIP ============
@app.post("/api/stream-stems")
async def stream_stems(
        file: UploadFile = File(...),
        model: str = Form("htdemucs")
):
    """
    Возвращает ZIP-архив с разделенными дорожками для скачивания.
    """
    if not file.filename:
        raise HTTPException(400, "Файл не выбран")

    ext = os.path.splitext(file.filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Неподдерживаемый формат. Разрешены: {ALLOWED_EXTENSIONS}")

    try:
        content = await file.read()

        # Разделяем на дорожки
        stems_data = stem_separator.separate_and_return_audio(
            audio_data=content,
            filename=file.filename
        )

        # Создаем ZIP в памяти
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for stem_name, stem_data in stems_data.items():
                # Сохраняем как WAV
                zip_file.writestr(f"{stem_name}.wav", stem_data)

                # Также сохраняем как MP3 для экономии места (опционально)
                # zip_file.writestr(f"{stem_name}.mp3", stem_data)

        zip_buffer.seek(0)

        base_name = os.path.splitext(file.filename)[0]
        return StreamingResponse(
            zip_buffer,
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename={base_name}_stems.zip"
            }
        )

    except Exception as e:
        logger.exception("Ошибка создания ZIP")
        raise HTTPException(
            status_code=500,
            detail=f"Ошибка создания архива: {str(e)}"
        )

# ============ РУЧНОЙ РЕДАКТОР ТАБОВ ============

@app.post("/api/tabs/render")
async def render_tabs(payload: dict):
    """Пересобирает ASCII-таб из отредактированных нот."""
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
    except Exception as e:
        logger.exception("Ошибка экспорта MIDI")
        raise HTTPException(500, f"Ошибка экспорта MIDI: {e}")


@app.post("/api/tabs/save")
async def save_tabs(payload: dict):
    """Сохраняет отредактированный таб на сервере."""
    try:
        result = save_tab_payload(payload)
        return {"success": True, **result}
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