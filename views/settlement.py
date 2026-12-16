"""
================================================================================
[파일명] views/settlement.py
[역할] 매장 월말정산 · 말일결제 체크 · 통장/카드 자동분류 · 손익/원가변동 대시보드
[주요 기능]
  1. 월말정산 1사이클 연동: 정산월(YY.MM) 매출·지출(말일 마감) + 급여히스토리 익월 탭(N월5일~N+1월4일, N+1월5일 입금) 인건비 자동 매칭
  2. 초록색 말일 후불 결제(9개 거래처) 전용 이체 체크리스트 + 선결제/수시결제 구분 관리
  3. 은행 거래내역 · 신용카드 · 네이버/쿠팡 쇼핑 엑셀 다중 업로드 → 키워드 자동 분류·합산·횟수 집계
  4. 종합 손익(매출·지출·인건비·순이익·원가율·인건비율) & 고기 부위별 원가변동 대시보드 + 엑셀 다운로드
  5. 기존 엑셀(★월말정산내역_분당그릴★.xlsx) 13개월 과거 데이터 원클릭 구글 시트 이관
================================================================================
"""

import datetime
import importlib
import json
import pandas as pd
import streamlit as st

import bot_hub_utils as _bot_hub_mod
import settlement_utils as _settle_mod
import ingredients_ui as _ing_ui_mod

# Streamlit Cloud 핫리로드 시 이전 버전 모듈이 sys.modules에 캐시되어 ImportError 나는 현상 자동 복구
if "SEND_VENDOR_SMS" not in getattr(_bot_hub_mod, "COMMAND_LABELS", {}):
    _bot_hub_mod = importlib.reload(_bot_hub_mod)
if not hasattr(_settle_mod, "build_vendor_ledger_sms") or not hasattr(_settle_mod, "LEDGER_PARSER_TYPES"):
    _settle_mod = importlib.reload(_settle_mod)
if not hasattr(_ing_ui_mod, "render_ingredients_settlement_tab"):
    _ing_ui_mod = importlib.reload(_ing_ui_mod)

from store_registry import (
    MASTER_DB_ID,
    load_all_stores,
    load_store_settings,
)
from ui_styles import apply_base_theme, render_section_banner
from bot_hub_utils import enqueue_bot_command
from settlement_utils import (
    ENTRIES_HEADERS,
    MISC_HEADERS,
    MEAT_HEADERS,
    MEAT_MENU_SPECS,
    LEDGER_PARSER_TYPES,
    DEFAULT_LEDGER_EMAIL,
    clean_int,
    clean_float,
    normalize_ym,
    next_ym,
    prev_ym,
    ym_to_kor,
    list_selectable_months,
    load_settlement_bundle,
    save_settlement_items_master,
    save_month_settlement,
    save_bulk_imported_settlement,
    load_sales_map,
    upsert_month_sales,
    load_payroll_history_map,
    parse_legacy_settlement_excel,
    read_uploaded_table,
    guess_tx_columns,
    classify_transactions,
    build_monthly_summary_df,
    build_meat_cost_trend_df,
    build_settlement_excel,
    build_vendor_ledger_sms,
    revert_temp_meat_ledger_data,
)
from ingredients_ui import render_ingredients_settlement_tab

KST = datetime.timezone(datetime.timedelta(hours=9))
STORES = load_all_stores()

