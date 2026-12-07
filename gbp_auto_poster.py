"""
================================================================================
[파일명] gbp_auto_poster.py
[역할] 분당그릴 구글 비즈니스 프로필(GBP) 공식 소식·사진 간헐적 무인 발행 러너
[실행 방식]
  - Windows 작업 스케줄러 / GitHub Actions Cron / Antigravity /schedule 로 매일 1회 실행:
    `python gbp_auto_poster.py`
  - 구글 시트 '구글비즈니스_큐' 탭에서 `상태 == '대기'` 이면서 `예정발행일 <= 오늘(KST)` 인
    가장 앞선 1건만 꺼내어:
    1) 환경설정에 공식 GBP OAuth API 키가 있으면 -> 구글 지도에 무인 자동 업로드!
    2) API 키가 없으면 -> 대표님 텔레그램으로 사진 + 한·영 복붙 원고 자동 알림 전송!
================================================================================
"""

import re
import datetime
import gspread
from marketing_utils import (
    GBP_QUEUE_SHEET_NAME,
    kst_now,
    mark_gbp_queue_item,
    publish_gbp_local_post_official_api,
    send_gbp_post_pack_to_telegram,
)

MASTER_DB_ID = "1-PcmKzW2NCU2AQinTE6Hz8LwXuO-8-X3yux2_C7VKw8"


def load_raw_settings(ss) -> dict:
    cfg = {}
    try:
        rows = ss.worksheet("환경설정").get_all_values()
        for r in rows[1:]:
            if len(r) >= 2 and r[0].strip() and r[1].strip():
                cfg[r[0].strip()] = r[1].strip()
    except Exception:
        pass
    return cfg


def run_once(db_id: str = MASTER_DB_ID):
    gc = gspread.service_account("credentials.json")
    ss = gc.open_by_key(db_id)
    titles = [w.title.strip() for w in ss.worksheets()]
    if GBP_QUEUE_SHEET_NAME not in titles:
        print("[SKIP] '구글비즈니스_큐' 시트가 아직 없습니다.")
        return

    cfg = load_raw_settings(ss)
    ws = ss.worksheet(GBP_QUEUE_SHEET_NAME)
    rows = ws.get_all_values()
    if len(rows) < 2:
        print("[SKIP] 대기 중인 큐 데이터가 없습니다.")
        return

    headers = [h.strip() for h in rows[0]]
    today_str = kst_now().strftime("%Y-%m-%d")

    due_candidates = []
    for r_idx, r in enumerate(rows[1:], start=2):
        d = {headers[i]: (r[i].strip() if i < len(r) else "") for i in range(len(headers)) if headers[i]}
        if d.get("상태") == "대기" and d.get("예정발행일") and d.get("예정발행일") <= today_str:
            d["_sheet_row"] = r_idx
            due_candidates.append(d)

    if not due_candidates:
        print(f"[OK] 오늘({today_str}) 발행 예정인 대기 항목이 없습니다.")
        return

    due_candidates.sort(key=lambda x: x.get("예정발행일", ""))
    target = due_candidates[0]
    q_id = target.get("큐ID", "")
    print(f"[RUN] 발행 대상 발견: {q_id} (예정일: {target.get('예정발행일')}, 주제: {target.get('주제분류')})")

    has_gbp_api = bool(
        cfg.get("gbp_client_id", "").strip()
        and cfg.get("gbp_refresh_token", "").strip()
        and cfg.get("gbp_location_name", "").strip()
    )

    if has_gbp_api:
        ok, msg = publish_gbp_local_post_official_api(
            client_id=cfg.get("gbp_client_id", ""),
            client_secret=cfg.get("gbp_client_secret", ""),
            refresh_token=cfg.get("gbp_refresh_token", ""),
            location_resource_name=cfg.get("gbp_location_name", ""),
            summary_text=target.get("한영소식원고", ""),
            image_url=target.get("이미지URL", ""),
            cta_url=target.get("버튼링크", ""),
        )
        if ok:
            mark_gbp_queue_item(db_id, target["_sheet_row"], "발행완료", msg)
            print(f"[SUCCESS] {q_id} -> {msg}")
        else:
            mark_gbp_queue_item(db_id, target["_sheet_row"], "오류확인", msg)
            print(f"[ERROR] {q_id} -> {msg}")
    else:
        bot_tk = cfg.get("telegram_bot_token", "").strip()
        owner_ids = [x.strip() for x in re.split(r"[,;\s]+", cfg.get("telegram_chat_id", "")) if x.strip()]
        sent = send_gbp_post_pack_to_telegram(
            bot_token=bot_tk,
            chat_ids=owner_ids,
            summary_text=target.get("한영소식원고", ""),
            image_url=target.get("이미지URL", ""),
            gbp_manage_url=cfg.get("gbp_manage_url", "https://business.google.com/locations"),
        )
        if sent > 0:
            now_hm = kst_now().strftime("%Y-%m-%d %H:%M")
            mark_gbp_queue_item(db_id, target["_sheet_row"], "발행완료", f"자동 텔레그램 발송 ({now_hm})")
            print(f"[SUCCESS] {q_id} -> 텔레그램 알림 전송 완료 ({sent}건)")
        else:
            print(f"[WARN] {q_id} -> GBP API 및 텔레그램 설정 미비로 발송 보류")


if __name__ == "__main__":
    run_once()
