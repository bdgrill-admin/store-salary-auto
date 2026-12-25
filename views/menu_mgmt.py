"""
================================================================================
[파일명] views/menu_mgmt.py
[역할] 대표자 전용 '고기 원가 · 로스분석' 실전형 3탭 화면
[주요 기능]
  1. 기간별 누적/단월 조회 (최근 3개월 누적 · 올해 누적 · 단월 · 2025 연간 기준):
     - 월말 재고이월 왜곡을 상쇄한 실수율 · 중량로스율 · 매출대비 로스비용(%/원) · 실질원가율 · 전년동월비
     - 실질 원가율 기반 4단계 경보 판정 (안정 ≤28% · 주의 28~33% · 위험 33~38% · 재검토 38%↑)
     - 단가 출처 표시 (원장 가중평균 vs 월말 수기) + 연도별 계절성 단가 비교표
  2. 단가 · 판매가 시뮬레이터:
     - 3개월 실측 로스율(없으면 2025년 분당그릴 실측 기준) 자동 반영
     - 현실 목표 원가율(26% / 30% / 33%) 권장 판매가 + 경보 단가 역산(33% 주의 / 38% 위험) + 상승 스트레스 체크
  3. 판매량 · 메뉴 관리 (통합):
     - OK포스 자동 수집 · 이메일 거래원장 가중평균 즉시 수집 · 엑셀 업로드 · 수동 편집 · 세트 중량 · 메뉴 마스터
================================================================================
"""

from __future__ import annotations

import datetime
import importlib
import json
import pandas as pd
import streamlit as st

import menu_utils as _menu_mod
import settlement_utils as _settle_mod
import bot_hub_utils as _hub_mod

# Streamlit Cloud 핫리로드 시 구버전 캐시 모듈 자동 복구
if not hasattr(_menu_mod, "build_period_meat_loss_analysis") or not hasattr(_menu_mod, "get_verified_2025_benchmark_analysis"):
    _menu_mod = importlib.reload(_menu_mod)
if not hasattr(_settle_mod, "build_meat_cost_trend_df") or "단가출처" not in getattr(_settle_mod, "MEAT_HEADERS", []):
    _settle_mod = importlib.reload(_settle_mod)
if not hasattr(_hub_mod, "enqueue_bot_command"):
    _hub_mod = importlib.reload(_hub_mod)

from store_registry import (
    MASTER_DB_ID,
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
    bump_db_cache_version,
)
from ui_styles import apply_base_theme, render_page_header, render_auth_gate
from settlement_utils import (
    MEAT_MENU_SPECS,
    clean_int,
    clean_float,
    _clean_str,
    normalize_ym,
    ym_to_kor,
    list_selectable_months,
    load_settlement_bundle,
)
from menu_utils import (
    DEFAULT_SET_RECIPES,
    BASELINE_MEASURED_LOSS_PCT,
    SEASONAL_PEAK_SURGE_PCT,
    load_menu_history,
    save_menu_history,
    add_price_change,
    parse_set_recipes,
    serialize_set_recipes,
    resolve_menu_cut_grams,
    load_menu_sales,
    upsert_month_menu_sales,
    parse_okpos_menu_sales_file,
    calc_alert_unit_prices,
    build_period_meat_loss_analysis,
    get_verified_2025_benchmark_analysis,
    build_yoy_seasonality_table,
    build_multi_month_loss_trend,
)
from bot_hub_utils import enqueue_bot_command

KST = datetime.timezone(datetime.timedelta(hours=9))

