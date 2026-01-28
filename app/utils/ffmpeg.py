"""
Утиліти для роботи з FFmpeg.

Допоміжні функції для відео обробки.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import structlog

from app.config import settings

logger = structlog.get_logger(__name__)


async def get_video_duration(video_path: str) -> float:
    """
    Отримує тривалість відео в секундах.

    Args:
        video_path: Шлях до відео файлу

    Returns:
        Тривалість в секундах
    """
    cmd = [
        settings.ffprobe_path,
        "-v", "quiet",
        "-show_entries", "format=duration",
        "-of", "json",
        video_path
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )

    stdout, _ = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"Не вдалося отримати тривалість: {video_path}")

    data = json.loads(stdout.decode())
    return float(data["format"]["duration"])


async def get_video_dimensions(video_path: str) -> Tuple[int, int]:
    """
    Отримує розміри відео (ширина, висота).

    Args:
        video_path: Шлях до відео файлу

    Returns:
        Tuple (width, height)
    """
    cmd = [
        settings.ffprobe_path,
        "-v", "quiet",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height",
        "-of", "json",
        video_path
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )

    stdout, _ = await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"Не вдалося отримати розміри: {video_path}")

    data = json.loads(stdout.decode())
    stream = data["streams"][0]

    return int(stream["width"]), int(stream["height"])


async def get_video_info(video_path: str) -> Dict[str, Any]:
    """
    Отримує повну інформацію про відео.

    Args:
        video_path: Шлях до відео файлу

    Returns:
        Словник з інформацією про відео
    """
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
        raise RuntimeError(f"Не вдалося отримати інформацію: {video_path}")

    return json.loads(stdout.decode())


async def extract_frame(
    video_path: str,
    output_path: str,
    timestamp: float = 0.0
) -> str:
    """
    Витягує кадр з відео.

    Args:
        video_path: Шлях до відео
        output_path: Шлях для збереження кадру
        timestamp: Час в секундах

    Returns:
        Шлях до збереженого кадру
    """
    cmd = [
        settings.ffmpeg_path,
        "-y",
        "-ss", str(timestamp),
        "-i", video_path,
        "-vframes", "1",
        "-q:v", "2",
        output_path
    ]

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )

    await proc.communicate()

    if proc.returncode != 0:
        raise RuntimeError(f"Не вдалося витягти кадр: {video_path}")

    return output_path


async def check_ffmpeg_available() -> bool:
    """Перевіряє доступність FFmpeg."""
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.ffmpeg_path,
            "-version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return proc.returncode == 0
    except Exception:
        return False


async def check_ffprobe_available() -> bool:
    """Перевіряє доступність FFprobe."""
    try:
        proc = await asyncio.create_subprocess_exec(
            settings.ffprobe_path,
            "-version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        await proc.communicate()
        return proc.returncode == 0
    except Exception:
        return False
