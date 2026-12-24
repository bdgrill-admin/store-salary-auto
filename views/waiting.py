"""
================================================================================
[파일명] views/waiting.py
[역할] 매장 카운터/홀 태블릿 전용 실시간 웨이팅 호출 + 계좌입금·지역화폐 통합 보드
[주요 기능]
  1. 실시간 계좌입금 · 지역화폐(성남사랑상품권) 결제 확인 전광판 & 상세 조회 팝업 (12초 자동갱신)
  2. 10초 자동 갱신 대기 목록 (호출중 최상단 강조 + 미입장 손님 즉시 전화용 대형 전체 전화번호 표시)
  3. 원터치 [📢 입장 호출] -> 집 미니PC 경유 솔라피 자동 문자 발송
  4. 원터치 [✅ 입장 완료] / [📢 재호출] / [❌ 노쇼·취소]
  5. 웨이팅 접수중/마감 원클릭 토글 + 현장 수기 대리 등록
================================================================================
"""

from __future__ import annotations

import datetime
import html
import re
from urllib.parse import unquote

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from store_registry import (
    get_gspread_client,
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
)
from ui_styles import apply_base_theme
from waiting_utils import (
    ACTIVE_STATUSES,
    STATUS_CALLED,
    STATUS_CANCELLED,
    STATUS_NOSHOW,
    STATUS_SEATED,
    STATUS_WAITING,
    elapsed_minutes_since,
    enqueue_waiting_sms,
    get_waiting_qr_url,
    get_waiting_ticket_url,
    is_valid_mobile_digits,
    kst_now,
    kst_today_str,
    load_waiting_today,
    normalize_phone,
    register_waiting_entry,
    update_waiting_status,
)

