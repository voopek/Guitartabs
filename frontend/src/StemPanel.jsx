import React, { useEffect, useRef, useState } from 'react';
import WaveSurfer from 'wavesurfer.js';

const STEM_LABELS = {
  guitar: '🎸 Гитара',
  bass: '🎸 Бас',
  vocals: '🎤 Вокал',
  drums: '🥁 Ударные',
  piano: '🎹 Пианино',
  other: '🔊 Другие инструменты (в обычных моделях тут гитара)',
};
const STEM_ORDER = ['guitar', 'other', 'piano', 'bass', 'vocals', 'drums'];

function formatTime(time) {
  if (!time || Number.isNaN(time)) return '0:00';
  const m = Math.floor(time / 60);
  const s = Math.floor(time % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

/**
 * Разделение трека на дорожки: запуск, ожидание, прослушивание, выбор дорожки для табов, скачивание.
 *
 * Сервер делает разделение в фоне; дорожки лежат файлами и отдаются по ссылкам (в браузер не
 * грузится гигантский JSON). Компонент создаётся заново при смене файла (key у родителя).
 */
export default function StemPanel({
  file,
  apiUrl,
  model,
  onModelChange,
  quality,
  onQualityChange,
  selectedStem,
  onSelectStem,
  onJobChange,
}) {
  const [job, setJob] = useState(null); // ответ сервера: job_id, status, stems{name:{url,size}}, ...
  const [status, setStatus] = useState('idle'); // idle | running | done | error
  const [error, setError] = useState('');
  const [elapsed, setElapsed] = useState(0);

  const [listening, setListening] = useState(null); // какую дорожку слушаем
  const [isPlaying, setIsPlaying] = useState(false);
  const [isReady, setIsReady] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [rate, setRate] = useState(1);

  const containerRef = useRef(null);
  const waveRef = useRef(null);
  const startedAtRef = useRef(0);
  // Колбэки родителя держим в ref: иначе эффекты перезапускались бы на каждый его рендер
  const cbRef = useRef({ onJobChange, onSelectStem });
  cbRef.current = { onJobChange, onSelectStem };

  // ---------- запуск и опрос ----------
  async function start() {
    if (!file) return;
    stopPlayback();
    setStatus('running');
    setError('');
    setJob(null);
    setListening(null);
    cbRef.current.onJobChange?.(null);
    startedAtRef.current = Date.now();
    setElapsed(0);

    const form = new FormData();
    form.append('file', file);
    form.append('model', model);
    form.append('quality', quality);
    try {
      const res = await fetch(`${apiUrl}/api/separate`, { method: 'POST', body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Ошибка разделения');
      setJob(data);
    } catch (err) {
      setStatus('error');
      setError(err.message);
    }
  }

  // Пока задание идёт: опрашиваем сервер и тикаем таймер
  useEffect(() => {
    if (!job || status !== 'running') return undefined;
    let cancelled = false;
    const tick = setInterval(() => setElapsed((Date.now() - startedAtRef.current) / 1000), 500);

    async function poll() {
      try {
        const res = await fetch(`${apiUrl}/api/separate/${job.job_id}`);
        const data = await res.json();
        if (cancelled) return;
        if (!res.ok) throw new Error(data.detail || 'Не удалось получить статус');
        if (data.status === 'done') {
          setJob(data);
          setStatus('done');
          const names = Object.keys(data.stems);
          // Для табов по умолчанию: настоящая гитара, а если её нет, то «other»
          const preferred = names.includes('guitar') ? 'guitar' : names.includes('other') ? 'other' : names[0];
          cbRef.current.onSelectStem?.(preferred);
          cbRef.current.onJobChange?.(data);
        } else if (data.status === 'error') {
          setStatus('error');
          setError(data.error || 'Ошибка разделения');
        }
      } catch (err) {
        if (!cancelled) {
          setStatus('error');
          setError(err.message);
        }
      }
    }
    poll();
    const timer = setInterval(poll, 1500);
    return () => {
      cancelled = true;
      clearInterval(timer);
      clearInterval(tick);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.job_id, status, apiUrl]);

  // Сменили модель/качество: старые дорожки к новым настройкам не относятся.
  // Повторный запуск с теми же настройками берётся из кеша сервера мгновенно.
  useEffect(() => {
    if (job && status === 'done' && (job.model !== model || job.quality !== quality)) {
      stopPlayback();
      setJob(null);
      setStatus('idle');
      setListening(null);
      cbRef.current.onJobChange?.(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model, quality]);

  // ---------- плеер ----------
  // Волна создаётся, когда на странице уже есть её контейнер (после готовности дорожек),
  // и уничтожается при уходе: никаких повторных попыток и ожиданий.
  useEffect(() => {
    if (status !== 'done' || !containerRef.current) return undefined;
    const ws = WaveSurfer.create({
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
    });
    ws.on('ready', () => {
      setIsReady(true);
      setDuration(ws.getDuration());
    });
    ws.on('audioprocess', () => setCurrentTime(ws.getCurrentTime()));
    ws.on('play', () => setIsPlaying(true));
    ws.on('pause', () => setIsPlaying(false));
    ws.on('finish', () => setIsPlaying(false));
    ws.on('error', (err) => {
      console.error('WaveSurfer error:', err);
      setError('Не удалось воспроизвести дорожку');
      setIsReady(false);
    });
    waveRef.current = ws;
    return () => {
      try {
        ws.destroy();
      } catch (e) {
        console.error(e);
      }
      waveRef.current = null;
    };
  }, [status]);

  // Загружаем в плеер выбранную для прослушивания дорожку (по ссылке, потоком с сервера)
  useEffect(() => {
    const ws = waveRef.current;
    if (!ws || !listening || !job?.stems?.[listening]) return;
    setIsReady(false);
    setIsPlaying(false);
    setCurrentTime(0);
    ws.load(`${apiUrl}${job.stems[listening].url}`);
    ws.setVolume(volume);
    ws.setPlaybackRate(rate);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listening, job?.job_id]);

  function stopPlayback() {
    const ws = waveRef.current;
    if (ws) {
      try {
        ws.stop();
      } catch (e) {
        console.error(e);
      }
    }
    setIsPlaying(false);
    setCurrentTime(0);
  }

  function togglePlay() {
    const ws = waveRef.current;
    if (!ws || !isReady) return;
    if (ws.isPlaying()) ws.pause();
    else ws.play();
  }

  function changeVolume(e) {
    const v = parseFloat(e.target.value);
    setVolume(v);
    waveRef.current?.setVolume(v);
  }

  function changeRate(e) {
    const v = parseFloat(e.target.value);
    setRate(v);
    waveRef.current?.setPlaybackRate(v);
  }

  // ---------- отрисовка ----------
  const stems = job?.stems || {};
  const names = Object.keys(stems).sort((a, b) => STEM_ORDER.indexOf(a) - STEM_ORDER.indexOf(b));
  const running = status === 'running';

  return (
    <div className="stem-controls">
      <div className="grid">
        <label>
          Модель разделения
          <select value={model} onChange={(e) => onModelChange(e.target.value)} disabled={running}>
            <option value="htdemucs">htdemucs (4 дорожки, гитара в «Другие»)</option>
            <option value="htdemucs_ft">htdemucs_ft (точнее, медленнее)</option>
            <option value="htdemucs_6s">htdemucs_6s (отдельная гитара и пианино)</option>
          </select>
        </label>
        <label>
          Скорость
          <select value={quality} onChange={(e) => onQualityChange(e.target.value)} disabled={running}>
            <option value="fast">Быстро (легче по памяти)</option>
            <option value="best">Качественно (медленнее)</option>
          </select>
        </label>
      </div>

      <button
        type="button"
        onClick={start}
        className="btn-separate"
        disabled={running || !file}
      >
        {running
          ? `⏳ Разделение… ${formatTime(elapsed)}`
          : status === 'done'
            ? '🔄 Разделить заново'
            : '🔪 Разделить трек'}
      </button>

      {running && (
        <p className="hint">
          Идёт в фоне, страницу можно не трогать. Первый запуск модели дольше обычного: она
          скачивается и загружается в память. Повторное разделение того же файла берётся из кеша.
        </p>
      )}
      {!file && <p className="hint">⚠️ Сначала выберите аудио или видео файл</p>}
      {file && status === 'idle' && (
        <p className="hint">💡 Нажмите «Разделить трек», чтобы выделить инструменты</p>
      )}
      {status === 'error' && <div className="error">{error}</div>}

      {status === 'done' && (
        <div className="stem-player-full">
          <h4>🎧 Дорожки</h4>

          <div className="stem-list" style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {names.map((name) => {
              const stem = stems[name];
              const isListening = listening === name;
              const forTabs = selectedStem === name;
              return (
                <div
                  key={name}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 8,
                    flexWrap: 'wrap',
                    padding: '6px 8px',
                    borderRadius: 8,
                    border: forTabs ? '1px solid #2d7d46' : '1px solid transparent',
                  }}
                >
                  <span style={{ flex: '1 1 200px' }}>
                    {STEM_LABELS[name] || name}{' '}
                    <span className="muted">{(stem.size / 1024 / 1024).toFixed(1)} МБ</span>
                  </span>
                  <button type="button" onClick={() => setListening(name)} className={isListening ? 'btn-active' : ''}>
                    {isListening ? '🔊 Слушаю' : '▶️ Слушать'}
                  </button>
                  <button type="button" onClick={() => cbRef.current.onSelectStem?.(name)} className={forTabs ? 'btn-active' : ''}>
                    {forTabs ? '🎯 Для табов' : 'Взять для табов'}
                  </button>
                  <a className="buttonLink" href={`${apiUrl}${stem.url}?download=true`} download>
                    ⬇️ Скачать
                  </a>
                </div>
              );
            })}
          </div>

          <p style={{ margin: '8px 0' }}>
            <a className="buttonLink" href={`${apiUrl}/api/separate/${job.job_id}/zip`} download>
              📦 Скачать все дорожки (ZIP)
            </a>
          </p>

          <div className="player-widget">
            <div className="waveform-container" ref={containerRef} />

            {!listening ? (
              <p className="hint">Выберите дорожку и нажмите «Слушать»</p>
            ) : (
              <div className="player-controls">
                <div className="controls-row">
                  <button type="button" onClick={togglePlay} className="btn-play-main" disabled={!isReady}>
                    {!isReady ? '⏳ Загрузка…' : isPlaying ? '⏸️ Пауза' : '▶️ Воспроизвести'}
                  </button>
                  <button type="button" onClick={stopPlayback} className="btn-stop" disabled={!isReady}>
                    ⏹️ Стоп
                  </button>
                  <span className="time-display">
                    {formatTime(currentTime)} / {formatTime(duration)}
                  </span>
                </div>

                <div className="controls-row">
                  <div className="control-group">
                    <label>🔊 Громкость</label>
                    <input type="range" min="0" max="1" step="0.01" value={volume} onChange={changeVolume} className="slider" />
                    <span className="value-display">{Math.round(volume * 100)}%</span>
                  </div>
                  <div className="control-group">
                    <label>⚡ Скорость</label>
                    <input type="range" min="0.5" max="2" step="0.05" value={rate} onChange={changeRate} className="slider" />
                    <span className="value-display">{rate.toFixed(2)}x</span>
                  </div>
                </div>
              </div>
            )}
          </div>

          <p className="muted">
            Для табов выбрана дорожка:{' '}
            <strong>{STEM_LABELS[selectedStem]?.split(' (')[0] || selectedStem}</strong>
          </p>
        </div>
      )}
    </div>
  );
}