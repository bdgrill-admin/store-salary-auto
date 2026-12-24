"""
Streamlit Community Cloud 슬립(절전) 방지 및 자동 깨우기 스크립트
- 실제 헤드리스 Chromium으로 접속해 WebSocket(/_stcore/stream) 세션을 성립시켜 12시간 비활성 타이머를 리셋합니다.
- 만약 이미 슬립('Yes, get this app back up!') 상태라면 깨우기 버튼을 자동 클릭하고 복구 완료까지 대기합니다.
"""

from __future__ import annotations

import os
import sys
import time
from playwright.sync_api import sync_playwright

DEFAULT_URL = "https://store-salary-auto-5xqyisbltbombukh3zltva.streamlit.app/?waiting=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4"

WAKE_SELECTORS = (
    "button[data-testid*='wakeup-button']",
    "button:has-text('Yes, get this app back up')",
    "button:has-text('get this app back up')",
)

APP_READY_SELECTORS = (
    "[data-testid='stAppViewContainer']",
    "[data-testid='stApp']",
)


def _find_wake_button(page):
    targets = [page] + [f for f in page.frames if f != page.main_frame]
    for target in targets:
        for sel in WAKE_SELECTORS:
            try:
                loc = target.locator(sel).first
                if loc.count() > 0 and loc.is_visible():
                    return loc
            except Exception:
                continue
    return None


def _is_app_mounted(page) -> bool:
    targets = [page] + [f for f in page.frames if f != page.main_frame]
    for target in targets:
        for sel in APP_READY_SELECTORS:
            try:
                if target.locator(sel).count() > 0:
                    return True
            except Exception:
                continue
    return False


def keep_streamlit_awake(url: str) -> tuple[bool, bool, str]:
    ws_connected = {"ok": False}
    woke_up = False

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        def _on_ws(ws):
            if "_stcore/stream" in (ws.url or ""):
                ws_connected["ok"] = True

        page.on("websocket", _on_ws)

        try:
            page.goto(url, timeout=60000, wait_until="domcontentloaded")
        except Exception as nav_err:
            print(f"[WARN] 초기 페이지 로드 경고: {nav_err}")

        # 초기 렌더링·iframe 마운트 대기 (최대 15초)
        for _ in range(15):
            if _is_app_mounted(page) or _find_wake_button(page) is not None:
                break
            page.wait_for_timeout(1000)

        wake_btn = _find_wake_button(page)
        if wake_btn is not None:
            woke_up = True
            print("[INFO] 슬립 상태 감지 -> 깨우기 버튼을 클릭합니다...")
            wake_btn.click(timeout=10000)
            deadline = time.time() + 110
            while time.time() < deadline:
                if _is_app_mounted(page) and ws_connected["ok"]:
                    break
                page.wait_for_timeout(2000)

        # 이미 깨어있는 경우에도 WebSocket 핸드셰이크 및 세션 유지 대기
        deadline_ready = time.time() + 30
        while time.time() < deadline_ready:
            if _is_app_mounted(page) and ws_connected["ok"]:
                break
            page.wait_for_timeout(1000)

        # Streamlit Cloud가 실제 활성 세션 트래픽으로 인정하도록 7초 유지
        page.wait_for_timeout(7000)
        mounted = _is_app_mounted(page)
        ws_ok = ws_connected["ok"]
        browser.close()

    ok = mounted or ws_ok
    detail = f"mounted={mounted}, websocket={ws_ok}, woke_from_sleep={woke_up}"
    return ok, woke_up, detail


def main() -> int:
    url = (os.environ.get("STREAMLIT_APP_URL") or DEFAULT_URL).strip()
    print(f"[INFO] Streamlit 슬립 방지 점검 시작: {url}")
    ok, woke, detail = keep_streamlit_awake(url)
    print(f"[{'OK' if ok else 'FAIL'}] {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
