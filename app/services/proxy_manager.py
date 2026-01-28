"""
Менеджер проксі-серверів.

Забезпечує:
- Додавання та видалення проксі
- Перевірку здоров'я проксі
- Ротацію проксі (static, round-robin, random)
- Прив'язку проксі до акаунтів
- Автоматичне відключення збійних проксі
"""

import asyncio
import random
import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import aiohttp
import structlog
from aiohttp_socks import ProxyConnector, ProxyType as AiohttpProxyType
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ProxyStrategy, settings
from app.database import db
from app.models import Account, Proxy, ProxyStatus, ProxyType

logger = structlog.get_logger(__name__)


class ProxyParseError(Exception):
    """Помилка парсингу проксі URL."""
    pass


class NoAvailableProxyError(Exception):
    """Немає доступних проксі."""
    pass


class ProxyManager:
    """
    Централізований менеджер проксі.

    Відповідає за:
    - Парсинг різних форматів проксі
    - Перевірку працездатності
    - Ротацію за різними стратегіями
    - Призначення проксі акаунтам
    """

    def __init__(self):
        self._round_robin_index: Dict[int, int] = {}  # account_id -> index
        self._proxy_cache: Dict[int, Proxy] = {}  # proxy_id -> Proxy
        self._lock = asyncio.Lock()
        self._health_check_task: Optional[asyncio.Task] = None

    async def start_health_checker(self) -> None:
        """Запускає фонову перевірку здоров'я проксі."""
        if self._health_check_task is None:
            self._health_check_task = asyncio.create_task(self._health_check_loop())
            logger.info("Запущено фонову перевірку проксі")

    async def stop_health_checker(self) -> None:
        """Зупиняє перевірку здоров'я."""
        if self._health_check_task:
            self._health_check_task.cancel()
            try:
                await self._health_check_task
            except asyncio.CancelledError:
                pass
            self._health_check_task = None
            logger.info("Зупинено перевірку проксі")

    async def _health_check_loop(self) -> None:
        """Цикл перевірки здоров'я проксі."""
        while True:
            try:
                await self.check_all_proxies()
            except Exception as e:
                logger.error("Помилка перевірки проксі", error=str(e))

            await asyncio.sleep(settings.proxy_health_check_interval)

    @staticmethod
    def parse_proxy_url(proxy_url: str) -> Tuple[ProxyType, str, int, Optional[str], Optional[str]]:
        """
        Парсить URL проксі різних форматів.

        Підтримувані формати:
        - http://host:port
        - http://user:pass@host:port
        - socks5://host:port
        - socks5://user:pass@host:port
        - host:port (за замовчуванням http)

        Returns:
            Tuple[ProxyType, host, port, username, password]
        """
        # Нормалізація URL
        proxy_url = proxy_url.strip()

        # Якщо немає схеми, додаємо http://
        if not re.match(r'^[a-zA-Z]+://', proxy_url):
            proxy_url = f"http://{proxy_url}"

        try:
            parsed = urlparse(proxy_url)
        except Exception as e:
            raise ProxyParseError(f"Невірний формат URL проксі: {proxy_url}") from e

        # Визначення типу проксі
        scheme = parsed.scheme.lower()
        proxy_type_map = {
            "http": ProxyType.HTTP,
            "https": ProxyType.HTTPS,
            "socks4": ProxyType.SOCKS4,
            "socks5": ProxyType.SOCKS5,
        }

        if scheme not in proxy_type_map:
            raise ProxyParseError(f"Непідтримуваний тип проксі: {scheme}")

        proxy_type = proxy_type_map[scheme]
        host = parsed.hostname
        port = parsed.port
        username = parsed.username
        password = parsed.password

        if not host:
            raise ProxyParseError("Не вказано хост проксі")
        if not port:
            raise ProxyParseError("Не вказано порт проксі")

        return proxy_type, host, port, username, password

    async def add_proxy(
        self,
        proxy_url: str,
        name: Optional[str] = None,
        is_residential: bool = False,
        is_mobile: bool = False,
        country_code: str = "US"
    ) -> Proxy:
        """
        Додає новий проксі в систему.

        Args:
            proxy_url: URL проксі в будь-якому підтримуваному форматі
            name: Людиночитабельна назва
            is_residential: Чи це резидентський проксі
            is_mobile: Чи це мобільний проксі
            country_code: Код країни

        Returns:
            Створений об'єкт Proxy
        """
        proxy_type, host, port, username, password = self.parse_proxy_url(proxy_url)

        async with db.session() as session:
            # Перевірка на дублікат
            existing = await session.execute(
                select(Proxy).where(
                    Proxy.host == host,
                    Proxy.port == port
                )
            )
            if existing.scalar_one_or_none():
                raise ValueError(f"Проксі {host}:{port} вже існує")

            proxy = Proxy(
                name=name or f"{proxy_type.value}://{host}:{port}",
                proxy_type=proxy_type.value,
                host=host,
                port=port,
                username=username,
                password=password,
                status=ProxyStatus.TESTING.value,
                is_residential=is_residential,
                is_mobile=is_mobile,
                country_code=country_code,
            )

            session.add(proxy)
            await session.flush()

            logger.info(
                "Додано новий проксі",
                proxy_id=proxy.id,
                host=host,
                port=port,
                type=proxy_type.value
            )

            # Тестуємо проксі
            is_working = await self._test_proxy(proxy)
            proxy.status = ProxyStatus.ACTIVE.value if is_working else ProxyStatus.FAILED.value
            proxy.last_health_check = datetime.utcnow()

            return proxy

    async def remove_proxy(self, proxy_id: int) -> bool:
        """Видаляє проксі з системи."""
        async with db.session() as session:
            proxy = await session.get(Proxy, proxy_id)
            if not proxy:
                return False

            # Від'єднуємо від акаунтів
            await session.execute(
                update(Account).where(Account.proxy_id == proxy_id).values(proxy_id=None)
            )

            await session.delete(proxy)
            logger.info("Видалено проксі", proxy_id=proxy_id)

            # Очищуємо кеш
            self._proxy_cache.pop(proxy_id, None)

            return True

    async def _test_proxy(self, proxy: Proxy, timeout: int = 10) -> bool:
        """
        Тестує працездатність проксі.

        Виконує запит до тестового ендпоінту та вимірює час відповіді.
        """
        proxy_type_map = {
            ProxyType.HTTP.value: AiohttpProxyType.HTTP,
            ProxyType.HTTPS.value: AiohttpProxyType.HTTP,
            ProxyType.SOCKS4.value: AiohttpProxyType.SOCKS4,
            ProxyType.SOCKS5.value: AiohttpProxyType.SOCKS5,
        }

        try:
            connector = ProxyConnector(
                proxy_type=proxy_type_map[proxy.proxy_type],
                host=proxy.host,
                port=proxy.port,
                username=proxy.username,
                password=proxy.password,
            )

            start_time = datetime.utcnow()

            async with aiohttp.ClientSession(connector=connector) as session:
                async with session.get(
                    "https://httpbin.org/ip",
                    timeout=aiohttp.ClientTimeout(total=timeout)
                ) as response:
                    if response.status == 200:
                        elapsed = (datetime.utcnow() - start_time).total_seconds() * 1000
                        proxy.response_time_ms = int(elapsed)
                        proxy.last_successful_check = datetime.utcnow()
                        proxy.successful_requests += 1
                        return True

            return False

        except Exception as e:
            logger.warning(
                "Проксі не пройшов тест",
                proxy_id=proxy.id,
                host=proxy.host,
                error=str(e)
            )
            proxy.failed_requests += 1
            return False

    async def check_all_proxies(self) -> Dict[int, bool]:
        """Перевіряє всі активні проксі."""
        results = {}

        async with db.session() as session:
            query = select(Proxy).where(
                Proxy.status.in_([ProxyStatus.ACTIVE.value, ProxyStatus.TESTING.value])
            )
            result = await session.execute(query)
            proxies = result.scalars().all()

            for proxy in proxies:
                is_working = await self._test_proxy(proxy)
                proxy.last_health_check = datetime.utcnow()

                if not is_working:
                    proxy.failure_count += 1
                    if proxy.failure_count >= settings.proxy_max_failures:
                        proxy.status = ProxyStatus.FAILED.value
                        logger.warning(
                            "Проксі деактивовано через збої",
                            proxy_id=proxy.id,
                            failures=proxy.failure_count
                        )
                else:
                    proxy.failure_count = 0
                    proxy.status = ProxyStatus.ACTIVE.value

                results[proxy.id] = is_working

        return results

    async def get_proxy_for_account(self, account_id: int) -> Optional[Proxy]:
        """
        Отримує проксі для конкретного акаунта.

        Враховує:
        - Прив'язаний проксі акаунта
        - Стратегію ротації
        - Статус проксі
        """
        async with db.session() as session:
            # Отримуємо акаунт з прив'язаним проксі
            account = await session.get(Account, account_id)
            if not account:
                raise ValueError(f"Акаунт {account_id} не знайдено")

            # Якщо є призначений проксі - перевіряємо його
            if account.proxy_id:
                proxy = await session.get(Proxy, account.proxy_id)
                if proxy and proxy.status == ProxyStatus.ACTIVE.value:
                    return proxy
                else:
                    logger.warning(
                        "Призначений проксі недоступний",
                        account_id=account_id,
                        proxy_id=account.proxy_id
                    )

            # Інакше - застосовуємо стратегію ротації
            return await self._get_proxy_by_strategy(session, account_id)

    async def _get_proxy_by_strategy(
        self,
        session: AsyncSession,
        account_id: int
    ) -> Optional[Proxy]:
        """Отримує проксі за налаштованою стратегією."""
        # Отримуємо всі активні проксі
        query = select(Proxy).where(Proxy.status == ProxyStatus.ACTIVE.value)
        result = await session.execute(query)
        proxies = list(result.scalars().all())

        if not proxies:
            logger.error("Немає доступних проксі")
            return None

        strategy = settings.proxy_rotation_strategy

        if strategy == ProxyStrategy.STATIC:
            # Перший доступний
            return proxies[0]

        elif strategy == ProxyStrategy.ROUND_ROBIN:
            # По черзі
            async with self._lock:
                index = self._round_robin_index.get(account_id, 0)
                proxy = proxies[index % len(proxies)]
                self._round_robin_index[account_id] = (index + 1) % len(proxies)
                return proxy

        elif strategy == ProxyStrategy.RANDOM:
            # Випадковий
            return random.choice(proxies)

        return proxies[0]

    async def assign_proxy_to_account(
        self,
        account_id: int,
        proxy_id: int
    ) -> bool:
        """Призначає проксі акаунту."""
        async with db.session() as session:
            account = await session.get(Account, account_id)
            proxy = await session.get(Proxy, proxy_id)

            if not account:
                raise ValueError(f"Акаунт {account_id} не знайдено")
            if not proxy:
                raise ValueError(f"Проксі {proxy_id} не знайдено")

            account.proxy_id = proxy_id

            logger.info(
                "Проксі призначено акаунту",
                account_id=account_id,
                account_name=account.name,
                proxy_id=proxy_id,
                proxy_url=proxy.url
            )

            return True

    async def unassign_proxy_from_account(self, account_id: int) -> bool:
        """Від'єднує проксі від акаунта."""
        async with db.session() as session:
            account = await session.get(Account, account_id)
            if not account:
                raise ValueError(f"Акаунт {account_id} не знайдено")

            account.proxy_id = None
            logger.info("Проксі від'єднано від акаунта", account_id=account_id)

            return True

    async def get_all_proxies(self) -> List[Proxy]:
        """Повертає всі проксі."""
        async with db.session() as session:
            result = await session.execute(select(Proxy))
            return list(result.scalars().all())

    async def get_active_proxies(self) -> List[Proxy]:
        """Повертає тільки активні проксі."""
        async with db.session() as session:
            result = await session.execute(
                select(Proxy).where(Proxy.status == ProxyStatus.ACTIVE.value)
            )
            return list(result.scalars().all())

    async def get_proxy_statistics(self) -> Dict:
        """Повертає статистику проксі."""
        async with db.session() as session:
            result = await session.execute(select(Proxy))
            proxies = list(result.scalars().all())

            return {
                "total": len(proxies),
                "active": sum(1 for p in proxies if p.status == ProxyStatus.ACTIVE.value),
                "failed": sum(1 for p in proxies if p.status == ProxyStatus.FAILED.value),
                "testing": sum(1 for p in proxies if p.status == ProxyStatus.TESTING.value),
                "residential": sum(1 for p in proxies if p.is_residential),
                "mobile": sum(1 for p in proxies if p.is_mobile),
                "avg_response_time_ms": sum(
                    p.response_time_ms or 0 for p in proxies
                ) / len(proxies) if proxies else 0,
            }

    def get_aiohttp_connector(self, proxy: Proxy) -> ProxyConnector:
        """Створює aiohttp connector для проксі."""
        proxy_type_map = {
            ProxyType.HTTP.value: AiohttpProxyType.HTTP,
            ProxyType.HTTPS.value: AiohttpProxyType.HTTP,
            ProxyType.SOCKS4.value: AiohttpProxyType.SOCKS4,
            ProxyType.SOCKS5.value: AiohttpProxyType.SOCKS5,
        }

        return ProxyConnector(
            proxy_type=proxy_type_map[proxy.proxy_type],
            host=proxy.host,
            port=proxy.port,
            username=proxy.username,
            password=proxy.password,
        )

    def get_requests_proxy_dict(self, proxy: Proxy) -> Dict[str, str]:
        """Повертає dict проксі для requests/yt-dlp."""
        return {
            "http": proxy.url,
            "https": proxy.url,
        }


# Глобальний екземпляр
proxy_manager = ProxyManager()
