"""
CLI команди для керування YouTube акаунтами.

Всі повідомлення УКРАЇНСЬКОЮ.
"""

import asyncio
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.prompt import Prompt, Confirm

from app.database import db, init_db
from app.models import Account, AccountStatus

app = typer.Typer(help="👤 Керування YouTube акаунтами")
console = Console()


def run_async(coro):
    """Допоміжна функція для запуску async коду."""
    return asyncio.get_event_loop().run_until_complete(coro)


@app.command("список")
def list_accounts():
    """
    📋 Показати всі акаунти.

    Виводить таблицю всіх зареєстрованих YouTube акаунтів.
    """
    from sqlalchemy import select

    async def _list():
        await init_db()

        async with db.session() as session:
            result = await session.execute(select(Account))
            accounts = list(result.scalars().all())

        if not accounts:
            console.print("Немає зареєстрованих акаунтів", style="yellow")
            return

        table = Table(title="👤 YouTube Акаунти")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Назва", style="green")
        table.add_column("Канал", style="blue")
        table.add_column("Статус", style="yellow")
        table.add_column("Завантажено сьогодні", justify="right")
        table.add_column("Ліміт", justify="right")
        table.add_column("Проксі ID", justify="right")

        for acc in accounts:
            status_style = {
                AccountStatus.ACTIVE.value: "green",
                AccountStatus.PAUSED.value: "yellow",
                AccountStatus.QUOTA_EXCEEDED.value: "red",
                AccountStatus.AUTH_REQUIRED.value: "red",
                AccountStatus.BANNED.value: "red bold",
            }.get(acc.status, "white")

            table.add_row(
                str(acc.id),
                acc.name,
                acc.channel_title or "N/A",
                f"[{status_style}]{acc.status}[/]",
                str(acc.uploads_today),
                str(acc.daily_upload_limit),
                str(acc.proxy_id) if acc.proxy_id else "—"
            )

        console.print(table)

    run_async(_list())


@app.command("додати")
def add_account(
    назва: str = typer.Argument(..., help="Унікальна назва акаунта"),
    ліміт: int = typer.Option(10, "--ліміт", "-л", help="Денний ліміт завантажень"),
    розклад: str = typer.Option("0 */2 * * *", "--розклад", "-р", help="Cron розклад завантажень")
):
    """
    ➕ Додати новий акаунт.

    Створює запис акаунта в базі даних.
    Для авторизації використайте команду 'авторизувати'.
    """
    async def _add():
        await init_db()

        async with db.session() as session:
            # Перевіряємо унікальність
            from sqlalchemy import select
            existing = await session.execute(
                select(Account).where(Account.name == назва)
            )
            if existing.scalar_one_or_none():
                console.print(f"❌ Акаунт '{назва}' вже існує", style="red")
                return

            account = Account(
                name=назва,
                daily_upload_limit=ліміт,
                upload_schedule=розклад,
                status=AccountStatus.AUTH_REQUIRED.value
            )

            session.add(account)
            await session.flush()

            console.print(f"✅ Акаунт '{назва}' створено (ID: {account.id})", style="green")
            console.print("ℹ️ Для авторизації виконайте:", style="blue")
            console.print(f"  shorts акаунти авторизувати {account.id} --credentials шлях/до/client_secrets.json")

    run_async(_add())


@app.command("авторизувати")
def authorize_account(
    account_id: int = typer.Argument(..., help="ID акаунта"),
    credentials: str = typer.Option(..., "--credentials", "-c", help="Шлях до client_secrets.json")
):
    """
    🔑 Авторизувати акаунт через OAuth2.

    Відкриває браузер для входу в YouTube акаунт.
    """
    from app.services import youtube_uploader

    console.print(f"🔑 Авторизація акаунта #{account_id}...", style="blue")
    console.print("Буде відкрито браузер для входу в YouTube", style="yellow")

    async def _auth():
        await init_db()

        try:
            result = await youtube_uploader.authorize_account(account_id, credentials)
            if result:
                console.print("✅ Авторизація успішна!", style="green")
            else:
                console.print("❌ Помилка авторизації", style="red")
        except Exception as e:
            console.print(f"❌ Помилка: {e}", style="red")

    run_async(_auth())


@app.command("видалити")
def delete_account(
    account_id: int = typer.Argument(..., help="ID акаунта для видалення"),
    підтвердити: bool = typer.Option(False, "--так", "-y", help="Підтвердити видалення")
):
    """
    🗑️ Видалити акаунт.

    Видаляє акаунт та всі пов'язані дані.
    """
    if not підтвердити:
        if not Confirm.ask(f"Видалити акаунт #{account_id}?"):
            console.print("Скасовано", style="yellow")
            return

    async def _delete():
        await init_db()

        async with db.session() as session:
            account = await session.get(Account, account_id)

            if not account:
                console.print(f"❌ Акаунт #{account_id} не знайдено", style="red")
                return

            name = account.name
            await session.delete(account)

            console.print(f"✅ Акаунт '{name}' видалено", style="green")

    run_async(_delete())


@app.command("статус")
def set_status(
    account_id: int = typer.Argument(..., help="ID акаунта"),
    статус: str = typer.Argument(..., help="Новий статус (active/paused)")
):
    """
    🔄 Змінити статус акаунта.

    Доступні статуси: active, paused
    """
    status_map = {
        "active": AccountStatus.ACTIVE.value,
        "paused": AccountStatus.PAUSED.value,
        "активний": AccountStatus.ACTIVE.value,
        "пауза": AccountStatus.PAUSED.value,
    }

    new_status = status_map.get(статус.lower())
    if not new_status:
        console.print(f"❌ Невідомий статус: {статус}", style="red")
        console.print("Доступні: active, paused")
        return

    async def _set():
        await init_db()

        async with db.session() as session:
            account = await session.get(Account, account_id)

            if not account:
                console.print(f"❌ Акаунт #{account_id} не знайдено", style="red")
                return

            old_status = account.status
            account.status = new_status

            console.print(f"✅ Статус '{account.name}': {old_status} → {new_status}", style="green")

    run_async(_set())


