"""
Утиліти для повторних спроб операцій.

Надає декоратори та функції для надійного виконання
операцій з автоматичними повторними спробами.
"""

import asyncio
import functools
import random
from typing import Callable, Optional, Tuple, Type, Union

import structlog

logger = structlog.get_logger(__name__)


class RetryError(Exception):
    """Помилка після вичерпання всіх спроб."""

    def __init__(self, message: str, last_exception: Optional[Exception] = None):
        super().__init__(message)
        self.last_exception = last_exception


def retry(
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    max_delay: float = 60.0,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
    jitter: bool = True,
    on_retry: Optional[Callable] = None
):
    """
    Декоратор для повторних спроб виконання функції.

    Args:
        max_attempts: Максимальна кількість спроб
        delay: Початкова затримка між спробами (секунди)
        backoff: Множник для збільшення затримки
        max_delay: Максимальна затримка
        exceptions: Кортеж винятків для перехоплення
        jitter: Додавати випадкову варіацію до затримки
        on_retry: Callback при повторній спробі

    Usage:
        @retry(max_attempts=3, delay=1.0)
        async def unreliable_operation():
            ...
    """
    def decorator(func: Callable):
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            last_exception = None
            current_delay = delay

            for attempt in range(1, max_attempts + 1):
                try:
                    return await func(*args, **kwargs)

                except exceptions as e:
                    last_exception = e

                    if attempt == max_attempts:
                        logger.error(
                            "Вичерпано всі спроби",
                            function=func.__name__,
                            attempts=max_attempts,
                            error=str(e)
                        )
                        raise RetryError(
                            f"Не вдалося виконати {func.__name__} після {max_attempts} спроб",
                            last_exception=e
                        )

                    # Розраховуємо затримку
                    wait_time = min(current_delay, max_delay)
                    if jitter:
                        wait_time *= (0.5 + random.random())

                    logger.warning(
                        "Повторна спроба",
                        function=func.__name__,
                        attempt=attempt,
                        max_attempts=max_attempts,
                        wait_seconds=round(wait_time, 2),
                        error=str(e)
                    )

                    if on_retry:
                        on_retry(attempt, e)

                    await asyncio.sleep(wait_time)
                    current_delay *= backoff

        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            import time

            last_exception = None
            current_delay = delay

            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)

                except exceptions as e:
                    last_exception = e

                    if attempt == max_attempts:
                        raise RetryError(
                            f"Не вдалося виконати {func.__name__} після {max_attempts} спроб",
                            last_exception=e
                        )

                    wait_time = min(current_delay, max_delay)
                    if jitter:
                        wait_time *= (0.5 + random.random())

                    if on_retry:
                        on_retry(attempt, e)

                    time.sleep(wait_time)
                    current_delay *= backoff

        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper

    return decorator


async def retry_async(
    func: Callable,
    *args,
    max_attempts: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
    **kwargs
):
    """
    Функція для виконання операції з повторними спробами.

    Args:
        func: Асинхронна функція для виконання
        *args: Позиційні аргументи
        max_attempts: Максимальна кількість спроб
        delay: Початкова затримка
        backoff: Множник затримки
        exceptions: Винятки для перехоплення
        **kwargs: Іменовані аргументи

    Returns:
        Результат виконання функції

    Raises:
        RetryError: Якщо всі спроби вичерпано
    """
    last_exception = None
    current_delay = delay

    for attempt in range(1, max_attempts + 1):
        try:
            return await func(*args, **kwargs)

        except exceptions as e:
            last_exception = e

            if attempt == max_attempts:
                raise RetryError(
                    f"Не вдалося виконати після {max_attempts} спроб",
                    last_exception=e
                )

            await asyncio.sleep(current_delay)
            current_delay *= backoff


class CircuitBreaker:
    """
    Реалізація патерну Circuit Breaker.

    Запобігає повторним викликам до сервісу, який не працює.
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 30.0,
        expected_exception: Type[Exception] = Exception
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception

        self._failure_count = 0
        self._last_failure_time: Optional[float] = None
        self._state = "closed"  # closed, open, half_open

    @property
    def is_open(self) -> bool:
        """Чи відкритий circuit breaker."""
        if self._state == "open":
            import time
            if time.time() - self._last_failure_time > self.recovery_timeout:
                self._state = "half_open"
                return False
            return True
        return False

    def record_success(self):
        """Записує успішний виклик."""
        self._failure_count = 0
        self._state = "closed"

    def record_failure(self):
        """Записує невдалий виклик."""
        import time

        self._failure_count += 1
        self._last_failure_time = time.time()

        if self._failure_count >= self.failure_threshold:
            self._state = "open"
            logger.warning(
                "Circuit breaker відкрито",
                failures=self._failure_count
            )

    def __call__(self, func: Callable):
        """Декоратор для функції."""
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            if self.is_open:
                raise RuntimeError("Circuit breaker відкрито")

            try:
                result = await func(*args, **kwargs)
                self.record_success()
                return result

            except self.expected_exception as e:
                self.record_failure()
                raise

        return wrapper
