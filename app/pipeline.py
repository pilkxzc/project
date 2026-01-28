"""
Головний пайплайн обробки відео.

Керує повним циклом від пошуку до завантаження:
1. Пошук TikTok відео
2. Завантаження
3. Трансформація
4. Транскрипція
5. Генерація метаданих
6. Завантаження на YouTube

Пайплайн можна запускати повністю або поетапно.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

import structlog
from sqlalchemy import select

from app.config import settings
from app.database import db
from app.models import Account, AccountStatus, Video, VideoStatus
from app.services import (
    ollama_service,
    proxy_manager,
    tiktok_fetcher,
    transcription_service,
    video_downloader,
    video_transformer,
    youtube_uploader,
)

logger = structlog.get_logger(__name__)


class PipelineStage(str, Enum):
    """Етапи пайплайна."""
    FETCH = "fetch"
    DOWNLOAD = "download"
    TRANSFORM = "transform"
    TRANSCRIBE = "transcribe"
    GENERATE_META = "generate_meta"
    UPLOAD = "upload"


@dataclass
class PipelineStats:
    """Статистика виконання пайплайна."""
    started_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    stages: Dict[str, Dict[str, int]] = field(default_factory=dict)

    def record_stage(self, stage: str, stats: Dict[str, int]):
        """Записує статистику етапу."""
        self.stages[stage] = stats

    def to_dict(self) -> Dict[str, Any]:
        """Конвертує в словник."""
        return {
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": (
                (self.completed_at - self.started_at).total_seconds()
                if self.completed_at else None
            ),
            "stages": self.stages
        }


class Pipeline:
    """
    Головний пайплайн обробки відео.

    Можна запускати:
    - Повний цикл (run_full)
    - Окремі етапи (run_stage)
    - Обробку одного відео (process_single)
    """

    def __init__(self):
        self._is_running = False
        self._should_stop = False
        self._current_stage: Optional[PipelineStage] = None
        self._stats: Optional[PipelineStats] = None
        self._callbacks: Dict[str, List[Callable]] = {
            "on_stage_start": [],
            "on_stage_complete": [],
            "on_error": [],
            "on_complete": [],
        }

    @property
    def is_running(self) -> bool:
        """Чи виконується пайплайн."""
        return self._is_running

    @property
    def current_stage(self) -> Optional[PipelineStage]:
        """Поточний етап."""
        return self._current_stage

    def register_callback(
        self,
        event: str,
        callback: Callable
    ) -> None:
        """Реєструє callback для події."""
        if event in self._callbacks:
            self._callbacks[event].append(callback)

    def _emit(self, event: str, **kwargs):
        """Викликає всі callbacks для події."""
        for callback in self._callbacks.get(event, []):
            try:
                callback(**kwargs)
            except Exception as e:
                logger.warning(f"Callback помилка: {e}")

    async def run_full(
        self,
        fetch_limit: int = 10,
        download_limit: int = 5,
        transform_limit: int = 5,
        transcribe_limit: int = 5,
        metadata_limit: int = 5,
        upload_limit: int = 10
    ) -> PipelineStats:
        """
        Запускає повний цикл пайплайна.

        Args:
            fetch_limit: Ліміт пошуку
            download_limit: Ліміт завантажень
            transform_limit: Ліміт трансформацій
            transcribe_limit: Ліміт транскрипцій
            metadata_limit: Ліміт генерації метаданих
            upload_limit: Ліміт завантажень на YouTube

        Returns:
            Статистика виконання
        """
        if self._is_running:
            raise RuntimeError("Пайплайн вже виконується")

        self._is_running = True
        self._should_stop = False
        self._stats = PipelineStats()

        logger.info("Запуск повного циклу пайплайна")

        try:
            # 1. Пошук нових відео
            if not self._should_stop:
                await self._run_fetch(fetch_limit)

            # 2. Завантаження
            if not self._should_stop:
                await self._run_download(download_limit)

            # 3. Трансформація
            if not self._should_stop:
                await self._run_transform(transform_limit)

            # 4. Транскрипція
            if not self._should_stop:
                await self._run_transcribe(transcribe_limit)

            # 5. Генерація метаданих
            if not self._should_stop:
                await self._run_generate_metadata(metadata_limit)

            # 6. Завантаження на YouTube
            if not self._should_stop:
                await self._run_upload(upload_limit)

            self._stats.completed_at = datetime.utcnow()
            self._emit("on_complete", stats=self._stats)

            logger.info(
                "Пайплайн завершено",
                stats=self._stats.to_dict()
            )

            return self._stats

        except Exception as e:
            logger.error("Критична помилка пайплайна", error=str(e))
            self._emit("on_error", error=e)
            raise

        finally:
            self._is_running = False
            self._current_stage = None

    async def _run_fetch(self, limit: int) -> Dict[str, int]:
        """Етап пошуку відео."""
        self._current_stage = PipelineStage.FETCH
        self._emit("on_stage_start", stage=PipelineStage.FETCH)

        logger.info("Етап: пошук TikTok відео")

        try:
            saved = await tiktok_fetcher.fetch_and_save()
            stats = {"saved": saved}
        except Exception as e:
            logger.error("Помилка пошуку", error=str(e))
            stats = {"saved": 0, "error": str(e)}

        self._stats.record_stage("fetch", stats)
        self._emit("on_stage_complete", stage=PipelineStage.FETCH, stats=stats)

        return stats

    async def _run_download(self, limit: int) -> Dict[str, int]:
        """Етап завантаження відео."""
        self._current_stage = PipelineStage.DOWNLOAD
        self._emit("on_stage_start", stage=PipelineStage.DOWNLOAD)

        logger.info("Етап: завантаження відео")

        stats = await video_downloader.download_batch(limit)

        self._stats.record_stage("download", stats)
        self._emit("on_stage_complete", stage=PipelineStage.DOWNLOAD, stats=stats)

        return stats

    async def _run_transform(self, limit: int) -> Dict[str, int]:
        """Етап трансформації відео."""
        self._current_stage = PipelineStage.TRANSFORM
        self._emit("on_stage_start", stage=PipelineStage.TRANSFORM)

        logger.info("Етап: трансформація відео")

        stats = await video_transformer.transform_batch(limit)

        self._stats.record_stage("transform", stats)
        self._emit("on_stage_complete", stage=PipelineStage.TRANSFORM, stats=stats)

        return stats

    async def _run_transcribe(self, limit: int) -> Dict[str, int]:
        """Етап транскрипції."""
        self._current_stage = PipelineStage.TRANSCRIBE
        self._emit("on_stage_start", stage=PipelineStage.TRANSCRIBE)

        logger.info("Етап: транскрипція")

        stats = await transcription_service.transcribe_batch(limit)

        self._stats.record_stage("transcribe", stats)
        self._emit("on_stage_complete", stage=PipelineStage.TRANSCRIBE, stats=stats)

        return stats

    async def _run_generate_metadata(self, limit: int) -> Dict[str, int]:
        """Етап генерації метаданих."""
        self._current_stage = PipelineStage.GENERATE_META
        self._emit("on_stage_start", stage=PipelineStage.GENERATE_META)

        logger.info("Етап: генерація метаданих")

        stats = await ollama_service.generate_batch(limit)

        self._stats.record_stage("generate_meta", stats)
        self._emit("on_stage_complete", stage=PipelineStage.GENERATE_META, stats=stats)

        return stats

    async def _run_upload(self, limit: int) -> Dict[str, int]:
        """Етап завантаження на YouTube."""
        self._current_stage = PipelineStage.UPLOAD
        self._emit("on_stage_start", stage=PipelineStage.UPLOAD)

        logger.info("Етап: завантаження на YouTube")

        stats = await youtube_uploader.process_upload_queue(limit)

        self._stats.record_stage("upload", stats)
        self._emit("on_stage_complete", stage=PipelineStage.UPLOAD, stats=stats)

        return stats

    async def run_stage(
        self,
        stage: PipelineStage,
        limit: int = 10
    ) -> Dict[str, int]:
        """
        Запускає окремий етап пайплайна.

        Args:
            stage: Етап для запуску
            limit: Ліміт обробки

        Returns:
            Статистика етапу
        """
        stage_runners = {
            PipelineStage.FETCH: self._run_fetch,
            PipelineStage.DOWNLOAD: self._run_download,
            PipelineStage.TRANSFORM: self._run_transform,
            PipelineStage.TRANSCRIBE: self._run_transcribe,
            PipelineStage.GENERATE_META: self._run_generate_metadata,
            PipelineStage.UPLOAD: self._run_upload,
        }

        runner = stage_runners.get(stage)
        if not runner:
            raise ValueError(f"Невідомий етап: {stage}")

        logger.info(f"Запуск етапу: {stage.value}")

        return await runner(limit)

    async def process_single_video(
        self,
        video_id: int,
        account_id: Optional[int] = None
    ) -> bool:
        """
        Обробляє одне відео від початку до кінця.

        Args:
            video_id: ID відео в базі
            account_id: ID акаунта для завантаження (опціонально)

        Returns:
            True якщо успішно
        """
        logger.info(
            "Обробка одиночного відео",
            video_id=video_id,
            account_id=account_id
        )

        async with db.session() as session:
            video = await session.get(Video, video_id)

            if not video:
                logger.error("Відео не знайдено", video_id=video_id)
                return False

            # Визначаємо з якого етапу почати
            status = video.status

        try:
            # Завантаження (якщо потрібно)
            if status == VideoStatus.DISCOVERED.value:
                result = await video_downloader.download_and_update(video_id)
                if not result:
                    return False

            # Трансформація
            async with db.session() as session:
                video = await session.get(Video, video_id)
                status = video.status

            if status == VideoStatus.DOWNLOADED.value:
                result = await video_transformer.transform_for_account(
                    video_id,
                    account_id or 1  # Default account
                )
                if not result:
                    return False

            # Транскрипція
            async with db.session() as session:
                video = await session.get(Video, video_id)
                status = video.status

            if status == VideoStatus.TRANSFORMED.value:
                result = await transcription_service.transcribe_and_update(video_id)
                if not result:
                    return False

            # Генерація метаданих
            async with db.session() as session:
                video = await session.get(Video, video_id)
                status = video.status

            if status == VideoStatus.TRANSCRIBED.value:
                result = await ollama_service.generate_metadata_for_video(video_id)
                if not result:
                    return False

            # Завантаження на YouTube
            if account_id:
                async with db.session() as session:
                    video = await session.get(Video, video_id)
                    status = video.status

                if status == VideoStatus.READY.value:
                    result = await youtube_uploader.upload_and_record(
                        video_id,
                        account_id
                    )
                    if not result:
                        return False

            logger.info(
                "Відео успішно оброблено",
                video_id=video_id
            )

            return True

        except Exception as e:
            logger.error(
                "Помилка обробки відео",
                video_id=video_id,
                error=str(e)
            )
            return False

    def stop(self) -> None:
        """Зупиняє пайплайн після поточного етапу."""
        self._should_stop = True
        logger.info("Запит на зупинку пайплайна")

    async def get_status(self) -> Dict[str, Any]:
        """Повертає поточний статус пайплайна."""
        async with db.session() as session:
            # Підраховуємо відео за статусами
            videos_result = await session.execute(select(Video))
            videos = list(videos_result.scalars().all())

            status_counts = {}
            for status in VideoStatus:
                count = sum(1 for v in videos if v.status == status.value)
                status_counts[status.value] = count

            # Активні акаунти
            accounts_result = await session.execute(
                select(Account).where(Account.status == AccountStatus.ACTIVE.value)
            )
            active_accounts = len(list(accounts_result.scalars().all()))

        return {
            "is_running": self._is_running,
            "current_stage": self._current_stage.value if self._current_stage else None,
            "video_counts": status_counts,
            "active_accounts": active_accounts,
            "last_run": self._stats.to_dict() if self._stats else None
        }


# Глобальний екземпляр
pipeline = Pipeline()
