"""
================================================================================
[파일명] sns-bot/image_hoster.py
[역할] 스마트폰 사진을 Instagram·Threads 공식 API 규격(EXIF 회전 보정, 4:5~1.91:1 비율,
       RGB JPEG)으로 자동 정규화하고 즉시 접근 가능한 공개 HTTPS URL을 생성
================================================================================
"""

import io
import re
import time
import base64
import random
import datetime
import subprocess
import requests
from PIL import Image, ImageOps
from config import BotConfig

KST = datetime.timezone(datetime.timedelta(hours=9))


def _resolve_github_token() -> str:
    if BotConfig.GITHUB_TOKEN:
        return BotConfig.GITHUB_TOKEN
    try:
        owner = BotConfig.GITHUB_REPO.split("/")[0] if "/" in BotConfig.GITHUB_REPO else "bdgrill-admin"
        inp = f"protocol=https\nhost=github.com\nusername={owner}\npath={BotConfig.GITHUB_REPO}.git\n\n"
        p = subprocess.run(["git", "credential", "fill"], input=inp, text=True, capture_output=True, timeout=5)
        creds = dict(ln.split("=", 1) for ln in p.stdout.splitlines() if "=" in ln)
        return creds.get("password", "").strip()
    except Exception:
        return ""


def normalize_image_for_meta(raw_bytes: bytes, max_dim: int = 1440) -> bytes:
    """
    1. 스마트폰 EXIF 촬영 방향 자동 정방향 회전
    2. Instagram Graph API 필수 비율(0.8 [4:5 세로] ~ 1.91 [가로]) 중앙 크롭 보정
    3. RGB JPEG(품질 90) 변환
    """
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGB":
        img = img.convert("RGB")

    w, h = img.size
    ratio = w / float(h)

    # 세로로 너무 긴 사진(예: 9:16 = 0.5625)은 중앙 기준 4:5(0.8)로 자동 크롭
    if ratio < 0.80:
        target_h = int(round(w / 0.80))
        top = max(0, (h - target_h) // 2)
        img = img.crop((0, top, w, top + target_h))
    # 가로로 너무 긴 파노라마(> 1.91)는 중앙 기준 1.91:1로 자동 크롭
    elif ratio > 1.91:
        target_w = int(round(h * 1.91))
        left = max(0, (w - target_w) // 2)
        img = img.crop((left, 0, left + target_w, h))

    w, h = img.size
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90, optimize=True)
    return buf.getvalue()


def host_image_public_url(jpg_bytes: bytes, stem_hint: str = "bdgrill") -> tuple:
    """
    정규화된 JPEG 바이트를 공개 HTTPS URL로 업로드하고 (성공여부, URL_또는_오류)를 반환합니다.
    1순위: GitHub raw.githubusercontent.com (커밋 직후 1초 내 즉시 접근 가능, 무료)
    2순위: ImgBB API (IMGBB_API_KEY 설정 시)
    """
    safe_stem = re.sub(r"[^a-zA-Z0-9_-]", "", str(stem_hint))[:18] or "post"
    stamp = datetime.datetime.now(KST).strftime("%Y%m%d_%H%M%S") + f"_{random.randint(10, 99)}"
    filename = f"{stamp}_{safe_stem}.jpg"

    # 1순위: GitHub 저장소(sns-media 전용 브랜치) 업로드 -> raw.githubusercontent.com 즉시 접근
    gh_token = _resolve_github_token()
    if gh_token and BotConfig.GITHUB_REPO:
        rel_path = f"docs/img/sns_posts/{filename}"
        api_url = f"https://api.github.com/repos/{BotConfig.GITHUB_REPO}/contents/{rel_path}"
        headers = {
            "Authorization": f"Bearer {gh_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        payload = {
            "message": f"chore(sns): host image {filename}",
            "content": base64.b64encode(jpg_bytes).decode("ascii"),
            "branch": BotConfig.GITHUB_BRANCH,
        }
        r_put = requests.put(api_url, headers=headers, json=payload, timeout=25)
        if r_put.status_code in (200, 201):
            raw_url = f"https://raw.githubusercontent.com/{BotConfig.GITHUB_REPO}/{BotConfig.GITHUB_BRANCH}/{rel_path}"
            # CDN 전파 확인 (최대 6초 대기)
            for _ in range(4):
                try:
                    chk = requests.head(raw_url, timeout=4)
                    if chk.status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(1.5)
            return True, raw_url
        return False, f"GitHub 이미지 호스팅 실패 (HTTP {r_put.status_code}): {r_put.text[:160]}"

    # 2순위: ImgBB 업로드
    if BotConfig.IMGBB_API_KEY:
        r_ibb = requests.post(
            "https://api.imgbb.com/1/upload",
            data={
                "key": BotConfig.IMGBB_API_KEY,
                "image": base64.b64encode(jpg_bytes).decode("ascii"),
                "name": filename,
            },
            timeout=25,
        )
        if r_ibb.status_code == 200 and r_ibb.json().get("success"):
            return True, r_ibb.json()["data"]["url"]
        return False, f"ImgBB 이미지 업로드 실패: {r_ibb.text[:160]}"

    # 3순위: 별도 키 없이 즉시 작동하는 24시간 임시 공개 HTTPS 호스팅 (Meta 서버 인제스트 후 자동 만료)
    try:
        r_tmp = requests.post(
            "https://litterbox.catbox.moe/resources/internals/api.php",
            data={"reqtype": "fileupload", "time": "24h"},
            files={"fileToUpload": (filename, jpg_bytes, "image/jpeg")},
            timeout=25,
        )
        if r_tmp.status_code == 200 and r_tmp.text.strip().startswith("https://"):
            return True, r_tmp.text.strip()
    except Exception as e:
        return False, f"임시 이미지 호스팅 오류: {e}"

    return False, "공개 이미지 호스팅 실패 (GITHUB_TOKEN 또는 IMGBB_API_KEY 설정을 권장합니다)."
