"""
Інтерактивна консольна панель керування.

Запуск: python -m app.tui.dashboard
або:    shorts меню
"""

import asyncio
import os
import sys
from datetime import datetime
from typing import Optional, List, Dict, Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Prompt, Confirm, IntPrompt
from rich.layout import Layout
from rich.live import Live
from rich.text import Text
from rich import box
from rich.align import Align
from rich.style import Style


console = Console()


def clear_screen():
    """Очищає екран."""
    os.system('cls' if os.name == 'nt' else 'clear')


def run_async(coro):
    """Запускає async функцію."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    return loop.run_until_complete(coro)


class Dashboard:
    """Головна панель керування системою."""

    def __init__(self):
        self.running = True
        self._db_initialized = False

    async def _ensure_db(self):
        """Ініціалізує БД якщо потрібно."""
        if not self._db_initialized:
            from app.database import init_db
            await init_db()
            self._db_initialized = True

    def show_header(self, title: str = "YOUTUBE SHORTS AUTOMATION"):
        """Показує заголовок."""
        clear_screen()
        header = Panel(
            Align.center(
                Text(f"🎬 {title}", style="bold white"),
            ),
            style="bold blue",
            box=box.DOUBLE
        )
        console.print(header)
        console.print()

    def show_menu(self, title: str, options: List[tuple]) -> str:
        """
        Показує меню з опціями.

        Args:
            title: Заголовок меню
            options: Список (ключ, опис)

        Returns:
            Вибраний ключ
        """
        table = Table(
            title=f"[bold cyan]{title}[/]",
            box=box.ROUNDED,
            show_header=False,
            padding=(0, 2)
        )
        table.add_column("Ключ", style="bold yellow", width=6)
        table.add_column("Опція", style="white")

        for key, description in options:
            table.add_row(f"[{key}]", description)

        console.print(table)
        console.print()

        valid_keys = [str(opt[0]).lower() for opt in options]

        while True:
            choice = Prompt.ask(
                "[bold green]Виберіть опцію[/]",
                default="0"
            ).lower().strip()

            if choice in valid_keys:
                return choice

            console.print("[red]Невірний вибір. Спробуйте ще раз.[/]")

    # ═══════════════════════════════════════════════════════════════
    # ГОЛОВНЕ МЕНЮ
    # ═══════════════════════════════════════════════════════════════

    def main_menu(self):
        """Головне меню системи."""
        while self.running:
            self.show_header()

            # Показуємо швидку статистику
            run_async(self._show_quick_stats())

            choice = self.show_menu("ГОЛОВНЕ МЕНЮ", [
                ("1", "📊 Статус системи"),
                ("2", "▶️  Запустити пайплайн"),
                ("3", "👤 Керування акаунтами"),
                ("4", "🌐 Керування проксі"),
                ("5", "📹 Керування відео"),
                ("6", "⏰ Планувальник"),
                ("7", "📈 Статистика"),
                ("8", "⚙️  Налаштування"),
                ("0", "🚪 Вихід"),
            ])

            if choice == "1":
                self.show_system_status()
            elif choice == "2":
                self.pipeline_menu()
            elif choice == "3":
                self.accounts_menu()
            elif choice == "4":
                self.proxies_menu()
            elif choice == "5":
                self.videos_menu()
            elif choice == "6":
                self.scheduler_menu()
            elif choice == "7":
                self.stats_menu()
            elif choice == "8":
                self.settings_menu()
            elif choice == "0":
                if Confirm.ask("[yellow]Вийти з програми?[/]"):
                    self.running = False
                    console.print("[green]До побачення! 👋[/]")

    async def _show_quick_stats(self):
        """Показує швидку статистику."""
        await self._ensure_db()

        from sqlalchemy import select
        from app.database import db
        from app.models import Video, Account, VideoStatus, AccountStatus

        async with db.session() as session:
            videos = await session.execute(select(Video))
            videos_list = list(videos.scalars().all())

            accounts = await session.execute(select(Account))
            accounts_list = list(accounts.scalars().all())

        ready = sum(1 for v in videos_list if v.status == VideoStatus.READY.value)
        uploaded = sum(1 for v in videos_list if v.status == VideoStatus.UPLOADED.value)
        active_accounts = sum(1 for a in accounts_list if a.status == AccountStatus.ACTIVE.value)

        stats_text = (
            f"📹 Відео: [cyan]{len(videos_list)}[/] | "
            f"✅ Готових: [green]{ready}[/] | "
            f"🚀 Завантажено: [blue]{uploaded}[/] | "
            f"👤 Акаунтів: [yellow]{active_accounts}[/]"
        )

        console.print(Panel(stats_text, box=box.MINIMAL))

    # ═══════════════════════════════════════════════════════════════
    # СТАТУС СИСТЕМИ
    # ═══════════════════════════════════════════════════════════════

    def show_system_status(self):
        """Показує детальний статус системи."""
        self.show_header("СТАТУС СИСТЕМИ")

        run_async(self._show_full_status())

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    async def _show_full_status(self):
        """Показує повний статус."""
        await self._ensure_db()

        from sqlalchemy import select
        from app.database import db
        from app.models import Video, Account, Proxy, Upload, VideoStatus, AccountStatus, ProxyStatus
        from app.scheduler import scheduler_manager

        async with db.session() as session:
            videos = list((await session.execute(select(Video))).scalars().all())
            accounts = list((await session.execute(select(Account))).scalars().all())
            proxies = list((await session.execute(select(Proxy))).scalars().all())
            uploads = list((await session.execute(
                select(Upload).where(Upload.status == "completed")
            )).scalars().all())

        # Таблиця відео
        video_table = Table(title="📹 Відео за статусами", box=box.ROUNDED)
        video_table.add_column("Статус", style="cyan")
        video_table.add_column("Кількість", justify="right", style="white")

        status_counts = {}
        for status in VideoStatus:
            count = sum(1 for v in videos if v.status == status.value)
            if count > 0:
                status_counts[status.value] = count

        for status, count in status_counts.items():
            icon = {
                "discovered": "🔍", "downloaded": "⬇️", "transformed": "🎬",
                "transcribed": "📝", "ready": "✅", "uploaded": "🚀", "failed": "❌"
            }.get(status, "•")
            video_table.add_row(f"{icon} {status}", str(count))

        console.print(video_table)

        # Акаунти
        console.print()
        acc_table = Table(title="👤 Акаунти", box=box.ROUNDED)
        acc_table.add_column("ID", style="cyan", width=4)
        acc_table.add_column("Назва", style="green")
        acc_table.add_column("Статус", style="yellow")
        acc_table.add_column("Сьогодні", justify="right")
        acc_table.add_column("Всього", justify="right")

        for acc in accounts[:10]:
            status_style = "green" if acc.status == AccountStatus.ACTIVE.value else "red"
            acc_table.add_row(
                str(acc.id),
                acc.name,
                f"[{status_style}]{acc.status}[/]",
                f"{acc.uploads_today}/{acc.daily_upload_limit}",
                str(acc.total_uploads)
            )

        console.print(acc_table)

        # Проксі
        console.print()
        active_proxies = sum(1 for p in proxies if p.status == ProxyStatus.ACTIVE.value)
        failed_proxies = sum(1 for p in proxies if p.status == ProxyStatus.FAILED.value)

        console.print(Panel(
            f"🌐 Проксі: всього [cyan]{len(proxies)}[/] | "
            f"активних [green]{active_proxies}[/] | "
            f"збійних [red]{failed_proxies}[/]",
            title="Проксі",
            box=box.ROUNDED
        ))

        # Планувальник
        scheduler_status = scheduler_manager.get_status()
        console.print()
        console.print(Panel(
            f"⏰ Планувальник: {'[green]Запущено[/]' if scheduler_status['is_running'] else '[red]Зупинено[/]'} | "
            f"Задач: {scheduler_status['jobs_count']}",
            title="Планувальник",
            box=box.ROUNDED
        ))

    # ═══════════════════════════════════════════════════════════════
    # ПАЙПЛАЙН
    # ═══════════════════════════════════════════════════════════════

    def pipeline_menu(self):
        """Меню пайплайна."""
        while True:
            self.show_header("ПАЙПЛАЙН")

            choice = self.show_menu("КЕРУВАННЯ ПАЙПЛАЙНОМ", [
                ("1", "🔄 Запустити повний цикл"),
                ("2", "🔍 Тільки пошук відео"),
                ("3", "⬇️  Тільки завантаження"),
                ("4", "🎬 Тільки трансформація"),
                ("5", "📝 Тільки транскрипція"),
                ("6", "🤖 Тільки генерація метаданих"),
                ("7", "🚀 Тільки завантаження на YouTube"),
                ("8", "🎯 Обробити конкретне відео"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self._run_full_pipeline()
            elif choice == "2":
                self._run_stage("fetch")
            elif choice == "3":
                self._run_stage("download")
            elif choice == "4":
                self._run_stage("transform")
            elif choice == "5":
                self._run_stage("transcribe")
            elif choice == "6":
                self._run_stage("generate_meta")
            elif choice == "7":
                self._run_stage("upload")
            elif choice == "8":
                self._process_single_video()

    def _run_full_pipeline(self):
        """Запускає повний пайплайн."""
        self.show_header("ПОВНИЙ ЦИКЛ ПАЙПЛАЙНА")

        limit = IntPrompt.ask("Ліміт обробки на кожен етап", default=5)

        if not Confirm.ask(f"Запустити повний цикл (ліміт: {limit})?"):
            return

        console.print("\n[yellow]Запуск пайплайна...[/]\n")

        async def _run():
            from app.pipeline import pipeline
            await self._ensure_db()

            with console.status("[bold green]Виконується пайплайн..."):
                stats = await pipeline.run_full(
                    fetch_limit=limit,
                    download_limit=limit,
                    transform_limit=limit,
                    transcribe_limit=limit,
                    metadata_limit=limit,
                    upload_limit=limit
                )

            return stats

        stats = run_async(_run())

        console.print("\n[bold green]✅ Пайплайн завершено![/]\n")

        for stage, data in stats.stages.items():
            console.print(f"  {stage}: {data}")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _run_stage(self, stage: str):
        """Запускає окремий етап."""
        stage_names = {
            "fetch": "Пошук відео",
            "download": "Завантаження",
            "transform": "Трансформація",
            "transcribe": "Транскрипція",
            "generate_meta": "Генерація метаданих",
            "upload": "Завантаження на YouTube"
        }

        self.show_header(stage_names.get(stage, stage).upper())

        limit = IntPrompt.ask("Ліміт обробки", default=10)

        console.print(f"\n[yellow]Запуск етапу: {stage}...[/]\n")

        async def _run():
            from app.pipeline import pipeline, PipelineStage
            await self._ensure_db()

            stage_map = {
                "fetch": PipelineStage.FETCH,
                "download": PipelineStage.DOWNLOAD,
                "transform": PipelineStage.TRANSFORM,
                "transcribe": PipelineStage.TRANSCRIBE,
                "generate_meta": PipelineStage.GENERATE_META,
                "upload": PipelineStage.UPLOAD,
            }

            with console.status(f"[bold green]Виконується {stage}..."):
                return await pipeline.run_stage(stage_map[stage], limit=limit)

        stats = run_async(_run())

        console.print("\n[bold green]✅ Етап завершено![/]\n")
        for key, value in stats.items():
            console.print(f"  {key}: {value}")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _process_single_video(self):
        """Обробляє одне відео."""
        self.show_header("ОБРОБКА ВІДЕО")

        video_id = IntPrompt.ask("ID відео")
        account_id = IntPrompt.ask("ID акаунта для завантаження (0 = пропустити)", default=0)

        console.print(f"\n[yellow]Обробка відео #{video_id}...[/]\n")

        async def _run():
            from app.pipeline import pipeline
            await self._ensure_db()

            with console.status("[bold green]Обробка..."):
                return await pipeline.process_single_video(
                    video_id,
                    account_id if account_id > 0 else None
                )

        result = run_async(_run())

        if result:
            console.print("[bold green]✅ Відео успішно оброблено![/]")
        else:
            console.print("[bold red]❌ Помилка обробки відео[/]")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    # ═══════════════════════════════════════════════════════════════
    # АКАУНТИ
    # ═══════════════════════════════════════════════════════════════

    def accounts_menu(self):
        """Меню акаунтів."""
        while True:
            self.show_header("АКАУНТИ")

            choice = self.show_menu("КЕРУВАННЯ АКАУНТАМИ", [
                ("1", "📋 Список акаунтів"),
                ("2", "➕ Додати акаунт"),
                ("3", "🔑 Авторизувати акаунт"),
                ("4", "✏️  Редагувати акаунт"),
                ("5", "🌐 Призначити проксі"),
                ("6", "🏷️  Встановити водяний знак"),
                ("7", "⏸️  Пауза/Активація"),
                ("8", "🗑️  Видалити акаунт"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self._list_accounts()
            elif choice == "2":
                self._add_account()
            elif choice == "3":
                self._authorize_account()
            elif choice == "4":
                self._edit_account()
            elif choice == "5":
                self._assign_proxy_to_account()
            elif choice == "6":
                self._set_watermark()
            elif choice == "7":
                self._toggle_account_status()
            elif choice == "8":
                self._delete_account()

    def _list_accounts(self):
        """Показує список акаунтів."""
        self.show_header("СПИСОК АКАУНТІВ")

        async def _list():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Account, Proxy

            async with db.session() as session:
                accounts = list((await session.execute(select(Account))).scalars().all())

                table = Table(title="👤 YouTube Акаунти", box=box.ROUNDED)
                table.add_column("ID", style="cyan", width=4)
                table.add_column("Назва", style="green")
                table.add_column("Канал", style="blue")
                table.add_column("Статус", style="yellow")
                table.add_column("Сьогодні", justify="right")
                table.add_column("Всього", justify="right")
                table.add_column("Проксі", justify="right")

                for acc in accounts:
                    proxy_info = "—"
                    if acc.proxy_id:
                        proxy = await session.get(Proxy, acc.proxy_id)
                        if proxy:
                            proxy_info = f"#{proxy.id}"

                    table.add_row(
                        str(acc.id),
                        acc.name,
                        (acc.channel_title or "N/A")[:20],
                        acc.status,
                        f"{acc.uploads_today}/{acc.daily_upload_limit}",
                        str(acc.total_uploads),
                        proxy_info
                    )

                console.print(table)

        run_async(_list())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _add_account(self):
        """Додає новий акаунт."""
        self.show_header("ДОДАТИ АКАУНТ")

        name = Prompt.ask("Назва акаунта")
        limit = IntPrompt.ask("Денний ліміт завантажень", default=10)

        async def _add():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Account, AccountStatus

            async with db.session() as session:
                existing = await session.execute(
                    select(Account).where(Account.name == name)
                )
                if existing.scalar_one_or_none():
                    console.print(f"[red]❌ Акаунт '{name}' вже існує[/]")
                    return None

                account = Account(
                    name=name,
                    daily_upload_limit=limit,
                    status=AccountStatus.AUTH_REQUIRED.value
                )
                session.add(account)
                await session.flush()

                return account.id

        acc_id = run_async(_add())

        if acc_id:
            console.print(f"[green]✅ Акаунт '{name}' створено (ID: {acc_id})[/]")
            console.print("[yellow]ℹ️  Для авторизації використайте опцію 'Авторизувати акаунт'[/]")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _authorize_account(self):
        """Авторизує акаунт."""
        self.show_header("АВТОРИЗАЦІЯ АКАУНТА")

        self._list_accounts_short()

        account_id = IntPrompt.ask("ID акаунта")
        creds_path = Prompt.ask("Шлях до client_secrets.json")

        if not os.path.exists(creds_path):
            console.print(f"[red]❌ Файл не знайдено: {creds_path}[/]")
            Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")
            return

        console.print("\n[yellow]Буде відкрито браузер для авторизації...[/]\n")

        async def _auth():
            await self._ensure_db()
            from app.services import youtube_uploader

            return await youtube_uploader.authorize_account(account_id, creds_path)

        try:
            result = run_async(_auth())
            if result:
                console.print("[green]✅ Авторизація успішна![/]")
            else:
                console.print("[red]❌ Помилка авторизації[/]")
        except Exception as e:
            console.print(f"[red]❌ Помилка: {e}[/]")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _edit_account(self):
        """Редагує акаунт."""
        self.show_header("РЕДАГУВАННЯ АКАУНТА")

        self._list_accounts_short()

        account_id = IntPrompt.ask("ID акаунта")
        new_limit = IntPrompt.ask("Новий денний ліміт", default=10)

        async def _edit():
            await self._ensure_db()
            from app.database import db
            from app.models import Account

            async with db.session() as session:
                account = await session.get(Account, account_id)
                if not account:
                    console.print(f"[red]❌ Акаунт #{account_id} не знайдено[/]")
                    return

                account.daily_upload_limit = new_limit
                console.print(f"[green]✅ Ліміт акаунта '{account.name}' змінено на {new_limit}[/]")

        run_async(_edit())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _assign_proxy_to_account(self):
        """Призначає проксі акаунту."""
        self.show_header("ПРИЗНАЧЕННЯ ПРОКСІ")

        self._list_accounts_short()
        account_id = IntPrompt.ask("ID акаунта")

        self._list_proxies_short()
        proxy_id = IntPrompt.ask("ID проксі (0 = від'єднати)")

        async def _assign():
            await self._ensure_db()
            from app.services import proxy_manager

            try:
                if proxy_id > 0:
                    await proxy_manager.assign_proxy_to_account(account_id, proxy_id)
                    console.print(f"[green]✅ Проксі #{proxy_id} призначено акаунту #{account_id}[/]")
                else:
                    await proxy_manager.unassign_proxy_from_account(account_id)
                    console.print(f"[green]✅ Проксі від'єднано від акаунта #{account_id}[/]")
            except ValueError as e:
                console.print(f"[red]❌ {e}[/]")

        run_async(_assign())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _set_watermark(self):
        """Встановлює водяний знак."""
        self.show_header("ВОДЯНИЙ ЗНАК")

        self._list_accounts_short()
        account_id = IntPrompt.ask("ID акаунта")
        watermark_path = Prompt.ask("Шлях до зображення водяного знака")

        if not os.path.exists(watermark_path):
            console.print(f"[red]❌ Файл не знайдено: {watermark_path}[/]")
            Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")
            return

        position = Prompt.ask(
            "Позиція (top_left, top_right, bottom_left, bottom_right)",
            default="bottom_right"
        )

        async def _set():
            await self._ensure_db()
            from app.database import db
            from app.models import Account

            async with db.session() as session:
                account = await session.get(Account, account_id)
                if not account:
                    console.print(f"[red]❌ Акаунт #{account_id} не знайдено[/]")
                    return

                account.watermark_path = os.path.abspath(watermark_path)
                account.watermark_position = position
                console.print(f"[green]✅ Водяний знак встановлено для '{account.name}'[/]")

        run_async(_set())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _toggle_account_status(self):
        """Перемикає статус акаунта."""
        self.show_header("ПАУЗА/АКТИВАЦІЯ")

        self._list_accounts_short()
        account_id = IntPrompt.ask("ID акаунта")

        async def _toggle():
            await self._ensure_db()
            from app.database import db
            from app.models import Account, AccountStatus

            async with db.session() as session:
                account = await session.get(Account, account_id)
                if not account:
                    console.print(f"[red]❌ Акаунт #{account_id} не знайдено[/]")
                    return

                if account.status == AccountStatus.ACTIVE.value:
                    account.status = AccountStatus.PAUSED.value
                    console.print(f"[yellow]⏸️ Акаунт '{account.name}' призупинено[/]")
                else:
                    account.status = AccountStatus.ACTIVE.value
                    console.print(f"[green]▶️ Акаунт '{account.name}' активовано[/]")

        run_async(_toggle())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _delete_account(self):
        """Видаляє акаунт."""
        self.show_header("ВИДАЛЕННЯ АКАУНТА")

        self._list_accounts_short()
        account_id = IntPrompt.ask("ID акаунта для видалення")

        if not Confirm.ask(f"[red]Видалити акаунт #{account_id}?[/]"):
            return

        async def _delete():
            await self._ensure_db()
            from app.database import db
            from app.models import Account

            async with db.session() as session:
                account = await session.get(Account, account_id)
                if not account:
                    console.print(f"[red]❌ Акаунт #{account_id} не знайдено[/]")
                    return

                name = account.name
                await session.delete(account)
                console.print(f"[green]✅ Акаунт '{name}' видалено[/]")

        run_async(_delete())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _list_accounts_short(self):
        """Показує короткий список акаунтів."""
        async def _list():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Account

            async with db.session() as session:
                accounts = list((await session.execute(select(Account))).scalars().all())

                console.print("\n[bold]Доступні акаунти:[/]")
                for acc in accounts:
                    console.print(f"  [{acc.id}] {acc.name} ({acc.status})")
                console.print()

        run_async(_list())

    # ═══════════════════════════════════════════════════════════════
    # ПРОКСІ
    # ═══════════════════════════════════════════════════════════════

    def proxies_menu(self):
        """Меню проксі."""
        while True:
            self.show_header("ПРОКСІ")

            choice = self.show_menu("КЕРУВАННЯ ПРОКСІ", [
                ("1", "📋 Список проксі"),
                ("2", "➕ Додати проксі"),
                ("3", "📄 Додати зі списку"),
                ("4", "🔍 Перевірити всі"),
                ("5", "📊 Статистика"),
                ("6", "🔄 Змінити статус"),
                ("7", "🗑️  Видалити проксі"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self._list_proxies()
            elif choice == "2":
                self._add_proxy()
            elif choice == "3":
                self._add_proxies_from_file()
            elif choice == "4":
                self._check_all_proxies()
            elif choice == "5":
                self._proxy_stats()
            elif choice == "6":
                self._toggle_proxy_status()
            elif choice == "7":
                self._delete_proxy()

    def _list_proxies(self):
        """Показує список проксі."""
        self.show_header("СПИСОК ПРОКСІ")

        async def _list():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Proxy

            async with db.session() as session:
                proxies = list((await session.execute(select(Proxy))).scalars().all())

                if not proxies:
                    console.print("[yellow]Немає проксі[/]")
                    return

                table = Table(title="🌐 Проксі", box=box.ROUNDED)
                table.add_column("ID", style="cyan", width=4)
                table.add_column("Тип", style="blue")
                table.add_column("Хост:Порт", style="white")
                table.add_column("Статус", style="yellow")
                table.add_column("Час (мс)", justify="right")
                table.add_column("Збої", justify="right")

                for p in proxies:
                    status_color = "green" if p.status == "active" else "red"
                    table.add_row(
                        str(p.id),
                        p.proxy_type,
                        f"{p.host}:{p.port}",
                        f"[{status_color}]{p.status}[/]",
                        str(p.response_time_ms or "—"),
                        str(p.failure_count)
                    )

                console.print(table)

        run_async(_list())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _list_proxies_short(self):
        """Короткий список проксі."""
        async def _list():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Proxy

            async with db.session() as session:
                proxies = list((await session.execute(select(Proxy))).scalars().all())

                console.print("\n[bold]Доступні проксі:[/]")
                for p in proxies:
                    console.print(f"  [{p.id}] {p.proxy_type}://{p.host}:{p.port} ({p.status})")
                console.print()

        run_async(_list())

    def _add_proxy(self):
        """Додає проксі."""
        self.show_header("ДОДАТИ ПРОКСІ")

        console.print("[dim]Формати: http://host:port, http://user:pass@host:port, socks5://...[/]\n")

        proxy_url = Prompt.ask("URL проксі")
        is_residential = Confirm.ask("Резидентський?", default=False)

        async def _add():
            await self._ensure_db()
            from app.services import proxy_manager

            try:
                proxy = await proxy_manager.add_proxy(
                    proxy_url=proxy_url,
                    is_residential=is_residential
                )
                status_icon = "✅" if proxy.status == "active" else "⚠️"
                console.print(f"[green]{status_icon} Проксі додано (ID: {proxy.id}, статус: {proxy.status})[/]")
            except Exception as e:
                console.print(f"[red]❌ Помилка: {e}[/]")

        run_async(_add())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _add_proxies_from_file(self):
        """Додає проксі зі списку."""
        self.show_header("ДОДАТИ ЗІ СПИСКУ")

        file_path = Prompt.ask("Шлях до файлу зі списком проксі")

        if not os.path.exists(file_path):
            console.print(f"[red]❌ Файл не знайдено: {file_path}[/]")
            Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")
            return

        with open(file_path, "r") as f:
            urls = [line.strip() for line in f if line.strip() and not line.startswith("#")]

        console.print(f"[blue]Знайдено {len(urls)} проксі у файлі[/]\n")

        async def _add_all():
            await self._ensure_db()
            from app.services import proxy_manager

            added = 0
            failed = 0

            for url in urls:
                try:
                    await proxy_manager.add_proxy(proxy_url=url)
                    added += 1
                    console.print(f"  [green]✅ {url}[/]")
                except Exception as e:
                    failed += 1
                    console.print(f"  [red]❌ {url}: {e}[/]")

            console.print(f"\n[bold]Результат: додано {added}, помилок {failed}[/]")

        run_async(_add_all())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _check_all_proxies(self):
        """Перевіряє всі проксі."""
        self.show_header("ПЕРЕВІРКА ПРОКСІ")

        console.print("[yellow]Перевірка всіх проксі...[/]\n")

        async def _check():
            await self._ensure_db()
            from app.services import proxy_manager

            with console.status("[bold green]Перевірка..."):
                results = await proxy_manager.check_all_proxies()

            active = sum(1 for r in results.values() if r)
            failed = len(results) - active

            console.print(f"\n[bold]Результат: {active} активних, {failed} не працюють[/]")

        run_async(_check())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _proxy_stats(self):
        """Показує статистику проксі."""
        self.show_header("СТАТИСТИКА ПРОКСІ")

        async def _stats():
            await self._ensure_db()
            from app.services import proxy_manager

            stats = await proxy_manager.get_proxy_statistics()

            console.print(f"  Всього: [cyan]{stats['total']}[/]")
            console.print(f"  Активних: [green]{stats['active']}[/]")
            console.print(f"  Збійних: [red]{stats['failed']}[/]")
            console.print(f"  Тестуються: [blue]{stats['testing']}[/]")
            console.print(f"  Резидентських: {stats['residential']}")
            console.print(f"  Мобільних: {stats['mobile']}")
            console.print(f"  Середній час відп.: {stats['avg_response_time_ms']:.0f} мс")

        run_async(_stats())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _toggle_proxy_status(self):
        """Перемикає статус проксі."""
        self.show_header("ЗМІНИТИ СТАТУС ПРОКСІ")

        self._list_proxies_short()
        proxy_id = IntPrompt.ask("ID проксі")

        async def _toggle():
            await self._ensure_db()
            from app.database import db
            from app.models import Proxy, ProxyStatus

            async with db.session() as session:
                proxy = await session.get(Proxy, proxy_id)
                if not proxy:
                    console.print(f"[red]❌ Проксі #{proxy_id} не знайдено[/]")
                    return

                if proxy.status == ProxyStatus.ACTIVE.value:
                    proxy.status = ProxyStatus.INACTIVE.value
                    console.print(f"[yellow]⏸️ Проксі #{proxy_id} деактивовано[/]")
                else:
                    proxy.status = ProxyStatus.ACTIVE.value
                    proxy.failure_count = 0
                    console.print(f"[green]▶️ Проксі #{proxy_id} активовано[/]")

        run_async(_toggle())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _delete_proxy(self):
        """Видаляє проксі."""
        self.show_header("ВИДАЛЕННЯ ПРОКСІ")

        self._list_proxies_short()
        proxy_id = IntPrompt.ask("ID проксі для видалення")

        if not Confirm.ask(f"[red]Видалити проксі #{proxy_id}?[/]"):
            return

        async def _delete():
            await self._ensure_db()
            from app.services import proxy_manager

            result = await proxy_manager.remove_proxy(proxy_id)
            if result:
                console.print(f"[green]✅ Проксі #{proxy_id} видалено[/]")
            else:
                console.print(f"[red]❌ Проксі #{proxy_id} не знайдено[/]")

        run_async(_delete())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    # ═══════════════════════════════════════════════════════════════
    # ВІДЕО
    # ═══════════════════════════════════════════════════════════════

    def videos_menu(self):
        """Меню відео."""
        while True:
            self.show_header("ВІДЕО")

            choice = self.show_menu("КЕРУВАННЯ ВІДЕО", [
                ("1", "📋 Список відео"),
                ("2", "🔍 Фільтр за статусом"),
                ("3", "ℹ️  Деталі відео"),
                ("4", "🔄 Змінити статус"),
                ("5", "🗑️  Видалити відео"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self._list_videos()
            elif choice == "2":
                self._filter_videos()
            elif choice == "3":
                self._video_details()
            elif choice == "4":
                self._change_video_status()
            elif choice == "5":
                self._delete_video()

    def _list_videos(self, status_filter: str = None, limit: int = 20):
        """Показує список відео."""
        self.show_header("СПИСОК ВІДЕО")

        async def _list():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Video

            async with db.session() as session:
                query = select(Video).order_by(Video.discovered_at.desc()).limit(limit)
                if status_filter:
                    query = query.where(Video.status == status_filter)

                videos = list((await session.execute(query)).scalars().all())

                if not videos:
                    console.print("[yellow]Немає відео[/]")
                    return

                table = Table(title=f"📹 Відео ({len(videos)})", box=box.ROUNDED)
                table.add_column("ID", style="cyan", width=4)
                table.add_column("TikTok ID", style="blue", width=14)
                table.add_column("Автор", style="green", width=12)
                table.add_column("Перегляди", justify="right", width=10)
                table.add_column("Статус", style="yellow", width=12)
                table.add_column("Заголовок", max_width=25)

                for v in videos:
                    table.add_row(
                        str(v.id),
                        v.tiktok_id[:12] + "..." if len(v.tiktok_id) > 12 else v.tiktok_id,
                        (v.tiktok_author or "—")[:12],
                        f"{v.views_count:,}" if v.views_count else "—",
                        v.status,
                        (v.generated_title or v.original_title or "—")[:25]
                    )

                console.print(table)

        run_async(_list())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _filter_videos(self):
        """Фільтрує відео за статусом."""
        self.show_header("ФІЛЬТР ВІДЕО")

        console.print("Доступні статуси: discovered, downloaded, transformed, transcribed, ready, uploaded, failed\n")
        status = Prompt.ask("Статус")
        limit = IntPrompt.ask("Ліміт", default=20)

        self._list_videos(status_filter=status, limit=limit)

    def _video_details(self):
        """Показує деталі відео."""
        self.show_header("ДЕТАЛІ ВІДЕО")

        video_id = IntPrompt.ask("ID відео")

        async def _details():
            await self._ensure_db()
            from app.database import db
            from app.models import Video

            async with db.session() as session:
                video = await session.get(Video, video_id)
                if not video:
                    console.print(f"[red]❌ Відео #{video_id} не знайдено[/]")
                    return

                console.print(f"\n[bold]📹 Відео #{video.id}[/]")
                console.print(f"  TikTok ID: {video.tiktok_id}")
                console.print(f"  URL: {video.tiktok_url}")
                console.print(f"  Автор: {video.tiktok_author or 'N/A'}")
                console.print(f"  Перегляди: {video.views_count:,}" if video.views_count else "  Перегляди: N/A")
                console.print(f"  Тривалість: {video.duration_seconds:.1f}s" if video.duration_seconds else "  Тривалість: N/A")
                console.print(f"\n  [bold]Статус:[/] {video.status}")
                console.print(f"  Помилка: {video.error_message or 'Немає'}")
                console.print(f"\n  [bold]Згенеровані метадані (EN):[/]")
                console.print(f"  Заголовок: {video.generated_title or 'N/A'}")
                console.print(f"  Опис: {(video.generated_description or 'N/A')[:100]}")
                console.print(f"  Теги: {video.generated_tags or 'N/A'}")
                console.print(f"\n  Шляхи:")
                console.print(f"  Оригінал: {video.original_path or 'N/A'}")
                console.print(f"  Трансформований: {video.transformed_path or 'N/A'}")
                console.print(f"  Транскрипт: {video.transcript_path or 'N/A'}")

        run_async(_details())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _change_video_status(self):
        """Змінює статус відео."""
        self.show_header("ЗМІНИТИ СТАТУС")

        video_id = IntPrompt.ask("ID відео")
        console.print("Статуси: discovered, downloaded, transformed, transcribed, ready, uploaded, failed\n")
        new_status = Prompt.ask("Новий статус")

        async def _change():
            await self._ensure_db()
            from app.database import db
            from app.models import Video

            async with db.session() as session:
                video = await session.get(Video, video_id)
                if not video:
                    console.print(f"[red]❌ Відео #{video_id} не знайдено[/]")
                    return

                old_status = video.status
                video.status = new_status
                console.print(f"[green]✅ Статус відео #{video_id}: {old_status} → {new_status}[/]")

        run_async(_change())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _delete_video(self):
        """Видаляє відео."""
        self.show_header("ВИДАЛЕННЯ ВІДЕО")

        video_id = IntPrompt.ask("ID відео для видалення")

        if not Confirm.ask(f"[red]Видалити відео #{video_id}?[/]"):
            return

        async def _delete():
            await self._ensure_db()
            from app.database import db
            from app.models import Video

            async with db.session() as session:
                video = await session.get(Video, video_id)
                if not video:
                    console.print(f"[red]❌ Відео #{video_id} не знайдено[/]")
                    return

                await session.delete(video)
                console.print(f"[green]✅ Відео #{video_id} видалено[/]")

        run_async(_delete())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    # ═══════════════════════════════════════════════════════════════
    # ПЛАНУВАЛЬНИК
    # ═══════════════════════════════════════════════════════════════

    def scheduler_menu(self):
        """Меню планувальника."""
        while True:
            self.show_header("ПЛАНУВАЛЬНИК")

            choice = self.show_menu("КЕРУВАННЯ ПЛАНУВАЛЬНИКОМ", [
                ("1", "📊 Статус"),
                ("2", "▶️  Запустити"),
                ("3", "⏸️  Призупинити"),
                ("4", "⏹️  Зупинити"),
                ("5", "📋 Список задач"),
                ("6", "⚡ Виконати задачу"),
                ("7", "📜 Історія"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self._scheduler_status()
            elif choice == "2":
                self._start_scheduler()
            elif choice == "3":
                self._pause_scheduler()
            elif choice == "4":
                self._stop_scheduler()
            elif choice == "5":
                self._list_jobs()
            elif choice == "6":
                self._run_job()
            elif choice == "7":
                self._job_history()

    def _scheduler_status(self):
        """Показує статус планувальника."""
        self.show_header("СТАТУС ПЛАНУВАЛЬНИКА")

        from app.scheduler import scheduler_manager

        status = scheduler_manager.get_status()

        console.print(f"  Запущено: {'[green]Так[/]' if status['is_running'] else '[red]Ні[/]'}")
        console.print(f"  Кількість задач: {status['jobs_count']}")

        if status['jobs']:
            console.print("\n[bold]Заплановані задачі:[/]")
            for job in status['jobs']:
                console.print(f"  • {job['name']} - наступний запуск: {job['next_run'] or 'N/A'}")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _start_scheduler(self):
        """Запускає планувальник."""
        self.show_header("ЗАПУСК ПЛАНУВАЛЬНИКА")

        async def _start():
            await self._ensure_db()
            from app.scheduler import scheduler_manager
            await scheduler_manager.start()
            console.print("[green]✅ Планувальник запущено[/]")

        run_async(_start())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _pause_scheduler(self):
        """Призупиняє планувальник."""
        from app.scheduler import scheduler_manager
        scheduler_manager.pause()
        console.print("[yellow]⏸️ Планувальник призупинено[/]")
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _stop_scheduler(self):
        """Зупиняє планувальник."""
        async def _stop():
            from app.scheduler import scheduler_manager
            await scheduler_manager.stop()
            console.print("[red]⏹️ Планувальник зупинено[/]")

        run_async(_stop())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _list_jobs(self):
        """Показує список задач."""
        self.show_header("ЗАДАЧІ ПЛАНУВАЛЬНИКА")

        from app.scheduler import scheduler_manager

        jobs = scheduler_manager.get_jobs()

        if not jobs:
            console.print("[yellow]Немає запланованих задач[/]")
        else:
            table = Table(title="⏰ Задачі", box=box.ROUNDED)
            table.add_column("ID", style="cyan")
            table.add_column("Назва", style="green")
            table.add_column("Наступний запуск", style="yellow")

            for job in jobs:
                table.add_row(
                    job['id'],
                    job['name'],
                    job['next_run'] or "N/A"
                )

            console.print(table)

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _run_job(self):
        """Виконує задачу негайно."""
        self.show_header("ВИКОНАТИ ЗАДАЧУ")

        from app.scheduler import scheduler_manager

        jobs = scheduler_manager.get_jobs()

        console.print("[bold]Доступні задачі:[/]")
        for job in jobs:
            console.print(f"  {job['id']} - {job['name']}")

        job_id = Prompt.ask("\nID задачі")

        async def _run():
            result = await scheduler_manager.run_job_now(job_id)
            if result:
                console.print(f"[green]✅ Задачу '{job_id}' запущено[/]")
            else:
                console.print(f"[red]❌ Задачу '{job_id}' не знайдено[/]")

        run_async(_run())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _job_history(self):
        """Показує історію виконання."""
        self.show_header("ІСТОРІЯ ЗАДАЧ")

        from app.scheduler import scheduler_manager

        history = scheduler_manager.get_history(20)

        if not history:
            console.print("[yellow]Історія порожня[/]")
        else:
            table = Table(title="📜 Історія", box=box.ROUNDED)
            table.add_column("Задача", style="cyan")
            table.add_column("Результат", style="yellow")
            table.add_column("Час", style="white")

            for record in reversed(history):
                icon = "✅" if record['success'] else "❌"
                table.add_row(
                    record['job_id'],
                    icon,
                    record['timestamp'][:19]
                )

            console.print(table)

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    # ═══════════════════════════════════════════════════════════════
    # СТАТИСТИКА
    # ═══════════════════════════════════════════════════════════════

    def stats_menu(self):
        """Меню статистики."""
        while True:
            self.show_header("СТАТИСТИКА")

            choice = self.show_menu("СТАТИСТИКА СИСТЕМИ", [
                ("1", "📊 Загальна"),
                ("2", "📹 Відео"),
                ("3", "👤 Акаунти"),
                ("4", "🚀 Завантаження"),
                ("5", "❌ Помилки"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self.show_system_status()
            elif choice == "2":
                self._list_videos()
            elif choice == "3":
                self._account_stats()
            elif choice == "4":
                self._upload_stats()
            elif choice == "5":
                self._error_stats()

    def _account_stats(self):
        """Статистика акаунтів."""
        self.show_header("СТАТИСТИКА АКАУНТІВ")

        async def _stats():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Account

            async with db.session() as session:
                accounts = list((await session.execute(select(Account))).scalars().all())

                table = Table(title="👤 Статистика акаунтів", box=box.ROUNDED)
                table.add_column("Назва", style="green")
                table.add_column("Статус", style="yellow")
                table.add_column("Сьогодні", justify="right")
                table.add_column("Всього", justify="right")
                table.add_column("Успішних", justify="right", style="green")
                table.add_column("Невдалих", justify="right", style="red")

                for a in accounts:
                    table.add_row(
                        a.name,
                        a.status,
                        f"{a.uploads_today}/{a.daily_upload_limit}",
                        str(a.total_uploads),
                        str(a.successful_uploads),
                        str(a.failed_uploads)
                    )

                console.print(table)

        run_async(_stats())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _upload_stats(self):
        """Статистика завантажень."""
        self.show_header("ІСТОРІЯ ЗАВАНТАЖЕНЬ")

        async def _stats():
            await self._ensure_db()
            from sqlalchemy import select
            from sqlalchemy.orm import selectinload
            from app.database import db
            from app.models import Upload

            async with db.session() as session:
                uploads = list((await session.execute(
                    select(Upload)
                    .options(selectinload(Upload.account))
                    .order_by(Upload.started_at.desc())
                    .limit(20)
                )).scalars().all())

                if not uploads:
                    console.print("[yellow]Немає завантажень[/]")
                    return

                table = Table(title="🚀 Завантаження", box=box.ROUNDED)
                table.add_column("ID", style="cyan", width=4)
                table.add_column("Акаунт", style="green")
                table.add_column("YouTube ID", style="blue")
                table.add_column("Статус", style="yellow")
                table.add_column("Час")

                for u in uploads:
                    status_color = "green" if u.status == "completed" else "red"
                    table.add_row(
                        str(u.id),
                        u.account.name if u.account else "—",
                        u.youtube_video_id or "—",
                        f"[{status_color}]{u.status}[/]",
                        u.started_at.strftime("%d.%m %H:%M") if u.started_at else "—"
                    )

                console.print(table)

        run_async(_stats())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _error_stats(self):
        """Статистика помилок."""
        self.show_header("ПОМИЛКИ")

        async def _stats():
            await self._ensure_db()
            from sqlalchemy import select
            from app.database import db
            from app.models import Error

            async with db.session() as session:
                errors = list((await session.execute(
                    select(Error).order_by(Error.occurred_at.desc()).limit(20)
                )).scalars().all())

                if not errors:
                    console.print("[green]Немає помилок! 🎉[/]")
                    return

                table = Table(title="❌ Помилки", box=box.ROUNDED)
                table.add_column("ID", style="cyan", width=4)
                table.add_column("Компонент", style="blue")
                table.add_column("Тип", style="red")
                table.add_column("Повідомлення", max_width=35)
                table.add_column("Час")

                for e in errors:
                    table.add_row(
                        str(e.id),
                        e.component or "—",
                        (e.error_type or "—")[:15],
                        (e.error_message or "—")[:35],
                        e.occurred_at.strftime("%d.%m %H:%M") if e.occurred_at else "—"
                    )

                console.print(table)

        run_async(_stats())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    # ═══════════════════════════════════════════════════════════════
    # НАЛАШТУВАННЯ
    # ═══════════════════════════════════════════════════════════════

    def settings_menu(self):
        """Меню налаштувань."""
        while True:
            self.show_header("НАЛАШТУВАННЯ")

            choice = self.show_menu("НАЛАШТУВАННЯ СИСТЕМИ", [
                ("1", "📄 Показати поточні"),
                ("2", "🔍 Перевірити з'єднання"),
                ("3", "🤖 Перевірити Ollama"),
                ("4", "🎬 Перевірити FFmpeg"),
                ("0", "⬅️  Назад"),
            ])

            if choice == "0":
                break
            elif choice == "1":
                self._show_settings()
            elif choice == "2":
                self._check_connections()
            elif choice == "3":
                self._check_ollama()
            elif choice == "4":
                self._check_ffmpeg()

    def _show_settings(self):
        """Показує поточні налаштування."""
        self.show_header("ПОТОЧНІ НАЛАШТУВАННЯ")

        from app.config import settings

        console.print(f"  [bold]База даних:[/] {settings.database_url[:50]}...")
        console.print(f"  [bold]Ollama:[/] {settings.ollama_host} (модель: {settings.ollama_model})")
        console.print(f"  [bold]Whisper:[/] модель {settings.whisper_model}, пристрій {settings.whisper_device}")
        console.print(f"\n  [bold]TikTok:[/]")
        console.print(f"    Хештеги: {settings.tiktok_hashtags}")
        console.print(f"    Мін. переглядів: {settings.tiktok_min_views:,}")
        console.print(f"    Макс. тривалість: {settings.tiktok_max_duration}s")
        console.print(f"\n  [bold]YouTube:[/]")
        console.print(f"    Регіон: {settings.youtube_region}")
        console.print(f"    Мова: {settings.youtube_language}")
        console.print(f"    Приватність: {settings.youtube_privacy_status}")
        console.print(f"\n  [bold]Планувальник:[/]")
        console.print(f"    Пошук кожні: {settings.fetch_interval_minutes} хв")
        console.print(f"    Завантаження кожні: {settings.upload_interval_minutes} хв")
        console.print(f"\n  [bold]Проксі:[/]")
        console.print(f"    Стратегія: {settings.proxy_rotation_strategy.value}")
        console.print(f"    Макс. збоїв: {settings.proxy_max_failures}")

        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _check_connections(self):
        """Перевіряє з'єднання."""
        self.show_header("ПЕРЕВІРКА З'ЄДНАНЬ")

        async def _check():
            await self._ensure_db()
            from app.database import db
            from app.utils import check_internet_connection

            # БД
            db_ok = await db.health_check()
            console.print(f"  База даних: {'[green]✅ OK[/]' if db_ok else '[red]❌ Помилка[/]'}")

            # Інтернет
            inet_ok = await check_internet_connection()
            console.print(f"  Інтернет: {'[green]✅ OK[/]' if inet_ok else '[red]❌ Помилка[/]'}")

        run_async(_check())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _check_ollama(self):
        """Перевіряє Ollama."""
        self.show_header("ПЕРЕВІРКА OLLAMA")

        async def _check():
            from app.services import ollama_service

            ok = await ollama_service.health_check()
            console.print(f"  Ollama: {'[green]✅ Доступний[/]' if ok else '[red]❌ Недоступний[/]'}")

            if ok:
                models = await ollama_service.list_models()
                console.print(f"  Моделі: {', '.join(models) if models else 'немає'}")

        run_async(_check())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")

    def _check_ffmpeg(self):
        """Перевіряє FFmpeg."""
        self.show_header("ПЕРЕВІРКА FFMPEG")

        async def _check():
            from app.utils import check_ffmpeg_available, check_ffprobe_available

            ffmpeg_ok = await check_ffmpeg_available()
            ffprobe_ok = await check_ffprobe_available()

            console.print(f"  FFmpeg: {'[green]✅ OK[/]' if ffmpeg_ok else '[red]❌ Не знайдено[/]'}")
            console.print(f"  FFprobe: {'[green]✅ OK[/]' if ffprobe_ok else '[red]❌ Не знайдено[/]'}")

        run_async(_check())
        Prompt.ask("\n[dim]Натисніть Enter для продовження[/]")


def run_dashboard():
    """Запускає інтерактивну панель."""
    dashboard = Dashboard()
    dashboard.main_menu()


if __name__ == "__main__":
    run_dashboard()
