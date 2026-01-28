"""
Моделі бази даних для системи автоматизації YouTube Shorts.

Таблиці:
- videos: Інформація про знайдені/оброблені відео
- accounts: YouTube акаунти
- proxies: Проксі сервери
- uploads: Історія завантажень
- errors: Журнал помилок
- statistics: Статистика системи
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    JSON,
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    """Базовий клас для всіх моделей."""
    pass


class VideoStatus(str, Enum):
    """Статуси обробки відео."""
    DISCOVERED = "discovered"          # Знайдено
    DOWNLOADING = "downloading"        # Завантажується
    DOWNLOADED = "downloaded"          # Завантажено
    TRANSFORMING = "transforming"      # Трансформується
    TRANSFORMED = "transformed"        # Трансформовано
    TRANSCRIBING = "transcribing"      # Транскрибується
    TRANSCRIBED = "transcribed"        # Транскрибовано
    GENERATING_META = "generating_meta"  # Генерація метаданих
    READY = "ready"                    # Готово до завантаження
    UPLOADING = "uploading"            # Завантажується на YouTube
    UPLOADED = "uploaded"              # Завантажено
    FAILED = "failed"                  # Помилка
    SKIPPED = "skipped"                # Пропущено


class ProxyStatus(str, Enum):
    """Статуси проксі."""
    ACTIVE = "active"
    INACTIVE = "inactive"
    FAILED = "failed"
    TESTING = "testing"


class ProxyType(str, Enum):
    """Типи проксі."""
    HTTP = "http"
    HTTPS = "https"
    SOCKS4 = "socks4"
    SOCKS5 = "socks5"


class AccountStatus(str, Enum):
    """Статуси акаунтів."""
    ACTIVE = "active"
    PAUSED = "paused"
    QUOTA_EXCEEDED = "quota_exceeded"
    AUTH_REQUIRED = "auth_required"
    BANNED = "banned"


class Video(Base):
    """Модель відео."""

    __tablename__ = "videos"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Ідентифікатори
    tiktok_id = Column(String(64), unique=True, nullable=False, index=True)
    tiktok_url = Column(String(512), nullable=False)
    tiktok_author = Column(String(128))

    # Метадані TikTok
    original_title = Column(Text)
    original_description = Column(Text)
    views_count = Column(Integer, default=0)
    likes_count = Column(Integer, default=0)
    duration_seconds = Column(Float)

    # Шляхи до файлів
    original_path = Column(String(512))
    transformed_path = Column(String(512))
    transcript_path = Column(String(512))

    # Згенеровані метадані (EN)
    generated_title = Column(String(100))  # YouTube max 100 chars
    generated_description = Column(Text)
    generated_tags = Column(JSON)  # List[str]

    # Статус обробки
    status = Column(String(32), default=VideoStatus.DISCOVERED.value, index=True)
    error_message = Column(Text)
    retry_count = Column(Integer, default=0)

    # Часові мітки
    discovered_at = Column(DateTime, default=datetime.utcnow)
    downloaded_at = Column(DateTime)
    transformed_at = Column(DateTime)
    transcribed_at = Column(DateTime)
    metadata_generated_at = Column(DateTime)

    # Зв'язки
    uploads = relationship("Upload", back_populates="video", cascade="all, delete-orphan")

    # Індекси
    __table_args__ = (
        Index("idx_video_status_created", "status", "discovered_at"),
    )


class Account(Base):
    """Модель YouTube акаунта."""

    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Ідентифікація
    name = Column(String(128), unique=True, nullable=False)
    channel_id = Column(String(64))
    channel_title = Column(String(256))
    email = Column(String(256))

    # OAuth токени (зашифровані)
    credentials_path = Column(String(512))
    token_expiry = Column(DateTime)

    # Налаштування
    status = Column(String(32), default=AccountStatus.ACTIVE.value, index=True)
    daily_upload_limit = Column(Integer, default=10)
    uploads_today = Column(Integer, default=0)
    last_upload_reset = Column(DateTime, default=datetime.utcnow)

    # Розклад (cron-формат)
    upload_schedule = Column(String(64), default="0 */2 * * *")  # Кожні 2 години
    timezone = Column(String(64), default="America/New_York")

    # Брендинг
    watermark_path = Column(String(512))
    watermark_position = Column(String(32), default="bottom_right")
    watermark_opacity = Column(Float, default=0.7)

    # Проксі (зв'язок)
    proxy_id = Column(Integer, ForeignKey("proxies.id"), nullable=True)
    proxy = relationship("Proxy", back_populates="accounts")

    # Статистика
    total_uploads = Column(Integer, default=0)
    successful_uploads = Column(Integer, default=0)
    failed_uploads = Column(Integer, default=0)

    # Часові мітки
    created_at = Column(DateTime, default=datetime.utcnow)
    last_upload_at = Column(DateTime)
    last_active_at = Column(DateTime)

    # Зв'язки
    uploads = relationship("Upload", back_populates="account", cascade="all, delete-orphan")

    # Індекси
    __table_args__ = (
        Index("idx_account_status", "status"),
    )


class Proxy(Base):
    """Модель проксі-сервера."""

    __tablename__ = "proxies"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Конфігурація
    name = Column(String(128))
    proxy_type = Column(String(16), default=ProxyType.HTTP.value)
    host = Column(String(256), nullable=False)
    port = Column(Integer, nullable=False)
    username = Column(String(128))
    password = Column(String(256))  # Зашифрований

    # Статус
    status = Column(String(32), default=ProxyStatus.ACTIVE.value, index=True)
    failure_count = Column(Integer, default=0)
    last_failure_reason = Column(Text)

    # Перевірка здоров'я
    last_health_check = Column(DateTime)
    last_successful_check = Column(DateTime)
    response_time_ms = Column(Integer)

    # Статистика використання
    total_requests = Column(Integer, default=0)
    successful_requests = Column(Integer, default=0)
    failed_requests = Column(Integer, default=0)

    # Налаштування
    is_residential = Column(Boolean, default=False)
    is_mobile = Column(Boolean, default=False)
    country_code = Column(String(2), default="US")

    # Часові мітки
    created_at = Column(DateTime, default=datetime.utcnow)

    # Зв'язки
    accounts = relationship("Account", back_populates="proxy")

    # Унікальність
    __table_args__ = (
        UniqueConstraint("host", "port", name="uq_proxy_host_port"),
    )

    @property
    def url(self) -> str:
        """Повертає URL проксі."""
        auth = ""
        if self.username and self.password:
            auth = f"{self.username}:{self.password}@"
        return f"{self.proxy_type}://{auth}{self.host}:{self.port}"


class Upload(Base):
    """Модель запису про завантаження."""

    __tablename__ = "uploads"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Зв'язки
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=False)
    video = relationship("Video", back_populates="uploads")

    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    account = relationship("Account", back_populates="uploads")

    # YouTube дані
    youtube_video_id = Column(String(32))
    youtube_url = Column(String(256))

    # Метадані, використані при завантаженні
    title_used = Column(String(100))
    description_used = Column(Text)
    tags_used = Column(JSON)

    # Статус
    status = Column(String(32), index=True)
    error_message = Column(Text)
    retry_count = Column(Integer, default=0)

    # Проксі, використаний для завантаження
    proxy_used = Column(String(512))

    # Часові мітки
    started_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime)

    # Унікальність (одне відео на акаунт)
    __table_args__ = (
        UniqueConstraint("video_id", "account_id", name="uq_upload_video_account"),
        Index("idx_upload_status", "status"),
    )


class Error(Base):
    """Модель журналу помилок."""

    __tablename__ = "errors"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Контекст
    component = Column(String(64), index=True)  # scheduler, pipeline, youtube, etc.
    operation = Column(String(128))

    # Пов'язані сутності
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=True)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=True)
    proxy_id = Column(Integer, ForeignKey("proxies.id"), nullable=True)

    # Деталі помилки
    error_type = Column(String(128))
    error_message = Column(Text)
    stack_trace = Column(Text)

    # Контекстні дані
    context_data = Column(JSON)

    # Часові мітки
    occurred_at = Column(DateTime, default=datetime.utcnow, index=True)

    # Індекси
    __table_args__ = (
        Index("idx_error_component_time", "component", "occurred_at"),
    )


class Statistics(Base):
    """Модель статистики системи."""

    __tablename__ = "statistics"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Період
    date = Column(DateTime, nullable=False, index=True)
    period_type = Column(String(16), default="daily")  # hourly, daily, weekly

    # Метрики відео
    videos_discovered = Column(Integer, default=0)
    videos_downloaded = Column(Integer, default=0)
    videos_transformed = Column(Integer, default=0)
    videos_transcribed = Column(Integer, default=0)
    videos_ready = Column(Integer, default=0)
    videos_uploaded = Column(Integer, default=0)
    videos_failed = Column(Integer, default=0)

    # Метрики акаунтів
    active_accounts = Column(Integer, default=0)
    uploads_per_account = Column(JSON)  # Dict[account_id, count]

    # Метрики проксі
    active_proxies = Column(Integer, default=0)
    proxy_failures = Column(Integer, default=0)

    # Продуктивність
    avg_download_time_sec = Column(Float)
    avg_transform_time_sec = Column(Float)
    avg_transcribe_time_sec = Column(Float)
    avg_upload_time_sec = Column(Float)

    # Унікальність
    __table_args__ = (
        UniqueConstraint("date", "period_type", name="uq_stats_date_period"),
    )


class ScheduledTask(Base):
    """Модель запланованих задач."""

    __tablename__ = "scheduled_tasks"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Ідентифікація
    task_type = Column(String(64), nullable=False)  # fetch, upload, health_check

    # Прив'язка до акаунта (опціонально)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=True)

    # Розклад
    cron_expression = Column(String(64))
    next_run_at = Column(DateTime, index=True)
    last_run_at = Column(DateTime)

    # Статус
    is_active = Column(Boolean, default=True)
    is_running = Column(Boolean, default=False)

    # Результат останнього запуску
    last_result = Column(String(32))
    last_error = Column(Text)

    # Часові мітки
    created_at = Column(DateTime, default=datetime.utcnow)


class Queue(Base):
    """Модель черги завантажень."""

    __tablename__ = "upload_queue"

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Зв'язки
    video_id = Column(Integer, ForeignKey("videos.id"), nullable=False)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)

    # Пріоритет і порядок
    priority = Column(Integer, default=0, index=True)
    position = Column(Integer, default=0)

    # Статус
    status = Column(String(32), default="pending", index=True)  # pending, processing, completed, failed

    # Часові мітки
    added_at = Column(DateTime, default=datetime.utcnow)
    scheduled_for = Column(DateTime)

    # Унікальність
    __table_args__ = (
        UniqueConstraint("video_id", "account_id", name="uq_queue_video_account"),
        Index("idx_queue_priority_position", "priority", "position"),
    )
