"""
================================================================================
[파일명] waiting_utils.py
[역할] 분당그릴(다매장 확장 지원) 현장 QR 웨이팅 데이터 · 솔라피 호출 연동 · A4 QR 안내판 생성 모듈
[구글 시트 구조 (매장 통합근태DB 내 '웨이팅현황' 탭)]
  A: 대기ID      (W20261224-01-A1B2)
  B: 날짜        (YYYY-MM-DD, KST)
  C: 대기번호    (당일 1번부터 자동 초기화)
  D: 등록시각    (HH:MM:SS)
  E: 성함
  F: 인원수      (정수)
  G: 유아의자    (Y / N)
  H: 연락처      (010-XXXX-XXXX -> 익일 자동 '(파기완료)' 처리)
  I: 상태        (대기중 / 호출중 / 입장완료 / 노쇼 / 취소됨)
  J: 호출시각    (HH:MM:SS)
  K: 완료시각    (HH:MM:SS)
  L: 비고
  M: 문자상태
================================================================================
"""

from __future__ import annotations

import base64
import datetime
import html
import io
import json
import re
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlencode

import pandas as pd
import requests
import streamlit as st

from bot_hub_utils import AGENT_BOT_ID, enqueue_bot_command
from store_registry import get_cached_spreadsheet, load_store_settings

KST = datetime.timezone(datetime.timedelta(hours=9))

TAB_WAITING = "웨이팅현황"
WAITING_HEADERS = [
    "대기ID",
    "날짜",
    "대기번호",
    "등록시각",
    "성함",
    "인원수",
    "유아의자",
    "연락처",
    "상태",
    "호출시각",
    "완료시각",
    "비고",
    "문자상태",
]

STATUS_WAITING = "대기중"
STATUS_CALLED = "호출중"
STATUS_SEATED = "입장완료"
STATUS_NOSHOW = "노쇼"
STATUS_CANCELLED = "취소됨"

ACTIVE_STATUSES = (STATUS_WAITING, STATUS_CALLED)
WAITING_START_NUM = 101

BRAND_WAITING_URL = "https://bdgrill.kr/waiting"
APP_BASE_URL = "https://store-salary-auto-5xqyisbltbombukh3zltva.streamlit.app/"

DEFAULT_WAIT_TIME_NOTICE = (
    "식사 중인 손님을 재촉하지 않고 정성껏 상을 준비해 드려 "
    "예상 대기시간 안내가 어렵습니다. "
    "자리가 마련되는 대로 가장 먼저 카카오톡(문자)으로 모시겠습니다."
)

WAITING_PERK_PRESETS: dict[str, tuple[str, str]] = {
    "OFF": ("", ""),
    "DRINK": (
        "음료 1캔",
        "기다려 주신 감사한 마음으로 입장 시 테이블당 시원한 음료 1캔을 서비스로 드립니다.",
    ),
    "EGG": (
        "계란찜",
        "기다려 주신 감사한 마음으로 입장 시 테이블당 따뜻한 계란찜을 서비스로 드립니다.",
    ),
}

_PERK_TAG_RE = re.compile(r"\[약속:([^\]]+)\]")


def resolve_waiting_perk(app_cfg: dict | None) -> tuple[str, str, str]:
    """환경설정에서 현재 활성화된 웨이팅 감사 서비스 (mode, short_label, guest_notice)를 반환합니다."""
    cfg = app_cfg or {}
    mode = str(cfg.get("waiting_perk_mode", "OFF") or "OFF").strip().upper()
    if mode in ("", "OFF", "FALSE", "NONE"):
        return "OFF", "", ""
    if mode in WAITING_PERK_PRESETS:
        short_lbl, notice_txt = WAITING_PERK_PRESETS[mode]
        return mode, short_lbl, notice_txt
    if mode == "CUSTOM":
        short_lbl = str(cfg.get("waiting_perk_short", "") or "").strip()[:18]
        notice_txt = str(cfg.get("waiting_perk_notice", "") or "").strip()[:90]
        if not short_lbl and not notice_txt:
            return "OFF", "", ""
        if not short_lbl:
            short_lbl = "감사 서비스"
        if not notice_txt:
            notice_txt = format_perk_promise_notice(short_lbl)
        return "CUSTOM", short_lbl, notice_txt
    return "OFF", "", ""


def format_perk_promise_notice(perk_short: str) -> str:
    """티켓에 스냅샷된 짧은 약속명('음료 1캔', '계란찜' 등)을 손님 대기표 안내 문구로 변환합니다."""
    s = str(perk_short or "").strip()
    if not s:
        return ""
    label = s if s.endswith("서비스") else f"{s} 서비스"
    return f"기다려 주신 감사한 마음으로 입장 시 테이블당 {label}를 함께 준비해 드립니다."


def parse_waiting_memo(raw_memo: str) -> tuple[str, str]:
    """'비고' 문자열에서 접수 시점 스냅샷된 '[약속:...]' 태그와 일반 메모를 분리해 반환합니다."""
    s = str(raw_memo or "").strip()
    if not s:
        return "", ""
    m = _PERK_TAG_RE.search(s)
    perk_short = m.group(1).strip() if m else ""
    cleaned = _PERK_TAG_RE.sub("", s).strip()
    if cleaned == "[현장]":
        cleaned = "현장접수"
    elif cleaned.startswith("[현장]"):
        cleaned = cleaned.replace("[현장]", "", 1).strip()
    return perk_short, cleaned


def extract_spreadsheet_id(raw_val: str) -> str:
    """스프레드시트 전체 URL 또는 순수 ID 문자열에서 시트 ID만 안전하게 추출합니다."""
    s = str(raw_val or "").strip()
    if not s:
        return ""
    m = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", s)
    if m:
        return m.group(1).strip()
    return s


