"""
================================================================================
[파일명] views/menu_mgmt.py
[역할] 분당그릴 메뉴 마스터 및 판매가 시계열 히스토리 관리 페이지
[주요 기능]
  1. 메뉴별 부위 매칭, 1인분 제공 중량(g), 판매가 히스토리(적용시작월~적용종료월) 관리
  2. 판매가 인상/변경 등록 시 이전 가격 자동 마감 및 히스토리 영구 보존
  3. 부위별 실시간 원가율 & 마진 시뮬레이터 (목표 원가율 기준 권장 판매가 계산)
  4. 월말정산 고기원가 및 원가변동 시트 자동 연동
================================================================================
"""

import datetime
import pandas as pd
import streamlit as st

from store_registry import load_all_stores
from ui_styles import apply_base_theme, render_section_banner
from menu_utils import (
    MENU_HEADERS,
    load_menu_history,
    save_menu_history,
    add_price_change,
)
from settlement_utils import (
    load_settlement_bundle,
    clean_int,
    normalize_ym,
    MEAT_MENU_SPECS,
    build_meat_cost_trend_df,
)

STORES = load_all_stores()
apply_base_theme(max_width=1380)

# =========================================================================
# 1. 상단 헤더 & 매장 선택
# =========================================================================
h1, h2 = st.columns([3.2, 1.0], vertical_alignment="center")
with h1:
    st.markdown(
        """
        <div style="padding:0.1rem 0 0.4rem 0;">
            <div class="app-title">▪&nbsp;&nbsp;메뉴 · 판매가 히스토리 관리</div>
            <div class="app-subtitle">부위별 1인분 제공 중량(g) 및 판매가 변경 이력을 관리하여 월말정산 원가율을 시계열로 정확히 계산합니다.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with h2:
    selected_store = st.selectbox("관리 매장", list(STORES.keys()), index=0, key="menu_store_sel")

store_cfg = STORES[selected_store]
db_id = store_cfg.get("db_id", "")

# 데이터 로드
df_menu = load_menu_history(db_id)
bundle = load_settlement_bundle(db_id)
df_meat = bundle.get("meat", pd.DataFrame())
df_meat_trend = build_meat_cost_trend_df(df_meat, df_menu_history=df_menu)

# 최신 고기 매입 단가 맵 추출 (가장 최근 정산월 기준)
latest_meat_prices = {}
if not df_meat.empty:
    months = sorted(df_meat["정산월"].unique().tolist())
    if months:
        latest_ym = months[-1]
        sub_latest = df_meat[df_meat["정산월"] == latest_ym]
        for _, r in sub_latest.iterrows():
            p_nm = str(r["부위명"]).strip()
            kg_p = clean_int(r["kg단가"])
            if kg_p > 0:
                latest_meat_prices[p_nm] = kg_p


# =========================================================================
# 2. 상단 KPI 카드
# =========================================================================
active_df = df_menu[df_menu["현재적용"] == True] if not df_menu.empty else pd.DataFrame()
meat_active = active_df[active_df["카테고리"] == "구이"] if not active_df.empty else pd.DataFrame()
avg_meat_price = int(meat_active["판매가"].mean()) if not meat_active.empty else 0
history_count = len(df_menu) - len(active_df) if not df_menu.empty else 0

st.markdown(
    f"""
    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap:12px; margin: 8px 0 16px 0;">
        <div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:10px; padding:12px 16px; border-left:4px solid #3B82F6;">
            <div style="font-size:0.75rem; font-weight:700; color:#64748B;">현재 판매 중 메뉴</div>
            <div style="font-size:1.35rem; font-weight:800; color:#0F172A; margin-top:2px;">{len(active_df)}개</div>
            <div style="font-size:0.72rem; color:#3B82F6;">구이류 {len(meat_active)}종 · 식사/세트 {len(active_df) - len(meat_active)}종</div>
        </div>
        <div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:10px; padding:12px 16px; border-left:4px solid #10B981;">
            <div style="font-size:0.75rem; font-weight:700; color:#64748B;">구이류 평균 판매가</div>
            <div style="font-size:1.35rem; font-weight:800; color:#0F172A; margin-top:2px;">{avg_meat_price:,}원</div>
            <div style="font-size:0.72rem; color:#10B981;">1인분(160~180g) 기준 평균</div>
        </div>
        <div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:10px; padding:12px 16px; border-left:4px solid #F59E0B;">
            <div style="font-size:0.75rem; font-weight:700; color:#64748B;">판매가 변경 이력 누적</div>
            <div style="font-size:1.35rem; font-weight:800; color:#0F172A; margin-top:2px;">{history_count}건</div>
            <div style="font-size:0.72rem; color:#F59E0B;">시계열 정산 원가율 자동 반영</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)


