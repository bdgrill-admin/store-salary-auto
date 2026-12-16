"""
================================================================================
[파일명] views/menu_mgmt.py
[역할] 대표자 전용 '고기 원가 · 실측 로스율 · 부위별 판매량 분석 & 판매가 관리' 페이지
[주요 기능]
  1. 부위별 매입(월말정산_고기원가) ↔ 판매량(월별_메뉴판매량) 교차 대조:
     - 부위별 판매량(인분 · 비중%), 실판매 중량(kg), 실측 로스율(%), 이론/실질 원가율(%)
  2. 월별 메뉴 판매량 등록 3가지 경로:
     - 미니 PC OK포스 봇 원클릭 자동 수집 (관제 허브 명령큐 연동)
     - OK포스 상품별 매출 엑셀/CSV 업로드 자동 파싱 (세트 메뉴 부위 분해 포함)
     - 표 직접 입력/수정 + 세트 구성 중량(g) 관리
  3. 손질·숙성 로스율(%)을 반영한 실질 1인분 원가 & 권장 판매가 시뮬레이터
  4. 판매가 시계열 변경 등록 · 이력 조회 · 메뉴 마스터 편집
================================================================================
"""

from __future__ import annotations

import datetime
import importlib
import pandas as pd
import streamlit as st

import menu_utils as _menu_mod
import settlement_utils as _settle_mod
import bot_hub_utils as _hub_mod

# Streamlit Cloud 핫리로드 시 구버전 캐시 모듈 자동 복구
if not hasattr(_menu_mod, "build_meat_loss_and_cost_analysis") or "matched_parts_cnt" not in getattr(_menu_mod.build_meat_loss_and_cost_analysis, "__code__", type("", (), {"co_consts": ()})()).co_consts:
    _menu_mod = importlib.reload(_menu_mod)
if not hasattr(_settle_mod, "build_meat_cost_trend_df"):
    _settle_mod = importlib.reload(_settle_mod)
if not hasattr(_hub_mod, "enqueue_bot_command"):
    _hub_mod = importlib.reload(_hub_mod)

from store_registry import (
    MASTER_DB_ID,
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
)
from ui_styles import apply_base_theme
from settlement_utils import (
    MEAT_MENU_SPECS,
    clean_int,
    clean_float,
    normalize_ym,
    ym_to_kor,
    list_selectable_months,
    load_settlement_bundle,
    build_meat_cost_trend_df,
)
from menu_utils import (
    DEFAULT_SET_RECIPES,
    load_menu_history,
    save_menu_history,
    add_price_change,
    parse_set_recipes,
    serialize_set_recipes,
    resolve_menu_cut_grams,
    load_menu_sales,
    upsert_month_menu_sales,
    parse_okpos_menu_sales_file,
    build_meat_loss_and_cost_analysis,
    build_multi_month_loss_trend,
)
from bot_hub_utils import enqueue_bot_command

KST = datetime.timezone(datetime.timedelta(hours=9))

# =========================================================================
# 1. 기본 테마 · 스타일 · 상단 헤더
# =========================================================================
apply_base_theme(max_width=1280)
st.markdown(
    """
    <style>
    .block-container, div[data-testid="stMainBlockContainer"] {
        padding-top: 1.5rem !important;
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
    .meat-kpi-val { font-size: 1.28rem; font-weight: 800; color: #0F172A; margin-top: 2px; letter-spacing: -0.02em; }
    .meat-kpi-sub { font-size: 0.75rem; color: #64748B; margin-top: 2px; }
    .meat-sec-hdr {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        margin: 0.9rem 0 0.4rem 0.1rem;
    }
    .meat-sec-title { font-size: 0.94rem; font-weight: 800; color: #0F172A; }
    .meat-sec-sub { font-size: 0.78rem; color: #64748B; }
    </style>
    """,
    unsafe_allow_html=True,
)

STORES = load_all_stores()
store_names = list(STORES.keys())

# 인증 전 매장 선택
st.session_state.setdefault("meat_store_sel", store_names[0])
if st.session_state["meat_store_sel"] not in STORES:
    st.session_state["meat_store_sel"] = store_names[0]
selected_store = st.session_state["meat_store_sel"]

