@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 분당그릴 SNS 봇 - 실행 상태 및 최근 로그 확인
python server_ctl.py status
echo.
pause
