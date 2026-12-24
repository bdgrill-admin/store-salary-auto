"""
================================================================================
[파일명] views/attendance.py
[역할] 매장 직원 및 매니저 공용 '일일 출퇴근기록부 및 월별 근무시간 조회' 페이지
================================================================================
"""

import html
import re
import datetime
import pandas as pd
import streamlit as st
from store_registry import (
    load_all_stores,
    load_store_settings,
    get_gspread_client,
    dispatch_telegram_alert,
)
from ui_styles import apply_base_theme, render_section_banner
from waiting_utils import get_active_waiting_count

STORES = load_all_stores()
KST = datetime.timezone(datetime.timedelta(hours=9))
SHIFT_OPTIONS = ["평일", "주말(점심)", "주말(저녁)", "기타"]
EMP_PLACEHOLDER = "이름 선택"
REG_CHANGE_TYPES = ["➕ 추가출근", "➖ 기타휴무", "🔄 대체휴무"]
REG_UNIT_MODES = ["일 단위", "시간 단위"]


def parse_reg_unit_mode_and_qty(unit_str: str, memo_str: str = "") -> tuple:
    u = str(unit_str or "").strip()
    m = str(memo_str or "").strip()
    if "시간" in u:
        m_hr = re.search(r"(\d+(?:\.\d+)?)\s*시간", u)
        if not m_hr and m:
            m_hr = re.search(r"(\d+(?:\.\d+)?)\s*시간", m)
        qty = float(m_hr.group(1)) if m_hr else 4.0
        return "시간 단위", max(0.5, qty)
    m_day = re.search(r"(\d+(?:\.\d+)?)", u)
    qty = float(m_day.group(1)) if m_day else 1.0
    return "일 단위", max(0.5, qty)


def kst_now() -> datetime.datetime:
    return datetime.datetime.now(KST)


def kst_today() -> datetime.date:
    return kst_now().date()


