"""
================================================================================
[파일명] views/waiting.py
[역할] 매장 카운터/홀 태블릿 전용 통합 콘솔
       (상단: 실시간 계좌입금 · 지역화폐 내역 / 하단: 간결한 1줄형 실시간 웨이팅 리스트)
[주요 기능]
  1. 상단 — 실시간 계좌입금 · 지역화폐(성남사랑상품권) 내역 상시 표시 (20초 자동갱신)
  2. 하단 — 간결한 1줄형 실시간 웨이팅 리스트 (10초 자동갱신, 전체 전화번호 대형 표시, 우측 즉시 호출/입장)
  3. 신규 입금·지역화폐 또는 신규 웨이팅 유입 시 브라우저 2음 차임벨('딩-동') 알림
================================================================================
"""

from __future__ import annotations

import datetime
import html
import re
from urllib.parse import unquote

import pandas as pd
import streamlit as st

from store_registry import (
    get_cached_spreadsheet,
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
    WAITING_PERK_PRESETS,
    _waiting_optimistic_map,
    elapsed_minutes_since,
    enqueue_waiting_sms,
    get_waiting_qr_url,
    get_waiting_ticket_url,
    is_valid_mobile_digits,
    kst_now,
    kst_today_str,
    load_waiting_today,
    normalize_phone,
    parse_waiting_memo,
    register_waiting_entry,
    resolve_waiting_perk,
    update_waiting_status,
)

_IS_STANDALONE_BOARD = "waiting_board" in st.query_params

