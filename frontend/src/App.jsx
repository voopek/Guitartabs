import React, { useMemo, useState, useEffect } from 'react';

import TabEditor, { TUNING_MAP } from './TabEditor.jsx';
import StemPanel from './StemPanel.jsx';
import { useTabPersistence } from './useTabPersistence.js';

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

function noteName(midi) {
  const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  return `${names[midi % 12]}${Math.floor(midi / 12) - 1}`;
}

function App() {
  const [file, setFile] = useState(null);
  const [tuning, setTuning] = useState('standard');
  const [style, setStyle] = useState('near');
  const [mode, setMode] = useState('lead');
  const [maxFret, setMaxFret] = useState(24);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // ============ ДОПОЛНИТЕЛЬНЫЕ НАСТРОЙКИ РАСПОЗНАВАНИЯ ============
  const [onsetThreshold, setOnsetThreshold] = useState(0.5);
  const [frameThreshold, setFrameThreshold] = useState(0.3);
  // basic_pitch - аккорды и арпеджио; pyin - одна мелодия / рифф (точнее для одиночных нот)
  const [engine, setEngine] = useState('basic_pitch');
  const [minNote, setMinNote] = useState(0.08);
  // onset - ноты по щипкам (рекомендуется); pitch - по смене высоты (прежний способ)
  const [segmentation, setSegmentation] = useState('onset');
  // подстройка строя записи, срез гула, нормализация громкости перед распознаванием
  const [preprocess, setPreprocess] = useState(true);
  // длинные ноты делить на повторные удары по сетке темпа (для риффов восьмыми)
  const [splitToGrid, setSplitToGrid] = useState(false);

  // ============ BPM ============
  // bpmOverride - темп, исправленный вручную (кнопки ÷2 / ×2). null = берём найденный.
  const [bpmOverride, setBpmOverride] = useState(null);
  const [useBpmGrid, setUseBpmGrid] = useState(false);

  // ============ СОСТОЯНИЯ РЕДАКТОРА ============
  const [editMode, setEditMode] = useState(false);
  const [editedNotes, setEditedNotes] = useState(null);
  const [savedTabId, setSavedTabId] = useState(null);
  const { saveDraft, loadDraft } = useTabPersistence();

  // ============ СОСТОЯНИЯ ДЛЯ STEM SEPARATION ============
  // Само разделение и плеер живут в StemPanel; здесь только то, что нужно для распознавания
  const [useSeparation, setUseSeparation] = useState(false);
  const [separationModel, setSeparationModel] = useState('htdemucs');
  const [separationQuality, setSeparationQuality] = useState('fast');
  const [selectedStem, setSelectedStem] = useState('guitar');
  const [stemJob, setStemJob] = useState(null); // id готового задания разделения на сервере

  const canSubmit = useMemo(() => file && !loading, [file, loading]);

  // ============ BPM: ПРОИЗВОДНЫЕ ЗНАЧЕНИЯ ============
  const detectedBpm = result?.bpm?.bpm ?? null;
  const effectiveBpm = bpmOverride ?? detectedBpm;

  // Сдвиг сетки зависит от темпа: берём время первой найденной доли
  // и считаем его остаток внутри периода текущего темпа.
  function gridOffset(bpm) {
    if (!bpm) return 0;
    const firstBeat = result?.bpm?.peaks?.[0] ?? result?.bpm?.offset ?? 0;
    return firstBeat % (60 / bpm);
  }

  // ============ ЗАГРУЗКА ЧЕРНОВИКА ИЗ LOCALSTORAGE ============
  useEffect(() => {
    const draft = loadDraft();
    if (draft && Array.isArray(draft.notes) && draft.notes.length > 0) {
      setEditedNotes(draft.notes);
      console.log('Черновик загружен из localStorage:', draft.notes.length, 'нот');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ============ АВТОСОХРАНЕНИЕ В LOCALSTORAGE ============
  useEffect(() => {
    if (editedNotes && result) {
      saveDraft({
        source_file: result.source_file,
        tuning: result.tuning,
        mode: result.mode,
        bpm: effectiveBpm,
        notes: editedNotes,
      });
    }
  }, [editedNotes, result, effectiveBpm, saveDraft]);

  // ============ ОСНОВНАЯ ФУНКЦИЯ ТРАНСКРИПЦИИ ============
  async function submit(e) {
    e.preventDefault();
    if (!file) return;

    setLoading(true);
    setError('');
    setResult(null);
    // Сбрасываем состояние редактора и темпа при новой транскрипции
    setEditMode(false);
    setEditedNotes(null);
    setSavedTabId(null);
    setBpmOverride(null);
    setUseBpmGrid(false);

    const form = new FormData();

    // Если дорожка уже выделена, отправляем только id задания: файл не грузится повторно,
    // разделение заново не запускается. Иначе сервер сам разделит (с кешем) или возьмёт файл целиком.
    if (useSeparation && stemJob) {
      form.append('stem_job', stemJob);
    } else {
      form.append('file', file);
    }

    form.append('tuning', tuning);
    form.append('style', style);
    form.append('mode', mode);
    form.append('max_fret', String(maxFret));
    form.append('use_stem_separation', String(useSeparation && !stemJob));
    form.append('selected_stem', selectedStem);
    form.append('separation_model', separationModel);
    form.append('separation_quality', separationQuality);
    form.append('onset_threshold', String(onsetThreshold));
    form.append('frame_threshold', String(frameThreshold));
    form.append('engine', engine);
    form.append('min_note', String(minNote));
    form.append('segmentation', segmentation);
    form.append('preprocess', String(preprocess));
    form.append('split_to_grid', String(splitToGrid));

    try {
      const response = await fetch(`${API_URL}/api/transcribe`, {
        method: 'POST',
        body: form,
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || 'Ошибка обработки файла');
      }
      setResult(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  function downloadTxt() {
    if (!result?.ascii_tab) return;
    const blob = new Blob([result.ascii_tab], {
      type: 'text/plain;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'tab.txt';
    link.click();
    URL.revokeObjectURL(url);
  }

  // ============ ПЕРЕРИСОВКА ТАБА ПРИ СМЕНЕ ТЕМПА / СЕТКИ ============
  async function rerenderAscii(bpm, grid) {
    if (!result) return;
    setError('');
    try {
      const res = await fetch(`${API_URL}/api/tabs/render`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          notes: editedNotes || result.notes,
          tuning: result.tuning,
          bpm,
          use_bpm_grid: grid,
          offset: gridOffset(bpm),
          // для риффов раньше использовался шаг 0.125; undefined в JSON просто пропадает
          step: result.mode === 'low_riff_power_chords' ? 0.125 : undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Ошибка рендера');
      setResult(prev => ({ ...prev, ascii_tab: data.ascii_tab }));
    } catch (err) {
      setError(err.message);
    }
  }

  function changeBpm(newBpm) {
    const value = Math.round(Math.min(400, Math.max(30, newBpm)) * 10) / 10;
    setBpmOverride(value);
    if (useBpmGrid) rerenderAscii(value, true);
  }

  function resetBpm() {
    setBpmOverride(null);
    if (useBpmGrid) rerenderAscii(detectedBpm, true);
  }

  function toggleBpmGrid(checked) {
    setUseBpmGrid(checked);
    rerenderAscii(effectiveBpm, checked);
  }

  // ============ СОХРАНЕНИЕ ОТРЕДАКТИРОВАННЫХ ТАБОВ ============
  async function handleSaveTabs(notes, bpm, step) {
    // 1. Пересобираем ASCII на бэке
    const renderRes = await fetch(`${API_URL}/api/tabs/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        notes,
        step,
        tuning: result.tuning,
        bpm: effectiveBpm,
        use_bpm_grid: useBpmGrid,
        offset: gridOffset(effectiveBpm),
      }),
    });
    if (!renderRes.ok) {
      const err = await renderRes.json().catch(() => ({}));
      throw new Error(err.detail || 'Ошибка рендера');
    }
    const { ascii_tab } = await renderRes.json();

    // 2. Сохраняем на сервере
    const saveRes = await fetch(`${API_URL}/api/tabs/save`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        id: savedTabId,
        source_file: result.source_file,
        tuning: result.tuning,
        mode: result.mode,
        max_fret: result.max_fret,
        bpm,
        step,
        use_bpm_grid: useBpmGrid,
        offset: gridOffset(effectiveBpm),
        notes,
      }),
    });
    const saveData = await saveRes.json();
    if (!saveRes.ok) {
      throw new Error(saveData.detail || 'Ошибка сохранения');
    }
    setSavedTabId(saveData.id);

    // 3. Обновляем результат и локальный state
    setResult(prev => ({ ...prev, ascii_tab, notes }));
    setEditedNotes(notes);
  }

  // ============ ЭКСПОРТ MIDI ИЗ РЕДАКТОРА ============
  async function handleExportMidi(notes, bpm) {
    const res = await fetch(`${API_URL}/api/tabs/export-midi`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ notes, tuning: result.tuning, bpm }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || 'Ошибка экспорта MIDI');
    }
    window.location.href = `${API_URL}/api/download-midi/${data.midi_id}`;
  }

  return (
    <main className="page">
      <section className="hero">
        <p className="badge">MVP</p>
        <h1>Audio → Guitar Tabs</h1>
        <p>
          Загрузи WAV/MP3/MP4 с электрогитарой. Приложение распознаёт ноты,
          очищает MIDI от шумов и строит простую табулатуру. Для перегруженных
          низких риффов включи режим Power chords / low riffs.
        </p>
      </section>

      <form className="card" onSubmit={submit}>
        <label>
          Файл аудио или видео
          <input
            type="file"
            accept="audio/*,video/*,.wav,.mp3,.m4a,.flac,.ogg,.mp4,.mov,.webm"
            onChange={(e) => {
              setFile(e.target.files?.[0] || null);
              setStemJob(null);
              setResult(null);
              setError('');
              setEditMode(false);
              setEditedNotes(null);
              setSavedTabId(null);
              setBpmOverride(null);
              setUseBpmGrid(false);
            }}
          />
        </label>

        <div className="grid">
          <label>
            Строй
            <select value={tuning} onChange={(e) => setTuning(e.target.value)}>
              <option value="standard">Standard EADGBE</option>
              <option value="drop_d">Drop D</option>
              <option value="half_step_down">Half-step down</option>
              <option value="full_step_down">Full-step down (D standard)</option>
              <option value="drop_c">Drop C</option>
            </select>
          </label>

          <label>
            Режим распознавания
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="lead">Lead / обычная гитара</option>
              <option value="clean">Clean / акустика / fingerstyle</option>
              <option value="low_riff_power_chords">
                Низкие риффы / power chords
              </option>
              <option value="raw">Raw MIDI для отладки</option>
            </select>
          </label>

          <label>
            Стиль аппликатуры
            <select value={style} onChange={(e) => setStyle(e.target.value)}>
              <option value="near">Ближе к предыдущей ноте</option>
              <option value="low_frets">Ниже по ладам</option>
              <option value="high_frets">Выше по ладам</option>
              <option value="one_string">Держаться одной струны (риффы)</option>
            </select>
          </label>

          <label>
            Максимальный лад
            <input
              type="number"
              min="12"
              max="30"
              value={maxFret}
              onChange={(e) => setMaxFret(Number(e.target.value))}
            />
          </label>

          <label>
            Движок распознавания
            <select value={engine} onChange={(e) => setEngine(e.target.value)}>
              <option value="basic_pitch">Basic Pitch (аккорды, арпеджио)</option>
              <option value="pyin">pYIN (одна мелодия / рифф)</option>
            </select>
          </label>
        </div>

        {engine === 'pyin' && (
          <p className="hint">
            💡 pYIN находит одну ноту за раз: хорош для риффов и соло на чистой
            дорожке гитары, но аккорды и арпеджио не передаст.
          </p>
        )}

        {/* ============ ЧУВСТВИТЕЛЬНОСТЬ РАСПОЗНАВАНИЯ ============ */}
        <details className="advanced">
          <summary>⚙️ Чувствительность распознавания</summary>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '8px 0' }}>
            <input
              type="checkbox"
              checked={preprocess}
              onChange={(e) => setPreprocess(e.target.checked)}
            />
            Подготовить аудио (подстроить строй записи, убрать гул, выровнять громкость)
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '8px 0' }}>
            <input
              type="checkbox"
              checked={splitToGrid}
              onChange={(e) => setSplitToGrid(e.target.checked)}
            />
            Делить длинные ноты на удары по сетке темпа (для ровных риффов восьмыми)
          </label>
          <div className="grid">
            {engine === 'pyin' && (
              <label>
                Как делить на ноты
                <select value={segmentation} onChange={(e) => setSegmentation(e.target.value)}>
                  <option value="onset">По щипкам (рекомендуется)</option>
                  <option value="pitch">По смене высоты (прежний способ)</option>
                </select>
              </label>
            )}

            {engine === 'pyin' && (
              <label>
                Минимальная длина ноты: {minNote.toFixed(2)} с
                <input
                  type="range"
                  min="0.03"
                  max="0.4"
                  step="0.01"
                  value={minNote}
                  onChange={(e) => setMinNote(Number(e.target.value))}
                />
                <small className="muted">
                  Короче: ловит быстрые ноты, но больше шума. Длиннее: чище, но
                  быстрые пассажи пропадают.
                </small>
              </label>
            )}

            {engine === 'basic_pitch' && (
            <label>
              Порог начала ноты: {onsetThreshold.toFixed(2)}
              <input
                type="range"
                min="0.2"
                max="0.9"
                step="0.05"
                value={onsetThreshold}
                onChange={(e) => setOnsetThreshold(Number(e.target.value))}
              />
              <small className="muted">
                Выше: меньше лишних нот. Ниже: ловит тихие ноты.
              </small>
            </label>
            )}

            {engine === 'basic_pitch' && (
            <label>
              Порог звучания: {frameThreshold.toFixed(2)}
              <input
                type="range"
                min="0.1"
                max="0.7"
                step="0.05"
                value={frameThreshold}
                onChange={(e) => setFrameThreshold(Number(e.target.value))}
              />
              <small className="muted">
                Выше: ноты короче и чище. Ниже: ноты тянутся дольше.
              </small>
            </label>
            )}
          </div>
        </details>

        {/* ============ РАЗДЕЛЕНИЕ НА ДОРОЖКИ ============ */}
        <div className="stem-separation">
          <label className="stem-checkbox">
            <input
              type="checkbox"
              checked={useSeparation}
              onChange={(e) => {
                setUseSeparation(e.target.checked);
                if (!e.target.checked) setStemJob(null);
              }}
            />
            <span>🎛️ Разделить на дорожки (убирает ударные/вокал)</span>
          </label>

          {useSeparation && (
            <StemPanel
              key={file ? `${file.name}-${file.size}-${file.lastModified}` : 'no-file'}
              file={file}
              apiUrl={API_URL}
              model={separationModel}
              onModelChange={setSeparationModel}
              quality={separationQuality}
              onQualityChange={setSeparationQuality}
              selectedStem={selectedStem}
              onSelectStem={setSelectedStem}
              onJobChange={(job) => setStemJob(job ? job.job_id : null)}
            />
          )}
        </div>

        <button disabled={!canSubmit} className="btn-submit">
          {loading ? '⏳ Обрабатываю...' : '🎵 Сделать табы'}
        </button>

        {error && <div className="error">{error}</div>}
      </form>

      {result && (
        <section className="card result">
          <div className="resultHeader">
            <div>
              <h2>Результат</h2>
              {result.separation_used && (
                <p className="stem-used">
                  🎯 Дорожка: {result.stem_used || 'гитара'}
                </p>
              )}
              <p>
                {result.note_count} нот · строй: {result.tuning} · режим:{' '}
                {result.mode}
              </p>
              <p className="muted">
                Raw MIDI: {result.raw_note_count} · после фильтров:{' '}
                {result.processed_note_count}
              </p>
              {result.preprocess?.applied && (
                <p className="muted">
                  Подготовка аудио: строй записи{' '}
                  {result.preprocess.tuning_cents > 0 ? '+' : ''}
                  {Math.round(result.preprocess.tuning_cents)} центов
                  {Math.abs(result.preprocess.tuning_cents) >= 10 ? ' (скорректирован)' : ' (в норме)'}
                  , усиление {Math.round(result.preprocess.gain_db)} дБ
                </p>
              )}

              {/* ============ ТЕМП ============ */}
              <div
                className="bpm-row"
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  gap: 8,
                  margin: '8px 0',
                }}
              >
                <strong>
                  🥁 Темп: {effectiveBpm ? `${effectiveBpm} BPM` : 'не определён'}
                </strong>

                {result.bpm?.confidence != null && effectiveBpm && !bpmOverride && (
                  <span className="muted">
                    (уверенность {Math.round(result.bpm.confidence)}%)
                  </span>
                )}
                {bpmOverride && (
                  <span className="muted">
                    (исправлено вручную, найдено: {detectedBpm})
                  </span>
                )}

                {effectiveBpm && (
                  <>
                    <button type="button" onClick={() => changeBpm(effectiveBpm / 2)}>
                      ÷2
                    </button>
                    <button type="button" onClick={() => changeBpm(effectiveBpm * 2)}>
                      ×2
                    </button>
                    {bpmOverride && (
                      <button type="button" onClick={resetBpm}>
                        Сбросить
                      </button>
                    )}
                    <label style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                      <input
                        type="checkbox"
                        checked={useBpmGrid}
                        onChange={(e) => toggleBpmGrid(e.target.checked)}
                      />
                      Сетка по BPM (такты)
                    </label>
                  </>
                )}

                {!effectiveBpm && result.bpm?.message && (
                  <span className="muted">{result.bpm.message}</span>
                )}
              </div>
            </div>
            <div className="actions">
              {result.midi_id && (
                <a
                  className="buttonLink"
                  href={`${API_URL}/api/download-midi/${result.midi_id}`}
                >
                  Скачать MIDI
                </a>
              )}
              <button type="button" onClick={downloadTxt}>
                Скачать TXT
              </button>
              <button
                type="button"
                onClick={() => setEditMode(v => !v)}
                className={editMode ? 'btn-active' : ''}
              >
                {editMode ? '👁 Просмотр' : '✏️ Редактировать'}
              </button>
            </div>
          </div>

          <h3>Табулатура</h3>
          {editMode ? (
            <TabEditor
              initialNotes={editedNotes || result.notes}
              tuningName={result.tuning}
              bpm={effectiveBpm ?? 120}
              onSave={handleSaveTabs}
              onExportMidi={handleExportMidi}
              onNotesChange={setEditedNotes}
            />
          ) : (
            <pre className="tab">{result.ascii_tab || 'Ноты не найдены'}</pre>
          )}

          <h3>Ноты</h3>
          <div className="tableWrap">
            <table>
              <thead>
                <tr>
                  <th>Время</th>
                  <th>Нота</th>
                  <th>Струна</th>
                  <th>Лад</th>
                  <th>Длительность</th>
                </tr>
              </thead>
              <tbody>
                {(editedNotes || result.notes).slice(0, 300).map((n, i) => (
                  <tr key={`${n.start}-${n.pitch}-${i}`}>
                    <td>{n.start.toFixed(2)}s</td>
                    <td>{noteName(n.pitch)}</td>
                    <td>{n.string}</td>
                    <td>{n.fret}</td>
                    <td>{(n.end - n.start).toFixed(2)}s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  );
}

export default App;