"""
Сервіс трансформації відео для YouTube Shorts.

Виконує всі необхідні трансформації для fair-use:
- Зміна співвідношення сторін (9:16)
- Crop / Zoom / Pan ефекти
- Дзеркалення / Обертання
- Водяний знак
- Корекція яскравості/контрасту
- Нормалізація частоти кадрів
- Обробка аудіо (гучність, pitch, EQ)
"""

import asyncio
import json
import os
import random
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import structlog

from app.config import settings
from app.database import db
from app.models import Account, Video, VideoStatus

logger = structlog.get_logger(__name__)


@dataclass
class TransformationConfig:
    """Конфігурація трансформації для конкретного відео/акаунта."""

    # Розмір вихідного відео
    width: int = 1080
    height: int = 1920
    fps: int = 30

    # Відео ефекти
    mirror_horizontal: bool = False
    rotation_degrees: float = 0.0  # -5 до 5
    zoom_factor: float = 1.0  # 1.0 - 1.15
    crop_offset_x: int = 0
    crop_offset_y: int = 0

    # Кольорокорекція
    brightness: float = 0.0  # -0.1 до 0.1
    contrast: float = 1.0  # 0.9 до 1.1
    saturation: float = 1.0  # 0.9 до 1.1

    # Водяний знак
    watermark_path: Optional[str] = None
    watermark_position: str = "bottom_right"
    watermark_opacity: float = 0.7
    watermark_scale: float = 0.15  # Відносний розмір

    # Аудіо
    audio_normalize: bool = True
    pitch_shift_semitones: float = 0.0  # -0.5 до 0.5
    audio_bitrate: str = "128k"

    # Відео бітрейт
    video_bitrate: str = "4M"

    @classmethod
    def generate_random(
        cls,
        watermark_path: Optional[str] = None,
        watermark_position: str = "bottom_right"
    ) -> "TransformationConfig":
        """
        Генерує випадкову конфігурацію для унікальності.

        Кожне відео буде трохи відрізнятися.
        """
        return cls(
            width=settings.transform_target_width,
            height=settings.transform_target_height,
            fps=settings.transform_target_fps,

            mirror_horizontal=random.choice([True, False]),
            rotation_degrees=random.uniform(-2, 2),
            zoom_factor=random.uniform(1.0, 1.08),

            brightness=random.uniform(-0.05, 0.05),
            contrast=random.uniform(0.95, 1.05),
            saturation=random.uniform(0.95, 1.05),

            watermark_path=watermark_path,
            watermark_position=watermark_position,

            pitch_shift_semitones=random.uniform(-0.3, 0.3),
            audio_bitrate=settings.transform_audio_bitrate,
            video_bitrate=settings.transform_video_bitrate,
        )


