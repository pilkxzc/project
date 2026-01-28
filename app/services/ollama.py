"""
Сервіс генерації метаданих через Ollama.

Генерує оптимізовані для YouTube Shorts заголовки,
описи та теги на основі транскрипції відео.
Весь контент генерується АНГЛІЙСЬКОЮ для US аудиторії.
"""

import asyncio
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

import aiohttp
import structlog

from app.config import settings
from app.database import db
from app.models import Video, VideoStatus

logger = structlog.get_logger(__name__)


@dataclass
class VideoMetadata:
    """Згенеровані метадані для YouTube."""
    title: str
    description: str
    tags: List[str]


# === ПРОМПТ ДЛЯ OLLAMA (АНГЛІЙСЬКОЮ) ===
METADATA_GENERATION_PROMPT = """You are a YouTube Shorts content optimization expert specializing in viral content for US audiences.

Your task: Generate engaging metadata for a YouTube Short based on the video transcript.

STRICT RULES:
1. ALL OUTPUT MUST BE IN ENGLISH
2. Target audience: United States viewers
3. No emojis allowed
4. No mentions of TikTok, repost, reupload, or original source
5. Title must be under 100 characters
6. Description should be 2-3 sentences, engaging and curiosity-driven
7. Generate 5-10 relevant tags (single words or short phrases)
8. Use viral, emotional, curiosity-driven language
9. US slang and expressions are encouraged when appropriate

CONTENT STYLE:
- Hook the viewer immediately
- Create curiosity or emotional response
- Use power words: "shocking", "unbelievable", "secret", "truth", etc.
- Make people want to watch till the end
- Avoid clickbait that doesn't deliver

VIDEO TRANSCRIPT:
{transcript}

Respond with ONLY valid JSON in this exact format (no markdown, no explanation):
{{"title": "Your engaging title here", "description": "Your compelling description here.", "tags": ["tag1", "tag2", "tag3"]}}"""


