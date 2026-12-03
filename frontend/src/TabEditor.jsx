import React, { useState, useMemo, useCallback, useEffect } from 'react';

const STRING_LABELS = { 1: 'e', 2: 'B', 3: 'G', 4: 'D', 5: 'A', 6: 'E' };
const NOTE_NAMES = ['C','C#','D','D#','E','F','F#','G','G#','A','A#','B'];

// Дублируем config.TUNINGS на фронте (6→1: E A D G B e)
export const TUNING_MAP = {
  standard:       [40, 45, 50, 55, 59, 64],
  drop_d:         [38, 45, 50, 55, 59, 64],
  half_step_down: [39, 44, 49, 54, 58, 63],
};

function noteName(midi) {
  return `${NOTE_NAMES[midi % 12]}${Math.floor(midi / 12) - 1}`;
}

function pitchToFret(pitch, string, tuning) {
  const fret = pitch - tuning[string - 1];
  return fret >= 0 && fret <= 30 ? fret : null;
}

function fretToPitch(fret, string, tuning) {
  return tuning[string - 1] + fret;
}

let uidCounter = 0;
const uid = () => `n_${Date.now()}_${uidCounter++}`;

export default function TabEditor({
  initialNotes,
  tuningName = 'standard',
  bpm = 120,
  onSave,          // (notes, bpm, step) => Promise
  onExportMidi,    // (notes, bpm) => Promise
  onNotesChange,   // (notes) => void — для автосейва в localStorage
}) {
  const [notes, setNotes] = useState(() =>
    (initialNotes || []).map(n => ({ ...n, id: n.id ?? uid() }))
  );
  const [selectedId, setSelectedId] = useState(null);
  const [step, setStep] = useState(0.0625);
  const [editBpm, setEditBpm] = useState(bpm);
  const [saving, setSaving] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [status, setStatus] = useState('');

  const tuning = TUNING_MAP[tuningName] || TUNING_MAP.standard;

  // Сообщаем родителю об изменениях (для localStorage)
  useEffect(() => {
    onNotesChange?.(notes);
  }, [notes, onNotesChange]);

  // ============ СЕТКА ============
  const grid = useMemo(() => {
    if (!notes.length) {
      return { columns: 32, cells: {} };
    }
    const maxTime = Math.max(...notes.map(n => n.end));
    const columns = Math.max(32, Math.ceil(maxTime / step) + 4);
    const cells = {};
    notes.forEach(n => {
      const col = Math.min(columns - 1, Math.max(0, Math.round(n.start / step)));
      const key = `${n.string}_${col}`;
      // Коллизия: оставляем ноту с меньшим ладом (как в renderer.py)
      if (!cells[key] || cells[key].fret > n.fret) {
        cells[key] = n;
      }
    });
    return { columns, cells };
  }, [notes, step]);

  // ============ ОПЕРАЦИИ ============
  const updateNote = useCallback((id, patch) => {
    setNotes(prev => prev.map(n => n.id === id ? { ...n, ...patch } : n));
  }, []);

  const deleteNote = useCallback((id) => {
    setNotes(prev => prev.filter(n => n.id !== id));
    setSelectedId(null);
  }, []);

  const addNote = useCallback((string, col) => {
    const start = col * step;
    const pitch = tuning[string - 1];
    const note = {
      id: uid(),
      start,
      end: start + step,
      pitch,
      string,
      fret: 0,
      velocity: 80,
    };
    setNotes(prev => [...prev, note]);
    setSelectedId(note.id);
  }, [step, tuning]);

  const selectedNote = notes.find(n => n.id === selectedId);

  // ============ ДЕЙСТВИЯ ============
  async function handleSave() {
    if (!onSave) return;
    setSaving(true);
    setStatus('');
    try {
      await onSave(notes, editBpm, step);
      setStatus('✅ Сохранено');
    } catch (e) {
      setStatus(`❌ ${e.message}`);
    } finally {
      setSaving(false);
      setTimeout(() => setStatus(''), 2500);
    }
  }

  async function handleExport() {
    if (!onExportMidi) return;
    setExporting(true);
    setStatus('');
    try {
      await onExportMidi(notes, editBpm);
      setStatus('✅ MIDI готов');
    } catch (e) {
      setStatus(`❌ ${e.message}`);
    } finally {
      setExporting(false);
      setTimeout(() => setStatus(''), 2500);
    }
  }

  // ============ РЕНДЕР ============
  return (
    <div className="tab-editor">
      <div className="tab-editor-toolbar">
        <label className="tab-editor-field">
          <span>BPM</span>
          <input
            type="number" min="40" max="240" value={editBpm}
            onChange={e => setEditBpm(Number(e.target.value))}
          />
        </label>
        <label className="tab-editor-field">
          <span>Шаг сетки (сек)</span>
          <select value={step} onChange={e => setStep(Number(e.target.value))}>
            <option value={0.03125}>1/32 (0.03125)</option>
            <option value={0.0625}>1/16 (0.0625)</option>
            <option value={0.125}>1/8 (0.125)</option>
            <option value={0.25}>1/4 (0.25)</option>
            <option value={0.5}>1/2 (0.5)</option>
          </select>
        </label>
        <div className="tab-editor-actions">
          <button type="button" onClick={handleSave} disabled={saving}>
            {saving ? '⏳...' : '💾 Сохранить'}
          </button>
          <button type="button" onClick={handleExport} disabled={exporting}>
            {exporting ? '⏳...' : '🎼 Экспорт MIDI'}
          </button>
        </div>
        {status && <span className="tab-editor-status">{status}</span>}
      </div>

      <div className="tab-editor-hint">
        Клик по пустой ячейке — добавить ноту · Клик по ноте — выделить · Del — удалить
      </div>

      <div className="tab-editor-scroll">
        <div
          className="tab-editor-grid"
          style={{ '--cols': grid.columns }}
          tabIndex={0}
          onKeyDown={e => {
            if ((e.key === 'Delete' || e.key === 'Backspace') && selectedId) {
              e.preventDefault();
              deleteNote(selectedId);
            }
          }}
        >
          {/* Заголовок с временем */}
          <div className="tab-editor-header">
            <div className="tab-editor-label"></div>
            {Array.from({ length: grid.columns }).map((_, col) => (
              <div key={col} className="tab-editor-time">
                {col % 4 === 0 ? (col * step).toFixed(2) : ''}
              </div>
            ))}
          </div>

          {/* Строки 1..6 */}
          {[1, 2, 3, 4, 5, 6].map(string => (
            <div key={string} className="tab-editor-row">
              <div className="tab-editor-label">{STRING_LABELS[string]}</div>
              {Array.from({ length: grid.columns }).map((_, col) => {
                const note = grid.cells[`${string}_${col}`];
                const isSel = note?.id === selectedId;
                return (
                  <div
                    key={col}
                    className={
                      'tab-editor-cell' +
                      (note ? ' has-note' : '') +
                      (isSel ? ' selected' : '') +
                      (col % 4 === 0 ? ' beat' : '')
                    }
                    onClick={() => note ? setSelectedId(note.id) : addNote(string, col)}
                    title={note ? `${noteName(note.pitch)} fret ${note.fret}` : ''}
                  >
                    {note ? note.fret : ''}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>

      {/* Инспектор выбранной ноты */}
      {selectedNote && (
        <div className="tab-editor-inspector">
          <h4>
            🎵 {noteName(selectedNote.pitch)} · струна {selectedNote.string} ({STRING_LABELS[selectedNote.string]}) · лад {selectedNote.fret}
          </h4>
          <div className="tab-editor-inspector-grid">
            <label className="tab-editor-field">
              <span>Лад</span>
              <input
                type="number" min="0" max="30" value={selectedNote.fret}
                onChange={e => {
                  const fret = Math.max(0, Math.min(30, Number(e.target.value)));
                  const pitch = fretToPitch(fret, selectedNote.string, tuning);
                  updateNote(selectedNote.id, { fret, pitch });
                }}
              />
            </label>
            <label className="tab-editor-field">
              <span>Струна</span>
              <select
                value={selectedNote.string}
                onChange={e => {
                  const string = Number(e.target.value);
                  const fret = selectedNote.fret;
                  const pitch = fretToPitch(fret, string, tuning);
                  updateNote(selectedNote.id, { string, pitch });
                }}
              >
                {[1,2,3,4,5,6].map(s => (
                  <option key={s} value={s}>{s} ({STRING_LABELS[s]})</option>
                ))}
              </select>
            </label>
            <label className="tab-editor-field">
              <span>Начало (сек)</span>
              <input
                type="number" step="0.001" value={selectedNote.start.toFixed(3)}
                onChange={e => updateNote(selectedNote.id, { start: Number(e.target.value) })}
              />
            </label>
            <label className="tab-editor-field">
              <span>Конец (сек)</span>
              <input
                type="number" step="0.001" value={selectedNote.end.toFixed(3)}
                onChange={e => updateNote(selectedNote.id, { end: Number(e.target.value) })}
              />
            </label>
            <label className="tab-editor-field">
              <span>Velocity</span>
              <input
                type="number" min="1" max="127" value={selectedNote.velocity}
                onChange={e => updateNote(selectedNote.id, {
                  velocity: Math.max(1, Math.min(127, Number(e.target.value)))
                })}
              />
            </label>
          </div>
          <button
            type="button"
            className="btn-danger"
            onClick={() => deleteNote(selectedNote.id)}
          >
            🗑 Удалить ноту
          </button>
        </div>
      )}
    </div>
  );
}