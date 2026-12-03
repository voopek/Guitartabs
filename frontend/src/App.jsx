import React, { useMemo, useState, useRef, useEffect } from 'react';
import WaveSurfer from 'wavesurfer.js';

import TabEditor, { TUNING_MAP } from './TabEditor.jsx';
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

  // ============ СОСТОЯНИЯ РЕДАКТОРА ============
  const [editMode, setEditMode] = useState(false);
  const [editedNotes, setEditedNotes] = useState(null);
  const [savedTabId, setSavedTabId] = useState(null);
  const { saveDraft, loadDraft } = useTabPersistence();

  // ============ СОСТОЯНИЯ ДЛЯ STEM SEPARATION ============
  const [useSeparation, setUseSeparation] = useState(false);
  const [selectedStem, setSelectedStem] = useState('guitar');
  const [stemsData, setStemsData] = useState(null);
  const [isSeparating, setIsSeparating] = useState(false);
  const [playingStem, setPlayingStem] = useState(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [isPlayerReady, setIsPlayerReady] = useState(false);

  // Refs для WaveSurfer
  const containerRef = useRef(null);
  const wavesurferRef = useRef(null);
  const audioUrlRef = useRef(null);

  const canSubmit = useMemo(() => file && !loading, [file, loading]);

  // ============ ИНИЦИАЛИЗАЦИЯ WAVESURFER ============
  useEffect(() => {
    const initWaveSurfer = () => {
      if (!containerRef.current) {
        console.log('Контейнер еще не готов');
        return false;
      }

      if (wavesurferRef.current) {
        console.log('WaveSurfer уже инициализирован');
        return true;
      }

      try {
        console.log('Создаем WaveSurfer...');

        wavesurferRef.current = WaveSurfer.create({
          container: containerRef.current,
          waveColor: '#4a7aa7',
          progressColor: '#2d7d46',
          cursorColor: '#c62828',
          barWidth: 2,
          barGap: 1,
          barRadius: 3,
          cursorWidth: 2,
          height: 80,
          normalize: true,
          responsive: true,
          fillParent: true,
        });

        wavesurferRef.current.on('ready', () => {
          console.log('WaveSurfer готов');
          setIsPlayerReady(true);
          setDuration(wavesurferRef.current.getDuration());
        });

        wavesurferRef.current.on('audioprocess', () => {
          setCurrentTime(wavesurferRef.current.getCurrentTime());
        });

        wavesurferRef.current.on('play', () => setIsPlaying(true));
        wavesurferRef.current.on('pause', () => setIsPlaying(false));
        wavesurferRef.current.on('finish', () => {
          setIsPlaying(false);
          setPlayingStem(null);
        });
        wavesurferRef.current.on('error', (err) => {
          console.error('WaveSurfer error:', err);
          setError('Ошибка воспроизведения');
          setIsPlayerReady(false);
        });

        console.log('WaveSurfer инициализирован успешно');
        return true;
      } catch (err) {
        console.error('Ошибка инициализации WaveSurfer:', err);
        setError('Ошибка инициализации плеера');
        return false;
      }
    };

    const initResult = initWaveSurfer();

    if (!initResult) {
      const timer = setTimeout(() => {
        console.log('Повторная попытка инициализации...');
        initWaveSurfer();
      }, 500);
      return () => clearTimeout(timer);
    }

    return () => {
      if (wavesurferRef.current) {
        try {
          wavesurferRef.current.destroy();
        } catch (e) {
          console.error('Ошибка при уничтожении WaveSurfer:', e);
        }
        wavesurferRef.current = null;
        setIsPlayerReady(false);
      }
      if (audioUrlRef.current) {
        URL.revokeObjectURL(audioUrlRef.current);
        audioUrlRef.current = null;
      }
    };
  }, []);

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
        bpm: result.bpm?.bpm,
        notes: editedNotes,
      });
    }
  }, [editedNotes, result, saveDraft]);

  // ============ ФУНКЦИЯ ДЛЯ ЗАГРУЗКИ АУДИО В ПЛЕЕР ============
  function loadAudioToPlayer(audioDataHex, stemName) {
    if (!audioDataHex) {
      setError('Нет данных для воспроизведения');
      return;
    }

    if (!wavesurferRef.current) {
      console.error('WaveSurfer не инициализирован');
      try {
        if (containerRef.current) {
          wavesurferRef.current = WaveSurfer.create({
            container: containerRef.current,
            waveColor: '#4a7aa7',
            progressColor: '#2d7d46',
            cursorColor: '#c62828',
            barWidth: 2,
            barGap: 1,
            barRadius: 3,
            cursorWidth: 2,
            height: 80,
            normalize: true,
            responsive: true,
            fillParent: true,
          });
          setIsPlayerReady(true);
        } else {
          setError('Плеер еще не готов, попробуйте позже');
          return;
        }
      } catch (err) {
        setError('Ошибка инициализации плеера');
        return;
      }
    }

    try {
      if (wavesurferRef.current.isPlaying()) {
        wavesurferRef.current.stop();
      }

      const bytes = new Uint8Array(
        audioDataHex.match(/.{1,2}/g).map(byte => parseInt(byte, 16))
      );
      const blob = new Blob([bytes.buffer], { type: 'audio/wav' });
      const url = URL.createObjectURL(blob);

      if (audioUrlRef.current) {
        URL.revokeObjectURL(audioUrlRef.current);
      }
      audioUrlRef.current = url;

      wavesurferRef.current.load(url);
      setPlayingStem(stemName);
      setCurrentTime(0);
      setIsPlaying(false);
    } catch (err) {
      console.error('Load error:', err);
      setError(`Ошибка загрузки: ${err.message}`);
    }
  }

  // ============ УПРАВЛЕНИЕ ВОСПРОИЗВЕДЕНИЕМ ============
  function togglePlay() {
    if (!wavesurferRef.current) {
      setError('Плеер не готов');
      return;
    }
    try {
      if (wavesurferRef.current.isPlaying()) {
        wavesurferRef.current.pause();
      } else {
        wavesurferRef.current.play();
      }
    } catch (err) {
      console.error('Play error:', err);
      setError(`Ошибка воспроизведения: ${err.message}`);
    }
  }

  function stopPlay() {
    if (wavesurferRef.current) {
      try {
        wavesurferRef.current.stop();
      } catch (e) {
        console.error('Stop error:', e);
      }
    }
    setPlayingStem(null);
    setIsPlaying(false);
    setCurrentTime(0);
  }

  function handleVolumeChange(e) {
    const val = parseFloat(e.target.value);
    setVolume(val);
    if (wavesurferRef.current) {
      try {
        wavesurferRef.current.setVolume(val);
      } catch (err) {
        console.error('Volume error:', err);
      }
    }
  }

  function handleRateChange(e) {
    const val = parseFloat(e.target.value);
    setPlaybackRate(val);
    if (wavesurferRef.current) {
      try {
        wavesurferRef.current.setPlaybackRate(val);
      } catch (err) {
        console.error('Rate error:', err);
      }
    }
  }

  function formatTime(time) {
    if (!time || isNaN(time)) return '0:00';
    const minutes = Math.floor(time / 60);
    const seconds = Math.floor(time % 60);
    return `${minutes}:${seconds.toString().padStart(2, '0')}`;
  }

  // ============ ФУНКЦИЯ ДЛЯ РАЗДЕЛЕНИЯ ============
  async function separateStems() {
    if (!file) {
      setError('Сначала выберите файл');
      return;
    }

    setIsSeparating(true);
    setError('');
    setStemsData(null);

    const form = new FormData();
    form.append('file', file);
    form.append('model', 'htdemucs');

    try {
      const response = await fetch(`${API_URL}/api/separate`, {
        method: 'POST',
        body: form,
      });

      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || 'Ошибка разделения');
      }

      setStemsData(data.stems);

      if (data.stems) {
        let firstStem = null;
        if (data.stems.guitar && data.stems.guitar.available) {
          firstStem = 'guitar';
          setSelectedStem('guitar');
        } else {
          const available = Object.keys(data.stems).find(
            key => data.stems[key].available
          );
          if (available) {
            firstStem = available;
            setSelectedStem(available);
          }
        }

        if (firstStem && data.stems[firstStem]) {
          const waitForPlayer = () => {
            if (wavesurferRef.current) {
              loadAudioToPlayer(data.stems[firstStem].data, firstStem);
            } else {
              setTimeout(waitForPlayer, 100);
            }
          };
          waitForPlayer();
        }
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setIsSeparating(false);
    }
  }

  // ============ ЗАГРУЗКА ВЫБРАННОЙ ДОРОЖКИ ============
  function loadSelectedStem(stemName) {
    if (!stemsData || !stemsData[stemName] || !stemsData[stemName].available) {
      setError(`Дорожка "${stemName}" не найдена`);
      return;
    }
    setSelectedStem(stemName);
    loadAudioToPlayer(stemsData[stemName].data, stemName);
  }

  // ============ ОСНОВНАЯ ФУНКЦИЯ ТРАНСКРИПЦИИ ============
  async function submit(e) {
    e.preventDefault();
    if (!file) return;

    setLoading(true);
    setError('');
    setResult(null);
    // Сбрасываем состояние редактора при новой транскрипции
    setEditMode(false);
    setEditedNotes(null);
    setSavedTabId(null);

    const form = new FormData();

    if (useSeparation && stemsData) {
      if (stemsData[selectedStem] && stemsData[selectedStem].available) {
        const stemHex = stemsData[selectedStem].data;
        const bytes = new Uint8Array(
          stemHex.match(/.{1,2}/g).map(byte => parseInt(byte, 16))
        );
        const stemFile = new File([bytes.buffer], `stem_${selectedStem}.wav`, {
          type: 'audio/wav',
        });
        form.append('file', stemFile);
        form.append('stem_used', selectedStem);
      } else {
        setError(`Дорожка "${selectedStem}" не найдена`);
        setLoading(false);
        return;
      }
    } else {
      form.append('file', file);
    }

    form.append('tuning', tuning);
    form.append('style', style);
    form.append('mode', mode);
    form.append('max_fret', String(maxFret));
    form.append('use_stem_separation', String(useSeparation));
    form.append('selected_stem', selectedStem);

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

  // ============ СОХРАНЕНИЕ ОТРЕДАКТИРОВАННЫХ ТАБОВ ============
  async function handleSaveTabs(notes, bpm, step) {
    // 1. Пересобираем ASCII на бэке
    const renderRes = await fetch(`${API_URL}/api/tabs/render`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ notes, step }),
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

  // ============ КОМПОНЕНТ ПОЛНОЦЕННОГО ПЛЕЕРА ============
  function StemPlayer({ stems }) {
    if (!stems) return null;

    const availableStems = Object.keys(stems).filter(key => stems[key].available);
    if (availableStems.length === 0)
      return <p className="hint">Нет доступных дорожек</p>;

    const stemLabels = {
      guitar: '🎸 Гитара',
      guitar_clean: '🎸 Гитара (очищенная)',
      bass: '🎸 Бас',
      vocals: '🎤 Вокал',
      drums: '🥁 Ударные',
      other: '🔊 Другие инструменты',
    };

    return (
      <div className="stem-player-full">
        <h4>🎧 Плеер дорожек</h4>

        <div className="stem-list">
          {availableStems.map(stemName => {
            const stem = stems[stemName];
            const isActive = playingStem === stemName;
            const sizeMB = (stem.size / 1024 / 1024).toFixed(2);
            const label =
              stemLabels[stemName] ||
              stemName.charAt(0).toUpperCase() + stemName.slice(1);

            return (
              <button
                key={stemName}
                onClick={() => loadSelectedStem(stemName)}
                className={`stem-button ${isActive ? 'active' : ''} ${
                  selectedStem === stemName ? 'selected' : ''
                }`}
              >
                <span className="stem-label">{label}</span>
                <span className="stem-size">{sizeMB} MB</span>
                {isActive && <span className="stem-indicator">▶️</span>}
                {selectedStem === stemName && !isActive && (
                  <span className="stem-indicator">🎯</span>
                )}
              </button>
            );
          })}
        </div>

        <div className="player-widget">
          <div className="waveform-container" ref={containerRef}></div>

          <div className="player-controls">
            <div className="controls-row">
              <button
                onClick={togglePlay}
                className="btn-play-main"
                disabled={!playingStem || !isPlayerReady}
              >
                {isPlaying ? '⏸️ Пауза' : '▶️ Воспроизвести'}
              </button>

              <button
                onClick={stopPlay}
                className="btn-stop"
                disabled={!playingStem}
              >
                ⏹️ Стоп
              </button>

              <span className="time-display">
                {formatTime(currentTime)} / {formatTime(duration)}
              </span>
            </div>

            <div className="controls-row">
              <div className="control-group">
                <label>🔊 Громкость</label>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.01"
                  value={volume}
                  onChange={handleVolumeChange}
                  className="slider"
                />
                <span className="value-display">
                  {Math.round(volume * 100)}%
                </span>
              </div>

              <div className="control-group">
                <label>⚡ Скорость</label>
                <input
                  type="range"
                  min="0.5"
                  max="2"
                  step="0.05"
                  value={playbackRate}
                  onChange={handleRateChange}
                  className="slider"
                />
                <span className="value-display">
                  {playbackRate.toFixed(2)}x
                </span>
              </div>
            </div>

            {playingStem && (
              <div className="stem-info">
                <span className="stem-name-display">
                  {stemLabels[playingStem] || playingStem}
                </span>
                <span className="stem-status">
                  {isPlaying ? '▶️ Воспроизведение' : '⏸️ Пауза'}
                </span>
              </div>
            )}

            {!isPlayerReady && (
              <div className="player-loading">⏳ Инициализация плеера...</div>
            )}
          </div>
        </div>
      </div>
    );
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
              setStemsData(null);
              setResult(null);
              setError('');
              setEditMode(false);
              setEditedNotes(null);
              setSavedTabId(null);
              stopPlay();
              setPlayingStem(null);
              setIsPlaying(false);
              setCurrentTime(0);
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
        </div>

        {/* ============ STEM SEPARATION UI ============ */}
        <div className="stem-separation">
          <label className="stem-checkbox">
            <input
              type="checkbox"
              checked={useSeparation}
              onChange={(e) => {
                setUseSeparation(e.target.checked);
                if (!e.target.checked) {
                  setStemsData(null);
                  stopPlay();
                  setPlayingStem(null);
                }
              }}
            />
            <span>🎛️ Разделить на дорожки (убирает ударные/вокал)</span>
          </label>

          {useSeparation && (
            <div className="stem-controls">
              <button
                type="button"
                onClick={separateStems}
                className="btn-separate"
                disabled={isSeparating || !file}
              >
                {isSeparating ? '⏳ Разделение...' : '🔪 Разделить трек'}
              </button>

              {stemsData && <StemPlayer stems={stemsData} />}

              {!stemsData && !isSeparating && file && (
                <p className="hint">
                  💡 Нажмите "Разделить трек" чтобы выделить инструменты
                </p>
              )}

              {!file && !isSeparating && (
                <p className="hint">⚠️ Сначала выберите аудио/видео файл</p>
              )}
            </div>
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
              bpm={result.bpm?.bpm ?? 120}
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