class VideoTransformer:
    """
    Трансформер відео для YouTube Shorts.

    Застосовує набір трансформацій для досягнення fair-use
    та унікальності контенту.
    """

    def __init__(self):
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_transforms)
        self._output_dir = settings.videos_dir / "transformed"
        self._output_dir.mkdir(parents=True, exist_ok=True)

    async def get_video_info(self, video_path: str) -> Dict:
        """Отримує інформацію про відео через ffprobe."""
        cmd = [
            settings.ffprobe_path,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            video_path
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )

        stdout, _ = await proc.communicate()

        if proc.returncode != 0:
            raise RuntimeError(f"ffprobe помилка для {video_path}")

        return json.loads(stdout.decode())

    def _build_video_filters(
        self,
        config: TransformationConfig,
        input_width: int,
        input_height: int
    ) -> List[str]:
        """Будує ланцюжок відео фільтрів FFmpeg."""
        filters = []

        # 1. Масштабування до вихідного розміру з збереженням пропорцій
        # Спочатку масштабуємо, потім додаємо padding якщо потрібно
        target_ratio = config.width / config.height
        input_ratio = input_width / input_height

        if input_ratio > target_ratio:
            # Вхідне відео ширше - масштабуємо по висоті
            scale = f"scale=-1:{config.height}"
        else:
            # Вхідне відео вужче - масштабуємо по ширині
            scale = f"scale={config.width}:-1"

        filters.append(scale)

        # 2. Crop до точного розміру (з центру)
        filters.append(f"crop={config.width}:{config.height}")

        # 3. Zoom ефект (якщо > 1.0)
        if config.zoom_factor > 1.0:
            zoomed_w = int(config.width * config.zoom_factor)
            zoomed_h = int(config.height * config.zoom_factor)
            filters.append(f"scale={zoomed_w}:{zoomed_h}")
            filters.append(f"crop={config.width}:{config.height}")

        # 4. Горизонтальне дзеркалення
        if config.mirror_horizontal:
            filters.append("hflip")

        # 5. Поворот (якщо не 0)
        if abs(config.rotation_degrees) > 0.1:
            # Конвертуємо градуси в радіани для FFmpeg
            radians = config.rotation_degrees * 3.14159 / 180
            filters.append(f"rotate={radians}:c=black:ow={config.width}:oh={config.height}")

        # 6. Кольорокорекція
        eq_parts = []
        if abs(config.brightness) > 0.001:
            eq_parts.append(f"brightness={config.brightness}")
        if abs(config.contrast - 1.0) > 0.001:
            eq_parts.append(f"contrast={config.contrast}")
        if abs(config.saturation - 1.0) > 0.001:
            eq_parts.append(f"saturation={config.saturation}")

        if eq_parts:
            filters.append(f"eq={':'.join(eq_parts)}")

        # 7. Нормалізація FPS
        filters.append(f"fps={config.fps}")

        return filters

    def _build_watermark_filter(
        self,
        config: TransformationConfig
    ) -> Optional[str]:
        """Будує фільтр для водяного знака."""
        if not config.watermark_path or not os.path.exists(config.watermark_path):
            return None

        # Позиціонування водяного знака
        position_map = {
            "top_left": "10:10",
            "top_right": f"main_w-overlay_w-10:10",
            "bottom_left": f"10:main_h-overlay_h-10",
            "bottom_right": f"main_w-overlay_w-10:main_h-overlay_h-10",
            "center": f"(main_w-overlay_w)/2:(main_h-overlay_h)/2",
        }

        position = position_map.get(config.watermark_position, position_map["bottom_right"])

        # Масштабування водяного знака
        wm_width = int(config.width * config.watermark_scale)

        return f"overlay={position}:format=auto,format=yuv420p"

    def _build_audio_filters(
        self,
        config: TransformationConfig
    ) -> List[str]:
        """Будує ланцюжок аудіо фільтрів."""
        filters = []

        # 1. Нормалізація гучності
        if config.audio_normalize:
            filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")

        # 2. Pitch shift (через asetrate + atempo)
        if abs(config.pitch_shift_semitones) > 0.01:
            # Зміна частоти для pitch shift
            pitch_factor = 2 ** (config.pitch_shift_semitones / 12)
            # Компенсація швидкості
            tempo_factor = 1 / pitch_factor

            filters.append(f"asetrate=44100*{pitch_factor:.6f}")
            filters.append(f"atempo={tempo_factor:.6f}")
            filters.append("aresample=44100")

        # 3. Легка компресія
        filters.append("acompressor=threshold=-20dB:ratio=3:attack=5:release=100")

        return filters

    async def transform_video(
        self,
        input_path: str,
        config: TransformationConfig,
        output_filename: Optional[str] = None
    ) -> str:
        """
        Трансформує відео з заданою конфігурацією.

        Args:
            input_path: Шлях до вхідного відео
            config: Конфігурація трансформації
            output_filename: Ім'я вихідного файлу (опціонально)

        Returns:
            Шлях до трансформованого відео
        """
        async with self._semaphore:
            # Отримуємо інформацію про вхідне відео
            info = await self.get_video_info(input_path)

            # Знаходимо відео потік
            video_stream = next(
                (s for s in info["streams"] if s["codec_type"] == "video"),
                None
            )

            if not video_stream:
                raise ValueError("Відео потік не знайдено")

            input_width = int(video_stream["width"])
            input_height = int(video_stream["height"])

            # Генеруємо вихідне ім'я
            if not output_filename:
                output_filename = f"transformed_{uuid.uuid4().hex[:8]}.mp4"

            output_path = self._output_dir / output_filename

            # Будуємо команду FFmpeg
            cmd = await self._build_ffmpeg_command(
                input_path=input_path,
                output_path=str(output_path),
                config=config,
                input_width=input_width,
                input_height=input_height
            )

            logger.info(
                "Запуск трансформації",
                input=input_path,
                output=str(output_path)
            )

            # Виконуємо FFmpeg
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )

            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                error_msg = stderr.decode() if stderr else "Unknown error"
                raise RuntimeError(f"FFmpeg помилка: {error_msg}")

            logger.info(
                "Трансформація завершена",
                output=str(output_path),
                size_mb=output_path.stat().st_size / (1024 * 1024)
            )

            return str(output_path)

    async def _build_ffmpeg_command(
        self,
        input_path: str,
        output_path: str,
        config: TransformationConfig,
        input_width: int,
        input_height: int
    ) -> List[str]:
        """Будує повну команду FFmpeg."""
        cmd = [settings.ffmpeg_path, "-y"]  # -y для перезапису

        # Вхідний файл
        cmd.extend(["-i", input_path])

        # Водяний знак як другий вхід (якщо є)
        if config.watermark_path and os.path.exists(config.watermark_path):
            cmd.extend(["-i", config.watermark_path])

        # Відео фільтри
        video_filters = self._build_video_filters(config, input_width, input_height)

        # Комплексний фільтр якщо є водяний знак
        if config.watermark_path and os.path.exists(config.watermark_path):
            wm_scale = int(config.width * config.watermark_scale)
            video_filter_str = ",".join(video_filters)

            # Позиціонування
            pos_map = {
                "top_left": "10:10",
                "top_right": f"W-w-10:10",
                "bottom_left": f"10:H-h-10",
                "bottom_right": f"W-w-10:H-h-10",
            }
            pos = pos_map.get(config.watermark_position, pos_map["bottom_right"])

            complex_filter = (
                f"[0:v]{video_filter_str}[main];"
                f"[1:v]scale={wm_scale}:-1,format=rgba,"
                f"colorchannelmixer=aa={config.watermark_opacity}[wm];"
                f"[main][wm]overlay={pos}[outv]"
            )

            cmd.extend(["-filter_complex", complex_filter])
            cmd.extend(["-map", "[outv]"])
        else:
            # Простий відео фільтр
            cmd.extend(["-vf", ",".join(video_filters)])

        # Аудіо фільтри
        audio_filters = self._build_audio_filters(config)
        if audio_filters:
            cmd.extend(["-af", ",".join(audio_filters)])

        # Кодеки та налаштування
        cmd.extend([
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "23",
            "-b:v", config.video_bitrate,
            "-maxrate", config.video_bitrate,
            "-bufsize", "8M",
            "-c:a", "aac",
            "-b:a", config.audio_bitrate,
            "-ar", "44100",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
        ])

        # Вихідний файл
        cmd.append(output_path)

        return cmd

    async def transform_for_account(
        self,
        video_id: int,
        account_id: int
    ) -> Optional[str]:
        """
        Трансформує відео для конкретного акаунта.

        Враховує унікальний водяний знак акаунта.

        Args:
            video_id: ID відео в базі
            account_id: ID акаунта

        Returns:
            Шлях до трансформованого відео або None при помилці
        """
        async with db.session() as session:
            video = await session.get(Video, video_id)
            account = await session.get(Account, account_id)

            if not video:
                logger.error("Відео не знайдено", video_id=video_id)
                return None

            if not video.original_path or not os.path.exists(video.original_path):
                logger.error(
                    "Оригінальний файл не знайдено",
                    video_id=video_id,
                    path=video.original_path
                )
                return None

            # Оновлюємо статус
            video.status = VideoStatus.TRANSFORMING.value
            await session.commit()

            try:
                # Генеруємо конфігурацію
                config = TransformationConfig.generate_random(
                    watermark_path=account.watermark_path if account else None,
                    watermark_position=account.watermark_position if account else "bottom_right"
                )

                # Унікальне ім'я файлу
                output_filename = f"{video.tiktok_id}_{account_id}_{uuid.uuid4().hex[:6]}.mp4"

                # Трансформуємо
                output_path = await self.transform_video(
                    input_path=video.original_path,
                    config=config,
                    output_filename=output_filename
                )

                # Оновлюємо відео
                video.transformed_path = output_path
                video.status = VideoStatus.TRANSFORMED.value
                video.transformed_at = datetime.utcnow()

                logger.info(
                    "Відео трансформовано для акаунта",
                    video_id=video_id,
                    account_id=account_id,
                    output=output_path
                )

                return output_path

            except Exception as e:
                video.status = VideoStatus.FAILED.value
                video.error_message = f"Помилка трансформації: {str(e)}"
                video.retry_count += 1

                logger.error(
                    "Помилка трансформації",
                    video_id=video_id,
                    error=str(e)
                )

                return None

    async def transform_batch(
        self,
        limit: int = 5
    ) -> Dict:
        """
        Трансформує пакет відео.

        Returns:
            Статистика трансформації
        """
        from sqlalchemy import select

        stats = {"total": 0, "success": 0, "failed": 0}

        async with db.session() as session:
            # Отримуємо відео для трансформації
            result = await session.execute(
                select(Video)
                .where(Video.status == VideoStatus.DOWNLOADED.value)
                .where(Video.retry_count < 3)
                .limit(limit)
            )
            videos = list(result.scalars().all())

            # Отримуємо перший активний акаунт (для тесту)
            account_result = await session.execute(
                select(Account).where(Account.status == "active").limit(1)
            )
            account = account_result.scalar_one_or_none()

        if not videos:
            logger.info("Немає відео для трансформації")
            return stats

        stats["total"] = len(videos)

        for video in videos:
            result = await self.transform_for_account(
                video_id=video.id,
                account_id=account.id if account else None
            )

            if result:
                stats["success"] += 1
            else:
                stats["failed"] += 1

        logger.info("Пакетна трансформація завершена", **stats)

        return stats


# Глобальний екземпляр
video_transformer = VideoTransformer()
