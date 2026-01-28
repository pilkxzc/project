#!/usr/bin/env python3
"""
🎬 YouTube Shorts Automation System

Простий запуск інтерактивного меню керування.

Використання:
    python run.py         - Запустити інтерактивне меню
    python run.py daemon  - Запустити як фоновий сервіс
    python run.py --help  - Показати всі команди CLI
"""

import sys
import os

# Додаємо шлях до проекту
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.tui.dashboard import run_dashboard
from app.cli.main import main as cli_main


def main():
    """Головна точка входу."""
    if len(sys.argv) == 1:
        # Без аргументів - запускаємо інтерактивне меню
        run_dashboard()
    else:
        # З аргументами - CLI
        cli_main()


if __name__ == "__main__":
    main()
