"""
Сервіси системи автоматизації YouTube Shorts.

Експортує всі основні сервіси:
- proxy_manager: Керування проксі
- tiktok_fetcher: Пошук TikTok відео
- video_downloader: Завантаження відео
- video_transformer: Трансформація відео
- transcription_service: Транскрипція
- ollama_service: Генерація метаданих
- youtube_uploader: Завантаження на YouTube
"""

from app.services.proxy_manager import proxy_manager, ProxyManager
from app.services.tiktok import tiktok_fetcher, TikTokFetcher
from app.services.downloader import video_downloader, VideoDownloader
from app.services.transformer import video_transformer, VideoTransformer
from app.services.transcription import transcription_service, TranscriptionService
from app.services.ollama import ollama_service, OllamaService
from app.services.youtube import youtube_uploader, YouTubeUploader

__all__ = [
    "proxy_manager",
    "ProxyManager",
    "tiktok_fetcher",
    "TikTokFetcher",
    "video_downloader",
    "VideoDownloader",
    "video_transformer",
    "VideoTransformer",
    "transcription_service",
    "TranscriptionService",
    "ollama_service",
    "OllamaService",
    "youtube_uploader",
    "YouTubeUploader",
]