apply_base_theme(max_width=1360)
st.markdown(
    """
    <style>
    .block-container,
    div[data-testid="stMainBlockContainer"] {
        padding-top: 1.5rem !important;
        padding-bottom: 2rem !important;
    }
    .sec-banner {
        margin: 0.65rem 0 0.35rem 0 !important;
        padding: 0.44rem 0.82rem !important;
    }
    .st-key-settle_top_header {
        padding-top: 6px !important;
        margin-bottom: 0.3rem !important;
    }
    .st-key-settle_top_header div[data-testid="stHorizontalBlock"] {
        align-items: center !important;
        gap: 0.55rem !important;
    }
    .kpi-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 8px;
        margin: 0.25rem 0 0.65rem 0;
    }
    @media (max-width: 900px) {
        .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 0.58rem 0.82rem;
    }
    .kpi-label { font-size: 0.76rem; font-weight: 700; color: #64748B; }
    .kpi-val { font-size: 1.15rem; font-weight: 800; color: #0F172A; margin-top: 2px; letter-spacing: -0.02em; }
    .kpi-sub { font-size: 0.74rem; color: #64748B; margin-top: 2px; }
    .st-key-settle_toolbar {
        background: #F8FAFC !important;
        border: 1px solid #E2E8F0 !important;
        border-radius: 10px !important;
        padding: 0.45rem 0.7rem !important;
        margin: 0.1rem 0 0.45rem 0 !important;
    }
    .st-key-settle_toolbar div[data-testid="stHorizontalBlock"] {
        align-items: flex-end !important;
        gap: 0.5rem !important;
    }
    .settle-total-bar {
        background: #F8FAFC;
        border: 1px solid #CBD5E1;
        border-radius: 10px;
        padding: 0.6rem 0.95rem;
        margin: 0.7rem 0 0.65rem 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def kst_today() -> datetime.date:
    return datetime.datetime.now(KST).date()


# =========================================================================
# 1. 지점 선택 + 관리자 인증 (인증 전 최소 화면)
# =========================================================================
st.session_state.setdefault("settle_store_sel", list(STORES.keys())[0])
selected_store = st.session_state["settle_store_sel"]
if selected_store not in STORES:
    selected_store = list(STORES.keys())[0]
    st.session_state["settle_store_sel"] = selected_store

store_cfg = STORES[selected_store]
app_cfg = load_store_settings(store_cfg["db_id"], selected_store)
admin_pw = str(app_cfg.get("admin_password", "0524")).strip()

auth_key = f"settle_auth_{selected_store}"
if not st.session_state.get(auth_key, False):
    _, col_mid, _ = st.columns([1.1, 1.3, 1.1])
    with col_mid:
        with st.container(border=True):
            st.markdown(f"#### 🔒 [{selected_store}] 월말정산 관리자 인증")
            with st.form("settle_login_form", clear_on_submit=True):
                pw_in = st.text_input("관리자 비밀번호", type="password", placeholder="비밀번호 입력", label_visibility="collapsed")
                submitted = st.form_submit_button("인증하기", type="primary", use_container_width=True)
                if submitted:
                    if pw_in.strip() == admin_pw:
                        st.session_state[auth_key] = True
                        st.rerun()
                    else:
                        st.error("비밀번호가 일치하지 않습니다.")
    st.stop()


# =========================================================================
# 2. 데이터 일괄 로드 & 상단 1줄 슬림 헤더 (제목 · 정산월 · 매장 · 옵션 · 새로고침)
# =========================================================================
bundle = load_settlement_bundle(store_cfg["db_id"])
df_items_master = bundle["items"]
df_entries_all = bundle["entries"]
df_misc_all = bundle["misc"]
df_meat_all = bundle["meat"]
df_ledger_logs = bundle.get("ledger_logs", pd.DataFrame())

sales_map = load_sales_map(store_cfg.get("sales_id", ""))
payroll_map = load_payroll_history_map(store_cfg.get("hist_id", ""))

existing_months = []
if not df_entries_all.empty:
    existing_months.extend(df_entries_all["정산월"].unique().tolist())
existing_months.extend(list(sales_map.keys()))

today_d = kst_today()
current_live_ym = f"{today_d.year % 100:02d}.{today_d.month:02d}"
month_options = list_selectable_months(existing_months, today=today_d)

# 당월(진행중)에 아직 지출 입력 내역이 없고 월말(28일 이후) 전이라면 직전 마감월을 기본 선택
saved_entry_yms = set(df_entries_all["정산월"].unique().tolist()) if not df_entries_all.empty else set()
default_ym_idx = 0
if (
    len(month_options) > 1
    and month_options[0] == current_live_ym
    and current_live_ym not in saved_entry_yms
    and today_d.day < 28
):
    prev_target_ym = prev_ym(current_live_ym)
    if prev_target_ym in month_options:
        default_ym_idx = month_options.index(prev_target_ym)

with st.container(key="settle_top_header"):
    hc1, hc2, hc3, hc4, hc5 = st.columns([1.55, 1.15, 0.9, 0.58, 0.65], vertical_alignment="center")
    with hc1:
        st.markdown('<div class="app-title" style="white-space:nowrap;">▪&nbsp;&nbsp;월말정산</div>', unsafe_allow_html=True)
    with hc2:
        selected_ym = st.selectbox(
            "정산월",
            options=month_options,
            index=default_ym_idx,
            format_func=lambda x: f"{ym_to_kor(x)} ({x} · 진행중)" if x == current_live_ym else f"{ym_to_kor(x)} ({x})",
            key="settle_ym_sel",
            label_visibility="collapsed",
        )
    with hc3:
        selected_store = st.selectbox(
            "정산 매장",
            list(STORES.keys()),
            key="settle_store_sel",
            label_visibility="collapsed",
        )
    with hc4:
        with st.popover("옵션", use_container_width=True):
            pay_offset = st.checkbox(
                "인건비 익월 탭(+1개월) 매칭",
                value=False,
                help="기본(꺼짐): 정산월과 같은 급여히스토리 탭 매칭 (예: 26.11 정산 ↔ 26.11 탭)",
                key="settle_pay_offset",
            )
            linked_preview = next_ym(selected_ym) if pay_offset else selected_ym
            st.caption(f"연동 급여 탭: **{linked_preview}**")
    with hc5:
        if st.button("새로고침", use_container_width=True, key="settle_refresh"):
            st.cache_data.clear()
            st.rerun()

linked_pay_ym = next_ym(selected_ym) if pay_offset else selected_ym


# =========================================================================
# 3. 선택 정산월 작업용 데이터 준비 (세션 버퍼 지원 -> 자동분류/전월복사 즉시 반영)
# =========================================================================
def _build_month_entries_df(ym: str) -> pd.DataFrame:
    """마스터 항목 기준으로 해당 정산월의 항목 테이블 구성 (저장분 우선, 미입력은 0원)."""
    saved = df_entries_all[df_entries_all["정산월"] == ym].copy() if not df_entries_all.empty else pd.DataFrame()
    saved_map = {}
    if not saved.empty:
        for _, r in saved.iterrows():
            saved_map[str(r["항목명"]).strip()] = r

    active_master = df_items_master[df_items_master["사용여부"].astype(str).str.upper() != "FALSE"].copy()
    active_master = active_master.sort_values(["정렬순서", "항목명"])

    rows = []
    used_names = set()
    for _, m in active_master.iterrows():
        nm = str(m["항목명"]).strip()
        used_names.add(nm)
        if nm in saved_map:
            sr = saved_map[nm]
            rows.append({
                "정산월": ym,
                "항목명": nm,
                "대분류": str(m["대분류"]),
                "결제방식": str(m["결제방식"]),
                "부분합계그룹": str(m["부분합계그룹"]),
                "납부일": str(m.get("납부일메모", "")),
                "금액": clean_int(sr["금액"]),
                "횟수": clean_int(sr["횟수"]),
                "결제완료": bool(sr["결제완료"]),
                "메모": str(sr["메모"]),
            })
        else:
            rows.append({
                "정산월": ym,
                "항목명": nm,
                "대분류": str(m["대분류"]),
                "결제방식": str(m["결제방식"]),
                "부분합계그룹": str(m["부분합계그룹"]),
                "납부일": str(m.get("납부일메모", "")),
                "금액": 0,
                "횟수": 0,
                "결제완료": False,
                "메모": "",
            })

    # 과거 데이터에 있지만 현재 마스터에 없는 항목도 보존
    for nm, sr in saved_map.items():
        if nm not in used_names:
            rows.append({
                "정산월": ym,
                "항목명": nm,
                "대분류": str(sr["대분류"]),
                "결제방식": str(sr["결제방식"]),
                "부분합계그룹": str(sr["부분합계그룹"]),
                "납부일": "",
                "금액": clean_int(sr["금액"]),
                "횟수": clean_int(sr["횟수"]),
                "결제완료": bool(sr["결제완료"]),
                "메모": str(sr["메모"]),
            })

    return pd.DataFrame(rows)


def _build_month_misc_df(ym: str) -> pd.DataFrame:
    if not df_misc_all.empty:
        sub = df_misc_all[df_misc_all["정산월"] == ym][["일자", "내용", "금액", "메모"]].copy()
        if not sub.empty:
            return sub.reset_index(drop=True)
    return pd.DataFrame(columns=["일자", "내용", "금액", "메모"])


def _build_month_meat_df(ym: str) -> pd.DataFrame:
    saved = df_meat_all[df_meat_all["정산월"] == ym].copy() if not df_meat_all.empty else pd.DataFrame()
    smap = {}
    if not saved.empty:
        for _, r in saved.iterrows():
            smap[str(r["부위명"]).strip()] = (clean_int(r["kg단가"]), clean_float(r["총량(kg)"]))

    rows = []
    for sp in MEAT_MENU_SPECS:
        part = sp["부위명"]
        if part == "돼지갈비" and part not in smap:
            continue
        p_val, kg_val = smap.get(part, (0, 0.0))
        rows.append({
            "부위명": part,
            "kg단가": p_val,
            "총량(kg)": kg_val,
            "1인분중량(g)": sp["중량g"],
            "판매가": sp["판매가"],
        })
    return pd.DataFrame(rows)


# 세션 상태 초기화 (매장 또는 정산월이 바뀌면 시트 데이터로 리로드)
state_sig = f"{selected_store}__{selected_ym}"
if st.session_state.get("settle_loaded_sig") != state_sig:
    st.session_state["settle_loaded_sig"] = state_sig
    st.session_state["settle_df_entries"] = _build_month_entries_df(selected_ym)
    st.session_state["settle_df_misc"] = _build_month_misc_df(selected_ym)
    st.session_state["settle_df_meat"] = _build_month_meat_df(selected_ym)
    st.session_state["settle_editor_ver"] = st.session_state.get("settle_editor_ver", 0) + 1

work_entries = st.session_state["settle_df_entries"]
work_misc = st.session_state["settle_df_misc"]
work_meat = st.session_state["settle_df_meat"]
ed_ver = st.session_state.get("settle_editor_ver", 0)

# 매출 · 인건비 계산
cur_sales = int(sales_map.get(selected_ym, 0))
pay_info = payroll_map.get(linked_pay_ym, {})
cur_labor = int(pay_info.get("총인건비", 0))
labor_confirmed = cur_labor > 0

fixed_sum = int(work_entries[work_entries["대분류"] == "공통"]["금액"].sum()) if not work_entries.empty else 0
mgmt_sum = int(work_entries[work_entries["대분류"] == "관리비"]["금액"].sum()) if not work_entries.empty else 0
var_sum = int(work_entries[work_entries["대분류"] == "변동매입"]["금액"].sum()) if not work_entries.empty else 0
misc_sum = int(work_misc["금액"].apply(clean_int).sum()) if not work_misc.empty else 0
total_exp = fixed_sum + mgmt_sum + var_sum + misc_sum

meat_sum = int(work_entries[work_entries["부분합계그룹"] == "고기"]["금액"].sum()) if not work_entries.empty else 0
food_sum = int(work_entries[work_entries["부분합계그룹"] == "식자재"]["금액"].sum()) if not work_entries.empty else 0
net_profit = cur_sales - total_exp - cur_labor if cur_sales > 0 else 0

cogs_pct = round((meat_sum + food_sum) / cur_sales * 100, 1) if cur_sales > 0 else 0.0
labor_pct = round(cur_labor / cur_sales * 100, 1) if (cur_sales > 0 and cur_labor > 0) else 0.0
is_fully_settled = (total_exp > 0) and labor_confirmed
op_pct = round(net_profit / cur_sales * 100, 1) if (cur_sales > 0 and is_fully_settled) else 0.0

sales_sub_html = "POS 누적 실매출 (당월 진행중)" if selected_ym == current_live_ym else "POS 실매출"
labor_val_html = f"{cur_labor:,}원" if labor_confirmed else "확정 대기"
labor_sub_html = (
    f"인건비율 {labor_pct:.1f}% ({linked_pay_ym})"
    if labor_confirmed
    else f"{linked_pay_ym} 급여 확정 시 반영"
)

if total_exp == 0 and not labor_confirmed:
    profit_border_color = "#94A3B8"
    profit_text_color = "#64748B"
    profit_val_html = "정산 대기"
    profit_sub_html = "지출 · 인건비 확정 후 산출"
elif not labor_confirmed:
    pre_labor_profit = cur_sales - total_exp if cur_sales > 0 else -total_exp
    profit_border_color = "#D97706"
    profit_text_color = "#B45309"
    profit_val_html = f"잠정 {pre_labor_profit:,}원"
    profit_sub_html = "인건비 차감 전 (급여 확정 대기)"
elif total_exp == 0:
    profit_border_color = "#94A3B8"
    profit_text_color = "#64748B"
    profit_val_html = "지출 미입력"
    profit_sub_html = "월말 지출 입력 후 산출"
else:
    profit_border_color = "#059669" if net_profit >= 0 else "#E11D48"
    profit_text_color = profit_border_color
    profit_val_html = f"{net_profit:,}원"
    profit_sub_html = f"영업이익률 {op_pct:.1f}%"

st.markdown(
    f'<div class="kpi-grid">'
    f'<div class="kpi-card" style="border-left:4px solid #2563EB;">'
    f'<div class="kpi-label">{ym_to_kor(selected_ym)} 매출</div>'
    f'<div class="kpi-val">{cur_sales:,}원</div>'
    f'<div class="kpi-sub">{sales_sub_html}</div>'
    f'</div>'
    f'<div class="kpi-card" style="border-left:4px solid #D97706;">'
    f'<div class="kpi-label">총 지출 (인건비 제외)</div>'
    f'<div class="kpi-val">{total_exp:,}원</div>'
    f'<div class="kpi-sub">원가율 {cogs_pct:.1f}% (고기 {meat_sum:,} · 식자재 {food_sum:,})</div>'
    f'</div>'
    f'<div class="kpi-card" style="border-left:4px solid #4F46E5;">'
    f'<div class="kpi-label">인건비</div>'
    f'<div class="kpi-val">{labor_val_html}</div>'
    f'<div class="kpi-sub">{labor_sub_html}</div>'
    f'</div>'
    f'<div class="kpi-card" style="border-left:4px solid {profit_border_color};">'
    f'<div class="kpi-label">월 순이익</div>'
    f'<div class="kpi-val" style="color:{profit_text_color};">{profit_val_html}</div>'
    f'<div class="kpi-sub">{profit_sub_html}</div>'
    f'</div>'
    f'</div>',
    unsafe_allow_html=True,
)


# =========================================================================
# 4. 5개 기능 탭 (식자재 원장·단가 탭은 클릭 시 지연 로드)
# =========================================================================
tab_input, tab_import_tx, tab_dash, tab_config, tab_ing = st.tabs(
    [
        "정산 입력",
        "내역 자동분류",
        "손익 · 원가 추이",
        "거래처 · 설정",
        "식자재 원장·단가",
    ],
    key="settle_main_tabs",
    on_change="rerun",
)


# -------------------------------------------------------------------------
# TAB 1: 월말 정산 입력 & 말일 결제 체크
# -------------------------------------------------------------------------
with tab_input:
    # 상단 슬림 액션 바: POS 매출 입력 + 전월 고정비 복사 + 되돌리기
    with st.container(key="settle_toolbar"):
        ac1, ac2, ac3, ac4 = st.columns([1.55, 0.85, 1.2, 1.0], vertical_alignment="bottom")
        with ac1:
            new_sales = st.number_input(
                f"{selected_ym} POS 월 매출 (원)",
                min_value=0,
                step=10000,
                value=int(cur_sales),
                key=f"pos_sales_in_{selected_ym}",
            )
        with ac2:
            if st.button("매출 저장", use_container_width=True, key="btn_save_sales"):
                if store_cfg.get("sales_id"):
                    upsert_month_sales(store_cfg["sales_id"], selected_ym, int(new_sales))
                    st.cache_data.clear()
                    st.success(f"{selected_ym} 매출 {int(new_sales):,}원 저장 완료")
                    st.rerun()
                else:
                    st.warning("환경설정에서 매출관리 시트 ID가 등록되어 있지 않습니다.")
        with ac3:
            p_ym = prev_ym(selected_ym)
            if st.button(f"전월({p_ym}) 고정비 복사", use_container_width=True, key="btn_copy_prev_fixed"):
                prev_rows = df_entries_all[
                    (df_entries_all["정산월"] == p_ym) & (df_entries_all["대분류"] == "공통")
                ] if not df_entries_all.empty else pd.DataFrame()
                if prev_rows.empty:
                    m_defaults = dict(zip(df_items_master["항목명"], df_items_master["기본금액"]))
                    df_tmp = work_entries.copy()
                    for idx, r in df_tmp.iterrows():
                        if r["대분류"] == "공통" and clean_int(m_defaults.get(r["항목명"], 0)) > 0:
                            df_tmp.at[idx, "금액"] = clean_int(m_defaults[r["항목명"]])
                            df_tmp.at[idx, "횟수"] = 1
                    st.session_state["settle_df_entries"] = df_tmp
                    st.session_state["settle_editor_ver"] = ed_ver + 1
                    st.toast("전월 기록이 없어 기본 고정비 금액을 불러왔습니다.")
                    st.rerun()
                else:
                    pmap = dict(zip(prev_rows["항목명"], prev_rows["금액"]))
                    df_tmp = work_entries.copy()
                    for idx, r in df_tmp.iterrows():
                        if r["대분류"] == "공통" and r["항목명"] in pmap:
                            df_tmp.at[idx, "금액"] = clean_int(pmap[r["항목명"]])
                            df_tmp.at[idx, "횟수"] = 1
                    st.session_state["settle_df_entries"] = df_tmp
                    st.session_state["settle_editor_ver"] = ed_ver + 1
                    st.toast(f"{p_ym} 공통 고정비를 복사했습니다.")
                    st.rerun()
        with ac4:
            if st.button("원본 되돌리기", use_container_width=True, key="btn_reset_month"):
                st.session_state["settle_loaded_sig"] = ""
                st.rerun()

    # A ~ E 지출 데이터 분리
    df_eom = work_entries[work_entries["결제방식"] == "말일결제"].copy().reset_index(drop=True)
    df_fix = work_entries[work_entries["대분류"] == "공통"].copy().reset_index(drop=True)
    df_mgmt = work_entries[work_entries["대분류"] == "관리비"].copy().reset_index(drop=True)
    df_pre = work_entries[work_entries["결제방식"] == "선결제/수시"].copy().reset_index(drop=True)

    init_a = int(df_eom["금액"].sum()) if not df_eom.empty else 0
    init_b = int(df_fix["금액"].sum()) if not df_fix.empty else 0
    init_c = int(df_mgmt["금액"].sum()) if not df_mgmt.empty else 0
    init_d = int(df_pre["금액"].sum()) if not df_pre.empty else 0

    # 섹션 A: 말일 결제 거래처
    eom_done = int(df_eom[df_eom["결제완료"] == True]["금액"].sum()) if not df_eom.empty else 0
    eom_remain = init_a - eom_done
    eom_badge = f"총 {init_a:,}원 · 미결제 {eom_remain:,}원" if eom_remain > 0 else f"총 {init_a:,}원 · 이체완료"

    render_section_banner("A. 말일 결제 거래처", badge=eom_badge, accent="emerald")
    ed_eom = st.data_editor(
        df_eom[["항목명", "부분합계그룹", "금액", "결제완료", "메모"]],
        use_container_width=True,
        hide_index=True,
        disabled=["항목명", "부분합계그룹"],
        column_config={
            "항목명": st.column_config.TextColumn("거래처", width="medium"),
            "부분합계그룹": st.column_config.TextColumn("분류", width="small"),
            "금액": st.column_config.NumberColumn("결제금액", format="%,d원", step=1000),
            "결제완료": st.column_config.CheckboxColumn("이체완료"),
            "메모": st.column_config.TextColumn("메모"),
        },
        key=f"ed_eom_{selected_ym}_{ed_ver}",
    )
    ed_eom_total = int(ed_eom["금액"].apply(clean_int).sum()) if ed_eom is not None and not ed_eom.empty else init_a

    # 거래처 입금확인 · 거래원장 요청 문자 발송 (다매장 · 다거래처 공용 → 미니 PC 솔라피 대리 발송)
    eom_amt_map = {}
    if ed_eom is not None and not ed_eom.empty:
        for _, _er in ed_eom.iterrows():
            eom_amt_map[str(_er["항목명"]).strip()] = clean_int(_er["금액"])

    vendor_candidates = []
    if not df_items_master.empty:
        for _, _mr in df_items_master.iterrows():
            if str(_mr.get("사용여부", "TRUE")).strip().upper() == "FALSE":
                continue
            v_nm = str(_mr.get("항목명", "")).strip()
            v_pay = str(_mr.get("결제방식", "")).strip()
            v_phone = str(_mr.get("문자수신번호", "")).strip()
            v_contact = str(_mr.get("담당자명", "")).strip()
            if v_nm == "식자재":
                v_contact = v_contact or str(app_cfg.get("haedamsun_contact", "김태성")).strip()
                v_phone = v_phone or str(app_cfg.get("haedamsun_phone", "010-3299-9461")).strip()
            if v_pay == "말일결제" or v_phone:
                vendor_candidates.append(
                    {
                        "name": v_nm,
                        "contact": v_contact,
                        "phone": v_phone,
                        "amount": eom_amt_map.get(v_nm, 0),
                    }
                )

    ym_ledger_logs = (
        df_ledger_logs[df_ledger_logs["정산월"] == selected_ym].copy()
        if df_ledger_logs is not None and not df_ledger_logs.empty
        else pd.DataFrame()
    )
    exp_badge = f" · 이번 달 원장 {len(ym_ledger_logs)}건 수집됨" if not ym_ledger_logs.empty else ""
    with st.expander(f"거래처 입금확인 · 거래원장 이메일 요청 문자 발송{exp_badge}", expanded=False):
        if not vendor_candidates:
            st.caption("말일결제 거래처가 없습니다. '거래처 · 설정' 탭에서 거래처와 연락처를 등록하세요.")
        else:
            reply_email_default = str(app_cfg.get("ledger_email", DEFAULT_LEDGER_EMAIL) or DEFAULT_LEDGER_EMAIL).strip()
            sender_store_phone = str(app_cfg.get("store_phone", "031-713-0342") or "031-713-0342").strip()
            v_names = [v["name"] for v in vendor_candidates]
            default_v_idx = v_names.index("식자재") if "식자재" in v_names else 0
            v_map = {v["name"]: v for v in vendor_candidates}

            vc1, vc2, vc3 = st.columns([1.15, 1.1, 1.25], vertical_alignment="bottom")
            with vc1:
                sel_vendor = st.selectbox(
                    "대상 거래처",
                    options=v_names,
                    index=default_v_idx,
                    key=f"settle_sms_vendor_{selected_store}_{selected_ym}",
                )
            v_info = v_map[sel_vendor]
            with vc2:
                sms_mode_lbl = st.segmented_control(
                    "발송 용도",
                    options=["입금완료 + 원장요청", "정산확인용 원장요청"],
                    default="입금완료 + 원장요청",
                    key=f"settle_sms_mode_{selected_store}_{selected_ym}",
                ) or "입금완료 + 원장요청"
            with vc3:
                in_v_phone = st.text_input(
                    f"수신번호 ({v_info['contact'] or '담당자 미등록'})",
                    value=v_info["phone"],
                    placeholder="010-0000-0000 ('거래처 · 설정'에서 영구 저장)",
                    key=f"settle_sms_phone_{selected_store}_{selected_ym}_{sel_vendor}",
                )

            mode_code = "request_only" if sms_mode_lbl == "정산확인용 원장요청" else "paid_and_request"
            v_label_sms = "해담썬 식자재" if sel_vendor == "식자재" else sel_vendor
            default_sms_body = build_vendor_ledger_sms(
                store_name=selected_store,
                ym=selected_ym,
                vendor_label=v_label_sms,
                contact_name=v_info["contact"],
                paid_amount=v_info["amount"],
                reply_email=reply_email_default,
                mode=mode_code,
            )
            sms_body_in = st.text_area(
                f"문자 내용 미리보기 (발신: {sender_store_phone} · 원장 수신: {reply_email_default})",
                value=default_sms_body,
                height=105,
                key=f"settle_sms_body_{selected_store}_{selected_ym}_{sel_vendor}_{mode_code}_{v_info['amount']}",
            )
            sb1, sb2 = st.columns([1.6, 1.0])
            with sb1:
                if st.button(
                    f"{sel_vendor} 입금확인 · 원장요청 문자 발송",
                    type="primary",
                    width="stretch",
                    key=f"btn_send_vendor_sms_{selected_store}_{selected_ym}",
                ):
                    clean_to = in_v_phone.strip()
                    if not clean_to:
                        st.error("수신번호를 입력하거나 '거래처 · 설정' 탭에 거래처 연락처를 등록해 주세요.")
                    else:
                        payload = {
                            "store_name": selected_store,
                            "db_id": store_cfg["db_id"],
                            "ym": selected_ym,
                            "vendor_name": sel_vendor,
                            "contact_name": v_info["contact"],
                            "to_phone": clean_to,
                            "from_phone": sender_store_phone,
                            "paid_amount": int(v_info["amount"]),
                            "mode": mode_code,
                            "reply_email": reply_email_default,
                            "sms_text": sms_body_in.strip(),
                        }
                        try:
                            cmd_id, is_dup = enqueue_bot_command(
                                db_id=MASTER_DB_ID,
                                target_bot_id="vendor_ledger_sync",
                                command_type="SEND_VENDOR_SMS",
                                params=json.dumps(payload, ensure_ascii=False),
                                requester=f"대표님({selected_store} 월말정산)",
                            )
                            if is_dup:
                                st.info(f"이미 동일한 발송 요청이 대기 중입니다 ({cmd_id}).")
                            else:
                                st.success(
                                    f"[{sel_vendor}] 문자 발송 요청 등록 완료 ({cmd_id}) — "
                                    f"미니 PC가 30초 내 {sender_store_phone} → {clean_to}로 발송합니다."
                                )
                        except Exception as exc:
                            st.error(f"발송 명령 등록 실패: {exc}")
            with sb2:
                if st.button(
                    "이메일 원장 지금 확인",
                    width="stretch",
                    key=f"btn_check_ledger_mail_{selected_store}_{selected_ym}",
                ):
                    try:
                        cmd_id, is_dup = enqueue_bot_command(
                            db_id=MASTER_DB_ID,
                            target_bot_id="vendor_ledger_sync",
                            command_type="CHECK_LEDGER_EMAIL",
                            params=json.dumps(
                                {"store_name": selected_store, "db_id": store_cfg["db_id"], "ym": selected_ym},
                                ensure_ascii=False,
                            ),
                            requester=f"대표님({selected_store} 월말정산)",
                        )
                        if is_dup:
                            st.info(f"이미 메일 확인 요청이 대기 중입니다 ({cmd_id}).")
                        else:
                            st.success(f"원장 이메일 즉시 수집 명령 등록 완료 ({cmd_id}) — 완료 시 텔레그램으로 안내됩니다.")
                    except Exception as exc:
                        st.error(f"메일 확인 명령 등록 실패: {exc}")

            if not ym_ledger_logs.empty:
                st.caption(f"{ym_to_kor(selected_ym)} 이메일 자동수집 거래원장 대조 이력")
                show_lcols = [c for c in ["수집시각", "거래처", "파일명", "원장합계", "입금기록액", "차액", "대조상태", "비고"] if c in ym_ledger_logs.columns]
                st.dataframe(
                    ym_ledger_logs[show_lcols],
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "원장합계": st.column_config.NumberColumn("원장합계", format="%d원"),
                        "입금기록액": st.column_config.NumberColumn("입금기록", format="%d원"),
                        "차액": st.column_config.NumberColumn("차액", format="%+d원"),
                    },
                )

    # 섹션 B & C: 공통 고정비 + 관리비·세금
    col_fix, col_mgmt = st.columns(2)
    with col_fix:
        render_section_banner("B. 공통 고정비", badge=f"{init_b:,}원", accent="slate")
        ed_fix = st.data_editor(
            df_fix[["항목명", "금액", "결제완료", "메모"]],
            use_container_width=True,
            hide_index=True,
            disabled=["항목명"],
            column_config={
                "금액": st.column_config.NumberColumn("금액", format="%,d원", step=1000),
                "결제완료": st.column_config.CheckboxColumn("완료"),
            },
            key=f"ed_fix_{selected_ym}_{ed_ver}",
        )
        ed_fix_total = int(ed_fix["금액"].apply(clean_int).sum()) if ed_fix is not None and not ed_fix.empty else init_b

    with col_mgmt:
        render_section_banner("C. 관리비 · 세금", badge=f"{init_c:,}원", accent="amber")
        ed_mgmt = st.data_editor(
            df_mgmt[["항목명", "납부일", "금액", "결제완료", "메모"]],
            use_container_width=True,
            hide_index=True,
            disabled=["항목명", "납부일"],
            column_config={
                "납부일": st.column_config.TextColumn("납부일", width="small"),
                "금액": st.column_config.NumberColumn("금액", format="%,d원", step=1000),
                "결제완료": st.column_config.CheckboxColumn("완료"),
            },
            key=f"ed_mgmt_{selected_ym}_{ed_ver}",
        )
        ed_mgmt_total = int(ed_mgmt["금액"].apply(clean_int).sum()) if ed_mgmt is not None and not ed_mgmt.empty else init_c

    # 섹션 D: 선결제 / 수시결제
    render_section_banner("D. 선결제 · 수시결제", badge=f"{init_d:,}원", accent="blue")
    ed_pre = st.data_editor(
        df_pre[["항목명", "부분합계그룹", "금액", "횟수", "메모"]],
        use_container_width=True,
        hide_index=True,
        disabled=["항목명", "부분합계그룹"],
        column_config={
            "항목명": st.column_config.TextColumn("항목명", width="medium"),
            "부분합계그룹": st.column_config.TextColumn("분류", width="small"),
            "금액": st.column_config.NumberColumn("합계금액", format="%,d원", step=1000),
            "횟수": st.column_config.NumberColumn("횟수", format="%d회", step=1, min_value=0),
        },
        key=f"ed_pre_{selected_ym}_{ed_ver}",
    )
    ed_pre_total = int(ed_pre["금액"].apply(clean_int).sum()) if ed_pre is not None and not ed_pre.empty else init_d

    # 섹션 E & F: 기타지출 + 고기 단가/총량(kg)
    col_misc, col_meat = st.columns([1.15, 1.0])
    with col_misc:
        render_section_banner("E. 기타지출", badge=f"{misc_sum:,}원", accent="rose")
        ed_misc = st.data_editor(
            work_misc,
            use_container_width=True,
            num_rows="dynamic",
            hide_index=True,
            column_config={
                "일자": st.column_config.TextColumn("일자", width="small"),
                "내용": st.column_config.TextColumn("지출 내용", width="medium"),
                "금액": st.column_config.NumberColumn("금액", format="%,d원", step=1000),
                "메모": st.column_config.TextColumn("메모"),
            },
            key=f"ed_misc_{selected_ym}_{ed_ver}",
        )
        ed_misc_total = int(ed_misc["금액"].apply(clean_int).sum()) if ed_misc is not None and not ed_misc.empty else misc_sum

    with col_meat:
        tot_kg = round(float(work_meat["총량(kg)"].apply(clean_float).sum()), 2) if not work_meat.empty else 0.0
        render_section_banner("F. 고기 단가 · 총량(kg)", badge=f"{tot_kg:.1f} kg", accent="indigo")
        ed_meat = st.data_editor(
            work_meat[["부위명", "kg단가", "총량(kg)"]],
            use_container_width=True,
            hide_index=True,
            disabled=["부위명"],
            column_config={
                "kg단가": st.column_config.NumberColumn("1kg 단가", format="%,d원", step=100),
                "총량(kg)": st.column_config.NumberColumn("월 총량", format="%.2f kg", step=0.5),
            },
            key=f"ed_meat_{selected_ym}_{ed_ver}",
        )

    # A~E 실시간 종합 합계 1줄 요약 바
    all_live_total = ed_eom_total + ed_fix_total + ed_mgmt_total + ed_pre_total + ed_misc_total
    st.markdown(
        f'<div class="settle-total-bar">'
        f'<div style="font-size:0.84rem; color:#475569;">'
        f'<span style="color:#059669; font-weight:700;">말일 {ed_eom_total:,}</span> · '
        f'<span style="color:#334155; font-weight:700;">고정 {ed_fix_total:,}</span> · '
        f'<span style="color:#D97706; font-weight:700;">관리 {ed_mgmt_total:,}</span> · '
        f'<span style="color:#2563EB; font-weight:700;">수시 {ed_pre_total:,}</span> · '
        f'<span style="color:#E11D48; font-weight:700;">기타 {ed_misc_total:,}</span>'
        f'</div>'
        f'<div style="font-size:1.08rem; font-weight:800; color:#0F172A;">'
        f'총 지출 <span style="color:#2563EB;">{all_live_total:,}원</span>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # 편집 결과를 하나의 entries DataFrame으로 재조합하는 헬퍼
    def _collect_edited_entries() -> pd.DataFrame:
        merged = work_entries.copy()
        for sub_df, cols in [
            (ed_eom, ["금액", "결제완료", "메모"]),
            (ed_fix, ["금액", "결제완료", "메모"]),
            (ed_mgmt, ["금액", "결제완료", "메모"]),
            (ed_pre, ["금액", "횟수", "메모"]),
        ]:
            if sub_df is None or sub_df.empty:
                continue
            for _, r in sub_df.iterrows():
                mask = merged["항목명"] == r["항목명"]
                for c in cols:
                    merged.loc[mask, c] = r[c]
        return merged

    st.divider()
    sv1, sv2 = st.columns([1.4, 1.0])
    with sv1:
        if st.button(f"💾 [{selected_ym}] 월말정산 구글 시트 저장", type="primary", use_container_width=True, key="btn_save_all_month"):
            final_entries = _collect_edited_entries()
            final_misc = ed_misc.copy() if ed_misc is not None else pd.DataFrame(columns=["일자", "내용", "금액", "메모"])
            final_meat = ed_meat.copy() if ed_meat is not None else pd.DataFrame(columns=["부위명", "kg단가", "총량(kg)"])

            with st.spinner("구글 시트에 저장 중..."):
                save_month_settlement(
                    store_cfg["db_id"],
                    selected_ym,
                    final_entries[ENTRIES_HEADERS],
                    final_misc,
                    final_meat,
                )
                if store_cfg.get("sales_id") and int(new_sales) != cur_sales:
                    upsert_month_sales(store_cfg["sales_id"], selected_ym, int(new_sales))

            st.cache_data.clear()
            st.session_state["settle_loaded_sig"] = ""
            st.success(f"[{selected_store}] {ym_to_kor(selected_ym)} 월말정산 저장이 완료되었습니다!")
            st.rerun()

    with sv2:
        final_entries_dl = _collect_edited_entries()
        df_sum_dl = build_monthly_summary_df(
            df_entries_all, df_misc_all, df_meat_all, sales_map, payroll_map, payroll_offset_next_month=pay_offset
        )
        try:
            from menu_utils import load_menu_history
            df_menu_hist = load_menu_history(store_cfg.get("db_id", ""))
        except Exception:
            df_menu_hist = None
        df_mt_dl = build_meat_cost_trend_df(df_meat_all, df_menu_history=df_menu_hist)
        xlsx_bytes = build_settlement_excel(
            store_name=selected_store,
            ym=selected_ym,
            sales=int(new_sales),
            labor_cost=cur_labor,
            labor_tab_ym=linked_pay_ym,
            df_entries_m=final_entries_dl,
            df_misc_m=ed_misc if ed_misc is not None else pd.DataFrame(),
            df_meat_m=ed_meat if ed_meat is not None else pd.DataFrame(),
            df_summary_all=df_sum_dl,
            df_meat_trend=df_mt_dl,
        )
        st.download_button(
            label=f"📥 {selected_ym} 정산 엑셀(.xlsx) 다운로드",
            data=xlsx_bytes,
            file_name=f"월말정산_{selected_store}_{selected_ym}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )


# -------------------------------------------------------------------------
# TAB 2: 통장 · 카드 · 네이버/쿠팡 거래내역 자동 분류기
# -------------------------------------------------------------------------
with tab_import_tx:
    render_section_banner("거래내역 자동 분류", badge="은행 · 카드 · 쇼핑 엑셀", accent="blue")

    uploaded_files = st.file_uploader(
        "거래내역 파일 업로드 (.xlsx, .csv 복수 선택 가능)",
        type=["xlsx", "xls", "csv"],
        accept_multiple_files=True,
        key="tx_multi_uploader",
    )

    if uploaded_files:
        parsed_chunks = []
        for idx, uf in enumerate(uploaded_files):
            df_raw = read_uploaded_table(uf.name, uf.getvalue())
            if df_raw.empty:
                st.warning(f"⚠️ `{uf.name}` 파일을 읽지 못했습니다. (빈 파일이거나 지원되지 않는 형식)")
                continue

            guess = guess_tx_columns(df_raw)
            cols = list(df_raw.columns)
            with st.expander(f"📄 {uf.name} ({len(df_raw)}행) — 컬럼 매핑 확인", expanded=(idx == 0)):
                cc1, cc2, cc3 = st.columns([1.0, 1.4, 1.0])
                date_col = cc1.selectbox(
                    "일자 컬럼",
                    options=cols,
                    index=cols.index(guess["date_col"]) if guess["date_col"] in cols else 0,
                    key=f"tx_dcol_{idx}_{uf.name}",
                )
                desc_cols = cc2.multiselect(
                    "거래처/적요/상품명 컬럼 (복수 선택 가능)",
                    options=cols,
                    default=guess["desc_cols"],
                    key=f"tx_desccol_{idx}_{uf.name}",
                )
                amt_col = cc3.selectbox(
                    "출금/결제금액 컬럼",
                    options=cols,
                    index=cols.index(guess["amount_col"]) if guess["amount_col"] in cols else 0,
                    key=f"tx_acol_{idx}_{uf.name}",
                )
                if not desc_cols:
                    desc_cols = [cols[0]]

            df_cls = classify_transactions(
                df_raw,
                date_col=date_col,
                desc_cols=desc_cols,
                amount_col=amt_col,
                master_df=df_items_master,
                source_label=uf.name.rsplit(".", 1)[0][:18],
            )
            if not df_cls.empty:
                parsed_chunks.append(df_cls)

        if parsed_chunks:
            df_all_cls = pd.concat(parsed_chunks, ignore_index=True)
            item_choices = ["미분류(기타지출)", "제외"] + df_items_master["항목명"].astype(str).tolist()

            total_cnt = len(df_all_cls)
            auto_cnt = int((df_all_cls["분류항목"] != "미분류(기타지출)").sum())
            unmatched_cnt = total_cnt - auto_cnt

            st.info(
                f"✅ 총 **{total_cnt}건** 중 **{auto_cnt}건** 자동 분류 완료 · 미분류 **{unmatched_cnt}건** "
                "(아래 표에서 분류항목을 직접 바꾸거나 [포함] 체크를 해제할 수 있습니다.)"
            )

            only_unmatched = st.checkbox("미분류 항목만 먼저 보기", value=False, key="tx_only_unmatched")
            view_df = df_all_cls[df_all_cls["분류항목"] == "미분류(기타지출)"].copy() if only_unmatched else df_all_cls.copy()

            ed_tx = st.data_editor(
                view_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "포함": st.column_config.CheckboxColumn("포함", width="small"),
                    "출처": st.column_config.TextColumn("출처", disabled=True, width="small"),
                    "일자": st.column_config.TextColumn("일자", width="small"),
                    "거래내용": st.column_config.TextColumn("거래내용(적요/가맹점)", width="large"),
                    "금액": st.column_config.NumberColumn("금액", format="%,d원"),
                    "분류항목": st.column_config.SelectboxColumn("분류항목", options=item_choices, width="medium"),
                    "구분": st.column_config.TextColumn("구분", disabled=True, width="small"),
                },
                key="tx_classified_editor",
            )

            # 집계 미리보기 (미분류 필터가 꺼져 있을 때 전체 기준)
            target_tx = ed_tx[(ed_tx["포함"] == True) & (ed_tx["분류항목"] != "제외")].copy()
            if not target_tx.empty:
                matched_tx = target_tx[target_tx["분류항목"] != "미분류(기타지출)"]
                misc_tx = target_tx[target_tx["분류항목"] == "미분류(기타지출)"]

                if not matched_tx.empty:
                    agg_preview = (
                        matched_tx.groupby("분류항목", as_index=False)
                        .agg(금액=("금액", "sum"), 횟수=("금액", "count"))
                        .sort_values("금액", ascending=False)
                    )
                    st.markdown("##### 📊 항목별 자동 집계 미리보기")
                    st.dataframe(
                        agg_preview,
                        use_container_width=True,
                        hide_index=True,
                        column_config={
                            "금액": st.column_config.NumberColumn("합계", format="%,d원"),
                            "횟수": st.column_config.NumberColumn("횟수", format="%d회"),
                        },
                    )

                apply_mode = st.radio(
                    "정산표 반영 방식",
                    options=["기존 금액에 합산(+)", "분류된 항목 금액 덮어쓰기"],
                    horizontal=True,
                    key="tx_apply_mode",
                )
                if st.button(f"⚡ [{selected_ym}] 정산표(1번 탭)에 일괄 반영하기", type="primary", use_container_width=True):
                    new_entries = st.session_state["settle_df_entries"].copy()
                    if not matched_tx.empty:
                        agg_map = matched_tx.groupby("분류항목").agg(amt=("금액", "sum"), cnt=("금액", "count")).to_dict("index")
                        for nm, info in agg_map.items():
                            mask = new_entries["항목명"] == nm
                            if mask.any():
                                if apply_mode.startswith("기존"):
                                    new_entries.loc[mask, "금액"] = new_entries.loc[mask, "금액"].apply(clean_int) + int(info["amt"])
                                    new_entries.loc[mask, "횟수"] = new_entries.loc[mask, "횟수"].apply(clean_int) + int(info["cnt"])
                                else:
                                    new_entries.loc[mask, "금액"] = int(info["amt"])
                                    new_entries.loc[mask, "횟수"] = int(info["cnt"])

                    new_misc = st.session_state["settle_df_misc"].copy()
                    if not misc_tx.empty:
                        add_misc = pd.DataFrame([
                            {
                                "일자": str(r["일자"]),
                                "내용": str(r["거래내용"])[:40],
                                "금액": clean_int(r["금액"]),
                                "메모": f"자동분류({r['출처']})",
                            }
                            for _, r in misc_tx.iterrows()
                        ])
                        new_misc = pd.concat([new_misc, add_misc], ignore_index=True)

                    st.session_state["settle_df_entries"] = new_entries
                    st.session_state["settle_df_misc"] = new_misc
                    st.session_state["settle_editor_ver"] = st.session_state.get("settle_editor_ver", 0) + 1
                    st.success(
                        f"반영 완료! (분류 항목 {len(matched_tx)}건 + 기타지출 {len(misc_tx)}건) "
                        "1번 탭에서 확인 후 [구글 시트 저장]을 눌러 확정하세요."
                    )
                    st.rerun()
    else:
        st.caption("💡 팁: 자주 나오는 거래처가 미분류로 뜨면 **4번 탭 [거래처 규칙 관리]**에 키워드를 추가해 두세요. 다음 달부터는 자동으로 분류됩니다.")


# -------------------------------------------------------------------------
# TAB 3: 종합 손익 · 원가변동 대시보드
# -------------------------------------------------------------------------
with tab_dash:
    df_summary = build_monthly_summary_df(
        df_entries_all, df_misc_all, df_meat_all, sales_map, payroll_map, payroll_offset_next_month=pay_offset
    )
    try:
        from menu_utils import load_menu_history
        df_menu_hist = load_menu_history(store_cfg.get("db_id", ""))
    except Exception:
        df_menu_hist = None
    df_meat_trend = build_meat_cost_trend_df(df_meat_all, df_menu_history=df_menu_hist)

    render_section_banner(
        "월별 종합 손익 · 원가 추이",
        badge=f"누적 {len(df_summary)}개월",
        accent="indigo",
    )

    # 손익분기점 (BEP) 및 일일 목표 매출 계산 (선택 정산월 기준)
    try:
        _yr = 2000 + int(selected_ym.split(".")[0])
        _mo = int(selected_ym.split(".")[1])
        import calendar
        days_in_month = calendar.monthrange(_yr, _mo)[1]
    except Exception:
        days_in_month = 30

    effective_labor = cur_labor
    bep_fc = fixed_sum + mgmt_sum + effective_labor

    bep_vc = meat_sum + food_sum
    if bep_vc <= 0 and cur_sales > 0:
        bep_vc = int(cur_sales * 0.30)

    bep_vc_ratio = (bep_vc / cur_sales) if (cur_sales > 0 and bep_vc < cur_sales) else 0.30
    bep_cm_ratio = max(0.1, 1.0 - bep_vc_ratio)

    bep_sales = int(round(bep_fc / bep_cm_ratio)) if bep_fc > 0 else 0
    daily_bep = int(round(bep_sales / days_in_month)) if bep_sales > 0 else 0
    daily_actual = int(round(cur_sales / days_in_month)) if cur_sales > 0 else 0
    bep_pct = round((cur_sales / bep_sales * 100), 1) if bep_sales > 0 else 0.0
    bep_margin = cur_sales - bep_sales

    if not labor_confirmed:
        bep_status_badge = '<span style="background:#FEF3C7; color:#92400E; padding:3px 10px; border-radius:999px; font-size:0.78rem; font-weight:700;">인건비 확정 대기 중 (고정비 임시 기준)</span>'
        margin_text = f"흑자 여유액: +{bep_margin:,}원 (인건비 반영 전)" if bep_margin >= 0 else f"손익분기까지 {abs(bep_margin):,}원 필요"
    elif bep_margin >= 0:
        bep_status_badge = f'<span style="background:#ECFDF5; color:#065F46; padding:3px 10px; border-radius:999px; font-size:0.78rem; font-weight:700;">🎉 손익분기점 달성 완료 (+{bep_margin:,}원 초과 흑자)</span>'
        margin_text = f"초과 흑자 마진: +{bep_margin:,}원"
    else:
        bep_status_badge = f'<span style="background:#FFF1F2; color:#9F1239; padding:3px 10px; border-radius:999px; font-size:0.78rem; font-weight:700;">⚠️ 손익분기점 미달 (흑자까지 {abs(bep_margin):,}원 부족)</span>'
        margin_text = f"흑자 전환까지: {abs(bep_margin):,}원 필요"

    gauge_pct = min(100.0, max(0.0, bep_pct))
    gauge_color = "#059669" if bep_pct >= 100.0 else ("#D97706" if bep_pct >= 80.0 else "#E11D48")

    st.markdown(
        f'<div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:10px; padding:10px 14px; margin:0 0 12px 0;">'
        f'<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">'
        f'<div>'
        f'<span style="font-size:0.9rem; font-weight:800; color:#0F172A;">{ym_to_kor(selected_ym)} 손익분기점(BEP)</span>'
        f'<span style="font-size:0.77rem; color:#64748B; margin-left:8px;">월 BEP <b>{bep_sales:,}원</b> · 일 최소 <b>{daily_bep:,}원</b> (일평균 {daily_actual:,}원) · 달성률 <b>{bep_pct:.1f}%</b></span>'
        f'</div>'
        f'<div>{bep_status_badge}</div>'
        f'</div>'
        f'<div style="width:100%; height:6px; background:#E2E8F0; border-radius:999px; overflow:hidden; margin-top:8px;">'
        f'<div style="width:{gauge_pct}%; height:100%; background:{gauge_color}; border-radius:999px;"></div>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if df_summary.empty:
        st.info("아직 저장된 월말정산 데이터가 없습니다. 4번 탭에서 기존 엑셀을 이관하거나 1번 탭에서 첫 정산을 저장해 보세요.")
    else:
        df_chart_src = df_summary[
            (df_summary["총지출(인건비제외)"] > 0) | (df_summary["인건비"] > 0) | (df_summary["정산월"] != current_live_ym)
        ]
        if df_chart_src.empty:
            df_chart_src = df_summary
        ch1, ch2 = st.columns(2)
        with ch1:
            st.markdown("##### 📈 매출 · 총지출 · 인건비 · 순이익 추이")
            chart_pl = df_chart_src.set_index("정산월")[["매출", "총지출(인건비제외)", "인건비", "순이익"]]
            st.line_chart(chart_pl, height=280)
        with ch2:
            st.markdown("##### 🥩 고기값 · 식자재 추이")
            chart_cogs = df_chart_src.set_index("정산월")[["고기값", "식자재"]]
            st.bar_chart(chart_cogs, height=280)

        st.markdown("##### 📋 월별 종합 손익표")
        disp_cols = [
            "정산월", "매출", "매출증감", "손익분기매출", "BEP달성률(%)", "고기값", "고기값증감", "식자재", "식자재증감",
            "고기량(kg)", "총지출(인건비제외)", "인건비", "순이익",
            "고기+식자재율(%)", "인건비율(%)", "영업이익률(%)",
        ]
        # 누락 가능한 신규 컬럼 안전 보완 (런타임 캐시/모듈 불일치 대비)
        for c in disp_cols:
            if c not in df_summary.columns:
                df_summary[c] = 0
        valid_disp_cols = [c for c in disp_cols if c in df_summary.columns]
        st.dataframe(
            df_summary[valid_disp_cols].sort_values("정산월", ascending=False) if not df_summary.empty else df_summary,
            use_container_width=True,
            hide_index=True,
            column_config={
                "매출": st.column_config.NumberColumn("매출", format="%,d원"),
                "매출증감": st.column_config.NumberColumn("매출증감", format="%+,d원"),
                "손익분기매출": st.column_config.NumberColumn("손익분기(BEP)", format="%,d원"),
                "BEP달성률(%)": st.column_config.NumberColumn("BEP달성률", format="%.1f%%"),
                "고기값": st.column_config.NumberColumn("고기값", format="%,d원"),
                "고기값증감": st.column_config.NumberColumn("고기값증감", format="%+,d원"),
                "식자재": st.column_config.NumberColumn("식자재", format="%,d원"),
                "식자재증감": st.column_config.NumberColumn("식자재증감", format="%+,d원"),
                "고기량(kg)": st.column_config.NumberColumn("고기량", format="%.2f kg"),
                "총지출(인건비제외)": st.column_config.NumberColumn("총지출(인건비제외)", format="%,d원"),
                "인건비": st.column_config.NumberColumn("인건비", format="%,d원"),
                "순이익": st.column_config.NumberColumn("순이익", format="%,d원"),
                "고기+식자재율(%)": st.column_config.NumberColumn("고기+식자재율", format="%.1f%%"),
                "인건비율(%)": st.column_config.NumberColumn("인건비율", format="%.1f%%"),
                "영업이익률(%)": st.column_config.NumberColumn("영업이익률", format="%.1f%%"),
            },
        )

    render_section_banner("고기 부위별 원가율 추이", badge="1인분 기준", accent="emerald")
    if df_meat_trend.empty:
        st.info("저장된 고기 단가 데이터가 없습니다.")
    else:
        ratio_cols = [c for c in df_meat_trend.columns if c.endswith("_원가율(%)")]
        if ratio_cols:
            chart_mt = df_meat_trend.set_index("정산월")[ratio_cols].rename(
                columns=lambda c: c.replace("_원가율(%)", "")
            )
            st.line_chart(chart_mt, height=260)
        mt_col_cfg = {}
        for c in df_meat_trend.columns:
            if c.endswith("_단가") or c.endswith("_원가") or c.endswith("_판매가"):
                mt_col_cfg[c] = st.column_config.NumberColumn(c, format="%,d원")
            elif c.endswith("_원가율(%)"):
                mt_col_cfg[c] = st.column_config.NumberColumn(c.replace("(%)", ""), format="%.1f%%")
        st.dataframe(
            df_meat_trend.sort_values("정산월", ascending=False),
            use_container_width=True,
            hide_index=True,
            column_config=mt_col_cfg,
        )

    # ---------------------------------------------------------------------
    # [상세 분석 접이식] 육류 매입 중량(kg) · 실전 수율 · 원산지 대조
    # ---------------------------------------------------------------------
    df_meat_kg_valid = (
        df_meat_all[df_meat_all["총량(kg)"] > 0].copy()
        if (df_meat_all is not None and not df_meat_all.empty and "총량(kg)" in df_meat_all.columns)
        else pd.DataFrame()
    )
    if not df_meat_kg_valid.empty:
        with st.expander("🔍 육류 원장 매입량(kg) · 실전 수율(로스 반영) 시뮬레이터 보기", expanded=False):
            piv_kg = (
                df_meat_kg_valid.pivot_table(index="정산월", columns="부위명", values="총량(kg)", aggfunc="sum", fill_value=0.0)
                .round(1)
            )
            ordered_cuts = [c for c in ["삼겹살", "목살", "항정살", "가브리살", "갈매기살", "돼지갈비", "꼬들살", "늑간살"] if c in piv_kg.columns]
            piv_kg = piv_kg[ordered_cuts]

            st.markdown("##### 1) 월별 · 부위별 실제 원육 매입 중량 추이 (kg)")
            st.bar_chart(piv_kg, height=240)

            piv_disp = piv_kg.copy()
            piv_disp["월 총매입(kg)"] = piv_disp.sum(axis=1).round(1)
            piv_disp = piv_disp.reset_index().sort_values("정산월", ascending=False)
            kg_col_cfg = {
                c: st.column_config.NumberColumn(c, format="%.1f kg")
                for c in piv_disp.columns if c != "정산월"
            }
            st.dataframe(piv_disp, width="stretch", hide_index=True, column_config=kg_col_cfg)

            st.markdown("##### 2) 손질 수율(트리밍 로스) 반영 실전 1인분 원가율")
            yc1, yc2 = st.columns([1.2, 2.0], vertical_alignment="center")
            avail_price_yms = sorted(df_meat_all[df_meat_all["kg단가"] > 0]["정산월"].unique().tolist(), reverse=True)
            default_ym_idx = avail_price_yms.index(selected_ym) if selected_ym in avail_price_yms else 0
            with yc1:
                sim_ym = st.selectbox("비교 기준 정산월", options=avail_price_yms, index=default_ym_idx, key="sim_yield_ym")
            with yc2:
                yield_pct = st.slider(
                    "평균 손질 실수율 (%) — 2025년 실측 기본 67%",
                    min_value=50,
                    max_value=100,
                    value=67,
                    step=1,
                    key="sim_yield_pct",
                )

            sub_sim = df_meat_all[df_meat_all["정산월"] == sim_ym]
            sim_pmap = {str(r["부위명"]): clean_int(r["kg단가"]) for _, r in sub_sim.iterrows()}
            measured_yield_map = {"삼겹살": 66.8, "목살": 66.8, "갈매기살": 69.7, "항정살": 67.6, "가브리살": 60.6}

            sim_rows = []
            for sp in MEAT_MENU_SPECS:
                part = sp["부위명"]
                kp = sim_pmap.get(part, 0)
                if kp <= 0:
                    continue
                wg = sp["중량g"]
                sp_price = sp["판매가"]
                theo_cost = int(round(kp * wg / 1000.0))
                theo_pct = round(theo_cost / sp_price * 100.0, 1)
                raw_needed_g = int(round(wg / (yield_pct / 100.0)))
                real_cost = int(round(kp * raw_needed_g / 1000.0))
                real_pct = round(real_cost / sp_price * 100.0, 1)
                sim_rows.append({
                    "메뉴(부위)": f"{part} ({wg}g)",
                    "판매가": sp_price,
                    "1kg 매입단가": kp,
                    "이론 1인분 원가": theo_cost,
                    "이론 원가율": theo_pct,
                    "실투입 원육량": f"{raw_needed_g}g",
                    "실전 1인분 원가": real_cost,
                    "실전 원가율": real_pct,
                    "25년 실측수율": f"{measured_yield_map.get(part, 67.0):.1f}%",
                })

            if sim_pmap.get("삼겹살", 0) > 0 and sim_pmap.get("목살", 0) > 0:
                set_kp = int(round((sim_pmap["삼겹살"] + sim_pmap["목살"]) / 2.0))
                set_price = 48000
                set_theo = int(round(set_kp * 500 / 1000.0))
                set_raw_g = int(round(500 / (yield_pct / 100.0)))
                set_real = int(round(set_kp * set_raw_g / 1000.0))
                sim_rows.append({
                    "메뉴(부위)": "삼겹·목살 SET (500g)",
                    "판매가": set_price,
                    "1kg 매입단가": set_kp,
                    "이론 1인분 원가": set_theo,
                    "이론 원가율": round(set_theo / set_price * 100.0, 1),
                    "실투입 원육량": f"{set_raw_g}g",
                    "실전 1인분 원가": set_real,
                    "실전 원가율": round(set_real / set_price * 100.0, 1),
                    "25년 실측수율": "66.8%",
                })

            if sim_rows:
                st.dataframe(
                    pd.DataFrame(sim_rows),
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "판매가": st.column_config.NumberColumn("판매가", format="%,d원"),
                        "1kg 매입단가": st.column_config.NumberColumn("1kg 단가", format="%,d원"),
                        "이론 1인분 원가": st.column_config.NumberColumn("이론 원가", format="%,d원"),
                        "이론 원가율": st.column_config.NumberColumn("이론 원가율", format="%.1f%%"),
                        "실전 1인분 원가": st.column_config.NumberColumn(f"실전 원가({yield_pct}%)", format="%,d원"),
                        "실전 원가율": st.column_config.NumberColumn("실전 원가율", format="%.1f%%"),
                    },
                )

            if st.button(
                "↩️ 임시 육류 매입데이터 제거 (기존 단가 상태로 되돌리기)",
                key="btn_revert_temp_meat",
                width="stretch",
            ):
                with st.spinner("기존 고기원가 시트 상태로 원복 중..."):
                    revert_temp_meat_ledger_data(store_cfg["db_id"])
                st.cache_data.clear()
                st.session_state["settle_loaded_sig"] = ""
                st.success("기존 고기원가 데이터 상태로 원복되었습니다.")
                st.rerun()


# -------------------------------------------------------------------------
# TAB 4: 거래처 규칙 관리 & 과거 엑셀 일괄 이관
# -------------------------------------------------------------------------
with tab_config:
    render_section_banner(
        "거래처 · 자동분류 키워드 규칙",
        badge=f"총 {len(df_items_master)}개",
        accent="slate",
    )
    ed_master = st.data_editor(
        df_items_master,
        use_container_width=True,
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "대분류": st.column_config.SelectboxColumn("대분류", options=["공통", "관리비", "변동매입"]),
            "결제방식": st.column_config.SelectboxColumn("결제방식", options=["자동이체", "고지납부", "말일결제", "선결제/수시"]),
            "부분합계그룹": st.column_config.SelectboxColumn("부분합계그룹", options=["고정비", "관리비", "고기", "식자재", "주류음료", "기타매입"]),
            "기본금액": st.column_config.NumberColumn("기본금액", format="%,d원", step=1000),
            "정렬순서": st.column_config.NumberColumn("정렬순서", format="%d", step=10),
            "사용여부": st.column_config.SelectboxColumn("사용여부", options=["TRUE", "FALSE"]),
            "담당자명": st.column_config.TextColumn("담당자명", width="small"),
            "문자수신번호": st.column_config.TextColumn("문자수신번호", width="medium"),
            "메일식별키워드": st.column_config.TextColumn("메일식별키워드", width="medium"),
            "원장파서유형": st.column_config.SelectboxColumn("원장파서유형", options=LEDGER_PARSER_TYPES, default="미사용"),
        },
        key="ed_master_items",
    )
    if st.button("💾 거래처 마스터 · 키워드 규칙 저장", type="primary", use_container_width=True):
        with st.spinner("항목 마스터를 저장하는 중..."):
            save_settlement_items_master(store_cfg["db_id"], ed_master)
        st.cache_data.clear()
        st.session_state["settle_loaded_sig"] = ""
        st.success("거래처 마스터 및 자동분류 키워드가 저장되었습니다.")
        st.rerun()

    with st.expander("📥 기존 정산 엑셀 일괄 이관 (초기 세팅용)", expanded=False):
        legacy_file = st.file_uploader(
            "기존 월말정산 엑셀 파일 선택 (.xlsx)",
            type=["xlsx"],
            key="legacy_xlsx_uploader",
        )
        if legacy_file is not None:
            df_le, df_lm, df_lk, l_sales, l_logs = parse_legacy_settlement_excel(
                legacy_file.getvalue(), master_df=df_items_master
            )
            st.success(
                f"파싱 완료: **{len(l_logs)}개월** 시트 감지 · 내역 {len(df_le)}건 · 기타지출 {len(df_lm)}건 · 고기단가 {len(df_lk)}건"
            )
            overwrite_opt = st.checkbox("이미 저장된 동일 월 데이터가 있으면 덮어쓰기", value=True, key="legacy_overwrite")
            if st.button("🚀 파싱된 과거 데이터를 구글 시트로 일괄 이관", type="primary", use_container_width=True):
                with st.spinner("구글 시트에 과거 정산 데이터를 저장하는 중..."):
                    save_bulk_imported_settlement(
                        db_id=store_cfg["db_id"],
                        df_entries_all=df_le,
                        df_misc_all=df_lm,
                        df_meat_all=df_lk,
                        sales_id=store_cfg.get("sales_id", ""),
                        sales_dict=l_sales,
                        overwrite_existing=overwrite_opt,
                    )
                st.cache_data.clear()
                st.session_state["settle_loaded_sig"] = ""
                st.success(f"{len(l_logs)}개월 과거 데이터 이관이 완료되었습니다!")
                st.rerun()


# -------------------------------------------------------------------------
# TAB 5: 식자재(해담썬) 원장 PDF 대조 · 단가 감시 · 봇 이력/마스터 관리
# -------------------------------------------------------------------------
with tab_ing:
    if tab_ing.open:
        render_ingredients_settlement_tab(store_cfg["db_id"], selected_store)
