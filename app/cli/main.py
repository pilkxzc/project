"""
Головний модуль CLI інтерфейсу.

Всі команди, підказки та повідомлення - УКРАЇНСЬКОЮ.
Тільки згенерований контент (метадані) - англійською.
"""

import asyncio
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from app.cli.accounts import app as accounts_app
from app.cli.proxies import app as proxies_app
from app.cli.stats import app as stats_app

# Головний CLI додаток
app = typer.Typer(
    name="shorts",
    help="🎬 Система автоматизації YouTube Shorts",
    no_args_is_help=True
)

# Підключаємо підкоманди
app.add_typer(accounts_app, name="акаунти", help="Керування YouTube акаунтами")
app.add_typer(proxies_app, name="проксі", help="Керування проксі серверами")
app.add_typer(stats_app, name="статистика", help="Статистика системи")

console = Console()


def run_async(coro):
    """Допоміжна функція для запуску async коду."""
    return asyncio.get_event_loop().run_until_complete(coro)


@app.command("запуск")
def start_system(
    демон: bool = typer.Option(False, "--демон", "-d", help="Запустити у фоновому режимі"),
    без_планувальника: bool = typer.Option(False, "--без-планувальника", help="Без автоматичних задач")
):
    """
    🚀 Запустити систему автоматизації.

    Запускає планувальник та починає обробку пайплайна.
    """
    from app.database import init_db
    from app.scheduler import scheduler_manager
    from app.services import proxy_manager

    console.print(Panel.fit(
        "🚀 [bold green]Запуск системи автоматизації YouTube Shorts[/]",
        border_style="green"
    ))

    async def _start():
        # Ініціалізація БД
        console.print("📦 Ініціалізація бази даних...", style="blue")
        await init_db()

        # Запуск перевірки проксі
        console.print("🌐 Запуск моніторингу проксі...", style="blue")
        await proxy_manager.start_health_checker()

        if not без_планувальника:
            # Запуск планувальника
            console.print("⏰ Запуск планувальника...", style="blue")
            await scheduler_manager.start()

            console.print("\n✅ [bold green]Система запущена![/]")
            console.print("Натисніть Ctrl+C для зупинки\n")

            # Тримаємо процес активним
            try:
                while True:
                    await asyncio.sleep(1)
            except KeyboardInterrupt:
                console.print("\n🛑 Зупинка системи...", style="yellow")
                await scheduler_manager.stop()
                await proxy_manager.stop_health_checker()
        else:
            console.print("✅ [bold green]Система готова (без планувальника)[/]")

    run_async(_start())


@app.command("зупинка")
def stop_system():
    """
    🛑 Зупинити систему.

    Зупиняє планувальник та всі активні задачі.
    """
    from app.scheduler import scheduler_manager

    console.print("🛑 Зупинка системи...", style="yellow")

    async def _stop():
        await scheduler_manager.stop()

    run_async(_stop())
    console.print("✅ Систему зупинено")


@app.command("пауза")
def pause_system():
    """
    ⏸️ Призупинити планувальник.

    Задачі не виконуються, але система залишається активною.
    """
    from app.scheduler import scheduler_manager

    scheduler_manager.pause()
    console.print("⏸️ Планувальник призупинено", style="yellow")


@app.command("відновити")
def resume_system():
    """
    ▶️ Відновити планувальник.

    Продовжує виконання запланованих задач.
    """
    from app.scheduler import scheduler_manager

    scheduler_manager.resume()
    console.print("▶️ Планувальник відновлено", style="green")


@app.command("пайплайн")
def run_pipeline(
    етап: Optional[str] = typer.Option(None, "--етап", "-е", help="Конкретний етап (fetch/download/transform/transcribe/metadata/upload)"),
    ліміт: int = typer.Option(10, "--ліміт", "-л", help="Ліміт обробки")
):
    """
    🔄 Запустити пайплайн обробки.

    Можна запустити повний цикл або окремий етап.
    """
    from app.database import init_db
    from app.pipeline import pipeline, PipelineStage

    console.print("🔄 Запуск пайплайна...", style="blue")

    async def _run():
        await init_db()

        if етап:
            stage_map = {
                "fetch": PipelineStage.FETCH,
                "download": PipelineStage.DOWNLOAD,
                "transform": PipelineStage.TRANSFORM,
                "transcribe": PipelineStage.TRANSCRIBE,
                "metadata": PipelineStage.GENERATE_META,
                "upload": PipelineStage.UPLOAD,
            }

            stage = stage_map.get(етап.lower())
            if not stage:
                console.print(f"❌ Невідомий етап: {етап}", style="red")
                return

            console.print(f"Запуск етапу: {stage.value}")
            stats = await pipeline.run_stage(stage, limit=ліміт)
        else:
            console.print("Запуск повного циклу")
            stats = await pipeline.run_full()
            stats = stats.to_dict()

        # Виводимо результати
        console.print("\n📊 Результати:", style="bold")
        for key, value in stats.items():
            if isinstance(value, dict):
                console.print(f"  {key}:")
                for k, v in value.items():
                    console.print(f"    {k}: {v}")
            else:
                console.print(f"  {key}: {value}")

    run_async(_run())


