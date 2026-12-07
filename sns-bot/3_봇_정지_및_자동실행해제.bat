@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 분당그릴 SNS 봇 - 정지 및 자동실행 해제

echo ==============================================================
echo  🛑 [분당그릴 SNS 봇 제어] (리뷰 답글 봇에는 전혀 영향 없음)
echo ==============================================================
echo   1. 지금 실행 중인 SNS 봇만 일시 정지
echo   2. SNS 봇 정지 + 윈도우 부팅 자동실행까지 완전 해제
echo   3. 취소 (창 닫기)
echo ==============================================================
set /p choice="번호를 입력하고 Enter를 누르세요 (1/2/3): "

if "%choice%"=="1" (
    python server_ctl.py stop
    pause
    exit /b 0
)
if "%choice%"=="2" (
    python server_ctl.py uninstall
    pause
    exit /b 0
)
echo 취소되었습니다.
