"""
Сервіс завантаження відео з TikTok.

Використовує yt-dlp для надійного завантаження з підтримкою проксі.
Зберігає оригінальні відео у визначену директорію.
"""

import asyncio
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import structlog
from sqlalchemy import select

from app.config import settings
from app.database import db
from app.models import Video, VideoStatus
from app.services.proxy_manager import proxy_manager

logger = structlog.get_logger(__name__)


class DownloadError(Exception):
    """Помилка завантаження відео."""
    pass


class VideoDownloader:
    """
    Сервіс завантаження TikTok відео.

    Особливості:
    - Асинхронне завантаження через yt-dlp
    - Підтримка проксі
    - Автоматичні повторні спроби
    - Збереження з унікальними іменами
    """

    def __init__(self):
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_downloads)
        self._download_dir = settings.videos_dir / "originals"
        self._download_dir.mkdir(parents=True, exist_ok=True)

    async def download_video(
        self,
        video: Video,
        proxy=None,
        max_retries: int = 3
    ) -> str:
        """
        Завантажує одне відео.

        Args:
            video: Об'єкт Video з бази даних
            proxy: Проксі для завантаження (опціонально)
            max_retries: Максимум повторних спроб

        Returns:
            Шлях до завантаженого файлу

        Raises:
            DownloadError: Якщо завантаження не вдалося
        """
        async with self._semaphore:
            for attempt in range(max_retries):
                try:
                    return await self._do_download(video, proxy)
                except Exception as e:
                    logger.warning(
                        "Спроба завантаження не вдалася",
                        video_id=video.id,
                        tiktok_id=video.tiktok_id,
                        attempt=attempt + 1,
                        max_retries=max_retries,
                        error=str(e)
                    )
                    if attempt < max_retries - 1:
                        await asyncio.sleep(2 ** attempt)  # Exponential backoff
                    else:
                        raise DownloadError(f"Не вдалося завантажити після {max_retries} спроб: {e}")

    async def _do_download(
        self,
        video: Video,
        proxy=None
    ) -> str:
        """Виконує фактичне завантаження."""
        import subprocess

        # Генеруємо унікальне ім'я файлу
        file_id = str(uuid.uuid4())[:8]
        output_template = str(self._download_dir / f"{video.tiktok_id}_{file_id}.%(ext)s")

        # Формуємо команду yt-dlp
        cmd = [
            "yt-dlp",
            "--no-playlist",
            "--no-warnings",
            "-f", "best[ext=mp4]/best",  # Найкраща якість в mp4
            "--merge-output-format", "mp4",
            "-o", output_template,
            "--no-progress",
            video.tiktok_url
        ]

        # Додаємо проксі якщо є
        if proxy:
            cmd.extend(["--proxy", proxy.url])

        logger.info(
            "Запуск завантаження",
            video_id=video.id,
            tiktok_id=video.tiktok_id,
            url=video.tiktok_url
        )

        # Виконуємо завантаження
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )

        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            error_msg = stderr.decode() if stderr else stdout.decode()
            raise DownloadError(f"yt-dlp помилка (код {proc.returncode}): {error_msg}")

        # Знаходимо завантажений файл
        downloaded_file = self._find_downloaded_file(video.tiktok_id, file_id)

        if not downloaded_file:
            raise DownloadError("Файл не знайдено після завантаження")

        logger.info(
            "Відео завантажено успішно",
            video_id=video.id,
            tiktok_id=video.tiktok_id,
            file=str(downloaded_file),
            size_mb=downloaded_file.stat().st_size / (1024 * 1024)
        )

        return str(downloaded_file)

    def _find_downloaded_file(
        self,
        tiktok_id: str,
        file_id: str
    ) -> Optional[Path]:
        """Знаходить завантажений файл за шаблоном."""
        pattern = f"{tiktok_id}_{file_id}.*"

        for file in self._download_dir.glob(pattern):
            if file.is_file() and file.suffix.lower() in ['.mp4', '.webm', '.mkv']:
                return file

        return None

    async def download_and_update(
        self,
        video_id: int,
        proxy=None
    ) -> bool:
        """
        Завантажує відео та оновлює статус в БД.

        Args:
            video_id: ID відео в базі даних
            proxy: Проксі для завантаження

        Returns:
            True якщо успішно, False якщо помилка
        """
        async with db.session() as session:
            video = await session.get(Video, video_id)

            if not video:
                logger.error("Відео не знайдено", video_id=video_id)
                return False

            # Оновлюємо статус
            video.status = VideoStatus.DOWNLOADING.value
            await session.commit()

            try:
                # Якщо проксі не вказано, отримуємо автоматично
                if not proxy:
                    proxies = await proxy_manager.get_active_proxies()
                    proxy = proxies[0] if proxies else None

                # Завантажуємо
                file_path = await self.download_video(video, proxy)

                # Оновлюємо запис
                video.original_path = file_path
                video.status = VideoStatus.DOWNLOADED.value
                video.downloaded_at = datetime.utcnow()

                logger.info(
                    "Відео готове до трансформації",
                    video_id=video_id,
                    path=file_path
                )

                return True

            except DownloadError as e:
                video.status = VideoStatus.FAILED.value
                video.error_message = str(e)
                video.retry_count += 1

                logger.error(
                    "Помилка завантаження відео",
                    video_id=video_id,
                    error=str(e)
                )

                return False

    async def download_batch(
        self,
        limit: int = 10
    ) -> dict:
        """
        Завантажує пакет відео з черги.

        Args:
            limit: Максимальна кількість відео для завантаження

        Returns:
            Статистика завантаження
        """
        stats = {
            "total": 0,
            "success": 0,
            "failed": 0
        }

        async with db.session() as session:
            # Отримуємо відео для завантаження
            result = await session.execute(
                select(Video)
                .where(Video.status == VideoStatus.DISCOVERED.value)
                .where(Video.retry_count < 3)
                .order_by(Video.views_count.desc())
                .limit(limit)
            )
            videos = list(result.scalars().all())

        if not videos:
            logger.info("Немає відео для завантаження")
            return stats

        logger.info(
            "Запуск пакетного завантаження",
            count=len(videos)
        )

        stats["total"] = len(videos)

        # Завантажуємо паралельно
        tasks = [
            self.download_and_update(video.id)
            for video in videos
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if result is True:
                stats["success"] += 1
            else:
                stats["failed"] += 1

        logger.info(
            "Пакетне завантаження завершено",
            **stats
        )

        return stats

    async def cleanup_old_originals(
        self,
        days: int = 7
    ) -> int:
        """
        Видаляє старі оригінальні файли.

        Args:
            days: Вік файлів для видалення (днів)

        Returns:
            Кількість видалених файлів
        """
        from datetime import timedelta

        cutoff = datetime.utcnow() - timedelta(days=days)
        deleted = 0

        for file in self._download_dir.iterdir():
            if file.is_file():
                mtime = datetime.fromtimestamp(file.stat().st_mtime)
                if mtime < cutoff:
                    try:
                        file.unlink()
                        deleted += 1
                        logger.debug("Видалено старий файл", file=str(file))
                    except Exception as e:
                        logger.warning(
                            "Не вдалося видалити файл",
                            file=str(file),
                            error=str(e)
                        )

        if deleted > 0:
            logger.info("Очищено старі файли", count=deleted)

        return deleted


# Глобальний екземпляр
video_downloader = VideoDownloader()
