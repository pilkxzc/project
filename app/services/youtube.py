"""
Сервіс завантаження відео на YouTube.

Підтримує:
- Мульти-акаунт завантаження
- OAuth2 автентифікація
- Завантаження через проксі
- Черги та ліміти
"""

import asyncio
import json
import os
import pickle
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from sqlalchemy import select, update

from app.config import settings
from app.database import db
from app.models import Account, AccountStatus, Proxy, Upload, Video, VideoStatus, Queue
from app.services.proxy_manager import proxy_manager

logger = structlog.get_logger(__name__)

# YouTube API scopes
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/youtube.force-ssl"
]


class YouTubeUploadError(Exception):
    """Помилка завантаження на YouTube."""
    pass


class QuotaExceededError(YouTubeUploadError):
    """Квота API вичерпана."""
    pass


class YouTubeUploader:
    """
    Сервіс завантаження на YouTube з підтримкою мульти-акаунтів.

    Особливості:
    - OAuth2 автентифікація per-account
    - Проксі підтримка
    - Автоматичне керування квотами
    - Паралельні завантаження
    """

    def __init__(self):
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_uploads)
        self._executor = ThreadPoolExecutor(max_workers=4)
        self._credentials_cache: Dict[int, Credentials] = {}

    async def _get_credentials(
        self,
        account: Account
    ) -> Credentials:
        """Отримує або оновлює OAuth2 credentials для акаунта."""
        # Перевіряємо кеш
        if account.id in self._credentials_cache:
            creds = self._credentials_cache[account.id]
            if creds.valid:
                return creds

        # Завантажуємо з файлу
        creds = None
        token_path = Path(account.credentials_path) if account.credentials_path else None

        if token_path and token_path.exists():
            with open(token_path, "rb") as f:
                creds = pickle.load(f)

        # Оновлюємо якщо потрібно
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                logger.info(
                    "Токен оновлено",
                    account_id=account.id,
                    account_name=account.name
                )
            except Exception as e:
                logger.error(
                    "Помилка оновлення токена",
                    account_id=account.id,
                    error=str(e)
                )
                creds = None

        if not creds or not creds.valid:
            raise YouTubeUploadError(
                f"Недійсні credentials для акаунта {account.name}. "
                "Потрібна повторна авторизація."
            )

        # Зберігаємо оновлений токен
        if token_path:
            with open(token_path, "wb") as f:
                pickle.dump(creds, f)

        # Кешуємо
        self._credentials_cache[account.id] = creds

        return creds

    async def authorize_account(
        self,
        account_id: int,
        client_secrets_path: str
    ) -> bool:
        """
        Виконує OAuth2 авторизацію для акаунта.

        Відкриває браузер для входу та зберігає токени.

        Args:
            account_id: ID акаунта в базі
            client_secrets_path: Шлях до client_secrets.json

        Returns:
            True якщо успішно
        """
        async with db.session() as session:
            account = await session.get(Account, account_id)

            if not account:
                raise ValueError(f"Акаунт {account_id} не знайдено")

            # Запускаємо OAuth flow
            flow = InstalledAppFlow.from_client_secrets_file(
                client_secrets_path,
                scopes=YOUTUBE_SCOPES
            )

            # Це відкриє браузер
            creds = await asyncio.get_event_loop().run_in_executor(
                self._executor,
                flow.run_local_server,
                {"port": 0}
            )

            # Зберігаємо токен
            token_path = settings.tokens_dir / f"youtube_{account.name}.pickle"

            with open(token_path, "wb") as f:
                pickle.dump(creds, f)

            # Оновлюємо акаунт
            account.credentials_path = str(token_path)
            account.token_expiry = creds.expiry
            account.status = AccountStatus.ACTIVE.value

            # Отримуємо інформацію про канал
            try:
                youtube = build("youtube", "v3", credentials=creds)
                channels = youtube.channels().list(part="snippet", mine=True).execute()

                if channels.get("items"):
                    channel = channels["items"][0]
                    account.channel_id = channel["id"]
                    account.channel_title = channel["snippet"]["title"]

                    logger.info(
                        "Канал авторизовано",
                        account_id=account_id,
                        channel_title=account.channel_title
                    )
            except Exception as e:
                logger.warning(
                    "Не вдалося отримати інформацію про канал",
                    error=str(e)
                )

            return True

    def _upload_video_sync(
        self,
        credentials: Credentials,
        video_path: str,
        title: str,
        description: str,
        tags: List[str],
        category_id: int = 22,
        privacy_status: str = "public"
    ) -> Dict[str, Any]:
        """Синхронне завантаження відео (для executor)."""
        youtube = build("youtube", "v3", credentials=credentials)

        # Метадані відео
        body = {
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": str(category_id),
                "defaultLanguage": "en",
                "defaultAudioLanguage": "en"
            },
            "status": {
                "privacyStatus": privacy_status,
                "selfDeclaredMadeForKids": False,
                "madeForKids": False
            }
        }

        # Медіа файл
        media = MediaFileUpload(
            video_path,
            mimetype="video/mp4",
            resumable=True,
            chunksize=10 * 1024 * 1024  # 10MB chunks
        )

        # Виконуємо завантаження
        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media
        )

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.debug(f"Завантажено {int(status.progress() * 100)}%")

        return response

    async def upload_video(
        self,
        account: Account,
        video: Video,
        proxy: Optional[Proxy] = None
    ) -> str:
        """
        Завантажує відео на YouTube.

        Args:
            account: Акаунт для завантаження
            video: Відео для завантаження
            proxy: Проксі для завантаження (опціонально)

        Returns:
            YouTube video ID

        Raises:
            YouTubeUploadError: При помилці завантаження
        """
        async with self._semaphore:
            # Перевіряємо ліміти
            if not await self._check_account_limits(account):
                raise QuotaExceededError(
                    f"Акаунт {account.name} досяг денного ліміту"
                )

            # Отримуємо credentials
            credentials = await self._get_credentials(account)

            # Визначаємо файл для завантаження
            video_path = video.transformed_path or video.original_path

            if not video_path or not os.path.exists(video_path):
                raise YouTubeUploadError(
                    f"Відео файл не знайдено: {video_path}"
                )

            # Отримуємо метадані
            title = video.generated_title or video.original_title or "Untitled"
            description = video.generated_description or ""
            tags = video.generated_tags or []

            # Додаємо стандартні теги
            standard_tags = ["shorts", "viral"]
            for tag in standard_tags:
                if tag not in tags:
                    tags.append(tag)

            logger.info(
                "Запуск завантаження на YouTube",
                account_name=account.name,
                video_id=video.id,
                title=title
            )

            try:
                # Виконуємо завантаження в executor
                response = await asyncio.get_event_loop().run_in_executor(
                    self._executor,
                    self._upload_video_sync,
                    credentials,
                    video_path,
                    title,
                    description,
                    tags,
                    settings.youtube_category_id,
                    settings.youtube_privacy_status
                )

                youtube_id = response["id"]

                logger.info(
                    "Відео завантажено на YouTube",
                    youtube_id=youtube_id,
                    account_name=account.name,
                    video_id=video.id
                )

                # Оновлюємо лічильники акаунта
                await self._update_account_counters(account.id)

                return youtube_id

            except Exception as e:
                error_msg = str(e)

                # Перевіряємо на квоту
                if "quotaExceeded" in error_msg or "quota" in error_msg.lower():
                    raise QuotaExceededError(f"Квота вичерпана: {error_msg}")

                raise YouTubeUploadError(f"Помилка завантаження: {error_msg}")

    async def _check_account_limits(self, account: Account) -> bool:
        """Перевіряє чи акаунт не перевищив ліміти."""
        async with db.session() as session:
            acc = await session.get(Account, account.id)

            if not acc:
                return False

            # Скидаємо лічильник якщо новий день
            now = datetime.utcnow()
            if acc.last_upload_reset:
                if now.date() > acc.last_upload_reset.date():
                    acc.uploads_today = 0
                    acc.last_upload_reset = now

            # Перевіряємо ліміт
            return acc.uploads_today < acc.daily_upload_limit

    async def _update_account_counters(self, account_id: int) -> None:
        """Оновлює лічильники акаунта після завантаження."""
        async with db.session() as session:
            account = await session.get(Account, account_id)

            if account:
                account.uploads_today += 1
                account.total_uploads += 1
                account.successful_uploads += 1
                account.last_upload_at = datetime.utcnow()
                account.last_active_at = datetime.utcnow()

    async def upload_and_record(
        self,
        video_id: int,
        account_id: int
    ) -> Optional[str]:
        """
        Завантажує відео та записує результат в БД.

        Args:
            video_id: ID відео
            account_id: ID акаунта

        Returns:
            YouTube video ID або None
        """
        async with db.session() as session:
            video = await session.get(Video, video_id)
            account = await session.get(Account, account_id)

            if not video or not account:
                logger.error(
                    "Відео або акаунт не знайдено",
                    video_id=video_id,
                    account_id=account_id
                )
                return None

            # Отримуємо проксі для акаунта
            proxy = None
            if account.proxy_id:
                proxy = await session.get(Proxy, account.proxy_id)

            # Створюємо запис завантаження
            upload = Upload(
                video_id=video.id,
                account_id=account.id,
                title_used=video.generated_title,
                description_used=video.generated_description,
                tags_used=video.generated_tags,
                status="uploading",
                proxy_used=proxy.url if proxy else None,
                started_at=datetime.utcnow()
            )
            session.add(upload)
            await session.flush()

            # Оновлюємо статус відео
            video.status = VideoStatus.UPLOADING.value
            await session.commit()

            try:
                # Завантажуємо
                youtube_id = await self.upload_video(
                    account=account,
                    video=video,
                    proxy=proxy
                )

                # Оновлюємо запис
                upload.youtube_video_id = youtube_id
                upload.youtube_url = f"https://youtube.com/shorts/{youtube_id}"
                upload.status = "completed"
                upload.completed_at = datetime.utcnow()

                video.status = VideoStatus.UPLOADED.value

                logger.info(
                    "Завантаження завершено",
                    video_id=video_id,
                    account_name=account.name,
                    youtube_url=upload.youtube_url
                )

                return youtube_id

            except QuotaExceededError as e:
                upload.status = "quota_exceeded"
                upload.error_message = str(e)

                account.status = AccountStatus.QUOTA_EXCEEDED.value

                logger.warning(
                    "Квота акаунта вичерпана",
                    account_id=account_id,
                    account_name=account.name
                )

                return None

            except YouTubeUploadError as e:
                upload.status = "failed"
                upload.error_message = str(e)
                upload.retry_count += 1

                video.status = VideoStatus.READY.value  # Повертаємо в чергу
                video.retry_count += 1

                account.failed_uploads += 1

                logger.error(
                    "Помилка завантаження",
                    video_id=video_id,
                    error=str(e)
                )

                return None

    async def process_upload_queue(
        self,
        limit: int = 10
    ) -> Dict[str, int]:
        """
        Обробляє чергу завантажень.

        Returns:
            Статистика: total, success, failed, quota_exceeded
        """
        stats = {
            "total": 0,
            "success": 0,
            "failed": 0,
            "quota_exceeded": 0
        }

        async with db.session() as session:
            # Отримуємо готові відео
            videos_result = await session.execute(
                select(Video)
                .where(Video.status == VideoStatus.READY.value)
                .where(Video.retry_count < 3)
                .limit(limit)
            )
            videos = list(videos_result.scalars().all())

            # Отримуємо активні акаунти
            accounts_result = await session.execute(
                select(Account)
                .where(Account.status == AccountStatus.ACTIVE.value)
            )
            accounts = list(accounts_result.scalars().all())

        if not videos:
            logger.info("Немає відео для завантаження")
            return stats

        if not accounts:
            logger.warning("Немає активних акаунтів")
            return stats

        stats["total"] = len(videos)

        # Розподіляємо відео по акаунтах
        account_index = 0

        for video in videos:
            # Вибираємо акаунт (round-robin)
            account = accounts[account_index % len(accounts)]
            account_index += 1

            # Перевіряємо чи не завантажували вже це відео на цей акаунт
            async with db.session() as session:
                existing = await session.execute(
                    select(Upload)
                    .where(Upload.video_id == video.id)
                    .where(Upload.account_id == account.id)
                    .where(Upload.status == "completed")
                )
                if existing.scalar_one_or_none():
                    logger.debug(
                        "Відео вже завантажено на цей акаунт",
                        video_id=video.id,
                        account_id=account.id
                    )
                    continue

            result = await self.upload_and_record(video.id, account.id)

            if result:
                stats["success"] += 1
            else:
                stats["failed"] += 1

            # Пауза між завантаженнями
            await asyncio.sleep(5)

        logger.info("Обробка черги завершена", **stats)

        return stats

    async def get_upload_statistics(self) -> Dict[str, Any]:
        """Повертає статистику завантажень."""
        async with db.session() as session:
            # Загальна статистика
            total_uploads = await session.execute(
                select(Upload).where(Upload.status == "completed")
            )

            today = datetime.utcnow().date()
            today_uploads = await session.execute(
                select(Upload)
                .where(Upload.status == "completed")
                .where(Upload.completed_at >= datetime.combine(today, datetime.min.time()))
            )

            accounts = await session.execute(
                select(Account)
            )

            return {
                "total_uploads": len(list(total_uploads.scalars().all())),
                "today_uploads": len(list(today_uploads.scalars().all())),
                "total_accounts": len(list(accounts.scalars().all())),
            }

    async def cleanup(self):
        """Очищення ресурсів."""
        self._executor.shutdown(wait=False)
        self._credentials_cache.clear()


# Глобальний екземпляр
youtube_uploader = YouTubeUploader()
