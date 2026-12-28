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
import hashlib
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
if (
    not hasattr(_settle_mod, "build_vendor_ledger_sms")
    or not hasattr(_settle_mod, "LEDGER_PARSER_TYPES")
    or not hasattr(_settle_mod, "CORE_LEDGER_VENDORS")
    or not hasattr(_settle_mod, "update_vendor_contact_in_master")
    or not hasattr(_settle_mod, "build_yearly_summary_df")
    or not hasattr(_settle_mod, "build_mom_expense_diff_df")
):
    _settle_mod = importlib.reload(_settle_mod)
if not hasattr(_ing_ui_mod, "render_ingredients_settlement_tab"):
    _ing_ui_mod = importlib.reload(_ing_ui_mod)

from store_registry import (
    MASTER_DB_ID,
    load_all_stores,
    load_store_settings,
    bump_db_cache_version,
    update_store_setting_keys,
)
from ui_styles import apply_base_theme, format_kr_phone, render_section_banner, render_page_header, render_auth_gate
from bot_hub_utils import enqueue_bot_command
from settlement_utils import (
    ENTRIES_HEADERS,
    MISC_HEADERS,
    MEAT_HEADERS,
    MEAT_MENU_SPECS,
    LEDGER_PARSER_TYPES,
    DEFAULT_LEDGER_EMAIL,
    CORE_LEDGER_VENDORS,
    clean_int,
    clean_float,
    normalize_ym,
    next_ym,
    prev_ym,
    ym_to_kor,
    list_selectable_months,
    load_settlement_bundle,
    save_settlement_items_master,
    update_vendor_contact_in_master,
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
    build_yearly_summary_df,
    build_mom_expense_diff_df,
    build_meat_cost_trend_df,
    build_settlement_excel,
    build_vendor_ledger_sms,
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
    .closing-strip {
        background: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-radius: 9px;
        padding: 0.44rem 0.8rem;
        margin: -0.25rem 0 0.65rem 0;
        display: flex;
        justify-content: space-between;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        font-size: 0.79rem;
        color: #334155;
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
is_authed = st.session_state.get("authenticated", False) or st.session_state.get(auth_key, False)
if not is_authed:
    selected_store = render_page_header(
        "월말정산",
        list(STORES.keys()),
        store_key="settle_store_sel",
        refresh_key="settle_auth_refresh_btn",
        on_refresh=lambda: load_store_settings.clear(),
        header_key="page_top_hdr_settle_auth",
    )
    store_cfg = STORES[selected_store]
    app_cfg = load_store_settings(store_cfg["db_id"], selected_store)
    admin_pw = str(app_cfg.get("admin_password", "0524")).strip()
    store_title = str(app_cfg.get("store_title") or selected_store).strip()
    auth_key = f"settle_auth_{selected_store}"
    if not render_auth_gate(
        store_title=store_title,
        description="월별 매출·지출 정산 및 말일결제 관리를 위해 관리자 비밀번호를 입력하세요.",
        admin_password=admin_pw,
        form_key=f"settle_login_form_{selected_store}",
        extra_auth_keys=(auth_key,),
    ):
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
        with st.popover("옵션", width="stretch"):
            pay_offset = st.checkbox(
                "인건비 익월 탭(+1개월) 매칭",
                value=False,
                help="기본(꺼짐): 정산월과 같은 급여히스토리 탭 매칭 (예: 26.11 정산 ↔ 26.11 탭)",
                key="settle_pay_offset",
            )
            linked_preview = next_ym(selected_ym) if pay_offset else selected_ym
            st.caption(f"연동 급여 탭: **{linked_preview}**")
    with hc5:
        if st.button("새로고침", width="stretch", key="settle_refresh"):
            bump_db_cache_version(store_cfg["db_id"], clear_settings=True)
            st.cache_data.clear()
            st.session_state["settle_loaded_sig"] = ""
            st.session_state.pop("settle_xlsx_ready", None)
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
            p_v = clean_int(r["kg단가"])
            k_v = clean_float(r["총량(kg)"])
            raw_src = str(r.get("단가출처", "")).strip()
            if not raw_src and p_v > 0:
                raw_src = "원장가중평균" if (p_v % 500 != 0) else "월말수기"
            smap[str(r["부위명"]).strip()] = (p_v, k_v, raw_src)

    rows = []
    for sp in MEAT_MENU_SPECS:
        part = sp["부위명"]
        if part == "돼지갈비" and part not in smap:
            continue
        p_val, kg_val, src_val = smap.get(part, (0, 0.0, ""))
        rows.append({
            "부위명": part,
            "kg단가": p_val,
            "총량(kg)": kg_val,
            "단가출처": src_val,
            "1인분중량(g)": sp["중량g"],
            "판매가": sp["판매가"],
        })
    return pd.DataFrame(rows)


# 세션 상태 초기화 (매장·정산월 변경 또는 봇/타 화면에서 시트 데이터가 갱신되면 즉시 리로드)
_sheet_entries_m = _build_month_entries_df(selected_ym)
_sheet_misc_m = _build_month_misc_df(selected_ym)
_sheet_meat_m = _build_month_meat_df(selected_ym)
_sheet_sig_raw = (
    _sheet_entries_m.to_json(orient="records", force_ascii=False)
    + "||"
    + _sheet_misc_m.to_json(orient="records", force_ascii=False)
    + "||"
    + _sheet_meat_m.to_json(orient="records", force_ascii=False)
)
_sheet_hash = hashlib.md5(_sheet_sig_raw.encode("utf-8")).hexdigest()[:12]
state_sig = f"{selected_store}__{selected_ym}__{_sheet_hash}"
if st.session_state.get("settle_loaded_sig") != state_sig:
    st.session_state["settle_loaded_sig"] = state_sig
    st.session_state["settle_df_entries"] = _sheet_entries_m
    st.session_state["settle_df_misc"] = _sheet_misc_m
    st.session_state["settle_df_meat"] = _sheet_meat_m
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

# 상단 4대 KPI + 3단계 마감 체크바 (탭 1 입력 중 실시간 갱신용 placeholder)
kpi_placeholder = st.empty()
closing_placeholder = st.empty()


def _render_top_summary_bars(sales_val: int, entries_df: pd.DataFrame, misc_df: pd.DataFrame) -> None:
    _fix = int(entries_df[entries_df["대분류"] == "공통"]["금액"].apply(clean_int).sum()) if not entries_df.empty else 0
    _mgmt = int(entries_df[entries_df["대분류"] == "관리비"]["금액"].apply(clean_int).sum()) if not entries_df.empty else 0
    _var = int(entries_df[entries_df["대분류"] == "변동매입"]["금액"].apply(clean_int).sum()) if not entries_df.empty else 0
    _misc = int(misc_df["금액"].apply(clean_int).sum()) if (misc_df is not None and not misc_df.empty) else 0
    _tot_exp = _fix + _mgmt + _var + _misc

    _meat = int(entries_df[entries_df["부분합계그룹"] == "고기"]["금액"].apply(clean_int).sum()) if not entries_df.empty else 0
    _food = int(entries_df[entries_df["부분합계그룹"] == "식자재"]["금액"].apply(clean_int).sum()) if not entries_df.empty else 0
    _net = sales_val - _tot_exp - cur_labor if sales_val > 0 else 0

    _cogs_pct = round((_meat + _food) / sales_val * 100, 1) if sales_val > 0 else 0.0
    _labor_pct = round(cur_labor / sales_val * 100, 1) if (sales_val > 0 and cur_labor > 0) else 0.0
    _settled = (_tot_exp > 0) and labor_confirmed
    _op_pct = round(_net / sales_val * 100, 1) if (sales_val > 0 and _settled) else 0.0

    _sales_sub = "POS 누적 실매출 (당월 진행중)" if selected_ym == current_live_ym else "POS 실매출"
    _labor_val = f"{cur_labor:,}원" if labor_confirmed else "확정 대기"
    _labor_sub = (
        f"인건비율 {_labor_pct:.1f}% ({linked_pay_ym})"
        if labor_confirmed
        else f"{linked_pay_ym} 급여 확정 시 반영"
    )

    if _tot_exp == 0 and not labor_confirmed:
        _p_col, _p_txt, _p_val, _p_sub = "#94A3B8", "#64748B", "정산 대기", "지출 · 인건비 확정 후 산출"
    elif not labor_confirmed:
        _pre_p = sales_val - _tot_exp if sales_val > 0 else -_tot_exp
        _p_col, _p_txt, _p_val, _p_sub = "#D97706", "#B45309", f"잠정 {_pre_p:,}원", "인건비 차감 전 (급여 확정 대기)"
    elif _tot_exp == 0:
        _p_col, _p_txt, _p_val, _p_sub = "#94A3B8", "#64748B", "지출 미입력", "월말 지출 입력 후 산출"
    else:
        _p_col = "#059669" if _net >= 0 else "#E11D48"
        _p_txt, _p_val, _p_sub = _p_col, f"{_net:,}원", f"영업이익률 {_op_pct:.1f}%"

    kpi_placeholder.markdown(
        f'<div class="kpi-grid">'
        f'<div class="kpi-card" style="border-left:4px solid #2563EB;">'
        f'<div class="kpi-label">{ym_to_kor(selected_ym)} 매출</div>'
        f'<div class="kpi-val">{sales_val:,}원</div>'
        f'<div class="kpi-sub">{_sales_sub}</div>'
        f'</div>'
        f'<div class="kpi-card" style="border-left:4px solid #D97706;">'
        f'<div class="kpi-label">총 지출 (인건비 제외)</div>'
        f'<div class="kpi-val">{_tot_exp:,}원</div>'
        f'<div class="kpi-sub">원가율 {_cogs_pct:.1f}% (고기 {_meat:,} · 식자재 {_food:,})</div>'
        f'</div>'
        f'<div class="kpi-card" style="border-left:4px solid #4F46E5;">'
        f'<div class="kpi-label">인건비</div>'
        f'<div class="kpi-val">{_labor_val}</div>'
        f'<div class="kpi-sub">{_labor_sub}</div>'
        f'</div>'
        f'<div class="kpi-card" style="border-left:4px solid {_p_col};">'
        f'<div class="kpi-label">월 순이익</div>'
        f'<div class="kpi-val" style="color:{_p_txt};">{_p_val}</div>'
        f'<div class="kpi-sub">{_p_sub}</div>'
        f'</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    # 3단계 마감 체크바 (말일결제 -> 5일 인건비 -> 10일 4대보험·수익배분)
    _eom_rows = entries_df[entries_df["결제방식"] == "말일결제"] if not entries_df.empty else pd.DataFrame()
    _eom_nonzero = _eom_rows[_eom_rows["금액"].apply(clean_int) > 0] if not _eom_rows.empty else pd.DataFrame()
    _eom_unpaid = _eom_nonzero[_eom_nonzero["결제완료"] != True] if not _eom_nonzero.empty else pd.DataFrame()
    _step1_ok = (not _eom_nonzero.empty) and _eom_unpaid.empty
    if _eom_nonzero.empty:
        _s1_html = '<span style="color:#64748B;">미입력</span>'
    elif _step1_ok:
        _s1_html = '<span style="color:#059669; font-weight:700;">전액 이체완료</span>'
    else:
        _unp_amt = int(_eom_unpaid["금액"].apply(clean_int).sum())
        _s1_html = f'<span style="color:#D97706; font-weight:700;">미이체 {len(_eom_unpaid)}건 ({_unp_amt:,}원)</span>'

    _step2_ok = labor_confirmed
    _s2_html = (
        f'<span style="color:#059669; font-weight:700;">확정 ({cur_labor:,}원)</span>'
        if _step2_ok
        else '<span style="color:#D97706; font-weight:700;">확정 대기</span>'
    )

    _ins4_rows = (
        entries_df[entries_df["항목명"].astype(str).str.contains("4대보험", na=False)]
        if not entries_df.empty
        else pd.DataFrame()
    )
    _ins4_amt = int(_ins4_rows["금액"].apply(clean_int).sum()) if not _ins4_rows.empty else 0
    _step3_ok = _ins4_amt > 0
    _s3_html = (
        f'<span style="color:#059669; font-weight:700;">반영 ({_ins4_amt:,}원)</span>'
        if _step3_ok
        else '<span style="color:#D97706; font-weight:700;">미입력</span>'
    )

    if _step1_ok and _step2_ok and _step3_ok:
        _ready_badge = '<span style="background:#ECFDF5; color:#065F46; padding:2px 9px; border-radius:999px; font-weight:700; font-size:0.76rem;">10일 수익배분 준비 완료</span>'
    else:
        _ready_badge = '<span style="background:#FEF3C7; color:#92400E; padding:2px 9px; border-radius:999px; font-weight:700; font-size:0.76rem;">마감 진행중</span>'

    closing_placeholder.markdown(
        f'<div class="closing-strip">'
        f'<div>'
        f'<b>① 말일결제:</b> {_s1_html} &nbsp;·&nbsp; '
        f'<b>② 5일 인건비:</b> {_s2_html} &nbsp;·&nbsp; '
        f'<b>③ 10일 4대보험:</b> {_s3_html}'
        f'</div>'
        f'<div>{_ready_badge}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


_render_top_summary_bars(cur_sales, work_entries, work_misc)


# =========================================================================
# 4. 5개 기능 탭 (식자재 원장·단가 탭은 클릭 시 지연 로드)
# =========================================================================
tab_input, tab_import_tx, tab_dash, tab_config, tab_ing = st.tabs(
    [
        "정산 입력",
        "내역 자동분류",
        "월별 손익",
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
            if st.button("매출 저장", width="stretch", key="btn_save_sales"):
                if store_cfg.get("sales_id"):
                    upsert_month_sales(store_cfg["sales_id"], selected_ym, int(new_sales))
                    st.cache_data.clear()
                    st.success(f"{selected_ym} 매출 {int(new_sales):,}원 저장 완료")
                    st.rerun()
                else:
                    st.warning("환경설정에서 매출관리 시트 ID가 등록되어 있지 않습니다.")
        with ac3:
            p_ym = prev_ym(selected_ym)
            if st.button(f"전월({p_ym}) 고정비 복사", width="stretch", key="btn_copy_prev_fixed"):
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
            if st.button("원본 되돌리기", width="stretch", key="btn_reset_month"):
                st.session_state["settle_loaded_sig"] = ""
                st.rerun()

    # A ~ D 지출 데이터 상호배타(Orthogonal) 분리: 어떤 대분류·결제방식 조합이든 중복·누락 없이 정확히 1곳에만 노출
    _is_eom_mask = work_entries["결제방식"] == "말일결제"
    df_eom = work_entries[_is_eom_mask].copy().reset_index(drop=True)
    _non_eom = work_entries[~_is_eom_mask]
    df_fix = _non_eom[_non_eom["대분류"] == "공통"].copy().reset_index(drop=True)
    df_mgmt = _non_eom[_non_eom["대분류"] == "관리비"].copy().reset_index(drop=True)
    df_pre = _non_eom[~_non_eom["대분류"].isin(["공통", "관리비"])].copy().reset_index(drop=True)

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
        width="stretch",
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

    # 거래처 입금확인 · 거래원장 요청 문자 발송 (핵심 5대 업체 + 번호 등록 업체 + 자유 직접 입력)
    eom_amt_map = {}
    if ed_eom is not None and not ed_eom.empty:
        for _, _er in ed_eom.iterrows():
            eom_amt_map[str(_er["항목명"]).strip()] = clean_int(_er["금액"])

    master_by_name = {}
    if not df_items_master.empty:
        for _, _mr in df_items_master.iterrows():
            if str(_mr.get("사용여부", "TRUE")).strip().upper() == "FALSE":
                continue
            master_by_name[str(_mr.get("항목명", "")).strip()] = _mr

    vendor_candidates = []
    used_item_keys = set()

    # 1) 핵심 5대 원장 요청 업체 (하람에프엔비 · 수림파트너 · 도원에프엔비 · 알찬유통 · 청담주류)
    for _preset in CORE_LEDGER_VENDORS:
        matched_key = next((k for k in _preset["item_keys"] if k in master_by_name), _preset["item_keys"][0])
        used_item_keys.update(_preset["item_keys"])
        _mr = master_by_name.get(matched_key)
        v_contact = str(_mr.get("담당자명", "")).strip() if _mr is not None else ""
        v_phone = str(_mr.get("문자수신번호", "")).strip() if _mr is not None else ""
        if matched_key == "식자재":
            v_contact = v_contact or str(app_cfg.get("haedamsun_contact", "")).strip()
            v_phone = v_phone or str(app_cfg.get("haedamsun_phone", "010-3299-9461")).strip()
        v_amt = 0
        for _k in _preset["item_keys"]:
            if _k in eom_amt_map and eom_amt_map[_k] > 0:
                v_amt = eom_amt_map[_k]
                break
        vendor_candidates.append(
            {
                "label": _preset["dropdown_label"],
                "display_name": _preset["display_name"],
                "item_key": matched_key,
                "contact": v_contact,
                "phone": v_phone,
                "amount": v_amt,
                "is_custom": False,
            }
        )

    # 2) 그 외 '거래처 · 설정'에 연락처가 등록된 추가 업체 (타 매장/신규 거래처 자동 확장)
    for _nm, _mr in master_by_name.items():
        if _nm in used_item_keys:
            continue
        v_phone = str(_mr.get("문자수신번호", "")).strip()
        if not v_phone:
            continue
        vendor_candidates.append(
            {
                "label": f"{_nm} (등록 거래처)",
                "display_name": _nm,
                "item_key": _nm,
                "contact": str(_mr.get("담당자명", "")).strip(),
                "phone": v_phone,
                "amount": eom_amt_map.get(_nm, 0),
                "is_custom": False,
            }
        )

    # 3) 자유 직접 입력 옵션
    CUSTOM_VENDOR_LABEL = "+ 직접 입력 (자유 발송)"
    vendor_candidates.append(
        {
            "label": CUSTOM_VENDOR_LABEL,
            "display_name": "",
            "item_key": "",
            "contact": "",
            "phone": "",
            "amount": 0,
            "is_custom": True,
        }
    )

    ym_ledger_logs = (
        df_ledger_logs[df_ledger_logs["정산월"] == selected_ym].copy()
        if df_ledger_logs is not None and not df_ledger_logs.empty
        else pd.DataFrame()
    )
    exp_badge = f" · 이번 달 원장 {len(ym_ledger_logs)}건 수집됨" if not ym_ledger_logs.empty else ""
    with st.expander(f"거래처 입금확인 · 거래원장 이메일 요청 문자 발송{exp_badge}", expanded=False):
        reply_email_default = str(app_cfg.get("ledger_email", DEFAULT_LEDGER_EMAIL) or DEFAULT_LEDGER_EMAIL).strip()
        sender_store_phone = str(app_cfg.get("store_phone", "031-713-0342") or "031-713-0342").strip()
        v_labels = [v["label"] for v in vendor_candidates]
        v_map = {v["label"]: v for v in vendor_candidates}

        vc1, vc2 = st.columns([1.3, 1.1], vertical_alignment="bottom")
        with vc1:
            sel_v_label = st.selectbox(
                "대상 업체",
                options=v_labels,
                index=0,
                key=f"settle_sms_vendor_{selected_store}_{selected_ym}",
            )
        v_info = v_map[sel_v_label]
        with vc2:
            sms_mode_lbl = st.segmented_control(
                "발송 용도",
                options=["입금완료 + 원장요청", "정산확인용 원장요청"],
                default="입금완료 + 원장요청",
                key=f"settle_sms_mode_{selected_store}_{selected_ym}",
            ) or "입금완료 + 원장요청"

        mode_code = "request_only" if sms_mode_lbl == "정산확인용 원장요청" else "paid_and_request"

        if v_info["is_custom"]:
            fc1, fc2, fc3, fc4 = st.columns([1.1, 0.9, 1.15, 0.95], vertical_alignment="bottom")
            in_vendor_disp = fc1.text_input(
                "업체명",
                value="",
                placeholder="예: 비제이무역",
                key=f"settle_sms_custom_name_{selected_store}_{selected_ym}",
            )
            in_v_contact = fc2.text_input(
                "담당자명 (선택)",
                value="",
                placeholder="예: 홍길동",
                key=f"settle_sms_custom_contact_{selected_store}_{selected_ym}",
            )
            in_v_phone = fc3.text_input(
                "수신번호",
                value="",
                placeholder="숫자만 입력 (예: 01012345678)",
                key=f"settle_sms_custom_phone_{selected_store}_{selected_ym}",
            )
            in_paid_amt = int(
                fc4.number_input(
                    "입금액 (원 · 선택)",
                    min_value=0,
                    step=10000,
                    value=0,
                    key=f"settle_sms_custom_amt_{selected_store}_{selected_ym}",
                )
            )
            target_item_key = in_vendor_disp.strip() or "기타거래처"
            target_disp_name = in_vendor_disp.strip() or "거래처"
        else:
            target_item_key = v_info["item_key"]
            target_disp_name = v_info["display_name"]
            in_paid_amt = int(v_info["amount"])
            rc1, rc2, rc3 = st.columns([0.9, 1.35, 0.65], vertical_alignment="bottom")
            in_v_contact = rc1.text_input(
                "담당자명 (선택)",
                value=v_info["contact"],
                placeholder="비워두면 생략",
                key=f"settle_sms_contact_{selected_store}_{selected_ym}_{target_item_key}",
            )
            in_v_phone = rc2.text_input(
                "수신번호",
                value=v_info["phone"],
                placeholder="숫자만 입력 (예: 01012345678)",
                key=f"settle_sms_phone_{selected_store}_{selected_ym}_{target_item_key}",
            )
            with rc3:
                if st.button(
                    "번호 저장",
                    width="stretch",
                    key=f"btn_save_vphone_{selected_store}_{selected_ym}_{target_item_key}",
                ):
                    fmt_v_ph = format_kr_phone(in_v_phone)
                    ok_saved = update_vendor_contact_in_master(
                        store_cfg["db_id"],
                        df_items_master,
                        target_item_key,
                        fmt_v_ph,
                        in_v_contact.strip(),
                    )
                    if target_item_key == "식자재":
                        update_store_setting_keys(
                            store_cfg["db_id"],
                            {
                                "haedamsun_contact": in_v_contact.strip(),
                                "haedamsun_phone": fmt_v_ph or "010-3299-9461",
                            },
                            selected_store,
                        )
                    if ok_saved:
                        st.success(f"{target_disp_name} 연락처 저장 완료")
                        st.rerun()
                    else:
                        st.warning("'거래처 · 설정' 탭에 해당 항목이 없습니다.")

        default_sms_body = build_vendor_ledger_sms(
            store_name=selected_store,
            ym=selected_ym,
            vendor_label=target_disp_name,
            contact_name=in_v_contact.strip(),
            paid_amount=in_paid_amt,
            reply_email=reply_email_default,
            mode=mode_code,
        )
        sms_body_in = st.text_area(
            f"문자 내용 (자유 수정 가능 · 발신 {sender_store_phone} · 원장 수신 {reply_email_default})",
            value=default_sms_body,
            height=105,
            key=f"settle_sms_body_{selected_store}_{selected_ym}_{target_item_key}_{target_disp_name}_{mode_code}_{in_paid_amt}_{in_v_contact.strip()}",
        )
        sb1, sb2 = st.columns([1.6, 1.0])
        with sb1:
            btn_lbl = f"{target_disp_name} 문자 발송 요청" if target_disp_name else "문자 발송 요청"
            if st.button(
                btn_lbl,
                type="primary",
                width="stretch",
                key=f"btn_send_vendor_sms_{selected_store}_{selected_ym}",
            ):
                clean_to = in_v_phone.strip()
                if not clean_to:
                    st.error("수신번호를 입력해 주세요.")
                elif not sms_body_in.strip():
                    st.error("문자 내용을 입력해 주세요.")
                else:
                    payload = {
                        "store_name": selected_store,
                        "db_id": store_cfg["db_id"],
                        "ym": selected_ym,
                        "vendor_name": target_item_key,
                        "vendor_display_name": target_disp_name,
                        "contact_name": in_v_contact.strip(),
                        "to_phone": clean_to,
                        "from_phone": sender_store_phone,
                        "paid_amount": in_paid_amt,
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
                                f"[{target_disp_name}] 문자 발송 요청 등록 완료 ({cmd_id}) — "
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
            width="stretch",
            height=300,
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
            width="stretch",
            height=300,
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

    # 섹션 D: 선결제 / 수시결제 (스크롤 높이 제한으로 화면 간결화)
    render_section_banner("D. 선결제 · 수시결제", badge=f"{init_d:,}원", accent="blue")
    ed_pre = st.data_editor(
        df_pre[["항목명", "부분합계그룹", "금액", "횟수", "메모"]],
        width="stretch",
        height=270,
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
            width="stretch",
            height=245,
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
        if "단가출처" not in work_meat.columns:
            work_meat["단가출처"] = ""
        ed_meat = st.data_editor(
            work_meat[["부위명", "kg단가", "총량(kg)", "단가출처"]],
            width="stretch",
            height=245,
            hide_index=True,
            disabled=["부위명", "단가출처"],
            column_config={
                "kg단가": st.column_config.NumberColumn("1kg 단가", format="%,d원", step=100),
                "총량(kg)": st.column_config.NumberColumn("월 총량", format="%.2f kg", step=0.5),
                "단가출처": st.column_config.TextColumn("출처", width="small"),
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

    # 편집 결과를 하나의 entries DataFrame으로 재조합하는 헬퍼 + 상단 KPI/마감바 실시간 갱신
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

    live_entries_now = _collect_edited_entries()
    _render_top_summary_bars(int(new_sales), live_entries_now, ed_misc if ed_misc is not None else work_misc)

    st.divider()
    sv1, sv2 = st.columns([1.4, 1.0])
    with sv1:
        if st.button(f"[{selected_ym}] 월말정산 구글 시트 저장", type="primary", width="stretch", key="btn_save_all_month"):
            final_entries = live_entries_now
            final_misc = ed_misc.copy() if ed_misc is not None else pd.DataFrame(columns=["일자", "내용", "금액", "메모"])
            final_meat = (
                ed_meat[["부위명", "kg단가", "총량(kg)"]].copy()
                if ed_meat is not None and not ed_meat.empty
                else pd.DataFrame(columns=["부위명", "kg단가", "총량(kg)"])
            )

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
            st.session_state.pop("settle_xlsx_ready", None)
            st.success(f"[{selected_store}] {ym_to_kor(selected_ym)} 월말정산 저장이 완료되었습니다.")
            st.rerun()

    with sv2:
        # 지연 엑셀 생성 (매 셀 수정 시 불필요한 엑셀 재빌드 제거 -> 편집 속도 개선)
        ready_info = st.session_state.get("settle_xlsx_ready")
        is_ready_match = (
            isinstance(ready_info, dict)
            and ready_info.get("store") == selected_store
            and ready_info.get("ym") == selected_ym
        )
        if not is_ready_match:
            if st.button(f"{selected_ym} 정산 엑셀(.xlsx) 생성", width="stretch", key="btn_prep_excel"):
                with st.spinner("정산 엑셀 생성 중..."):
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
                        df_entries_m=live_entries_now,
                        df_misc_m=ed_misc if ed_misc is not None else pd.DataFrame(),
                        df_meat_m=ed_meat if ed_meat is not None else pd.DataFrame(),
                        df_summary_all=df_sum_dl,
                        df_meat_trend=df_mt_dl,
                    )
                st.session_state["settle_xlsx_ready"] = {
                    "store": selected_store,
                    "ym": selected_ym,
                    "bytes": xlsx_bytes,
                }
                st.rerun()
        else:
            dl_c1, dl_c2 = st.columns([2.2, 0.8])
            with dl_c1:
                st.download_button(
                    label=f"{selected_ym} 엑셀 다운로드",
                    data=ready_info["bytes"],
                    file_name=f"월말정산_{selected_store}_{selected_ym}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                    width="stretch",
                )
            with dl_c2:
                if st.button("재생성", width="stretch", key="btn_regen_excel"):
                    st.session_state.pop("settle_xlsx_ready", None)
                    st.rerun()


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
                st.warning(f"`{uf.name}` 파일을 읽지 못했습니다. (빈 파일이거나 지원되지 않는 형식)")
                continue

            guess = guess_tx_columns(df_raw)
            cols = list(df_raw.columns)
            with st.expander(f"{uf.name} ({len(df_raw)}행) — 컬럼 매핑 확인", expanded=(idx == 0)):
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
            tx_sig = (
                selected_store,
                selected_ym,
                tuple((uf.name, uf.size) for uf in uploaded_files),
                len(df_all_cls),
                int(df_all_cls["금액"].sum()) if "금액" in df_all_cls.columns else 0,
            )
            if st.session_state.get("tx_work_sig") != tx_sig:
                st.session_state["tx_work_sig"] = tx_sig
                st.session_state["tx_work_df"] = df_all_cls.copy()

            full_tx_df = st.session_state["tx_work_df"].copy()
            item_choices = ["미분류(기타지출)", "제외"] + df_items_master["항목명"].astype(str).tolist()

            total_cnt = len(full_tx_df)
            auto_cnt = int((full_tx_df["분류항목"] != "미분류(기타지출)").sum())
            unmatched_cnt = total_cnt - auto_cnt

            st.info(
                f"총 **{total_cnt}건** 중 **{auto_cnt}건** 분류 완료 · 미분류 **{unmatched_cnt}건** "
                "(미분류만 필터링해 수정해도 전체 자동분류 내역이 그대로 함께 반영됩니다.)"
            )

            only_unmatched = st.checkbox("미분류 항목만 먼저 보기", value=False, key="tx_only_unmatched")
            view_df = full_tx_df[full_tx_df["분류항목"] == "미분류(기타지출)"].copy() if only_unmatched else full_tx_df.copy()

            ed_tx = st.data_editor(
                view_df,
                width="stretch",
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
                key=f"tx_classified_editor_{'u' if only_unmatched else 'a'}",
            )

            # 필터 보기 상태에서도 편집 내용을 전체 세션 테이블에 안전 병합 (자동분류 누락 버그 차단)
            if ed_tx is not None and len(ed_tx) == len(view_df) and not view_df.empty:
                edit_cols = ["포함", "일자", "거래내용", "금액", "분류항목"]
                ed_aligned = ed_tx.copy()
                ed_aligned.index = view_df.index
                full_tx_df.loc[view_df.index, edit_cols] = ed_aligned[edit_cols]
                st.session_state["tx_work_df"] = full_tx_df

            target_tx = full_tx_df[(full_tx_df["포함"] == True) & (full_tx_df["분류항목"] != "제외")].copy()
            if not target_tx.empty:
                matched_tx = target_tx[target_tx["분류항목"] != "미분류(기타지출)"]
                misc_tx = target_tx[target_tx["분류항목"] == "미분류(기타지출)"]

                if not matched_tx.empty:
                    agg_preview = (
                        matched_tx.groupby("분류항목", as_index=False)
                        .agg(금액=("금액", "sum"), 횟수=("금액", "count"))
                        .sort_values("금액", ascending=False)
                    )
                    st.markdown(f"##### 전체 반영 집계 미리보기 (분류 {len(matched_tx)}건 · 기타지출 {len(misc_tx)}건)")
                    st.dataframe(
                        agg_preview,
                        width="stretch",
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
                if st.button(f"[{selected_ym}] 정산표(1번 탭)에 일괄 반영", type="primary", width="stretch"):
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
                    if not apply_mode.startswith("기존") and not new_misc.empty and "메모" in new_misc.columns:
                        # 덮어쓰기 모드일 때는 이전에 자동분류로 들어간 기타지출 행을 비우고 새로 반영하여 중복 누적 방지
                        new_misc = new_misc[~new_misc["메모"].astype(str).str.startswith("자동분류(")].copy()
                    if not misc_tx.empty:
                        add_misc = pd.DataFrame([
                            {
                                "일자": "" if pd.isna(r.get("일자")) else str(r.get("일자", "")).strip(),
                                "내용": ("" if pd.isna(r.get("거래내용")) else str(r.get("거래내용", "")).strip())[:40],
                                "금액": clean_int(r.get("금액", 0)),
                                "메모": f"자동분류({r.get('출처', '')})",
                            }
                            for _, r in misc_tx.iterrows()
                            if clean_int(r.get("금액", 0)) != 0
                        ])
                        new_misc = pd.concat([new_misc, add_misc], ignore_index=True)

                    st.session_state["settle_df_entries"] = new_entries
                    st.session_state["settle_df_misc"] = new_misc
                    st.session_state["settle_editor_ver"] = st.session_state.get("settle_editor_ver", 0) + 1
                    st.success(
                        f"반영 완료 (분류 항목 {len(matched_tx)}건 + 기타지출 {len(misc_tx)}건). "
                        "1번 탭에서 확인 후 [구글 시트 저장]을 눌러 확정하세요."
                    )
                    st.rerun()
    else:
        st.caption("자주 나오는 거래처가 미분류로 뜨면 '거래처 · 설정' 탭에 키워드를 추가해 두세요. 다음 달부터 자동 분류됩니다.")


# -------------------------------------------------------------------------
# TAB 3: 월별 손익 요약표 (그래프 제거 · 핵심 숫자 표 중심)
# -------------------------------------------------------------------------
with tab_dash:
    df_summary = build_monthly_summary_df(
        df_entries_all, df_misc_all, df_meat_all, sales_map, payroll_map, payroll_offset_next_month=pay_offset
    )

    # 손익분기점 (BEP) 1줄 요약
    try:
        _yr = 2000 + int(selected_ym.split(".")[0])
        _mo = int(selected_ym.split(".")[1])
        import calendar
        days_in_month = calendar.monthrange(_yr, _mo)[1]
    except Exception:
        days_in_month = 30

    bep_fc = fixed_sum + mgmt_sum + misc_sum + cur_labor
    bep_vc = var_sum
    if bep_vc <= 0 and cur_sales > 0:
        bep_vc = int(cur_sales * 0.35)
    bep_vc_ratio = (bep_vc / cur_sales) if (cur_sales > 0 and 0 < bep_vc < cur_sales) else 0.35
    bep_cm_ratio = max(0.1, 1.0 - bep_vc_ratio)
    bep_sales = int(round(bep_fc / bep_cm_ratio)) if bep_fc > 0 else 0
    daily_bep = int(round(bep_sales / days_in_month)) if bep_sales > 0 else 0
    daily_actual = int(round(cur_sales / days_in_month)) if cur_sales > 0 else 0
    bep_pct = round((cur_sales / bep_sales * 100), 1) if bep_sales > 0 else 0.0
    bep_margin = cur_sales - bep_sales

    if not labor_confirmed:
        bep_status_badge = '<span style="background:#FEF3C7; color:#92400E; padding:3px 10px; border-radius:999px; font-size:0.78rem; font-weight:700;">인건비 확정 대기</span>'
    elif bep_margin >= 0:
        bep_status_badge = f'<span style="background:#ECFDF5; color:#065F46; padding:3px 10px; border-radius:999px; font-size:0.78rem; font-weight:700;">BEP 달성 (+{bep_margin:,}원)</span>'
    else:
        bep_status_badge = f'<span style="background:#FFF1F2; color:#9F1239; padding:3px 10px; border-radius:999px; font-size:0.78rem; font-weight:700;">BEP 미달 (-{abs(bep_margin):,}원)</span>'

    st.markdown(
        f'<div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:10px; padding:10px 14px; margin:4px 0 12px 0; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">'
        f'<div>'
        f'<span style="font-size:0.9rem; font-weight:800; color:#0F172A;">{ym_to_kor(selected_ym)} 손익분기(BEP)</span>'
        f'<span style="font-size:0.8rem; color:#475569; margin-left:10px;">월 <b>{bep_sales:,}원</b> · 일 최소 <b>{daily_bep:,}원</b> (일평균 {daily_actual:,}원) · 달성률 <b>{bep_pct:.1f}%</b></span>'
        f'</div>'
        f'<div>{bep_status_badge}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if df_summary.empty:
        st.info("저장된 월말정산 데이터가 없습니다. '정산 입력' 탭에서 첫 정산을 저장해 주세요.")
    else:
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            st.markdown(f"#### 월별 손익 요약 ({len(df_summary)}개월)")
            show_extra_cols = st.checkbox("증감 · BEP 상세 컬럼 보기", value=False, key="settle_pl_extra_cols")

        base_cols = [
            "정산월", "매출", "고기값", "식자재", "총지출(인건비제외)", "인건비", "순이익",
            "고기+식자재율(%)", "인건비율(%)", "영업이익률(%)",
        ]
        detail_cols = [
            "정산월", "매출", "매출증감", "손익분기매출", "BEP달성률(%)",
            "고기값", "고기값증감", "식자재", "식자재증감", "고기량(kg)",
            "총지출(인건비제외)", "인건비", "순이익",
            "고기+식자재율(%)", "인건비율(%)", "영업이익률(%)",
        ]
        disp_cols = detail_cols if show_extra_cols else base_cols
        for c in disp_cols:
            if c not in df_summary.columns:
                df_summary[c] = 0
        st.dataframe(
            df_summary[disp_cols].sort_values("정산월", ascending=False),
            width="stretch",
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
                "고기+식자재율(%)": st.column_config.NumberColumn("원가율", format="%.1f%%"),
                "인건비율(%)": st.column_config.NumberColumn("인건비율", format="%.1f%%"),
                "영업이익률(%)": st.column_config.NumberColumn("이익률", format="%.1f%%"),
            },
        )

    # 연도별 누적 · 월평균 요약 (25년 vs 26년 한눈에 비교)
    df_yearly = build_yearly_summary_df(df_summary)
    if not df_yearly.empty:
        st.markdown("#### 연도별 누적 · 월평균 요약")
        st.dataframe(
            df_yearly,
            width="stretch",
            hide_index=True,
            column_config={
                "집계월수": st.column_config.NumberColumn("월수", format="%d개월"),
                "누적 매출": st.column_config.NumberColumn("누적 매출", format="%,d원"),
                "월평균 매출": st.column_config.NumberColumn("월평균 매출", format="%,d원"),
                "총지출(인건비제외)": st.column_config.NumberColumn("총지출", format="%,d원"),
                "총인건비": st.column_config.NumberColumn("총인건비", format="%,d원"),
                "누적 순이익": st.column_config.NumberColumn("누적 순이익", format="%,d원"),
                "월평균 순이익": st.column_config.NumberColumn("월평균 순이익", format="%,d원"),
                "평균 원가율(%)": st.column_config.NumberColumn("평균 원가율", format="%.1f%%"),
                "평균 인건비율(%)": st.column_config.NumberColumn("평균 인건비율", format="%.1f%%"),
                "평균 이익률(%)": st.column_config.NumberColumn("평균 이익률", format="%.1f%%"),
            },
        )

    # 선택월 전월 대비 지출 증감 Top 8
    mom_prev_ym, df_mom_diff = build_mom_expense_diff_df(df_entries_all, df_misc_all, selected_ym, top_n=8)
    if not df_mom_diff.empty:
        with st.expander(f"{selected_ym} 전월({mom_prev_ym}) 대비 지출 증감 Top {len(df_mom_diff)}", expanded=False):
            st.dataframe(
                df_mom_diff,
                width="stretch",
                hide_index=True,
                column_config={
                    "전월금액": st.column_config.NumberColumn(f"{mom_prev_ym} 금액", format="%,d원"),
                    "당월금액": st.column_config.NumberColumn(f"{selected_ym} 금액", format="%,d원"),
                    "증감액": st.column_config.NumberColumn("증감액", format="%+,d원"),
                    "증감률(%)": st.column_config.NumberColumn("증감률", format="%+.1f%%"),
                },
            )

    st.caption("※ 부위별 고기 매입단가 · 실측 로스율 · 경보 단가는 좌측 '고기 원가 · 로스분석' 메뉴에서 확인하세요.")


# -------------------------------------------------------------------------
# TAB 4: 거래처 규칙 관리 & 과거 엑셀 일괄 이관
# -------------------------------------------------------------------------
with tab_config:
    render_section_banner(
        "거래처 · 자동분류 키워드 · 원장 수신 설정",
        badge=f"총 {len(df_items_master)}개",
        accent="slate",
    )
    ed_master = st.data_editor(
        df_items_master,
        width="stretch",
        height=430,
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
    if st.button("거래처 마스터 · 키워드 규칙 저장", type="primary", width="stretch"):
        with st.spinner("항목 마스터를 저장하는 중..."):
            save_settlement_items_master(store_cfg["db_id"], ed_master)
        st.cache_data.clear()
        st.session_state["settle_loaded_sig"] = ""
        st.success("거래처 마스터 및 자동분류 키워드가 저장되었습니다.")
        st.rerun()

    with st.expander("기존 정산 엑셀 일괄 이관 (초기 세팅용)", expanded=False):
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
            if st.button("파싱된 과거 데이터를 구글 시트로 일괄 이관", type="primary", width="stretch"):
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
                st.success(f"{len(l_logs)}개월 과거 데이터 이관이 완료되었습니다.")
                st.rerun()


# -------------------------------------------------------------------------
# TAB 5: 식자재(해담썬) 원장 PDF 대조 · 단가 감시 · 봇 이력/마스터 관리
# -------------------------------------------------------------------------
with tab_ing:
    if tab_ing.open:
        render_ingredients_settlement_tab(store_cfg["db_id"], selected_store)
