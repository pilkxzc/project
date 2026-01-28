@echo off
chcp 65001 >nul
title YouTube Shorts Automation
echo.
echo ╔══════════════════════════════════════════════════════╗
echo ║     🎬 YouTube Shorts Automation System              ║
echo ║     Система автоматизації YouTube Shorts             ║
echo ╚══════════════════════════════════════════════════════╝
echo.
python run.py %*
pause
