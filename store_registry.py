"""
================================================================================
[파일명] store_registry.py
[역할] 다매장(분당그릴 · 감동한점 등) 목록 및 지점별 환경설정 통합 관리 공용 모듈
[주요 기능]
1. 기준 DB('분당그릴') 내 '매장목록' 탭에서 등록된 전체 지점의 시트/폴더 ID 로드
2. 각 지점 DB 내 '환경설정' 탭에서 공제율, 목표 인건비율, 비밀번호, 기본 근무조건 등 로드
3. 구글 시트 저장 시 앞자리 '0' 유실 방지를 위한 RAW 모드 저장 지원
4. 공동대표 및 매니저 수신 대상 분기 텔레그램 발송 지원 (dispatch_telegram_alert)
================================================================================
"""

import os
import re
import datetime
import requests
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

load_dotenv()

MASTER_DB_ID = "1-PcmKzW2NCU2AQinTE6Hz8LwXuO-8-X3yux2_C7VKw8"
DEFAULT_CONTRACT_FOLDER_ID = "1I91dAXDQNrW-tZMFJz0v0o7XAXlbxVnn"
CREDENTIALS_FILE = "credentials.json"

STORE_LIST_HEADERS = [
    "매장명", "통합근태DB_ID", "급여히스토리_ID", "매출관리_ID", "계약서폴더_ID", "매니저PIN", "사용여부"
]


def get_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.getenv(key, default)


@st.cache_resource
def get_gspread_client():
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets",
        "https://www.googleapis.com/auth/drive",
    ]
    try:
        if "gcp_service_account" in st.secrets:
            creds_dict = dict(st.secrets["gcp_service_account"])
            creds = Credentials.from_service_account_info(creds_dict, scopes=scopes)
            return gspread.authorize(creds)
    except Exception:
        pass
    creds = Credentials.from_service_account_file(CREDENTIALS_FILE, scopes=scopes)
    return gspread.authorize(creds)


@st.cache_resource(ttl=1800, show_spinner=False)
def get_cached_spreadsheet(db_id: str):
    """스프레드시트 메타데이터 중복 조회(Read Quota 소모)를 막기 위해 핸들을 30분 캐시합니다."""
    gc = get_gspread_client()
    return gc.open_by_key(str(db_id).strip())


_KST_TZ = datetime.timezone(datetime.timedelta(hours=9))


def kst_now() -> datetime.datetime:
    """항상 한국 표준시(KST, UTC+9) 기준 현재 시각을 반환합니다."""
    return datetime.datetime.now(_KST_TZ)


def kst_today() -> datetime.date:
    """항상 한국 표준시(KST, UTC+9) 기준 오늘 날짜를 반환합니다."""
    return kst_now().date()


def col_index_to_letter(col_idx: int) -> str:
    """1-indexed 컬럼 번호를 엑셀/시트 열 문자(A, Z, AA...)로 안전하게 변환합니다."""
    n = max(1, int(col_idx))
    letters = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(ord("A") + rem))
    return "".join(reversed(letters))


@st.cache_resource
def _db_cache_versions() -> dict:
    """지점(db_id)별 교차 페이지 캐시 무효화 버전 저장소."""
    return {}


def get_db_cache_version(db_id: str) -> int:
    key = str(db_id or "").strip()
    return int(_db_cache_versions().get(key, 0))


def bump_db_cache_version(db_id: str, clear_settings: bool = False) -> int:
    """지정 매장(db_id)의 직원·계약·스케줄·근태 캐시 버전을 올려 다른 화면에도 즉시 반영합니다."""
    key = str(db_id or "").strip()
    store = _db_cache_versions()
    new_ver = int(store.get(key, 0)) + 1
    store[key] = new_ver
    if clear_settings:
        try:
            load_store_settings.clear()
        except Exception:
            pass
    return new_ver


def get_default_stores() -> dict:
    return {
        "분당그릴": {
            "db_id": MASTER_DB_ID,
            "hist_id": get_secret("HIST_SHEET_BUNDANG", ""),
            "sales_id": get_secret("SALES_SHEET_BUNDANG", ""),
            "folder_id": DEFAULT_CONTRACT_FOLDER_ID,
            "manager_pin": get_secret("MANAGER_PIN_BUNDANG", "0524"),
            "tax_email": get_secret("TAX_ACCOUNTANT_EMAIL", ""),
            "active": True,
        }
    }


