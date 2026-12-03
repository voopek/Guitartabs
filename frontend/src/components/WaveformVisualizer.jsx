import React, { useRef, useEffect, useState, useCallback } from 'react';

const WaveformVisualizer = ({
  audioUrl,
  peaks = [],
  bpm = null,
  onTimeUpdate = null,
  isPlaying = false,
  currentTime = 0
}) => {
  const canvasRef = useRef(null);
  const animationRef = useRef(null);
  const audioContextRef = useRef(null);
  const [waveformData, setWaveformData] = useState(null);
  const [duration, setDuration] = useState(0);
  const [isLoaded, setIsLoaded] = useState(false);

  // Загрузка аудио
  useEffect(() => {
    if (!audioUrl) return;

    const loadAudio = async () => {
      try {
        const response = await fetch(audioUrl);
        const arrayBuffer = await response.arrayBuffer();

        const audioContext = new (window.AudioContext || window.webkitAudioContext)();
        audioContextRef.current = audioContext;

        const audioBuffer = await audioContext.decodeAudioData(arrayBuffer);
        const channelData = audioBuffer.getChannelData(0);

        // Даунсэмплинг для отображения
        const samples = 2000;
        const step = Math.floor(channelData.length / samples);
        const data = [];
        for (let i = 0; i < samples; i++) {
          const start = i * step;
          const end = Math.min(start + step, channelData.length);
          let sum = 0;
          for (let j = start; j < end; j++) {
            sum += Math.abs(channelData[j]);
          }
          data.push(sum / step);
        }

        const max = Math.max(...data);
        const normalized = data.map(d => d / max);

        setWaveformData(normalized);
        setDuration(audioBuffer.duration);
        setIsLoaded(true);

      } catch (error) {
        console.error('Ошибка загрузки аудио:', error);
      }
    };

    loadAudio();

    return () => {
      if (audioContextRef.current) {
        audioContextRef.current.close();
      }
      if (animationRef.current) {
        cancelAnimationFrame(animationRef.current);
      }
    };
  }, [audioUrl]);

  // Рендеринг волны
  const drawWaveform = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    const width = canvas.width;
    const height = canvas.height;

    ctx.clearRect(0, 0, width, height);

    // Фон
    const gradient = ctx.createLinearGradient(0, 0, 0, height);
    gradient.addColorStop(0, '#1a1a2e');
    gradient.addColorStop(1, '#16213e');
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, width, height);

    if (!waveformData || waveformData.length === 0) {
      ctx.fillStyle = '#666';
      ctx.font = '16px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Загрузите аудио для визуализации', width / 2, height / 2);
      return;
    }

    // Рисуем волну
    const midY = height / 2;
    const amp = height * 0.45;

    ctx.beginPath();
    ctx.strokeStyle = '#4fc3f7';
    ctx.lineWidth = 2;

    for (let i = 0; i < waveformData.length; i++) {
      const x = (i / waveformData.length) * width;
      const y = midY - waveformData[i] * amp;

      if (i === 0) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
    }
    ctx.stroke();

    // Заливка под волной
    ctx.lineTo(width, height);
    ctx.lineTo(0, height);
    ctx.closePath();

    const fillGradient = ctx.createLinearGradient(0, 0, 0, height);
    fillGradient.addColorStop(0, 'rgba(79, 195, 247, 0.3)');
    fillGradient.addColorStop(1, 'rgba(79, 195, 247, 0.05)');
    ctx.fillStyle = fillGradient;
    ctx.fill();

    // Отображаем пики (удары)
    if (peaks && peaks.length > 0 && duration > 0) {
      peaks.forEach(peak => {
        const x = (peak / duration) * width;

        // Вертикальная линия удара
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, height);
        ctx.strokeStyle = 'rgba(255, 215, 0, 0.3)';
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.stroke();
        ctx.setLineDash([]);

        // Маркер удара
        ctx.beginPath();
        ctx.arc(x, midY, 4, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255, 215, 0, 0.8)';
        ctx.fill();

        // Метка времени
        ctx.fillStyle = 'rgba(255, 255, 255, 0.5)';
        ctx.font = '10px monospace';
        ctx.textAlign = 'center';
        ctx.fillText(peak.toFixed(1) + 's', x, height - 10);
      });
    }

    // Текущая позиция
    if (isPlaying && currentTime >= 0 && duration > 0) {
      const x = (currentTime / duration) * width;

      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
      ctx.strokeStyle = '#ff5252';
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(x, midY, 8, 0, Math.PI * 2);
      ctx.fillStyle = 'rgba(255, 82, 82, 0.3)';
      ctx.fill();
      ctx.strokeStyle = '#ff5252';
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // BPM информация
    if (bpm) {
      ctx.fillStyle = 'rgba(255, 255, 255, 0.7)';
      ctx.font = '14px sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText(`🎵 ${bpm} BPM`, 10, 30);
    }

    // Время
    if (isPlaying && duration > 0) {
      ctx.fillStyle = 'rgba(255, 255, 255, 0.7)';
      ctx.font = '14px sans-serif';
      ctx.textAlign = 'right';
      const currentMin = Math.floor(currentTime / 60);
      const currentSec = Math.floor(currentTime % 60);
      const totalMin = Math.floor(duration / 60);
      const totalSec = Math.floor(duration % 60);
      ctx.fillText(
        `${currentMin}:${String(currentSec).padStart(2, '0')} / ${totalMin}:${String(totalSec).padStart(2, '0')}`,
        width - 10,
        30
      );
    }

  }, [waveformData, peaks, duration, isPlaying, currentTime, bpm]);

  // Анимация
  useEffect(() => {
    if (!isLoaded) return;

    const animate = () => {
      drawWaveform();
      animationRef.current = requestAnimationFrame(animate);
    };

    animate();

    return () => {
      if (animationRef.current) {
        cancelAnimationFrame(animationRef.current);
      }
    };
  }, [isLoaded, drawWaveform]);

  // Resize
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const resize = () => {
      const rect = canvas.parentElement?.getBoundingClientRect();
      if (rect) {
        canvas.width = rect.width || 800;
        canvas.height = Math.min(300, window.innerHeight * 0.3);
      }
    };

    resize();
    window.addEventListener('resize', resize);

    return () => window.removeEventListener('resize', resize);
  }, []);

  return (
    <div className="waveform-container">
      <canvas ref={canvasRef} className="waveform-canvas" />
    </div>
  );
};

export default WaveformVisualizer;