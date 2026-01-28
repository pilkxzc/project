"""
CLI команди для перегляду статистики системи.

Всі повідомлення УКРАЇНСЬКОЮ.
"""

import asyncio
from datetime import datetime, timedelta
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from app.database import db, init_db
from app.models import Video, Account, Upload, Error, VideoStatus, AccountStatus

app = typer.Typer(help="📊 Статистика системи")
console = Console()


def run_async(coro):
    """Допоміжна функція для запуску async коду."""
    return asyncio.get_event_loop().run_until_complete(coro)


@app.command("загальна")
def general_stats():
    """
    📊 Загальна статистика системи.
    """
    from sqlalchemy import select, func

    async def _stats():
        await init_db()

        async with db.session() as session:
            # Відео
            videos_result = await session.execute(select(Video))
            videos = list(videos_result.scalars().all())

            # Акаунти
            accounts_result = await session.execute(select(Account))
            accounts = list(accounts_result.scalars().all())

            # Завантаження
            uploads_result = await session.execute(
                select(Upload).where(Upload.status == "completed")
            )
            uploads = list(uploads_result.scalars().all())

        # Підрахунки
        video_by_status = {}
        for status in VideoStatus:
            count = sum(1 for v in videos if v.status == status.value)
            if count > 0:
                video_by_status[status.value] = count

        active_accounts = sum(1 for a in accounts if a.status == AccountStatus.ACTIVE.value)
        today = datetime.utcnow().date()
        today_uploads = sum(
            1 for u in uploads
            if u.completed_at and u.completed_at.date() == today
        )

        # Виводимо
        console.print(Panel.fit(
            "[bold]📊 Загальна статистика системи[/]",
            border_style="blue"
        ))

        console.print("\n[bold]📹 Відео:[/]")
        console.print(f"   Всього: {len(videos)}")
        for status, count in video_by_status.items():
            icon = {
                "discovered": "🔍",
                "downloaded": "⬇️",
                "transformed": "🎬",
                "transcribed": "📝",
                "ready": "✅",
                "uploaded": "🚀",
                "failed": "❌",
            }.get(status, "•")
            console.print(f"   {icon} {status}: {count}")

        console.print("\n[bold]👤 Акаунти:[/]")
        console.print(f"   Всього: {len(accounts)}")
        console.print(f"   Активних: [green]{active_accounts}[/]")

        console.print("\n[bold]🚀 Завантаження:[/]")
        console.print(f"   Всього успішних: {len(uploads)}")
        console.print(f"   Сьогодні: {today_uploads}")

    run_async(_stats())


@app.command("відео")
def video_stats(
    ліміт: int = typer.Option(20, "--ліміт", "-л", help="Кількість записів"),
    статус: Optional[str] = typer.Option(None, "--статус", "-с", help="Фільтр за статусом")
):
    """
    📹 Список відео з статистикою.
    """
    from sqlalchemy import select

    async def _stats():
        await init_db()

        async with db.session() as session:
            query = select(Video).order_by(Video.discovered_at.desc()).limit(ліміт)

            if статус:
                query = query.where(Video.status == статус)

            result = await session.execute(query)
            videos = list(result.scalars().all())

        if not videos:
            console.print("Немає відео", style="yellow")
            return

        table = Table(title=f"📹 Останні відео ({len(videos)})")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("TikTok ID", style="blue")
        table.add_column("Автор", style="green")
        table.add_column("Перегляди", justify="right")
        table.add_column("Статус", style="yellow")
        table.add_column("Заголовок (EN)", max_width=30)
        table.add_column("Знайдено")

        for v in videos:
            status_style = {
                "ready": "green",
                "uploaded": "green bold",
                "failed": "red",
            }.get(v.status, "white")

            table.add_row(
                str(v.id),
                v.tiktok_id[:12] + "..." if len(v.tiktok_id) > 12 else v.tiktok_id,
                v.tiktok_author or "—",
                f"{v.views_count:,}" if v.views_count else "—",
                f"[{status_style}]{v.status}[/]",
                (v.generated_title or v.original_title or "—")[:30],
                v.discovered_at.strftime("%d.%m %H:%M") if v.discovered_at else "—"
            )

        console.print(table)

    run_async(_stats())