def encode_ticket_url_token(
    wait_id: str,
    ticket: dict | None = None,
    teams_ahead: int | None = None,
    app_cfg: dict | None = None,
) -> str:
    """
    카카오 알림톡 버튼(https://bdgrill.kr/waiting?ticket=#{wait_id}) 및 문자 링크가
    Streamlit 로딩 없이 0.05초 만에 단독 대기표 화면을 즉시 그릴 수 있도록
    대기ID 뒤에 URL-safe 초기 스냅샷 토큰('~base64url')을 결합합니다.
    """
    clean_id = str(wait_id or "").split("~")[0].strip()
    if not clean_id or not ticket:
        return clean_id
    try:
        perk_short, _ = parse_waiting_memo(str(ticket.get("비고", "") or ""))
        mirror_id = extract_spreadsheet_id((app_cfg or {}).get("waiting_public_mirror_id", ""))
        snap = {
            "n": str(ticket.get("성함", "") or "").strip()[:12],
            "p": int(ticket.get("인원수", 2) or 2),
            "b": 1 if str(ticket.get("유아의자", "N")).strip().upper() == "Y" else 0,
            "t": str(ticket.get("등록시각", "") or "")[:5],
        }
        if teams_ahead is not None:
            snap["a"] = max(0, int(teams_ahead))
        if perk_short:
            snap["k"] = perk_short[:18]
        if mirror_id:
            snap["m"] = mirror_id
        raw_bytes = json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        b64_tok = base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")
        combined = f"{clean_id}~{b64_tok}"
        return combined if len(combined) <= 220 else clean_id
    except Exception:
        return clean_id


def kst_now() -> datetime.datetime:
    return datetime.datetime.now(KST)


def kst_today_str() -> str:
    return kst_now().strftime("%Y-%m-%d")