# =========================================================================
# 1. 기본 테마 · 스타일 · 대표자 인증
# =========================================================================
apply_base_theme(max_width=1280)
st.markdown(
    """
    <style>
    .block-container, div[data-testid="stMainBlockContainer"] {
        padding-top: 1.4rem !important;
        padding-bottom: 2.2rem !important;
    }
    .meat-kpi-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 10px;
        margin: 0.35rem 0 0.85rem 0;
    }
    @media (max-width: 900px) {
        .meat-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .meat-kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 11px;
        padding: 0.72rem 0.95rem;
    }
    .meat-kpi-lbl { font-size: 0.77rem; font-weight: 700; color: #64748B; }
    .meat-kpi-val { font-size: 1.26rem; font-weight: 800; color: #0F172A; margin-top: 2px; letter-spacing: -0.02em; }
    .meat-kpi-sub { font-size: 0.75rem; color: #64748B; margin-top: 2px; }
    .meat-sec-hdr {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 8px;
        flex-wrap: wrap;
        margin: 0.85rem 0 0.4rem 0.1rem;
    }
    .meat-sec-title { font-size: 0.94rem; font-weight: 800; color: #0F172A; }
    .meat-sec-sub { font-size: 0.78rem; color: #64748B; }
    .meat-meta-strip {
        font-size: 0.8rem;
        color: #475569;
        background: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-radius: 8px;
        padding: 0.42rem 0.75rem;
        margin: 0.15rem 0 0.65rem 0;
    }
    .meat-alert-bar {
        font-size: 0.82rem;
        color: #991B1B;
        background: #FEF2F2;
        border: 1px solid #FECACA;
        border-radius: 8px;
        padding: 0.52rem 0.8rem;
        margin: 0.25rem 0 0.65rem 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

STORES = load_all_stores()
store_names = list(STORES.keys())

st.session_state.setdefault("meat_store_sel", store_names[0])
if st.session_state["meat_store_sel"] not in STORES:
    st.session_state["meat_store_sel"] = store_names[0]
selected_store = st.session_state["meat_store_sel"]

store_cfg = STORES[selected_store]
db_id = store_cfg.get("db_id", "")
app_cfg = load_store_settings(db_id, selected_store)
admin_pw = str(app_cfg.get("admin_password", "0524")).strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()

is_authed = (
    st.session_state.get("authenticated", False)
    or st.session_state.get(f"settle_auth_{selected_store}", False)
)
if not is_authed:
    selected_store = render_page_header(
        "고기 원가 · 로스분석",
        store_names,
        store_key="meat_store_sel",
        refresh_key="meat_auth_refresh_btn",
        on_refresh=lambda: bump_db_cache_version(db_id, clear_settings=True),
        header_key="page_top_hdr_meat_auth",
    )
    store_cfg = STORES[selected_store]
    db_id = store_cfg.get("db_id", "")
    app_cfg = load_store_settings(db_id, selected_store)
    admin_pw = str(app_cfg.get("admin_password", "0524")).strip()
    store_title = str(app_cfg.get("store_title") or selected_store).strip()
    if not render_auth_gate(
        store_title=store_title,
        description="고기 원가율 · 실측 로스율 · 단가 경보 확인을 위해 관리자 비밀번호를 입력하세요.",
        admin_password=admin_pw,
        form_key=f"meat_auth_form_{selected_store}",
        extra_auth_keys=(f"settle_auth_{selected_store}",),
    ):
        st.stop()

# =========================================================================
# 2. 데이터 로드 · 상단 헤더 · 조회 기간 선택
# =========================================================================
df_menu = load_menu_history(db_id)
bundle = load_settlement_bundle(db_id)
df_meat = bundle.get("meat", pd.DataFrame())
df_sales = load_menu_sales(db_id)
set_recipes = parse_set_recipes(app_cfg)

existing_yms: list[str] = []
meat_kg_yms: set[str] = set()
sales_yms: set[str] = set()
if not df_meat.empty:
    _m_yms = df_meat["정산월"].apply(normalize_ym)
    existing_yms.extend(_m_yms.unique().tolist())
    if "총량(kg)" in df_meat.columns:
        meat_kg_yms = set(_m_yms[df_meat["총량(kg)"].apply(clean_float) > 0].unique().tolist())
if not df_sales.empty:
    _s_yms = df_sales["정산월"].apply(normalize_ym)
    existing_yms.extend(_s_yms.unique().tolist())
    sales_yms = set(_s_yms.unique().tolist())

today_kst = datetime.datetime.now(KST).date()
cur_ym = f"{today_kst.year % 100:02d}.{today_kst.month:02d}"
cur_yy = f"{today_kst.year % 100:02d}."
month_options = list_selectable_months(existing_yms, today=today_kst)

complete_yms = sorted(meat_kg_yms & sales_yms, reverse=True)
populated_yms = complete_yms or sorted(sales_yms, reverse=True) or sorted(meat_kg_yms, reverse=True)
default_ym_idx = 0
if populated_yms and populated_yms[0] in month_options:
    default_ym_idx = month_options.index(populated_yms[0])


def _fmt_ym_opt(x: str) -> str:
    base = f"{ym_to_kor(x)} ({x})"
    if x in meat_kg_yms and x in sales_yms:
        return f"{base} · 로스분석"
    if x in sales_yms:
        return f"{base} · 매입kg 미입력"
    if x == cur_ym:
        return f"{base} · 진행중"
    return base


# 상단 제목 + 매장 선택 + 새로고침
selected_store = render_page_header(
    "고기 원가 · 로스분석",
    store_names,
    store_key="meat_store_sel",
    refresh_key="meat_refresh_btn",
    on_refresh=lambda: (
        load_menu_history.clear(),
        load_settlement_bundle.clear(),
        load_menu_sales.clear(),
        bump_db_cache_version(db_id, clear_settings=True),
    ),
    header_key="page_top_hdr_meat",
)

# 직전 피드백 토스트
flash = st.session_state.pop("meat_flash", None)
if flash:
    st.toast(flash[1], icon=":material/check_circle:" if flash[0] == "success" else ":material/info:")

# 조회 기간 선택 바 (최근 3개월 누적 / 올해 누적 / 단월 / 2025 연간 기준)
PERIOD_OPTIONS = ["최근 3개월 누적", "올해 누적", "단월", "2025 연간 기준"]
default_period = "최근 3개월 누적" if len(complete_yms) >= 2 else ("단월" if complete_yms else "2025 연간 기준")
st.session_state.setdefault("meat_period_mode", default_period)

pc1, pc2 = st.columns([2.2, 1.35], vertical_alignment="center")
with pc1:
    period_mode = st.radio(
        "조회 기간",
        options=PERIOD_OPTIONS,
        horizontal=True,
        label_visibility="collapsed",
        key="meat_period_mode",
    )
with pc2:
    selected_ym = st.selectbox(
        "기준 정산월",
        options=month_options,
        index=default_ym_idx,
        format_func=_fmt_ym_opt,
        label_visibility="collapsed",
        key="meat_ym_sel",
    )

# 선택 모드에 따른 분석 대상 월 리스트 확정 및 실행
is_2025_benchmark_used = False
if period_mode == "최근 3개월 누적":
    # 선택월 이하 중 매입량·판매량 모두 존재하는 최근 3개월 (재고 이월 착시 제거)
    eligible_3m = [y for y in complete_yms if y <= selected_ym][:3]
    if not eligible_3m:
        eligible_3m = complete_yms[:3] or [selected_ym]
    target_yms = sorted(eligible_3m)
    p_lbl = (
        f"최근 {len(target_yms)}개월 누적 ({target_yms[0]} ~ {target_yms[-1]})"
        if len(target_yms) > 1
        else f"단월 ({target_yms[0]} · 완료월 1개월)"
    )
    analysis = build_period_meat_loss_analysis(
        yms=target_yms,
        df_meat=df_meat,
        df_menu_history=df_menu,
        df_menu_sales=df_sales,
        set_recipes=set_recipes,
        period_label=p_lbl,
    )
elif period_mode == "올해 누적":
    active_yy = f"{selected_ym[:2]}." if len(selected_ym) >= 2 else cur_yy
    yr_complete = sorted([y for y in complete_yms if y.startswith(active_yy)])
    if not yr_complete:
        yr_complete = [selected_ym]
        p_lbl = f"20{active_yy[:2]}년 누적 ({selected_ym} · 완료월 기준)"
    else:
        p_lbl = f"20{active_yy[:2]}년 누적 ({yr_complete[0]} ~ {yr_complete[-1]} · {len(yr_complete)}개월)"
    analysis = build_period_meat_loss_analysis(
        yms=yr_complete,
        df_meat=df_meat,
        df_menu_history=df_menu,
        df_menu_sales=df_sales,
        set_recipes=set_recipes,
        period_label=p_lbl,
    )
elif period_mode == "2025 연간 기준":
    y25_complete = sorted([y for y in complete_yms if y.startswith("25.")])
    if len(y25_complete) >= 10:
        analysis = build_period_meat_loss_analysis(
            yms=y25_complete,
            df_meat=df_meat,
            df_menu_history=df_menu,
            df_menu_sales=df_sales,
            set_recipes=set_recipes,
            period_label=f"2025년 연간 누적 ({y25_complete[0]} ~ {y25_complete[-1]})",
        )
    else:
        analysis = get_verified_2025_benchmark_analysis()
        is_2025_benchmark_used = True
else:
    analysis = build_period_meat_loss_analysis(
        yms=[selected_ym],
        df_meat=df_meat,
        df_menu_history=df_menu,
        df_menu_sales=df_sales,
        set_recipes=set_recipes,
        period_label=f"{ym_to_kor(selected_ym)} ({selected_ym})",
    )

df_cut = analysis["df"]
df_multi_trend = build_multi_month_loss_trend(df_meat, df_menu, df_sales, set_recipes=set_recipes)
active_df = df_menu[df_menu["현재적용"] == True].copy() if not df_menu.empty else pd.DataFrame()

# 시뮬레이터용 최신 매입 단가 & 최근 3개월 실측 로스율 맵
latest_meat_prices: dict[str, int] = {}
if not df_meat.empty:
    m_sorted = sorted(df_meat["정산월"].apply(normalize_ym).unique().tolist())
    for ym_iter in m_sorted:
        for _, r in df_meat[df_meat["정산월"].apply(normalize_ym) == ym_iter].iterrows():
            p_nm = str(r["부위명"]).strip()
            kg_p = clean_int(r["kg단가"])
            if p_nm and kg_p > 0:
                latest_meat_prices[p_nm] = kg_p

recent_3m_loss: dict[str, float] = {}
if complete_yms:
    _r3 = build_period_meat_loss_analysis(
        yms=sorted(complete_yms[:3]),
        df_meat=df_meat,
        df_menu_history=df_menu,
        df_menu_sales=df_sales,
        set_recipes=set_recipes,
    )
    if not _r3["df"].empty:
        for _, r in _r3["df"].iterrows():
            lp = r.get("실측로스율(%)")
            if pd.notna(lp) and 5.0 <= float(lp) <= 55.0:
                recent_3m_loss[str(r["부위명"])] = float(lp)

# 조회 메타 1줄 표시 (기간 + 단가 출처)
price_src_txt = analysis.get("price_source_label", "미입력")
src_note = (
    " · 월말 수기 단가는 월 가중평균과 ±3~8% 차이가 날 수 있습니다."
    if "수기" in price_src_txt
    else ""
)
st.markdown(
    f'<div class="meat-meta-strip">'
    f'<b>조회 기준:</b> {analysis["period_label"]} &nbsp;|&nbsp; '
    f'<b>단가 출처:</b> {price_src_txt}{src_note}'
    f'</div>',
    unsafe_allow_html=True,
)

# =========================================================================
# 3. 상단 4대 KPI 카드 (돈과 비율 중심)
# =========================================================================
loss_val = analysis["overall_loss_pct"]
yield_val = analysis.get("overall_yield_pct")
loss_won = analysis.get("overall_loss_won")
rev_loss_val = analysis.get("overall_rev_loss_pct")
pure_cost_val = analysis.get("overall_pure_cost_pct")
act_cost = analysis["overall_actual_cost_pct"]
th_cost = analysis["overall_theory_cost_pct"]
matched_cnt = int(analysis.get("matched_parts_cnt", 0))
unmatched_sold = analysis.get("unmatched_sold_parts") or []

if loss_val is None:
    loss_disp, loss_color, loss_sub = "-", "#64748B", "매입량(kg) · 판매량 모두 입력 시 계산"
elif loss_val < 0:
    loss_disp, loss_color = f"{loss_val:.1f}%", "#D97706"
    loss_sub = f"일치 {matched_cnt}개 부위 · 재고이월 확인"
else:
    loss_disp = f"{loss_val:.1f}%"
    loss_color = "#059669" if loss_val <= 28.0 else ("#D97706" if loss_val <= 36.0 else "#DC2626")
    if rev_loss_val is not None and loss_won is not None:
        loss_sub = f"매출대비 로스 {rev_loss_val:.1f}% ({loss_won:,}원)"
    else:
        loss_sub = f"실수율 {yield_val:.1f}% · 일치 {matched_cnt}개 부위"

if act_cost is not None:
    cost_disp = f"{act_cost:.1f}%"
    cost_color = "#059669" if act_cost <= 28.0 else ("#D97706" if act_cost < 33.0 else "#DC2626")
    if pure_cost_val is not None and rev_loss_val is not None:
        cost_sub = f"순수고기 {pure_cost_val:.1f}% + 로스 {rev_loss_val:.1f}%"
    elif th_cost is not None:
        cost_sub = f"이론 원가율 {th_cost:.1f}%"
    else:
        cost_sub = f"일치 {matched_cnt}개 부위 기준"
elif th_cost is not None:
    cost_disp, cost_color = f"{th_cost:.1f}%", "#2563EB"
    cost_sub = "이론 원가율 (매입kg·판매량 연동 시 실질)"
else:
    cost_disp, cost_color, cost_sub = "-", "#64748B", "고기 매입 데이터 없음"

sold_disp = f"{analysis['total_sold_servings']:,.0f}인분" if analysis["has_sales_data"] else "미등록"
sold_sub = (
    f"실판매 {analysis['total_sold_kg']:,.1f}kg · 매출 {analysis['total_meat_rev']:,}원"
    if analysis["has_sales_data"]
    else "판매량·메뉴 관리 탭에서 OK포스 수집"
)

st.markdown(
    f"""
    <div class="meat-kpi-grid">
        <div class="meat-kpi-card" style="border-top:3px solid #2563EB;">
            <div class="meat-kpi-lbl">고기 매입량</div>
            <div class="meat-kpi-val">{analysis['total_buy_kg']:,.1f} kg</div>
            <div class="meat-kpi-sub">매입액 {analysis['total_buy_won']:,}원</div>
        </div>
        <div class="meat-kpi-card" style="border-top:3px solid #0EA5E9;">
            <div class="meat-kpi-lbl">고기 판매량 (세트 분해 합산)</div>
            <div class="meat-kpi-val">{sold_disp}</div>
            <div class="meat-kpi-sub">{sold_sub}</div>
        </div>
        <div class="meat-kpi-card" style="border-top:3px solid {loss_color};">
            <div class="meat-kpi-lbl">중량 로스율 · 로스 비용</div>
            <div class="meat-kpi-val" style="color:{loss_color};">{loss_disp}</div>
            <div class="meat-kpi-sub">{loss_sub}</div>
        </div>
        <div class="meat-kpi-card" style="border-top:3px solid {cost_color};">
            <div class="meat-kpi-lbl">{'실질 고기 원가율' if act_cost is not None else '이론 고기 원가율'}</div>
            <div class="meat-kpi-val" style="color:{cost_color};">{cost_disp}</div>
            <div class="meat-kpi-sub">{cost_sub}</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# =========================================================================
# 4. 실전형 3개 메인 탭
# =========================================================================
tab_dash, tab_sim, tab_mgmt = st.tabs(
    [
        "원가 · 로스 · 단가 경보",
        "단가 · 판매가 시뮬레이터",
        "판매량 · 메뉴 관리",
    ]
)

# -------------------------------------------------------------------------
# [탭 1] 원가 · 로스 · 단가 경보 (대표님 메인 화면)
# -------------------------------------------------------------------------
with tab_dash:
    if not analysis["has_sales_data"]:
        st.info(
            f"{analysis['period_label']}의 메뉴별 판매량이 아직 등록되지 않았습니다. "
            "'판매량 · 메뉴 관리' 탭에서 OK포스 자동 수집 또는 엑셀 업로드 후 확인하세요."
        )
    elif not analysis["has_meat_data"]:
        st.info(
            f"{analysis['period_label']}의 고기 매입중량(kg)이 아직 입력되지 않았습니다. "
            "월말정산 'F. 고기 단가·총량'에 매입량을 입력하거나 이메일 거래원장을 수집해 주세요."
        )

    # 위험 / 재검토 부위 즉시 1줄 경보 바
    if not df_cut.empty:
        alert_rows = df_cut[df_cut["상태"].isin(["재검토", "위험"])]
        if not alert_rows.empty:
            alert_parts_txt = " &nbsp;|&nbsp; ".join(
                f"<b>{r['부위명']}</b> 실질원가 {r['실질원가율(%)']:.1f}% ({r['상태']} · 주의 {r['주의단가(33%)']:,}원 / 위험 {r['위험단가(38%)']:,}원)"
                for _, r in alert_rows.iterrows()
                if pd.notna(r.get("실질원가율(%)"))
            )
            if alert_parts_txt:
                st.markdown(
                    f'<div class="meat-alert-bar"><b>원가율 경보:</b> {alert_parts_txt}</div>',
                    unsafe_allow_html=True,
                )

    if is_2025_benchmark_used:
        st.caption(
            "하람F&B · 몬트락(현 수림파트너) 2025년 일별 원장 전체(7,740.8kg)와 OK포스 연간 판매내역(5대 주력 부위) 실측 기준입니다. "
            "삼겹살 세부 분리 시 박피(삼겹) 원가율 28.8% vs 미박(오겹) 원가율 26.9%이며, 특수모듬(450g)이 늑간살 구성이었다면 항정살 실질 원가율은 43.2%(매출대비 로스 15.9%)입니다."
        )
    elif unmatched_sold and matched_cnt > 0:
        st.caption(
            f"참고: 매입량(kg)이 미입력된 부위({', '.join(unmatched_sold)})는 합계 왜곡 방지를 위해 전체 로스율·원가율에서 제외하고 "
            f"일치 {matched_cnt}개 부위({analysis.get('matched_buy_kg', 0):.1f}kg 매입 vs {analysis.get('matched_sold_kg', 0):.1f}kg 판매) 기준으로 집계했습니다."
        )

    if df_cut.empty:
        st.caption("선택한 기간의 고기 매입 또는 판매 데이터가 없습니다.")
    else:
        st.markdown(
            f'<div class="meat-sec-hdr">'
            f'<span class="meat-sec-title">부위별 원가 · 로스 비용 · 경보 성적표</span>'
            f'<span class="meat-sec-sub">판정 기준(실질 원가율): 안정 ≤28% · 주의 28~33% · 위험 33~38% · 재검토 38%↑</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
        show_cols = [
            "부위명",
            "매입단가(원/kg)",
            "전년동월비(%)",
            "매입중량(kg)",
            "실판매중량(kg)",
            "실측로스율(%)",
            "매출대비로스(%)",
            "로스금액(원)",
            "실질원가율(%)",
            "상태",
        ]
        for _c in show_cols:
            if _c not in df_cut.columns:
                df_cut[_c] = None
        st.dataframe(
            df_cut[show_cols],
            hide_index=True,
            width="stretch",
            column_config={
                "매입단가(원/kg)": st.column_config.NumberColumn("매입단가", format="%,d원"),
                "전년동월비(%)": st.column_config.NumberColumn("전년동월비", format="%+.1f%%"),
                "매입중량(kg)": st.column_config.NumberColumn("매입량", format="%.1f kg"),
                "실판매중량(kg)": st.column_config.NumberColumn("실판매량", format="%.1f kg"),
                "실측로스율(%)": st.column_config.NumberColumn("중량 로스율", format="%.1f%%"),
                "매출대비로스(%)": st.column_config.NumberColumn("매출대비 로스", format="%.1f%%"),
                "로스금액(원)": st.column_config.NumberColumn("로스 금액", format="%,d원"),
                "실질원가율(%)": st.column_config.NumberColumn("실질 원가율", format="%.1f%%"),
                "상태": st.column_config.TextColumn("판정"),
            },
        )

        # 부위별 경보 단가 임계치 참고 (접이식)
        with st.expander("부위별 주의(33%) · 위험(38%) 매입단가 기준선 보기", expanded=False):
            th_cols = ["부위명", "판매가", "기준중량(g)", "실수율(%)", "매입단가(원/kg)", "주의단가(33%)", "위험단가(38%)", "상태"]
            st.dataframe(
                df_cut[[c for c in th_cols if c in df_cut.columns]],
                hide_index=True,
                width="stretch",
                column_config={
                    "판매가": st.column_config.NumberColumn("판매가", format="%,d원"),
                    "기준중량(g)": st.column_config.NumberColumn("정량", format="%d g"),
                    "실수율(%)": st.column_config.NumberColumn("실수율", format="%.1f%%"),
                    "매입단가(원/kg)": st.column_config.NumberColumn("현재 단가", format="%,d원"),
                    "주의단가(33%)": st.column_config.NumberColumn("주의 단가(33%)", format="%,d원"),
                    "위험단가(38%)": st.column_config.NumberColumn("위험 단가(38%)", format="%,d원"),
                },
            )

    # 하단 접이식 보조 표 3종 (평소 닫힘 → 화면 깔끔 유지)
    if not df_multi_trend.empty:
        valid_multi = df_multi_trend[
            df_multi_trend["중량로스율(%)"].notna() | (df_multi_trend["실판매량(kg)"] > 0)
        ].sort_values("정산월", ascending=False)
        if not valid_multi.empty:
            with st.expander(f"월별 로스 · 원가율 추이 요약 ({len(valid_multi)}개월)", expanded=False):
                st.dataframe(
                    valid_multi,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "매입량(kg)": st.column_config.NumberColumn("매입량", format="%.1f kg"),
                        "실판매량(kg)": st.column_config.NumberColumn("실판매량", format="%.1f kg"),
                        "실수율(%)": st.column_config.NumberColumn("실수율", format="%.1f%%"),
                        "중량로스율(%)": st.column_config.NumberColumn("중량 로스율", format="%.1f%%"),
                        "매출대비로스(%)": st.column_config.NumberColumn("매출대비 로스", format="%.1f%%"),
                        "로스금액(원)": st.column_config.NumberColumn("로스 금액", format="%,d원"),
                        "실질원가율(%)": st.column_config.NumberColumn("실질 원가율", format="%.1f%%"),
                    },
                )

    if not df_meat.empty:
        with st.expander("연도별 월간 단가 비교 · 계절성 확인 (1월~12월)", expanded=False):
            yoy_cut = st.selectbox(
                "비교할 부위",
                options=[sp["부위명"] for sp in MEAT_MENU_SPECS],
                index=0,
                key="meat_yoy_cut_sel",
            )
            df_yoy = build_yoy_seasonality_table(df_meat, cut_name=yoy_cut)
            if df_yoy.empty:
                st.caption(f"{yoy_cut}의 월별 매입단가 기록이 없습니다.")
            else:
                yoy_cfg = {}
                for c in df_yoy.columns:
                    if c.endswith("년"):
                        yoy_cfg[c] = st.column_config.NumberColumn(c, format="%,d원")
                    elif c.startswith("전년비"):
                        yoy_cfg[c] = st.column_config.NumberColumn(c, format="%+.1f%%")
                st.dataframe(df_yoy, hide_index=True, width="stretch", column_config=yoy_cfg)

    if not analysis["side_sales"].empty:
        with st.expander(f"식사 · 사이드 · 주류 판매 참고 ({len(analysis['side_sales'])}종)", expanded=False):
            st.dataframe(
                analysis["side_sales"].sort_values(by=["매출액", "판매수량"], ascending=False),
                hide_index=True,
                width="stretch",
                height=260,
                column_config={
                    "판매수량": st.column_config.NumberColumn("판매수량", format="%,d건"),
                    "매출액": st.column_config.NumberColumn("매출액", format="%,d원"),
                },
            )

# -------------------------------------------------------------------------
# [탭 2] 단가 · 판매가 시뮬레이터 (분당그릴 실측 수율 · 경보 단가 · 피크 스트레스)
# -------------------------------------------------------------------------
with tab_sim:
    sim_col1, sim_col2 = st.columns([1.15, 1.85], gap="large")
    meat_part_names = [sp["부위명"] for sp in MEAT_MENU_SPECS]

    with sim_col1:
        with st.container(border=True):
            st.markdown("**시뮬레이션 조건**")
            sel_part = st.selectbox("고기 부위", meat_part_names, index=0, key="sim_part_sel")
            spec_match = next((sp for sp in MEAT_MENU_SPECS if sp["부위명"] == sel_part), {"중량g": 180, "판매가": 18000})
            cur_active_meat = active_df[active_df["매칭부위"] == sel_part] if not active_df.empty else pd.DataFrame()
            if not cur_active_meat.empty:
                def_weight = clean_int(cur_active_meat.iloc[0]["중량g"]) or spec_match["중량g"]
                def_price = clean_int(cur_active_meat.iloc[0]["판매가"]) or spec_match["판매가"]
            else:
                def_weight = spec_match["중량g"]
                def_price = spec_match["판매가"]

            latest_kg_cost = latest_meat_prices.get(sel_part, 19000)
            if sel_part in recent_3m_loss:
                default_loss = recent_3m_loss[sel_part]
                loss_src_hint = f"최근 3개월 실측 로스율({default_loss:.1f}%) 자동 적용"
            else:
                default_loss = BASELINE_MEASURED_LOSS_PCT.get(sel_part, 30.0)
                loss_src_hint = f"2025년 분당그릴 실측 기준 로스율({default_loss:.1f}%) 자동 적용"

            safe_kg_cost = min(100000, max(0, int(clean_int(latest_kg_cost))))
            safe_weight = min(500, max(50, int(clean_int(def_weight) or 180)))
            safe_loss = min(60.0, max(0.0, round(float(default_loss), 1)))
            safe_price = min(100000, max(1000, int(clean_int(def_price) or 18000)))

            in_kg_cost = st.number_input(
                "매입 단가 (원 / kg)",
                min_value=0,
                max_value=100000,
                value=safe_kg_cost,
                step=500,
                help="최근 월말정산에 등록된 매입 단가가 기본 입력됩니다.",
            )
            in_weight = st.number_input("1인분 제공 중량 (g)", min_value=50, max_value=500, value=safe_weight, step=10)
            in_loss_pct = st.slider(
                "예상 손질 · 숙성 로스율 (%)",
                min_value=0.0,
                max_value=60.0,
                value=safe_loss,
                step=0.5,
                help=loss_src_hint,
            )
            in_price = st.number_input("현재 / 예정 판매가 (원)", min_value=1000, max_value=100000, value=safe_price, step=1000)
            st.caption(loss_src_hint)

    # 이론 vs 로스 반영 실질 원가 · 경보 단가 · 상승 스트레스 계산
    yield_ratio = max(0.10, 1.0 - (in_loss_pct / 100.0))
    theory_cost = int(round(in_kg_cost * in_weight / 1000.0)) if in_kg_cost > 0 else 0
    raw_needed_g = int(round(in_weight / yield_ratio))
    real_cost = int(round(in_kg_cost * (in_weight / 1000.0) / yield_ratio)) if in_kg_cost > 0 else 0

    theory_ratio = round((theory_cost / in_price) * 100.0, 1) if (theory_cost > 0 and in_price > 0) else 0.0
    real_ratio = round((real_cost / in_price) * 100.0, 1) if (real_cost > 0 and in_price > 0) else 0.0
    loss_cost_only = max(0, real_cost - theory_cost)
    rev_loss_ratio = round((loss_cost_only / in_price) * 100.0, 1) if in_price > 0 else 0.0
    real_margin = in_price - real_cost
    real_margin_ratio = round((real_margin / in_price) * 100.0, 1) if in_price > 0 else 0.0

    rec_26 = int(round((real_cost / 0.26) / 1000.0) * 1000) if real_cost > 0 else 0
    rec_30 = int(round((real_cost / 0.30) / 1000.0) * 1000) if real_cost > 0 else 0
    rec_33 = int(round((real_cost / 0.33) / 1000.0) * 1000) if real_cost > 0 else 0

    warn_33_up, danger_38_up = calc_alert_unit_prices(in_price, in_weight, in_loss_pct)
    surge_ref = SEASONAL_PEAK_SURGE_PCT.get(sel_part, 40.0)
    up_plus15 = int(round(in_kg_cost * 1.15))
    up_plus30 = int(round(in_kg_cost * 1.30))
    ratio_plus15 = round(((up_plus15 * (in_weight / 1000.0) / yield_ratio) / max(1, in_price)) * 100.0, 1)
    ratio_plus30 = round(((up_plus30 * (in_weight / 1000.0) / yield_ratio) / max(1, in_price)) * 100.0, 1)

    with sim_col2:
        ratio_col = "#059669" if real_ratio <= 28.0 else ("#D97706" if real_ratio < 33.0 else "#DC2626")
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                    <span style="font-size:1.03rem; font-weight:800; color:#0F172A;">{sel_part} (제공 {in_weight}g · 실수율 {100.0 - in_loss_pct:.1f}%)</span>
                    <span style="background:{ratio_col}; color:#FFFFFF; padding:3px 11px; border-radius:999px; font-size:0.8rem; font-weight:700;">실질 원가율 {real_ratio:.1f}%</span>
                </div>
                <div style="font-size:0.82rem; color:#475569; margin-bottom:10px;">
                    손님상에 <b>{in_weight}g</b>을 올리려면 로스({in_loss_pct:.1f}%) 감안 시 원육 <b>{raw_needed_g}g</b> 투입 · 1인분 로스 비용 <b>{loss_cost_only:,}원</b> (매출의 {rev_loss_ratio:.1f}%)
                </div>
                <div style="display:grid; grid-template-columns: repeat(3, 1fr); gap:8px;">
                    <div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:10px;">
                        <div style="font-size:0.74rem; color:#64748B;">순수 제공 원가</div>
                        <div style="font-size:1.1rem; font-weight:800; color:#475569; margin-top:2px;">{theory_cost:,}원</div>
                        <div style="font-size:0.73rem; color:#64748B;">매출의 {theory_ratio:.1f}%</div>
                    </div>
                    <div style="background:#FFFBEB; border:1px solid #FDE68A; border-radius:8px; padding:10px;">
                        <div style="font-size:0.74rem; color:#92400E;">실질 원가 (로스 포함)</div>
                        <div style="font-size:1.1rem; font-weight:800; color:#0F172A; margin-top:2px;">{real_cost:,}원</div>
                        <div style="font-size:0.73rem; color:#92400E;">로스 +{loss_cost_only:,}원</div>
                    </div>
                    <div style="background:#EFF6FF; border:1px solid #BFDBFE; border-radius:8px; padding:10px;">
                        <div style="font-size:0.74rem; color:#1E40AF;">1인분 실질 마진</div>
                        <div style="font-size:1.1rem; font-weight:800; color:#2563EB; margin-top:2px;">+{real_margin:,}원</div>
                        <div style="font-size:0.73rem; color:#1E40AF;">마진율 {real_margin_ratio:.1f}%</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("**목표 실질 원가율별 권장 판매가 (로스 반영)**")
        rc1, rc2, rc3 = st.columns(3)
        rc1.metric("목표 26% (고수익)", f"{rec_26:,}원", border=True)
        rc2.metric("목표 30% (표준 적정)", f"{rec_30:,}원", border=True)
        rc3.metric("목표 33% (주의 한계)", f"{rec_33:,}원", border=True)

        st.markdown("**현재 판매가 유지 시 경보 단가 · 상승 스트레스 체크**")
        ac1, ac2, ac3 = st.columns(3)
        ac1.metric("주의 단가 (원가율 33%)", f"{warn_33_up:,}원/kg", border=True)
        ac2.metric("위험 단가 (원가율 38%)", f"{danger_38_up:,}원/kg", border=True)
        ac3.metric("단가 +15% / +30% 시", f"{ratio_plus15:.1f}% / {ratio_plus30:.1f}%", border=True)
        st.caption(
            f"참고: 2025년 기준 {sel_part}은 2월 저점 → 8월 여름 피크 구간에 최대 +{surge_ref:.1f}% 상승했습니다."
        )

# -------------------------------------------------------------------------
# [탭 3] 판매량 · 메뉴 관리 (OK포스 자동수집 · 원장 가중평균 연동 · 메뉴 마스터 통합)
# -------------------------------------------------------------------------
with tab_mgmt:
    # 1) OK포스 자동 수집 + 이메일 거래원장 가중평균 즉시 수집
    with st.container(border=True):
        s_l, s_r = st.columns([2.0, 2.0], vertical_alignment="center")
        with s_l:
            st.markdown("**OK포스 판매량 · 거래원장 단가 자동 수집**")
            st.caption(
                "당월 판매량은 매일 23:45 자동 수집되며, 하람·수림파트너 월말 거래원장이 경리 메일로 도착하면 "
                "월 가중평균 단가(총매입액 ÷ 총kg)가 자동으로 반영됩니다."
            )
        with s_r:
            b1, b2, b3 = st.columns(3)
            with b1:
                if st.button(f"{selected_ym} 판매수집", type="primary", width="stretch", key="btn_req_okpos_menu_sales"):
                    _, dup = enqueue_bot_command(
                        db_id=MASTER_DB_ID,
                        target_bot_id="okpos_menu_sales_sync",
                        command_type="RUN_NOW",
                        params=f"--ym {selected_ym}",
                        requester="대표님(원가분석)",
                    )
                    st.session_state["meat_flash"] = (
                        "info" if dup else "success",
                        f"{selected_ym} 수집이 이미 대기 중입니다."
                        if dup
                        else f"{selected_ym} 상품별 판매량 수집을 요청했습니다. (약 15~25초 후 새로고침)",
                    )
                    st.rerun()
            with b2:
                if st.button("최근 6개월 일괄", width="stretch", key="btn_req_okpos_menu_sales_6m"):
                    _, dup = enqueue_bot_command(
                        db_id=MASTER_DB_ID,
                        target_bot_id="okpos_menu_sales_sync",
                        command_type="RUN_NOW",
                        params="--months 6",
                        requester="대표님(원가분석)",
                    )
                    st.session_state["meat_flash"] = (
                        "info" if dup else "success",
                        "일괄 수집이 이미 대기 중입니다."
                        if dup
                        else "최근 6개월 일괄 수집을 요청했습니다. (약 25~35초 후 새로고침)",
                    )
                    st.rerun()
            with b3:
                if st.button("원장 메일 확인", width="stretch", key="btn_req_ledger_mail_from_meat"):
                    _, dup = enqueue_bot_command(
                        db_id=MASTER_DB_ID,
                        target_bot_id="vendor_ledger_sync",
                        command_type="CHECK_LEDGER_EMAIL",
                        params=json.dumps(
                            {"store_name": selected_store, "db_id": db_id, "ym": selected_ym},
                            ensure_ascii=False,
                        ),
                        requester="대표님(원가분석)",
                    )
                    st.session_state["meat_flash"] = (
                        "info" if dup else "success",
                        "원장 메일 확인이 이미 대기 중입니다."
                        if dup
                        else "경리 이메일 원장 확인을 요청했습니다. (수집 시 가중평균 단가 자동 반영)",
                    )
                    st.rerun()

    # 2) 엑셀 업로드 · 수동 판매량 편집 · 세트 구성 중량
    with st.expander(f"{ym_to_kor(selected_ym)} 판매량 엑셀 업로드 · 직접 수정 · 세트 중량 설정", expanded=False):
        st.markdown("**OK포스 상품별 매출 엑셀 / CSV 업로드**")
        up_file = st.file_uploader(
            "OK포스 상품별 매출 파일 (.xlsx / .xls / .csv)",
            type=["xlsx", "xls", "csv"],
            label_visibility="collapsed",
            key=f"okpos_sales_uploader_{selected_ym}",
        )
        if up_file is not None:
            parsed_df, parse_msg = parse_okpos_menu_sales_file(
                up_file.getvalue(),
                up_file.name,
                df_menu_history=df_menu,
                ym=selected_ym,
                set_recipes=set_recipes,
            )
            if parsed_df.empty:
                st.error(parse_msg)
            else:
                st.success(parse_msg)
                st.dataframe(
                    parsed_df[["메뉴명", "판매수량", "매출액", "매칭구분"]],
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "판매수량": st.column_config.NumberColumn("판매수량", format="%,d"),
                        "매출액": st.column_config.NumberColumn("매출액", format="%,d원"),
                    },
                )
                if st.button(
                    f"{ym_to_kor(selected_ym)} 판매량 저장 ({len(parsed_df)}개 메뉴)",
                    type="primary",
                    width="stretch",
                    key="btn_save_uploaded_menu_sales",
                ):
                    cnt = upsert_month_menu_sales(db_id, selected_ym, parsed_df, default_source="OK포스엑셀")
                    st.session_state["meat_flash"] = ("success", f"{ym_to_kor(selected_ym)} 판매량 {cnt}개 메뉴를 저장했습니다.")
                    st.rerun()

        st.divider()
        st.markdown(f"**{ym_to_kor(selected_ym)} 메뉴별 판매량 직접 입력 · 수정**")
        cur_month_sales = (
            df_sales[df_sales["정산월"] == normalize_ym(selected_ym)][["메뉴명", "판매수량", "매출액", "출처", "메모"]].copy()
            if not df_sales.empty
            else pd.DataFrame(columns=["메뉴명", "판매수량", "매출액", "출처", "메모"])
        )
        if cur_month_sales.empty:
            meat_and_set = active_df[active_df["카테고리"].isin(["구이", "세트"])] if not active_df.empty else pd.DataFrame()
            seed_names = meat_and_set["메뉴명"].tolist() if not meat_and_set.empty else [
                "특숙성삼겹살", "특숙성목살", "통갈매기살", "가브리살", "갈비사잇살",
                "꼬들살", "항정살", "수제양념갈비", "특숙성삼겹세트", "특수모듬세트",
            ]
            cur_month_sales = pd.DataFrame(
                [{"메뉴명": nm, "판매수량": 0, "매출액": 0, "출처": "수동입력", "메모": ""} for nm in seed_names]
            )

        if not cur_month_sales.empty:
            def _fmt_match(mn: str) -> str:
                kind, cuts = resolve_menu_cut_grams(mn, df_menu, selected_ym, set_recipes=set_recipes)
                if not cuts:
                    return "비고기/사이드"
                return f"{kind} (" + " + ".join(f"{c} {g}g" for c, g in cuts.items()) + ")"

            cur_month_sales.insert(1, "부위매칭", cur_month_sales["메뉴명"].map(_fmt_match))

        with st.form(f"manual_menu_sales_form_{selected_ym}"):
            ed_sales = st.data_editor(
                cur_month_sales,
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                disabled=["부위매칭"] if "부위매칭" in cur_month_sales.columns else None,
                column_config={
                    "메뉴명": st.column_config.TextColumn("메뉴명", required=True, width="medium"),
                    "부위매칭": st.column_config.TextColumn("자동 부위 매칭", width="medium"),
                    "판매수량": st.column_config.NumberColumn("판매수량", min_value=0, step=1, format="%d"),
                    "매출액": st.column_config.NumberColumn("매출액(원)", min_value=0, step=1000, format="%,d원"),
                    "출처": st.column_config.TextColumn("출처", width="small"),
                    "메모": st.column_config.TextColumn("메모", width="medium"),
                },
                key=f"ed_sales_{selected_ym}",
            )
            if st.form_submit_button(f"{ym_to_kor(selected_ym)} 판매량 저장", type="primary", width="stretch"):
                cnt = upsert_month_menu_sales(db_id, selected_ym, ed_sales, default_source="수동입력")
                st.session_state["meat_flash"] = ("success", f"{ym_to_kor(selected_ym)} 판매량 {cnt}건을 저장했습니다.")
                st.rerun()

        st.divider()
        st.markdown("**세트 메뉴 부위별 구성 중량(g) 설정**")
        recipe_rows = []
        for s_nm, cut_dict in set_recipes.items():
            for c_nm, g_val in cut_dict.items():
                recipe_rows.append({"세트명": s_nm, "부위명": c_nm, "구성중량(g)": int(g_val)})
        with st.form("set_recipe_editor_form"):
            ed_recipes = st.data_editor(
                pd.DataFrame(recipe_rows),
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                column_config={
                    "세트명": st.column_config.TextColumn("세트 메뉴명", required=True),
                    "부위명": st.column_config.SelectboxColumn(
                        "구성 부위",
                        options=[sp["부위명"] for sp in MEAT_MENU_SPECS],
                        required=True,
                    ),
                    "구성중량(g)": st.column_config.NumberColumn("구성 중량(g)", min_value=10, max_value=2000, step=10, format="%d g"),
                },
            )
            if st.form_submit_button("세트 구성 중량 저장", type="primary", width="stretch"):
                new_recipes: dict[str, dict[str, int]] = {}
                for _, rr in ed_recipes.iterrows():
                    sn = _clean_str(rr.get("세트명", ""))
                    cn = _clean_str(rr.get("부위명", ""))
                    gv = clean_int(rr.get("구성중량(g)", 0))
                    if sn and cn and gv > 0:
                        new_recipes.setdefault(sn, {})[cn] = gv
                if new_recipes:
                    update_store_setting_keys(
                        db_id,
                        {"meat_set_recipes_json": serialize_set_recipes(new_recipes)},
                        store_name=selected_store,
                    )
                    bump_db_cache_version(db_id, clear_settings=True)
                    st.session_state["meat_flash"] = ("success", "세트 메뉴 구성 중량을 저장했습니다.")
                    st.rerun()

    # 3) 판매가 변경 등록 · 메뉴 마스터 편집
    with st.expander(f"판매가 변경 등록 · 전체 메뉴 마스터 ({len(df_menu)}건)", expanded=False):
        st.markdown("**신규 판매가 등록 (이전 가격 전월 자동 마감)**")
        with st.form("form_price_change"):
            f1, f2, f3 = st.columns(3)
            menu_choices = {
                f"[{r['메뉴ID']}] {r['메뉴명']} (현재 {clean_int(r['판매가']):,}원)": r["메뉴ID"]
                for _, r in active_df.iterrows()
                if _clean_str(r.get("메뉴ID", ""))
            }
            choice_labels = list(menu_choices.keys()) or ["등록된 현재적용 메뉴 없음"]
            sel_menu_label = f1.selectbox("변경할 메뉴", choice_labels, disabled=not bool(menu_choices))
            new_p_val = f2.number_input("신규 판매가 (원)", min_value=1000, max_value=200000, step=1000, value=19000)
            start_ym_val = f3.text_input("적용 시작월 (YY.MM)", value=cur_ym)
            f_memo = st.text_input("변경 사유 (선택)", placeholder="예: 원육 단가 상승으로 1,000원 인상")

            if st.form_submit_button("신규 판매가 확정 등록", type="primary", width="stretch", disabled=not bool(menu_choices)):
                if not menu_choices or sel_menu_label not in menu_choices:
                    st.error("변경할 현재적용 메뉴가 없습니다. 아래 메뉴 마스터를 먼저 확인해 주세요.")
                else:
                    ok, msg = add_price_change(
                        db_id=db_id,
                        menu_id=menu_choices[sel_menu_label],
                        new_price=int(new_p_val),
                        start_ym=start_ym_val.strip(),
                        memo=f_memo.strip(),
                    )
                    if ok:
                        st.session_state["meat_flash"] = ("success", msg)
                        st.rerun()
                    else:
                        st.error(msg)

        st.divider()
        st.markdown("**전체 메뉴 마스터 편집**")
        with st.form("master_menu_edit_form"):
            edited_df = st.data_editor(
                df_menu,
                width="stretch",
                hide_index=True,
                num_rows="dynamic",
                key="master_menu_editor",
                column_config={
                    "메뉴ID": st.column_config.TextColumn("메뉴ID", required=True),
                    "카테고리": st.column_config.SelectboxColumn("카테고리", options=["구이", "세트", "더하기", "주류", "음료"], required=True),
                    "메뉴명": st.column_config.TextColumn("메뉴명", required=True),
                    "매칭부위": st.column_config.SelectboxColumn(
                        "매칭부위",
                        options=["-", "삼겹살", "목살", "갈매기살", "항정살", "가브리살", "꼬들살", "늑간살", "돼지갈비"],
                    ),
                    "중량g": st.column_config.NumberColumn("중량(g)", format="%d g"),
                    "판매가": st.column_config.NumberColumn("판매가", format="%,d원", required=True),
                    "적용시작월": st.column_config.TextColumn("시작월"),
                    "적용종료월": st.column_config.TextColumn("종료월"),
                    "현재적용": st.column_config.CheckboxColumn("현재적용"),
                    "메모": st.column_config.TextColumn("메모"),
                },
            )
            if st.form_submit_button("메뉴 마스터 저장", type="primary", width="stretch"):
                if save_menu_history(db_id, edited_df):
                    st.session_state["meat_flash"] = ("success", "메뉴 마스터를 구글 시트에 저장했습니다.")
                    st.rerun()