@app.command("задачі")
def list_jobs():
    """
    📋 Показати заплановані задачі.

    Виводить список всіх задач планувальника.
    """
    from app.scheduler import scheduler_manager

    jobs = scheduler_manager.get_jobs()

    if not jobs:
        console.print("Немає запланованих задач", style="yellow")
        return

    table = Table(title="📋 Заплановані задачі")
    table.add_column("ID", style="cyan")
    table.add_column("Назва", style="green")
    table.add_column("Наступний запуск", style="yellow")
    table.add_column("Тригер", style="blue")

    for job in jobs:
        table.add_row(
            job["id"],
            job["name"],
            job["next_run"] or "N/A",
            job["trigger"]
        )

    console.print(table)


@app.command("виконати")
def run_job(
    задача: str = typer.Argument(..., help="ID задачі для виконання")
):
    """
    ⚡ Виконати задачу негайно.

    Запускає вказану задачу без очікування.
    """
    from app.scheduler import scheduler_manager

    async def _run():
        result = await scheduler_manager.run_job_now(задача)
        if result:
            console.print(f"✅ Задачу '{задача}' запущено", style="green")
        else:
            console.print(f"❌ Задачу '{задача}' не знайдено", style="red")

    run_async(_run())


@app.command("статус")
def show_status():
    """
    📊 Показати статус системи.

    Виводить загальну інформацію про стан системи.
    """
    from app.database import init_db
    from app.pipeline import pipeline
    from app.scheduler import scheduler_manager

    async def _status():
        await init_db()

        # Статус пайплайна
        pipeline_status = await pipeline.get_status()

        # Статус планувальника
        scheduler_status = scheduler_manager.get_status()

        # Виводимо
        console.print(Panel.fit("📊 [bold]Статус системи[/]", border_style="blue"))

        # Пайплайн
        console.print("\n🔄 [bold]Пайплайн:[/]")
        console.print(f"  Виконується: {'Так' if pipeline_status['is_running'] else 'Ні'}")
        console.print(f"  Поточний етап: {pipeline_status['current_stage'] or 'N/A'}")
        console.print(f"  Активні акаунти: {pipeline_status['active_accounts']}")

        # Відео за статусами
        console.print("\n📹 [bold]Відео за статусами:[/]")
        for status, count in pipeline_status['video_counts'].items():
            if count > 0:
                console.print(f"  {status}: {count}")

        # Планувальник
        console.print("\n⏰ [bold]Планувальник:[/]")
        console.print(f"  Запущено: {'Так' if scheduler_status['is_running'] else 'Ні'}")
        console.print(f"  Кількість задач: {scheduler_status['jobs_count']}")

    run_async(_status())


@app.command("обробити")
def process_video(
    video_id: int = typer.Argument(..., help="ID відео для обробки"),
    account_id: Optional[int] = typer.Option(None, "--акаунт", "-а", help="ID акаунта для завантаження")
):
    """
    🎬 Обробити окреме відео.

    Проводить відео через весь пайплайн.
    """
    from app.database import init_db
    from app.pipeline import pipeline

    console.print(f"🎬 Обробка відео #{video_id}...", style="blue")

    async def _process():
        await init_db()
        result = await pipeline.process_single_video(video_id, account_id)

        if result:
            console.print("✅ Відео успішно оброблено!", style="green")
        else:
            console.print("❌ Помилка обробки відео", style="red")

    run_async(_process())


@app.command("меню")
def interactive_menu():
    """
    🖥️ Відкрити інтерактивне меню керування.

    Зручний інтерфейс для всіх операцій системи.
    """
    from app.tui.dashboard import run_dashboard
    run_dashboard()


@app.command("версія")
def show_version():
    """
    ℹ️ Показати версію системи.
    """
    console.print(Panel.fit(
        "[bold]YouTube Shorts Automation System[/]\n"
        "Версія: 1.0.0\n"
        "Python Pipeline • Local AI • Multi-Account",
        title="ℹ️ Інформація",
        border_style="blue"
    ))


# Точка входу
def main():
    """Головна точка входу CLI."""
    app()


if __name__ == "__main__":
    main()