@st.cache_data(ttl=600, show_spinner=False)
def load_all_stores(include_inactive: bool = False) -> dict:
    """기준 시트의 '매장목록' 탭에서 등록된 지점 정보를 불러옵니다."""
    stores = get_default_stores()
    try:
        ss = get_cached_spreadsheet(MASTER_DB_ID)
        rows = ss.values_get("'매장목록'!A:G").get("values", [])
        if len(rows) < 2:
            return stores

        loaded = {}
        for r in rows[1:]:
            if len(r) < 2 or not r[0].strip() or not r[1].strip():
                continue
            s_name = r[0].strip()
            is_active = (r[6].strip().upper() != "FALSE") if len(r) > 6 and r[6].strip() else True
            if not include_inactive and not is_active:
                continue
            loaded[s_name] = {
                "db_id": r[1].strip(),
                "hist_id": r[2].strip() if len(r) > 2 else "",
                "sales_id": r[3].strip() if len(r) > 3 else "",
                "folder_id": (r[4].strip() if len(r) > 4 and r[4].strip() else DEFAULT_CONTRACT_FOLDER_ID),
                "manager_pin": (r[5].strip() if len(r) > 5 and r[5].strip() else "0524"),
                "tax_email": get_secret("TAX_ACCOUNTANT_EMAIL", ""),
                "active": is_active,
            }
        if loaded:
            return loaded
    except Exception:
        pass
    return stores


def save_all_stores(stores_dict: dict):
    """기준 시트('분당그릴' DB)의 '매장목록' 탭에 전체 지점 정보를 안전하게(선행 clear 없음) RAW 모드로 저장합니다."""
    ss = get_cached_spreadsheet(MASTER_DB_ID)
    titles = [ws.title.strip() for ws in ss.worksheets()]
    prev_len = 0
    if "매장목록" in titles:
        ws = ss.worksheet("매장목록")
        try:
            prev_len = len(ws.get_all_values())
        except Exception:
            prev_len = 0
    else:
        ws = ss.add_worksheet(title="매장목록", rows=50, cols=len(STORE_LIST_HEADERS))

    rows = [STORE_LIST_HEADERS]
    for s_name, info in stores_dict.items():
        if not s_name.strip() or not info.get("db_id", "").strip():
            continue
        rows.append([
            s_name.strip(),
            info.get("db_id", "").strip(),
            info.get("hist_id", "").strip(),
            info.get("sales_id", "").strip(),
            info.get("folder_id", DEFAULT_CONTRACT_FOLDER_ID).strip(),
            info.get("manager_pin", "0524").strip(),
            "TRUE" if info.get("active", True) else "FALSE",
        ])

    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    if prev_len > len(rows):
        end_col = col_index_to_letter(len(STORE_LIST_HEADERS))
        ws.batch_clear([f"A{len(rows) + 1}:{end_col}{prev_len}"])
    load_all_stores.clear()