@app.command("завантаження")
def upload_stats(
    ліміт: int = typer.Option(20, "--ліміт", "-л", help="Кількість записів"),
    акаунт: Optional[int] = typer.Option(None, "--акаунт", "-а", help="Фільтр за акаунтом")
):
    """
    🚀 Історія завантажень на YouTube.
    """
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    async def _stats():
        await init_db()

        async with db.session() as session:
            query = (
                select(Upload)
                .options(selectinload(Upload.account), selectinload(Upload.video))
                .order_by(Upload.started_at.desc())
                .limit(ліміт)
            )

            if акаунт:
                query = query.where(Upload.account_id == акаунт)

            result = await session.execute(query)
            uploads = list(result.scalars().all())

        if not uploads:
            console.print("Немає завантажень", style="yellow")
            return

        table = Table(title=f"🚀 Історія завантажень ({len(uploads)})")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Акаунт", style="green")
        table.add_column("Відео ID", justify="right")
        table.add_column("YouTube ID", style="blue")
        table.add_column("Статус", style="yellow")
        table.add_column("Час")

        for u in uploads:
            status_style = {
                "completed": "green",
                "failed": "red",
                "quota_exceeded": "red",
                "uploading": "yellow",
            }.get(u.status, "white")

            table.add_row(
                str(u.id),
                u.account.name if u.account else "—",
                str(u.video_id),
                u.youtube_video_id or "—",
                f"[{status_style}]{u.status}[/]",
                u.started_at.strftime("%d.%m %H:%M") if u.started_at else "—"
            )

        console.print(table)

    run_async(_stats())


@app.command("помилки")
def error_stats(
    ліміт: int = typer.Option(20, "--ліміт", "-л", help="Кількість записів"),
    компонент: Optional[str] = typer.Option(None, "--компонент", "-к", help="Фільтр за компонентом")
):
    """
    ❌ Журнал помилок.
    """
    from sqlalchemy import select

    async def _stats():
        await init_db()

        async with db.session() as session:
            query = (
                select(Error)
                .order_by(Error.occurred_at.desc())
                .limit(ліміт)
            )

            if компонент:
                query = query.where(Error.component == компонент)

            result = await session.execute(query)
            errors = list(result.scalars().all())

        if not errors:
            console.print("Немає помилок (чудово!)", style="green")
            return

        table = Table(title=f"❌ Помилки ({len(errors)})")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Компонент", style="blue")
        table.add_column("Тип", style="red")
        table.add_column("Повідомлення", max_width=40)
        table.add_column("Час")

        for e in errors:
            table.add_row(
                str(e.id),
                e.component or "—",
                e.error_type or "—",
                (e.error_message or "—")[:40],
                e.occurred_at.strftime("%d.%m %H:%M") if e.occurred_at else "—"
            )

        console.print(table)

    run_async(_stats())


@app.command("акаунти")
def account_stats():
    """
    👤 Статистика акаунтів.
    """
    from sqlalchemy import select

    async def _stats():
        await init_db()

        async with db.session() as session:
            result = await session.execute(select(Account))
            accounts = list(result.scalars().all())

        if not accounts:
            console.print("Немає акаунтів", style="yellow")
            return

        table = Table(title="👤 Статистика акаунтів")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Назва", style="green")
        table.add_column("Статус", style="yellow")
        table.add_column("Сьогодні", justify="right")
        table.add_column("Всього", justify="right")
        table.add_column("Успішних", justify="right")
        table.add_column("Невдалих", justify="right")
        table.add_column("Останнє завант.")

        for a in accounts:
            status_style = {
                AccountStatus.ACTIVE.value: "green",
                AccountStatus.PAUSED.value: "yellow",
                AccountStatus.QUOTA_EXCEEDED.value: "red",
            }.get(a.status, "white")

            table.add_row(
                str(a.id),
                a.name,
                f"[{status_style}]{a.status}[/]",
                f"{a.uploads_today}/{a.daily_upload_limit}",
                str(a.total_uploads),
                f"[green]{a.successful_uploads}[/]",
                f"[red]{a.failed_uploads}[/]" if a.failed_uploads else "0",
                a.last_upload_at.strftime("%d.%m %H:%M") if a.last_upload_at else "—"
            )

        console.print(table)

    run_async(_stats())


