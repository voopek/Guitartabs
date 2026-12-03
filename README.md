# Guitar Tab MVP v0.2

MVP приложения: пользователь загружает аудио/видео с гитарой, backend распознаёт ноты через Spotify Basic Pitch, переводит MIDI-ноты в позиции на грифе и отдаёт простую табулатуру.

В этой версии проект переразбит на модули и добавлен отдельный режим **«Низкие риффы / power chords»**. Он нужен для перегруженной электрогитары, palm-muted партий и повторяющихся низких риффов, где Basic Pitch часто принимает гармоники за реальные высокие ноты.

## Что нового в v0.2

- Новый режим `low_riff_power_chords`.
- Отдельная постобработка для низких риффов:
  - фильтр коротких случайных нот;
  - фильтр слабых velocity-нот;
  - ограничение рабочего регистра для риффов;
  - группировка нот по атаке;
  - удаление вероятных верхних гармоник;
  - сжатие группы до root / fifth / octave для power chords.
- Отдельный алгоритм выбора позиции на грифе для риффов:
  - приоритет струн 6/5/4/3;
  - приоритет ладов 0–12;
  - штраф за лишние скачки по грифу.
- Безопасное скачивание MIDI: API больше не принимает произвольный путь к файлу.
- Frontend получил выбор режима распознавания и скачивание MIDI.
- Добавлены комментарии в коде и базовые unit-тесты для новой логики.

## Режимы распознавания

### `lead`

Обычный режим для мелодий, соло и более чистой гитары. Делает мягкую очистку MIDI, затем выбирает удобную позицию на грифе.

### `low_riff_power_chords`

Режим для низких риффов и power chords. Его стоит включать для metal / punk / rock партий, где правильная табулатура обычно находится на нижних струнах, а программа без фильтров добавляет лишние ноты на `e`, `B`, `G`.

### `raw`

Минимальная обработка. Нужен для отладки, чтобы посмотреть, что примерно выдал Basic Pitch до музыкальной очистки.

## Требования

- Python 3.10 или 3.11
- Node.js 18+
- ffmpeg

Проверка ffmpeg:

```bash
ffmpeg -version
```

## Запуск backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8080
```

Проверка:

```bash
curl http://localhost:8000/health
```

## Запуск frontend

В отдельном терминале:

```bash
cd frontend
npm install
npm run dev
```
""
Открой:

```text
http://localhost:5173
```

## API

### `POST /api/transcribe`

FormData:

```text
file: audio/video file
tuning: standard | drop_d | half_step_down
style: near | low_frets | high_frets
mode: lead | low_riff_power_chords | raw
max_fret: 12..30
```

Пример ответа:

```json
{
  "source_file": "riff.mp3",
  "midi_id": "riff_basic_pitch.mid",
  "tuning": "standard",
  "mode": "low_riff_power_chords",
  "raw_note_count": 180,
  "processed_note_count": 48,
  "note_count": 48,
  "notes": [
    {
      "start": 0.12,
      "end": 0.42,
      "pitch": 40,
      "string": 6,
      "fret": 0,
      "velocity": 80
    }
  ],
  "ascii_tab": "e|...|"
}
```

### `GET /api/download-midi/{midi_id}`

Скачивает сгенерированный MIDI. Принимается только безопасное имя файла, не путь.

## Структура проекта

```text
backend/
  app/
    main.py          FastAPI endpoints, validation
    config.py        paths, constants, allowed file types
    models.py        NoteEvent, TabNote, type aliases
    audio.py         upload saving and ffmpeg conversion
    midi.py          Basic Pitch and MIDI parsing
    processing.py    cleanup pipelines for lead/raw/low riff modes
    power_chords.py  onset grouping and power-chord compression
    guitar.py        tunings and playable positions
    positioning.py   string/fret assignment algorithms
    renderer.py      ASCII tab renderer
    tabs.py          compatibility re-exports for old imports
    transcribe.py    full pipeline orchestration
  tests/
    test_processing.py
  requirements.txt
frontend/
  src/
    App.jsx
    main.jsx
    styles.css
docs/
  test_samples/      text examples used to evaluate low riff behavior
```

## Как работает новый режим low_riff_power_chords

1. Basic Pitch создаёт MIDI из аудио.
2. MIDI превращается в список `NoteEvent`.
3. `processing.process_low_riff_power_chords()` очищает список:
   - выкидывает слишком короткие ноты;
   - убирает слишком слабые события;
   - ограничивает диапазон примерно до риффового регистра;
   - группирует ноты с близким временем атаки;
   - убирает верхние гармоники;
   - оставляет root/fifth/octave, если атака похожа на power chord.
4. `positioning.choose_low_riff_positions()` выбирает струны/лады с приоритетом нижних струн.
5. `renderer.render_ascii_tab()` строит ASCII-табулатуру.

## Тесты

```bash
cd backend
pytest
```

Тесты проверяют, что новый режим удаляет очевидные верхние гармоники и предпочитает нижние струны.

## Что улучшать дальше

1. Добавить BPM/quantization: 1/16, 1/8, триоли.
2. Добавить ручной редактор табов в браузере.
3. Добавить сравнение результата с эталонными txt-файлами.
4. Сделать отдельные профили: clean lead, distorted rhythm, bass-like riff.
5. Добавить source separation для полного микса.
6. Добавить экспорт MusicXML / Guitar Pro / PDF.
