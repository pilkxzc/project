"""
Мережеві утиліти.

Допоміжні функції для роботи з мережею та HTTP запитами.
"""

import asyncio
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import aiohttp
import structlog

from app.config import settings

logger = structlog.get_logger(__name__)


async def check_internet_connection(
    test_url: str = "https://www.google.com",
    timeout: int = 10
) -> bool:
    """
    Перевіряє наявність інтернет з'єднання.

    Args:
        test_url: URL для перевірки
        timeout: Таймаут в секундах

    Returns:
        True якщо є з'єднання
    """
    try:
        async with aiohttp.ClientSession() as session:
            async with session.head(
                test_url,
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as response:
                return response.status < 400
    except Exception:
        return False


async def get_external_ip(
    service_url: str = "https://api.ipify.org?format=json"
) -> Optional[str]:
    """
    Отримує зовнішню IP адресу.

    Args:
        service_url: URL сервісу для визначення IP

    Returns:
        IP адреса або None
    """
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                service_url,
                timeout=aiohttp.ClientTimeout(total=10)
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    return data.get("ip")
    except Exception as e:
        logger.warning(f"Не вдалося отримати зовнішню IP: {e}")

    return None


async def resolve_hostname(hostname: str) -> Optional[str]:
    """
    Резолвить hostname в IP адресу.

    Args:
        hostname: Ім'я хоста

    Returns:
        IP адреса або None
    """
    import socket

    try:
        loop = asyncio.get_event_loop()
        result = await loop.getaddrinfo(
            hostname, None,
            family=socket.AF_INET,
            type=socket.SOCK_STREAM
        )
        if result:
            return result[0][4][0]
    except Exception as e:
        logger.warning(f"Не вдалося резолвити {hostname}: {e}")

    return None


def parse_proxy_url(proxy_url: str) -> Dict[str, Any]:
    """
    Парсить URL проксі в компоненти.

    Args:
        proxy_url: URL проксі

    Returns:
        Словник з компонентами
    """
    parsed = urlparse(proxy_url)

    return {
        "scheme": parsed.scheme,
        "host": parsed.hostname,
        "port": parsed.port,
        "username": parsed.username,
        "password": parsed.password,
    }


def build_proxy_url(
    host: str,
    port: int,
    scheme: str = "http",
    username: Optional[str] = None,
    password: Optional[str] = None
) -> str:
    """
    Будує URL проксі з компонентів.

    Args:
        host: Хост
        port: Порт
        scheme: Схема (http, socks5)
        username: Ім'я користувача
        password: Пароль

    Returns:
        URL проксі
    """
    auth = ""
    if username and password:
        auth = f"{username}:{password}@"
    elif username:
        auth = f"{username}@"

    return f"{scheme}://{auth}{host}:{port}"


async def measure_latency(
    url: str,
    timeout: int = 10
) -> Optional[float]:
    """
    Вимірює затримку до URL.

    Args:
        url: URL для перевірки
        timeout: Таймаут

    Returns:
        Затримка в мілісекундах або None
    """
    import time

    try:
        start = time.perf_counter()

        async with aiohttp.ClientSession() as session:
            async with session.head(
                url,
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as response:
                end = time.perf_counter()
                return (end - start) * 1000

    except Exception:
        return None


class RateLimiter:
    """
    Обмежувач частоти запитів.

    Реалізує token bucket алгоритм.
    """

    def __init__(
        self,
        rate: float = 1.0,  # запитів за секунду
        burst: int = 10  # максимальний burst
    ):
        self.rate = rate
        self.burst = burst
        self._tokens = float(burst)
        self._last_update = asyncio.get_event_loop().time()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: int = 1) -> None:
        """
        Отримує токени, чекає якщо потрібно.

        Args:
            tokens: Кількість токенів
        """
        async with self._lock:
            now = asyncio.get_event_loop().time()
            elapsed = now - self._last_update
            self._last_update = now

            # Поповнюємо токени
            self._tokens = min(
                self.burst,
                self._tokens + elapsed * self.rate
            )

            # Чекаємо якщо не вистачає токенів
            if self._tokens < tokens:
                wait_time = (tokens - self._tokens) / self.rate
                await asyncio.sleep(wait_time)
                self._tokens = 0
            else:
                self._tokens -= tokens

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, *args):
        pass


# Глобальні rate limiter'и для різних сервісів
tiktok_limiter = RateLimiter(rate=0.5, burst=5)
youtube_limiter = RateLimiter(rate=0.2, burst=3)