@app.command("за-день")
def daily_stats(
    дата: Optional[str] = typer.Option(None, "--дата", "-д", help="Дата (YYYY-MM-DD)")
):
    """
    📅 Статистика за день.
    """
    from sqlalchemy import select

    target_date = datetime.utcnow().date()
    if дата:
        try:
            target_date = datetime.strptime(дата, "%Y-%m-%d").date()
        except ValueError:
            console.print("❌ Невірний формат дати. Використовуйте YYYY-MM-DD", style="red")
            return

    async def _stats():
        await init_db()

        start = datetime.combine(target_date, datetime.min.time())
        end = start + timedelta(days=1)

        async with db.session() as session:
            # Відео знайдені за день
            discovered = await session.execute(
                select(Video).where(
                    Video.discovered_at >= start,
                    Video.discovered_at < end
                )
            )
            discovered_count = len(list(discovered.scalars().all()))

            # Завантаження за день
            uploads = await session.execute(
                select(Upload).where(
                    Upload.completed_at >= start,
                    Upload.completed_at < end,
                    Upload.status == "completed"
                )
            )
            uploads_list = list(uploads.scalars().all())

            # Помилки за день
            errors = await session.execute(
                select(Error).where(
                    Error.occurred_at >= start,
                    Error.occurred_at < end
                )
            )
            errors_count = len(list(errors.scalars().all()))

        console.print(Panel.fit(
            f"[bold]📅 Статистика за {target_date.strftime('%d.%m.%Y')}[/]",
            border_style="blue"
        ))

        console.print(f"\n   🔍 Знайдено відео: {discovered_count}")
        console.print(f"   🚀 Завантажено на YouTube: {len(uploads_list)}")
        console.print(f"   ❌ Помилок: {errors_count}")

        if uploads_list:
            # Групуємо по акаунтах
            by_account = {}
            for u in uploads_list:
                by_account[u.account_id] = by_account.get(u.account_id, 0) + 1

            console.print("\n   [bold]По акаунтах:[/]")
            for acc_id, count in sorted(by_account.items(), key=lambda x: -x[1]):
                console.print(f"   • Акаунт #{acc_id}: {count} відео")

    run_async(_stats())


@app.command("планувальник")
def scheduler_stats():
    """
    ⏰ Статистика планувальника.
    """
    from app.scheduler import scheduler_manager

    status = scheduler_manager.get_status()

    console.print(Panel.fit(
        "[bold]⏰ Статистика планувальника[/]",
        border_style="blue"
    ))

    console.print(f"\n   Запущено: {'[green]Так[/]' if status['is_running'] else '[red]Ні[/]'}")
    console.print(f"   Кількість задач: {status['jobs_count']}")

    if status['jobs']:
        console.print("\n   [bold]Заплановані задачі:[/]")
        for job in status['jobs']:
            console.print(f"   • {job['name']}")
            console.print(f"     Наступний запуск: {job['next_run'] or 'N/A'}")

    if status['recent_history']:
        console.print("\n   [bold]Останні виконання:[/]")
        for record in status['recent_history']:
            icon = "✅" if record['success'] else "❌"
            console.print(f"   {icon} {record['job_id']} - {record['timestamp']}")


@app.command("очистити-помилки")
def clear_errors(
    дні: int = typer.Option(7, "--дні", "-д", help="Видалити помилки старші за N днів"),
    підтвердити: bool = typer.Option(False, "--так", "-y")
):
    """
    🧹 Очистити старі записи помилок.
    """
    from rich.prompt import Confirm
    from sqlalchemy import delete

    if not підтвердити:
        if not Confirm.ask(f"Видалити помилки старші за {дні} днів?"):
            console.print("Скасовано", style="yellow")
            return

    async def _clear():
        await init_db()

        cutoff = datetime.utcnow() - timedelta(days=дні)

        async with db.session() as session:
            result = await session.execute(
                delete(Error).where(Error.occurred_at < cutoff)
            )

            console.print(f"✅ Видалено записів: {result.rowcount}", style="green")

    run_async(_clear())