# =========================================================================
# 3. 3개 탭 구성
# =========================================================================
tab1, tab2, tab3 = st.tabs([
    "1. 🥩 고기 원가변동 추이 & 시뮬레이터",
    "2. 📜 판매가 변경 등록 & 히스토리",
    "3. 🍲 전체 메뉴판 마스터 (식사/주류 포함)",
])


# -------------------------------------------------------------------------
# TAB 1: 고기 원가변동 추이 & 시뮬레이터
# -------------------------------------------------------------------------
with tab1:
    # ---------------------------------------------------------------------
    # 첫번째 항목: 고기 부위별 원가변동 추이
    # ---------------------------------------------------------------------
    render_section_banner(
        "A. 고기 부위별 원가변동 추이 (원가변동 시트 자동화)",
        badge="1인분 기준 원가율(%)",
        subtitle="삼겹·목살·갈매기·가브리·꼬들·늑간(180g), 항정(160g) 월별 매입단가 및 판매가 대비 원가율",
        accent="emerald",
    )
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

    st.markdown("---")

    # ---------------------------------------------------------------------
    # 두번째 항목: 1인분 적정 판매가 & 마진율 시뮬레이터
    # ---------------------------------------------------------------------
    render_section_banner(
        "B. 부위별 1인분 적정 판매가 & 마진율 시뮬레이터",
        badge="실시간 원가율 계산",
        subtitle="최근 매입단가(kg)를 기준으로 1인분 판매가별 원가율과 마진액을 즉시 예측합니다.",
        accent="blue",
    )

    sim_col1, sim_col2 = st.columns([1.2, 1.8], gap="large")

    meat_part_names = [sp["부위명"] for sp in MEAT_MENU_SPECS]

    with sim_col1:
        st.markdown("##### 🎛️ 시뮬레이션 설정")
        sel_part = st.selectbox("고기 부위 선택", meat_part_names, index=0, key="sim_part_sel")

        # 기본 스펙 조회
        spec_match = next((sp for sp in MEAT_MENU_SPECS if sp["부위명"] == sel_part), {"중량g": 180, "판매가": 18000})
        cur_active_meat = active_df[active_df["매칭부위"] == sel_part]
        if not cur_active_meat.empty:
            def_weight = clean_int(cur_active_meat.iloc[0]["중량g"])
            def_price = clean_int(cur_active_meat.iloc[0]["판매가"])
        else:
            def_weight = spec_match["중량g"]
            def_price = spec_match["판매가"]

        # 최신 매입가
        latest_kg_cost = latest_meat_prices.get(sel_part, 19000)

        in_kg_cost = st.number_input(
            "매입 단가 (원 / kg)",
            min_value=0,
            max_value=100000,
            value=latest_kg_cost,
            step=500,
            help="최근 월말정산에 등록된 단가가 기본 입력됩니다.",
        )
        in_weight = st.number_input("1인분 제공 중량 (g)", min_value=50, max_value=500, value=def_weight, step=10)
        in_price = st.number_input("현재 / 예정 판매가 (원)", min_value=0, max_value=100000, value=def_price, step=1000)

    # 원가 및 마진 계산
    portion_cost = int(round(in_kg_cost * in_weight / 1000.0)) if in_kg_cost > 0 else 0
    cost_ratio = round((portion_cost / in_price * 100.0), 1) if (portion_cost > 0 and in_price > 0) else 0.0
    portion_margin = in_price - portion_cost
    margin_ratio = round((portion_margin / in_price * 100.0), 1) if in_price > 0 else 0.0

    # 목표 원가율 기준 권장 판매가 계산
    rec_price_20 = int(round((portion_cost / 0.20) / 1000.0) * 1000) if portion_cost > 0 else 0
    rec_price_22 = int(round((portion_cost / 0.22) / 1000.0) * 1000) if portion_cost > 0 else 0
    rec_price_25 = int(round((portion_cost / 0.25) / 1000.0) * 1000) if portion_cost > 0 else 0

    with sim_col2:
        st.markdown("##### 📊 실시간 분석 결과")
        ratio_badge_color = "#059669" if cost_ratio <= 20.0 else ("#D97706" if cost_ratio <= 25.0 else "#E11D48")
        st.markdown(
            f"""
            <div style="background:#F8FAFC; border:1px solid #E2E8F0; border-radius:12px; padding:16px; margin-bottom:12px;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">
                    <span style="font-size:1.05rem; font-weight:800; color:#0F172A;">🥩 {sel_part} (1인분 {in_weight}g)</span>
                    <span style="background:{ratio_badge_color}; color:#FFFFFF; padding:4px 12px; border-radius:999px; font-size:0.8rem; font-weight:700;">원가율 {cost_ratio:.1f}%</span>
                </div>
                <div style="display:grid; grid-template-columns: 1fr 1fr; gap:10px; margin-top:10px;">
                    <div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:8px; padding:10px;">
                        <div style="font-size:0.75rem; color:#64748B;">1인분 순수 원육원가</div>
                        <div style="font-size:1.25rem; font-weight:800; color:#0F172A; margin-top:2px;">{portion_cost:,}원</div>
                    </div>
                    <div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:8px; padding:10px;">
                        <div style="font-size:0.75rem; color:#64748B;">1인분 마진액 (마진율)</div>
                        <div style="font-size:1.25rem; font-weight:800; color:#2563EB; margin-top:2px;">+{portion_margin:,}원 ({margin_ratio:.1f}%)</div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("###### 💡 목표 원가율별 권장 판매가 가이드")
        st.caption("인건비·임대료 등 고정비를 고려할 때 분당그릴 권장 고기원가율은 **20% ~ 22%** 수준입니다.")
        r_c1, r_c2, r_c3 = st.columns(3)
        with r_c1:
            st.metric("목표 20% (고마진)", f"{rec_price_20:,}원", help="원가율 20% 이하 유지 시 적정가")
        with r_c2:
            st.metric("목표 22% (적정)", f"{rec_price_22:,}원", help="분당그릴 표준 타겟")
        with r_c3:
            st.metric("목표 25% (한계선)", f"{rec_price_25:,}원", help="원가율 25% 초과 시 손익 악화 주의")

    st.markdown("---")
    render_section_banner(
        "C. 현재 적용 중인 고기 메뉴 목록 (적용중)",
        badge=f"{len(meat_active)}종",
        subtitle="현재 매장에서 판매 중인 고기 메뉴의 기준 중량과 판매가입니다.",
        accent="indigo",
    )
    if not meat_active.empty:
        disp_meat = meat_active[["메뉴ID", "메뉴명", "매칭부위", "중량g", "판매가", "적용시작월", "메모"]].copy()
        st.dataframe(
            disp_meat,
            use_container_width=True,
            hide_index=True,
            column_config={
                "중량g": st.column_config.NumberColumn("1인분 중량", format="%d g"),
                "판매가": st.column_config.NumberColumn("현재 판매가", format="%,d원"),
                "적용시작월": st.column_config.TextColumn("현재가 시작월"),
            },
        )


# -------------------------------------------------------------------------
# TAB 2: 판매가 변경 등록 & 시계열 히스토리
# -------------------------------------------------------------------------
with tab2:
    render_section_banner(
        "A. 신규 판매가 등록 (가격 인상/인하)",
        badge="시계열 자동 마감",
        subtitle="새로운 판매가를 등록하면 이전 판매가는 이전 달로 마감 처리되고 새 가격이 자동 적용됩니다.",
        accent="amber",
    )

    with st.form("form_price_change"):
        f1, f2, f3 = st.columns(3)
        with f1:
            menu_choices = {f"[{r['메뉴ID']}] {r['메뉴명']} (현재 {r['판매가']:,}원)": r["메뉴ID"] for _, r in active_df.iterrows()}
            sel_menu_label = st.selectbox("변경할 메뉴 선택", list(menu_choices.keys()))
            target_mid = menu_choices[sel_menu_label]
        with f2:
            new_p_val = st.number_input("신규 판매가 (원)", min_value=1000, max_value=200000, step=1000, value=19000)
        with f3:
            today_ym = f"{datetime.date.today().year % 100:02d}.{datetime.date.today().month:02d}"
            start_ym_val = st.text_input("적용 시작월 (YY.MM)", value=today_ym, help="예: 26.12 (이 달부터 새 가격으로 계산)")

        f_memo = st.text_input("변경 사유 및 메모 (선택)", placeholder="예: 원육 매입가 상승으로 인한 판매가 1,000원 인상")

        btn_submit_change = st.form_submit_button("🚀 신규 판매가 확정 등록", type="primary", use_container_width=True)

        if btn_submit_change:
            success, msg = add_price_change(
                db_id=db_id,
                menu_id=target_mid,
                new_price=int(new_p_val),
                start_ym=start_ym_val.strip(),
                memo=f_memo.strip(),
            )
            if success:
                st.success(msg)
                st.rerun()
            else:
                st.error(msg)

    st.markdown("---")
    render_section_banner(
        "B. 전체 판매가 시계열 히스토리 (누적 보존)",
        badge=f"총 {len(df_menu)}건 기록",
        subtitle="과거에 판매되었던 모든 가격 이력이 기간별로 보존되어 월말정산에 정확히 반영됩니다.",
        accent="indigo",
    )

    f_col1, f_col2 = st.columns([1, 1])
    with f_col1:
        cat_filter = st.multiselect("카테고리 필터", options=list(df_menu["카테고리"].unique()), default=list(df_menu["카테고리"].unique()))
    with f_col2:
        view_mode = st.radio("보기 모드", options=["전체 히스토리", "현재 적용 중만 보기"], horizontal=True)

    df_filtered = df_menu[df_menu["카테고리"].isin(cat_filter)].copy()
    if view_mode == "현재 적용 중만 보기":
        df_filtered = df_filtered[df_filtered["현재적용"] == True]

    st.dataframe(
        df_filtered.sort_values(by=["메뉴ID", "적용시작월"], ascending=[True, False]),
        use_container_width=True,
        hide_index=True,
        column_config={
            "중량g": st.column_config.NumberColumn("중량", format="%d g"),
            "판매가": st.column_config.NumberColumn("판매가", format="%,d원"),
            "현재적용": st.column_config.CheckboxColumn("현재적용 여부"),
        },
    )


# -------------------------------------------------------------------------
# TAB 3: 전체 메뉴판 마스터 (식사/주류/음료 포함)
# -------------------------------------------------------------------------
with tab3:
    render_section_banner(
        "전체 메뉴판 마스터 편집 및 구글 시트 저장",
        badge=f"총 {len(df_menu)}개 항목",
        subtitle="메뉴명, 매칭부위, 중량, 판매가 등 마스터 테이블을 직접 편집하고 저장합니다.",
        accent="violet",
    )

    st.caption("💡 표 안의 내용을 더블클릭하여 직접 수정한 뒤 하단의 **[구글 시트 저장하기]**를 누르면 즉시 반영됩니다.")

    edited_df = st.data_editor(
        df_menu,
        use_container_width=True,
        num_rows="dynamic",
        key="master_menu_editor",
        column_config={
            "메뉴ID": st.column_config.TextColumn("메뉴ID", required=True),
            "카테고리": st.column_config.SelectboxColumn("카테고리", options=["구이", "세트", "더하기", "주류", "음료"], required=True),
            "메뉴명": st.column_config.TextColumn("메뉴명", required=True),
            "매칭부위": st.column_config.SelectboxColumn("매칭부위", options=["-", "삼겹살", "목살", "갈매기살", "항정살", "가브리살", "꼬들살", "늑간살", "돼지갈비"]),
            "중량g": st.column_config.NumberColumn("중량(g)", format="%d g"),
            "판매가": st.column_config.NumberColumn("판매가", format="%,d원", required=True),
            "적용시작월": st.column_config.TextColumn("적용시작월 (YY.MM)"),
            "적용종료월": st.column_config.TextColumn("적용종료월 (YY.MM)"),
            "현재적용": st.column_config.CheckboxColumn("현재적용"),
            "메모": st.column_config.TextColumn("메모"),
        },
    )

    if st.button("💾 메뉴 마스터 구글 시트 일괄 저장하기", type="primary", use_container_width=True):
        ok = save_menu_history(db_id, edited_df)
        if ok:
            st.success("구글 시트 '메뉴_판매가이력'에 안전하게 저장되었습니다!")
            st.rerun()
