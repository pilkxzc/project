"""
CLI команди для керування проксі серверами.

Всі повідомлення УКРАЇНСЬКОЮ.
"""

import asyncio
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.prompt import Confirm

from app.database import db, init_db
from app.models import Proxy, ProxyStatus

app = typer.Typer(help="🌐 Керування проксі серверами")
console = Console()


def run_async(coro):
    """Допоміжна функція для запуску async коду."""
    return asyncio.get_event_loop().run_until_complete(coro)


@app.command("список")
def list_proxies():
    """
    📋 Показати всі проксі.

    Виводить таблицю всіх зареєстрованих проксі серверів.
    """
    from sqlalchemy import select

    async def _list():
        await init_db()

        async with db.session() as session:
            result = await session.execute(select(Proxy))
            proxies = list(result.scalars().all())

        if not proxies:
            console.print("Немає зареєстрованих проксі", style="yellow")
            return

        table = Table(title="🌐 Проксі сервери")
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Назва", style="green")
        table.add_column("Тип", style="blue")
        table.add_column("Хост:Порт", style="white")
        table.add_column("Статус", style="yellow")
        table.add_column("Час відп. (мс)", justify="right")
        table.add_column("Збої", justify="right")
        table.add_column("Країна")

        for proxy in proxies:
            status_style = {
                ProxyStatus.ACTIVE.value: "green",
                ProxyStatus.INACTIVE.value: "yellow",
                ProxyStatus.FAILED.value: "red",
                ProxyStatus.TESTING.value: "blue",
            }.get(proxy.status, "white")

            table.add_row(
                str(proxy.id),
                proxy.name or "—",
                proxy.proxy_type,
                f"{proxy.host}:{proxy.port}",
                f"[{status_style}]{proxy.status}[/]",
                str(proxy.response_time_ms or "—"),
                str(proxy.failure_count),
                proxy.country_code
            )

        console.print(table)

    run_async(_list())


@app.command("додати")
def add_proxy(
    url: str = typer.Argument(..., help="URL проксі (http://user:pass@host:port)"),
    назва: Optional[str] = typer.Option(None, "--назва", "-н", help="Назва проксі"),
    резидентський: bool = typer.Option(False, "--резидентський", "-р", help="Позначити як резидентський"),
    мобільний: bool = typer.Option(False, "--мобільний", "-м", help="Позначити як мобільний"),
    країна: str = typer.Option("US", "--країна", "-к", help="Код країни")
):
    """
    ➕ Додати новий проксі.

    Підтримувані формати:
    - http://host:port
    - http://user:pass@host:port
    - socks5://host:port
    - socks5://user:pass@host:port
    """
    from app.services import proxy_manager

    console.print(f"Додавання проксі: {url}", style="blue")

    async def _add():
        await init_db()

        try:
            proxy = await proxy_manager.add_proxy(
                proxy_url=url,
                name=назва,
                is_residential=резидентський,
                is_mobile=мобільний,
                country_code=країна.upper()
            )

            status_icon = "✅" if proxy.status == ProxyStatus.ACTIVE.value else "⚠️"
            console.print(f"{status_icon} Проксі додано (ID: {proxy.id})", style="green")
            console.print(f"   Статус: {proxy.status}")

            if proxy.response_time_ms:
                console.print(f"   Час відповіді: {proxy.response_time_ms} мс")

        except ValueError as e:
            console.print(f"❌ {e}", style="red")
        except Exception as e:
            console.print(f"❌ Помилка: {e}", style="red")

    run_async(_add())