store_cfg = STORES[selected_store]
db_id = store_cfg.get("db_id", "")
app_cfg = load_store_settings(db_id, selected_store)
admin_pw = str(app_cfg.get("admin_password", "0524")).strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()

# 대표자 인증 (환경설정 · 자동화봇관제 · 월말정산과 인증 세션 공유)
is_authed = (
    st.session_state.get("authenticated", False)
    or st.session_state.get(f"settle_auth_{selected_store}", False)
)
if not is_authed:
    st.markdown('<div class="app-title">▪&nbsp;&nbsp;고기 원가 · 로스분석</div>', unsafe_allow_html=True)
    st.write("")
    _, c_mid, _ = st.columns([1.1, 1.4, 1.1])
    with c_mid:
        with st.container(border=True):
            st.markdown(f"#### [{store_title}] 대표자 / 관리자 전용")
            st.caption("고기 원가율 · 실측 로스율 · 판매량 분석을 위해 관리자 비밀번호를 입력하세요.")
            with st.form("meat_auth_form", border=False):
                pw_in = st.text_input(
                    "관리자 비밀번호",
                    type="password",
                    placeholder="관리자 비밀번호 입력",
                    label_visibility="collapsed",
                )
                if st.form_submit_button("잠금 해제", type="primary", width="stretch"):
                    if pw_in.strip() == admin_pw:
                        st.session_state["authenticated"] = True
                        st.rerun()
                    else:
                        st.error("비밀번호가 일치하지 않습니다.")
    st.stop()

# =========================================================================
# 2. 데이터 로드 및 정산월 선택 헤더
# =========================================================================
df_menu = load_menu_history(db_id)
bundle = load_settlement_bundle(db_id)
df_meat = bundle.get("meat", pd.DataFrame())
df_sales = load_menu_sales(db_id)
set_recipes = parse_set_recipes(app_cfg)
df_meat_trend = build_meat_cost_trend_df(df_meat, df_menu_history=df_menu)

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
month_options = list_selectable_months(existing_yms, today=today_kst)

# 기본 선택월: 매입량(kg) + 판매량 모두 존재하는 최신월 우선 -> 판매량 최신월 -> 매입 최신월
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


hc1, hc2, hc3, hc4 = st.columns([2.0, 1.25, 0.85, 0.6], vertical_alignment="center")
with hc1:
    st.markdown('<div class="app-title">▪&nbsp;&nbsp;고기 원가 · 로스분석</div>', unsafe_allow_html=True)
with hc2:
    selected_ym = st.selectbox(
        "분석 정산월",
        options=month_options,
        index=default_ym_idx,
        format_func=_fmt_ym_opt,
        label_visibility="collapsed",
        key="meat_ym_sel",
    )
with hc3:
    selected_store = st.selectbox(
        "매장",
        options=store_names,
        label_visibility="collapsed",
        key="meat_store_sel",
    )
with hc4:
    if st.button("새로고침", width="stretch", key="meat_refresh_btn"):
        load_menu_history.clear()
        load_settlement_bundle.clear()
        load_menu_sales.clear()
        load_store_settings.clear()
        st.rerun()

# 직전 피드백 토스트
flash = st.session_state.pop("meat_flash", None)
if flash:
    st.toast(flash[1], icon=":material/check_circle:" if flash[0] == "success" else ":material/info:")

# 선택월 통합 분석 실행
analysis = build_meat_loss_and_cost_analysis(
    ym=selected_ym,
    df_meat=df_meat,
    df_menu_history=df_menu,
    df_menu_sales=df_sales,
    set_recipes=set_recipes,
)
df_cut = analysis["df"]
df_multi_trend = build_multi_month_loss_trend(df_meat, df_menu, df_sales, set_recipes=set_recipes)

active_df = df_menu[df_menu["현재적용"] == True].copy() if not df_menu.empty else pd.DataFrame()

# 최신 부위별 매입 단가 & 실측 로스율 맵 (시뮬레이터 기본값용)
latest_meat_prices: dict[str, int] = {}
if not df_meat.empty:
    m_sorted = sorted(df_meat["정산월"].apply(normalize_ym).unique().tolist())
    for ym_iter in m_sorted:
        for _, r in df_meat[df_meat["정산월"].apply(normalize_ym) == ym_iter].iterrows():
            p_nm = str(r["부위명"]).strip()
            kg_p = clean_int(r["kg단가"])
            if p_nm and kg_p > 0:
                latest_meat_prices[p_nm] = kg_p

