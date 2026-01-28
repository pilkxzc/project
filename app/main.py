"""
Головна точка входу системи автоматизації YouTube Shorts.

Запускає систему в одному з режимів:
- CLI (командний рядок)
- Daemon (фоновий сервіс)
- TUI (текстовий інтерфейс)
"""

import asyncio
import signal
import sys
from typing import Optional

import structlog
from rich.console import Console

from app.config import settings
from app.database import init_db, close_db
from app.scheduler import scheduler_manager
from app.services import proxy_manager

# Налаштування логування
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer() if settings.log_format.value == "json"
        else structlog.dev.ConsoleRenderer()
    ],
    wrapper_class=structlog.stdlib.BoundLogger,
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger(__name__)
console = Console()


class Application:
    """
    Головний клас додатку.

    Керує життєвим циклом всіх компонентів системи.
    """

    def __init__(self):
        self._is_running = False
        self._shutdown_event = asyncio.Event()

    async def startup(self) -> None:
        """Ініціалізація всіх компонентів."""
        logger.info("Запуск системи автоматизації YouTube Shorts")

        # Створюємо директорії
        settings.ensure_directories()

        # Ініціалізуємо базу даних
        await init_db()
        logger.info("База даних ініціалізована")

        # Запускаємо моніторинг проксі
        await proxy_manager.start_health_checker()
        logger.info("Моніторинг проксі запущено")

        # Запускаємо планувальник
        await scheduler_manager.start()
        logger.info("Планувальник запущено")

        self._is_running = True

    async def shutdown(self) -> None:
        """Коректне завершення роботи."""
        logger.info("Зупинка системи...")

        self._is_running = False

        # Зупиняємо планувальник
        await scheduler_manager.stop()

        # Зупиняємо моніторинг проксі
        await proxy_manager.stop_health_checker()

        # Закриваємо базу даних
        await close_db()

        logger.info("Система зупинена")

    async def run(self) -> None:
        """Запускає систему та чекає на сигнал завершення."""
        await self.startup()

        # Налаштовуємо обробку сигналів
        loop = asyncio.get_event_loop()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(
                    sig,
                    lambda: asyncio.create_task(self._handle_signal())
                )
            except NotImplementedError:
                # Windows не підтримує add_signal_handler
                pass

        logger.info("Система готова до роботи")

        # Чекаємо на сигнал завершення
        await self._shutdown_event.wait()

        await self.shutdown()

    async def _handle_signal(self) -> None:
        """Обробляє сигнал завершення."""
        logger.info("Отримано сигнал завершення")
        self._shutdown_event.set()


def run_daemon() -> None:
    """Запускає систему як daemon."""
    app = Application()

    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        logger.info("Перервано користувачем")


def run_cli() -> None:
    """Запускає CLI інтерфейс."""
    from app.cli import main
    main()


def main() -> None:
    """
    Головна точка входу.

    Визначає режим запуску на основі аргументів командного рядка.
    """
    if len(sys.argv) > 1:
        if sys.argv[1] == "daemon":
            # Запуск як daemon
            console.print("[bold green]Запуск системи в режимі daemon...[/]")
            run_daemon()
        else:
            # CLI команди
            run_cli()
    else:
        # За замовчуванням - CLI
        run_cli()


if __name__ == "__main__":
    main()
