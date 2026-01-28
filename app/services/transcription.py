"""
Сервіс транскрипції аудіо з відео.

Використовує faster-whisper для локальної транскрипції
без звернення до хмарних API.
"""

import asyncio
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import structlog

from app.config import settings
from app.database import db
from app.models import Video, VideoStatus

logger = structlog.get_logger(__name__)


@dataclass
class TranscriptSegment:
    """Сегмент транскрипції з часовими мітками."""
    start: float
    end: float
    text: str
    confidence: float = 0.0


@dataclass
class TranscriptResult:
    """Результат транскрипції."""
    text: str
    segments: List[TranscriptSegment]
    language: str
    language_probability: float
    duration: float


class TranscriptionService:
    """
    Сервіс локальної транскрипції відео.

    Використовує faster-whisper (CTranslate2 версія Whisper)
    для швидкої та точної транскрипції.
    """

    def __init__(self):
        self._model = None
        self._model_lock = asyncio.Lock()
        self._executor = ThreadPoolExecutor(max_workers=2)
        self._output_dir = settings.transcripts_dir
        self._output_dir.mkdir(parents=True, exist_ok=True)

    async def _ensure_model(self):
        """Завантажує модель Whisper якщо ще не завантажена."""
        async with self._model_lock:
            if self._model is None:
                logger.info(
                    "Завантаження моделі Whisper",
                    model=settings.whisper_model,
                    device=settings.whisper_device
                )

                # Завантажуємо в окремому потоці (блокуюча операція)
                self._model = await asyncio.get_event_loop().run_in_executor(
                    self._executor,
                    self._load_model
                )

                logger.info("Модель Whisper завантажена")

    def _load_model(self):
        """Синхронне завантаження моделі."""
        from faster_whisper import WhisperModel

        model_path = settings.models_dir / f"whisper-{settings.whisper_model}"

        return WhisperModel(
            model_size_or_path=settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
            download_root=str(settings.models_dir)
        )

    async def extract_audio(
        self,
        video_path: str,
        output_path: Optional[str] = None
    ) -> str:
        """
        Витягує аудіо з відео файлу.

        Args:
            video_path: Шлях до відео
            output_path: Шлях для збереження аудіо (опціонально)

        Returns:
            Шлях до аудіо файлу
        """
        if not output_path:
            audio_id = uuid.uuid4().hex[:8]
            output_path = str(self._output_dir / f"audio_{audio_id}.wav")

        cmd = [
            settings.ffmpeg_path,
            "-y",
            "-i", video_path,
            "-vn",  # Без відео
            "-acodec", "pcm_s16le",  # WAV формат
            "-ar", "16000",  # 16kHz для Whisper
            "-ac", "1",  # Моно
            output_path
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        _, stderr = await proc.communicate()

        if proc.returncode != 0:
            error_msg = stderr.decode() if stderr else "Unknown error"
            raise RuntimeError(f"Помилка витягування аудіо: {error_msg}")

        return output_path

    def _transcribe_sync(
        self,
        audio_path: str
    ) -> Tuple[List, dict]:
        """Синхронна транскрипція (для executor)."""
        segments, info = self._model.transcribe(
            audio_path,
            beam_size=5,
            language=None,  # Автодетект
            vad_filter=True,  # Видалення пауз
            vad_parameters=dict(
                min_silence_duration_ms=500,
                speech_pad_ms=200
            )
        )

        # Конвертуємо генератор в список
        return list(segments), info

    async def transcribe_audio(
        self,
        audio_path: str
    ) -> TranscriptResult:
        """
        Транскрибує аудіо файл.

        Args:
            audio_path: Шлях до аудіо файлу

        Returns:
            TranscriptResult з текстом та сегментами
        """
        await self._ensure_model()

        logger.info("Запуск транскрипції", audio_path=audio_path)

        # Виконуємо транскрипцію в executor (CPU-intensive)
        segments_raw, info = await asyncio.get_event_loop().run_in_executor(
            self._executor,
            self._transcribe_sync,
            audio_path
        )

        # Формуємо результат
        segments = [
            TranscriptSegment(
                start=s.start,
                end=s.end,
                text=s.text.strip(),
                confidence=s.avg_logprob if hasattr(s, 'avg_logprob') else 0.0
            )
            for s in segments_raw
        ]

        full_text = " ".join(s.text for s in segments)

        result = TranscriptResult(
            text=full_text,
            segments=segments,
            language=info.language,
            language_probability=info.language_probability,
            duration=info.duration
        )

        logger.info(
            "Транскрипція завершена",
            language=result.language,
            language_prob=f"{result.language_probability:.2%}",
            duration=f"{result.duration:.1f}s",
            segments=len(segments)
        )

        return result

    async def transcribe_video(
        self,
        video_path: str,
        save_transcript: bool = True
    ) -> TranscriptResult:
        """
        Повний цикл: витягування аудіо та транскрипція.

        Args:
            video_path: Шлях до відео файлу
            save_transcript: Чи зберігати транскрипт у файл

        Returns:
            TranscriptResult
        """
        # Витягуємо аудіо
        audio_path = await self.extract_audio(video_path)

        try:
            # Транскрибуємо
            result = await self.transcribe_audio(audio_path)

            # Зберігаємо транскрипт
            if save_transcript:
                transcript_path = await self.save_transcript(
                    result,
                    source_video=video_path
                )
                logger.info("Транскрипт збережено", path=transcript_path)

            return result

        finally:
            # Видаляємо тимчасовий аудіо файл
            try:
                os.unlink(audio_path)
            except Exception:
                pass

    async def save_transcript(
        self,
        result: TranscriptResult,
        source_video: Optional[str] = None
    ) -> str:
        """
        Зберігає транскрипт у файл.

        Args:
            result: Результат транскрипції
            source_video: Шлях до оригінального відео

        Returns:
            Шлях до файлу транскрипту
        """
        import json

        # Генеруємо ім'я файлу
        if source_video:
            base_name = Path(source_video).stem
        else:
            base_name = uuid.uuid4().hex[:8]

        transcript_path = self._output_dir / f"{base_name}_transcript.json"

        # Формуємо дані
        data = {
            "source_video": source_video,
            "text": result.text,
            "language": result.language,
            "language_probability": result.language_probability,
            "duration": result.duration,
            "segments": [
                {
                    "start": s.start,
                    "end": s.end,
                    "text": s.text,
                    "confidence": s.confidence
                }
                for s in result.segments
            ],
            "created_at": datetime.utcnow().isoformat()
        }

        # Зберігаємо
        with open(transcript_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        return str(transcript_path)

    async def transcribe_and_update(
        self,
        video_id: int
    ) -> Optional[TranscriptResult]:
        """
        Транскрибує відео та оновлює запис в БД.

        Args:
            video_id: ID відео в базі даних

        Returns:
            TranscriptResult або None при помилці
        """
        async with db.session() as session:
            video = await session.get(Video, video_id)

            if not video:
                logger.error("Відео не знайдено", video_id=video_id)
                return None

            # Визначаємо який файл транскрибувати
            video_path = video.transformed_path or video.original_path

            if not video_path or not os.path.exists(video_path):
                logger.error(
                    "Відео файл не знайдено",
                    video_id=video_id,
                    path=video_path
                )
                return None

            # Оновлюємо статус
            video.status = VideoStatus.TRANSCRIBING.value
            await session.commit()

            try:
                # Транскрибуємо
                result = await self.transcribe_video(video_path)

                # Зберігаємо шлях до транскрипту
                transcript_path = await self.save_transcript(
                    result,
                    source_video=video_path
                )

                video.transcript_path = transcript_path
                video.status = VideoStatus.TRANSCRIBED.value
                video.transcribed_at = datetime.utcnow()

                logger.info(
                    "Відео транскрибовано",
                    video_id=video_id,
                    language=result.language,
                    text_length=len(result.text)
                )

                return result

            except Exception as e:
                video.status = VideoStatus.FAILED.value
                video.error_message = f"Помилка транскрипції: {str(e)}"
                video.retry_count += 1

                logger.error(
                    "Помилка транскрипції",
                    video_id=video_id,
                    error=str(e)
                )

                return None

    async def transcribe_batch(
        self,
        limit: int = 5
    ) -> dict:
        """
        Транскрибує пакет відео.

        Returns:
            Статистика
        """
        from sqlalchemy import select

        stats = {"total": 0, "success": 0, "failed": 0}

        async with db.session() as session:
            result = await session.execute(
                select(Video)
                .where(Video.status == VideoStatus.TRANSFORMED.value)
                .where(Video.retry_count < 3)
                .limit(limit)
            )
            videos = list(result.scalars().all())

        if not videos:
            logger.info("Немає відео для транскрипції")
            return stats

        stats["total"] = len(videos)

        for video in videos:
            result = await self.transcribe_and_update(video.id)
            if result:
                stats["success"] += 1
            else:
                stats["failed"] += 1

        logger.info("Пакетна транскрипція завершена", **stats)

        return stats

    async def cleanup(self):
        """Очищення ресурсів."""
        self._executor.shutdown(wait=False)
        self._model = None


# Глобальний екземпляр
transcription_service = TranscriptionService()