def get_default_store_settings(store_name: str = "분당그릴") -> dict:
    return {
        # 1. 보안 및 권한
        "manager_pin": get_secret("MANAGER_PIN_BUNDANG", "0524"),
        "admin_password": get_secret("ADMIN_PASSWORD", "0524"),
        "allow_mgr_payroll": "FALSE",
        # 2. 출퇴근 및 보건증 규칙
        "att_time_step_min": "10",
        "health_alert_days": "30",
        # 3. 전자 근로계약서 기본 템플릿
        "store_title": store_name,
        "owner_name": "이용석",
        "store_phone": "031-713-0342",
        "store_address": "경기도 성남시 분당구 미금일로 74번길 13-3 1층",
        "default_work_start": "17:00",
        "default_work_end": "22:00",
        "default_break_min": "30",
        "default_job_desc": "홀 서빙 및 주방 보조 등 매장 운영 전반",
        # 4. 급여 정산 · 공제율 · 목표 인건비율 설정
        "payroll_start_day": "5",
        "tax_accountant_email": get_secret("TAX_ACCOUNTANT_EMAIL", ""),
        "bank_transfer_prefix": store_name,
        "auto_send_payslip": "TRUE",
        "part_base_tax_rate": "0.9",
        "part_high_tax_rate": "3.3",
        "part_high_tax_threshold": "1000000",
        "target_labor_ratio": "28.0",
        # 5. 텔레그램 & 이메일 발송 기본값 및 알림 수신자 분기 스위치
        "telegram_bot_token": get_secret("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": get_secret("TELEGRAM_CHAT_ID", ""),
        "manager_telegram_chat_id": "",
        "drive_webapp_url": get_secret("DRIVE_UPLOAD_WEBAPP_URL", ""),
        "sender_email": get_secret("SENDER_EMAIL", "bdgrill0524@gmail.com"),
        "tg_target_health": "모두",
        "tg_target_contract": "모두",
        "tg_target_reg_change": "대표",
        "tg_target_wage_change": "대표",
        "tg_target_payroll": "대표",
        # 하위 호환용 기존 키 유지
        "tg_alert_health": "TRUE",
        "tg_alert_contract": "TRUE",
        "tg_alert_payroll": "TRUE",
        "tg_alert_reg_change": "TRUE",
        "tg_alert_wage_change": "TRUE",
        # 6. 실시간 계좌입금 · chak 지역상품권 확인 연동
        "payment_telegram_chat_id": "",
        "payment_webhook_secret": "bdgrill-pay-0524",
        "show_payment_board": "TRUE",
        "payment_biz_hours_only": "TRUE",
        "payment_biz_start": "16:00",
        "payment_biz_end": "22:00",
        "payment_wknd_biz_start": "12:00",
        "payment_wknd_biz_end": "22:00",
        "payment_wknd_break_start": "15:00",
        "payment_wknd_break_end": "17:00",
        "payment_excluded_senders": "이용석",
        # 7. 카드 영수증 용지 소모품 자동 알림 (포스사 주문 필요 알림 · 대표님 입고완료 시 해제)
        "receipt_paper_enabled": "TRUE",
        "receipt_paper_vendor_phone": "1544-4549",
        "receipt_paper_last_date": "2026-12-10",
        "receipt_paper_base_sales": "0",
        "receipt_paper_sales_threshold": "60000000",
        "receipt_paper_days_threshold": "45",
        "receipt_paper_cum_sales": "0",
        "receipt_paper_need_order": "FALSE",
        "receipt_paper_last_alert_at": "",
        "receipt_paper_last_alert_sales": "0",
        # 8. 미니 PC 자동화 봇 관제 · GitHub 자동 동기화 설정
        "bot_repo_url": "https://github.com/bdgrill-admin/bdgrill-mini-bots.git",
        "bot_repo_branch": "main",
        "bot_auto_pull": "TRUE",
        "bot_poll_interval_sec": "5",
        "bot_offline_alert_min": "10",
        # 9. 현장 QR · 태블릿 웨이팅 및 솔라피 발신/카카오 알림톡 기본값
        "waiting_open": "TRUE",
        "waiting_sms_enabled": "TRUE",
        "solapi_sender_phone": "",
        "waiting_alimtalk_enabled": "TRUE",
        "solapi_kakao_pfid": "KA01PF261225061853202yUAHSTb3dLi",
        "solapi_tpl_wait_reg": "KA01TP261225063316409tbjE6jdmqOB",
        "solapi_tpl_wait_call": "KA01TP261225063708982OB0bo3JlDNg",
        "solapi_tpl_wait_recall": "KA01TP2612250638003748ck0Y2rF6Ll",
        "waiting_time_notice": "",
        "waiting_close_msg": "",
        "waiting_perk_mode": "OFF",
        "waiting_perk_short": "",
        "waiting_perk_notice": "",
        "waiting_public_mirror_id": "1VDj2J3a-Ihazl2whHE3RZ317cU0kpD0bqCgNERjBCdc" if store_name == "분당그릴" else "",
        # 9-2. 직원 인사·노무 카카오 알림톡(문자 자동대체) 템플릿 설정
        "staff_alimtalk_enabled": "TRUE",
        "solapi_tpl_staff_contract_req": "KA01TP261228085637456m2sAwESIswd",
        "solapi_tpl_staff_contract_done": "KA01TP261228085742366C5YykBQQXVC",
        "solapi_tpl_staff_payslip": "KA01TP261228085805292l0kkuSqibxe",
        "solapi_tpl_staff_sched_req": "KA01TP261228085856952emtzSNrFrJL",
        "solapi_tpl_staff_sched_conf": "KA01TP261228085917289sJFKhInI4pS",
        "solapi_tpl_staff_health": "KA01TP261228085951768L9uFxdAE7YA",
        # 10. 식자재 발주처 · 거래원장 수신처
        "haedamsun_contact": "",
        "haedamsun_phone": "010-3299-9461",
        "ledger_email": "bdgrill0524@gmail.com",
    }


@st.cache_data(ttl=300, show_spinner=False)
def load_store_settings(db_id: str, store_name: str = "분당그릴") -> dict:
    """해당 지점 DB의 '환경설정' 탭에서 설정값을 로드합니다."""
    cfg = get_default_store_settings(store_name)
    try:
        ss = get_cached_spreadsheet(db_id)
        rows = ss.values_get("'환경설정'!A:C").get("values", [])
        for r in rows[1:]:
            if len(r) >= 2 and r[0].strip() and r[1].strip() != "":
                cfg[r[0].strip()] = r[1].strip()
    except Exception:
        pass
    return cfg


def save_store_settings(db_id: str, new_cfg: dict):
    """해당 지점 DB의 '환경설정' 탭에 안전하게(선행 clear 없음) RAW 모드로 영구 저장합니다."""
    ss = get_cached_spreadsheet(db_id)
    titles = [ws.title.strip() for ws in ss.worksheets()]
    merged = {}
    prev_len = 0
    if "환경설정" in titles:
        ws = ss.worksheet("환경설정")
        try:
            old_rows = ws.get("A:C")
            prev_len = len(old_rows)
            for r in old_rows[1:]:
                if len(r) >= 2 and str(r[0]).strip():
                    merged[str(r[0]).strip()] = str(r[1]).strip()
        except Exception:
            prev_len = 0
    else:
        ws = ss.add_worksheet(title="환경설정", rows=100, cols=4)

    for k, v in new_cfg.items():
        merged[str(k)] = str(v)

    now_str = kst_now().strftime("%Y-%m-%d %H:%M:%S")
    rows = [["설정키", "설정값", "최종수정일시"]]
    for k, v in merged.items():
        rows.append([str(k), str(v), now_str])

    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    if prev_len > len(rows):
        ws.batch_clear([f"A{len(rows) + 1}:C{prev_len}"])
    load_store_settings.clear()


def update_store_setting_keys(db_id: str, updates: dict, store_name: str = "분당그릴"):
    """기존 '환경설정' 탭의 나머지 키를 보존한 채 지정 키만 병합 저장합니다."""
    cur_cfg = load_store_settings(db_id, store_name)
    merged = dict(cur_cfg)
    for k, v in (updates or {}).items():
        merged[str(k)] = str(v)
    save_store_settings(db_id, merged)
    load_store_settings.clear()


def parse_telegram_target(raw_target: str):
    """
    '8402872291', '-1005848413300', '-1005848413300:17', '-1005848413300/17' 등의 문자열에서
    (chat_id, message_thread_id) 튜플을 추출합니다.
    """
    s = str(raw_target or "").strip()
    if not s:
        return "", 0
    m = re.match(r"^(-?\d+)\s*[:/]\s*(\d+)$", s)
    if m:
        return m.group(1), int(m.group(2))
    return s, 0


def send_telegram_target(bot_token: str, raw_target: str, message: str, timeout: int = 5):
    """
    단일 대상(개인 채팅 ID, 그룹 ID, 또는 '방ID:토픽ID' 포럼 토픽)으로 텔레그램 메시지를 발송합니다.
    반환값: (성공여부: bool, 상태문구: str)
    """
    token = str(bot_token or "").strip()
    chat_id, thread_id = parse_telegram_target(raw_target)
    if not token or not chat_id:
        return False, "미설정"

    payload = {"chat_id": chat_id, "text": message}
    # 포럼 그룹의 기본 General 토픽(ID=1)은 thread_id 생략 시 가장 안정적으로 수신되며, 2 이상은 명시 전달
    if thread_id > 1:
        payload["message_thread_id"] = thread_id

    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json=payload,
            timeout=timeout,
        )
        if r.status_code == 200:
            return True, "성공"
        return False, f"오류({r.status_code})"
    except Exception as e:
        return False, f"실패({e})"


