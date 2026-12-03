import React, { useRef, useEffect, useState, useCallback } from 'react';

const Metronome = ({
  bpm = 120,
  isPlaying = false,
  onBeat = null,
  beatsPerBar = 4,
  volume = 0.5
}) => {
  const [currentBeat, setCurrentBeat] = useState(0);
  const audioContextRef = useRef(null);
  const intervalRef = useRef(null);
  const [isEnabled, setIsEnabled] = useState(false);

  // Создание звука клика
  const createClickSound = useCallback((isDownbeat = false) => {
    try {
      if (!audioContextRef.current) {
        audioContextRef.current = new (window.AudioContext || window.webkitAudioContext)();
      }

      const ctx = audioContextRef.current;
      const oscillator = ctx.createOscillator();
      const gainNode = ctx.createGain();

      oscillator.connect(gainNode);
      gainNode.connect(ctx.destination);

      oscillator.frequency.value = isDownbeat ? 1000 : 800;
      oscillator.type = 'sine';

      gainNode.gain.value = volume * (isDownbeat ? 0.8 : 0.5);

      oscillator.start(ctx.currentTime);
      oscillator.stop(ctx.currentTime + 0.05);

    } catch (error) {
      console.warn('Ошибка воспроизведения клика:', error);
    }
  }, [volume]);

  // Запуск метронома
  useEffect(() => {
    if (!isEnabled || !isPlaying || !bpm) return;

    const intervalMs = (60 / bpm) * 1000;
    let beatCount = 0;

    // Первый клик сразу
    const isDownbeat = beatCount % beatsPerBar === 0;
    createClickSound(isDownbeat);
    if (onBeat) onBeat(beatCount, isDownbeat);
    setCurrentBeat(beatCount);
    beatCount++;

    intervalRef.current = setInterval(() => {
      const isDownbeat = beatCount % beatsPerBar === 0;
      createClickSound(isDownbeat);
      if (onBeat) onBeat(beatCount, isDownbeat);
      setCurrentBeat(beatCount);
      beatCount++;
    }, intervalMs);

    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
        intervalRef.current = null;
      }
    };
  }, [isEnabled, isPlaying, bpm, beatsPerBar, createClickSound, onBeat]);

  // Остановка
  useEffect(() => {
    if (!isPlaying) {
      setCurrentBeat(0);
    }
  }, [isPlaying]);

  return (
    <div className="metronome">
      <label className="metronome-toggle">
        <input
          type="checkbox"
          checked={isEnabled}
          onChange={(e) => {
            setIsEnabled(e.target.checked);
            if (!e.target.checked && intervalRef.current) {
              clearInterval(intervalRef.current);
              intervalRef.current = null;
              setCurrentBeat(0);
            }
          }}
        />
        🥁 Метроном
      </label>

      {isEnabled && isPlaying && (
        <div className="metronome-indicator">
          <div className="metronome-beats">
            {Array.from({ length: beatsPerBar }).map((_, i) => (
              <div
                key={i}
                className={`metronome-beat ${i === currentBeat % beatsPerBar ? 'active' : ''} ${
                  i === 0 ? 'downbeat' : ''
                }`}
              />
            ))}
          </div>
          <span className="metronome-bpm">{bpm} BPM</span>
        </div>
      )}
    </div>
  );
};

export default Metronome;