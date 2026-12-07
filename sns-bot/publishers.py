"""
================================================================================
[파일명] sns-bot/publishers.py
[역할] Meta 공식 Threads API (graph.threads.net/v1.0) 및
       Instagram Graph API (graph.instagram.com / graph.facebook.com) 발행 클라이언트
================================================================================
"""

import time
import requests
from config import BotConfig


def publish_to_threads(text: str, image_url: str = "") -> tuple:
    """
    Meta 공식 Threads API 2단계 발행:
      1) POST /{threads_user_id}/threads (컨테이너 생성)
      2) 상태 FINISHED 폴링 대기
      3) POST /{threads_user_id}/threads_publish (최종 게시)
    """
    user_id = BotConfig.THREADS_USER_ID
    token = BotConfig.THREADS_ACCESS_TOKEN
    if not user_id or not token:
        return False, "THREADS_USER_ID 또는 THREADS_ACCESS_TOKEN이 설정되지 않았습니다."

    create_url = f"https://graph.threads.net/v1.0/{user_id}/threads"
    params = {
        "text": str(text or "").strip()[:495],
        "access_token": token,
    }
    if image_url:
        params["media_type"] = "IMAGE"
        params["image_url"] = image_url
    else:
        params["media_type"] = "TEXT"

    r1 = requests.post(create_url, data=params, timeout=25)
    if r1.status_code != 200 or "id" not in r1.json():
        return False, f"Threads 컨테이너 생성 실패 (HTTP {r1.status_code}): {r1.text[:220]}"

    creation_id = r1.json()["id"]

    # 이미지 처리 대기 (최대 40초 폴링)
    status_url = f"https://graph.threads.net/v1.0/{creation_id}"
    wait_start = time.time()
    while time.time() - wait_start < 40:
        time.sleep(4 if image_url else 2)
        st_res = requests.get(
            status_url,
            params={"fields": "status,error_message", "access_token": token},
            timeout=12,
        )
        if st_res.status_code == 200:
            st_data = st_res.json()
            st_code = st_data.get("status", "")
            if st_code == "FINISHED":
                break
            if st_code in ("ERROR", "EXPIRED"):
                return False, f"Threads 미디어 처리 오류: {st_data.get('error_message', st_code)}"

    pub_url = f"https://graph.threads.net/v1.0/{user_id}/threads_publish"
    r2 = requests.post(
        pub_url,
        data={"creation_id": creation_id, "access_token": token},
        timeout=25,
    )
    if r2.status_code != 200 or "id" not in r2.json():
        return False, f"Threads 최종 게시 실패 (HTTP {r2.status_code}): {r2.text[:220]}"

    post_id = r2.json()["id"]
    return True, f"Threads 게시 성공 (post_id={post_id})"


def _resolve_ig_base_url(token: str) -> str:
    if BotConfig.IG_API_HOST:
        host = BotConfig.IG_API_HOST.rstrip("/")
        if not host.startswith("http"):
            host = "https://" + host
        return host
    # IGAA / IGQ 등 Instagram Login 전용 토큰이면 graph.instagram.com 사용
    if token.startswith("IG"):
        return "https://graph.instagram.com/v21.0"
    return "https://graph.facebook.com/v21.0"


def publish_to_instagram(caption: str, image_url: str) -> tuple:
    """
    Meta 공식 Instagram Graph API 2단계 피드 발행:
      1) POST /{ig_user_id}/media (image_url + caption)
      2) 상태 FINISHED 폴링 대기
      3) POST /{ig_user_id}/media_publish
    """
    ig_id = BotConfig.IG_USER_ID
    token = BotConfig.IG_ACCESS_TOKEN
    if not ig_id or not token:
        return False, "IG_USER_ID 또는 IG_ACCESS_TOKEN이 설정되지 않았습니다."
    if not image_url:
        return False, "인스타그램 피드 게시에는 이미지 URL이 필수입니다."

    base_url = _resolve_ig_base_url(token)
    create_url = f"{base_url}/{ig_id}/media"
    r1 = requests.post(
        create_url,
        data={
            "image_url": image_url,
            "caption": str(caption or "").strip()[:2150],
            "access_token": token,
        },
        timeout=25,
    )
    if r1.status_code != 200 or "id" not in r1.json():
        return False, f"Instagram 컨테이너 생성 실패 (HTTP {r1.status_code}): {r1.text[:220]}"

    creation_id = r1.json()["id"]

    # 컨테이너 인제스트 완료 폴링 (최대 40초)
    status_url = f"{base_url}/{creation_id}"
    wait_start = time.time()
    while time.time() - wait_start < 40:
        time.sleep(4)
        st_res = requests.get(
            status_url,
            params={"fields": "status_code", "access_token": token},
            timeout=12,
        )
        if st_res.status_code == 200:
            sc = st_res.json().get("status_code", "")
            if sc == "FINISHED":
                break
            if sc in ("ERROR", "EXPIRED"):
                return False, f"Instagram 미디어 처리 실패 (status={sc})"

    pub_url = f"{base_url}/{ig_id}/media_publish"
    r2 = requests.post(
        pub_url,
        data={"creation_id": creation_id, "access_token": token},
        timeout=25,
    )
    if r2.status_code != 200 or "id" not in r2.json():
        return False, f"Instagram 최종 게시 실패 (HTTP {r2.status_code}): {r2.text[:220]}"

    media_id = r2.json()["id"]
    return True, f"Instagram 피드 게시 성공 (media_id={media_id})"


def refresh_threads_token(current_token: str) -> tuple:
    """Threads 60일 장기 토큰 자동 갱신 (만료 전 주기적 호출용)"""
    if not current_token:
        return False, ""
    r = requests.get(
        "https://graph.threads.net/refresh_access_token",
        params={"grant_type": "th_refresh_token", "access_token": current_token},
        timeout=15,
    )
    if r.status_code == 200 and "access_token" in r.json():
        return True, r.json()["access_token"]
    return False, r.text[:160]