@app.command("ліміт")
def set_limit(
    account_id: int = typer.Argument(..., help="ID акаунта"),
    ліміт: int = typer.Argument(..., help="Новий денний ліміт")
):
    """
    📊 Встановити денний ліміт завантажень.
    """
    if ліміт < 1 or ліміт > 100:
        console.print("❌ Ліміт має бути від 1 до 100", style="red")
        return

    async def _set():
        await init_db()

        async with db.session() as session:
            account = await session.get(Account, account_id)

            if not account:
                console.print(f"❌ Акаунт #{account_id} не знайдено", style="red")
                return

            old_limit = account.daily_upload_limit
            account.daily_upload_limit = ліміт

            console.print(f"✅ Ліміт '{account.name}': {old_limit} → {ліміт}", style="green")

    run_async(_set())


@app.command("водяний-знак")
def set_watermark(
    account_id: int = typer.Argument(..., help="ID акаунта"),
    шлях: str = typer.Argument(..., help="Шлях до зображення водяного знака"),
    позиція: str = typer.Option(
        "bottom_right",
        "--позиція", "-п",
        help="Позиція (top_left, top_right, bottom_left, bottom_right)"
    ),
    прозорість: float = typer.Option(0.7, "--прозорість", "-о", help="Прозорість (0.0-1.0)")
):
    """
    🏷️ Встановити водяний знак для акаунта.
    """
    import os

    if not os.path.exists(шлях):
        console.print(f"❌ Файл не знайдено: {шлях}", style="red")
        return

    valid_positions = ["top_left", "top_right", "bottom_left", "bottom_right"]
    if позиція not in valid_positions:
        console.print(f"❌ Невірна позиція. Доступні: {', '.join(valid_positions)}", style="red")
        return

    if not 0 <= прозорість <= 1:
        console.print("❌ Прозорість має бути від 0.0 до 1.0", style="red")
        return

    async def _set():
        await init_db()

        async with db.session() as session:
            account = await session.get(Account, account_id)

            if not account:
                console.print(f"❌ Акаунт #{account_id} не знайдено", style="red")
                return

            account.watermark_path = os.path.abspath(шлях)
            account.watermark_position = позиція
            account.watermark_opacity = прозорість

            console.print(f"✅ Водяний знак встановлено для '{account.name}'", style="green")
            console.print(f"   Файл: {шлях}")
            console.print(f"   Позиція: {позиція}")
            console.print(f"   Прозорість: {прозорість}")

    run_async(_set())


@app.command("проксі")
def assign_proxy(
    account_id: int = typer.Argument(..., help="ID акаунта"),
    proxy_id: Optional[int] = typer.Argument(None, help="ID проксі (пропустіть для від'єднання)")
):
    """
    🌐 Призначити проксі акаунту.

    Без proxy_id - від'єднує поточний проксі.
    """
    from app.services import proxy_manager

    async def _assign():
        await init_db()

        try:
            if proxy_id:
                await proxy_manager.assign_proxy_to_account(account_id, proxy_id)
                console.print(f"✅ Проксі #{proxy_id} призначено акаунту #{account_id}", style="green")
            else:
                await proxy_manager.unassign_proxy_from_account(account_id)
                console.print(f"✅ Проксі від'єднано від акаунта #{account_id}", style="green")
        except ValueError as e:
            console.print(f"❌ {e}", style="red")

    run_async(_assign())


@app.command("інфо")
def account_info(
    account_id: int = typer.Argument(..., help="ID акаунта")
):
    """
    ℹ️ Детальна інформація про акаунт.
    """
    from app.models import Proxy

    async def _info():
        await init_db()

        async with db.session() as session:
            account = await session.get(Account, account_id)

            if not account:
                console.print(f"❌ Акаунт #{account_id} не знайдено", style="red")
                return

            proxy = None
            if account.proxy_id:
                proxy = await session.get(Proxy, account.proxy_id)

        console.print(f"\n[bold]👤 Акаунт: {account.name}[/]")
        console.print(f"   ID: {account.id}")
        console.print(f"   Канал: {account.channel_title or 'N/A'}")
        console.print(f"   Channel ID: {account.channel_id or 'N/A'}")
        console.print(f"   Email: {account.email or 'N/A'}")
        console.print(f"\n   [bold]Статус:[/] {account.status}")
        console.print(f"   Завантажено сьогодні: {account.uploads_today}/{account.daily_upload_limit}")
        console.print(f"   Всього завантажень: {account.total_uploads}")
        console.print(f"   Успішних: {account.successful_uploads}")
        console.print(f"   Невдалих: {account.failed_uploads}")
        console.print(f"\n   [bold]Розклад:[/] {account.upload_schedule}")
        console.print(f"   Часовий пояс: {account.timezone}")

        if account.watermark_path:
            console.print(f"\n   [bold]Водяний знак:[/]")
            console.print(f"   Файл: {account.watermark_path}")
            console.print(f"   Позиція: {account.watermark_position}")
            console.print(f"   Прозорість: {account.watermark_opacity}")

        if proxy:
            console.print(f"\n   [bold]Проксі:[/]")
            console.print(f"   ID: {proxy.id}")
            console.print(f"   URL: {proxy.url}")
            console.print(f"   Статус: {proxy.status}")

        console.print(f"\n   Створено: {account.created_at}")
        console.print(f"   Останнє завантаження: {account.last_upload_at or 'N/A'}")

    run_async(_info())
