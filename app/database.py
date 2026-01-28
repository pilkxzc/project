"""
Модуль керування базою даних.

Підтримує асинхронні операції з PostgreSQL та SQLite.
Надає сесії для роботи з ORM.
"""

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Optional

import structlog
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool

from app.config import settings
from app.models import Base

logger = structlog.get_logger(__name__)


class DatabaseManager:
    """Менеджер бази даних з підтримкою асинхронних операцій."""

    _instance: Optional["DatabaseManager"] = None
    _lock = asyncio.Lock()

    def __new__(cls) -> "DatabaseManager":
        """Singleton патерн."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        """Ініціалізація (викликається лише раз)."""
        if self._initialized:
            return

        self._initialized = True
        self._engine = None
        self._session_factory = None

        # Визначення типу бази даних
        self._is_sqlite = settings.database_url.startswith("sqlite")

        logger.info(
            "Ініціалізація DatabaseManager",
            database_type="SQLite" if self._is_sqlite else "PostgreSQL"
        )

    async def initialize(self) -> None:
        """Асинхронна ініціалізація підключення до БД."""
        async with self._lock:
            if self._engine is not None:
                return

            # Налаштування для різних типів БД
            if self._is_sqlite:
                # SQLite з in-memory пулом для тестів або StaticPool
                engine_kwargs = {
                    "poolclass": StaticPool,
                    "connect_args": {"check_same_thread": False},
                }
            else:
                # PostgreSQL з NullPool для кращої сумісності з asyncio
                engine_kwargs = {
                    "poolclass": NullPool,
                }

            self._engine = create_async_engine(
                settings.database_url,
                echo=settings.log_level == "DEBUG",
                **engine_kwargs
            )

            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )

            # Створення таблиць
            await self._create_tables()

            logger.info("База даних ініціалізована успішно")

    async def _create_tables(self) -> None:
        """Створює всі таблиці в базі даних."""
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            logger.info("Таблиці бази даних створено")

    async def close(self) -> None:
        """Закриття підключення до бази даних."""
        if self._engine:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None
            logger.info("Підключення до бази даних закрито")

    @asynccontextmanager
    async def session(self) -> AsyncGenerator[AsyncSession, None]:
        """
        Контекстний менеджер для отримання сесії.

        Використання:
            async with db.session() as session:
                result = await session.execute(query)
        """
        if self._session_factory is None:
            await self.initialize()

        session = self._session_factory()
        try:
            yield session
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.error("Помилка транзакції БД", error=str(e))
            raise
        finally:
            await session.close()

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession, None]:
        """
        Контекстний менеджер для явної транзакції.

        Використання:
            async with db.transaction() as session:
                await session.execute(...)
                # commit автоматично при виході
        """
        async with self.session() as session:
            async with session.begin():
                yield session

    async def health_check(self) -> bool:
        """Перевірка стану підключення до БД."""
        try:
            async with self.session() as session:
                await session.execute(text("SELECT 1"))
            return True
        except Exception as e:
            logger.error("Помилка перевірки БД", error=str(e))
            return False

    @property
    def engine(self):
        """Повертає engine бази даних."""
        return self._engine


# Глобальний екземпляр
db = DatabaseManager()


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Функція для dependency injection."""
    async with db.session() as session:
        yield session


async def init_db() -> None:
    """Ініціалізація бази даних при запуску."""
    await db.initialize()
    logger.info("База даних готова до роботи")


async def close_db() -> None:
    """Закриття бази даних при завершенні."""
    await db.close()