@app.command("додати-список")
def add_proxies_from_file(
    файл: str = typer.Argument(..., help="Шлях до файлу зі списком проксі"),
    резидентський: bool = typer.Option(False, "--резидентський", "-р"),
    країна: str = typer.Option("US", "--країна", "-к")
):
    """
    📄 Додати проксі зі списку.

    Файл повинен містити по одному URL на рядок.
    """
    import os
    from app.services import proxy_manager

    if not os.path.exists(файл):
        console.print(f"❌ Файл не знайдено: {файл}", style="red")
        return

    with open(файл, "r") as f:
        urls = [line.strip() for line in f if line.strip() and not line.startswith("#")]

    console.print(f"Знайдено {len(urls)} проксі у файлі", style="blue")

    async def _add_all():
        await init_db()

        added = 0
        failed = 0

        for url in urls:
            try:
                await proxy_manager.add_proxy(
                    proxy_url=url,
                    is_residential=резидентський,
                    country_code=країна.upper()
                )
                added += 1
                console.print(f"  ✅ {url}", style="green")
            except Exception as e:
                failed += 1
                console.print(f"  ❌ {url}: {e}", style="red")

        console.print(f"\nРезультат: додано {added}, помилок {failed}", style="bold")

    run_async(_add_all())


@app.command("видалити")
def remove_proxy(
    proxy_id: int = typer.Argument(..., help="ID проксі для видалення"),
    підтвердити: bool = typer.Option(False, "--так", "-y", help="Підтвердити видалення")
):
    """
    🗑️ Видалити проксі.
    """
    if not підтвердити:
        if not Confirm.ask(f"Видалити проксі #{proxy_id}?"):
            console.print("Скасовано", style="yellow")
            return

    from app.services import proxy_manager

    async def _remove():
        await init_db()

        result = await proxy_manager.remove_proxy(proxy_id)
        if result:
            console.print(f"✅ Проксі #{proxy_id} видалено", style="green")
        else:
            console.print(f"❌ Проксі #{proxy_id} не знайдено", style="red")

    run_async(_remove())


@app.command("перевірити")
def check_proxy(
    proxy_id: Optional[int] = typer.Argument(None, help="ID проксі (пропустіть для перевірки всіх)")
):
    """
    🔍 Перевірити працездатність проксі.
    """
    from app.services import proxy_manager

    async def _check():
        await init_db()

        if proxy_id:
            async with db.session() as session:
                proxy = await session.get(Proxy, proxy_id)

                if not proxy:
                    console.print(f"❌ Проксі #{proxy_id} не знайдено", style="red")
                    return

                console.print(f"Перевірка проксі #{proxy_id}...", style="blue")
                result = await proxy_manager._test_proxy(proxy)

                if result:
                    console.print(f"✅ Проксі працює", style="green")
                    console.print(f"   Час відповіді: {proxy.response_time_ms} мс")
                else:
                    console.print(f"❌ Проксі не працює", style="red")
        else:
            console.print("Перевірка всіх проксі...", style="blue")
            results = await proxy_manager.check_all_proxies()

            active = sum(1 for r in results.values() if r)
            failed = len(results) - active

            console.print(f"\nРезультат: {active} активних, {failed} не працюють", style="bold")

    run_async(_check())


@app.command("статус")
def set_proxy_status(
    proxy_id: int = typer.Argument(..., help="ID проксі"),
    статус: str = typer.Argument(..., help="Новий статус (active/inactive)")
):
    """
    🔄 Змінити статус проксі вручну.
    """
    status_map = {
        "active": ProxyStatus.ACTIVE.value,
        "inactive": ProxyStatus.INACTIVE.value,
        "активний": ProxyStatus.ACTIVE.value,
        "неактивний": ProxyStatus.INACTIVE.value,
    }

    new_status = status_map.get(статус.lower())
    if not new_status:
        console.print(f"❌ Невідомий статус: {статус}", style="red")
        return

    async def _set():
        await init_db()

        async with db.session() as session:
            proxy = await session.get(Proxy, proxy_id)

            if not proxy:
                console.print(f"❌ Проксі #{proxy_id} не знайдено", style="red")
                return

            old_status = proxy.status
            proxy.status = new_status

            if new_status == ProxyStatus.ACTIVE.value:
                proxy.failure_count = 0

            console.print(f"✅ Статус проксі: {old_status} → {new_status}", style="green")

    run_async(_set())


