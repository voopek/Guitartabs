# separate.py
import os
import tempfile
import shutil
import subprocess
import logging
from pathlib import Path
from typing import Dict, Optional, List
import librosa
import soundfile as sf
import numpy as np

logger = logging.getLogger(__name__)


class StemSeparator:
    def __init__(self, model_name="htdemucs"):
        """
        Модели: htdemucs (гитара, бас, ударные, вокал),
                htdemucs_ft (fine-tuned),
                demucs (старая версия)
        """
        self.model_name = model_name
        # Правильные имена дорожек в Demucs
        self.valid_stems = ['drums', 'bass', 'other', 'vocals']
        # Маппинг для пользовательских названий
        self.stem_mapping = {
            'guitar': 'other',  # В Demucs гитара часто попадает в 'other'
            'bass': 'bass',
            'drums': 'drums',
            'vocals': 'vocals',
            'other': 'other'
        }

    def separate(self, audio_path: str, output_dir: Optional[str] = None) -> Dict[str, str]:
        """
        Разделяет аудио на дорожки.
        Возвращает словарь {instrument: path_to_audio}
        """
        if output_dir is None:
            output_dir = tempfile.mkdtemp(prefix="stems_")

        try:
            # Запускаем Demucs без --two-stems, чтобы получить все дорожки
            cmd = [
                "demucs",
                "-o", output_dir,
                audio_path
            ]

            # Добавляем модель если указана
            if self.model_name != "htdemucs":
                cmd.extend(["-n", self.model_name])

            logger.info(f"Running: {' '.join(cmd)}")

            # Устанавливаем переменную окружения для HF токена (опционально)
            env = os.environ.copy()
            if 'HF_TOKEN' not in env:
                env['HF_TOKEN'] = os.getenv('HF_TOKEN', '')

            result = subprocess.run(cmd, check=True, capture_output=True, text=True, env=env)
            logger.info(f"Demucs output: {result.stdout}")

            # Находим созданные файлы
            base_name = Path(audio_path).stem
            stems_dir = Path(output_dir) / self.model_name / base_name

            if not stems_dir.exists():
                # Пробуем альтернативный путь
                possible_dirs = list(Path(output_dir).glob(f"**/{base_name}"))
                if possible_dirs:
                    stems_dir = possible_dirs[0]
                else:
                    # Ищем любые .wav файлы в output_dir
                    wav_files = list(Path(output_dir).rglob("*.wav"))
                    if wav_files:
                        # Группируем по папкам
                        for wav in wav_files:
                            instrument = wav.stem
                            if instrument in self.valid_stems:
                                stems_dir = wav.parent
                                break

            if not stems_dir or not stems_dir.exists():
                # Ищем все wav файлы в output_dir
                wav_files = list(Path(output_dir).rglob("*.wav"))
                if wav_files:
                    # Собираем словарь из найденных файлов
                    stems = {}
                    for wav in wav_files:
                        instrument = wav.stem
                        if instrument in self.valid_stems:
                            stems[instrument] = str(wav)
                        elif 'guitar' in instrument.lower():
                            stems['other'] = str(wav)
                    if stems:
                        return stems
                raise FileNotFoundError(f"Не найдены файлы дорожек в {output_dir}")

            # Собираем пути к дорожкам
            stems = {}
            for stem_file in stems_dir.glob("*.wav"):
                instrument = stem_file.stem
                # Demucs называет: vocals, bass, drums, other
                if instrument in self.valid_stems:
                    stems[instrument] = str(stem_file)

            # Если есть 'other', считаем что это гитара или другие инструменты
            if 'other' in stems:
                # Создаем копию с понятным именем
                other_path = Path(output_dir) / "guitar.wav"
                shutil.copy(stems['other'], other_path)
                stems['guitar'] = str(other_path)
                stems['guitar_clean'] = str(other_path)

            # Также пробуем найти гитару в 'other' если ее нет
            if 'guitar' not in stems and 'other' in stems:
                stems['guitar'] = stems['other']
                stems['guitar_clean'] = stems['other']

            logger.info(f"Найдены дорожки: {list(stems.keys())}")
            return stems

        except subprocess.CalledProcessError as e:
            logger.error(f"Demucs failed: {e.stderr}")
            raise RuntimeError(f"Ошибка разделения трека: {e.stderr}")
        except Exception as e:
            logger.error(f"Separation error: {e}")
            raise

    def separate_and_return_audio(self, audio_data: bytes, filename: str) -> Dict[str, bytes]:
        """
        Принимает байты аудио, разделяет, возвращает байты каждой дорожки.
        """
        # Сохраняем временный файл
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_in:
            tmp_in.write(audio_data)
            tmp_in_path = tmp_in.name

        try:
            # Если файл не WAV, конвертируем через librosa
            if not filename.lower().endswith('.wav'):
                try:
                    audio, sr = librosa.load(tmp_in_path, sr=44100, mono=False)
                    wav_path = tmp_in_path.replace('.tmp', '.wav')
                    sf.write(wav_path, audio.T if audio.ndim > 1 else audio, sr)
                    tmp_in_path = wav_path
                except Exception as e:
                    logger.warning(f"Не удалось конвертировать через librosa: {e}")
                    # Пробуем через ffmpeg
                    wav_path = tmp_in_path.replace('.tmp', '.wav')
                    cmd = ['ffmpeg', '-i', tmp_in_path, '-acodec', 'pcm_s16le', '-ar', '44100', '-ac', '2', wav_path]
                    subprocess.run(cmd, check=True, capture_output=True)
                    tmp_in_path = wav_path

            # Разделяем
            output_dir = tempfile.mkdtemp(prefix="stems_out_")
            stems = self.separate(tmp_in_path, output_dir)

            # Читаем результаты в байты
            result = {}
            for instrument, path in stems.items():
                try:
                    with open(path, 'rb') as f:
                        result[instrument] = f.read()
                except Exception as e:
                    logger.warning(f"Не удалось прочитать {instrument}: {e}")

            return result

        finally:
            # Чистим временные файлы
            try:
                if os.path.exists(tmp_in_path):
                    os.unlink(tmp_in_path)
            except:
                pass
            try:
                if 'output_dir' in locals() and os.path.exists(output_dir):
                    shutil.rmtree(output_dir)
            except:
                pass


# Создаем глобальный экземпляр
stem_separator = StemSeparator()