class OllamaService:
    """
    Сервіс генерації метаданих через Ollama API.

    Використовує локальний Ollama сервер для генерації
    оптимізованих заголовків, описів та тегів.
    """

    def __init__(self):
        self._base_url = settings.ollama_host
        self._model = settings.ollama_model
        self._timeout = aiohttp.ClientTimeout(total=settings.ollama_timeout)

    async def _make_request(
        self,
        endpoint: str,
        data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Виконує запит до Ollama API."""
        url = f"{self._base_url}{endpoint}"

        async with aiohttp.ClientSession(timeout=self._timeout) as session:
            async with session.post(url, json=data) as response:
                if response.status != 200:
                    text = await response.text()
                    raise RuntimeError(f"Ollama помилка {response.status}: {text}")

                return await response.json()

    async def generate_completion(
        self,
        prompt: str,
        system: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 500
    ) -> str:
        """
        Генерує текст через Ollama.

        Args:
            prompt: Промпт для генерації
            system: Системний промпт (опціонально)
            temperature: Температура генерації (0-1)
            max_tokens: Максимум токенів у відповіді

        Returns:
            Згенерований текст
        """
        data = {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        }

        if system:
            data["system"] = system

        logger.debug("Запит до Ollama", model=self._model, prompt_length=len(prompt))

        result = await self._make_request("/api/generate", data)

        return result.get("response", "")

    def _parse_json_response(self, text: str) -> Dict[str, Any]:
        """
        Парсить JSON відповідь з тексту.

        Обробляє випадки коли модель додає markdown або зайвий текст.
        """
        # Спроба 1: Прямий парсинг
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Спроба 2: Витягуємо JSON з markdown блоку
        json_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', text)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        # Спроба 3: Шукаємо JSON об'єкт у тексті
        json_match = re.search(r'\{[\s\S]*\}', text)
        if json_match:
            try:
                return json.loads(json_match.group(0))
            except json.JSONDecodeError:
                pass

        raise ValueError(f"Не вдалося розпарсити JSON з відповіді: {text[:200]}")

    def _validate_metadata(self, data: Dict[str, Any]) -> VideoMetadata:
        """
        Валідує та очищує згенеровані метадані.

        Перевіряє:
        - Наявність обов'язкових полів
        - Довжину заголовка
        - Відсутність заборонених слів
        """
        title = str(data.get("title", "")).strip()
        description = str(data.get("description", "")).strip()
        tags = data.get("tags", [])

        # Валідація заголовка
        if not title:
            raise ValueError("Заголовок порожній")

        if len(title) > 100:
            title = title[:97] + "..."

        # Видаляємо заборонені слова
        forbidden_words = ["tiktok", "repost", "reupload", "stolen", "credit"]
        for word in forbidden_words:
            title = re.sub(rf'\b{word}\b', '', title, flags=re.IGNORECASE)
            description = re.sub(rf'\b{word}\b', '', description, flags=re.IGNORECASE)

        # Видаляємо emoji
        emoji_pattern = re.compile(
            "["
            "\U0001F600-\U0001F64F"
            "\U0001F300-\U0001F5FF"
            "\U0001F680-\U0001F6FF"
            "\U0001F1E0-\U0001F1FF"
            "\U00002702-\U000027B0"
            "\U000024C2-\U0001F251"
            "]+",
            flags=re.UNICODE
        )
        title = emoji_pattern.sub('', title)
        description = emoji_pattern.sub('', description)

        # Очищуємо зайві пробіли
        title = " ".join(title.split())
        description = " ".join(description.split())

        # Валідація тегів
        if isinstance(tags, list):
            tags = [str(t).strip().lower() for t in tags if t]
            tags = [t for t in tags if t and len(t) < 30]
            tags = tags[:15]  # Максимум 15 тегів
        else:
            tags = []

        # Додаємо стандартні теги
        default_tags = ["shorts", "viral", "trending"]
        for tag in default_tags:
            if tag not in tags:
                tags.append(tag)

        return VideoMetadata(
            title=title,
            description=description,
            tags=tags
        )

    async def generate_metadata(
        self,
        transcript: str,
        retry_count: int = 3
    ) -> VideoMetadata:
        """
        Генерує метадані для відео на основі транскрипції.

        Args:
            transcript: Текст транскрипції
            retry_count: Кількість повторних спроб

        Returns:
            VideoMetadata з заголовком, описом та тегами
        """
        # Обрізаємо транскрипт якщо занадто довгий
        max_transcript_length = 2000
        if len(transcript) > max_transcript_length:
            transcript = transcript[:max_transcript_length] + "..."

        prompt = METADATA_GENERATION_PROMPT.format(transcript=transcript)

        for attempt in range(retry_count):
            try:
                logger.info(
                    "Генерація метаданих",
                    attempt=attempt + 1,
                    transcript_length=len(transcript)
                )

                response = await self.generate_completion(
                    prompt=prompt,
                    temperature=0.7 + (attempt * 0.1),  # Збільшуємо температуру при повторах
                    max_tokens=500
                )

                # Парсимо JSON
                data = self._parse_json_response(response)

                # Валідуємо та очищуємо
                metadata = self._validate_metadata(data)

                logger.info(
                    "Метадані згенеровано",
                    title=metadata.title,
                    tags_count=len(metadata.tags)
                )

                return metadata

            except Exception as e:
                logger.warning(
                    "Спроба генерації не вдалася",
                    attempt=attempt + 1,
                    error=str(e)
                )

                if attempt < retry_count - 1:
                    await asyncio.sleep(2 ** attempt)
                else:
                    raise RuntimeError(f"Не вдалося згенерувати метадані після {retry_count} спроб")

    async def generate_metadata_for_video(
        self,
        video_id: int
    ) -> Optional[VideoMetadata]:
        """
        Генерує метадані для відео з бази даних.

        Args:
            video_id: ID відео в базі

        Returns:
            VideoMetadata або None при помилці
        """
        async with db.session() as session:
            video = await session.get(Video, video_id)

            if not video:
                logger.error("Відео не знайдено", video_id=video_id)
                return None

            # Читаємо транскрипт
            transcript = await self._load_transcript(video)

            if not transcript:
                logger.error(
                    "Транскрипт не знайдено",
                    video_id=video_id,
                    path=video.transcript_path
                )
                return None

            # Оновлюємо статус
            video.status = VideoStatus.GENERATING_META.value
            await session.commit()

            try:
                # Генеруємо метадані
                metadata = await self.generate_metadata(transcript)

                # Зберігаємо в БД
                video.generated_title = metadata.title
                video.generated_description = metadata.description
                video.generated_tags = metadata.tags
                video.status = VideoStatus.READY.value
                video.metadata_generated_at = datetime.utcnow()

                logger.info(
                    "Метадані збережено",
                    video_id=video_id,
                    title=metadata.title
                )

                return metadata

            except Exception as e:
                video.status = VideoStatus.FAILED.value
                video.error_message = f"Помилка генерації метаданих: {str(e)}"
                video.retry_count += 1

                logger.error(
                    "Помилка генерації метаданих",
                    video_id=video_id,
                    error=str(e)
                )

                return None

    async def _load_transcript(self, video: Video) -> Optional[str]:
        """Завантажує текст транскрипту з файлу."""
        import os

        if not video.transcript_path or not os.path.exists(video.transcript_path):
            return None

        try:
            with open(video.transcript_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("text", "")
        except Exception as e:
            logger.warning(
                "Помилка читання транскрипту",
                path=video.transcript_path,
                error=str(e)
            )
            return None

    async def generate_batch(
        self,
        limit: int = 5
    ) -> dict:
        """
        Генерує метадані для пакету відео.

        Returns:
            Статистика
        """
        from sqlalchemy import select

        stats = {"total": 0, "success": 0, "failed": 0}

        async with db.session() as session:
            result = await session.execute(
                select(Video)
                .where(Video.status == VideoStatus.TRANSCRIBED.value)
                .where(Video.retry_count < 3)
                .limit(limit)
            )
            videos = list(result.scalars().all())

        if not videos:
            logger.info("Немає відео для генерації метаданих")
            return stats

        stats["total"] = len(videos)

        for video in videos:
            result = await self.generate_metadata_for_video(video.id)
            if result:
                stats["success"] += 1
            else:
                stats["failed"] += 1

        logger.info("Пакетна генерація метаданих завершена", **stats)

        return stats

    async def health_check(self) -> bool:
        """Перевіряє доступність Ollama сервера."""
        try:
            url = f"{self._base_url}/api/tags"
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as response:
                    return response.status == 200
        except Exception as e:
            logger.warning("Ollama недоступний", error=str(e))
            return False

    async def list_models(self) -> List[str]:
        """Повертає список доступних моделей."""
        try:
            url = f"{self._base_url}/api/tags"
            async with aiohttp.ClientSession() as session:
                async with session.get(url) as response:
                    data = await response.json()
                    return [m["name"] for m in data.get("models", [])]
        except Exception as e:
            logger.error("Помилка отримання списку моделей", error=str(e))
            return []


# Глобальний екземпляр
ollama_service = OllamaService()
