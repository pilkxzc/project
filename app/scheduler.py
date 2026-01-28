"""
Планувальник задач системи.

Керує автоматичним запуском:
- Пошуку нових відео
- Обробки пайплайна
- Завантаження на YouTube
- Перевірки здоров'я проксі
- Очищення старих файлів
"""

import asyncio
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

import structlog
from apscheduler.executors.asyncio import AsyncIOExecutor
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.pipeline import pipeline, PipelineStage
from app.services import proxy_manager, video_downloader

logger = structlog.get_logger(__name__)


class SchedulerManager:
    """
    Менеджер планувальника задач.

    Використовує APScheduler для запуску періодичних задач:
    - Пошук нових відео
    - Обробка черги
    - Моніторинг системи
    """

    def __init__(self):
        self._scheduler: Optional[AsyncIOScheduler] = None
        self._is_running = False
        self._job_history: List[Dict[str, Any]] = []

    async def initialize(self) -> None:
        """Ініціалізація планувальника."""
        if self._scheduler is not None:
            return

        # Налаштування планувальника
        jobstores = {
            "default": MemoryJobStore()
        }

        executors = {
            "default": AsyncIOExecutor()
        }

        job_defaults = {
            "coalesce": True,  # Об'єднує пропущені запуски
            "max_instances": 1,  # Максимум один екземпляр задачі
            "misfire_grace_time": 300  # 5 хвилин на пропущений запуск
        }

        self._scheduler = AsyncIOScheduler(
            jobstores=jobstores,
            executors=executors,
            job_defaults=job_defaults,
            timezone=settings.scheduler_timezone
        )

        # Додаємо задачі
        self._setup_jobs()

        logger.info(
            "Планувальник ініціалізовано",
            timezone=settings.scheduler_timezone
        )

    def _setup_jobs(self) -> None:
        """Налаштовує всі заплановані задачі."""

        # 1. Пошук нових TikTok відео
        self._scheduler.add_job(
            self._job_fetch_videos,
            trigger=IntervalTrigger(minutes=settings.fetch_interval_minutes),
            id="fetch_videos",
            name="Пошук TikTok відео",
            replace_existing=True
        )

        # 2. Обробка пайплайна (завантаження, трансформація, транскрипція, метадані)
        self._scheduler.add_job(
            self._job_process_pipeline,
            trigger=IntervalTrigger(minutes=10),
            id="process_pipeline",
            name="Обробка пайплайна",
            replace_existing=True
        )

        # 3. Завантаження на YouTube
        self._scheduler.add_job(
            self._job_upload_videos,
            trigger=IntervalTrigger(minutes=settings.upload_interval_minutes),
            id="upload_videos",
            name="Завантаження на YouTube",
            replace_existing=True
        )

        # 4. Перевірка здоров'я проксі
        self._scheduler.add_job(
            self._job_health_check_proxies,
            trigger=IntervalTrigger(seconds=settings.proxy_health_check_interval),
            id="health_check_proxies",
            name="Перевірка проксі",
            replace_existing=True
        )

        # 5. Очищення старих файлів (раз на день)
        self._scheduler.add_job(
            self._job_cleanup_files,
            trigger=CronTrigger(hour=3, minute=0),  # О 3:00 ночі
            id="cleanup_files",
            name="Очищення файлів",
            replace_existing=True
        )

        # 6. Скидання денних лічильників акаунтів (опівночі EST)
        self._scheduler.add_job(
            self._job_reset_daily_counters,
            trigger=CronTrigger(hour=0, minute=0),
            id="reset_counters",
            name="Скидання лічильників",
            replace_existing=True
        )

        logger.info("Задачі планувальника налаштовано")

    async def start(self) -> None:
        """Запускає планувальник."""
        if self._is_running:
            logger.warning("Планувальник вже запущено")
            return

        await self.initialize()

        self._scheduler.start()
        self._is_running = True

        logger.info("Планувальник запущено")

        # Виводимо наступні запуски
        jobs = self._scheduler.get_jobs()
        for job in jobs:
            logger.info(
                f"Задача: {job.name}",
                next_run=job.next_run_time.isoformat() if job.next_run_time else "N/A"
            )

    async def stop(self) -> None:
        """Зупиняє планувальник."""
        if not self._is_running:
            return

        self._scheduler.shutdown(wait=True)
        self._is_running = False

        logger.info("Планувальник зупинено")

    def pause(self) -> None:
        """Призупиняє всі задачі."""
        if self._scheduler:
            self._scheduler.pause()
            logger.info("Планувальник призупинено")

    def resume(self) -> None:
        """Відновлює всі задачі."""
        if self._scheduler:
            self._scheduler.resume()
            logger.info("Планувальник відновлено")

    async def run_job_now(self, job_id: str) -> bool:
        """
        Запускає задачу негайно.

        Args:
            job_id: ID задачі

        Returns:
            True якщо задачу знайдено та запущено
        """
        if not self._scheduler:
            return False

        job = self._scheduler.get_job(job_id)
        if not job:
            logger.warning(f"Задачу {job_id} не знайдено")
            return False

        # Запускаємо задачу
        job.modify(next_run_time=datetime.now())

        logger.info(f"Задачу {job_id} запущено вручну")

        return True

    def _record_job_run(
        self,
        job_id: str,
        success: bool,
        details: Optional[Dict] = None
    ) -> None:
        """Записує результат виконання задачі."""
        record = {
            "job_id": job_id,
            "timestamp": datetime.utcnow().isoformat(),
            "success": success,
            "details": details or {}
        }

        self._job_history.append(record)

        # Зберігаємо тільки останні 100 записів
        if len(self._job_history) > 100:
            self._job_history = self._job_history[-100:]

    # === ЗАДАЧІ ===

    async def _job_fetch_videos(self) -> None:
        """Задача: пошук нових TikTok відео."""
        logger.info("Запуск задачі: пошук відео")

        try:
            stats = await pipeline.run_stage(PipelineStage.FETCH)
            self._record_job_run("fetch_videos", True, stats)

        except Exception as e:
            logger.error("Помилка пошуку відео", error=str(e))
            self._record_job_run("fetch_videos", False, {"error": str(e)})

    async def _job_process_pipeline(self) -> None:
        """Задача: обробка пайплайна (без завантаження на YouTube)."""
        logger.info("Запуск задачі: обробка пайплайна")

        try:
            # Завантаження
            download_stats = await pipeline.run_stage(PipelineStage.DOWNLOAD, limit=5)

            # Трансформація
            transform_stats = await pipeline.run_stage(PipelineStage.TRANSFORM, limit=3)

            # Транскрипція
            transcribe_stats = await pipeline.run_stage(PipelineStage.TRANSCRIBE, limit=3)

            # Генерація метаданих
            meta_stats = await pipeline.run_stage(PipelineStage.GENERATE_META, limit=3)

            combined_stats = {
                "download": download_stats,
                "transform": transform_stats,
                "transcribe": transcribe_stats,
                "metadata": meta_stats
            }

            self._record_job_run("process_pipeline", True, combined_stats)

        except Exception as e:
            logger.error("Помилка обробки пайплайна", error=str(e))
            self._record_job_run("process_pipeline", False, {"error": str(e)})

    async def _job_upload_videos(self) -> None:
        """Задача: завантаження на YouTube."""
        logger.info("Запуск задачі: завантаження на YouTube")

        try:
            stats = await pipeline.run_stage(PipelineStage.UPLOAD, limit=5)
            self._record_job_run("upload_videos", True, stats)

        except Exception as e:
            logger.error("Помилка завантаження", error=str(e))
            self._record_job_run("upload_videos", False, {"error": str(e)})

    async def _job_health_check_proxies(self) -> None:
        """Задача: перевірка здоров'я проксі."""
        logger.debug("Запуск задачі: перевірка проксі")

        try:
            results = await proxy_manager.check_all_proxies()
            active = sum(1 for r in results.values() if r)
            failed = len(results) - active

            self._record_job_run("health_check_proxies", True, {
                "active": active,
                "failed": failed
            })

        except Exception as e:
            logger.error("Помилка перевірки проксі", error=str(e))
            self._record_job_run("health_check_proxies", False, {"error": str(e)})

    async def _job_cleanup_files(self) -> None:
        """Задача: очищення старих файлів."""
        logger.info("Запуск задачі: очищення файлів")

        try:
            deleted = await video_downloader.cleanup_old_originals(days=7)

            self._record_job_run("cleanup_files", True, {
                "deleted_files": deleted
            })

        except Exception as e:
            logger.error("Помилка очищення", error=str(e))
            self._record_job_run("cleanup_files", False, {"error": str(e)})

    async def _job_reset_daily_counters(self) -> None:
        """Задача: скидання денних лічильників акаунтів."""
        from sqlalchemy import update

        from app.database import db
        from app.models import Account

        logger.info("Запуск задачі: скидання лічильників")

        try:
            async with db.session() as session:
                await session.execute(
                    update(Account).values(
                        uploads_today=0,
                        last_upload_reset=datetime.utcnow()
                    )
                )

            self._record_job_run("reset_counters", True)

        except Exception as e:
            logger.error("Помилка скидання лічильників", error=str(e))
            self._record_job_run("reset_counters", False, {"error": str(e)})

    # === ІНФОРМАЦІЯ ===

    def get_jobs(self) -> List[Dict[str, Any]]:
        """Повертає список задач."""
        if not self._scheduler:
            return []

        jobs = []
        for job in self._scheduler.get_jobs():
            jobs.append({
                "id": job.id,
                "name": job.name,
                "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
                "trigger": str(job.trigger)
            })

        return jobs

    def get_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Повертає історію виконання задач."""
        return self._job_history[-limit:]

    def get_status(self) -> Dict[str, Any]:
        """Повертає статус планувальника."""
        return {
            "is_running": self._is_running,
            "jobs_count": len(self._scheduler.get_jobs()) if self._scheduler else 0,
            "jobs": self.get_jobs(),
            "recent_history": self.get_history(5)
        }


# Глобальний екземпляр
scheduler_manager = SchedulerManager()