def dispatch_telegram_alert(app_cfg: dict, target_key: str, message: str, default_target: str = "대표"):
    """
    수신 대상 설정('대표', '매니저', '모두', '끄기')에 따라
    공동대표(telegram_chat_id) 및 매니저(manager_telegram_chat_id)에게 텔레그램 알림을 분기 발송합니다.
    개인 채팅 ID뿐 아니라 포럼 그룹 토픽('방ID:토픽ID', 예: '-1005848413300:17')도 지원합니다.
    """
    bot_token = str(app_cfg.get("telegram_bot_token", "")).strip()
    if not bot_token:
        return

    mode = str(app_cfg.get(target_key, default_target)).strip()
    if mode.upper() == "FALSE" or mode == "끄기":
        return
    if mode.upper() == "TRUE":
        mode = default_target

    owner_ids = [x.strip() for x in re.split(r"[,;\s]+", str(app_cfg.get("telegram_chat_id", ""))) if x.strip()]
    mgr_ids = [x.strip() for x in re.split(r"[,;\s]+", str(app_cfg.get("manager_telegram_chat_id", ""))) if x.strip()]

    recipients = []
    if mode in ("대표", "대표만", "모두", "둘 다"):
        recipients.extend(owner_ids)
    if mode in ("매니저", "매니저만", "모두", "둘 다"):
        recipients.extend(mgr_ids)

    for target_spec in dict.fromkeys(recipients):
        send_telegram_target(bot_token, target_spec, message, timeout=5)