part_measured_loss: dict[str, float] = {}
if not df_cut.empty:
    for _, r in df_cut.iterrows():
        lp = r.get("실측로스율(%)")
        if pd.notna(lp) and 0.0 <= float(lp) <= 50.0:
            part_measured_loss[str(r["부위명"])] = float(lp)

# =========================================================================
# 3. 상단 4대 KPI 스트립 (매입·판매 일치 부위 기준 — 미입력 부위 왜곡 차단)
# =========================================================================
loss_val = analysis["overall_loss_pct"]
yield_val = analysis.get("overall_yield_pct")
matched_cnt = int(analysis.get("matched_parts_cnt", 0))
unmatched_sold = analysis.get("unmatched_sold_parts") or []

if loss_val is None:
    loss_disp, loss_color, loss_sub = "-", "#64748B", "매입량(kg) · 판매량 모두 입력 시 계산"
elif loss_val < 0:
    loss_disp, loss_color, loss_sub = f"{loss_val:.1f}%", "#D97706", f"일치 {matched_cnt}개 부위 · 재고이월 확인"
elif loss_val > 36.0:
    loss_disp, loss_color, loss_sub = f"{loss_val:.1f}%", "#DC2626", f"수율 {yield_val:.1f}% · 과다 로스 점검"
elif loss_val > 28.0:
    loss_disp, loss_color, loss_sub = f"{loss_val:.1f}%", "#D97706", f"수율 {yield_val:.1f}% · 일치 {matched_cnt}개 부위"
else:
    loss_disp, loss_color, loss_sub = f"{loss_val:.1f}%", "#059669", f"수율 {yield_val:.1f}% · 양호 (일치 {matched_cnt}개 부위)"

act_cost = analysis["overall_actual_cost_pct"]
th_cost = analysis["overall_theory_cost_pct"]
if act_cost is not None:
    cost_disp = f"{act_cost:.1f}%"
    cost_color = "#059669" if act_cost <= 28.0 else ("#D97706" if act_cost <= 34.0 else "#DC2626")
    gap_txt = f" · 로스 +{act_cost - th_cost:.1f}%p" if (th_cost is not None and act_cost > th_cost) else ""
    cost_sub = f"이론 {th_cost:.1f}%{gap_txt}" if th_cost is not None else f"일치 {matched_cnt}개 부위 기준"
elif th_cost is not None:
    cost_disp = f"{th_cost:.1f}%"
    cost_color = "#2563EB"
    cost_sub = "이론 원가율 (매입kg·판매량 연동 시 실질)"
else:
    cost_disp, cost_color, cost_sub = "-", "#64748B", "고기 매입 데이터 없음"

sold_disp = f"{analysis['total_sold_servings']:,.0f}인분" if analysis["has_sales_data"] else "미등록"
sold_sub = (
    f"실판매 {analysis['total_sold_kg']:,.1f}kg · 매출 {analysis['total_meat_rev']:,}원"
    if analysis["has_sales_data"]
    else "판매량 등록 탭에서 OK포스 수집"
)

