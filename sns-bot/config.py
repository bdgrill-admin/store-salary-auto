"""
================================================================================
[파일명] sns-bot/config.py
[역할] 분당그릴 독립형 스레드(Threads) · 인스타그램 자동 발행 봇 환경설정 모듈
================================================================================
"""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
QUEUE_DIR = BASE_DIR / "queue_photos"
ARCHIVE_DIR = BASE_DIR / "published_archive"
STATE_FILE = BASE_DIR / "state.json"

QUEUE_DIR.mkdir(parents=True, exist_ok=True)
ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(BASE_DIR / ".env")


def get_env(key: str, default: str = "") -> str:
    return str(os.getenv(key, default) or default).strip()


def get_env_bool(key: str, default: bool = False) -> bool:
    val = get_env(key, str(default)).upper()
    return val in ("1", "TRUE", "YES", "ON")


def get_env_int(key: str, default: int) -> int:
    try:
        return int(get_env(key, str(default)))
    except ValueError:
        return default


class BotConfig:
    # 1. AI 카피라이팅 (Gemini API — 사진 비전 인식 + 사장님 말투 변환)
    GEMINI_API_KEY = get_env("GEMINI_API_KEY", "")
    GEMINI_MODEL = get_env("GEMINI_MODEL", "gemini-3-flash-preview")

    # 2. Meta 공식 Threads API
    THREADS_USER_ID = get_env("THREADS_USER_ID", "")
    THREADS_ACCESS_TOKEN = get_env("THREADS_ACCESS_TOKEN", "")

    # 3. Meta 공식 Instagram Graph API (@bdgrill0524)
    IG_USER_ID = get_env("IG_USER_ID", "")
    IG_ACCESS_TOKEN = get_env("IG_ACCESS_TOKEN", "")
    # Instagram Login 토큰(IG...)이면 graph.instagram.com, Facebook Page 연동 토큰(EAA...)이면 graph.facebook.com/v21.0
    IG_API_HOST = get_env("IG_API_HOST", "")

    # 4. 공개 HTTPS 이미지 호스팅 (Meta API가 사진을 가져갈 공개 URL 생성용)
    # 방법 A: 기존 bdgrill.kr GitHub 저장소 활용 (무료·영구·가장 안정적)
    GITHUB_TOKEN = get_env("GITHUB_TOKEN", "")
    GITHUB_REPO = get_env("GITHUB_REPO", "bdgrill-admin/store-salary-auto")
    GITHUB_BRANCH = get_env("GITHUB_BRANCH", "main")
    PUBLIC_SITE_BASE_URL = get_env("PUBLIC_SITE_BASE_URL", "https://bdgrill.kr")
    # 방법 B: ImgBB 무료 API 키 (선택 대안)
    IMGBB_API_KEY = get_env("IMGBB_API_KEY", "")

    # 0. 다매장 구분용 매장명 태그
    STORE_NAME = get_env("STORE_NAME", "분당그릴")

    # 5. 텔레그램 현장 사진 수신 & 원터치 컨펌 봇
    TELEGRAM_BOT_TOKEN = get_env("TELEGRAM_BOT_TOKEN", "")
    # 대표님 개인 채팅 ID (본인 인증 + 1:1 DM 지원)
    TELEGRAM_OWNER_CHAT_ID = get_env("TELEGRAM_OWNER_CHAT_ID", "")
    # 관제실 그룹/토픽 연동 (미설정 시 기존 1:1 DM으로 동작)
    TELEGRAM_SNS_CHAT_ID = get_env("TELEGRAM_SNS_CHAT_ID", "")
    TELEGRAM_SNS_THREAD_ID = get_env_int("TELEGRAM_SNS_THREAD_ID", 0)

    # 6. 폴더 큐(queue_photos/) 간헐적 자동 발행 스케줄 규칙
    AUTO_QUEUE_ENABLED = get_env_bool("AUTO_QUEUE_ENABLED", True)
    # true면 큐 자동 발행 전에도 텔레그램 [승인] 버튼을 한 번 거침 / false면 골든타임에 완전 무인 발행
    AUTO_REQUIRE_APPROVAL = get_env_bool("AUTO_REQUIRE_APPROVAL", False)
    MIN_INTERVAL_DAYS = get_env_int("MIN_INTERVAL_DAYS", 2)
    MAX_INTERVAL_DAYS = get_env_int("MAX_INTERVAL_DAYS", 4)
    PUBLISH_WINDOW_START_HHMM = get_env("PUBLISH_WINDOW_START_HHMM", "16:30")
    PUBLISH_WINDOW_END_HHMM = get_env("PUBLISH_WINDOW_END_HHMM", "17:40")