@app.command("статистика")
def proxy_stats():
    """
    📊 Статистика використання проксі.
    """
    from app.services import proxy_manager

    async def _stats():
        await init_db()

        stats = await proxy_manager.get_proxy_statistics()

        console.print("\n[bold]📊 Статистика проксі[/]")
        console.print(f"   Всього: {stats['total']}")
        console.print(f"   Активних: [green]{stats['active']}[/]")
        console.print(f"   Невдалих: [red]{stats['failed']}[/]")
        console.print(f"   Тестуються: [blue]{stats['testing']}[/]")
        console.print(f"   Резидентських: {stats['residential']}")
        console.print(f"   Мобільних: {stats['mobile']}")
        console.print(f"   Середній час відп.: {stats['avg_response_time_ms']:.0f} мс")

    run_async(_stats())


@app.command("ротація")
def set_rotation_strategy(
    стратегія: str = typer.Argument(..., help="Стратегія (static/round_robin/random)")
):
    """
    🔄 Встановити стратегію ротації проксі.

    Стратегії:
    - static: Використовувати призначений проксі
    - round_robin: По черзі
    - random: Випадковий вибір
    """
    from app.config import ProxyStrategy

    strategy_map = {
        "static": ProxyStrategy.STATIC,
        "round_robin": ProxyStrategy.ROUND_ROBIN,
        "random": ProxyStrategy.RANDOM,
    }

    strategy = strategy_map.get(стратегія.lower())
    if not strategy:
        console.print(f"❌ Невідома стратегія: {стратегія}", style="red")
        console.print("Доступні: static, round_robin, random")
        return

    # Примітка: Це потребує перезапуску для застосування
    console.print(f"ℹ️ Для зміни стратегії на '{стратегія}' встановіть PROXY_ROTATION_STRATEGY={стратегія} в .env", style="blue")
    console.print("Потрібен перезапуск системи", style="yellow")


@app.command("інфо")
def proxy_info(
    proxy_id: int = typer.Argument(..., help="ID проксі")
):
    """
    ℹ️ Детальна інформація про проксі.
    """
    from sqlalchemy import select
    from app.models import Account

    async def _info():
        await init_db()

        async with db.session() as session:
            proxy = await session.get(Proxy, proxy_id)

            if not proxy:
                console.print(f"❌ Проксі #{proxy_id} не знайдено", style="red")
                return

            # Знаходимо пов'язані акаунти
            accounts_result = await session.execute(
                select(Account).where(Account.proxy_id == proxy_id)
            )
            accounts = list(accounts_result.scalars().all())

        console.print(f"\n[bold]🌐 Проксі: {proxy.name or proxy.url}[/]")
        console.print(f"   ID: {proxy.id}")
        console.print(f"   Тип: {proxy.proxy_type}")
        console.print(f"   URL: {proxy.url}")
        console.print(f"\n   [bold]Статус:[/] {proxy.status}")
        console.print(f"   Кількість збоїв: {proxy.failure_count}")
        console.print(f"   Час відповіді: {proxy.response_time_ms or 'N/A'} мс")
        console.print(f"\n   [bold]Статистика запитів:[/]")
        console.print(f"   Всього: {proxy.total_requests}")
        console.print(f"   Успішних: {proxy.successful_requests}")
        console.print(f"   Невдалих: {proxy.failed_requests}")
        console.print(f"\n   [bold]Властивості:[/]")
        console.print(f"   Резидентський: {'Так' if proxy.is_residential else 'Ні'}")
        console.print(f"   Мобільний: {'Так' if proxy.is_mobile else 'Ні'}")
        console.print(f"   Країна: {proxy.country_code}")
        console.print(f"\n   Остання перевірка: {proxy.last_health_check or 'N/A'}")
        console.print(f"   Остання успішна: {proxy.last_successful_check or 'N/A'}")

        if accounts:
            console.print(f"\n   [bold]Пов'язані акаунти ({len(accounts)}):[/]")
            for acc in accounts:
                console.print(f"   - {acc.name} (ID: {acc.id})")

    run_async(_info())
