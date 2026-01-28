"""
Конфігурація системи автоматизації YouTube Shorts.

Всі налаштування завантажуються з .env файлу або змінних середовища.
Система підтримує SQLite та PostgreSQL.
"""

from enum import Enum
from pathlib import Path
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ProxyStrategy(str, Enum):
    """Стратегії ротації проксі."""
    STATIC = "static"
    ROUND_ROBIN = "round_robin"
    RANDOM = "random"


class LogFormat(str, Enum):
    """Формати логування."""
    JSON = "json"
    TEXT = "text"


class Settings(BaseSettings):
    """Головні налаштування системи."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )

    # === БАЗА ДАНИХ ===
    database_url: str = Field(
        default="sqlite+aiosqlite:///./data/database.db",
        description="URL підключення до бази даних"
    )

    # === OLLAMA ===
    ollama_host: str = Field(
        default="http://ollama:11434",
        description="Адреса сервера Ollama"
    )
    ollama_model: str = Field(
        default="llama3",
        description="Модель для генерації метаданих"
    )
    ollama_timeout: int = Field(
        default=120,
        description="Таймаут запиту до Ollama (секунди)"
    )

    # === WHISPER ===
    whisper_model: str = Field(
        default="base",
        description="Модель Whisper (tiny, base, small, medium, large)"
    )
    whisper_device: str = Field(
        default="cpu",
        description="Пристрій для Whisper (cpu, cuda)"
    )
    whisper_compute_type: str = Field(
        default="int8",
        description="Тип обчислень Whisper"
    )

    # === FFMPEG ===
    ffmpeg_path: str = Field(
        default="ffmpeg",
        description="Шлях до ffmpeg"
    )
    ffprobe_path: str = Field(
        default="ffprobe",
        description="Шлях до ffprobe"
    )

    # === ШЛЯХИ ДО ДАНИХ ===
    data_dir: Path = Field(
        default=Path("/data"),
        description="Головна директорія даних"
    )
    videos_dir: Path = Field(
        default=Path("/data/videos"),
        description="Директорія для відео"
    )
    transcripts_dir: Path = Field(
        default=Path("/data/transcripts"),
        description="Директорія для транскриптів"
    )
    tokens_dir: Path = Field(
        default=Path("/data/tokens"),
        description="Директорія для OAuth токенів"
    )
    models_dir: Path = Field(
        default=Path("/data/models"),
        description="Директорія для моделей"
    )

    # === ПЛАНУВАЛЬНИК ===
    scheduler_timezone: str = Field(
        default="America/New_York",
        description="Часовий пояс планувальника"
    )
    fetch_interval_minutes: int = Field(
        default=30,
        description="Інтервал пошуку нових відео (хвилини)"
    )
    upload_interval_minutes: int = Field(
        default=15,
        description="Інтервал завантаження (хвилини)"
    )

    # === TIKTOK ===
    tiktok_hashtags: List[str] = Field(
        default=["viral", "trending", "fyp", "foryou"],
        description="Хештеги для пошуку"
    )
    tiktok_min_views: int = Field(
        default=100000,
        description="Мінімальна кількість переглядів"
    )
    tiktok_max_duration: int = Field(
        default=60,
        description="Максимальна тривалість відео (секунди)"
    )
    tiktok_videos_per_fetch: int = Field(
        default=10,
        description="Кількість відео за один пошук"
    )

    # === YOUTUBE ===
    youtube_region: str = Field(
        default="US",
        description="Регіон YouTube"
    )
    youtube_language: str = Field(
        default="en",
        description="Мова контенту"
    )
    youtube_category_id: int = Field(
        default=22,
        description="Категорія YouTube (22 = People & Blogs)"
    )
    youtube_privacy_status: str = Field(
        default="public",
        description="Статус приватності (public, unlisted, private)"
    )
    youtube_upload_timeout: int = Field(
        default=600,
        description="Таймаут завантаження (секунди)"
    )

    # === ПРОКСІ ===
    proxy_health_check_interval: int = Field(
        default=300,
        description="Інтервал перевірки проксі (секунди)"
    )
    proxy_max_failures: int = Field(
        default=3,
        description="Максимум невдач перед відключенням проксі"
    )
    proxy_rotation_strategy: ProxyStrategy = Field(
        default=ProxyStrategy.ROUND_ROBIN,
        description="Стратегія ротації проксі"
    )
    proxy_timeout: int = Field(
        default=30,
        description="Таймаут проксі (секунди)"
    )

    # === ТРАНСФОРМАЦІЯ ВІДЕО ===
    transform_target_width: int = Field(
        default=1080,
        description="Цільова ширина відео"
    )
    transform_target_height: int = Field(
        default=1920,
        description="Цільова висота відео"
    )
    transform_target_fps: int = Field(
        default=30,
        description="Цільова частота кадрів"
    )
    transform_audio_bitrate: str = Field(
        default="128k",
        description="Бітрейт аудіо"
    )
    transform_video_bitrate: str = Field(
        default="4M",
        description="Бітрейт відео"
    )

    # === ЛОГУВАННЯ ===
    log_level: str = Field(
        default="INFO",
        description="Рівень логування"
    )
    log_format: LogFormat = Field(
        default=LogFormat.JSON,
        description="Формат логування"
    )

    # === ПАРАЛЕЛЬНІСТЬ ===
    max_concurrent_downloads: int = Field(
        default=3,
        description="Максимум одночасних завантажень"
    )
    max_concurrent_transforms: int = Field(
        default=2,
        description="Максимум одночасних трансформацій"
    )
    max_concurrent_uploads: int = Field(
        default=2,
        description="Максимум одночасних завантажень на YouTube"
    )

    @field_validator("tiktok_hashtags", mode="before")
    @classmethod
    def parse_hashtags(cls, v):
        """Парсинг хештегів з рядка або списку."""
        if isinstance(v, str):
            return [h.strip() for h in v.split(",") if h.strip()]
        return v

    def ensure_directories(self) -> None:
        """Створює необхідні директорії."""
        for dir_path in [
            self.data_dir,
            self.videos_dir,
            self.transcripts_dir,
            self.tokens_dir,
            self.models_dir,
        ]:
            dir_path.mkdir(parents=True, exist_ok=True)


# Глобальний екземпляр налаштувань
settings = Settings()
