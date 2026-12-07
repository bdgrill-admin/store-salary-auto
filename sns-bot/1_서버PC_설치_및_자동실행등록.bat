@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 분당그릴 SNS 봇 - 서버 PC 원클릭 설치 및 자동실행 등록

echo ==============================================================
echo  🥩 [분당그릴 스레드·인스타 자동 발행 봇] 서버 PC 초기 설치
echo ==============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo ❌ 이 PC에서 Python을 찾을 수 없습니다. Python 설치 여부를 확인해 주세요.
    pause
    exit /b 1
)

if not exist ".env" (
    echo ❌ sns-bot 폴더 안에 .env 설정 파일이 없습니다!
    echo    원래 PC의 sns-bot 폴더 안에 있던 .env 파일까지 함께 복사해 주세요.
    pause
    exit /b 1
)

echo [1/2] 필수 파이썬 패키지 확인 및 설치 중...
python -m pip install -q -r requirements.txt

echo.
echo [2/2] 윈도우 부팅 자동실행 등록 및 백그라운드 가동 중...
python server_ctl.py install

echo.
echo ==============================================================
echo  🎉 모든 세팅이 끝났습니다! 이 창은 닫으셔도 백그라운드에서
echo     24시간 계속 작동하며, 서버 PC가 재부팅되어도 자동 실행됩니다.
echo ==============================================================
pause