def normalize_phone(raw: str) -> tuple[str, str]:
    """입력 전화번호에서 숫자만 추출해 (digits, formatted)를 반환합니다."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 11 and digits.startswith("01"):
        return digits, f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
    if len(digits) == 10 and digits.startswith("01"):
        return digits, f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    if len(digits) == 8 and not digits.startswith("0"):
        full = "010" + digits
        return full, f"{full[:3]}-{full[3:7]}-{full[7:]}"
    return digits, str(raw or "").strip()


def is_valid_mobile_digits(digits: str) -> bool:
    return len(digits) in (10, 11) and digits.startswith("01")


def mask_phone(raw: str) -> str:
    """화면/로그 표기용 전화번호 마스킹 (010-****-5678)."""
    s = str(raw or "").strip()
    if not s or "파기" in s:
        return s or "-"
    digits, _ = normalize_phone(s)
    if len(digits) == 11:
        return f"{digits[:3]}-****-{digits[7:]}"
    if len(digits) == 10:
        return f"{digits[:3]}-***-{digits[6:]}"
    return s


def mask_guest_name_for_public(raw_name: str) -> str:
    """입구 키오스크 공용 대기 명단 표시용 성함 마스킹 (뒷번호 4자리는 그대로, 실명은 홍*동님)."""
    s = str(raw_name or "").strip()
    if not s:
        return "손님"
    core = s[:-1].strip() if s.endswith("님") and len(s) > 1 else s
    if not core:
        return "손님"
    if core.isdigit():
        return f"{core}님"
    if len(core) == 1:
        return f"{core}*님"
    if len(core) == 2:
        return f"{core[0]}*님"
    return f"{core[0]}{'*' * (len(core) - 2)}{core[-1]}님"


def elapsed_minutes_since(date_str: str, hms_str: str, now_dt: datetime.datetime | None = None) -> int:
    """오늘 등록/호출 시각으로부터 경과한 분을 계산합니다."""
    if not date_str or not hms_str:
        return 0
    now_ref = now_dt or kst_now()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            dt = datetime.datetime.strptime(f"{date_str.strip()} {hms_str.strip()}", fmt).replace(tzinfo=KST)
            return max(0, int((now_ref - dt).total_seconds() // 60))
        except Exception:
            continue
    return 0


def get_waiting_qr_url(store_name: str, app_cfg: dict | None = None) -> str:
    """입구 QR 안내판에 인쇄할 브랜드 단축 URL을 반환합니다."""
    custom = str((app_cfg or {}).get("waiting_qr_url", "") or "").strip()
    if custom:
        return custom
    sname = str(store_name or "분당그릴").strip()
    if sname == "분당그릴":
        return BRAND_WAITING_URL
    return f"{BRAND_WAITING_URL}?{urlencode({'store': sname})}"


def get_waiting_ticket_url(
    store_name: str,
    wait_id: str,
    app_cfg: dict | None = None,
    ticket: dict | None = None,
    teams_ahead: int | None = None,
) -> str:
    """손님 문자로 보낼 실시간 대기표 확인 URL을 반환합니다."""
    base = get_waiting_qr_url(store_name, app_cfg)
    sep = "&" if "?" in base else "?"
    tok = encode_ticket_url_token(wait_id, ticket=ticket, teams_ahead=teams_ahead, app_cfg=app_cfg)
    return f"{base}{sep}{urlencode({'ticket': tok})}"


@st.cache_resource(ttl=1800)
def _waiting_ws_map() -> dict[str, object]:
    return {}


@st.cache_resource
def _purged_waiting_days() -> set[str]:
    return set()


@st.cache_resource
def _waiting_last_good_map() -> dict[str, pd.DataFrame]:
    return {}


@st.cache_resource
def _waiting_optimistic_map() -> dict[str, tuple[float, pd.DataFrame]]:
    return {}


def _ensure_waiting_ws(ss, force: bool = False):
    db_key = str(getattr(ss, "id", "") or "")
    ws_map = _waiting_ws_map()
    if not force and db_key and db_key in ws_map:
        return ws_map[db_key]

    existing = {ws.title.strip(): ws for ws in ss.worksheets()}
    if TAB_WAITING in existing:
        ws = existing[TAB_WAITING]
        first_row = ws.row_values(1)
        if not first_row or first_row[0].strip() != WAITING_HEADERS[0]:
            ws.update(range_name="A1:M1", values=[WAITING_HEADERS], value_input_option="RAW")
        if db_key:
            ws_map[db_key] = ws
        return ws
    ws = ss.add_worksheet(title=TAB_WAITING, rows=1000, cols=len(WAITING_HEADERS))
    ws.update(range_name="A1:M1", values=[WAITING_HEADERS], value_input_option="RAW")
    if db_key:
        ws_map[db_key] = ws
    return ws


def _rows_to_df(raw_vals: list[list[str]]) -> pd.DataFrame:
    if not raw_vals or len(raw_vals) <= 1:
        df = pd.DataFrame(columns=WAITING_HEADERS + ["_sheet_row"])
        return df
    data_rows = []
    for idx, row in enumerate(raw_vals[1:], start=2):
        padded = list(row[: len(WAITING_HEADERS)]) + [""] * max(0, len(WAITING_HEADERS) - len(row))
        if not any(str(c).strip() for c in padded):
            continue
        rec = {col: str(padded[i]).strip() for i, col in enumerate(WAITING_HEADERS)}
        rec["_sheet_row"] = idx
        data_rows.append(rec)
    if not data_rows:
        return pd.DataFrame(columns=WAITING_HEADERS + ["_sheet_row"])
    df = pd.DataFrame(data_rows)
    df["대기번호"] = pd.to_numeric(df["대기번호"], errors="coerce").fillna(0).astype(int)
    df["인원수"] = pd.to_numeric(df["인원수"], errors="coerce").fillna(1).astype(int)
    return df


def auto_purge_old_waiting_phones(db_id: str, today_str: str | None = None, _ws=None, _raw_vals=None) -> int:
    """전일 이전 웨이팅 기록의 고객 연락처를 '(파기완료)'로 자동 마스킹합니다 (서버 전체 1일 1회)."""
    if not db_id:
        return 0
    tdy = today_str or kst_today_str()
    purge_key = f"{db_id}:{tdy}"
    purged_set = _purged_waiting_days()
    if purge_key in purged_set:
        return 0

    try:
        ss = get_cached_spreadsheet(db_id)
        raw_vals = _raw_vals if _raw_vals is not None else ss.values_get(f"'{TAB_WAITING}'!A:M").get("values", [])
        updates = []
        for idx, row in enumerate(raw_vals[1:], start=2):
            r_date = str(row[1]).strip() if len(row) > 1 else ""
            r_phone = str(row[7]).strip() if len(row) > 7 else ""
            if r_date and r_date < tdy and r_phone and any(ch.isdigit() for ch in r_phone):
                updates.append({"range": f"'{TAB_WAITING}'!H{idx}", "values": [["(파기완료)"]]})
        if updates:
            ss.values_batch_update({"valueInputOption": "RAW", "data": updates})
        purged_set.add(purge_key)
        return len(updates)
    except Exception:
        return 0


def _fetch_waiting_rows_fast(db_id: str) -> tuple[object, list[list[str]]]:
    """메타데이터/탭확인 없이 단 1회 values_get으로 웨이팅현황을 조회합니다 (미생성 시에만 자동 생성)."""
    ss = get_cached_spreadsheet(db_id)
    try:
        raw_vals = ss.values_get(f"'{TAB_WAITING}'!A:M").get("values", [])
        return ss, raw_vals
    except Exception as err:
        err_low = str(err).lower()
        if "unable to parse range" in err_low or "not found" in err_low or "400" in err_low:
            ws = _ensure_waiting_ws(ss, force=True)
            return ss, ws.get("A:M")
        raise


@st.cache_data(ttl=15, show_spinner=False)
def load_waiting_today(db_id: str, today_str: str | None = None) -> pd.DataFrame:
    """오늘 날짜의 웨이팅 목록을 단 1회 Read 요청으로 로드합니다 (직전 버튼 상태변경 시 2초간 메모리 스냅샷 즉시 반환)."""
    if not db_id:
        return pd.DataFrame(columns=WAITING_HEADERS + ["_sheet_row"])
    tdy = today_str or kst_today_str()
    snap_key = f"{db_id}:{tdy}"
    opt_map = _waiting_optimistic_map()
    opt_hit = opt_map.get(snap_key)
    if opt_hit is not None:
        if (time.monotonic() - opt_hit[0]) < 2.2:
            return opt_hit[1].copy()
        opt_map.pop(snap_key, None)

    snap_map = _waiting_last_good_map()
    try:
        _, raw_vals = _fetch_waiting_rows_fast(db_id)
        auto_purge_old_waiting_phones(db_id, today_str=tdy, _raw_vals=raw_vals)
        df = _rows_to_df(raw_vals)
        if df.empty:
            snap_map[snap_key] = df
            return df
        sub = df[df["날짜"] == tdy].sort_values(["대기번호", "_sheet_row"]).reset_index(drop=True)
        snap_map[snap_key] = sub
        return sub
    except Exception as err:
        if "429" in str(err) or "quota" in str(err).lower():
            cached = snap_map.get(snap_key)
            if cached is not None:
                return cached.copy()
        raise


def get_active_waiting_count(db_id: str) -> int:
    """출퇴근기록부 배지용: 오늘 활성(대기중+호출중) 팀 수를 반환합니다."""
    if not db_id:
        return 0
    try:
        df = load_waiting_today(db_id, kst_today_str())
        if df.empty:
            return 0
        return int(df["상태"].isin(ACTIVE_STATUSES).sum())
    except Exception:
        return 0


def compute_ticket_position(df_today: pd.DataFrame, wait_id: str) -> tuple[dict | None, int, int]:
    """
    특정 대기ID의 (티켓 dict, 내 앞 대기 팀 수, 현재 전체 활성 팀 수)를 반환합니다.
    """
    clean_id = str(wait_id or "").split("~")[0].strip()
    if df_today.empty or not clean_id:
        return None, 0, 0
    active_df = df_today[df_today["상태"].isin(ACTIVE_STATUSES)]
    total_active = len(active_df)
    matched = df_today[df_today["대기ID"] == clean_id]
    if matched.empty:
        return None, 0, total_active
    ticket = matched.iloc[-1].to_dict()
    my_num = int(ticket.get("대기번호", 0) or 0)
    if ticket.get("상태") in ACTIVE_STATUSES:
        ahead = int((active_df["대기번호"] < my_num).sum())
    else:
        ahead = 0
    return ticket, ahead, total_active


def compute_recent_seating_signal(
    df_today: pd.DataFrame,
    today_str: str,
    now_dt: datetime.datetime | None = None,
) -> str:
    """오늘 실제 '입장완료' 시각을 바탕으로 손님 대기표에 표시할 정직한 실시간 회전 상태 문구를 생성합니다."""
    if df_today is None or df_today.empty or "상태" not in df_today.columns:
        return "식사 마치시는 테이블부터 순서대로 정성껏 상을 준비해 모십니다"

    seated_df = df_today[df_today["상태"] == STATUS_SEATED]
    seated_cnt = len(seated_df)
    if seated_cnt == 0:
        return "식사 마치시는 테이블부터 순서대로 정성껏 상을 준비해 모십니다"

    ref_now = now_dt or kst_now()
    valid_times = [str(v).strip() for v in seated_df.get("완료시각", []).tolist() if str(v).strip()]
    if valid_times:
        latest_hms = max(valid_times)
        mins = elapsed_minutes_since(today_str, latest_hms, ref_now)
        if mins <= 3:
            return "방금 전 앞 팀 입장 완료 · 순차적으로 상을 준비하고 있습니다"
        if mins <= 45:
            return f"{mins}분 전 앞 팀 입장 완료 · 순차적으로 자리가 나고 있습니다"
    return f"오늘 대기 {seated_cnt}팀 입장 완료 · 자리가 나는 대로 바로 안내해 드립니다"


def load_waiting_public_bundle_fast(
    db_id: str,
    store_name: str = "분당그릴",
    today_str: str | None = None,
) -> tuple[dict, pd.DataFrame]:
    """
    손님 대기표(lite_sync) 및 모바일 QR 접수 화면 전용 초고속 번들 로더:
    환경설정과 당일 웨이팅현황을 단일 values_batch_get(1회 왕복)으로 조회하여 콜드 로딩 지연을 절반으로 줄입니다.
    """
    tdy = today_str or kst_today_str()
    if not db_id:
        return {}, pd.DataFrame(columns=WAITING_HEADERS + ["_sheet_row"])
    snap_key = f"{db_id}:{tdy}"
    snap_map = _waiting_last_good_map()
    try:
        ss = get_cached_spreadsheet(db_id)
        batch_res = ss.values_batch_get(["'환경설정'!A:B", f"'{TAB_WAITING}'!A:M"])
        vrs = batch_res.get("valueRanges", [])
        cfg_rows = vrs[0].get("values", []) if len(vrs) > 0 else []
        wait_rows = vrs[1].get("values", []) if len(vrs) > 1 else []

        base_cfg = dict(load_store_settings(db_id, store_name))
        for r in cfg_rows[1:]:
            if len(r) >= 2 and str(r[0]).strip():
                base_cfg[str(r[0]).strip()] = str(r[1]).strip()

        auto_purge_old_waiting_phones(db_id, today_str=tdy, _raw_vals=wait_rows)
        df_all = _rows_to_df(wait_rows)
        if df_all.empty:
            sub = df_all
        else:
            sub = df_all[df_all["날짜"] == tdy].sort_values(["대기번호", "_sheet_row"]).reset_index(drop=True)
        snap_map[snap_key] = sub
        return base_cfg, sub
    except Exception:
        cfg_fallback = load_store_settings(db_id, store_name)
        df_fallback = load_waiting_today(db_id, tdy)
        return cfg_fallback, df_fallback


def sync_waiting_public_mirror(
    db_id: str,
    app_cfg: dict | None = None,
    _raw_vals: list | None = None,
    _df_tdy: pd.DataFrame | None = None,
) -> bool:
    """
    선택적 초경량 공개 캐시 시트(waiting_public_mirror_id)가 연결된 경우,
    연락처를 완전히 제거한 당일 비식별 대기 현황만 단일 원자적 values_update로 동기화하여
    빈 화면 깜빡임(clear 레이스) 없이 gviz CDN(0.15초) 조회를 지원합니다.
    """
    cfg = dict(app_cfg or {})
    if db_id and not cfg.get("waiting_time_notice"):
        try:
            live_cfg = load_store_settings(db_id, str(cfg.get("store_title") or "분당그릴"))
            cfg = {**live_cfg, **{k: v for k, v in cfg.items() if v}}
        except Exception:
            pass
    mirror_id = extract_spreadsheet_id(cfg.get("waiting_public_mirror_id", ""))
    if not db_id or not mirror_id or mirror_id == db_id:
        return False
    try:
        tdy = kst_today_str()
        if _df_tdy is not None:
            df_tdy = _df_tdy.sort_values(["대기번호", "_sheet_row"]).reset_index(drop=True) if not _df_tdy.empty else pd.DataFrame(columns=WAITING_HEADERS)
        else:
            if _raw_vals is None:
                _, raw_vals = _fetch_waiting_rows_fast(db_id)
            else:
                raw_vals = _raw_vals
            df_all = _rows_to_df(raw_vals)
            df_tdy = (
                df_all[df_all["날짜"] == tdy].sort_values(["대기번호", "_sheet_row"]).reset_index(drop=True)
                if not df_all.empty
                else pd.DataFrame(columns=WAITING_HEADERS)
            )
        store_title = str(cfg.get("store_title", "분당그릴") or "분당그릴").strip()
        store_phone = str(cfg.get("store_phone", "031-713-0342") or "031-713-0342").strip()
        wait_notice = str(cfg.get("waiting_time_notice", "") or DEFAULT_WAIT_TIME_NOTICE).strip()
        flow_sig = compute_recent_seating_signal(df_tdy, tdy, kst_now())

        out_rows = [[
            "wait_id", "date", "wait_num", "guest_name", "party_size", "baby_chair",
            "status", "reg_hm", "call_hm", "done_hm", "perk_short",
            "store_title", "store_phone", "wait_notice", "flow_signal",
        ]]
        for idx, r in df_tdy.iterrows():
            p_short, _ = parse_waiting_memo(str(r.get("비고", "") or ""))
            out_rows.append([
                str(r.get("대기ID", "")).strip(),
                tdy,
                str(int(r.get("대기번호", 0) or 0)),
                mask_guest_name_for_public(str(r.get("성함", "") or "")),
                str(int(r.get("인원수", 2) or 2)),
                "Y" if str(r.get("유아의자", "N")).strip().upper() == "Y" else "N",
                str(r.get("상태", "")).strip(),
                str(r.get("등록시각", ""))[:5],
                str(r.get("호출시각", ""))[:5],
                str(r.get("완료시각", ""))[:5],
                p_short,
                store_title if idx == 0 else "",
                store_phone if idx == 0 else "",
                wait_notice if idx == 0 else "",
                flow_sig if idx == 0 else "",
            ])
        if len(out_rows) == 1:
            out_rows.append([
                "__META__", tdy, "0", "", "0", "N", "META", "", "", "", "",
                store_title, store_phone, wait_notice, flow_sig,
            ])

        target_slots = max(120, len(out_rows) + 5)
        blank_row = [""] * 15
        padded_rows = out_rows + [blank_row for _ in range(target_slots - len(out_rows))]

        mss = get_cached_spreadsheet(mirror_id)
        mss.values_update(
            f"A1:O{target_slots}",
            params={"valueInputOption": "RAW"},
            body={"values": padded_rows},
        )
        return True
    except Exception:
        return False


def sync_waiting_public_mirror_async(
    db_id: str,
    app_cfg: dict | None = None,
    _raw_vals: list | None = None,
    _df_tdy: pd.DataFrame | None = None,
) -> None:
    """버튼 클릭 응답을 블로킹하지 않도록 백그라운드 데몬 스레드에서 공개 캐시 시트를 즉시 갱신합니다."""
    cfg = dict(app_cfg or {})
    if not extract_spreadsheet_id(cfg.get("waiting_public_mirror_id", "")):
        return
    raw_copy = [list(r) for r in _raw_vals] if _raw_vals is not None else None
    df_copy = _df_tdy.copy() if _df_tdy is not None else None
    threading.Thread(
        target=sync_waiting_public_mirror,
        kwargs={"db_id": db_id, "app_cfg": cfg, "_raw_vals": raw_copy, "_df_tdy": df_copy},
        daemon=True,
    ).start()


def register_waiting_entry(
    db_id: str,
    name: str,
    party_size: int,
    phone: str,
    baby_chair: bool = False,
    memo: str = "",
    source: str = "QR",
    perk_short: str = "",
    app_cfg: dict | None = None,
) -> tuple[dict, bool, int, int]:
    """
    신규 웨이팅을 등록합니다.
    - 같은 연락처로 이미 활성(대기중/호출중) 대기표가 있으면 중복 등록 대신 기존 대기표를 반환합니다.
    - 접수 시점에 '웨이팅 감사 서비스'가 켜져 있으면 '[약속:...]'을 해당 행에 스냅샷 기록하여
      이후 서비스를 OFF 하더라도 이미 약속된 손님을 놓치지 않도록 보장합니다.
    반환: (ticket_dict, is_existing, teams_ahead, total_active)
    """
    now_dt = kst_now()
    today_str = now_dt.strftime("%Y-%m-%d")
    hms_str = now_dt.strftime("%H:%M:%S")
    digits, formatted_phone = normalize_phone(phone)
    clean_name = str(name or "").strip()[:20]
    clean_party = max(1, min(30, int(party_size or 1)))

    eff_perk = str(perk_short or "").strip()
    if not eff_perk and app_cfg:
        _, eff_perk, _ = resolve_waiting_perk(app_cfg)
    eff_perk = eff_perk.replace("[", "").replace("]", "").strip()[:18]

    raw_note = _PERK_TAG_RE.sub("", str(memo or "")).strip()[:60]
    memo_parts = []
    if source == "수기" and "[현장]" not in raw_note:
        memo_parts.append("[현장]")
    if eff_perk:
        memo_parts.append(f"[약속:{eff_perk}]")
    if raw_note:
        memo_parts.append(raw_note)
    clean_memo = " ".join(memo_parts).strip()[:80]

    ss, raw_vals = _fetch_waiting_rows_fast(db_id)
    ws = _ensure_waiting_ws(ss)
    df_all = _rows_to_df(raw_vals)
    df_today = df_all[df_all["날짜"] == today_str].copy() if not df_all.empty else pd.DataFrame(columns=WAITING_HEADERS)

    # 동일 번호 중복 활성 대기 차단 -> 기존 대기표로 바로 안내
    if digits and not df_today.empty:
        active_today = df_today[df_today["상태"].isin(ACTIVE_STATUSES)]
        for _, r in active_today.iterrows():
            r_digits, _ = normalize_phone(r.get("연락처", ""))
            if r_digits and r_digits == digits:
                existing_ticket = r.to_dict()
                ahead = int((active_today["대기번호"] < int(existing_ticket["대기번호"])).sum())
                return existing_ticket, True, ahead, len(active_today)

    if df_today.empty:
        next_num = WAITING_START_NUM
    else:
        cur_max = int(df_today["대기번호"].max())
        next_num = (cur_max + 1) if cur_max >= WAITING_START_NUM else WAITING_START_NUM
    wait_id = f"W{now_dt.strftime('%y%m%d')}-{next_num:02d}-{uuid.uuid4().hex[:4].upper()}"
    row_vals = [
        wait_id,
        today_str,
        next_num,
        hms_str,
        clean_name,
        clean_party,
        "Y" if baby_chair else "N",
        formatted_phone,
        STATUS_WAITING,
        "",
        "",
        clean_memo,
        "접수문자 대기" if digits else "번호없음",
    ]
    ws.append_row(row_vals, value_input_option="RAW")
    _waiting_optimistic_map().pop(f"{db_id}:{today_str}", None)
    load_waiting_today.clear()
    if app_cfg and extract_spreadsheet_id(app_cfg.get("waiting_public_mirror_id", "")):
        sync_waiting_public_mirror(db_id, app_cfg=app_cfg, _raw_vals=(raw_vals + [row_vals]))

    active_before = int(df_today["상태"].isin(ACTIVE_STATUSES).sum()) if not df_today.empty else 0
    ticket = {col: row_vals[i] for i, col in enumerate(WAITING_HEADERS)}
    return ticket, False, active_before, active_before + 1


def update_waiting_status(
    db_id: str,
    wait_id: str,
    new_status: str,
    sms_note: str = "",
    app_cfg: dict | None = None,
    known_sheet_row: int | None = None,
    known_ticket: dict | None = None,
) -> dict | None:
    """
    대기ID로 정확한 시트 행을 찾아 상태·시각·문자상태를 갱신합니다.
    - known_sheet_row/known_ticket이 전달되고 해당 행의 대기ID가 일치하면 전체 시트 재다운로드 없이
      단일 batch_update로 초고속 처리합니다 (웨이팅 보드 호출·입장 버튼 지연 절반 단축).
    """
    clean_id = str(wait_id or "").split("~")[0].strip()
    if not db_id or not clean_id:
        return None
    now_hms = kst_now().strftime("%H:%M:%S")

    target_row_num: int | None = None
    target_row: dict | None = None
    fetched_raw_vals: list[list[str]] | None = None
    ss = get_cached_spreadsheet(db_id)

    if known_sheet_row and int(known_sheet_row) >= 2 and isinstance(known_ticket, dict):
        kr = int(known_sheet_row)
        try:
            id_chk = ss.values_get(f"'{TAB_WAITING}'!A{kr}").get("values", [])
            cur_cell_id = str(id_chk[0][0]).strip() if (id_chk and id_chk[0]) else ""
            if cur_cell_id == clean_id:
                target_row_num = kr
                target_row = {col: str(known_ticket.get(col, "")).strip() for col in WAITING_HEADERS}
        except Exception:
            target_row_num = None

    if target_row_num is None or target_row is None:
        ss, raw_vals = _fetch_waiting_rows_fast(db_id)
        fetched_raw_vals = [list(r) for r in raw_vals]
        for idx, row in enumerate(fetched_raw_vals[1:], start=2):
            rid = str(row[0]).strip() if len(row) > 0 else ""
            if rid == clean_id:
                target_row_num = idx
                padded = list(row[: len(WAITING_HEADERS)]) + [""] * max(0, len(WAITING_HEADERS) - len(row))
                target_row = {col: str(padded[i]).strip() for i, col in enumerate(WAITING_HEADERS)}
                break

    if target_row_num is None or target_row is None:
        return None

    updates = [{"range": f"'{TAB_WAITING}'!I{target_row_num}", "values": [[new_status]]}]
    if new_status == STATUS_CALLED:
        updates.append({"range": f"'{TAB_WAITING}'!J{target_row_num}", "values": [[now_hms]]})
        target_row["호출시각"] = now_hms
    elif new_status in (STATUS_SEATED, STATUS_NOSHOW, STATUS_CANCELLED):
        updates.append({"range": f"'{TAB_WAITING}'!K{target_row_num}", "values": [[now_hms]]})
        target_row["완료시각"] = now_hms
    if sms_note:
        updates.append({"range": f"'{TAB_WAITING}'!M{target_row_num}", "values": [[sms_note]]})
        target_row["문자상태"] = sms_note

    ss.values_batch_update({"valueInputOption": "RAW", "data": updates})
    target_row["상태"] = new_status
    load_waiting_today.clear()

    # 메모리 스냅샷 및 raw_vals 즉시 반영 -> 공개 캐시 미러 갱신 시 불필요한 시트 재조회 제거
    tdy = kst_today_str()
    snap_map = _waiting_last_good_map()
    snap_df = snap_map.get(f"{db_id}:{tdy}")
    updated_snap_df: pd.DataFrame | None = None
    if fetched_raw_vals is not None and 2 <= target_row_num <= len(fetched_raw_vals):
        padded_mut = list(fetched_raw_vals[target_row_num - 1][: len(WAITING_HEADERS)]) + [""] * max(
            0, len(WAITING_HEADERS) - len(fetched_raw_vals[target_row_num - 1])
        )
        for col_i, col_nm in enumerate(WAITING_HEADERS):
            padded_mut[col_i] = str(target_row.get(col_nm, ""))
        fetched_raw_vals[target_row_num - 1] = padded_mut
        df_mut = _rows_to_df(fetched_raw_vals)
        updated_snap_df = (
            df_mut[df_mut["날짜"] == tdy].sort_values(["대기번호", "_sheet_row"]).reset_index(drop=True)
            if not df_mut.empty
            else df_mut
        )
        snap_map[f"{db_id}:{tdy}"] = updated_snap_df
        _waiting_optimistic_map()[f"{db_id}:{tdy}"] = (time.monotonic(), updated_snap_df)
    elif snap_df is not None and not snap_df.empty and "대기ID" in snap_df.columns:
        mask = snap_df["대기ID"] == clean_id
        if mask.any():
            updated_snap_df = snap_df.copy()
            updated_snap_df.loc[mask, "상태"] = new_status
            if new_status == STATUS_CALLED:
                updated_snap_df.loc[mask, "호출시각"] = now_hms
            elif new_status in (STATUS_SEATED, STATUS_NOSHOW, STATUS_CANCELLED):
                updated_snap_df.loc[mask, "완료시각"] = now_hms
            if sms_note:
                updated_snap_df.loc[mask, "문자상태"] = sms_note
            snap_map[f"{db_id}:{tdy}"] = updated_snap_df
            _waiting_optimistic_map()[f"{db_id}:{tdy}"] = (time.monotonic(), updated_snap_df)

    if app_cfg and extract_spreadsheet_id(app_cfg.get("waiting_public_mirror_id", "")):
        sync_waiting_public_mirror_async(
            db_id,
            app_cfg=app_cfg,
            _raw_vals=fetched_raw_vals,
            _df_tdy=updated_snap_df,
        )
    return target_row


def enqueue_waiting_sms(
    db_id: str,
    store_name: str,
    event_type: str,
    ticket: dict,
    teams_ahead: int = 0,
    total_active: int = 0,
    store_phone: str = "031-713-0342",
    from_phone: str = "",
    ticket_url: str = "",
    notify_order_room: bool = False,
    notify_ops_room: bool = False,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    """
    집 미니PC 관제 허브(봇_명령큐: SEND_WAITING_SMS)를 통해 솔라피 알림톡(승인 후 ON) 또는 문자를 발송 요청합니다.
    event_type: 'registered' | 'called' | 'recalled'
    """
    should_notify_ops = bool(notify_ops_room or notify_order_room)
    digits, _ = normalize_phone(ticket.get("연락처", ""))
    num = int(ticket.get("대기번호", 0) or 0)
    name = str(ticket.get("성함", "") or "손님").strip()
    name_core = name[:-1].strip() if name.endswith("님") and len(name) > 1 else name
    name_with_nim = f"{name_core}님" if name_core else "손님"
    party = int(ticket.get("인원수", 1) or 1)
    baby = str(ticket.get("유아의자", "N")).strip().upper() == "Y"
    memo = str(ticket.get("비고", "") or "").strip()
    wait_id_str = str(ticket.get("대기ID", "")).split("~")[0].strip()
    wait_id_url_tok = encode_ticket_url_token(
        wait_id_str,
        ticket=ticket,
        teams_ahead=teams_ahead,
        app_cfg=app_cfg,
    )
    ahead_txt = "바로 다음 순서" if teams_ahead == 0 else f"앞 대기 {teams_ahead}팀"

    if event_type == "registered":
        link_line = f"\n실시간 순서 확인: {ticket_url}" if ticket_url else ""
        sms_text = (
            f"[{store_name}] 웨이팅 {num}번 접수 완료!\n"
            f"{name_with_nim} ({party}명) · {ahead_txt}\n"
            f"차례가 되면 문자로 안내드립니다.{link_line}"
        )
        subj = f"[{store_name}] 웨이팅 {num}번 접수 안내"
        ata_vars = {
            "#{store_name}": store_name,
            "#{wait_num}": str(num),
            "#{guest_name}": name_with_nim,
            "#{party_size}": str(party),
            "#{ahead_txt}": ahead_txt,
            "#{wait_id}": wait_id_url_tok,
        }
        tpl_key = "solapi_tpl_wait_reg"
    elif event_type == "recalled":
        sms_text = (
            f"[{store_name}] 웨이팅 {num}번({name_with_nim}) 입장 재호출!\n"
            f"곧 다음 순서로 넘어갈 예정입니다. 지금 바로 카운터로 와주세요. ({store_phone})"
        )
        subj = f"[{store_name}] 웨이팅 {num}번 재호출"
        ata_vars = {
            "#{store_name}": store_name,
            "#{wait_num}": str(num),
            "#{guest_name}": name_with_nim,
            "#{store_phone}": store_phone,
        }
        tpl_key = "solapi_tpl_wait_recall"
    else:
        sms_text = (
            f"[{store_name}] 웨이팅 {num}번({name_with_nim}) 지금 입장 차례입니다!\n"
            f"5분 내 매장 카운터로 와주세요. ({store_phone})"
        )
        subj = f"[{store_name}] 웨이팅 {num}번 입장 호출"
        ata_vars = {
            "#{store_name}": store_name,
            "#{wait_num}": str(num),
            "#{guest_name}": name_with_nim,
            "#{store_phone}": store_phone,
        }
        tpl_key = "solapi_tpl_wait_call"

    if not is_valid_mobile_digits(digits) and not should_notify_ops:
        return False, "유효한 휴대폰 번호 없음"

    cfg = app_cfg or {}
    ata_enabled = str(cfg.get("waiting_alimtalk_enabled", "TRUE")).strip().upper() != "FALSE"
    pf_id = str(cfg.get("solapi_kakao_pfid", "") or "").strip()
    template_id = str(cfg.get(tpl_key, "") or "").strip()

    payload = {
        "db_id": db_id,
        "store_name": store_name,
        "event_type": event_type,
        "wait_id": wait_id_str,
        "wait_num": num,
        "name": name,
        "party_size": party,
        "baby_chair": baby,
        "memo": memo,
        "to_phone": digits if is_valid_mobile_digits(digits) else "",
        "from_phone": str(from_phone or "").strip(),
        "subject": subj,
        "sms_text": sms_text,
        "alimtalk_enabled": bool(ata_enabled and pf_id and template_id),
        "pf_id": pf_id,
        "template_id": template_id,
        "variables": ata_vars,
        "notify_ops_room": should_notify_ops,
        "total_active": int(total_active or 0),
    }

    try:
        cmd_id, _ = enqueue_bot_command(
            db_id=db_id,
            target_bot_id=AGENT_BOT_ID,
            command_type="SEND_WAITING_SMS",
            params=json.dumps(payload, ensure_ascii=False),
            requester=f"웨이팅({event_type})",
            write_log=False,
            skip_dedup=True,
        )
        return True, cmd_id
    except Exception as e:
        return False, str(e)


@st.cache_data(ttl=3600, show_spinner=False)
def load_seal_logo_b64() -> str:
    """모바일 QR·대기표 경량 로딩용: 인장 로고(logo-seal.png)만 빠르게 인코딩합니다."""
    seal_p = Path(__file__).resolve().parent / "docs" / "img" / "logo-seal.png"
    if not seal_p.exists():
        return ""
    raw = seal_p.read_bytes()
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            im.thumbnail((110, 110), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            im.save(out, format="PNG", optimize=True)
            raw = out.getvalue()
    except Exception:
        pass
    return base64.b64encode(raw).decode("ascii")


@st.cache_data(ttl=3600, show_spinner=False)
def load_brand_logos_b64() -> tuple[str, str]:
    """공식 홈페이지(docs/img/)의 분당그릴 풀로고와 인장 로고를 최적화된 PNG base64로 반환합니다."""
    base_dir = Path(__file__).resolve().parent / "docs" / "img"
    full_p = base_dir / "logo-full.png"
    seal_p = base_dir / "logo-seal.png"

    def _encode_resized(p: Path, max_dim: int) -> str:
        if not p.exists():
            return ""
        raw = p.read_bytes()
        try:
            from PIL import Image

            with Image.open(io.BytesIO(raw)) as im:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                im.save(out, format="PNG", optimize=True)
                raw = out.getvalue()
        except Exception:
            pass
        return base64.b64encode(raw).decode("ascii")

    return _encode_resized(full_p, 260), _encode_resized(seal_p, 110)


@st.cache_data(ttl=3600, show_spinner=False)
def make_qr_png_bytes(url: str) -> bytes:
    """QR 코드 PNG 바이트를 생성합니다 (qrcode 우선, 미설치 시 외부 QR API 폴백)."""
    clean_url = str(url or BRAND_WAITING_URL).strip()
    try:
        import qrcode

        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=12,
            border=3,
        )
        qr.add_data(clean_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#1C1A17", back_color="#FFFFFF")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        pass

    try:
        api_url = (
            "https://api.qrserver.com/v1/create-qr-code/"
            f"?size=480x480&margin=16&ecc=M&format=png&data={quote(clean_url, safe='')}"
        )
        r = requests.get(api_url, timeout=8)
        if r.status_code == 200 and r.content:
            return r.content
    except Exception:
        pass
    return b""


def build_a4_qr_poster_html(
    store_title: str,
    qr_url: str,
    store_phone: str = "031-713-0342",
    subtitle: str = "공식 한돈인증점 · 참숯 숙성구이 전문점",
    qr_png_bytes: bytes = b"",
    wait_notice: str = DEFAULT_WAIT_TIME_NOTICE,
) -> str:
    """매장 입구 코팅/스탠드용 A4 인쇄 HTML 안내판 (bdgrill.kr 한지 에디토리얼 톤 + 공식 로고)."""
    s_title = html.escape(store_title or "분당그릴")
    s_sub = html.escape(subtitle or "")
    s_url = html.escape((qr_url or BRAND_WAITING_URL).replace("https://", "").replace("http://", ""))
    s_phone = html.escape(store_phone or "")
    s_notice = html.escape((wait_notice or DEFAULT_WAIT_TIME_NOTICE).strip())

    logo_full_b64, _ = load_brand_logos_b64()
    logo_tag = (
        f'<img src="data:image/png;base64,{logo_full_b64}" alt="{s_title}" class="brand-logo" />'
        if logo_full_b64
        else f'<h1 class="brand-title">{s_title}</h1>'
    )

    if qr_png_bytes:
        b64 = base64.b64encode(qr_png_bytes).decode("ascii")
        qr_img_tag = f'<img src="data:image/png;base64,{b64}" alt="웨이팅 QR 코드" class="qr-img" />'
    else:
        fallback_src = (
            "https://api.qrserver.com/v1/create-qr-code/"
            f"?size=480x480&margin=16&ecc=M&format=png&data={quote(qr_url, safe='')}"
        )
        qr_img_tag = f'<img src="{fallback_src}" alt="웨이팅 QR 코드" class="qr-img" />'

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{s_title} 입구 웨이팅 QR 안내판 (A4)</title>
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@500;600;700&display=swap" rel="stylesheet" />
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />
<style>
  @page {{ size: A4 portrait; margin: 0; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    padding: 0;
    background: #E4DDD2;
    font-family: 'Pretendard Variable', 'Pretendard', 'Malgun Gothic', sans-serif;
    color: #1C1A17;
    word-break: keep-all;
  }}
  .print-bar {{
    position: sticky;
    top: 0;
    z-index: 20;
    background: #1C1A17;
    color: #FAF8F4;
    padding: 12px 22px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    font-size: 14px;
  }}
  .print-btn {{
    background: #A32920;
    color: #FFFFFF;
    border: none;
    border-radius: 3px;
    padding: 10px 20px;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
  }}
  .sheet {{
    width: 210mm;
    min-height: 297mm;
    margin: 16px auto;
    background: #FAF8F4;
    padding: 20mm 18mm 18mm 18mm;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-between;
    border: 1px solid #CFC5B6;
  }}
  .top-head {{
    width: 100%;
    text-align: center;
    padding-bottom: 16px;
    border-bottom: 1.5px solid #1C1A17;
  }}
  .brand-logo {{
    height: 36mm;
    width: auto;
    margin: 0 auto 8px auto;
    display: block;
  }}
  .brand-title {{
    font-family: 'Noto Serif KR', serif;
    font-size: 36px;
    font-weight: 700;
    margin: 0 0 6px 0;
  }}
  .brand-sub {{
    font-size: 13px;
    letter-spacing: 0.14em;
    color: #7A7369;
    font-weight: 600;
  }}
  .headline {{
    text-align: center;
    margin-top: 14px;
  }}
  .eyebrow {{
    font-size: 12px;
    letter-spacing: 0.18em;
    color: #A32920;
    font-weight: 700;
    margin-bottom: 8px;
  }}
  .headline h2 {{
    font-family: 'Noto Serif KR', serif;
    font-size: 30px;
    font-weight: 700;
    margin: 0 0 8px 0;
    color: #1C1A17;
    letter-spacing: -0.02em;
  }}
  .headline p {{
    font-size: 15.5px;
    color: #4A453E;
    margin: 0;
    font-weight: 500;
  }}
  .qr-card {{
    margin: 16px 0;
    padding: 22px 26px 18px 26px;
    border: 1.5px solid #1C1A17;
    background: #FFFFFF;
    text-align: center;
  }}
  .qr-img {{
    width: 74mm;
    height: 74mm;
    display: block;
    margin: 0 auto;
  }}
  .qr-url {{
    margin-top: 12px;
    font-size: 15px;
    font-weight: 700;
    color: #A32920;
    letter-spacing: 0.02em;
  }}
  .steps {{
    width: 100%;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    border-top: 1.5px solid #1C1A17;
    border-bottom: 1px solid #CFC5B6;
    background: #F2EEE6;
  }}
  .step {{
    padding: 16px 14px;
    text-align: center;
    border-right: 1px solid #CFC5B6;
  }}
  .step:last-child {{ border-right: none; }}
  .step-num {{
    font-family: 'Noto Serif KR', serif;
    font-size: 13px;
    color: #A32920;
    font-weight: 700;
    letter-spacing: 0.1em;
    margin-bottom: 6px;
  }}
  .step-title {{
    font-family: 'Noto Serif KR', serif;
    font-size: 16.5px;
    font-weight: 700;
    color: #1C1A17;
    margin-bottom: 4px;
  }}
  .step-desc {{
    font-size: 13px;
    color: #4A453E;
    line-height: 1.45;
  }}
  .footer-note {{
    width: 100%;
    padding: 12px 16px;
    background: #FFFFFF;
    border: 1px solid #CFC5B6;
    border-left: 4px solid #A32920;
    text-align: left;
    font-size: 13.5px;
    color: #1C1A17;
    line-height: 1.65;
    font-weight: 500;
  }}
  @media print {{
    body {{ background: #FAF8F4; }}
    .no-print {{ display: none !important; }}
    .sheet {{ margin: 0; border: none; width: 210mm; height: 297mm; }}
  }}
</style>
</head>
<body>
  <div class="print-bar no-print">
    <div><strong>{s_title} 입구 웨이팅 QR 안내판</strong> · 인쇄 설정에서 <b>배경 그래픽 체크</b> 후 A4로 출력하세요.</div>
    <button class="print-btn" onclick="window.print()">A4 인쇄하기</button>
  </div>
  <div class="sheet">
    <div class="top-head">
      {logo_tag}
      <div class="brand-sub">{s_sub}</div>
    </div>

    <div class="headline">
      <div class="eyebrow">MOBILE WAITING</div>
      <h2>모바일 웨이팅 등록 안내</h2>
      <p>별도 앱 설치 없이 휴대폰 카메라로 QR 코드를 비춰주세요</p>
    </div>

    <div class="qr-card">
      {qr_img_tag}
      <div class="qr-url">{s_url}</div>
    </div>

    <div class="steps">
      <div class="step">
        <div class="step-num">STEP 01</div>
        <div class="step-title">QR 코드 스캔</div>
        <div class="step-desc">휴대폰 기본 카메라로<br/>위 코드를 비춰주세요</div>
      </div>
      <div class="step">
        <div class="step-num">STEP 02</div>
        <div class="step-title">인원 · 연락처 입력</div>
        <div class="step-desc">2인 이상 방문 인원과<br/>연락처를 입력해 주세요</div>
      </div>
      <div class="step">
        <div class="step-num">STEP 03</div>
        <div class="step-title">호출 문자 수신</div>
        <div class="step-desc">자리가 준비되는 즉시<br/>문자로 모시겠습니다</div>
      </div>
    </div>

    <div class="footer-note">
      {s_notice}<br/>
      호출 문자 수신 후 <b>5분 이내</b> 미입장 시 다음 순서로 넘어갈 수 있습니다. (문의 {s_phone} · 연락처 당일 자동 파기)
    </div>
  </div>
</body>
</html>
"""