apply_base_theme(max_width=1280)
if _IS_STANDALONE_BOARD:
    st.markdown(
        """
        <style>
            [data-testid="stSidebar"], [data-testid="collapsedControl"],
            header[data-testid="stHeader"], footer,
            [data-testid="stToolbar"], [data-testid="stDecoration"],
            [data-testid="stStatusWidget"], [data-testid="stBottom"],
            [class*="viewerBadge"], [class*="stAppDeployButton"],
            [class*="embeddedAppMetaInfoBar"] {
                display: none !important;
            }
            .block-container, div[data-testid="stMainBlockContainer"] {
                padding-top: 0.65rem !important;
                padding-left: 0.9rem !important;
                padding-right: 0.9rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

st.markdown(
    """
    <style>
        @keyframes boardPixelShift {
            0%   { transform: translate(0px, 0px); }
            16%  { transform: translate(2px, 0px); }
            33%  { transform: translate(2px, 2px); }
            50%  { transform: translate(0px, 2px); }
            66%  { transform: translate(-2px, 1px); }
            83%  { transform: translate(-1px, -2px); }
            100% { transform: translate(0px, 0px); }
        }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 0.95rem !important;
            padding-bottom: 1.5rem !important;
            animation: boardPixelShift 240s ease-in-out infinite;
            will-change: transform;
        }
        /* 하단 웨이팅 통합 작업대 외곽 프레임 (상단 다크 POS 전광판과 1:1 대비되는 단일 화이트+버건디 보드) */
        .st-key-wait_board_shell {
            background: #FFFFFF !important;
            border: 1.5px solid #CBD5E1 !important;
            border-top: 4px solid #A32920 !important;
            border-radius: 13px !important;
            padding: 0.68rem 0.95rem 0.82rem 0.95rem !important;
            margin: 0 !important;
            box-shadow: 0 3px 12px rgba(15, 23, 42, 0.05) !important;
        }
        .st-key-wait_board_shell > div[data-testid="stVerticalBlock"] {
            gap: 0.45rem !important;
        }
        div[class*="st-key-wait_top_hdr"] {
            background: transparent !important;
            border: none !important;
            border-bottom: 1.5px solid #EEF2F6 !important;
            border-radius: 0 !important;
            padding: 0 0 0.52rem 0 !important;
            margin: 0 !important;
            box-shadow: none !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.42rem !important;
        }
        .wait-ws-brand {
            display: flex;
            align-items: center;
            gap: 8px;
            white-space: nowrap;
        }
        .wait-ws-eyebrow {
            display: inline-block;
            background: #A32920;
            color: #FFFFFF;
            font-size: 0.69rem;
            font-weight: 900;
            letter-spacing: 0.07em;
            padding: 2px 7px;
            border-radius: 4px;
            line-height: 1.3;
        }
        .wait-ws-title {
            font-size: 1.16rem;
            font-weight: 900;
            color: #0F172A;
            letter-spacing: -0.02em;
        }
        @media (min-width: 600px) {
            div[class*="st-key-wait_top_hdr"] div[data-testid="stHorizontalBlock"] {
                flex-wrap: nowrap !important;
            }
            div[class*="st-key-wait_top_hdr"] div[data-testid="column"],
            div[class*="st-key-wait_top_hdr"] div[data-testid="stColumn"] {
                min-width: 0 !important;
                width: auto !important;
                flex: 1 1 0% !important;
            }
            div[class*="st-key-wait_top_hdr"] div[data-testid="stHorizontalBlock"] > div:first-child {
                flex: 1.55 1 0% !important;
            }
            div[class*="st-key-wait_top_hdr"] div[data-testid="stHorizontalBlock"] > div:last-child {
                flex: 0.78 1 0% !important;
            }
            div[class*="st-key-wrow_"] div[data-testid="stHorizontalBlock"] {
                flex-wrap: nowrap !important;
            }
            div[class*="st-key-wrow_"] div[data-testid="column"],
            div[class*="st-key-wrow_"] div[data-testid="stColumn"] {
                min-width: 0 !important;
                width: auto !important;
            }
            div[class*="st-key-wrow_"] div[data-testid="stHorizontalBlock"] > div:nth-child(1) {
                flex: 3.35 1 0% !important;
            }
            div[class*="st-key-wrow_"] div[data-testid="stHorizontalBlock"] > div:nth-child(2) {
                flex: 1.02 1 0% !important;
            }
            div[class*="st-key-wrow_"] div[data-testid="stHorizontalBlock"] > div:nth-child(3) {
                flex: 0.92 1 0% !important;
            }
            div[class*="st-key-wrow_"] div[data-testid="stHorizontalBlock"] > div:nth-child(4) {
                flex: 0.62 1 0% !important;
            }
        }
        @media (min-width: 600px) {
            .st-key-pay_inline_panel div[data-testid="stHorizontalBlock"] {
                flex-wrap: nowrap !important;
            }
            .st-key-pay_inline_panel div[data-testid="column"],
            .st-key-pay_inline_panel div[data-testid="stColumn"] {
                min-width: 0 !important;
                width: auto !important;
            }
            .st-key-pay_inline_panel div[data-testid="stHorizontalBlock"] > div:nth-child(1) {
                flex: 3.35 1 0% !important;
            }
            .st-key-pay_inline_panel div[data-testid="stHorizontalBlock"] > div:nth-child(2) {
                flex: 1.65 1 0% !important;
            }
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
        div[class*="st-key-wait_top_hdr"] .app-title {
            font-size: 1.28rem !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-baseweb="select"] > div {
            min-height: 36px !important;
            height: 36px !important;
        }
        div[class*="st-key-wait_top_hdr"] .stButton > button {
            min-height: 36px !important;
            height: 36px !important;
            padding: 0 0.48rem !important;
            font-size: 0.82rem !important;
            white-space: nowrap !important;
        }
        div[class*="st-key-wait_perk_btn_on"] .stButton > button {
            background: #FFFBEB !important;
            border: 1.5px solid #D97706 !important;
            color: #92400E !important;
            font-weight: 800 !important;
        }

        /* ===== 1. 상단: 다크 POS 실시간 계좌입금 · 지역화폐 전광판 (웨이팅 보드와 명도·형태 완전 분리) ===== */
        @keyframes payLivePulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.32; transform: scale(0.82); }
        }
        .st-key-pay_inline_panel {
            background: linear-gradient(135deg, #0F172A 0%, #17253B 100%) !important;
            border: 1.5px solid #1E293B !important;
            border-left: 5px solid #10B981 !important;
            border-radius: 12px !important;
            padding: 0.56rem 0.95rem !important;
            margin: 0.05rem 0 0.78rem 0 !important;
            box-shadow: 0 4px 14px rgba(15, 23, 42, 0.16) !important;
            color: #F8FAFC !important;
        }
        .st-key-pay_inline_panel div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.45rem !important;
        }
        .st-key-pay_inline_panel div[data-testid="column"],
        .st-key-pay_inline_panel div[data-testid="stColumn"] {
            display: flex !important;
            align-items: center !important;
        }
        .st-key-pay_inline_panel div[data-testid="column"] > div,
        .st-key-pay_inline_panel div[data-testid="stColumn"] > div {
            width: 100% !important;
        }
        .st-key-pay_inline_panel [data-testid="stMarkdownContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        /* 다크 전광판 내부 기간 선택 탭 */
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] {
            gap: 2px !important;
        }
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button {
            min-height: 30px !important;
            height: 30px !important;
            padding: 0 0.48rem !important;
            font-size: 0.77rem !important;
            font-weight: 700 !important;
            background: rgba(255, 255, 255, 0.07) !important;
            color: #CBD5E1 !important;
            border: 1px solid rgba(255, 255, 255, 0.16) !important;
            white-space: nowrap !important;
        }
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button p,
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button span {
            color: #CBD5E1 !important;
        }
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button:hover {
            background: rgba(255, 255, 255, 0.15) !important;
            color: #FFFFFF !important;
        }
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[data-testid*="Active"],
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[kind*="Active"],
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[aria-pressed="true"],
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[aria-checked="true"] {
            background: #FDE047 !important;
            color: #0F172A !important;
            border: 1px solid #FACC15 !important;
            font-weight: 900 !important;
        }
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[data-testid*="Active"] p,
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[data-testid*="Active"] span,
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[kind*="Active"] p,
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[kind*="Active"] span,
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[aria-pressed="true"] p,
        .st-key-pay_inline_panel [data-testid="stButtonGroup"] button[aria-pressed="true"] span {
            color: #0F172A !important;
            font-weight: 900 !important;
        }
        .st-key-pay_inline_panel [data-baseweb="input"],
        .st-key-pay_inline_panel [data-baseweb="base-input"] {
            background-color: #1E293B !important;
            border-color: #334155 !important;
        }
        .st-key-pay_inline_panel input {
            color: #F8FAFC !important;
        }
        .st-key-pay_inline_panel [data-testid="stCaptionContainer"],
        .st-key-pay_inline_panel [data-testid="stCaptionContainer"] p {
            color: #94A3B8 !important;
        }
        .pay-live-dot {
            display: inline-block;
            width: 8px;
            height: 8px;
            border-radius: 999px;
            background: #10B981;
            box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.24);
            animation: payLivePulse 1.8s ease-in-out infinite;
            flex-shrink: 0;
        }
        .pay-pos-tag {
            display: inline-block;
            background: rgba(16, 185, 129, 0.18);
            color: #6EE7B7;
            border: 1px solid rgba(16, 185, 129, 0.36);
            font-size: 0.68rem;
            font-weight: 900;
            letter-spacing: 0.06em;
            padding: 1px 6px;
            border-radius: 4px;
            line-height: 1.25;
        }
        .pay-bar-head {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 6px 8px;
            min-height: 30px;
            line-height: 1.25;
        }
        .pay-bar-title {
            font-size: 0.92rem;
            font-weight: 800;
            color: #F8FAFC;
            letter-spacing: -0.02em;
            white-space: nowrap;
        }
        .pay-total-led {
            display: inline-flex;
            align-items: baseline;
            gap: 4px;
            background: rgba(250, 204, 21, 0.13);
            border: 1px solid rgba(250, 204, 21, 0.34);
            color: #FDE047;
            font-size: 0.88rem;
            font-weight: 900;
            padding: 2px 9px;
            border-radius: 5px;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }
        .pay-stat-sep {
            color: #475569;
            font-size: 0.78rem;
        }
        .pay-stat-item {
            font-size: 0.79rem;
            font-weight: 600;
            color: #CBD5E1;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }
        .pay-stat-bank {
            color: #7DD3FC;
            font-weight: 800;
        }
        .pay-stat-chak {
            color: #6EE7B7;
            font-weight: 800;
        }
        .pay-stat-cancel {
            color: #FDA4AF;
            font-weight: 800;
            margin-left: 3px;
        }
        .pay-idle-note {
            font-size: 0.76rem;
            font-weight: 600;
            color: #94A3B8;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }

        /* 다크 POS 전광판 입금 내역 테이블 (내역이 있을 때만 펼쳐짐) */
        .pay-tbl-wrap {
            max-height: 198px;
            overflow-y: auto;
            background: #090F1D !important;
            border: 1px solid #263449 !important;
            border-radius: 8px !important;
            margin-top: 0.46rem !important;
            margin-bottom: 0 !important;
        }
        .st-key-pay_inline_panel [data-testid="stMarkdownContainer"] table.pay-tbl,
        .pay-tbl {
            width: 100% !important;
            margin: 0 !important;
            border: none !important;
            border-collapse: collapse !important;
            font-size: 0.86rem !important;
            color: #E2E8F0 !important;
        }
        .st-key-pay_inline_panel [data-testid="stMarkdownContainer"] table.pay-tbl th,
        .pay-tbl th {
            position: sticky;
            top: 0;
            background: #111C2E !important;
            color: #94A3B8 !important;
            font-size: 0.74rem !important;
            font-weight: 800 !important;
            text-align: left;
            padding: 6px 12px !important;
            border-top: none !important;
            border-left: none !important;
            border-right: none !important;
            border-bottom: 1px solid #263449 !important;
            z-index: 1;
        }
        .st-key-pay_inline_panel [data-testid="stMarkdownContainer"] table.pay-tbl td,
        .pay-tbl td {
            padding: 6px 12px !important;
            border-top: none !important;
            border-left: none !important;
            border-right: none !important;
            border-bottom: 1px solid #1B273A !important;
            vertical-align: middle;
            white-space: nowrap;
            color: #E2E8F0 !important;
        }
        .st-key-pay_inline_panel [data-testid="stMarkdownContainer"] table.pay-tbl tbody tr:last-child td,
        .pay-tbl tbody tr:last-child td {
            border-bottom: none !important;
        }
        .pay-row-bank { background: transparent; }
        .pay-row-chak { background: rgba(16, 185, 129, 0.04); }
        .pay-row-cancel { background: rgba(244, 63, 94, 0.12); }
        .pay-row-latest {
            background: rgba(250, 204, 21, 0.10) !important;
            box-shadow: inset 3px 0 0 #FACC15;
        }
        .pay-new-chip {
            display: inline-block;
            background: #FACC15;
            color: #0F172A;
            font-size: 0.66rem;
            font-weight: 900;
            padding: 1px 5px;
            border-radius: 3px;
            margin-right: 5px;
            vertical-align: middle;
        }
        .pay-tag {
            display: inline-block;
            font-size: 0.73rem;
            font-weight: 800;
            padding: 1px 7px;
            border-radius: 4px;
        }
        .pay-tag-bank {
            background: rgba(56, 189, 248, 0.16);
            color: #7DD3FC;
            border: 1px solid rgba(56, 189, 248, 0.30);
        }
        .pay-tag-chak {
            background: rgba(16, 185, 129, 0.18);
            color: #6EE7B7;
            border: 1px solid rgba(16, 185, 129, 0.32);
        }
        .pay-tag-cancel {
            background: rgba(244, 63, 94, 0.20);
            color: #FDA4AF;
            border: 1px solid rgba(244, 63, 94, 0.36);
        }
        .pay-empty-period {
            color: #94A3B8;
            font-size: 0.79rem;
            font-weight: 600;
            padding: 0.32rem 0.1rem 0.05rem 0.1rem;
        }

        /* ===== 2. 하단: 밝은 실시간 웨이팅 작업대 (버건디 포인트 + 사각 티켓 카운터) ===== */
        .wait-sec-bar {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 8px;
            background: #FAF8F4;
            border: 1px solid #DFD7C8;
            border-left: 4px solid #A32920;
            border-radius: 9px;
            padding: 0.46rem 0.85rem;
            margin: 0.05rem 0 0.48rem 0;
        }
        .wait-sec-left {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 7px;
        }
        .wait-sec-title {
            font-size: 0.9rem;
            font-weight: 800;
            color: #3F3A34;
            margin-right: 2px;
        }
        .wait-cnt-pill {
            font-size: 0.84rem;
            font-weight: 800;
            padding: 3px 10px;
            border-radius: 6px;
            white-space: nowrap;
        }
        .wait-cnt-active { background: #FFFFFF; color: #1E3A8A; border: 1.5px solid #93C5FD; }
        .wait-cnt-called { background: #FFFFFF; color: #065F46; border: 1.5px solid #6EE7B7; }
        .wait-cnt-ppl {
            display: inline-block;
            background: #0F172A;
            color: #FDE047;
            font-weight: 900;
            font-size: 0.84rem;
            padding: 1px 7px;
            border-radius: 999px;
            margin-left: 4px;
        }
        .wait-cnt-sub {
            font-size: 0.78rem;
            font-weight: 600;
            color: #64748B;
        }

        /* 웨이팅 1줄형 행 카드 — 상태별 전체 배경색 고대비 구분 (파랑: 대기중 / 초록: 호출중 / 진노랑·주황: 호출 5분 초과) */
        div[class*="st-key-wrow_wait_"],
        div[class*="st-key-wrow_called_"],
        div[class*="st-key-wrow_overdue_"] {
            border-radius: 11px !important;
            padding: 0.68rem 0.92rem !important;
            margin-bottom: 0.46rem !important;
        }
        div[class*="st-key-wrow_wait_"] {
            background: #DBEAFE !important;
            border: 2px solid #3B82F6 !important;
            border-left: 7px solid #1D4ED8 !important;
            box-shadow: 0 2px 6px rgba(37, 99, 235, 0.12) !important;
        }
        div[class*="st-key-wrow_called_"] {
            background: #A7F3D0 !important;
            border: 2px solid #059669 !important;
            border-left: 7px solid #047857 !important;
            box-shadow: 0 3px 10px rgba(5, 150, 105, 0.18) !important;
        }
        div[class*="st-key-wrow_overdue_"] {
            background: #FDE68A !important;
            border: 2px solid #D97706 !important;
            border-left: 7px solid #DC2626 !important;
            box-shadow: 0 3px 10px rgba(217, 119, 6, 0.22) !important;
        }
        div[class*="st-key-wrow_"] div[data-testid="stElementContainer"] {
            margin-bottom: 0 !important;
        }
        div[class*="st-key-wrow_"] div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.45rem !important;
        }
        div[class*="st-key-wrow_"] [data-testid="stMarkdownContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        div[class*="st-key-wrow_"] .stButton > button {
            min-height: 40px !important;
            height: 40px !important;
            padding: 0 0.5rem !important;
            font-size: 0.88rem !important;
            font-weight: 800 !important;
            border-radius: 8px !important;
            white-space: nowrap !important;
        }
        div[class*="st-key-wrow_"] .stButton > button[kind="secondary"] {
            background-color: #FFFFFF !important;
            border: 1.5px solid #64748B !important;
            color: #0F172A !important;
        }
        div[class*="st-key-wrow_"] .stButton > button[kind="secondary"]:hover {
            background-color: #F8FAFC !important;
            border-color: #0F172A !important;
        }
        .w-info-wrap {
            padding: 1px 0;
        }
        .w-line-main {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
            line-height: 1.25;
        }
        .wait-num-pill {
            display: inline-block;
            padding: 0.16rem 0.56rem;
            border-radius: 7px;
            font-size: 0.88rem;
            font-weight: 900;
            background: #1D4ED8;
            color: #FFFFFF;
            font-variant-numeric: tabular-nums;
            letter-spacing: -0.01em;
        }
        .wait-num-pill-called {
            background: #047857;
        }
        .wait-num-pill-overdue {
            background: #DC2626;
        }
        /* 인원수 — 배지 과밀 없이 단번에 눈에 띄는 핵심 블록 */
        .wait-party {
            display: inline-flex;
            align-items: baseline;
            padding: 0.15rem 0.58rem;
            border-radius: 7px;
            background: #0F172A;
            color: #FFFFFF;
            font-size: 0.96rem;
            font-weight: 900;
            white-space: nowrap;
            line-height: 1.2;
        }
        .wait-party-num {
            color: #FDE047;
            font-size: 1.18rem;
            font-weight: 900;
            font-variant-numeric: tabular-nums;
            margin-right: 1px;
        }
        .wait-party-group {
            background: #6D28D9;
        }
        .wait-party-group-tag {
            font-size: 0.75rem;
            font-weight: 800;
            color: #EDE9FE;
            margin-left: 4px;
        }
        /* 전화번호 — 무거운 박스 테두리를 빼고 1줄 대형 타이포로 즉시 터치 통화 */
        .wait-phone-clean {
            display: inline-flex;
            align-items: center;
            padding: 0.12rem 0.45rem;
            border-radius: 6px;
            background: rgba(255, 255, 255, 0.78);
            color: #0F172A !important;
            font-size: 1.12rem;
            font-weight: 900;
            letter-spacing: 0.015em;
            font-variant-numeric: tabular-nums;
            text-decoration: none !important;
            white-space: nowrap;
        }
        .wait-phone-clean:hover {
            background: #FFFFFF;
        }
        .wait-phone-clean-overdue {
            background: #FFFFFF;
            color: #991B1B !important;
            box-shadow: inset 0 0 0 1.5px #DC2626;
        }
        .wait-phone-empty {
            font-size: 0.86rem;
            font-weight: 700;
            color: #475569;
        }
        /* 특이사항(아기의자 + 접수 시점 약속 서비스) 단일 통합 칩 — 해당 시에만 1개 노출 */
        .wait-special-chip {
            display: inline-flex;
            align-items: center;
            gap: 5px;
            padding: 0.16rem 0.58rem;
            border-radius: 999px;
            background: #FFFBEB;
            border: 1.5px solid #D97706;
            color: #92400E;
            font-size: 0.83rem;
            font-weight: 900;
            white-space: nowrap;
            line-height: 1.2;
        }
        .wait-special-perk {
            background: #FFF7ED;
            border-color: #C2410C;
            color: #9A3412;
        }
        .wait-special-sep {
            color: #D97706;
            font-weight: 700;
        }
        /* 하단 보조 줄 — 배지 없이 깔끔한 텍스트 1줄 */
        .w-line-sub {
            font-size: 0.81rem;
            color: #1E293B;
            font-weight: 600;
            margin-top: 4px;
            line-height: 1.38;
        }
        .w-sub-time-wait {
            color: #1E3A8A;
            font-weight: 800;
        }
        .w-sub-time-called {
            color: #065F46;
            font-weight: 800;
        }
        .w-sub-time-overdue {
            color: #B91C1C;
            font-weight: 900;
        }
        .wait-empty-slim {
            background: #FAF8F4;
            border: 1px solid #E5DEC9;
            border-radius: 9px;
            padding: 0.82rem 1rem;
            color: #3F3A34;
            font-size: 0.87rem;
            font-weight: 700;
            text-align: center;
            margin-bottom: 0.2rem;
        }
        .wait-empty-sub {
            display: block;
            font-size: 0.78rem;
            font-weight: 500;
            color: #7A7369;
            margin-top: 3px;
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
                padding-top: 0.75rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _md_html(raw_html: str) -> None:
    """빈 줄 + 4칸 들여쓰기로 인해 CommonMark가 HTML을 코드블록으로 오인하는 버그를 원천 차단합니다."""
    compact = "\n".join(line.strip() for line in raw_html.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


_CHIME_JS = """
const SEEN_TOKENS = new Set();

function buildBellWavDataUri() {
  if (window.__bdgrillBellWavUri) return window.__bdgrillBellWavUri;
  const sampleRate = 22050;
  const duration = 1.05;
  const numSamples = Math.floor(sampleRate * duration);
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);
  function writeStr(offset, str) {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  }
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + numSamples * 2, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, numSamples * 2, true);

  const notes = [
    { freq: 659.25, start: 0.00, dur: 0.36 },
    { freq: 880.00, start: 0.20, dur: 0.42 },
    { freq: 1046.50, start: 0.42, dur: 0.58 },
  ];
  for (let i = 0; i < numSamples; i++) {
    const t = i / sampleRate;
    let sample = 0;
    for (let n = 0; n < notes.length; n++) {
      const nt = notes[n];
      if (t >= nt.start && t <= nt.start + nt.dur) {
        const lt = t - nt.start;
        const attack = Math.min(1.0, lt / 0.012);
        const decay = Math.exp(-lt * 4.2);
        const env = attack * decay;
        sample += env * (
          0.62 * Math.sin(2 * Math.PI * nt.freq * lt) +
          0.22 * Math.sin(2 * Math.PI * nt.freq * 2 * lt) +
          0.08 * Math.sin(2 * Math.PI * nt.freq * 3 * lt)
        );
      }
    }
    const clamped = Math.max(-0.95, Math.min(0.95, sample));
    view.setInt16(44 + i * 2, Math.floor(clamped * 32767), true);
  }
  let binary = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
  window.__bdgrillBellWavUri = "data:audio/wav;base64," + btoa(binary);
  return window.__bdgrillBellWavUri;
}

function ensureAudioCtx() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!AC) return null;
  if (!window.__bdgrillAudioCtx) {
    window.__bdgrillAudioCtx = new AC();
  }
  if (window.__bdgrillAudioCtx.state === "suspended") {
    window.__bdgrillAudioCtx.resume().catch(() => {});
  }
  return window.__bdgrillAudioCtx;
}

function playRestaurantBell() {
  let playedHtmlAudio = false;
  try {
    const uri = buildBellWavDataUri();
    const aud = new Audio(uri);
    aud.volume = 1.0;
    const p = aud.play();
    if (p && p.catch) {
      p.catch(() => { playWebAudioFallback(); });
    }
    playedHtmlAudio = true;
  } catch (_) {}

  if (!playedHtmlAudio) {
    playWebAudioFallback();
  }
}

function playWebAudioFallback() {
  try {
    const ctx = ensureAudioCtx();
    if (!ctx) return;
    const notes = [
      [659.25, 0.00, 0.36],
      [880.00, 0.20, 0.42],
      [1046.50, 0.42, 0.56],
    ];
    notes.forEach(([freq, st, dur]) => {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, ctx.currentTime + st);
      g.gain.setValueAtTime(0.001, ctx.currentTime + st);
      g.gain.exponentialRampToValueAtTime(0.55, ctx.currentTime + st + 0.015);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + st + dur);
      osc.connect(g);
      g.connect(ctx.destination);
      osc.start(ctx.currentTime + st);
      osc.stop(ctx.currentTime + st + dur);
    });
  } catch (_) {}
}

if (!window.__bdgrillAudioUnlockBound) {
  window.__bdgrillAudioUnlockBound = true;
  const unlock = () => {
    ensureAudioCtx();
    buildBellWavDataUri();
  };
  window.addEventListener("pointerdown", unlock, { passive: true });
  window.addEventListener("keydown", unlock, { passive: true });
}

export default function (component) {
  const { data, parentElement } = component;
  const d = data || {};
  const mode = d.mode || "trigger";
  const token = String(d.token || "");

  if (mode === "listener") {
    return;
  }

  if (token && !SEEN_TOKENS.has(token)) {
    SEEN_TOKENS.add(token);
    playRestaurantBell();
  }
}
"""

_CHIME_CSS = """
:host { display: block; width: 0; height: 0; overflow: hidden; }
"""

_CHIME_COMPONENT = st.components.v2.component(
    "bdgrill_board_chime",
    html="<div></div>",
    css=_CHIME_CSS,
    js=_CHIME_JS,
)


def _play_tablet_chime(nonce: str):
    """메인 윈도우 컨텍스트(CCv2)에서 태블릿 미디어 볼륨 채널로 3음 차임벨을 즉시 재생합니다."""
    _CHIME_COMPONENT(
        data={"mode": "trigger", "token": str(nonce)},
        key=f"chime_trig_{re.sub(r'[^a-zA-Z0-9_]', '_', str(nonce))[:40]}",
    )


# ==============================================================================
# 실시간 계좌입금 · 지역화폐 데이터 로더 및 확인 처리
# ==============================================================================
@st.cache_resource
def _pay_last_good_map() -> dict[str, pd.DataFrame]:
    return {}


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


@st.cache_data(ttl=20, show_spinner=False)
def load_payment_log_only(db_key: str) -> pd.DataFrame:
    """'입금확인로그' 단일 탭을 단 1회 Read 요청 + 날짜/금액 전처리까지 포함해 20초 캐시합니다."""
    snap_map = _pay_last_good_map()
    ss = get_cached_spreadsheet(db_key)
    try:
        rows = ss.values_get("'입금확인로그'!A:Z").get("values", [])
    except Exception as err:
        if "429" in str(err) or "quota" in str(err).lower():
            cached = snap_map.get(db_key)
            if cached is not None:
                return cached.copy()
            raise
        return pd.DataFrame()
    if len(rows) < 2:
        empty_df = pd.DataFrame()
        snap_map[db_key] = empty_df
        return empty_df
    headers = [c.strip() for c in rows[0]]
    out = []
    for idx, r in enumerate(rows[1:], start=2):
        row_d = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
        if any(row_d.values()):
            row_d["_sheet_row"] = idx
            out.append(row_d)
    df_out = _prepare_payment_log_df(pd.DataFrame(out))
    snap_map[db_key] = df_out
    return df_out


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
_cur_perk_mode, _cur_perk_short, _cur_perk_notice = resolve_waiting_perk(_pre_cfg)


@st.dialog("웨이팅 감사 서비스 설정")
def _open_waiting_perk_dialog(target_store: str, target_db_id: str, cur_cfg: dict):
    cur_mode, cur_short, cur_notice = resolve_waiting_perk(cur_cfg)
    if cur_mode != "OFF" and cur_short:
        st.success(f"현재 켜짐: **{cur_short}** — 지금 접수하는 손님 대기표에 자동 약속됩니다.")
    else:
        st.info("현재 꺼짐: 손님 화면에 감사 서비스 문구가 표시되지 않습니다.")

    mode_options = ["OFF", "DRINK", "EGG", "CUSTOM"]
    mode_labels = {
        "OFF": "사용 안 함 (OFF)",
        "DRINK": "음료 1캔 서비스 (테이블당)",
        "EGG": "계란찜 서비스 (테이블당)",
        "CUSTOM": "직접 입력",
    }
    init_idx = mode_options.index(cur_mode) if cur_mode in mode_options else 0
    chosen_mode = st.radio(
        "현장 상황에 맞춰 선택해 주세요",
        options=mode_options,
        index=init_idx,
        format_func=lambda k: mode_labels.get(k, k),
    )

    new_short = ""
    new_notice = ""
    if chosen_mode in ("DRINK", "EGG"):
        new_short, new_notice = WAITING_PERK_PRESETS[chosen_mode]
        st.caption(f"손님 화면 노출 문구: {new_notice}")
    elif chosen_mode == "CUSTOM":
        default_c_short = cur_short if cur_mode == "CUSTOM" else "음료 서비스"
        default_c_notice = (
            cur_notice
            if cur_mode == "CUSTOM"
            else "기다려 주신 감사한 마음으로 입장 시 테이블당 음료 서비스를 준비해 드립니다."
        )
        new_short = st.text_input(
            "웨이팅 보드 짧은 표시명 (예: 음료 1캔, 버섯 추가)",
            value=default_c_short,
            max_chars=16,
        ).strip()
        new_notice = st.text_input(
            "손님 대기 화면 안내 문구",
            value=default_c_notice,
            max_chars=80,
        ).strip()

    st.caption(
        "※ 도중에 '사용 안 함(OFF)'으로 끄더라도, 켜져 있을 때 이미 접수한 손님 행에는 약속 표시가 그대로 남아 누락을 막아줍니다."
    )
    dc1, dc2 = st.columns(2)
    with dc1:
        if st.button("적용하기", type="primary", width="stretch", key="dlg_perk_save"):
            if chosen_mode == "CUSTOM" and not new_short:
                st.error("짧은 표시명을 입력해 주세요.")
            else:
                update_store_setting_keys(
                    target_db_id,
                    {
                        "waiting_perk_mode": chosen_mode,
                        "waiting_perk_short": new_short if chosen_mode != "OFF" else "",
                        "waiting_perk_notice": new_notice if chosen_mode != "OFF" else "",
                    },
                    store_name=target_store,
                )
                st.session_state["wait_flash_msg"] = (
                    f"웨이팅 감사 서비스({new_short})를 켰습니다."
                    if chosen_mode != "OFF"
                    else "웨이팅 감사 서비스를 껐습니다. (기존 약속 손님은 유지)"
                )
                st.rerun()
    with dc2:
        if st.button("닫기", width="stretch", key="dlg_perk_close"):
            st.rerun()


selected_store = st.session_state["wait_store_sel"]
store_cfg = STORES[selected_store]
db_id = store_cfg["db_id"]
app_cfg = load_store_settings(db_id, selected_store)
store_title = str(app_cfg.get("store_title") or selected_store).strip()
store_phone = str(app_cfg.get("store_phone") or "031-713-0342").strip()
from_phone = str(app_cfg.get("solapi_sender_phone") or "").strip()
waiting_sms_enabled = str(app_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"
show_pay_board = str(app_cfg.get("show_payment_board", "TRUE")).strip().upper() == "TRUE"
qr_url = get_waiting_qr_url(selected_store, app_cfg)

# 첫 터치 시 안드로이드 오디오 잠금 자동 해제용 투명 리스너 마운트
_CHIME_COMPONENT(data={"mode": "listener"}, key="wait_chime_listener")

_manual_chime_tok = st.session_state.pop("_wait_test_chime", None)
if _manual_chime_tok:
    _play_tablet_chime(_manual_chime_tok)

flash_msg = st.session_state.pop("wait_flash_msg", None)
if flash_msg:
    st.toast(flash_msg, icon=":material/check_circle:")


# ==============================================================================
# [상단 1] 다크 POS 실시간 계좌입금 · 지역화폐 전광판 (0건일 때 1줄 슬림 바 · 20초 자동갱신)
# ==============================================================================
@st.fragment(run_every="20s")
def render_inline_payment_board():
    now_kst = kst_now()
    today_dt = now_kst.date()
    today_ts = pd.Timestamp(today_dt)
    now_hm_s = now_kst.strftime("%H:%M:%S")

    try:
        live_all_pay_df = load_payment_log_only(db_id)
    except Exception as e:
        with st.container(border=True):
            st.warning(f"실시간 입금·지역화폐 시트 연결 재시도 중... ({e})")
        return

    # 오늘 신규 결제 유입 시 알림음 & 토스트 알림
    tdy_only_df = (
        live_all_pay_df[live_all_pay_df["_pay_day_ts"] == today_ts].reset_index(drop=True)
        if not live_all_pay_df.empty
        else pd.DataFrame()
    )
    seen_pay_key = f"_pay_seen_{selected_store}_{today_dt.isoformat()}"
    cur_pay_rows = (
        set(int(r) for r in tdy_only_df["_sheet_row"].tolist())
        if (not tdy_only_df.empty and "_sheet_row" in tdy_only_df.columns)
        else set()
    )
    if seen_pay_key not in st.session_state:
        st.session_state[seen_pay_key] = set(cur_pay_rows)
    else:
        new_pays = cur_pay_rows - st.session_state[seen_pay_key]
        st.session_state[seen_pay_key] = st.session_state[seen_pay_key] | cur_pay_rows
        if new_pays:
            if st.session_state.get("wait_sound_on", True):
                _play_tablet_chime(f"pay_{now_kst.timestamp()}_{len(new_pays)}")
            st.toast(f"💳 새 입금·지역화폐 결제 {len(new_pays)}건이 수신되었습니다!", icon=":material/payments:")

    pay_scope_key = f"wait_pay_scope_{selected_store}"
    pay_start_key = f"wait_pay_custom_s_{selected_store}"
    pay_end_key = f"wait_pay_custom_e_{selected_store}"
    st.session_state.setdefault(pay_scope_key, "오늘")
    st.session_state.setdefault(pay_start_key, today_dt - datetime.timedelta(days=6))
    st.session_state.setdefault(pay_end_key, today_dt)

    scope_val = st.session_state.get(pay_scope_key, "오늘") or "오늘"
    if scope_val == "날짜선택":
        scope_val = "기간"
        st.session_state[pay_scope_key] = "기간"
    if scope_val == "오늘":
        s_filter_dt, e_filter_dt = today_dt, today_dt
    elif scope_val == "어제":
        yd = today_dt - datetime.timedelta(days=1)
        s_filter_dt, e_filter_dt = yd, yd
    elif scope_val == "7일":
        s_filter_dt, e_filter_dt = today_dt - datetime.timedelta(days=6), today_dt
    elif scope_val == "이번달":
        s_filter_dt, e_filter_dt = today_dt.replace(day=1), today_dt
    else:
        cs = st.session_state.get(pay_start_key, today_dt)
        ce = st.session_state.get(pay_end_key, today_dt)
        s_filter_dt, e_filter_dt = (cs, ce) if cs <= ce else (ce, cs)

    if not live_all_pay_df.empty:
        s_ts, e_ts = pd.Timestamp(s_filter_dt), pd.Timestamp(e_filter_dt)
        view_pay_df = live_all_pay_df[
            (live_all_pay_df["_pay_day_ts"] >= s_ts) & (live_all_pay_df["_pay_day_ts"] <= e_ts)
        ].reset_index(drop=True)
    else:
        view_pay_df = pd.DataFrame()

    gubun_s = (
        view_pay_df.get("구분", pd.Series([""] * len(view_pay_df))).apply(_fmt_pay_gubun)
        if not view_pay_df.empty
        else pd.Series(dtype=str)
    )
    amt_s = view_pay_df["_amt_int"] if not view_pay_df.empty else pd.Series(dtype=int)
    bank_mask = gubun_s == "계좌입금"
    chak_mask = gubun_s == "지역화폐"
    cancel_mask = gubun_s == "지역화폐(취소)"

    bank_cnt = int(bank_mask.sum()) if not view_pay_df.empty else 0
    bank_sum = int(amt_s[bank_mask].sum()) if not view_pay_df.empty else 0
    chak_cnt = int(chak_mask.sum()) if not view_pay_df.empty else 0
    chak_sum = int(amt_s[chak_mask].sum()) if not view_pay_df.empty else 0
    cancel_cnt = int(cancel_mask.sum()) if not view_pay_df.empty else 0
    cancel_sum = int(amt_s[cancel_mask].abs().sum()) if not view_pay_df.empty else 0
    chak_net = chak_sum - cancel_sum
    net_sum = bank_sum + chak_sum - cancel_sum

    cancel_html = f'<span class="pay-stat-cancel">(취소 {cancel_cnt})</span>' if cancel_cnt > 0 else ""
    idle_tail = f"· 수신 대기중 ({now_hm_s})" if view_pay_df.empty else f"· {now_hm_s}"

    with st.container(key="pay_inline_panel"):
        c_head, c_scope = st.columns([3.45, 1.55], vertical_alignment="center")

        with c_head:
            _md_html(
                f"""
                <div class="pay-bar-head" title="20초 자동갱신 · {now_hm_s}">
                    <span class="pay-live-dot"></span>
                    <span class="pay-pos-tag">POS</span>
                    <span class="pay-bar-title">입금 · 지역화폐</span>
                    <span class="pay-total-led">합계 {net_sum:,}원</span>
                    <span class="pay-stat-sep">|</span>
                    <span class="pay-stat-item">계좌 <span class="pay-stat-bank">{bank_cnt}건·{bank_sum:,}원</span></span>
                    <span class="pay-stat-sep">·</span>
                    <span class="pay-stat-item">지역화폐 <span class="pay-stat-chak">{chak_cnt}건·{chak_net:,}원</span>{cancel_html}</span>
                    <span class="pay-idle-note">{idle_tail}</span>
                </div>
                """
            )
        with c_scope:
            st.segmented_control(
                "조회 기간",
                options=["오늘", "어제", "7일", "이번달", "기간"],
                key=pay_scope_key,
                label_visibility="collapsed",
                width="stretch",
            )

        if scope_val == "기간":
            dc1, dc2, dc3 = st.columns([1.2, 1.2, 2.4], vertical_alignment="center")
            with dc1:
                st.date_input("시작일", max_value=today_dt, key=pay_start_key, label_visibility="collapsed")
            with dc2:
                st.date_input("종료일", max_value=today_dt, key=pay_end_key, label_visibility="collapsed")
            with dc3:
                st.caption(f"선택 기간: {s_filter_dt.strftime('%Y-%m-%d')} ~ {e_filter_dt.strftime('%Y-%m-%d')}")

        # 오늘 내역이 0건일 때는 점선 빈 박스를 아예 그리지 않고 1줄 다크 전광판 바로 깔끔하게 유지
        if view_pay_df.empty:
            if scope_val != "오늘":
                _md_html(f'<div class="pay-empty-period">선택한 기간({html.escape(scope_val)})에 기록된 입금 · 지역화폐 내역이 없습니다.</div>')
            return

        show_date_part = scope_val not in ("오늘", "어제")
        tr_list = []
        for idx, row in view_pay_df.iterrows():
            gubun = gubun_s.iloc[idx]
            amt_v = int(row.get("_amt_int", 0))
            dt_v = row.get("_dt_sort", pd.NaT)
            if pd.notna(dt_v):
                dt_txt = dt_v.strftime("%m/%d %H:%M:%S") if show_date_part else dt_v.strftime("%H:%M:%S")
            else:
                raw_t = str(row.get("수신일시", "")).strip()
                dt_txt = raw_t[5:] if (show_date_part and len(raw_t) > 10) else raw_t[-8:]

            payer_raw = str(row.get("입금자_상세", "") or "").strip()
            if not payer_raw or payer_raw.lower() == "nan":
                payer_raw = str(row.get("입금자", "") or "").strip()
            if not payer_raw or payer_raw.lower() == "nan":
                payer_raw = "지역화폐 QR" if "지역화폐" in gubun else "-"

            is_latest_today = (idx == 0 and scope_val == "오늘")
            new_chip_html = '<span class="pay-new-chip">최신</span>' if is_latest_today else ""

            if gubun == "지역화폐(취소)":
                row_cls = "pay-row-cancel"
                tag_html = '<span class="pay-tag pay-tag-cancel">결제취소</span>'
                amt_html = f'<span style="color:#FDA4AF;font-weight:900;">-{abs(amt_v):,}원</span>'
            elif gubun == "지역화폐":
                row_cls = "pay-row-latest" if is_latest_today else "pay-row-chak"
                tag_html = '<span class="pay-tag pay-tag-chak">지역화폐</span>'
                amt_color = "#FDE047" if is_latest_today else "#6EE7B7"
                amt_html = f'<span style="color:{amt_color};font-weight:900;">{amt_v:,}원</span>'
            else:
                row_cls = "pay-row-latest" if is_latest_today else "pay-row-bank"
                tag_html = '<span class="pay-tag pay-tag-bank">계좌입금</span>'
                amt_color = "#FDE047" if is_latest_today else "#F8FAFC"
                amt_html = f'<span style="color:{amt_color};font-weight:900;">{amt_v:,}원</span>'

            tr_list.append(
                f'<tr class="{row_cls}">'
                f'<td style="color:#94A3B8;font-variant-numeric:tabular-nums;">{new_chip_html}{html.escape(dt_txt)}</td>'
                f'<td>{tag_html}</td>'
                f'<td style="color:#F8FAFC;font-weight:700;">{html.escape(payer_raw)}</td>'
                f'<td style="text-align:right;font-size:0.96rem;font-variant-numeric:tabular-nums;">{amt_html}</td>'
                f'</tr>'
            )

        _md_html(
            f"""
            <div class="pay-tbl-wrap">
                <table class="pay-tbl">
                    <thead>
                        <tr>
                            <th style="width:24%;">수신시각</th>
                            <th style="width:22%;">결제수단</th>
                            <th style="width:34%;">입금자 / 상세</th>
                            <th style="width:20%;text-align:right;">금액</th>
                        </tr>
                    </thead>
                    <tbody>{"".join(tr_list)}</tbody>
                </table>
            </div>
            """
        )


if show_pay_board:
    render_inline_payment_board()


# ==============================================================================
# [하단 2] 밝은 실시간 웨이팅 통합 작업대 (제어 헤더 + 실시간 리스트 + 수기 등록 단일 프레임)
# ==============================================================================
def _render_waiting_top_header():
    with st.container(key="wait_top_hdr"):
        if len(store_names) <= 1:
            hc1, hc3, hc_perk, hc4, hc5 = st.columns([1.65, 0.92, 1.02, 0.80, 0.68], vertical_alignment="center")
            hc2 = None
        else:
            hc1, hc2, hc3, hc_perk, hc4, hc5 = st.columns([1.55, 0.75, 0.88, 0.96, 0.76, 0.65], vertical_alignment="center")
        with hc1:
            _md_html(
                """
                <div class="wait-ws-brand">
                    <span class="wait-ws-eyebrow">WAITING</span>
                    <span class="wait-ws-title">실시간 웨이팅 보드</span>
                </div>
                """
            )
        if hc2 is not None:
            with hc2:
                st.selectbox(
                    "매장 선택",
                    options=store_names,
                    label_visibility="collapsed",
                    key="wait_store_sel",
                )
        with hc3:
            toggle_lbl = "🟢 접수중" if _is_open_now else "🔴 마감됨"
            if st.button(toggle_lbl, width="stretch", key="wait_toggle_open"):
                target_db = STORES[selected_store]["db_id"]
                new_val = "FALSE" if _is_open_now else "TRUE"
                update_store_setting_keys(target_db, {"waiting_open": new_val}, store_name=selected_store)
                st.toast(
                    "웨이팅 접수를 열었습니다." if new_val == "TRUE" else "웨이팅 접수를 마감했습니다.",
                    icon=":material/check_circle:",
                )
                st.rerun()
        with hc_perk:
            perk_is_on = _cur_perk_mode != "OFF" and bool(_cur_perk_short)
            perk_btn_lbl = f"🎁 {_cur_perk_short}" if perk_is_on else "🎁 서비스 OFF"
            with st.container(key="wait_perk_btn_on" if perk_is_on else "wait_perk_btn_off"):
                if st.button(perk_btn_lbl, width="stretch", key="wait_perk_popup_btn"):
                    _open_waiting_perk_dialog(selected_store, STORES[selected_store]["db_id"], _pre_cfg)
        with hc4:
            snd_on = bool(st.session_state.get("wait_sound_on", True))
            snd_lbl = "🔔 벨 ON" if snd_on else "🔕 벨 OFF"
            if st.button(snd_lbl, width="stretch", key="wait_sound_toggle"):
                st.session_state["wait_sound_on"] = not snd_on
                if not snd_on:
                    st.session_state["_wait_test_chime"] = f"toggle_{kst_now().timestamp()}"
                st.rerun()
        with hc5:
            if st.button("갱신", icon=":material/refresh:", width="stretch", key="wait_refresh_btn"):
                _waiting_optimistic_map().clear()
                load_waiting_today.clear()
                load_payment_log_only.clear()
                load_store_settings.clear()
                st.rerun()


def _handle_board_row_action(
    *,
    act: str,
    wid: str,
    num: int,
    name_nim: str,
    row_sr: int,
    row_dict: dict,
) -> None:
    if act == "call":
        t_row = update_waiting_status(
            db_id,
            wid,
            STATUS_CALLED,
            sms_note="입장호출 발송 요청" if waiting_sms_enabled else "호출됨",
            app_cfg=app_cfg,
            known_sheet_row=row_sr,
            known_ticket=row_dict,
        )
        if t_row and waiting_sms_enabled:
            enqueue_waiting_sms(
                db_id=db_id,
                store_name=store_title,
                event_type="called",
                ticket=t_row,
                store_phone=store_phone,
                from_phone=from_phone,
                app_cfg=app_cfg,
            )
        st.session_state["wait_flash_msg"] = f"#{num:02d} {name_nim} 입장 호출 알림톡(문자)을 발송 요청했습니다."
    elif act == "seat_direct":
        update_waiting_status(db_id, wid, STATUS_SEATED, app_cfg=app_cfg, known_sheet_row=row_sr, known_ticket=row_dict)
        st.session_state["wait_flash_msg"] = f"#{num:02d} {name_nim} 입장 완료 처리했습니다."
    elif act == "cancel":
        update_waiting_status(db_id, wid, STATUS_CANCELLED, app_cfg=app_cfg, known_sheet_row=row_sr, known_ticket=row_dict)
        st.session_state["wait_flash_msg"] = f"#{num:02d} {name_nim} 대기를 취소했습니다."
    elif act == "seat":
        update_waiting_status(db_id, wid, STATUS_SEATED, app_cfg=app_cfg, known_sheet_row=row_sr, known_ticket=row_dict)
        st.session_state["wait_flash_msg"] = f"#{num:02d} {name_nim} 입장 완료!"
    elif act == "recall":
        t_row = update_waiting_status(
            db_id,
            wid,
            STATUS_CALLED,
            sms_note="재호출 발송 요청",
            app_cfg=app_cfg,
            known_sheet_row=row_sr,
            known_ticket=row_dict,
        )
        if t_row and waiting_sms_enabled:
            enqueue_waiting_sms(
                db_id=db_id,
                store_name=store_title,
                event_type="recalled",
                ticket=t_row,
                store_phone=store_phone,
                from_phone=from_phone,
                app_cfg=app_cfg,
            )
        st.session_state["wait_flash_msg"] = f"#{num:02d} {name_nim} 재호출 알림톡(문자)을 요청했습니다."
    elif act == "noshow":
        update_waiting_status(db_id, wid, STATUS_NOSHOW, app_cfg=app_cfg, known_sheet_row=row_sr, known_ticket=row_dict)
        st.session_state["wait_flash_msg"] = f"#{num:02d} {name_nim} 노쇼 처리했습니다."


# ==============================================================================
# [하단 2] 실시간 웨이팅 리스트 (간결한 1줄형 · 15초 자동갱신)
# ==============================================================================
@st.fragment(run_every="15s")
def render_live_waiting_board():
    frag_flash = st.session_state.pop("wait_flash_msg", None)
    if frag_flash:
        st.toast(frag_flash, icon=":material/check_circle:")

    today_str = kst_today_str()
    now_dt = kst_now()
    try:
        df_today = load_waiting_today(db_id, today_str)
    except Exception as e:
        if "429" in str(e) or "quota" in str(e).lower():
            st.info("구글 시트 조회가 일시적으로 몰려 잠시 대기 중입니다. 15초 후 자동으로 다시 불러옵니다.")
            return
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

    waiting_people = int(waiting_df["인원수"].sum()) if not waiting_df.empty else 0
    called_people = int(called_df["인원수"].sum()) if not called_df.empty else 0
    wait_pill_html = (
        f'대기 {len(waiting_df)}팀 <span class="wait-cnt-ppl">총 {waiting_people}명</span>'
        if len(waiting_df) > 0
        else "대기 0팀"
    )
    call_pill_html = (
        f'호출중 {len(called_df)}팀 <span class="wait-cnt-ppl">총 {called_people}명</span>'
        if len(called_df) > 0
        else "호출중 0팀"
    )

    # 4개 대형 박스 대신 1줄 슬림 요약 바
    _md_html(
        f"""
        <div class="wait-sec-bar">
            <div class="wait-sec-left">
                <span class="wait-sec-title">대기 현황</span>
                <span class="wait-cnt-pill wait-cnt-active">{wait_pill_html}</span>
                <span class="wait-cnt-pill wait-cnt-called">{call_pill_html}</span>
                <span class="wait-cnt-sub">· 완료 {len(seated_df)}팀 · 취소/노쇼 {len(closed_df)}팀</span>
            </div>
            <div class="wait-cnt-sub">15초 자동갱신 · {now_dt.strftime("%H:%M:%S")}</div>
        </div>
        """
    )

    if not df_today.empty:
        active_list = df_today[df_today["상태"].isin(ACTIVE_STATUSES)].copy()
        active_list["_ord"] = active_list["상태"].apply(lambda s: 0 if s == STATUS_CALLED else 1)
        active_list = active_list.sort_values(["_ord", "대기번호"]).reset_index(drop=True)
    else:
        active_list = df_today

    if active_list.empty:
        _md_html(
            f"""
            <div class="wait-empty-slim">
                현재 대기 중인 손님이 없습니다
                <span class="wait-empty-sub">입구 태블릿 키오스크 및 모바일 QR({html.escape(qr_url)}) 접수 시 알림음과 함께 즉시 표시됩니다</span>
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
            is_overdue = is_called and called_m >= 5
            if is_overdue:
                pill_cls = "wait-num-pill wait-num-pill-overdue"
                phone_cls = "wait-phone-clean wait-phone-clean-overdue"
                time_lead_html = f'<span class="w-sub-time-overdue">🚨 호출 {called_m}분 경과 · 전화확인</span>'
                row_key = f"wrow_overdue_{wid}"
            elif is_called:
                pill_cls = "wait-num-pill wait-num-pill-called"
                phone_cls = "wait-phone-clean"
                time_lead_html = f'<span class="w-sub-time-called">호출 {called_m}분째</span>'
                row_key = f"wrow_called_{wid}"
            else:
                pill_cls = "wait-num-pill"
                phone_cls = "wait-phone-clean"
                time_lead_html = f'<span class="w-sub-time-wait">대기 {waited_m}분</span>'
                row_key = f"wrow_wait_{wid}"

            is_group_party = party >= 5
            party_cls = "wait-party wait-party-group" if is_group_party else "wait-party"
            group_tag_html = '<span class="wait-party-group-tag">단체</span>' if is_group_party else ""
            party_badge_html = (
                f'<span class="{party_cls}"><span class="wait-party-num">{party}</span>명{group_tag_html}</span>'
            )
            phone_hero_html = (
                f'<a href="tel:{digits_p}" target="_top" class="{phone_cls}">{html.escape(disp_phone)}</a>'
                if is_valid_mobile_digits(digits_p)
                else f'<span class="wait-phone-empty">{html.escape(disp_phone)}</span>'
            )

            # 특이사항(아기의자 + 접수 시점 스냅샷된 감사 서비스 약속)을 단 1개 칩으로 깔끔하게 통합
            promised_perk, clean_note = parse_waiting_memo(memo)
            special_items: list[str] = []
            if baby:
                special_items.append("아기의자")
            if promised_perk:
                special_items.append(f"🎁 {html.escape(promised_perk)}")
            if special_items:
                chip_cls = "wait-special-chip wait-special-perk" if promised_perk else "wait-special-chip"
                joined_special = '<span class="wait-special-sep">·</span>'.join(special_items)
                special_chip_html = f'<span class="{chip_cls}">{joined_special}</span>'
            else:
                special_chip_html = ""

            # 전화번호 뒷 4자리와 동일한 기본 호칭(예: 3086님)은 중복 표기 생략, 수기 실명만 보조줄에 표기
            name_nim = name if name.endswith("님") else f"{name}님"
            tail4_nim = f"{digits_p[-4:]}님" if len(digits_p) >= 4 else ""
            custom_name_html = (
                f" · <b>{html.escape(name_nim)}</b>"
                if (name.strip() and name_nim != tail4_nim)
                else ""
            )
            time_detail = (
                f" · {html.escape(call_t)} 호출 ({html.escape(reg_t)} 접수)"
                if (is_called and call_t)
                else f" · {html.escape(reg_t)} 접수"
            )
            sms_html = f" · {html.escape(sms_st)}" if sms_st else ""
            note_html = f" · 메모: <b>{html.escape(clean_note)}</b>" if clean_note else ""

            with st.container(border=True, key=row_key):
                c_info, c_b1, c_b2, c_b3 = st.columns([3.2, 1.05, 0.85, 0.65], vertical_alignment="center")
                with c_info:
                    _md_html(
                        f"""
                        <div class="w-info-wrap">
                            <div class="w-line-main">
                                <span class="{pill_cls}">#{num:02d}</span>
                                {party_badge_html}
                                {phone_hero_html}
                                {special_chip_html}
                            </div>
                            <div class="w-line-sub">
                                {time_lead_html}{time_detail}{custom_name_html}{sms_html}{note_html}
                            </div>
                        </div>
                        """
                    )

                row_sr = int(row.get("_sheet_row", 0) or 0)
                row_dict = row.to_dict()
                base_cb_kwargs = {
                    "wid": wid,
                    "num": num,
                    "name_nim": name_nim,
                    "row_sr": row_sr,
                    "row_dict": row_dict,
                }
                if not is_called:
                    with c_b1:
                        st.button(
                            "📢 호출알림",
                            type="primary",
                            width="stretch",
                            key=f"w_call_{wid}",
                            on_click=_handle_board_row_action,
                            kwargs={**base_cb_kwargs, "act": "call"},
                        )
                    with c_b2:
                        st.button(
                            "✅ 바로입장",
                            width="stretch",
                            key=f"w_seat_direct_{wid}",
                            on_click=_handle_board_row_action,
                            kwargs={**base_cb_kwargs, "act": "seat_direct"},
                        )
                    with c_b3:
                        st.button(
                            "취소",
                            width="stretch",
                            key=f"w_cancel_{wid}",
                            on_click=_handle_board_row_action,
                            kwargs={**base_cb_kwargs, "act": "cancel"},
                        )
                else:
                    with c_b1:
                        st.button(
                            "✅ 입장완료",
                            type="primary",
                            width="stretch",
                            key=f"w_seat_{wid}",
                            on_click=_handle_board_row_action,
                            kwargs={**base_cb_kwargs, "act": "seat"},
                        )
                    with c_b2:
                        st.button(
                            "📢 재호출",
                            width="stretch",
                            key=f"w_recall_{wid}",
                            on_click=_handle_board_row_action,
                            kwargs={**base_cb_kwargs, "act": "recall"},
                        )
                    with c_b3:
                        st.button(
                            "노쇼",
                            width="stretch",
                            key=f"w_noshow_{wid}",
                            on_click=_handle_board_row_action,
                            kwargs={**base_cb_kwargs, "act": "noshow"},
                        )

    done_df = df_today[~df_today["상태"].isin(ACTIVE_STATUSES)] if not df_today.empty else df_today
    if not done_df.empty:
        with st.expander(f"📋 오늘 처리 완료 · 취소 내역 ({len(done_df)}건)", expanded=False):
            disp = done_df[["대기번호", "등록시각", "성함", "인원수", "연락처", "상태", "호출시각", "완료시각", "비고"]].copy()
            disp["등록시각"] = disp["등록시각"].str[:5]
            disp["호출시각"] = disp["호출시각"].str[:5]
            disp["완료시각"] = disp["완료시각"].str[:5]
            disp["연락처"] = disp["연락처"].apply(lambda p: normalize_phone(p)[1] or str(p))
            st.dataframe(disp, width="stretch", hide_index=True, row_height=30)


# ==============================================================================
# 현장 수기 대리 등록 (접이식)
# ==============================================================================
def _render_manual_waiting_expander():
    with st.expander("➕ 현장 수기 등록 (태블릿·QR 사용이 어려운 손님 대리 접수)", expanded=False):
        with st.form("staff_manual_waiting_form", clear_on_submit=True):
            mc1, mc2, mc3, mc4 = st.columns([1.2, 0.8, 1.4, 0.8])
            with mc1:
                m_name = st.text_input("성함", placeholder="예: 김철수", max_chars=20)
            with mc2:
                m_party = st.number_input("인원", min_value=1, max_value=30, value=2, step=1)
            with mc3:
                m_phone = st.text_input("휴대폰 번호 (선택·문자발송용)", placeholder="숫자만 입력 (예: 01012345678)", max_chars=20)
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
                        app_cfg=app_cfg,
                    )
                    if not is_existing and waiting_sms_enabled:
                        t_url = get_waiting_ticket_url(
                            selected_store,
                            ticket["대기ID"],
                            app_cfg,
                            ticket=ticket,
                            teams_ahead=ahead,
                        )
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
                            app_cfg=app_cfg,
                        )
                    st.session_state["wait_flash_msg"] = (
                        f"이미 대기 중인 번호입니다 (#{int(ticket['대기번호']):02d} {ticket['성함']})."
                        if is_existing
                        else f"#{int(ticket['대기번호']):02d} {ticket['성함']}님 ({m_party}명) 등록 완료!"
                    )
                    st.rerun()


with st.container(key="wait_board_shell"):
    _render_waiting_top_header()
    render_live_waiting_board()
    _render_manual_waiting_expander()
