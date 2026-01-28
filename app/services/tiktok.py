"""
Сервіс пошуку та отримання TikTok відео.

Використовує yt-dlp для пошуку трендових відео за хештегами.
Всі запити виконуються через проксі.
"""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import aiohttp
import structlog
from sqlalchemy import select

from app.config import settings
from app.database import db
from app.models import Video, VideoStatus
from app.services.proxy_manager import proxy_manager

logger = structlog.get_logger(__name__)


@dataclass
class TikTokVideoInfo:
    """Інформація про TikTok відео."""
    video_id: str
    url: str
    author: str
    title: str
    description: str
    views: int
    likes: int
    duration: float
    thumbnail_url: Optional[str] = None
    hashtags: List[str] = None

    def __post_init__(self):
        if self.hashtags is None:
            self.hashtags = []


class TikTokFetcher:
    """
    Сервіс пошуку TikTok відео.

    Шукає трендові відео за хештегами та зберігає їх у базу даних
    для подальшої обробки.
    """

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None

    async def _get_session(self, proxy=None) -> aiohttp.ClientSession:
        """Отримує HTTP сесію з проксі."""
        connector = None
        if proxy:
            connector = proxy_manager.get_aiohttp_connector(proxy)

        return aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=settings.proxy_timeout)
        )

    async def fetch_trending_videos(
        self,
        hashtags: Optional[List[str]] = None,
        min_views: Optional[int] = None,
        max_duration: Optional[int] = None,
        limit: Optional[int] = None
    ) -> List[TikTokVideoInfo]:
        """
        Отримує трендові відео за хештегами.

        Args:
            hashtags: Список хештегів для пошуку
            min_views: Мінімальна кількість переглядів
            max_duration: Максимальна тривалість (секунди)
            limit: Максимальна кількість відео

        Returns:
            Список інформації про відео
        """
        hashtags = hashtags or settings.tiktok_hashtags
        min_views = min_views or settings.tiktok_min_views
        max_duration = max_duration or settings.tiktok_max_duration
        limit = limit or settings.tiktok_videos_per_fetch

        logger.info(
            "Пошук TikTok відео",
            hashtags=hashtags,
            min_views=min_views,
            max_duration=max_duration,
            limit=limit
        )

        # Отримуємо проксі для запиту
        proxies = await proxy_manager.get_active_proxies()
        if not proxies:
            logger.warning("Немає доступних проксі для TikTok")
            proxy = None
        else:
            proxy = proxies[0]

        all_videos = []

        for hashtag in hashtags:
            try:
                videos = await self._fetch_hashtag_videos(
                    hashtag=hashtag,
                    proxy=proxy,
                    limit=limit // len(hashtags) + 1
                )

                # Фільтруємо за критеріями
                filtered = [
                    v for v in videos
                    if v.views >= min_views and v.duration <= max_duration
                ]

                all_videos.extend(filtered)

                logger.info(
                    "Знайдено відео за хештегом",
                    hashtag=hashtag,
                    found=len(videos),
                    filtered=len(filtered)
                )

            except Exception as e:
                logger.error(
                    "Помилка пошуку за хештегом",
                    hashtag=hashtag,
                    error=str(e)
                )
                continue

            # Невелика затримка між запитами
            await asyncio.sleep(1)

        # Видаляємо дублікати
        seen_ids = set()
        unique_videos = []
        for v in all_videos:
            if v.video_id not in seen_ids:
                seen_ids.add(v.video_id)
                unique_videos.append(v)

        # Обмежуємо кількість
        return unique_videos[:limit]

    async def _fetch_hashtag_videos(
        self,
        hashtag: str,
        proxy=None,
        limit: int = 10
    ) -> List[TikTokVideoInfo]:
        """
        Отримує відео за конкретним хештегом.

        Використовує TikTok API через yt-dlp або прямі запити.
        """
        videos = []

        # Метод 1: Використання yt-dlp як subprocess
        try:
            videos = await self._fetch_via_ytdlp(hashtag, proxy, limit)
            if videos:
                return videos
        except Exception as e:
            logger.warning(f"yt-dlp метод не спрацював: {e}")

        # Метод 2: Прямий запит до TikTok API (fallback)
        try:
            videos = await self._fetch_via_api(hashtag, proxy, limit)
        except Exception as e:
            logger.warning(f"API метод не спрацював: {e}")

        return videos

    async def _fetch_via_ytdlp(
        self,
        hashtag: str,
        proxy=None,
        limit: int = 10
    ) -> List[TikTokVideoInfo]:
        """Отримує відео через yt-dlp."""
        import subprocess

        url = f"https://www.tiktok.com/tag/{hashtag}"

        cmd = [
            "yt-dlp",
            "--dump-json",
            "--flat-playlist",
            f"--playlist-end={limit}",
            "--no-download",
            url
        ]

        if proxy:
            cmd.extend(["--proxy", proxy.url])

        logger.debug("Запуск yt-dlp", command=" ".join(cmd))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )

        stdout, stderr = await proc.communicate()

        if proc.returncode != 0:
            error_msg = stderr.decode() if stderr else "Unknown error"
            raise RuntimeError(f"yt-dlp помилка: {error_msg}")

        videos = []
        for line in stdout.decode().strip().split('\n'):
            if not line:
                continue
            try:
                data = json.loads(line)
                video = self._parse_ytdlp_entry(data)
                if video:
                    videos.append(video)
            except json.JSONDecodeError:
                continue

        return videos

    def _parse_ytdlp_entry(self, data: Dict[str, Any]) -> Optional[TikTokVideoInfo]:
        """Парсить запис yt-dlp у TikTokVideoInfo."""
        try:
            video_id = data.get("id") or data.get("display_id")
            if not video_id:
                return None

            # Витягуємо хештеги з опису
            description = data.get("description", "") or ""
            hashtags = re.findall(r'#(\w+)', description)

            return TikTokVideoInfo(
                video_id=str(video_id),
                url=data.get("webpage_url") or f"https://www.tiktok.com/@{data.get('uploader', 'user')}/video/{video_id}",
                author=data.get("uploader") or data.get("creator") or "unknown",
                title=data.get("title") or data.get("fulltitle") or "",
                description=description,
                views=data.get("view_count") or 0,
                likes=data.get("like_count") or 0,
                duration=data.get("duration") or 0,
                thumbnail_url=data.get("thumbnail"),
                hashtags=hashtags
            )
        except Exception as e:
            logger.warning(f"Помилка парсингу yt-dlp entry: {e}")
            return None

    async def _fetch_via_api(
        self,
        hashtag: str,
        proxy=None,
        limit: int = 10
    ) -> List[TikTokVideoInfo]:
        """
        Отримує відео через неофіційний API.

        Це резервний метод, який може потребувати оновлення
        при зміні API TikTok.
        """
        # TikTok API endpoint для challenge/hashtag
        # Примітка: API може змінюватися, потрібен моніторинг

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
        }

        videos = []

        async with await self._get_session(proxy) as session:
            # Спроба отримати challenge ID
            challenge_url = f"https://www.tiktok.com/api/challenge/detail/?challengeName={hashtag}"

            try:
                async with session.get(challenge_url, headers=headers) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        # Парсинг відповіді залежить від структури API
                        logger.debug("Challenge API відповідь", data=data)
            except Exception as e:
                logger.warning(f"Challenge API помилка: {e}")

        return videos

    async def save_discovered_videos(
        self,
        videos: List[TikTokVideoInfo]
    ) -> int:
        """
        Зберігає знайдені відео в базу даних.

        Пропускає відео, які вже є в базі (за tiktok_id).

        Returns:
            Кількість збережених нових відео
        """
        saved_count = 0

        async with db.session() as session:
            for video_info in videos:
                # Перевіряємо чи відео вже є в базі
                existing = await session.execute(
                    select(Video).where(Video.tiktok_id == video_info.video_id)
                )
                if existing.scalar_one_or_none():
                    logger.debug(
                        "Відео вже в базі, пропускаємо",
                        tiktok_id=video_info.video_id
                    )
                    continue

                # Створюємо новий запис
                video = Video(
                    tiktok_id=video_info.video_id,
                    tiktok_url=video_info.url,
                    tiktok_author=video_info.author,
                    original_title=video_info.title,
                    original_description=video_info.description,
                    views_count=video_info.views,
                    likes_count=video_info.likes,
                    duration_seconds=video_info.duration,
                    status=VideoStatus.DISCOVERED.value,
                    discovered_at=datetime.utcnow()
                )

                session.add(video)
                saved_count += 1

                logger.info(
                    "Збережено нове відео",
                    tiktok_id=video_info.video_id,
                    author=video_info.author,
                    views=video_info.views
                )

        logger.info(
            "Завершено збереження відео",
            total_processed=len(videos),
            saved=saved_count
        )

        return saved_count

    async def get_pending_videos(
        self,
        limit: int = 10
    ) -> List[Video]:
        """Отримує відео, які чекають на завантаження."""
        async with db.session() as session:
            result = await session.execute(
                select(Video)
                .where(Video.status == VideoStatus.DISCOVERED.value)
                .order_by(Video.views_count.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    async def fetch_and_save(self) -> int:
        """
        Повний цикл: пошук та збереження відео.

        Returns:
            Кількість нових збережених відео
        """
        videos = await self.fetch_trending_videos()
        return await self.save_discovered_videos(videos)


# Глобальний екземпляр
tiktok_fetcher = TikTokFetcher()