def apply_clean_style():
    apply_base_theme(max_width=1380)
    st.markdown(
        """
        <style>
        input[type="password"] {
            font-size: 1.35rem !important;
            letter-spacing: 0.2em !important;
            font-weight: 800 !important;
            line-height: 1.2 !important;
        }
        input[type="password"]::placeholder {
            font-size: 0.88rem !important;
            letter-spacing: normal !important;
            font-weight: 500 !important;
        }
        /* 상단 퀵 팝업 버튼 상태별 강조 색상 */
        .st-key-qbtn_pay_alert button {
            background-color: #059669 !important;
            color: #FFFFFF !important;
            border: 2px solid #047857 !important;
            box-shadow: 0 2px 10px rgba(5, 150, 105, 0.32) !important;
        }
        .st-key-qbtn_pay_alert button:hover {
            background-color: #047857 !important;
            color: #FFFFFF !important;
        }
        .st-key-qbtn_health_alert button {
            background-color: #DC2626 !important;
            color: #FFFFFF !important;
            border: 2px solid #B91C1C !important;
            box-shadow: 0 2px 10px rgba(220, 38, 38, 0.30) !important;
        }
        .st-key-qbtn_health_alert button:hover {
            background-color: #B91C1C !important;
            color: #FFFFFF !important;
        }
        .st-key-qbtn_mgr_alert button {
            background-color: #D97706 !important;
            color: #FFFFFF !important;
            border: 2px solid #B45309 !important;
            box-shadow: 0 2px 10px rgba(217, 119, 6, 0.30) !important;
        }
        .st-key-qbtn_mgr_alert button:hover {
            background-color: #B45309 !important;
            color: #FFFFFF !important;
        }
        .st-key-qbtn_pay_idle button,
        .st-key-qbtn_health_idle button,
        .st-key-qbtn_mgr_idle button {
            background-color: #F8FAFC !important;
            color: #475569 !important;
            border: 1.5px solid #CBD5E1 !important;
        }
        .st-key-qbtn_pay_idle button:hover,
        .st-key-qbtn_health_idle button:hover,
        .st-key-qbtn_mgr_idle button:hover {
            background-color: #F1F5F9 !important;
            color: #0F172A !important;
            border-color: #94A3B8 !important;
        }
        /* 출퇴근기록부 상단 타이틀·날짜·요일·매장·새로고침 반응형 간격 보정 */
        .st-key-att_top_header {
            padding-top: 8px !important;
            margin-bottom: 0.35rem !important;
        }
        .st-key-att_top_header div[data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            align-items: center !important;
            gap: 0.65rem !important;
        }
        .st-key-att_top_header div[data-testid="column"],
        .st-key-att_top_header div[data-testid="stColumn"] {
            display: flex !important;
            align-items: center !important;
        }
        .st-key-att_top_header div[data-testid="column"] > div,
        .st-key-att_top_header div[data-testid="stColumn"] > div {
            width: 100% !important;
        }
        .st-key-att_top_header [data-testid="stMarkdownContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        .st-key-att_top_header [data-testid="stMarkdownContainer"] p {
            margin: 0 !important;
            line-height: 1 !important;
        }
        .st-key-att_top_header [data-testid="stDateInput"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        .st-key-att_top_header [data-testid="stDateInput"] > div {
            margin-top: 0 !important;
        }
        .st-key-att_top_header div[data-baseweb="input"] {
            height: 38px !important;
            min-height: 38px !important;
        }
        .st-key-att_top_header div[data-baseweb="select"] > div {
            min-height: 38px !important;
            height: 38px !important;
        }
        .st-key-att_top_header button {
            min-height: 38px !important;
            height: 38px !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
        }
        .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(1) {
            flex: 0 0 auto !important;
            width: auto !important;
            min-width: fit-content !important;
            padding-right: 0.35rem !important;
        }
        .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(2) {
            flex: 0 1 180px !important;
            min-width: 155px !important;
            max-width: 195px !important;
        }
        .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(3) {
            flex: 0 0 auto !important;
            width: auto !important;
            min-width: fit-content !important;
            margin-right: auto !important;
        }
        .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(4) {
            flex: 0 1 190px !important;
            min-width: 140px !important;
            max-width: 220px !important;
        }
        .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(5) {
            flex: 0 0 110px !important;
            min-width: 96px !important;
            max-width: 130px !important;
        }
        @media (max-width: 640px) {
            .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(1) {
                flex: 1 1 100% !important;
                width: 100% !important;
            }
            .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(2) {
                flex: 1 1 58% !important;
                max-width: none !important;
            }
            .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(3) {
                flex: 0 0 auto !important;
                margin-right: 0 !important;
            }
            .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(4) {
                flex: 1 1 55% !important;
                max-width: none !important;
            }
            .st-key-att_top_header div[data-testid="stHorizontalBlock"] > div:nth-child(5) {
                flex: 0 0 96px !important;
            }
        }
        /* 매니저 팝업 체크박스 시간 가시성 강화 */
        div[data-testid="stDialog"] [data-testid="stCheckbox"] label p {
            font-size: 1.02rem !important;
            line-height: 1.65 !important;
        }
        /* 출퇴근기록부 한눈에 보기 컴팩트 수직 간격 */
        .block-container,
        div[data-testid="stMainBlockContainer"] {
            padding-top: 1.5rem !important;
            padding-bottom: 1.8rem !important;
        }
        .sec-banner {
            margin: 0.65rem 0 0.42rem 0 !important;
            padding: 0.48rem 0.85rem !important;
        }
        .att-status-pill {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.4rem;
            border-radius: 8px;
            padding: 0.42rem 0.78rem;
            margin: 0.25rem 0 0.45rem 0;
            font-size: 0.86rem;
            font-weight: 700;
            line-height: 1.4;
        }
        .att-kpi-grid {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin: 0.25rem 0 0.55rem 0;
        }
        .att-kpi-box {
            flex: 1 1 115px;
            background: #F8FAFC;
            border: 1px solid #E2E8F0;
            border-radius: 9px;
            padding: 0.52rem 0.75rem;
        }
        .att-kpi-lbl {
            font-size: 0.76rem;
            font-weight: 700;
            color: #64748B;
        }
        .att-kpi-val {
            font-size: 1.08rem;
            font-weight: 800;
            color: #0F172A;
            margin-top: 2px;
        }
        /* 실시간 계좌입금 · 지역화폐 전광판 (슬림 대기 바 + 활성 카드) */
        @keyframes payLivePulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.35; transform: scale(0.82); }
        }
        .st-key-pay_ticker_slim {
            background: #F8FAFC !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 10px !important;
            padding: 0.34rem 0.68rem !important;
            margin: 0.05rem 0 0.35rem 0 !important;
        }
        .st-key-pay_ticker_box {
            background: #FFFFFF !important;
            border: 1.5px solid #CBD5E1 !important;
            border-radius: 12px !important;
            padding: 0.52rem 0.78rem 0.62rem 0.78rem !important;
            margin: 0.05rem 0 0.45rem 0 !important;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04) !important;
        }
        .st-key-pay_ticker_slim div[data-testid="stHorizontalBlock"],
        .st-key-pay_ticker_box div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.42rem !important;
        }
        .st-key-pay_ticker_slim div[data-testid="column"],
        .st-key-pay_ticker_slim div[data-testid="stColumn"],
        .st-key-pay_ticker_box div[data-testid="column"],
        .st-key-pay_ticker_box div[data-testid="stColumn"] {
            display: flex !important;
            align-items: center !important;
        }
        .st-key-pay_ticker_slim div[data-testid="column"] > div,
        .st-key-pay_ticker_slim div[data-testid="stColumn"] > div,
        .st-key-pay_ticker_box div[data-testid="column"] > div,
        .st-key-pay_ticker_box div[data-testid="stColumn"] > div {
            width: 100% !important;
        }
        .st-key-pay_ticker_slim [data-testid="stMarkdownContainer"],
        .st-key-pay_ticker_box [data-testid="stMarkdownContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
            min-height: 0 !important;
        }
        .st-key-pay_ticker_slim [data-testid="stMarkdownContainer"] p,
        .st-key-pay_ticker_box [data-testid="stMarkdownContainer"] p {
            margin: 0 !important;
            line-height: 1.35 !important;
        }
        @media (max-width: 640px) {
            .st-key-pay_ticker_slim,
            .st-key-pay_ticker_box {
                padding: 0.5rem 0.65rem !important;
            }
            .st-key-pay_ticker_slim div[data-testid="stHorizontalBlock"],
            .st-key-pay_ticker_box div[data-testid="stHorizontalBlock"] {
                flex-wrap: wrap !important;
                row-gap: 0.45rem !important;
                column-gap: 0.35rem !important;
            }
            .st-key-pay_ticker_slim div[data-testid="stHorizontalBlock"] > div:first-child,
            .st-key-pay_ticker_box div[data-testid="stHorizontalBlock"] > div:first-child {
                flex: 1 1 100% !important;
                min-width: 100% !important;
                width: 100% !important;
                margin-bottom: 0.1rem !important;
            }
            .st-key-pay_ticker_slim div[data-testid="stHorizontalBlock"] > div:not(:first-child),
            .st-key-pay_ticker_box div[data-testid="stHorizontalBlock"] > div:not(:first-child) {
                flex: 1 1 0 !important;
                min-width: 0 !important;
                width: auto !important;
            }
            .st-key-pay_ticker_slim button,
            .st-key-pay_ticker_box button {
                padding: 0 0.35rem !important;
                font-size: 0.78rem !important;
                white-space: nowrap !important;
            }
        }
        .st-key-pay_ticker_slim button,
        .st-key-pay_ticker_box button {
            min-height: 32px !important;
            height: 32px !important;
            padding: 0 0.6rem !important;
            font-size: 0.81rem !important;
            font-weight: 700 !important;
            border-radius: 8px !important;
        }
        .st-key-pay_ticker_slim button[kind="secondary"],
        .st-key-pay_ticker_box button[kind="secondary"] {
            background-color: #FFFFFF !important;
            color: #475569 !important;
            border: 1px solid #CBD5E1 !important;
        }
        .st-key-pay_ticker_slim button[kind="secondary"]:hover,
        .st-key-pay_ticker_box button[kind="secondary"]:hover {
            background-color: #F1F5F9 !important;
            color: #0F172A !important;
            border-color: #94A3B8 !important;
        }
        .st-key-pay_ticker_box button[kind="primary"] {
            background-color: #059669 !important;
            border: 1.5px solid #047857 !important;
            color: #FFFFFF !important;
            font-weight: 800 !important;
            box-shadow: 0 2px 6px rgba(5, 150, 105, 0.25) !important;
        }
        .st-key-pay_ticker_box button[kind="primary"]:hover {
            background-color: #047857 !important;
        }
        .st-key-pay_ticker_slim .st-key-qbtn_health_alert button,
        .st-key-pay_ticker_box .st-key-qbtn_health_alert button {
            background-color: #DC2626 !important;
            color: #FFFFFF !important;
            border: 1.5px solid #B91C1C !important;
        }
        .st-key-pay_ticker_slim .st-key-qbtn_mgr_alert button,
        .st-key-pay_ticker_box .st-key-qbtn_mgr_alert button {
            background-color: #D97706 !important;
            color: #FFFFFF !important;
            border: 1.5px solid #B45309 !important;
        }
        .pay-live-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 999px;
            background: #10B981;
            box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.20);
            animation: payLivePulse 1.8s ease-in-out infinite;
            flex-shrink: 0;
        }
        .pay-ticker-head {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 6px 9px;
            line-height: 1.25;
            min-height: 32px;
            padding: 0;
        }
        .pay-ticker-title {
            font-size: 0.88rem;
            font-weight: 800;
            color: #1E293B;
            letter-spacing: -0.01em;
        }
        .pay-ticker-meta {
            font-size: 0.78rem;
            font-weight: 600;
            color: #64748B;
        }
        .pay-pill {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            font-size: 0.77rem;
            font-weight: 800;
            padding: 2px 8px;
            border-radius: 999px;
            white-space: nowrap;
        }
        .pay-pill-bank {
            background: #EFF6FF;
            color: #1D4ED8;
            border: 1px solid #93C5FD;
        }
        .pay-pill-chak {
            background: #ECFDF5;
            color: #047857;
            border: 1px solid #6EE7B7;
        }
        .pay-pill-alert {
            background: #FEF2F2;
            color: #DC2626;
            border: 1px solid #FCA5A5;
        }
        .pay-pill-ok {
            background: #F1F5F9;
            color: #475569;
            border: 1px solid #CBD5E1;
        }
        .pay-ticker-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(192px, 1fr));
            gap: 8px;
            margin-top: 0.1rem;
        }
        .pay-card {
            border-radius: 10px;
            padding: 0.52rem 0.72rem;
            display: flex;
            flex-direction: column;
            gap: 3px;
        }
        .pay-card-bank {
            background: #EFF6FF;
            border: 2px solid #3B82F6;
        }
        .pay-card-bank.pay-card-done {
            background: #F8FAFC;
            border: 1px solid #BFDBFE;
            opacity: 0.75;
        }
        .pay-card-chak {
            background: #ECFDF5;
            border: 2px solid #10B981;
        }
        .pay-card-chak.pay-card-done {
            background: #F8FAFC;
            border: 1px solid #A7F3D0;
            opacity: 0.75;
        }
        .pay-card-cancel {
            background: #FEF2F2;
            border: 2px solid #EF4444;
        }
        .pay-card-cancel.pay-card-done {
            background: #FFF5F5;
            border: 1px solid #FECACA;
            opacity: 0.75;
        }
        .pay-card-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px;
        }
        .pay-card-tag {
            font-size: 0.72rem;
            font-weight: 800;
            padding: 1px 7px;
            border-radius: 999px;
            white-space: nowrap;
        }
        .pay-tag-bank { background: #DBEAFE; color: #1D4ED8; }
        .pay-tag-chak { background: #D1FAE5; color: #047857; }
        .pay-tag-cancel { background: #FEE2E2; color: #B91C1C; }
        .pay-badge-new {
            font-size: 0.71rem;
            font-weight: 800;
            color: #DC2626;
            white-space: nowrap;
        }
        .pay-badge-done {
            font-size: 0.71rem;
            font-weight: 700;
            color: #64748B;
            white-space: nowrap;
        }
        .pay-card-amt {
            font-size: 1.22rem;
            font-weight: 900;
            letter-spacing: -0.02em;
            line-height: 1.25;
            margin-top: 1px;
        }
        .pay-amt-bank { color: #1E3A8A; }
        .pay-amt-chak { color: #065F46; }
        .pay-amt-cancel { color: #991B1B; }
        .pay-card-foot {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px;
            font-size: 0.78rem;
            color: #334155;
            font-weight: 600;
        }
        .pay-card-payer {
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            min-width: 0;
        }
        .pay-card-time {
            color: #64748B;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
            flex-shrink: 0;
        }
        .pay-ticker-more {
            margin-top: 0.32rem;
            font-size: 0.74rem;
            font-weight: 600;
            color: #64748B;
            text-align: right;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


apply_clean_style()


def get_payroll_period(ref_date: datetime.date, start_day: int = 5):
    if ref_date.day >= start_day:
        m_start = ref_date.replace(day=start_day)
        if ref_date.month == 12:
            next_m = ref_date.replace(year=ref_date.year + 1, month=1, day=start_day)
        else:
            next_m = ref_date.replace(month=ref_date.month + 1, day=start_day)
        m_end = next_m - datetime.timedelta(days=1)
    else:
        if ref_date.month == 1:
            m_start = ref_date.replace(year=ref_date.year - 1, month=12, day=start_day)
        else:
            m_start = ref_date.replace(month=ref_date.month - 1, day=start_day)
        m_end = ref_date.replace(day=start_day) - datetime.timedelta(days=1)
    return m_start, m_end


def get_recent_payroll_months(base_date: datetime.date, start_day: int = 5, count: int = 6):
    options = {}
    cur_start, cur_end = get_payroll_period(base_date, start_day)
    for i in range(count):
        tag = "이번 정산월" if i == 0 else f"{i}개월 전"
        label = f"{cur_start.strftime('%Y년 %m월분')} ({cur_start.strftime('%m/%d')}~{cur_end.strftime('%m/%d')}) · {tag}"
        options[label] = (cur_start, cur_end)
        prev_ref = cur_start - datetime.timedelta(days=1)
        cur_start, cur_end = get_payroll_period(prev_ref, start_day)
    return options


def mins_to_hm(total_mins: int) -> str:
    return f"{total_mins // 60:02d}:{total_mins % 60:02d}"


def hm_to_mins(hm_val, dec_fallback: float = 0.0) -> int:
    if hm_val is not None and not pd.isna(hm_val):
        s = str(hm_val).strip()
        if ":" in s:
            parts = s.split(":")
            try:
                return int(parts[0]) * 60 + int(parts[1])
            except ValueError:
                pass
        m_kor = re.search(r"(?:(\d+)\s*시간)?\s*(?:(\d+)\s*분)?", s)
        if m_kor and (m_kor.group(1) or m_kor.group(2)):
            return int(m_kor.group(1) or 0) * 60 + int(m_kor.group(2) or 0)
    try:
        return int(round(float(dec_fallback) * 60))
    except (ValueError, TypeError):
        return 0


def mins_to_korean(total_mins: int) -> str:
    return f"{total_mins // 60}시간 {total_mins % 60}분"


def format_date_with_weekday(d_str: str) -> str:
    weekdays_short = ["월", "화", "수", "목", "금", "토", "일"]
    try:
        dt = datetime.datetime.strptime(str(d_str).strip(), "%Y-%m-%d").date()
        return f"{dt.strftime('%m-%d')} ({weekdays_short[dt.weekday()]})"
    except Exception:
        return str(d_str)[5:] if len(str(d_str)) >= 10 else str(d_str)


def send_telegram_notice(app_cfg: dict, store_key: str, text: str):
    """정규직 특근·휴무 등록/수정/삭제 시 설정된 수신 대상(대표/매니저/모두)에게 텔레그램 알림을 발송합니다."""
    dispatch_telegram_alert(app_cfg, "tg_target_reg_change", text, default_target="대표")


@st.cache_data(ttl=20, show_spinner="근태 데이터를 불러오는 중...")
def load_db_sheets(db_id: str):
    gc = get_gspread_client()
    ss = gc.open_by_key(db_id)
    titles = [s.title.strip() for s in ss.worksheets()]

    target_tabs = [t for t in ["파트타임", "정규직", "통합근태DB", "주간스케줄"] if t in titles]
    values_map = {}
    if target_tabs:
        res = ss.values_batch_get([f"'{t}'!A:Z" for t in target_tabs])
        for tab_name, vr in zip(target_tabs, res.get("valueRanges", [])):
            values_map[tab_name] = vr.get("values", [])

    def parse_rows(rows: list, with_row_num: bool = False):
        out = []
        if len(rows) >= 2:
            headers = [c.strip() for c in rows[0]]
            for idx, r in enumerate(rows[1:], start=2):
                row_d = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
                if any(row_d.values()):
                    if with_row_num:
                        row_d["_sheet_row"] = idx
                    out.append(row_d)
        return pd.DataFrame(out)

    df_emp = parse_rows(values_map.get("파트타임", []))
    df_reg = parse_rows(values_map.get("정규직", []))
    df_att = parse_rows(values_map.get("통합근태DB", []), with_row_num=True)
    if not df_att.empty:
        df_att = df_att[(df_att["날짜"] != "") & (df_att["이름"] != "")].copy()
    df_sched = parse_rows(values_map.get("주간스케줄", []))

    return df_emp, df_reg, df_att, df_sched


@st.cache_data(ttl=60, show_spinner=False)
def load_regular_changes(db_id: str) -> pd.DataFrame:
    gc = get_gspread_client()
    ss = gc.open_by_key(db_id)
    rows = []
    try:
        rows = ss.values_get("'정규직근태변동'!A:Z").get("values", [])
    except Exception:
        try:
            rows = ss.values_get("'정직원근태변동'!A:Z").get("values", [])
        except Exception:
            return pd.DataFrame()
    if len(rows) < 2:
        return pd.DataFrame()
    headers = [c.strip() for c in rows[0]]
    out = []
    for idx, r in enumerate(rows[1:], start=2):
        row_d = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
        if any(row_d.values()):
            row_d["_sheet_row"] = idx
            out.append(row_d)
    return pd.DataFrame(out)


def _get_or_create_reg_change_ws(db_id: str):
    gc = get_gspread_client()
    ss = gc.open_by_key(db_id)
    titles = [s.title.strip() for s in ss.worksheets()]
    if "정규직근태변동" in titles:
        return ss.worksheet("정규직근태변동")
    if "정직원근태변동" in titles:
        ws = ss.worksheet("정직원근태변동")
        ws.update_title("정규직근태변동")
        return ws
    ws = ss.add_worksheet(title="정규직근태변동", rows=500, cols=8)
    ws.append_row(
        ["발생일", "이름", "구분", "일수_시간", "상세메모", "정산반영여부", "등록일시"],
        value_input_option="RAW",
    )
    return ws


def append_regular_change(db_id: str, app_cfg: dict, store_key: str, row_values: list):
    ws = _get_or_create_reg_change_ws(db_id)
    ws.append_row(row_values, value_input_option="USER_ENTERED")

    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    msg = (
        f"📌 [{store_title} 정규직 근태변동 등록]\n"
        f"• 발생일: {row_values[0]}\n"
        f"• 이름: {row_values[1]}\n"
        f"• 구분: {row_values[2]} ({row_values[3]})\n"
        f"• 사유: {row_values[4] or '없음'}"
    )
    send_telegram_notice(app_cfg, store_key, msg)


def update_regular_change(db_id: str, app_cfg: dict, store_key: str, sheet_row: int, row_values: list):
    ws = _get_or_create_reg_change_ws(db_id)
    ws.update(range_name=f"A{sheet_row}:G{sheet_row}", values=[row_values], value_input_option="USER_ENTERED")

    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    msg = (
        f"✏️ [{store_title} 정규직 근태변동 수정]\n"
        f"• 발생일: {row_values[0]}\n"
        f"• 이름: {row_values[1]}\n"
        f"• 변경내용: {row_values[2]} ({row_values[3]})\n"
        f"• 사유: {row_values[4] or '없음'}"
    )
    send_telegram_notice(app_cfg, store_key, msg)


def delete_regular_change(db_id: str, app_cfg: dict, store_key: str, sheet_row: int, summary_str: str):
    ws = _get_or_create_reg_change_ws(db_id)
    ws.delete_rows(sheet_row)

    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    msg = f"🗑️ [{store_title} 정규직 근태변동 삭제]\n• 삭제된 내역: {summary_str}"
    send_telegram_notice(app_cfg, store_key, msg)


@st.cache_resource
def _daily_health_telegram_tracker():
    return {}


def auto_send_daily_health_telegram(store_key: str, app_cfg: dict, alert_lines: list):
    if not alert_lines:
        return
    tracker = _daily_health_telegram_tracker()
    today_s = kst_today().strftime("%Y-%m-%d")
    if tracker.get(store_key) == today_s:
        return

    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    clean_lines = [re.sub(r"[*`]", "", x) for x in alert_lines]
    msg = f"🏥 [{store_title} 일일 보건증 갱신 알림 ({today_s})]\n\n" + "\n".join(clean_lines)
    dispatch_telegram_alert(app_cfg, "tg_target_health", msg, default_target="모두")
    tracker[store_key] = today_s


with st.container(key="att_top_header"):
    h_col1, h_date, h_day, h_col2, h_col3 = st.columns([1.05, 1.0, 0.45, 1.0, 0.7], vertical_alignment="center")
    with h_col1:
        st.markdown('<div class="app-title" style="white-space:nowrap; height:38px; display:flex; align-items:center;">▪&nbsp;&nbsp;출퇴근기록부</div>', unsafe_allow_html=True)
    with h_col2:
        selected_store = st.selectbox("매장 선택", list(STORES.keys()), index=0, label_visibility="collapsed")
    with h_col3:
        if st.button("새로고침", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

    date_widget_key = f"att_sel_date_{selected_store}"
    with h_date:
        sel_date = st.date_input("조회 및 입력 날짜", value=kst_today(), key=date_widget_key, label_visibility="collapsed")
        date_str = sel_date.strftime("%Y-%m-%d")
    with h_day:
        weekdays_kr = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
        w_kr = weekdays_kr[sel_date.weekday()]
        w_color = "#DC2626" if sel_date.weekday() >= 5 else "#1E293B"
        st.markdown(
            f'<div style="font-size:0.95rem; font-weight:800; color:{w_color}; white-space:nowrap; '
            f'background:#F1F5F9; border:1px solid #E2E8F0; border-radius:8px; height:38px; box-sizing:border-box; '
            f'line-height:1; display:flex; align-items:center; justify-content:center; padding:0 0.75rem;">{w_kr}</div>',
            unsafe_allow_html=True,
        )

store_cfg = STORES[selected_store]
app_cfg = load_store_settings(store_cfg["db_id"], selected_store)

try:
    df_emp, df_reg, df_att, df_sched = load_db_sheets(store_cfg["db_id"])
except Exception as e:
    st.error(f"구글 시트 연결 오류: {e}")
    st.stop()

active_mgr_pin = app_cfg.get("manager_pin") or store_cfg["manager_pin"]
payroll_start_day = int(app_cfg.get("payroll_start_day", "5") or 5)
time_step_sec = int(app_cfg.get("att_time_step_min", "10") or 10) * 60
health_alert_days = int(app_cfg.get("health_alert_days", "30") or 30)

today_dt = kst_today()
health_alerts = []
emp_health_warning_map = {}

for gubun_label, df_chk in [("파트타임", df_emp), ("정규직", df_reg)]:
    if df_chk is None or df_chk.empty or "보건증만료일" not in df_chk.columns:
        continue
    for _, r in df_chk.iterrows():
        reg_nm = str(r.get("이름", "")).strip()
        act_nm = str(r.get("실근무자", "")).strip()
        memo_nm = str(r.get("메모", "")).strip()
        st_val = str(r.get("상태", "재직")).strip()
        exp_str = str(r.get("보건증만료일", "")).strip()
        if not reg_nm or st_val == "퇴사" or not exp_str:
            continue
        disp_nm = act_nm or (memo_nm if (gubun_label == "파트타임" and memo_nm and "퇴사" not in memo_nm and len(memo_nm) <= 5) else reg_nm)
        try:
            exp_dt = datetime.date.fromisoformat(exp_str[:10])
            d_left = (exp_dt - today_dt).days
            if d_left < 0:
                msg = f"🚨 **[{gubun_label}] {disp_nm}** 님: 보건증 유효기간 **{abs(d_left)}일 경과** (만료일: `{exp_str}`)"
                health_alerts.append(msg)
                emp_health_warning_map[disp_nm] = f"🚨 **{disp_nm}** 님, 보건증 유효기간({exp_str})이 지났습니다! 즉시 재발급 후 매니저에게 제출해 주세요."
            elif d_left <= health_alert_days:
                msg = f"⚠️ **[{gubun_label}] {disp_nm}** 님: 보건증 만료 **D-{d_left}** (만료일: `{exp_str}`)"
                health_alerts.append(msg)
                emp_health_warning_map[disp_nm] = f"⚠️ **{disp_nm}** 님, 보건증 만료일이 **{d_left}일** 남았습니다({exp_str}). 미리 보건소에서 갱신해 주세요!"
        except Exception:
            pass

if health_alerts:
    auto_send_daily_health_telegram(selected_store, app_cfg, health_alerts)

# 매니저 미승인 파트타임 근태 집계
pending_att_df = (
    df_att[df_att["매니저확인"].astype(str).str.upper() != "TRUE"].copy()
    if (df_att is not None and not df_att.empty and "매니저확인" in df_att.columns)
    else pd.DataFrame()
)
pending_att_cnt = len(pending_att_df)


# ==============================================================================
# 팝업 다이얼로그 정의 (보건증 / 매니저 전용)
# ==============================================================================
@st.dialog("보건증 갱신 · 만료 알림", width="large")
def open_health_dialog():
    if health_alerts:
        st.warning(f"보건증 갱신 또는 만료 확인이 필요한 재직 직원이 **{len(health_alerts)}명** 있습니다.")
        for ha in health_alerts:
            st.markdown(f"- {ha}")
        st.caption("직원이 새 보건증을 제출하면 '직원관리' 메뉴에서 보건증 만료일을 갱신해 주세요.")
    else:
        st.success("현재 재직 중인 모든 직원의 보건증이 유효합니다.")


@st.dialog("매니저 전용 확인", width="large")
def open_manager_dialog(cur_sel_date: datetime.date, cur_date_str: str):
    mgr_unlock_key = f"att_mgr_dialog_unlocked_{selected_store}"
    is_mgr_open = st.session_state.get("authenticated", False) or st.session_state.get(mgr_unlock_key, False)

    if not is_mgr_open:
        st.caption("파트타임 근태 일괄 승인·해제 및 정규직 특근/휴무 등록을 위해 매니저 PIN을 입력하세요.")
        with st.form(key=f"dlg_mgr_pin_form_{selected_store}", border=False):
            p_inp, p_btn = st.columns([2.1, 0.9], vertical_alignment="center")
            with p_inp:
                pin_input = st.text_input(
                    "매니저확인 비밀번호",
                    type="password",
                    placeholder="매니저 PIN 입력",
                    key=f"dlg_mgr_pin_inp_{selected_store}",
                    label_visibility="collapsed",
                )
            with p_btn:
                submitted_pin = st.form_submit_button("확인", type="primary", use_container_width=True)

        if submitted_pin:
            if pin_input == active_mgr_pin:
                st.session_state[mgr_unlock_key] = True
                is_mgr_open = True
            else:
                st.error("비밀번호가 일치하지 않습니다.")

    if not is_mgr_open:
        return

    top_m1, top_m2 = st.columns([3.0, 1.0], vertical_alignment="center")
    with top_m1:
        st.caption(f"[{selected_store}] 매니저 인증됨 · 기준 날짜: {cur_date_str}")
    with top_m2:
        if st.button("잠금", key=f"dlg_mgr_lock_{selected_store}", use_container_width=True):
            st.session_state[mgr_unlock_key] = False
            st.rerun()

    t_app, t_unapp, t_reg = st.tabs([
        f"미확인 승인 ({pending_att_cnt})",
        "승인 해제",
        "정규직 특근/휴무",
    ])

    with t_app:
        if pending_att_df.empty:
            st.success("🎉 모든 근태 기록이 확인 완료되었습니다.")
        else:
            with st.form(key=f"dlg_mgr_approve_form_{selected_store}", border=False):
                select_all = st.checkbox(
                    f"전체 선택 (총 {len(pending_att_df)}건)",
                    value=True,
                    key=f"dlg_chk_all_{selected_store}",
                )
                st.divider()
                row_checks = []
                for _, r in pending_att_df.iterrows():
                    chk_label = (
                        f"[{r['날짜'][5:]}] **{r['이름']}** ({r.get('근무타임', '')}) "
                        f":blue-background[**{r['시작시간']} ~ {r['종료시간']}**] "
                        f"**({r['총시간(h:m)']})**"
                    )
                    checked = st.checkbox(
                        chk_label,
                        value=True,
                        key=f"dlg_chk_app_{selected_store}_{r['_sheet_row']}",
                    )
                    row_checks.append((checked, int(r["_sheet_row"]), str(r.get("비고", ""))))

                submitted_approve = st.form_submit_button(
                    "✅ 선택한 내역 일괄 확인 완료",
                    type="primary",
                    use_container_width=True,
                )

            if submitted_approve:
                approve_targets = [
                    (r_num, old_n)
                    for checked, r_num, old_n in row_checks
                    if (select_all or checked)
                ]
                if not approve_targets:
                    st.warning("승인할 항목을 1개 이상 선택해 주세요.")
                else:
                    with st.spinner("일괄 승인 처리 중..."):
                        gc = get_gspread_client()
                        ws = gc.open_by_key(store_cfg["db_id"]).worksheet("통합근태DB")
                        now_s = kst_now().strftime("%m/%d %H:%M:%S")
                        now_f = kst_now().strftime("%Y-%m-%d %H:%M:%S")
                        batch_payload = [
                            {
                                "range": f"H{r_num}:J{r_num}",
                                "values": [["TRUE", f"{old_n}\n[{now_s}] 매니저 확인 완료".strip(), now_f]],
                            }
                            for r_num, old_n in approve_targets
                        ]
                        ws.batch_update(batch_payload, value_input_option="RAW")
                        st.session_state["edited_banner"] = f"✅ 파트타임 근태 {len(approve_targets)}건이 일괄 확인 완료되었습니다."
                        load_db_sheets.clear(store_cfg["db_id"])
                        st.rerun()

    with t_unapp:
        if not df_att.empty:
            approved_day = df_att[
                (df_att["날짜"] == cur_date_str)
                & (df_att["매니저확인"].astype(str).str.upper() == "TRUE")
            ]
            if approved_day.empty:
                st.caption(f"{cur_date_str}에 승인 완료된 기록이 없습니다.")
            else:
                with st.form(key=f"dlg_mgr_unapprove_form_{selected_store}", border=False):
                    unapp_checks = []
                    for _, r in approved_day.iterrows():
                        tot_hm = str(r.get("총시간(h:m)", "")).strip()
                        tot_txt = f" **({tot_hm})**" if tot_hm else ""
                        lbl = (
                            f"**{r['이름']}** ({r.get('근무타임', '')}) "
                            f":blue-background[**{r['시작시간']} ~ {r['종료시간']}**]{tot_txt}"
                        )
                        chk = st.checkbox(
                            lbl,
                            value=False,
                            key=f"dlg_chk_unapp_{selected_store}_{r['_sheet_row']}",
                        )
                        unapp_checks.append((chk, int(r["_sheet_row"]), str(r.get("비고", ""))))

                    submitted_unapp = st.form_submit_button(
                        "🔓 선택한 내역 승인 해제",
                        use_container_width=True,
                    )

                if submitted_unapp:
                    unapp_targets = [(r_num, old_n) for chk, r_num, old_n in unapp_checks if chk]
                    if not unapp_targets:
                        st.warning("승인 해제할 항목을 선택해 주세요.")
                    else:
                        with st.spinner("승인 해제 처리 중..."):
                            gc = get_gspread_client()
                            ws = gc.open_by_key(store_cfg["db_id"]).worksheet("통합근태DB")
                            now_s = kst_now().strftime("%m/%d %H:%M:%S")
                            now_f = kst_now().strftime("%Y-%m-%d %H:%M:%S")
                            batch_payload = [
                                {
                                    "range": f"H{r_num}:J{r_num}",
                                    "values": [["FALSE", f"{old_n}\n[{now_s}] 매니저 확인 해제".strip(), now_f]],
                                }
                                for r_num, old_n in unapp_targets
                            ]
                            ws.batch_update(batch_payload, value_input_option="RAW")
                            st.session_state["edited_banner"] = f"🔓 {len(unapp_targets)}건 승인이 해제되었습니다."
                            load_db_sheets.clear(store_cfg["db_id"])
                            st.rerun()

    with t_reg:
        reg_names = []
        if df_reg is not None and not df_reg.empty and "이름" in df_reg.columns:
            active_reg = df_reg[df_reg["상태"] != "퇴사"] if "상태" in df_reg.columns else df_reg
            reg_names = [str(n).strip() for n in active_reg["이름"].tolist() if str(n).strip()]

        if not reg_names:
            st.warning("'정규직' 시트에 등록된 재직 직원이 없습니다.")
        else:
            rc_ver_key = f"dlg_rc_form_ver_{selected_store}"
            if rc_ver_key not in st.session_state:
                st.session_state[rc_ver_key] = 0
            rc_v = st.session_state[rc_ver_key]

            with st.container(border=True):
                rc1, rc2 = st.columns(2)
                with rc1:
                    reg_date = st.date_input("발생 날짜", value=cur_sel_date, key=f"dlg_rc_dt_{selected_store}_{rc_v}")
                with rc2:
                    reg_emp = st.selectbox("정규직 선택", options=reg_names, key=f"dlg_rc_emp_{selected_store}_{rc_v}")

                rc3, rc4, rc5 = st.columns([1.25, 0.95, 1.0])
                with rc3:
                    reg_type = st.selectbox("변동 구분", options=REG_CHANGE_TYPES, key=f"dlg_rc_tp_{selected_store}_{rc_v}")
                with rc4:
                    reg_unit_mode = st.selectbox("입력 단위", options=REG_UNIT_MODES, key=f"dlg_rc_um_{selected_store}_{rc_v}")
                with rc5:
                    if reg_unit_mode == "시간 단위":
                        reg_qty = st.number_input(
                            "시간 입력 (시간)",
                            min_value=0.5,
                            max_value=24.0,
                            value=4.0,
                            step=0.5,
                            format="%g",
                            key=f"dlg_rc_hr_{selected_store}_{rc_v}",
                        )
                        reg_unit_saved = f"{reg_qty:g}시간"
                    else:
                        reg_qty = st.number_input(
                            "일수 입력 (일)",
                            min_value=0.5,
                            max_value=31.0,
                            value=1.0,
                            step=0.5,
                            format="%g",
                            key=f"dlg_rc_dy_{selected_store}_{rc_v}",
                        )
                        reg_unit_saved = f"{reg_qty:g}일"

                reg_memo = st.text_input(
                    "사유 및 정산 메모 (선택)",
                    placeholder="예: 점심 출근 지원 / 개인 사정 휴무 / 대체휴무 등",
                    key=f"dlg_rc_mm_{selected_store}_{rc_v}",
                )
                submitted_reg = st.button(
                    f"📌 정규직 특근/휴무 기록 저장 ({reg_unit_saved})",
                    type="primary",
                    use_container_width=True,
                    key=f"dlg_rc_sub_{selected_store}_{rc_v}",
                )

            if submitted_reg:
                with st.spinner("기록 저장 및 알림 발송 중..."):
                    now_f = kst_now().strftime("%Y-%m-%d %H:%M:%S")
                    row_vals = [
                        reg_date.strftime("%Y-%m-%d"),
                        reg_emp,
                        reg_type,
                        reg_unit_saved,
                        reg_memo.strip(),
                        "대기",
                        now_f,
                    ]
                    append_regular_change(store_cfg["db_id"], app_cfg, selected_store, row_vals)
                    load_regular_changes.clear(store_cfg["db_id"])
                    st.session_state[rc_ver_key] += 1
                    st.session_state["edited_banner"] = f"✅ [{reg_emp}] {reg_date.strftime('%m/%d')} {reg_type} ({reg_unit_saved}) 기록 완료!"
                    st.rerun()

            df_rc = load_regular_changes(store_cfg["db_id"])
            if not df_rc.empty and "발생일" in df_rc.columns:
                cur_s, cur_e = get_payroll_period(kst_today(), start_day=payroll_start_day)
                df_rc["발생일_dt"] = pd.to_datetime(df_rc["발생일"], errors="coerce").dt.date
                cur_rc = df_rc[(df_rc["발생일_dt"] >= cur_s) & (df_rc["발생일_dt"] <= cur_e)].sort_values(
                    "발생일", ascending=False
                )
                st.caption(f"📋 이번 정산월({cur_s.strftime('%m/%d')}~{cur_e.strftime('%m/%d')}) 등록 내역: {len(cur_rc)}건")
                if not cur_rc.empty:
                    disp_rc = cur_rc[["발생일", "이름", "구분", "일수_시간", "상세메모"]].copy()
                    disp_rc["발생일"] = disp_rc["발생일"].str[5:]
                    st.dataframe(disp_rc, use_container_width=True, hide_index=True, row_height=26)

                    with st.expander("✏️ 등록 내역 수정 / 삭제", expanded=False):
                        rc_records = cur_rc.to_dict("records")
                        rc_labels = [
                            f"[{r['발생일'][5:]}] {r['이름']} | {r['구분']} ({r['일수_시간']}) - {r.get('상세메모', '')}"
                            for r in rc_records
                        ]
                        sel_rc_idx = st.selectbox(
                            "수정 또는 삭제할 내역 선택",
                            options=range(len(rc_labels)),
                            format_func=lambda i: rc_labels[i],
                            key=f"dlg_sel_edit_rc_{selected_store}",
                        )
                        target_rc = rc_records[sel_rc_idx]
                        target_rc_row = int(target_rc["_sheet_row"])

                        try:
                            def_rc_dt = datetime.date.fromisoformat(str(target_rc["발생일"])[:10])
                        except Exception:
                            def_rc_dt = cur_sel_date

                        def_emp_idx = reg_names.index(target_rc["이름"]) if target_rc["이름"] in reg_names else 0
                        def_type_idx = REG_CHANGE_TYPES.index(target_rc["구분"]) if target_rc["구분"] in REG_CHANGE_TYPES else 0
                        parsed_um, parsed_qty = parse_reg_unit_mode_and_qty(
                            target_rc.get("일수_시간", ""),
                            target_rc.get("상세메모", ""),
                        )
                        def_um_idx = REG_UNIT_MODES.index(parsed_um)

                        ec1, ec2 = st.columns(2)
                        with ec1:
                            edit_rc_date = st.date_input("발생 날짜 수정", value=def_rc_dt, key=f"dlg_ed_rc_dt_{selected_store}_{target_rc_row}")
                        with ec2:
                            edit_rc_emp = st.selectbox("정규직 수정", options=reg_names, index=def_emp_idx, key=f"dlg_ed_rc_emp_{selected_store}_{target_rc_row}")

                        ec3, ec4, ec5 = st.columns([1.25, 0.95, 1.0])
                        with ec3:
                            edit_rc_type = st.selectbox("변동 구분 수정", options=REG_CHANGE_TYPES, index=def_type_idx, key=f"dlg_ed_rc_tp_{selected_store}_{target_rc_row}")
                        with ec4:
                            edit_rc_um = st.selectbox("입력 단위 수정", options=REG_UNIT_MODES, index=def_um_idx, key=f"dlg_ed_rc_um_{selected_store}_{target_rc_row}")
                        with ec5:
                            if edit_rc_um == "시간 단위":
                                edit_rc_qty = st.number_input(
                                    "시간 수정 (시간)",
                                    min_value=0.5,
                                    max_value=24.0,
                                    value=float(parsed_qty if parsed_um == "시간 단위" else 4.0),
                                    step=0.5,
                                    format="%g",
                                    key=f"dlg_ed_rc_hr_{selected_store}_{target_rc_row}",
                                )
                                edit_rc_unit = f"{edit_rc_qty:g}시간"
                            else:
                                edit_rc_qty = st.number_input(
                                    "일수 수정 (일)",
                                    min_value=0.5,
                                    max_value=31.0,
                                    value=float(parsed_qty if parsed_um == "일 단위" else 1.0),
                                    step=0.5,
                                    format="%g",
                                    key=f"dlg_ed_rc_dy_{selected_store}_{target_rc_row}",
                                )
                                edit_rc_unit = f"{edit_rc_qty:g}일"

                        edit_rc_memo = st.text_input(
                            "사유 및 정산 메모 수정",
                            value=str(target_rc.get("상세메모", "")),
                            key=f"dlg_ed_rc_mm_{selected_store}_{target_rc_row}",
                        )

                        b_save_rc, b_del_rc = st.columns(2)
                        with b_save_rc:
                            if st.button("💾 수정 반영", type="primary", use_container_width=True, key=f"dlg_btn_save_rc_{selected_store}_{target_rc_row}"):
                                with st.spinner("수정 내용 반영 중..."):
                                    now_f = kst_now().strftime("%Y-%m-%d %H:%M:%S")
                                    upd_vals = [
                                        edit_rc_date.strftime("%Y-%m-%d"),
                                        edit_rc_emp,
                                        edit_rc_type,
                                        edit_rc_unit,
                                        edit_rc_memo.strip(),
                                        str(target_rc.get("정산반영여부", "대기")),
                                        now_f,
                                    ]
                                    update_regular_change(store_cfg["db_id"], app_cfg, selected_store, target_rc_row, upd_vals)
                                    load_regular_changes.clear(store_cfg["db_id"])
                                    st.session_state["edited_banner"] = "✅ 정규직 근태변동 수정 내용이 반영되었습니다."
                                    st.rerun()
                        with b_del_rc:
                            if st.button("🗑️ 내역 삭제", use_container_width=True, key=f"dlg_btn_del_rc_{selected_store}_{target_rc_row}"):
                                with st.spinner("내역 삭제 중..."):
                                    delete_regular_change(
                                        store_cfg["db_id"],
                                        app_cfg,
                                        selected_store,
                                        target_rc_row,
                                        rc_labels[sel_rc_idx],
                                    )
                                    load_regular_changes.clear(store_cfg["db_id"])
                                    st.session_state["edited_banner"] = "🗑️ 선택한 정규직 근태변동 내역이 삭제되었습니다."
                                    st.rerun()


# ==============================================================================
# 실시간 계좌입금 · 지역화폐 전광판 + 상단 퀵 액션 통합 바 (15초 부분 자동갱신)
# ==============================================================================
def _render_health_and_mgr_buttons(h_col, m_col, health_cnt: int, pending_att: int, cur_sel_date, cur_date_str: str):
    with h_col:
        if health_cnt > 0:
            if st.button(f"▲ 보건증 {health_cnt}명", key="qbtn_health_alert", use_container_width=True):
                open_health_dialog()
        else:
            if st.button("보건증", key="qbtn_health_idle", use_container_width=True):
                open_health_dialog()
    with m_col:
        if pending_att > 0:
            if st.button(f"● 승인대기 {pending_att}건", key="qbtn_mgr_alert", use_container_width=True):
                open_manager_dialog(cur_sel_date, cur_date_str)
        else:
            if st.button("매니저", key="qbtn_mgr_idle", use_container_width=True):
                open_manager_dialog(cur_sel_date, cur_date_str)


def _render_active_waiting_strip(db_id: str, store_key: str):
    """현장 웨이팅 대기 팀이 1팀 이상일 때만 출퇴근기록부 상단에 슬림 안내 바를 노출합니다."""
    w_cnt = get_active_waiting_count(db_id)
    if w_cnt <= 0:
        return
    with st.container(border=True):
        wc1, wc2 = st.columns([3.8, 1.1], vertical_alignment="center")
        with wc1:
            st.markdown(
                f'<div style="font-size:0.9rem;font-weight:800;color:#92400E;">'
                f'⏳ 현재 현장 웨이팅 <span style="color:#D97706;">{w_cnt}팀</span> 대기·호출 중입니다.</div>',
                unsafe_allow_html=True,
            )
        with wc2:
            if st.button("웨이팅관리 열기 →", key=f"att_open_wait_{store_key}", type="primary", width="stretch"):
                st.switch_page("views/waiting.py")


# ==============================================================================
# 상단 퀵 액션 바 (보건증 · 매니저 승인 + 현장 웨이팅 배지)
# ==============================================================================
with st.container(key="pay_ticker_slim"):
    c_info, qb2, qb3 = st.columns([4.2, 0.9, 1.0], vertical_alignment="center")
    with c_info:
        st.markdown(
            '<div class="pay-ticker-head">'
            '<span class="pay-ticker-meta">실시간 계좌입금 · 지역화폐 확인은 <b>웨이팅관리(호출 보드)</b> 메뉴로 통합되었습니다.</span>'
            '</div>',
            unsafe_allow_html=True,
        )
    _render_health_and_mgr_buttons(qb2, qb3, len(health_alerts), pending_att_cnt, sel_date, date_str)
_render_active_waiting_strip(store_cfg["db_id"], selected_store)

# 카드 영수증 용지 주문 필요 알림 배너 (주문 필요 시점에만 노출 · 대표님 입고완료 입력 시 자동 해제)
if app_cfg.get("receipt_paper_enabled", "TRUE").upper() == "TRUE":
    _rp_vendor = str(app_cfg.get("receipt_paper_vendor_phone", "1544-4549")).strip() or "1544-4549"
    _rp_last_s = str(app_cfg.get("receipt_paper_last_date", "")).strip()
    try:
        _rp_days_th = max(1, int(float(app_cfg.get("receipt_paper_days_threshold", "45") or 45)))
    except Exception:
        _rp_days_th = 45
    try:
        _rp_sales_th = max(1, int(float(app_cfg.get("receipt_paper_sales_threshold", "60000000") or 60000000)))
    except Exception:
        _rp_sales_th = 60000000
    try:
        _rp_cum_sales = max(0, int(float(app_cfg.get("receipt_paper_cum_sales", "0") or 0)))
    except Exception:
        _rp_cum_sales = 0

    _rp_elapsed = 0
    if _rp_last_s:
        try:
            _rp_elapsed = max(0, (today_dt - datetime.date.fromisoformat(_rp_last_s[:10])).days)
        except Exception:
            _rp_elapsed = 0

    _rp_need = (
        app_cfg.get("receipt_paper_need_order", "FALSE").upper() == "TRUE"
        or (_rp_last_s != "" and _rp_elapsed >= _rp_days_th)
        or (_rp_cum_sales >= _rp_sales_th)
    )
    if _rp_need:
        _rp_last_tag = f" (마지막 입고: {html.escape(_rp_last_s)})" if _rp_last_s else ""
        st.markdown(
            f'<div style="background:#FFF7ED; border:1px solid #FDBA74; border-left:5px solid #EA580C; '
            f'border-radius:10px; padding:0.62rem 0.95rem; margin:0.35rem 0 0.45rem 0;">'
            f'<div style="font-size:0.9rem; color:#9A3412; font-weight:800;">'
            f'[카드용지주문필요] 포스사 <span style="color:#C2410C; text-decoration:underline;">{html.escape(_rp_vendor)}</span> 로 영수증 용지 주문해 주세요!'
            f'<span style="font-size:0.82rem; font-weight:600; color:#9A3412;">{_rp_last_tag}</span>'
            f'</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

active_emp_names = []
if not df_emp.empty:
    active_df = df_emp[df_emp["상태"] != "퇴사"] if "상태" in df_emp.columns else df_emp
    for _, r in active_df.iterrows():
        reg_name = str(r.get("이름", "")).strip()
        act_name = str(r.get("실근무자", "")).strip()
        memo_name = str(r.get("메모", "")).strip()
        if not reg_name:
            continue
        real_n = act_name or (memo_name if (memo_name and "퇴사" not in memo_name and len(memo_name) <= 5) else reg_name)
        if real_n not in active_emp_names:
            active_emp_names.append(real_n)

if not df_att.empty:
    df_att["날짜_dt"] = pd.to_datetime(df_att["날짜"], errors="coerce").dt.date
    df_att["총시간(소수)"] = pd.to_numeric(df_att["총시간(소수)"], errors="coerce").fillna(0.0)
    if "총시간(h:m)" in df_att.columns:
        df_att["총분"] = [
            hm_to_mins(hm, dec)
            for hm, dec in zip(df_att["총시간(h:m)"], df_att["총시간(소수)"])
        ]
    else:
        df_att["총분"] = (df_att["총시간(소수)"] * 60).round().astype(int)

# 확정된 주간 스케줄 기준 선택 날짜 출근 예정자 추출 (1. 일 근무현황 안으로 통합 표시)
scheduled_items = []
if df_sched is not None and not df_sched.empty and "주차" in df_sched.columns and "구분" in df_sched.columns:
    day_cols_kr = ["월", "화", "수", "목", "금", "토", "일"]
    sel_mon_str = (sel_date - datetime.timedelta(days=sel_date.weekday())).strftime("%Y-%m-%d")
    sel_day_col = day_cols_kr[sel_date.weekday()]
    if sel_day_col in df_sched.columns:
        day_sched_df = df_sched[
            (df_sched["주차"].astype(str).str.strip() == sel_mon_str)
            & (df_sched["구분"].astype(str).str.strip() == "확정")
        ]
        for _, sr in day_sched_df.iterrows():
            s_nm = str(sr.get("이름", "")).strip()
            s_tm = str(sr.get(sel_day_col, "")).strip()
            if s_nm and s_tm and s_tm not in ("-", "휴무", "없음", "❌휴무요청"):
                scheduled_items.append((s_tm, s_nm))
        scheduled_items.sort(key=lambda x: (x[0], x[1]))

if "edited_banner" in st.session_state and st.session_state["edited_banner"]:
    st.success(st.session_state["edited_banner"])
    st.session_state["edited_banner"] = ""

# ==============================================================================
# [메인 1] 일 근무현황 (출근 예정자 통합 · 컴팩트 표시)
# ==============================================================================
selected_grid_record = None
last_edited_row = st.session_state.get("last_edited_sheet_row", None)

day_df = pd.DataFrame()
day_tot_mins = 0
if not df_att.empty and "날짜" in df_att.columns:
    day_df = df_att[df_att["날짜"] == date_str].copy().reset_index(drop=True)
    if not day_df.empty and "총분" in day_df.columns:
        day_tot_mins = int(day_df["총분"].sum())

day_badge = f"출근 {len(day_df)}명 · {mins_to_korean(day_tot_mins)}" if not day_df.empty else "출근 0명"
sched_inline_txt = (
    "출근 예정: " + " · ".join(f"{nm} {tm}" for tm, nm in scheduled_items)
    if scheduled_items
    else ""
)
render_section_banner(
    "1. 일 근무현황",
    badge=day_badge,
    subtitle=("체크박스로 선택해 아래에서 수정" if not day_df.empty else ""),
    accent="blue",
)
if not day_df.empty:
    if sched_inline_txt:
        st.markdown(
            f'<div style="font-size:0.81rem; color:#4338CA; font-weight:700; margin:0 0 0.3rem 0.15rem;">'
            f'{html.escape(sched_inline_txt)}</div>',
            unsafe_allow_html=True,
        )
    day_df["확인상태"] = day_df["매니저확인"].apply(
        lambda x: "✓ 확인완료" if str(x).strip().upper() == "TRUE" else "· 대기중"
    )
    show_cols = ["이름", "근무타임", "시작시간", "종료시간", "총시간(h:m)", "확인상태", "비고"]
    valid_cols = [c for c in show_cols if c in day_df.columns]

    prev_sel_rows = []
    grid_state_key = f"att_grid_{selected_store}_{date_str}"
    if grid_state_key in st.session_state:
        prev_sel_rows = st.session_state[grid_state_key].get("selection", {}).get("rows", [])

    def highlight_row(row):
        idx = row.name
        sheet_r = day_df.loc[idx, "_sheet_row"]
        if idx in prev_sel_rows:
            return ["background-color: #DBEAFE; color: #1E3A8A; font-weight: 600;"] * len(row)
        if last_edited_row is not None and sheet_r == last_edited_row:
            return ["background-color: #DCFCE7; color: #14532D; font-weight: 600;"] * len(row)
        return [""] * len(row)

    styled_df = day_df[valid_cols].style.apply(highlight_row, axis=1)

    grid_height = max(145, min(len(day_df) * 31 + 40, 285))
    event = st.dataframe(
        styled_df,
        use_container_width=True,
        hide_index=True,
        row_height=29,
        height=grid_height,
        on_select="rerun",
        selection_mode="single-row",
        key=grid_state_key,
    )

    sel_rows = event.selection.rows if event and event.selection else []
    if sel_rows:
        selected_grid_record = day_df.iloc[sel_rows[0]].to_dict()
else:
    if scheduled_items:
        sched_chips = " ".join(
            f'<span style="display:inline-block; background:#EEF2FF; border:1px solid #C7D2FE; color:#3730A3; '
            f'font-size:0.8rem; font-weight:700; padding:1px 8px; border-radius:999px; margin-right:4px;">'
            f'{html.escape(nm)} {html.escape(tm)}</span>'
            for tm, nm in scheduled_items
        )
        empty_inner = (
            f'<span style="color:#312E81; font-weight:800; margin-right:6px;">출근 예정 ({len(scheduled_items)}명)</span>'
            f'{sched_chips}'
            f'<span style="color:#64748B; font-size:0.82rem; margin-left:6px;">· 아직 등록된 근무 기록이 없습니다</span>'
        )
    else:
        empty_inner = '아직 등록된 근무 기록이 없습니다. 아래에서 본인 이름을 선택해 등록해 주세요.'
    st.markdown(
        f'<div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:9px; '
        f'padding:0.52rem 0.85rem; color:#475569; font-size:0.85rem; font-weight:600; line-height:1.7;">'
        f'{empty_inner}</div>',
        unsafe_allow_html=True,
    )

if "form_reset_ver" not in st.session_state:
    st.session_state["form_reset_ver"] = 0

if st.session_state.get("reset_emp_selector", False):
    st.session_state["att_emp_selector"] = EMP_PLACEHOLDER
    st.session_state["form_reset_ver"] += 1
    st.session_state["reset_emp_selector"] = False

left_col, right_col = st.columns([1.8, 1.0])

with left_col:
    if selected_grid_record is not None:
        mode = "기존 수정"
        target_sheet_row = int(selected_grid_record["_sheet_row"])
        old_record = selected_grid_record
        real_emp_name = str(old_record.get("이름", "")).strip()
        is_emp_selected = True
    else:
        mode = "신규 등록"
        target_sheet_row = None
        old_record = {}
        real_emp_name = ""
        is_emp_selected = False

    render_section_banner(
        "2. 출퇴근 시간 입력 / 수정",
        badge=("수정 모드" if mode == "기존 수정" else ""),
        subtitle=("위 표 체크 해제 시 신규 입력" if mode == "기존 수정" else ""),
        accent=("amber" if mode == "기존 수정" else "blue"),
    )

    with st.container(border=True):
        if not active_emp_names:
            st.warning("'파트타임' 탭에 재직 중인 직원이 없습니다.")
            st.stop()

        if mode == "기존 수정":
            st.markdown(
                f'<div class="att-status-pill" style="background:#EFF6FF; border:1px solid #BFDBFE; color:#1E40AF;">'
                f'<span>수정 대상: [{real_emp_name}] {old_record.get("근무타임", "")} ({old_record.get("시작시간")} ~ {old_record.get("종료시간")})</span>'
                f'<span style="font-size:0.78rem; color:#3B82F6;">체크 해제 시 신규 입력</span></div>',
                unsafe_allow_html=True,
            )

        is_locked = (mode == "기존 수정") and (str(old_record.get("매니저확인", "")).strip().upper() == "TRUE")
        if is_locked:
            st.error("매니저 확인이 완료된 기록은 수정할 수 없습니다. 수정이 필요하면 매니저에게 확인 해제를 요청하세요.")

        default_shift_idx = 0
        if mode == "기존 수정":
            old_t = str(old_record.get("근무타임", "")).strip()
            if old_t in SHIFT_OPTIONS:
                default_shift_idx = SHIFT_OPTIONS.index(old_t)
        else:
            default_shift_idx = 1 if sel_date.weekday() >= 5 else 0

        if mode == "기존 수정":
            try:
                def_s = datetime.datetime.strptime(str(old_record.get("시작시간", "00:00")), "%H:%M").time()
                def_e = datetime.datetime.strptime(str(old_record.get("종료시간", "00:00")), "%H:%M").time()
            except Exception:
                def_s, def_e = datetime.time(0, 0), datetime.time(0, 0)
        else:
            def_s, def_e = datetime.time(0, 0), datetime.time(0, 0)

        # 핵심 입력 4종(이름 · 근무타임 · 시작 · 종료)을 1줄로 컴팩트 배치
        c_name, c1, c2, c3 = st.columns([1.15, 0.95, 0.95, 0.95])
        with c_name:
            if mode == "기존 수정":
                st.text_input("본인 이름", value=real_emp_name, disabled=True)
            else:
                emp_select_options = [EMP_PLACEHOLDER] + active_emp_names
                chosen_emp = st.selectbox(
                    "본인 이름 선택",
                    options=emp_select_options,
                    index=0,
                    key="att_emp_selector",
                )
                if chosen_emp != EMP_PLACEHOLDER:
                    real_emp_name = chosen_emp
                    is_emp_selected = True
                else:
                    real_emp_name = ""
                    is_emp_selected = False

        inputs_disabled = is_locked or (not is_emp_selected)
        w_key_sfx = f"{selected_store}_{mode}_{target_sheet_row}_{st.session_state['form_reset_ver']}"

        with c1:
            shift_type = st.selectbox(
                "근무 타임",
                options=SHIFT_OPTIONS,
                index=default_shift_idx,
                disabled=inputs_disabled,
                key=f"shift_{w_key_sfx}",
            )
        with c2:
            start_t = st.time_input(
                "시작시간",
                value=def_s,
                step=time_step_sec,
                disabled=inputs_disabled,
                key=f"start_{w_key_sfx}",
            )
        with c3:
            end_t = st.time_input(
                "종료시간",
                value=def_e,
                step=time_step_sec,
                disabled=inputs_disabled,
                key=f"end_{w_key_sfx}",
            )

        if is_emp_selected and real_emp_name in emp_health_warning_map:
            st.error(emp_health_warning_map[real_emp_name])

        dt_s = datetime.datetime.combine(sel_date, start_t)
        dt_e = datetime.datetime.combine(sel_date, end_t)
        if dt_e < dt_s:
            dt_e += datetime.timedelta(days=1)
        diff_mins = int((dt_e - dt_s).total_seconds() // 60)
        hm_str = mins_to_hm(diff_mins)
        dec_hours = round(diff_mins / 60.0, 2)

        # 이름 선택 후에만 상태 바 표시 (미선택 시 중복 안내 제거)
        if is_emp_selected:
            if diff_mins > 0:
                st.markdown(
                    f'<div class="att-status-pill" style="background:#ECFDF5; border:1px solid #A7F3D0; color:#065F46;">'
                    f'<span>✓ 계산된 근무시간: {hm_str} ({mins_to_korean(diff_mins)})</span>'
                    f'<span style="font-size:0.78rem; color:#047857;">{start_t.strftime("%H:%M")} ~ {end_t.strftime("%H:%M")}</span></div>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    '<div class="att-status-pill" style="background:#FFFBEB; border:1px solid #FDE68A; color:#92400E;">'
                    '<span>시작시간과 종료시간을 입력해 주세요.</span></div>',
                    unsafe_allow_html=True,
                )

        # 비고/수정사유 + 저장 버튼 1줄 배치
        act_c1, act_c2 = st.columns([1.65, 1.0], vertical_alignment="bottom")
        with act_c1:
            if mode == "기존 수정":
                edit_reason = st.text_input(
                    "수정 사유 (필수 입력)",
                    placeholder="예: 퇴근 시간 입력 오타 정정",
                    disabled=inputs_disabled,
                    key=f"reason_{w_key_sfx}",
                )
                memo_val = str(old_record.get("비고", ""))
            else:
                edit_reason = ""
                memo_val = st.text_input(
                    "비고 / 특이사항 (선택)",
                    placeholder="예: 홀 마감 지원, 대타 등",
                    disabled=inputs_disabled,
                    key=f"memo_{w_key_sfx}",
                )

        can_submit = (
            is_emp_selected
            and (not is_locked)
            and (diff_mins > 0)
            and (mode == "신규 등록" or len(edit_reason.strip()) > 0)
        )
        btn_label = "출퇴근 시간 저장하기" if mode == "신규 등록" else "수정 내역 반영하기"

        with act_c2:
            submit_clicked = st.button(btn_label, type="primary", use_container_width=True, disabled=not can_submit)

        if submit_clicked:
            with st.spinner("출퇴근 기록을 저장하는 중..."):
                now_full = kst_now().strftime("%Y-%m-%d %H:%M:%S")
                now_short = kst_now().strftime("%m/%d %H:%M:%S")
                gc = get_gspread_client()
                ws = gc.open_by_key(store_cfg["db_id"]).worksheet("통합근태DB")

                s_str = start_t.strftime("%H:%M")
                e_str = end_t.strftime("%H:%M")

                if mode == "기존 수정":
                    logs = []
                    if str(old_record.get("시작시간", "")) != s_str:
                        logs.append(f"[{now_short}] 시작시간 변경: {old_record.get('시작시간')} → {s_str}")
                    if str(old_record.get("종료시간", "")) != e_str:
                        logs.append(f"[{now_short}] 종료시간 변경: {old_record.get('종료시간')} → {e_str}")
                    logs.append(f"[{now_short}] 수정사유: {edit_reason.strip()}")

                    prev_note = memo_val.strip()
                    new_note = f"{prev_note}\n" + "\n".join(logs) if prev_note else "\n".join(logs)

                    row_values = [date_str, real_emp_name, shift_type, s_str, e_str, hm_str, dec_hours, "FALSE", new_note, now_full]
                    ws.update(range_name=f"A{target_sheet_row}:J{target_sheet_row}", values=[row_values], value_input_option="USER_ENTERED")

                    st.session_state["last_edited_sheet_row"] = target_sheet_row
                    st.session_state["edited_banner"] = f"✅ [{real_emp_name}] 님의 근무 기록({s_str}~{e_str}) 수정이 완료되었습니다."
                else:
                    row_values = [date_str, real_emp_name, shift_type, s_str, e_str, hm_str, dec_hours, "FALSE", memo_val.strip(), now_full]
                    ws.append_row(row_values, value_input_option="USER_ENTERED")
                    st.session_state["last_edited_sheet_row"] = None
                    st.session_state["edited_banner"] = f"✅ [{real_emp_name}] 님의 근무 기록({s_str}~{e_str})이 저장되었습니다."

                st.session_state["reset_emp_selector"] = True
                load_db_sheets.clear(store_cfg["db_id"])
                st.rerun()

with right_col:
    if not is_emp_selected:
        render_section_banner("3. 월별 근무시간 조회", accent="indigo")
        cur_p_start, cur_p_end = get_payroll_period(kst_today(), start_day=payroll_start_day)
        with st.container(border=True):
            st.markdown(
                (
                    '<div style="padding:0.35rem 0.2rem; line-height:1.65;">'
                    '<div style="font-size:0.84rem; font-weight:800; color:#312E81; margin-bottom:4px;">'
                    f'정산월 {cur_p_start.strftime("%m/%d")} ~ {cur_p_end.strftime("%m/%d")}</div>'
                    '<div style="font-size:0.84rem; color:#475569;">'
                    '좌측에서 <b>본인 이름</b>을 선택하면 이번 달 누적 출근일과 근무시간이 바로 표시됩니다.</div>'
                    '</div>'
                ),
                unsafe_allow_html=True,
            )
    else:
        render_section_banner(f"3. {real_emp_name} 님 월별 근무시간", accent="indigo")

        with st.container(border=True):
            month_options = get_recent_payroll_months(kst_today(), start_day=payroll_start_day, count=6)
            sel_month_label = st.selectbox("조회할 정산월 선택", options=list(month_options.keys()), index=0)
            m_start, m_end = month_options[sel_month_label]

            if not df_att.empty and "이름" in df_att.columns:
                emp_all = df_att[df_att["이름"] == real_emp_name]
                m_df = emp_all[(emp_all["날짜_dt"] >= m_start) & (emp_all["날짜_dt"] <= m_end)]
                m_mins = int(m_df["총분"].sum()) if "총분" in m_df.columns else 0
                work_days = m_df["날짜"].nunique() if not m_df.empty else 0

                st.markdown(
                    (
                        '<div class="att-kpi-grid">'
                        '<div class="att-kpi-box" style="border-top:3px solid #4F46E5;">'
                        '<div class="att-kpi-lbl">누적 출근일</div>'
                        f'<div class="att-kpi-val">{work_days}일</div>'
                        '</div>'
                        '<div class="att-kpi-box" style="border-top:3px solid #2563EB;">'
                        '<div class="att-kpi-lbl">누적 근무시간</div>'
                        f'<div class="att-kpi-val">{mins_to_korean(m_mins)}</div>'
                        '</div>'
                        '</div>'
                    ),
                    unsafe_allow_html=True,
                )

                with st.expander(f"세부 근무 내역 ({len(m_df)}건)", expanded=False):
                    if not m_df.empty:
                        m_disp = m_df.sort_values("날짜", ascending=False).copy()
                        m_disp["날짜"] = m_disp["날짜"].apply(format_date_with_weekday)
                        m_disp["근무시간"] = m_disp["시작시간"] + "~" + m_disp["종료시간"]
                        m_disp["상태"] = m_disp["매니저확인"].apply(
                            lambda x: "✓ 확인" if str(x).strip().upper() == "TRUE" else "· 대기"
                        )
                        m_disp = m_disp.rename(columns={"근무타임": "구분", "총시간(h:m)": "총시간"})
                        st.dataframe(
                            m_disp[["날짜", "구분", "근무시간", "총시간", "상태"]],
                            use_container_width=True,
                            hide_index=True,
                            row_height=28,
                        )
                    else:
                        st.caption("선택한 정산월에 등록된 근무 기록이 없습니다.")
            else:
                st.caption("누적 근무 내역이 없습니다.")
