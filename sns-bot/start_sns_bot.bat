@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 분당그릴 스레드·인스타 자동 발행 봇
echo [분당그릴 SNS 봇] 실행 중... (종료하려면 창을 닫거나 Ctrl+C)
python bot_runner.py
pause