st.markdown(
    f"""
    <div class="meat-kpi-grid">
        <div class="meat-kpi-card" style="border-top:3px solid #2563EB;">
            <div class="meat-kpi-lbl">{ym_to_kor(selected_ym)} 고기 매입량</div>
            <div class="meat-kpi-val">{analysis['total_buy_kg']:,.1f} kg</div>
            <div class="meat-kpi-sub">매입액 {analysis['total_buy_won']:,}원</div>
        </div>
        <div class="meat-kpi-card" style="border-top:3px solid #0EA5E9;">
            <div class="meat-kpi-lbl">고기 판매량 (세트 분해 합산)</div>
            <div class="meat-kpi-val">{sold_disp}</div>
            <div class="meat-kpi-sub">{sold_sub}</div>
        </div>
        <div class="meat-kpi-card" style="border-top:3px solid {loss_color};">
            <div class="meat-kpi-lbl">실측 로스율 (일치 부위)</div>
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
# 4. 4개 메인 탭
# =========================================================================
tab_dash, tab_sales, tab_sim, tab_master = st.tabs(
    [
        "원가 · 로스 · 판매량",
        "판매량 등록 (OK포스)",
        "로스 반영 시뮬레이터",
        "판매가 이력 · 마스터",
    ]
)

# -------------------------------------------------------------------------
# [탭 1] 원가 · 로스 · 판매량 종합표 (그래프 제거 · 표 중심 슬림 구성)
# -------------------------------------------------------------------------
with tab_dash:
    if not analysis["has_sales_data"]:
        st.info(
            f"{ym_to_kor(selected_ym)}의 메뉴별 판매량이 아직 등록되지 않았습니다. "
            "'판매량 등록 (OK포스)' 탭에서 자동 수집 또는 엑셀 업로드 후 확인하세요."
        )
    elif not analysis["has_meat_data"]:
        st.info(
            f"{ym_to_kor(selected_ym)}의 고기 매입중량(kg)이 아직 입력되지 않았습니다. "
            "월말정산 'F. 고기 단가·총량'에 매입량(kg)을 입력하거나 상단에서 '로스분석' 표시된 월을 선택해 보세요."
        )

    if unmatched_sold and matched_cnt > 0:
        st.caption(
            f"참고: 매입량(kg)이 미입력된 부위({', '.join(unmatched_sold)})는 전체 로스율·실질원가율 합계 왜곡을 막기 위해 제외하고 "
            f"일치 {matched_cnt}개 부위({analysis.get('matched_buy_kg', 0):.1f}kg 매입 vs {analysis.get('matched_sold_kg', 0):.1f}kg 판매) 기준으로 계산했습니다."
        )

    if df_cut.empty:
        st.caption("선택한 월의 고기 매입 또는 판매 데이터가 없습니다. 상단에서 다른 정산월을 선택해 보세요.")
    else:
        st.markdown(
            f'<div class="meat-sec-hdr">'
            f'<span class="meat-sec-title">{ym_to_kor(selected_ym)} 부위별 원가 · 실측 로스 · 판매량</span>'
            f'<span class="meat-sec-sub">양호 ≤28% · 주의 28~36% · 과다 36%↑</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
        show_cols = [
            "부위명", "매입단가(원/kg)", "매입중량(kg)", "판매량(인분)", "판매비중(%)",
            "실판매중량(kg)", "실수율(%)", "실측로스율(%)", "이론원가율(%)", "실질원가율(%)", "상태",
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
                "매입중량(kg)": st.column_config.NumberColumn("매입량", format="%.1f kg"),
                "판매량(인분)": st.column_config.NumberColumn("판매량", format="%.1f인분"),
                "판매비중(%)": st.column_config.NumberColumn("비중", format="%.1f%%"),
                "실판매중량(kg)": st.column_config.NumberColumn("실판매량", format="%.1f kg"),
                "실수율(%)": st.column_config.NumberColumn("실수율", format="%.1f%%"),
                "실측로스율(%)": st.column_config.NumberColumn("실측 로스율", format="%.1f%%"),
                "이론원가율(%)": st.column_config.NumberColumn("이론 원가율", format="%.1f%%"),
                "실질원가율(%)": st.column_config.NumberColumn("실질 원가율", format="%.1f%%"),
            },
        )

    # 월별 원가율 · 로스율 요약표 (그래프 제거 · 표 중심)
    if not df_multi_trend.empty:
        valid_multi = df_multi_trend[
            df_multi_trend["실측로스율(%)"].notna() | (df_multi_trend["총판매인분"] > 0)
        ].sort_values("정산월", ascending=False)
        if not valid_multi.empty:
            st.markdown(
                '<div class="meat-sec-hdr">'
                '<span class="meat-sec-title">월별 고기 로스 · 원가율 요약</span>'
                '<span class="meat-sec-sub">일치 부위 기준 월간 추이</span>'
                '</div>',
                unsafe_allow_html=True,
            )
            st.dataframe(
                valid_multi,
                hide_index=True,
                width="stretch",
                column_config={
                    "매입량(kg)": st.column_config.NumberColumn("매입량", format="%.1f kg"),
                    "실판매량(kg)": st.column_config.NumberColumn("실판매량", format="%.1f kg"),
                    "총판매인분": st.column_config.NumberColumn("판매량", format="%.0f인분"),
                    "실수율(%)": st.column_config.NumberColumn("실수율", format="%.1f%%"),
                    "실측로스율(%)": st.column_config.NumberColumn("실측 로스율", format="%.1f%%"),
                    "이론원가율(%)": st.column_config.NumberColumn("이론 원가율", format="%.1f%%"),
                    "실질원가율(%)": st.column_config.NumberColumn("실질 원가율", format="%.1f%%"),
                },
            )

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

    if not df_meat_trend.empty:
        with st.expander("월별 부위 매입단가 · 이론 원가율 상세 표", expanded=False):
            mt_col_cfg = {}
            for c in df_meat_trend.columns:
                if c.endswith("_단가") or c.endswith("_원가") or c.endswith("_판매가"):
                    mt_col_cfg[c] = st.column_config.NumberColumn(c, format="%,d원")
                elif c.endswith("_원가율(%)"):
                    mt_col_cfg[c] = st.column_config.NumberColumn(c.replace("(%)", ""), format="%.1f%%")
            st.dataframe(
                df_meat_trend.sort_values("정산월", ascending=False),
                width="stretch",
                hide_index=True,
                column_config=mt_col_cfg,
            )

# -------------------------------------------------------------------------
# [탭 2] 월별 메뉴 판매량 등록 (미니 PC OK포스 자동수집 · 엑셀 업로드 · 직접 입력)
# -------------------------------------------------------------------------
with tab_sales:
    # 1) 미니 PC OK포스 자동 수집 원클릭 트리거 (단월 + 최근 6개월 일괄)
    with st.container(border=True):
        s_l, s_r = st.columns([2.2, 1.8], vertical_alignment="center")
        with s_l:
            st.markdown(f"**OK포스 상품별 판매량 자동 수집 (매일 23:45 당월 자동 반영)**")
            st.caption(
                "당월 판매량은 매일 밤 23:45 매출 마감 시 자동으로 최신화됩니다. "
                "과거 월이 필요할 때만 단월 수집 또는 로그인 1회로 6개월 일괄 수집을 실행하세요."
            )
        with s_r:
            b_c1, b_c2 = st.columns(2)
            with b_c1:
                if st.button(
                    f"{selected_ym} 수집",
                    type="primary",
                    width="stretch",
                    key="btn_req_okpos_menu_sales",
                ):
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
            with b_c2:
                if st.button(
                    "최근 6개월 일괄",
                    width="stretch",
                    key="btn_req_okpos_menu_sales_6m",
                ):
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
                        else "최근 6개월 일괄 수집을 요청했습니다. (로그인 1회 · 약 25~35초 후 새로고침)",
                    )
                    st.rerun()

    # 2) OK포스 상품별 매출 엑셀 / CSV 업로드
    st.markdown(
        f'<div class="meat-sec-hdr">'
        f'<span class="meat-sec-title">OK포스 상품별 매출 엑셀 / CSV 업로드 ({ym_to_kor(selected_ym)})</span>'
        f'<span class="meat-sec-sub">자동 수집 대신 엑셀 파일을 직접 올릴 수도 있습니다</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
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
                f"{ym_to_kor(selected_ym)} 판매량으로 저장하기 ({len(parsed_df)}개 메뉴)",
                type="primary",
                icon=":material/save:",
                width="stretch",
                key="btn_save_uploaded_menu_sales",
            ):
                cnt = upsert_month_menu_sales(db_id, selected_ym, parsed_df, default_source="OK포스엑셀")
                st.session_state["meat_flash"] = ("success", f"{ym_to_kor(selected_ym)} 판매량 {cnt}개 메뉴를 저장했습니다.")
                st.rerun()

    # 3) 현재 월 판매량 직접 입력 / 수정
    st.markdown(
        f'<div class="meat-sec-hdr">'
        f'<span class="meat-sec-title">{ym_to_kor(selected_ym)} 메뉴별 판매량 직접 입력 · 수정</span>'
        f'<span class="meat-sec-sub">엑셀 없이도 구이·세트 판매수량만 입력하면 로스율이 바로 계산됩니다</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    cur_month_sales = (
        df_sales[df_sales["정산월"] == normalize_ym(selected_ym)][["메뉴명", "판매수량", "매출액", "출처", "메모"]].copy()
        if not df_sales.empty
        else pd.DataFrame(columns=["메뉴명", "판매수량", "매출액", "출처", "메모"])
    )
    if cur_month_sales.empty:
        # 현재 적용 중인 구이·세트 메뉴를 빈 입력 템플릿으로 미리 채워줌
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
                "판매수량": st.column_config.NumberColumn("판매수량(개/인분)", min_value=0, step=1, format="%d"),
                "매출액": st.column_config.NumberColumn("매출액(원, 0이면 자동추정)", min_value=0, step=1000, format="%,d원"),
                "출처": st.column_config.TextColumn("출처", width="small"),
                "메모": st.column_config.TextColumn("메모", width="medium"),
            },
            key=f"ed_sales_{selected_ym}",
        )
        if st.form_submit_button(f"{ym_to_kor(selected_ym)} 판매량 저장", type="primary", width="stretch"):
            cnt = upsert_month_menu_sales(db_id, selected_ym, ed_sales, default_source="수동입력")
            st.session_state["meat_flash"] = ("success", f"{ym_to_kor(selected_ym)} 판매량 {cnt}건을 저장했습니다.")
            st.rerun()

    # 4) 세트 메뉴 부위별 구성 중량(g) 설정
    with st.expander("세트 메뉴 부위별 구성 중량(g) 설정 (로스 계산 기준)", icon=":material/tune:"):
        st.caption("세트 메뉴가 팔렸을 때 어떤 고기 부위가 몇 g씩 소진되는지 지정합니다.")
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
                    sn = str(rr.get("세트명") or "").strip()
                    cn = str(rr.get("부위명") or "").strip()
                    gv = clean_int(rr.get("구성중량(g)", 0))
                    if sn and cn and gv > 0:
                        new_recipes.setdefault(sn, {})[cn] = gv
                if new_recipes:
                    update_store_setting_keys(
                        db_id,
                        {"meat_set_recipes_json": serialize_set_recipes(new_recipes)},
                        store_name=selected_store,
                    )
                    load_store_settings.clear()
                    st.session_state["meat_flash"] = ("success", "세트 메뉴 구성 중량을 저장했습니다.")
                    st.rerun()

# -------------------------------------------------------------------------
# [탭 3] 손질·숙성 로스율 반영 판매가 시뮬레이터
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
            default_loss = part_measured_loss.get(sel_part, 30.0)

            in_kg_cost = st.number_input(
                "매입 단가 (원 / kg)",
                min_value=0,
                max_value=100000,
                value=latest_kg_cost,
                step=500,
                help="최근 월말정산에 등록된 매입 단가가 기본 입력됩니다.",
            )
            in_weight = st.number_input("1인분 제공 중량 (g)", min_value=50, max_value=500, value=def_weight, step=10)
            in_loss_pct = st.slider(
                "예상 손질 · 숙성 로스율 (%)",
                min_value=0.0,
                max_value=45.0,
                value=round(default_loss, 1),
                step=0.5,
                help="실측 로스율이 있는 부위는 실측치가 기본 적용되며, 없으면 원육 손질 평균 30%가 기본입니다.",
            )
            in_price = st.number_input("현재 / 예정 판매가 (원)", min_value=1000, max_value=100000, value=def_price, step=1000)

    # 이론 vs 로스 반영 실질 원가 계산
    yield_ratio = max(0.05, 1.0 - (in_loss_pct / 100.0))
    theory_cost = int(round(in_kg_cost * in_weight / 1000.0)) if in_kg_cost > 0 else 0
    raw_needed_g = int(round(in_weight / yield_ratio))
    real_cost = int(round(in_kg_cost * raw_needed_g / 1000.0)) if in_kg_cost > 0 else 0

    theory_ratio = round((theory_cost / in_price) * 100.0, 1) if (theory_cost > 0 and in_price > 0) else 0.0
    real_ratio = round((real_cost / in_price) * 100.0, 1) if (real_cost > 0 and in_price > 0) else 0.0
    real_margin = in_price - real_cost
    real_margin_ratio = round((real_margin / in_price) * 100.0, 1) if in_price > 0 else 0.0

    rec_22 = int(round((real_cost / 0.22) / 1000.0) * 1000) if real_cost > 0 else 0
    rec_25 = int(round((real_cost / 0.25) / 1000.0) * 1000) if real_cost > 0 else 0
    rec_28 = int(round((real_cost / 0.28) / 1000.0) * 1000) if real_cost > 0 else 0

    with sim_col2:
        ratio_col = "#059669" if real_ratio <= 28.0 else ("#D97706" if real_ratio <= 34.0 else "#DC2626")
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
                    <span style="font-size:1.05rem; font-weight:800; color:#0F172A;">{sel_part} (제공 {in_weight}g · 로스 {in_loss_pct:.1f}%)</span>
                    <span style="background:{ratio_col}; color:#FFFFFF; padding:3px 11px; border-radius:999px; font-size:0.8rem; font-weight:700;">실질 원가율 {real_ratio:.1f}%</span>
                </div>
                <div style="font-size:0.82rem; color:#475569; margin-bottom:10px;">
                    손님상에 <b>{in_weight}g</b>을 올리려면 로스({in_loss_pct:.1f}%)를 감안해 실제 원육 <b>{raw_needed_g}g</b>이 투입됩니다.
                </div>
                <div style="display:grid; grid-template-columns: repeat(3, 1fr); gap:8px;">
                    <div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:10px;">
                        <div style="font-size:0.74rem; color:#64748B;">이론 원가 (로스 0%)</div>
                        <div style="font-size:1.12rem; font-weight:800; color:#475569; margin-top:2px;">{theory_cost:,}원</div>
                        <div style="font-size:0.73rem; color:#64748B;">원가율 {theory_ratio:.1f}%</div>
                    </div>
                    <div style="background:#FFFBEB; border:1px solid #FDE68A; border-radius:8px; padding:10px;">
                        <div style="font-size:0.74rem; color:#92400E;">실질 원가 (로스 반영)</div>
                        <div style="font-size:1.12rem; font-weight:800; color:#0F172A; margin-top:2px;">{real_cost:,}원</div>
                        <div style="font-size:0.73rem; color:#92400E;">+{real_cost - theory_cost:,}원 상승</div>
                    </div>
                    <div style="background:#EFF6FF; border:1px solid #BFDBFE; border-radius:8px; padding:10px;">
                        <div style="font-size:0.74rem; color:#1E40AF;">1인분 실질 마진</div>
                        <div style="font-size:1.12rem; font-weight:800; color:#2563EB; margin-top:2px;">+{real_margin:,}원</div>
                        <div style="font-size:0.73rem; color:#1E40AF;">마진율 {real_margin_ratio:.1f}%</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("**목표 실질 원가율별 권장 판매가 (로스 반영 기준)**")
        rc1, rc2, rc3 = st.columns(3)
        rc1.metric("목표 22% (고수익)", f"{rec_22:,}원", border=True)
        rc2.metric("목표 25% (표준 적정)", f"{rec_25:,}원", border=True)
        rc3.metric("목표 28% (한계선)", f"{rec_28:,}원", border=True)

# -------------------------------------------------------------------------
# [탭 4] 판매가 변경 등록 · 히스토리 · 전체 메뉴 마스터
# -------------------------------------------------------------------------
with tab_master:
    st.markdown(
        '<div class="meat-sec-hdr">'
        '<span class="meat-sec-title">신규 판매가 등록 (가격 인상 · 인하 시계열 자동 마감)</span>'
        '<span class="meat-sec-sub">이전 가격은 전월로 자동 마감되어 과거 정산 원가율이 유지됩니다</span>'
        '</div>',
        unsafe_allow_html=True,
    )
    with st.form("form_price_change"):
        f1, f2, f3 = st.columns(3)
        menu_choices = {f"[{r['메뉴ID']}] {r['메뉴명']} (현재 {r['판매가']:,}원)": r["메뉴ID"] for _, r in active_df.iterrows()}
        sel_menu_label = f1.selectbox("변경할 메뉴", list(menu_choices.keys()))
        new_p_val = f2.number_input("신규 판매가 (원)", min_value=1000, max_value=200000, step=1000, value=19000)
        start_ym_val = f3.text_input("적용 시작월 (YY.MM)", value=cur_ym)
        f_memo = st.text_input("변경 사유 (선택)", placeholder="예: 원육 단가 상승으로 1,000원 인상")

        if st.form_submit_button("신규 판매가 확정 등록", type="primary", width="stretch"):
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

    with st.expander(f"전체 메뉴 마스터 및 판매가 이력 편집 ({len(df_menu)}건)", icon=":material/edit_note:"):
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