apply_base_theme(max_width=1280)
st.markdown(
    """
    <style>
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 1.35rem !important;
            padding-bottom: 2.2rem !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.55rem !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="column"],
        div[class*="st-key-wait_top_hdr"] div[data-testid="stColumn"] {
            display: flex !important;
            align-items: center !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="column"] > div,
        div[class*="st-key-wait_top_hdr"] div[data-testid="stColumn"] > div {
            width: 100% !important;
        }
        div[class*="st-key-wait_top_hdr"] [data-testid="stMarkdownContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-baseweb="select"] > div {
            min-height: 38px !important;
            height: 38px !important;
        }
        div[class*="st-key-wait_top_hdr"] .stButton > button {
            min-height: 38px !important;
            height: 38px !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
            white-space: nowrap !important;
        }

        /* ===== 실시간 계좌입금 · 지역화폐 전광판 ===== */
        @keyframes payLivePulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.35; transform: scale(0.82); }
        }
        .st-key-pay_ticker_slim {
            background: #F8FAFC !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 10px !important;
            padding: 0.36rem 0.72rem !important;
            margin: 0.25rem 0 0.45rem 0 !important;
        }
        .st-key-pay_ticker_box {
            background: #FFFFFF !important;
            border: 1.5px solid #CBD5E1 !important;
            border-radius: 12px !important;
            padding: 0.55rem 0.82rem 0.65rem 0.82rem !important;
            margin: 0.25rem 0 0.55rem 0 !important;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04) !important;
        }
        .st-key-pay_ticker_slim div[data-testid="stHorizontalBlock"],
        .st-key-pay_ticker_box div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.45rem !important;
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
        .st-key-pay_ticker_slim button,
        .st-key-pay_ticker_box button {
            min-height: 34px !important;
            height: 34px !important;
            padding: 0 0.65rem !important;
            font-size: 0.82rem !important;
            font-weight: 700 !important;
            border-radius: 8px !important;
            white-space: nowrap !important;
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
        }
        .pay-ticker-title {
            font-size: 0.9rem;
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
            font-size: 0.78rem;
            font-weight: 800;
            padding: 2px 8px;
            border-radius: 999px;
            white-space: nowrap;
        }
        .pay-pill-bank { background: #EFF6FF; color: #1D4ED8; border: 1px solid #93C5FD; }
        .pay-pill-chak { background: #ECFDF5; color: #047857; border: 1px solid #6EE7B7; }
        .pay-pill-alert { background: #FEF2F2; color: #DC2626; border: 1px solid #FCA5A5; }
        .pay-pill-ok { background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; }
        .pay-ticker-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(192px, 1fr));
            gap: 8px;
            margin-top: 0.2rem;
        }
        .pay-card {
            border-radius: 10px;
            padding: 0.52rem 0.72rem;
            display: flex;
            flex-direction: column;
            gap: 3px;
        }
        .pay-card-bank { background: #EFF6FF; border: 2px solid #3B82F6; }
        .pay-card-bank.pay-card-done { background: #F8FAFC; border: 1px solid #BFDBFE; opacity: 0.78; }
        .pay-card-chak { background: #ECFDF5; border: 2px solid #10B981; }
        .pay-card-chak.pay-card-done { background: #F8FAFC; border: 1px solid #A7F3D0; opacity: 0.78; }
        .pay-card-cancel { background: #FEF2F2; border: 2px solid #EF4444; }
        .pay-card-cancel.pay-card-done { background: #FFF5F5; border: 1px solid #FECACA; opacity: 0.78; }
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
        .pay-badge-new { font-size: 0.72rem; font-weight: 800; color: #DC2626; white-space: nowrap; }
        .pay-badge-done { font-size: 0.72rem; font-weight: 700; color: #64748B; white-space: nowrap; }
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
            font-size: 0.79rem;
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

        /* ===== 웨이팅 현황 KPI & 대형 전화번호 카드 ===== */
        .wait-kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 8px;
            margin: 0.3rem 0 0.7rem 0;
        }
        @media (max-width: 720px) {
            .wait-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        }
        .wait-kpi {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 0.56rem 0.85rem;
        }
        .wait-kpi-lbl { font-size: 0.76rem; font-weight: 700; color: #64748B; }
        .wait-kpi-val { font-size: 1.22rem; font-weight: 900; color: #0F172A; margin-top: 2px; }
        .wait-card-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 10px;
            margin-bottom: 0.35rem;
        }
        .wait-card-left {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 6px;
        }
        .wait-num-pill {
            display: inline-block;
            padding: 0.24rem 0.7rem;
            border-radius: 999px;
            font-size: 0.94rem;
            font-weight: 900;
            background: #0F172A;
            color: #FFFFFF;
        }
        .wait-num-pill-called {
            background: #059669;
        }
        .wait-name {
            font-size: 1.16rem;
            font-weight: 800;
            color: #0F172A;
            margin-left: 2px;
        }
        .wait-party {
            display: inline-block;
            padding: 0.18rem 0.58rem;
            border-radius: 6px;
            background: #EFF6FF;
            color: #1D4ED8;
            font-size: 0.9rem;
            font-weight: 800;
        }
        .wait-baby {
            display: inline-block;
            padding: 0.18rem 0.54rem;
            border-radius: 6px;
            background: #FEF3C7;
            color: #92400E;
            font-size: 0.82rem;
            font-weight: 800;
        }
        /* 전체 전화번호 대형 고시인성 배지 */
        .wait-phone-hero {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            margin-left: 6px;
            padding: 0.24rem 0.82rem;
            border-radius: 8px;
            background: #F1F5F9;
            border: 1.5px solid #94A3B8;
            color: #0F172A !important;
            font-size: 1.26rem;
            font-weight: 900;
            letter-spacing: 0.02em;
            font-variant-numeric: tabular-nums;
            text-decoration: none !important;
        }
        .wait-phone-hero:hover {
            background: #E2E8F0;
            border-color: #475569;
        }
        .wait-phone-hero-called {
            background: #FEF3C7;
            border: 2px solid #F59E0B;
            color: #92400E !important;
        }
        .wait-phone-empty {
            display: inline-block;
            margin-left: 6px;
            padding: 0.18rem 0.58rem;
            border-radius: 6px;
            background: #F8FAFC;
            border: 1px solid #CBD5E1;
            color: #64748B;
            font-size: 0.92rem;
            font-weight: 700;
        }
        .wait-meta {
            font-size: 0.84rem;
            color: #475569;
            margin: 2px 0 6px 0;
        }
        .wait-status-called {
            font-size: 0.84rem;
            font-weight: 800;
            color: #047857;
            background: #D1FAE5;
            padding: 0.22rem 0.68rem;
            border-radius: 999px;
        }
        .wait-status-wait {
            font-size: 0.84rem;
            font-weight: 800;
            color: #1D4ED8;
            background: #DBEAFE;
            padding: 0.22rem 0.68rem;
            border-radius: 999px;
        }
        /* 태블릿 터치 최적화: 호출·입장·취소 버튼 큼직하게 */
        div[class*="st-key-w_call_"] .stButton > button,
        div[class*="st-key-w_seat_"] .stButton > button,
        div[class*="st-key-w_recall_"] .stButton > button,
        div[class*="st-key-w_noshow_"] .stButton > button,
        div[class*="st-key-w_cancel_"] .stButton > button {
            min-height: 46px !important;
            font-size: 0.96rem !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

IS_DEDICATED_TABLET = "waiting_board" in st.query_params
if IS_DEDICATED_TABLET:
    st.markdown(
        """
        <style>
            [data-testid="stSidebar"], [data-testid="collapsedControl"],
            header[data-testid="stHeader"] { display: none !important; }
            .block-container, div[data-testid="stMainBlockContainer"] {
                padding-top: 0.85rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _md_html(raw_html: str) -> None:
    """빈 줄 + 4칸 들여쓰기로 인해 CommonMark가 HTML을 코드블록으로 오인하는 버그를 원천 차단합니다."""
    compact = "\n".join(line.strip() for line in raw_html.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def _play_tablet_chime(nonce: str):
    """외부 음원 없이 브라우저 내장 Web Audio API로 맑은 2음 벨소리(딩-동)를 울립니다."""
    components.html(
        f"""
        <script>
        (function() {{
            // nonce: {nonce}
            try {{
                var AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (!AudioCtx) return;
                var ctx = new AudioCtx();
                function tone(freq, startSec, durSec, gainVal) {{
                    var osc = ctx.createOscillator();
                    var g = ctx.createGain();
                    osc.type = "sine";
                    osc.frequency.setValueAtTime(freq, ctx.currentTime + startSec);
                    g.gain.setValueAtTime(0.001, ctx.currentTime + startSec);
                    g.gain.exponentialRampToValueAtTime(gainVal, ctx.currentTime + startSec + 0.02);
                    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + startSec + durSec);
                    osc.connect(g);
                    g.connect(ctx.destination);
                    osc.start(ctx.currentTime + startSec);
                    osc.stop(ctx.currentTime + startSec + durSec);
                }}
                tone(659.25, 0.0, 0.35, 0.28);
                tone(880.00, 0.22, 0.55, 0.30);
            }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
    )


# ==============================================================================
# 실시간 계좌입금 · 지역화폐 데이터 로더 및 확인 처리
# ==============================================================================
@st.cache_data(ttl=10, show_spinner=False)
def load_payment_log_only(db_key: str) -> pd.DataFrame:
    """실시간 전광판 전용 경량 로더 ('입금확인로그' 단일 탭만 10초 캐시로 조회)."""
    gc = get_gspread_client()
    ss = gc.open_by_key(db_key)
    try:
        rows = ss.values_get("'입금확인로그'!A:Z").get("values", [])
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


def mark_payments_confirmed(db_key: str, sheet_rows: list):
    """입금확인로그 탭의 선택된 행들의 확인여부를 '확인완료'로 일괄 변경합니다."""
    if not sheet_rows:
        return
    gc = get_gspread_client()
    ss = gc.open_by_key(db_key)
    ws = ss.worksheet("입금확인로그")
    headers = [c.strip() for c in ws.row_values(1)]
    status_idx = headers.index("확인여부") if "확인여부" in headers else 5
    col_letter = chr(ord("A") + status_idx)
    batch_payload = [
        {"range": f"{col_letter}{int(r_num)}", "values": [["확인완료"]]}
        for r_num in sheet_rows
    ]
    ws.batch_update(batch_payload, value_input_option="RAW")


def _prepare_payment_log_df(raw_df: pd.DataFrame) -> pd.DataFrame:
    if raw_df is None or raw_df.empty or "수신일시" not in raw_df.columns:
        return pd.DataFrame()
    tmp = raw_df.copy()
    raw_dt_str = tmp["수신일시"].astype(str).str.strip()
    dt_parsed = pd.to_datetime(raw_dt_str, format="mixed", errors="coerce")
    fallback_parsed = pd.to_datetime(raw_dt_str.str[:10], format="mixed", errors="coerce")
    tmp["_dt_sort"] = dt_parsed.fillna(fallback_parsed)
    tmp["_pay_day_ts"] = tmp["_dt_sort"].dt.floor("D")

    def _to_amt_int(v) -> int:
        digits = re.sub(r"[^\d-]", "", str(v))
        try:
            return int(digits) if digits and digits != "-" else 0
        except ValueError:
            return 0

    tmp["_amt_int"] = tmp["금액"].apply(_to_amt_int) if "금액" in tmp.columns else 0
    sort_cols = ["_dt_sort", "_sheet_row"] if "_sheet_row" in tmp.columns else ["_dt_sort"]
    return tmp.sort_values(sort_cols, ascending=[False] * len(sort_cols), na_position="last").reset_index(drop=True)


def _fmt_pay_gubun(g) -> str:
    gs = str(g).strip()
    if not gs:
        return "계좌입금"
    if "취소" in gs:
        return "지역화폐(취소)"
    if "chak" in gs.lower() or "상품권" in gs:
        return "지역화폐"
    return gs


# ==============================================================================
# 매장 선택 & 상단 제어 헤더
# ==============================================================================
STORES = load_all_stores()
store_names = list(STORES.keys())
_qp_store = unquote(str(st.query_params.get("waiting_board", "") or "")).strip()
if _qp_store in STORES:
    st.session_state["wait_store_sel"] = _qp_store
st.session_state.setdefault("wait_store_sel", store_names[0])
if st.session_state["wait_store_sel"] not in STORES:
    st.session_state["wait_store_sel"] = store_names[0]
st.session_state.setdefault("wait_sound_on", True)

_pre_store = st.session_state["wait_store_sel"]
_pre_cfg = load_store_settings(STORES[_pre_store]["db_id"], _pre_store)
_is_open_now = str(_pre_cfg.get("waiting_open", "TRUE")).strip().upper() != "FALSE"

with st.container(key="wait_top_hdr"):
    hc1, hc2, hc3, hc4, hc5 = st.columns([1.95, 0.82, 0.98, 0.82, 0.68], vertical_alignment="center")
    with hc1:
        st.markdown('<div class="app-title" style="white-space:nowrap;">▪&nbsp;&nbsp;웨이팅 호출 보드</div>', unsafe_allow_html=True)
    with hc2:
        selected_store = st.selectbox(
            "매장 선택",
            options=store_names,
            label_visibility="collapsed",
            key="wait_store_sel",
        )
    with hc3:
        toggle_lbl = "🟢 접수중 (마감)" if _is_open_now else "🔴 마감됨 (열기)"
        if st.button(toggle_lbl, width="stretch", key="wait_toggle_open"):
            target_db = STORES[selected_store]["db_id"]
            new_val = "FALSE" if _is_open_now else "TRUE"
            update_store_setting_keys(target_db, {"waiting_open": new_val}, store_name=selected_store)
            st.toast(
                "웨이팅 접수를 열었습니다." if new_val == "TRUE" else "웨이팅 접수를 마감했습니다.",
                icon=":material/check_circle:",
            )
            st.rerun()
    with hc4:
        snd_on = bool(st.session_state.get("wait_sound_on", True))
        snd_lbl = "🔔 알림음 ON" if snd_on else "🔕 알림음 OFF"
        if st.button(snd_lbl, width="stretch", key="wait_sound_toggle"):
            st.session_state["wait_sound_on"] = not snd_on
            if not snd_on:
                st.session_state["_wait_test_chime"] = kst_now().isoformat()
            st.rerun()
    with hc5:
        if st.button("새로고침", icon=":material/refresh:", width="stretch", key="wait_refresh_btn"):
            load_waiting_today.clear()
            load_payment_log_only.clear()
            load_store_settings.clear()
            st.rerun()

if st.session_state.pop("_wait_test_chime", None):
    _play_tablet_chime("manual_test")

store_cfg = STORES[selected_store]
db_id = store_cfg["db_id"]
app_cfg = load_store_settings(db_id, selected_store)
store_title = str(app_cfg.get("store_title") or selected_store).strip()
store_phone = str(app_cfg.get("store_phone") or "031-713-0342").strip()
from_phone = str(app_cfg.get("solapi_sender_phone") or "").strip()
waiting_sms_enabled = str(app_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"
show_pay_board = str(app_cfg.get("show_payment_board", "TRUE")).strip().upper() == "TRUE"
qr_url = get_waiting_qr_url(selected_store, app_cfg)

flash_msg = st.session_state.pop("wait_flash_msg", None)
if flash_msg:
    st.toast(flash_msg, icon=":material/check_circle:")


# ==============================================================================
# 실시간 계좌입금 · 지역화폐 전체 내역 조회 다이얼로그
# ==============================================================================
@st.dialog("실시간 계좌입금 · 지역화폐 결제 확인", width="large")
def open_payment_dialog():
    today_dt = kst_now().date()
    live_raw_pay = load_payment_log_only(db_id)
    live_all_pay_df = _prepare_payment_log_df(live_raw_pay)

    pay_mode_key = f"wait_dlg_pay_mode_{selected_store}"
    pay_date_key = f"wait_dlg_pay_date_{selected_store}"
    pay_start_key = f"wait_dlg_pay_start_{selected_store}"
    pay_end_key = f"wait_dlg_pay_end_{selected_store}"

    st.session_state.setdefault(pay_mode_key, "날짜별")
    st.session_state.setdefault(pay_date_key, today_dt)
    st.session_state.setdefault(pay_start_key, today_dt - datetime.timedelta(days=6))
    st.session_state.setdefault(pay_end_key, today_dt)

    if st.session_state[pay_date_key] > today_dt:
        st.session_state[pay_date_key] = today_dt

    def _shift_pay_date(delta_days: int):
        cur_d = st.session_state.get(pay_date_key, today_dt)
        nxt_d = cur_d + datetime.timedelta(days=delta_days)
        st.session_state[pay_date_key] = min(today_dt, nxt_d)

    def _reset_pay_today():
        st.session_state[pay_date_key] = today_dt

    biz_only = app_cfg.get("payment_biz_hours_only", "TRUE").upper() == "TRUE"
    ref_dt_for_biz = (
        st.session_state.get(pay_date_key, today_dt)
        if st.session_state.get(pay_mode_key) == "날짜별"
        else today_dt
    )
    if biz_only:
        if ref_dt_for_biz.weekday() >= 5:
            wk_s = app_cfg.get("payment_wknd_biz_start", "12:00")
            wk_e = app_cfg.get("payment_wknd_biz_end", "22:00")
            brk_s = app_cfg.get("payment_wknd_break_start", "15:00").strip()
            brk_e = app_cfg.get("payment_wknd_break_end", "17:00").strip()
            brk_txt = f", 브레이크 {brk_s}~{brk_e} 제외" if (brk_s and brk_e) else ""
            biz_info_txt = f"주말 영업시간({wk_s}~{wk_e}{brk_txt}) 내 "
        else:
            wd_s = app_cfg.get("payment_biz_start", "16:00")
            wd_e = app_cfg.get("payment_biz_end", "22:00")
            biz_info_txt = f"평일 영업시간({wd_s}~{wd_e}) 내 "
    else:
        biz_info_txt = ""

    st.caption(f"{biz_info_txt}우리은행 계좌입금 및 지역화폐 결제 알림만 자동 기록됩니다.")

    pay_mode_opts = ["날짜별", "최근 7일", "이번 달", "기간 선택"]
    pay_mode = (
        st.segmented_control(
            "조회 범위",
            options=pay_mode_opts,
            key=pay_mode_key,
            label_visibility="collapsed",
            width="stretch",
        )
        or "날짜별"
    )

    weekdays_short = ["월", "화", "수", "목", "금", "토", "일"]
    if pay_mode == "날짜별":
        dc1, dc2, dc3, dc4 = st.columns([1.6, 0.8, 0.7, 0.8], vertical_alignment="center")
        with dc1:
            sel_pay_date = st.date_input(
                "입금 조회 날짜",
                max_value=today_dt,
                key=pay_date_key,
                label_visibility="collapsed",
            )
        with dc2:
            st.button("◀ 전일", key=f"wait_dlg_pay_prev_{selected_store}", on_click=_shift_pay_date, args=(-1,), width="stretch")
        with dc3:
            st.button(
                "오늘",
                key=f"wait_dlg_pay_tdy_{selected_store}",
                on_click=_reset_pay_today,
                disabled=(sel_pay_date == today_dt),
                width="stretch",
            )
        with dc4:
            st.button(
                "익일 ▶",
                key=f"wait_dlg_pay_next_{selected_store}",
                on_click=_shift_pay_date,
                args=(1,),
                disabled=(sel_pay_date >= today_dt),
                width="stretch",
            )
        s_filter_dt, e_filter_dt = sel_pay_date, sel_pay_date
        tdy_tag = " · 오늘" if sel_pay_date == today_dt else ""
        period_label = f"{sel_pay_date.strftime('%Y-%m-%d')} ({weekdays_short[sel_pay_date.weekday()]}){tdy_tag}"
    elif pay_mode == "최근 7일":
        s_filter_dt, e_filter_dt = today_dt - datetime.timedelta(days=6), today_dt
        period_label = f"{s_filter_dt.strftime('%m/%d')} ~ {e_filter_dt.strftime('%m/%d')} (최근 7일)"
    elif pay_mode == "이번 달":
        s_filter_dt, e_filter_dt = today_dt.replace(day=1), today_dt
        period_label = f"{s_filter_dt.strftime('%Y-%m-%d')} ~ {e_filter_dt.strftime('%m/%d')} (이번 달)"
    else:
        rc1, rc2 = st.columns(2)
        with rc1:
            d_s = st.date_input("시작일", max_value=today_dt, key=pay_start_key)
        with rc2:
            d_e = st.date_input("종료일", max_value=today_dt, key=pay_end_key)
        s_filter_dt, e_filter_dt = (d_s, d_e) if d_s <= d_e else (d_e, d_s)
        period_label = f"{s_filter_dt.strftime('%Y-%m-%d')} ~ {e_filter_dt.strftime('%Y-%m-%d')}"

    if not live_all_pay_df.empty:
        s_ts, e_ts = pd.Timestamp(s_filter_dt), pd.Timestamp(e_filter_dt)
        mask = (live_all_pay_df["_pay_day_ts"] >= s_ts) & (live_all_pay_df["_pay_day_ts"] <= e_ts)
        view_pay_df = live_all_pay_df[mask].reset_index(drop=True)
    else:
        view_pay_df = pd.DataFrame()

    view_pending_rows = []
    if not view_pay_df.empty and "확인여부" in view_pay_df.columns and "_sheet_row" in view_pay_df.columns:
        view_pending_rows = view_pay_df[view_pay_df["확인여부"].astype(str).str.strip() != "확인완료"]["_sheet_row"].tolist()
    elif not view_pay_df.empty and "_sheet_row" in view_pay_df.columns:
        view_pending_rows = view_pay_df["_sheet_row"].tolist()
    view_pending_cnt = len(view_pending_rows)

    pb_c1, pb_c2 = st.columns(2)
    with pb_c1:
        st.button(
            "내역 새로고침",
            key=f"wait_dlg_refresh_pay_{selected_store}",
            on_click=lambda: load_payment_log_only.clear(db_id),
            width="stretch",
        )
    with pb_c2:
        if view_pending_cnt > 0:
            if st.button(
                f"미확인 {view_pending_cnt}건 확인완료",
                key=f"wait_dlg_confirm_pay_{selected_store}",
                type="primary",
                width="stretch",
            ):
                with st.spinner("확인 처리 중..."):
                    mark_payments_confirmed(db_id, view_pending_rows)
                    load_payment_log_only.clear(db_id)
                    st.session_state["wait_flash_msg"] = f"[{period_label}] 계좌입금·지역화폐 미확인 {view_pending_cnt}건을 확인완료 처리했습니다."
                    st.rerun()
        else:
            st.button("미확인 내역 없음", key=f"wait_dlg_confirm_pay_done_{selected_store}", disabled=True, width="stretch")

    if view_pay_df.empty:
        empty_msg = (
            "오늘 수신된 계좌입금 또는 지역화폐 결제 내역이 아직 없습니다."
            if (pay_mode == "날짜별" and s_filter_dt == today_dt)
            else f"선택한 기간({period_label})에 기록된 계좌입금·지역화폐 내역이 없습니다."
        )
        st.info(empty_msg)
    else:
        def _fmt_pay_amt(v):
            digits = re.sub(r"[^\d-]", "", str(v))
            try:
                return f"{int(digits):,}원" if digits and digits != "-" else str(v)
            except ValueError:
                return str(v)

        def _fmt_pay_dt(row_idx):
            dt_val = view_pay_df.at[row_idx, "_dt_sort"] if "_dt_sort" in view_pay_df.columns else pd.NaT
            if pd.notna(dt_val):
                return dt_val.strftime("%Y-%m-%d %H:%M:%S")
            return str(view_pay_df.at[row_idx, "수신일시"]).strip()

        gubun_fmt_series = view_pay_df.get("구분", pd.Series([""] * len(view_pay_df))).apply(_fmt_pay_gubun)
        amt_series = view_pay_df["_amt_int"]

        bank_mask = gubun_fmt_series == "계좌입금"
        chak_mask = gubun_fmt_series == "지역화폐"
        cancel_mask = gubun_fmt_series == "지역화폐(취소)"

        bank_cnt, bank_sum = int(bank_mask.sum()), int(amt_series[bank_mask].sum())
        chak_cnt, chak_sum = int(chak_mask.sum()), int(amt_series[chak_mask].sum())
        cancel_cnt, cancel_sum = int(cancel_mask.sum()), int(amt_series[cancel_mask].abs().sum())
        net_sum = bank_sum + chak_sum - cancel_sum
        chak_net_sum = chak_sum - cancel_sum

        cancel_badge = (
            f' <span style="color:#DC2626; font-size:0.78rem; font-weight:700;">(취소 {cancel_cnt}건 -{cancel_sum:,}원)</span>'
            if cancel_cnt > 0
            else ""
        )
        _md_html(
            f"""
            <div style="margin:0.15rem 0 0.45rem 0;">
                <div style="font-size:0.84rem; font-weight:800; color:#334155; margin-bottom:0.35rem;">📅 {html.escape(period_label)}</div>
                <div style="display:flex; flex-wrap:wrap; gap:8px;">
                    <div style="flex:1 1 180px; background:#F8FAFC; border:1.5px solid #CBD5E1; border-radius:9px; padding:0.5rem 0.78rem;">
                        <div style="font-size:0.76rem; font-weight:700; color:#475569;">순합계 ({len(view_pay_df)}건)</div>
                        <div style="font-size:1.08rem; font-weight:800; color:#0F172A; margin-top:2px;">{net_sum:,}원</div>
                    </div>
                    <div style="flex:1 1 180px; background:#EFF6FF; border:1.5px solid #93C5FD; border-radius:9px; padding:0.5rem 0.78rem;">
                        <div style="font-size:0.76rem; font-weight:800; color:#1D4ED8;">🏦 계좌입금 ({bank_cnt}건)</div>
                        <div style="font-size:1.08rem; font-weight:800; color:#1E3A8A; margin-top:2px;">{bank_sum:,}원</div>
                    </div>
                    <div style="flex:1 1 180px; background:#ECFDF5; border:1.5px solid #6EE7B7; border-radius:9px; padding:0.5rem 0.78rem;">
                        <div style="font-size:0.76rem; font-weight:800; color:#047857;">🎫 지역화폐 ({chak_cnt}건){cancel_badge}</div>
                        <div style="font-size:1.08rem; font-weight:800; color:#065F46; margin-top:2px;">{chak_net_sum:,}원</div>
                    </div>
                </div>
            </div>
            """
        )

        pay_type_filter = (
            st.segmented_control(
                "결제 구분 필터",
                options=["전체", "계좌입금", "지역화폐"],
                default="전체",
                key=f"wait_dlg_pay_type_filter_{selected_store}",
                label_visibility="collapsed",
                width="stretch",
            )
            or "전체"
        )

        def _fmt_gubun_badge(g_str: str) -> str:
            if g_str == "계좌입금":
                return "🏦 계좌입금"
            if g_str == "지역화폐":
                return "🎫 지역화폐"
            if g_str == "지역화폐(취소)":
                return "⚠️ 지역화폐(취소)"
            return g_str

        pay_disp = pd.DataFrame({
            "일시": [_fmt_pay_dt(i) for i in range(len(view_pay_df))],
            "구분": gubun_fmt_series.apply(_fmt_gubun_badge),
            "입금자 / 상세": view_pay_df.get("입금자_상세", pd.Series([""] * len(view_pay_df))),
            "금액": view_pay_df.get("금액", pd.Series([""] * len(view_pay_df))).apply(_fmt_pay_amt),
            "상태": view_pay_df.get("확인여부", pd.Series(["대기"] * len(view_pay_df))).apply(
                lambda x: "✓ 확인완료" if str(x).strip() == "확인완료" else "● 미확인"
            ),
        })

        if pay_type_filter == "계좌입금":
            pay_disp = pay_disp[gubun_fmt_series.values == "계좌입금"].reset_index(drop=True)
        elif pay_type_filter == "지역화폐":
            pay_disp = pay_disp[gubun_fmt_series.values != "계좌입금"].reset_index(drop=True)
        else:
            pay_disp = pay_disp.reset_index(drop=True)

        if pay_disp.empty:
            st.info(f"선택한 구분({pay_type_filter})에 해당하는 내역이 없습니다.")
        else:
            def _style_pay_row(row):
                g_val = str(row["구분"])
                s_val = str(row["상태"])
                if "취소" in g_val:
                    bg = "background-color: #FEF2F2;"
                    g_css = f"{bg} color: #B91C1C; font-weight: 800;"
                    amt_css = f"{bg} color: #B91C1C; font-weight: 800;"
                elif "지역화폐" in g_val:
                    bg = "background-color: #ECFDF5;"
                    g_css = f"{bg} color: #047857; font-weight: 800;"
                    amt_css = f"{bg} color: #065F46; font-weight: 800;"
                else:
                    bg = "background-color: #EFF6FF;"
                    g_css = f"{bg} color: #1D4ED8; font-weight: 800;"
                    amt_css = f"{bg} color: #1E3A8A; font-weight: 800;"
                st_css = (
                    f"{bg} color: #D97706; font-weight: 700;"
                    if "미확인" in s_val
                    else f"{bg} color: #64748B;"
                )
                return [
                    f"{bg} color: #334155;",
                    g_css,
                    f"{bg} color: #0F172A; font-weight: 600;",
                    amt_css,
                    st_css,
                ]

            styled_pay = pay_disp.style.apply(_style_pay_row, axis=1)
            st.dataframe(styled_pay, width="stretch", hide_index=True, row_height=34)


# ==============================================================================
# 실시간 계좌입금 · 지역화폐 전광판 프래그먼트 (12초 자동갱신)
# ==============================================================================
@st.fragment(run_every="12s")
def render_live_payment_ticker():
    now_kst = kst_now()
    tdy = now_kst.date()
    tdy_ts = pd.Timestamp(tdy)
    now_hm_s = now_kst.strftime("%H:%M:%S")

    try:
        raw_df = load_payment_log_only(db_id)
    except Exception:
        with st.container(key="pay_ticker_slim"):
            c_l, c_p = st.columns([4.6, 0.9], vertical_alignment="center")
            with c_l:
                _md_html(
                    f"""
                    <div class="pay-ticker-head" title="마지막 시도: {now_hm_s}">
                        <span class="pay-live-dot" style="background:#F59E0B;"></span>
                        <span class="pay-ticker-title">실시간 입금·지역화폐</span>
                        <span class="pay-ticker-meta">연결 재시도 중...</span>
                    </div>
                    """
                )
            with c_p:
                if st.button("입금내역", key=f"wait_pay_retry_open_{selected_store}", width="stretch"):
                    open_payment_dialog()
        return

    all_df = _prepare_payment_log_df(raw_df)
    tdy_df = (
        all_df[all_df["_pay_day_ts"] == tdy_ts].reset_index(drop=True)
        if not all_df.empty
        else pd.DataFrame()
    )

    p_rows = []
    if not tdy_df.empty and "확인여부" in tdy_df.columns and "_sheet_row" in tdy_df.columns:
        p_rows = tdy_df[tdy_df["확인여부"].astype(str).str.strip() != "확인완료"]["_sheet_row"].tolist()
    elif not tdy_df.empty and "_sheet_row" in tdy_df.columns:
        p_rows = tdy_df["_sheet_row"].tolist()
    p_cnt = len(p_rows)

    # 신규 입금/지역화폐 수신 시 알림음 & 토스트 알림
    seen_pay_key = f"_pay_seen_{selected_store}_{tdy.isoformat()}"
    cur_pay_rows = set(int(r) for r in tdy_df["_sheet_row"].tolist()) if (not tdy_df.empty and "_sheet_row" in tdy_df.columns) else set()
    if seen_pay_key not in st.session_state:
        st.session_state[seen_pay_key] = set(cur_pay_rows)
    else:
        new_pays = cur_pay_rows - st.session_state[seen_pay_key]
        st.session_state[seen_pay_key] = st.session_state[seen_pay_key] | cur_pay_rows
        if new_pays:
            if st.session_state.get("wait_sound_on", True):
                _play_tablet_chime(f"pay_{now_kst.timestamp()}_{len(new_pays)}")
            st.toast(f"💳 새 입금·지역화폐 결제 {len(new_pays)}건이 수신되었습니다!", icon=":material/payments:")

    if tdy_df.empty:
        with st.container(key="pay_ticker_slim"):
            c_l, c_p = st.columns([4.6, 0.9], vertical_alignment="center")
            with c_l:
                _md_html(
                    f"""
                    <div class="pay-ticker-head" title="12초 자동갱신 · {now_hm_s} 기준">
                        <span class="pay-live-dot"></span>
                        <span class="pay-ticker-title">실시간 계좌입금 · 지역화폐 대기중</span>
                        <span class="pay-ticker-meta">결제 수신 시 이 자리에 즉시 표시됩니다</span>
                    </div>
                    """
                )
            with c_p:
                if st.button("입금내역", key=f"wait_ticker_open_empty_{selected_store}", width="stretch"):
                    st.session_state[f"wait_dlg_pay_mode_{selected_store}"] = "날짜별"
                    st.session_state[f"wait_dlg_pay_date_{selected_store}"] = tdy
                    open_payment_dialog()
        return

    gubun_s = tdy_df.get("구분", pd.Series([""] * len(tdy_df))).apply(_fmt_pay_gubun)
    amt_s = tdy_df["_amt_int"]
    bank_mask = gubun_s == "계좌입금"
    chak_mask = gubun_s == "지역화폐"
    cancel_mask = gubun_s == "지역화폐(취소)"

    bank_cnt, bank_sum = int(bank_mask.sum()), int(amt_s[bank_mask].sum())
    chak_cnt, chak_sum = int(chak_mask.sum()), int(amt_s[chak_mask].sum())
    cancel_cnt, cancel_sum = int(cancel_mask.sum()), int(amt_s[cancel_mask].abs().sum())
    chak_net = chak_sum - cancel_sum

    status_pill = (
        f'<span class="pay-pill pay-pill-alert">● 미확인 {p_cnt}건</span>'
        if p_cnt > 0
        else '<span class="pay-pill pay-pill-ok">✓ 확인완료</span>'
    )
    cancel_txt = f" (취소 {cancel_cnt})" if cancel_cnt > 0 else ""

    header_html = (
        f'<div class="pay-ticker-head" title="12초 자동갱신 · {now_hm_s} 기준">'
        f'<span class="pay-live-dot"></span>'
        f'<span class="pay-ticker-title">실시간 입금·지역화폐</span>'
        f'<span class="pay-pill pay-pill-bank">🏦 입금 {bank_cnt}건 · {bank_sum:,}원</span>'
        f'<span class="pay-pill pay-pill-chak">🎫 지역화폐 {chak_cnt}건 · {chak_net:,}원{cancel_txt}</span>'
        f'{status_pill}'
        f'</div>'
    )

    fold_key = f"_wait_pay_folded_{selected_store}"
    # 미확인 건이 새로 생기면 접혀 있어도 자동으로 펼쳐서 바로 확인 가능하게 처리
    if p_cnt > 0:
        st.session_state[fold_key] = False
    is_folded = bool(st.session_state.get(fold_key, False))

    with st.container(key="pay_ticker_slim" if is_folded else "pay_ticker_box"):
        if p_cnt > 0:
            c_l, c_ok, c_p = st.columns([3.8, 1.05, 0.85], vertical_alignment="center")
            with c_l:
                _md_html(header_html)
            with c_ok:
                if st.button(
                    f"✓ {p_cnt}건 확인",
                    key=f"wait_ticker_confirm_{selected_store}",
                    type="primary",
                    width="stretch",
                ):
                    with st.spinner("확인 처리 중..."):
                        mark_payments_confirmed(db_id, p_rows)
                        load_payment_log_only.clear(db_id)
                    st.rerun(scope="fragment")
            with c_p:
                if st.button("전체내역", key=f"wait_ticker_open_{selected_store}", width="stretch"):
                    st.session_state[f"wait_dlg_pay_mode_{selected_store}"] = "날짜별"
                    st.session_state[f"wait_dlg_pay_date_{selected_store}"] = tdy
                    open_payment_dialog()
        else:
            c_l, c_fold, c_p = st.columns([3.95, 0.82, 0.85], vertical_alignment="center")
            with c_l:
                _md_html(header_html)
            with c_fold:
                fold_lbl = "카드 보기" if is_folded else "카드 접기"
                if st.button(fold_lbl, key=f"wait_ticker_fold_{selected_store}", width="stretch"):
                    st.session_state[fold_key] = not is_folded
                    st.rerun(scope="fragment")
            with c_p:
                if st.button("전체내역", key=f"wait_ticker_open_{selected_store}", width="stretch"):
                    st.session_state[f"wait_dlg_pay_mode_{selected_store}"] = "날짜별"
                    st.session_state[f"wait_dlg_pay_date_{selected_store}"] = tdy
                    open_payment_dialog()

        if not is_folded:
            max_cards = 6
            cards_html = []
            for idx in range(min(len(tdy_df), max_cards)):
                row = tdy_df.iloc[idx]
                gubun = _fmt_pay_gubun(row.get("구분", ""))
                amt_v = int(row.get("_amt_int", 0))
                is_done = str(row.get("확인여부", "")).strip() == "확인완료"
                dt_v = row.get("_dt_sort", pd.NaT)
                time_str = dt_v.strftime("%H:%M") if pd.notna(dt_v) else str(row.get("수신일시", ""))[-8:-3]

                payer_raw = str(row.get("입금자_상세", "") or "").strip()
                if not payer_raw or payer_raw.lower() == "nan":
                    payer_raw = str(row.get("입금자", "") or "").strip()
                if not payer_raw or payer_raw.lower() == "nan":
                    payer_raw = "지역화폐 QR" if "지역화폐" in gubun else "-"
                payer_esc = html.escape(payer_raw)

                if gubun == "지역화폐(취소)":
                    card_cls, tag_cls, amt_cls = "pay-card-cancel", "pay-tag-cancel", "pay-amt-cancel"
                    tag_lbl = "⚠️ 취소"
                    amt_str = f"-{abs(amt_v):,}원"
                elif gubun == "지역화폐":
                    card_cls, tag_cls, amt_cls = "pay-card-chak", "pay-tag-chak", "pay-amt-chak"
                    tag_lbl = "🎫 지역화폐"
                    amt_str = f"{amt_v:,}원"
                else:
                    card_cls, tag_cls, amt_cls = "pay-card-bank", "pay-tag-bank", "pay-amt-bank"
                    tag_lbl = "🏦 계좌입금"
                    amt_str = f"{amt_v:,}원"

                done_cls = " pay-card-done" if is_done else ""
                st_badge = (
                    '<span class="pay-badge-done">✓ 확인</span>'
                    if is_done
                    else '<span class="pay-badge-new">● 미확인</span>'
                )

                cards_html.append(
                    f'<div class="pay-card {card_cls}{done_cls}">'
                    f'<div class="pay-card-top"><span class="pay-card-tag {tag_cls}">{tag_lbl}</span>{st_badge}</div>'
                    f'<div class="pay-card-amt {amt_cls}">{amt_str}</div>'
                    f'<div class="pay-card-foot">'
                    f'<span class="pay-card-payer" title="{payer_esc}">{payer_esc}</span>'
                    f'<span class="pay-card-time">{html.escape(time_str)}</span>'
                    f'</div>'
                    f'</div>'
                )

            more_html = (
                f'<div class="pay-ticker-more">오늘 총 {len(tdy_df)}건 중 최근 {max_cards}건 표시 · 이전 내역은 우측 <b>전체내역</b>에서 확인</div>'
                if len(tdy_df) > max_cards
                else ""
            )
            _md_html(f'<div class="pay-ticker-grid">{"".join(cards_html)}</div>{more_html}')


if show_pay_board:
    render_live_payment_ticker()


# ==============================================================================
# 실시간 웨이팅 호출 보드 프래그먼트 (10초 자동갱신)
# ==============================================================================
@st.fragment(run_every="10s")
def render_live_waiting_board():
    today_str = kst_today_str()
    now_dt = kst_now()
    try:
        df_today = load_waiting_today(db_id, today_str)
    except Exception as e:
        st.error(f"웨이팅 시트 로드 오류: {e}")
        return

    waiting_df = df_today[df_today["상태"] == STATUS_WAITING] if not df_today.empty else df_today
    called_df = df_today[df_today["상태"] == STATUS_CALLED] if not df_today.empty else df_today
    seated_df = df_today[df_today["상태"] == STATUS_SEATED] if not df_today.empty else df_today
    closed_df = (
        df_today[df_today["상태"].isin((STATUS_NOSHOW, STATUS_CANCELLED))]
        if not df_today.empty
        else df_today
    )

    # 신규 웨이팅 손님 유입 감지 시 '딩-동' 차임벨 자동 재생
    seen_key = f"_wait_seen_{selected_store}_{today_str}"
    cur_waiting_ids = set(waiting_df["대기ID"].astype(str).tolist()) if not waiting_df.empty else set()
    if seen_key not in st.session_state:
        st.session_state[seen_key] = set(cur_waiting_ids)
    else:
        newly_arrived = cur_waiting_ids - st.session_state[seen_key]
        st.session_state[seen_key] = st.session_state[seen_key] | cur_waiting_ids
        if newly_arrived and st.session_state.get("wait_sound_on", True):
            _play_tablet_chime(f"{now_dt.timestamp()}_{len(newly_arrived)}")
            st.toast(f"🆕 새 웨이팅 {len(newly_arrived)}팀이 접수되었습니다!", icon=":material/notifications_active:")

    active_people = (
        int(df_today[df_today["상태"].isin(ACTIVE_STATUSES)]["인원수"].sum())
        if not df_today.empty
        else 0
    )

    _md_html(
        f"""
        <div class="wait-kpi-grid">
            <div class="wait-kpi" style="border-top:3px solid #2563EB;">
                <div class="wait-kpi-lbl">대기 중</div>
                <div class="wait-kpi-val">{len(waiting_df)}팀 <span style="font-size:0.82rem;color:#64748B;font-weight:700;">(활성 총 {active_people}명)</span></div>
            </div>
            <div class="wait-kpi" style="border-top:3px solid #059669;">
                <div class="wait-kpi-lbl">입장 호출 중</div>
                <div class="wait-kpi-val">{len(called_df)}팀</div>
            </div>
            <div class="wait-kpi" style="border-top:3px solid #0F172A;">
                <div class="wait-kpi-lbl">오늘 입장 완료</div>
                <div class="wait-kpi-val">{len(seated_df)}팀</div>
            </div>
            <div class="wait-kpi" style="border-top:3px solid #94A3B8;">
                <div class="wait-kpi-lbl">취소 · 노쇼</div>
                <div class="wait-kpi-val">{len(closed_df)}팀</div>
            </div>
        </div>
        """
    )

    # 호출중을 최상단에, 그 아래 대기중을 순서대로 표시
    if not df_today.empty:
        active_list = df_today[df_today["상태"].isin(ACTIVE_STATUSES)].copy()
        active_list["_ord"] = active_list["상태"].apply(lambda s: 0 if s == STATUS_CALLED else 1)
        active_list = active_list.sort_values(["_ord", "대기번호"]).reset_index(drop=True)
    else:
        active_list = df_today

    if active_list.empty:
        with st.container(border=True):
            _md_html(
                f"""
                <div style="text-align:center;padding:1.4rem 0.5rem;color:#64748B;">
                    <div style="font-size:1.05rem;font-weight:800;color:#334155;">현재 대기 중인 손님이 없습니다</div>
                    <div style="font-size:0.82rem;margin-top:4px;">입구 키오스크 또는 QR({html.escape(qr_url)})로 등록되면 10초 내 자동으로 표시됩니다. (기준 {now_dt.strftime("%H:%M:%S")})</div>
                </div>
                """
            )
    else:
        for _, row in active_list.iterrows():
            wid = str(row["대기ID"])
            num = int(row["대기번호"])
            name = str(row["성함"])
            party = int(row["인원수"])
            baby = str(row["유아의자"]).upper() == "Y"
            raw_phone = str(row["연락처"]).strip()
            digits_p, formatted_p = normalize_phone(raw_phone)
            disp_phone = formatted_p if formatted_p else (raw_phone or "번호없음")
            status = str(row["상태"])
            reg_t = str(row["등록시각"])[:5]
            call_t = str(row["호출시각"])[:5]
            memo = str(row["비고"]).strip()
            sms_st = str(row["문자상태"]).strip()

            waited_m = elapsed_minutes_since(today_str, str(row["등록시각"]), now_dt)
            called_m = elapsed_minutes_since(today_str, str(row["호출시각"]), now_dt) if status == STATUS_CALLED else 0

            is_called = status == STATUS_CALLED
            pill_cls = "wait-num-pill wait-num-pill-called" if is_called else "wait-num-pill"
            phone_cls = "wait-phone-hero wait-phone-hero-called" if is_called else "wait-phone-hero"
            st_badge = (
                f'<span class="wait-status-called">📢 호출중 ({called_m}분 경과)</span>'
                if is_called
                else f'<span class="wait-status-wait">⏳ 대기 {waited_m}분째</span>'
            )

            name_esc = html.escape(name)
            baby_html = '<span class="wait-baby">👶 아기의자</span>' if baby else ""
            phone_hero_html = (
                f'<a href="tel:{digits_p}" class="{phone_cls}">📞 {html.escape(disp_phone)}</a>'
                if is_valid_mobile_digits(digits_p)
                else f'<span class="wait-phone-empty">{html.escape(disp_phone)}</span>'
            )
            memo_html = f" · 메모: <b>{html.escape(memo)}</b>" if memo else ""
            sms_html = f' · <span style="color:#64748B;">({html.escape(sms_st)})</span>' if sms_st else ""

            with st.container(border=True):
                _md_html(
                    f"""
                    <div class="wait-card-head">
                        <div class="wait-card-left">
                            <span class="{pill_cls}">#{num:02d}</span>
                            <span class="wait-name">{name_esc}</span>
                            <span class="wait-party">{party}명</span>{baby_html}{phone_hero_html}
                        </div>
                        <div>{st_badge}</div>
                    </div>
                    <div class="wait-meta">
                        접수 {html.escape(reg_t)}{f' · 호출 {html.escape(call_t)}' if is_called and call_t else ''}{memo_html}{sms_html}
                    </div>
                    """
                )

                if not is_called:
                    b1, b2, b3 = st.columns([1.4, 1.0, 0.8])
                    with b1:
                        if st.button("📢 입장 호출 (문자)", type="primary", width="stretch", key=f"w_call_{wid}"):
                            t_row = update_waiting_status(
                                db_id, wid, STATUS_CALLED, sms_note="입장호출 문자 요청" if waiting_sms_enabled else "호출됨"
                            )
                            if t_row and waiting_sms_enabled:
                                enqueue_waiting_sms(
                                    db_id=db_id,
                                    store_name=store_title,
                                    event_type="called",
                                    ticket=t_row,
                                    store_phone=store_phone,
                                    from_phone=from_phone,
                                )
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 입장 호출 문자를 발송 요청했습니다."
                            st.rerun()
                    with b2:
                        if st.button("✅ 바로 입장", width="stretch", key=f"w_seat_direct_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_SEATED)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 입장 완료 처리했습니다."
                            st.rerun()
                    with b3:
                        if st.button("❌ 취소", width="stretch", key=f"w_cancel_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_CANCELLED)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 대기를 취소했습니다."
                            st.rerun()
                else:
                    b1, b2, b3 = st.columns([1.4, 1.0, 0.8])
                    with b1:
                        if st.button("✅ 입장 완료", type="primary", width="stretch", key=f"w_seat_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_SEATED)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 입장 완료!"
                            st.rerun()
                    with b2:
                        if st.button("📢 재호출 문자", width="stretch", key=f"w_recall_{wid}"):
                            t_row = update_waiting_status(db_id, wid, STATUS_CALLED, sms_note="재호출 문자 요청")
                            if t_row and waiting_sms_enabled:
                                enqueue_waiting_sms(
                                    db_id=db_id,
                                    store_name=store_title,
                                    event_type="recalled",
                                    ticket=t_row,
                                    store_phone=store_phone,
                                    from_phone=from_phone,
                                )
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 재호출 문자를 요청했습니다."
                            st.rerun()
                    with b3:
                        if st.button("❌ 노쇼", width="stretch", key=f"w_noshow_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_NOSHOW)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 노쇼 처리했습니다."
                            st.rerun()

    # 오늘 완료·취소 내역 (전체 전화번호 포함)
    done_df = df_today[~df_today["상태"].isin(ACTIVE_STATUSES)] if not df_today.empty else df_today
    if not done_df.empty:
        with st.expander(f"📋 오늘 처리 완료 · 취소 내역 ({len(done_df)}건)", expanded=False):
            disp = done_df[["대기번호", "등록시각", "성함", "인원수", "연락처", "상태", "호출시각", "완료시각", "비고"]].copy()
            disp["등록시각"] = disp["등록시각"].str[:5]
            disp["호출시각"] = disp["호출시각"].str[:5]
            disp["완료시각"] = disp["완료시각"].str[:5]
            disp["연락처"] = disp["연락처"].apply(lambda p: normalize_phone(p)[1] or str(p))
            st.dataframe(disp, width="stretch", hide_index=True)


render_live_waiting_board()

st.write("")

# ==============================================================================
# 현장 수기 대리 등록 (키오스크·QR 사용이 어려운 어르신·워크인 손님용)
# ==============================================================================
with st.expander("➕ 현장 수기 등록 (태블릿·QR 사용이 어려운 손님 대리 접수)", expanded=False):
    with st.form("staff_manual_waiting_form", clear_on_submit=True):
        mc1, mc2, mc3, mc4 = st.columns([1.2, 0.8, 1.4, 0.8])
        with mc1:
            m_name = st.text_input("성함", placeholder="예: 김철수", max_chars=20)
        with mc2:
            m_party = st.number_input("인원", min_value=1, max_value=30, value=2, step=1)
        with mc3:
            m_phone = st.text_input("휴대폰 번호 (선택·문자발송용)", placeholder="010-1234-5678", max_chars=20)
        with mc4:
            st.write("")
            m_baby = st.checkbox("아기의자", value=False)
        m_memo = st.text_input("메모 (선택)", placeholder="예: 매장 앞 대기중", max_chars=60)
        m_sub = st.form_submit_button("현장 대기 추가", type="primary", width="stretch")

    if m_sub:
        if not m_name.strip():
            st.error("성함을 입력해 주세요.")
        else:
            digits, _ = normalize_phone(m_phone)
            if m_phone.strip() and not is_valid_mobile_digits(digits):
                st.error("휴대폰 번호 형식이 올바르지 않습니다. (번호가 없으면 비워두고 등록 가능)")
            else:
                ticket, is_existing, ahead, total_act = register_waiting_entry(
                    db_id=db_id,
                    name=m_name.strip(),
                    party_size=int(m_party),
                    phone=m_phone.strip(),
                    baby_chair=m_baby,
                    memo=m_memo.strip(),
                    source="수기",
                )
                if not is_existing and waiting_sms_enabled:
                    t_url = get_waiting_ticket_url(selected_store, ticket["대기ID"], app_cfg)
                    enqueue_waiting_sms(
                        db_id=db_id,
                        store_name=store_title,
                        event_type="registered",
                        ticket=ticket,
                        teams_ahead=ahead,
                        total_active=total_act,
                        store_phone=store_phone,
                        from_phone=from_phone,
                        ticket_url=t_url,
                        notify_ops_room=True,
                    )
                st.session_state["wait_flash_msg"] = (
                    f"이미 대기 중인 번호입니다 (#{int(ticket['대기번호']):02d} {ticket['성함']})."
                    if is_existing
                    else f"#{int(ticket['대기번호']):02d} {ticket['성함']}님 ({m_party}명) 등록 완료!"
                )
                st.rerun()
