"""
================================================================================
[파일명] views/marketing.py
[역할] 분당그릴 6인 AI 마케팅 에이전트팀 통합 본부 (기획 · 원고 스튜디오 · 리뷰/회식 · 배포 · 성과)
[주요 기능]
  1. 실시간 매출 5,500만 원 회복 게이지 및 최신 고기원가 기반 최고 마진 주력 메뉴 자동 브리핑
  2. [1. CMO 전략 에이전트] 캠페인 기획 및 증정 사이드 원가·순이익(BEP) 시뮬레이터
  3. [2&3. SEO·시즐 스튜디오] 네이버 플레이스 새소식 · 예약쿠폰 · 당근 동네소식 · 릴스/클립 15초 대본 · 체험단 브리프 생성
  4. [4. 리뷰·CRM 매니저] 리뷰 키워드 감지형 맞춤 답글 2종 & 최대 50인 단체회식 총무용 견적 안내문 생성
  5. [5&6. 실행 오퍼레이터 · 성과 애널리스트] 텔레그램 '3분 복붙 실행팩' 발송, bdgrill.kr 배너 원클릭 배포, 캠페인 성과 트래커
================================================================================
"""

import re
import random
import hashlib
import datetime
import requests
import pandas as pd
import streamlit as st

from store_registry import (
    load_all_stores,
    load_store_settings,
    save_store_settings,
    get_secret,
)
from ui_styles import apply_base_theme, render_section_banner
from homepage_utils import (
    load_homepage_menu,
    render_homepage_files,
    push_files_to_github,
)
from marketing_utils import (
    SIDE_HOOK_OPTIONS,
    CAMPAIGN_PRESETS,
    GBP_STOCK_PHOTOS,
    GBP_TOPIC_TEMPLATES,
    kst_now,
    load_marketing_dashboard_data,
    append_marketing_campaign,
    update_campaign_status_and_memo,
    generate_channel_copy_pack,
    generate_smart_review_replies,
    generate_b2b_group_proposal,
    build_gbp_bilingual_post,
    optimize_and_upload_gbp_photo_to_github,
    enqueue_gbp_posts,
    mark_gbp_queue_item,
    publish_gbp_local_post_official_api,
    send_gbp_post_pack_to_telegram,
)
from settlement_utils import clean_int

STORES = load_all_stores()
apply_base_theme(max_width=1380)

# ==============================================================================
# 1. 상단 헤더 & 관리자/매니저 인증
# ==============================================================================
h1, h2, h3 = st.columns([3.0, 1.0, 0.7], vertical_alignment="center")
with h1:
    st.markdown(
        """
        <div style="padding:0.1rem 0 0.35rem 0;">
            <div class="app-title">▪&nbsp;&nbsp;마케팅본부 (6인 AI 에이전트팀)</div>
            <div class="app-subtitle">실매출·고기원가 DB 직결 · 플레이스/당근/릴스 3분 실행팩 · 리뷰/단체회식 · 홈페이지 배너 원클릭 배포</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with h2:
    selected_store = st.selectbox("운영 매장", list(STORES.keys()), index=0, key="mkt_store_sel", label_visibility="collapsed")
with h3:
    if st.button("데이터 새로고침", use_container_width=True, key="mkt_top_refresh"):
        st.cache_data.clear()
        st.rerun()

store_cfg = STORES[selected_store]
db_id = store_cfg["db_id"]
sales_id = store_cfg.get("sales_id", "")
app_cfg = load_store_settings(db_id, selected_store)

admin_pw = str(app_cfg.get("admin_password", "0524")).strip()
mgr_pin = str(app_cfg.get("manager_pin", "0524")).strip()

auth_key = f"mkt_auth_{selected_store}"
if not (
    st.session_state.get(auth_key, False)
    or st.session_state.get("authenticated", False)
    or st.session_state.get("staff_mgr_unlocked", False)
):
    _, mid_col, _ = st.columns([1.1, 1.4, 1.1])
    with mid_col:
        with st.container(border=True):
            st.markdown(f"#### 🔒 [{selected_store}] 마케팅본부 인증")
            st.caption("대표 관리자 비밀번호 또는 매니저 PIN을 입력하면 마케팅본부가 열립니다.")
            with st.form("mkt_login_form", clear_on_submit=True):
                pw_in = st.text_input("비밀번호 / PIN", type="password", placeholder="관리자 비밀번호 또는 매니저 PIN")
                if st.form_submit_button("입장하기", type="primary", use_container_width=True):
                    if pw_in.strip() in (admin_pw, mgr_pin):
                        st.session_state[auth_key] = True
                        st.rerun()
                    else:
                        st.error("비밀번호가 일치하지 않습니다.")
    st.stop()


# ==============================================================================
# 2. 실시간 경영 · 마케팅 데이터 로드 & 상단 6인 에이전트 브리핑 보드
# ==============================================================================
mkt_data = load_marketing_dashboard_data(db_id, sales_id)
df_margin = mkt_data["df_margin"]
df_sales = mkt_data["df_sales"]
df_campaigns = mkt_data["df_campaigns"]
df_gbp_queue = mkt_data.get("df_gbp_queue", pd.DataFrame())
chak_stats = mkt_data["chak_stats"]
latest_meat_ym = mkt_data["latest_meat_ym"]

TARGET_SALES = 55_000_000
AVG_TABLE_TICKET = 88_000

# 최근 완료 정산월 매출 추정 (가장 마지막 행이 당월 진행중 소액이면 직전월을 기준 완료월로 표시)
latest_closed_ym, latest_closed_sales = "-", 0
ongoing_ym, ongoing_sales = "", 0
peak_ym, peak_sales = "-", 0

if not df_sales.empty:
    peak_idx = df_sales["총매출"].idxmax()
    peak_ym = str(df_sales.loc[peak_idx, "정산월"])
    peak_sales = int(df_sales.loc[peak_idx, "총매출"])

    last_row = df_sales.iloc[-1]
    if len(df_sales) >= 2 and int(last_row["총매출"]) < 20_000_000:
        ongoing_ym = str(last_row["정산월"])
        ongoing_sales = int(last_row["총매출"])
        prev_r = df_sales.iloc[-2]
        latest_closed_ym = str(prev_r["정산월"])
        latest_closed_sales = int(prev_r["총매출"])
    else:
        latest_closed_ym = str(last_row["정산월"])
        latest_closed_sales = int(last_row["총매출"])

sales_gap = max(0, TARGET_SALES - latest_closed_sales) if latest_closed_sales > 0 else 0
extra_tables_per_day = round((sales_gap / 30.0) / AVG_TABLE_TICKET, 1) if sales_gap > 0 else 0.0
achieve_pct = round((latest_closed_sales / TARGET_SALES) * 100, 1) if latest_closed_sales > 0 else 0.0

best_meat_name = "특숙성목살 (180g)"
best_meat_ratio = 16.5
best_meat_margin = 15030
if not df_margin.empty:
    valid_m = df_margin[df_margin["원가율(%)"] > 0]
    if not valid_m.empty:
        top_m = valid_m.iloc[0]
        best_meat_name = f"{top_m['메뉴명']} ({top_m['중량(g)']}g)"
        best_meat_ratio = float(top_m["원가율(%)"])
        best_meat_margin = int(top_m["1인분마진"])

active_camp_cnt = (
    int((df_campaigns["상태"] == "진행중").sum())
    if (not df_campaigns.empty and "상태" in df_campaigns.columns)
    else 0
)

# 6인 에이전트 조직도 요약 스트립
st.markdown(
    """
    <div style="background:linear-gradient(135deg,#0F172A 0%,#1E293B 100%); color:#FFFFFF; border-radius:12px; padding:0.85rem 1.15rem; margin-bottom:0.75rem;">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px;">
            <div>
                <span style="background:#DC2626; color:#FFF; font-size:0.72rem; font-weight:800; padding:2px 8px; border-radius:999px; margin-right:6px;">ACTIVE TEAM</span>
                <span style="font-size:0.96rem; font-weight:800;">분당그릴 인하우스 AI 마케팅 에이전트팀 (6 Specialists)</span>
            </div>
            <div style="font-size:0.77rem; color:#CBD5E1;">
                ① CMO 전략기획 · ② 플레이스/SEO · ③ 숏폼/당근 스튜디오 · ④ 리뷰/50인회식 · ⑤ 채널오퍼레이터 · ⑥ 성과애널리스트
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# 상단 4열 핵심 진단 카드 (1줄 배치)
ongoing_sub = f" · 진행중({ongoing_ym}) {ongoing_sales:,}원" if ongoing_ym else ""
gap_sub = (
    f"목표까지 +{sales_gap:,}원 (객단가 {AVG_TABLE_TICKET//1000}만 기준 <b>하루 +{extra_tables_per_day}테이블</b>)"
    if sales_gap > 0
    else "목표 매출(5,500만 원) 달성 구간 유지 중!"
)
st.markdown(
    f"""
    <style>
    .mkt-kpi-4grid {{ display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:10px; margin-bottom:12px; }}
    @media (max-width: 980px) {{ .mkt-kpi-4grid {{ grid-template-columns:repeat(2, minmax(0, 1fr)); }} }}
    </style>
    <div class="mkt-kpi-4grid">
        <div style="background:#FFF; border:1px solid #E2E8F0; border-top:3px solid #2563EB; border-radius:11px; padding:0.75rem 0.9rem;">
            <div style="font-size:0.75rem; font-weight:800; color:#475569;">직전 마감월 매출 ({latest_closed_ym}월 · 매출시트)</div>
            <div style="font-size:1.22rem; font-weight:800; color:#0F172A; margin-top:3px;">{latest_closed_sales:,}원 <span style="font-size:0.8rem; color:#2563EB;">({achieve_pct}%)</span></div>
            <div style="font-size:0.72rem; color:#64748B; margin-top:5px;">최고점({peak_ym}월): {peak_sales:,}원{ongoing_sub}</div>
        </div>
        <div style="background:#FFF; border:1px solid #E2E8F0; border-top:3px solid #E11D48; border-radius:11px; padding:0.75rem 0.9rem;">
            <div style="font-size:0.75rem; font-weight:800; color:#475569;">1차 회복 목표 (월 5,500만 원 기준)</div>
            <div style="font-size:1.22rem; font-weight:800; color:#9F1239; margin-top:3px;">하루 +{extra_tables_per_day}팀 유치</div>
            <div style="font-size:0.72rem; color:#64748B; margin-top:5px;">{gap_sub}</div>
        </div>
        <div style="background:#FFF; border:1px solid #E2E8F0; border-top:3px solid #059669; border-radius:11px; padding:0.75rem 0.9rem;">
            <div style="font-size:0.75rem; font-weight:800; color:#475569;">CMO 추천 최고마진 주력무기 ({latest_meat_ym or '최신'} 원가)</div>
            <div style="font-size:1.15rem; font-weight:800; color:#065F46; margin-top:3px;">{best_meat_name}</div>
            <div style="font-size:0.72rem; color:#047857; font-weight:700; margin-top:5px;">원가율 {best_meat_ratio}% · 1인분 마진 +{best_meat_margin:,}원</div>
        </div>
        <div style="background:#FFF; border:1px solid #E2E8F0; border-top:3px solid #4F46E5; border-radius:11px; padding:0.75rem 0.9rem;">
            <div style="font-size:0.75rem; font-weight:800; color:#475569;">가동 중 캠페인 · 지역화폐(chak) 유입</div>
            <div style="font-size:1.22rem; font-weight:800; color:#3730A3; margin-top:3px;">진행 {active_camp_cnt}건 <span style="font-size:0.8rem; color:#64748B;">(누적 {len(df_campaigns)}건)</span></div>
            <div style="font-size:0.72rem; color:#64748B; margin-top:5px;">chak 결제 로그: {chak_stats['chak_cnt']}건 ({chak_stats['chak_amt']:,}원)</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if st.session_state.get("mkt_flash_msg"):
    st.success(st.session_state.pop("mkt_flash_msg"))

# ==============================================================================
# 3. 6대 에이전트 워크스페이스 탭
# ==============================================================================
tab_cmo, tab_studio, tab_crm, tab_ops, tab_gbp, tab_growth = st.tabs([
    "1. 🎯 CMO 캠페인 기획 · 손익",
    "2. ✍️ 플레이스 · 당근 · 숏폼 원고",
    "3. 🤝 리뷰 답글 · 50인 회식 제안",
    "4. 🚀 텔레그램 실행팩 · 홈페이지 배포",
    "5. 🌐 구글 비즈니스 소식·사진 자동화",
    "6. 📊 캠페인 이력 · 매출 회복 분석",
])

# ------------------------------------------------------------------------------
# [탭 1] CMO 전략 기획 에이전트 & 증정 마진 시뮬레이터
# ------------------------------------------------------------------------------
with tab_cmo:
    cmo_left, cmo_right = st.columns([1.45, 1.05])

    with cmo_left:
        render_section_banner(
            "1. 이번 주 주력 캠페인 기획 (CMO 전략 에이전트)",
            badge="기획 → 원고 자동연동",
            subtitle="검증된 외식업 성공 공식을 분당그릴 메뉴·원가 구조에 맞춰 설계합니다",
            accent="indigo",
        )
        with st.container(border=True):
            preset_keys = list(CAMPAIGN_PRESETS.keys())
            sel_preset_key = st.selectbox("추천 캠페인 템플릿 선택", options=preset_keys, index=0, key="mkt_preset_sel")
            preset = CAMPAIGN_PRESETS[sel_preset_key]

            meat_opts = (
                [f"{r['메뉴명']} (원가율 {r['원가율(%)']}%)" for _, r in df_margin.iterrows()]
                if not df_margin.empty
                else ["특숙성목살 (원가율 16.5%)", "특숙성삼겹살 (원가율 17.8%)", "특숙성삼겹세트 500g", "특수모듬세트 500g"]
            )
            meat_clean_names = (
                [str(r["메뉴명"]) for _, r in df_margin.iterrows()]
                if not df_margin.empty
                else ["특숙성목살", "특숙성삼겹살", "특숙성삼겹세트", "특수모듬세트"]
            )
            c1, c2 = st.columns(2)
            sel_meat_idx = c1.selectbox(
                "집중 푸시할 고마진 구이 메뉴",
                options=range(len(meat_opts)),
                format_func=lambda i: meat_opts[i],
                index=0,
                key="mkt_hero_meat_idx",
            )
            hero_meat_clean = meat_clean_names[sel_meat_idx]

            hook_keys = list(SIDE_HOOK_OPTIONS.keys())
            def_hook_idx = hook_keys.index(preset["default_hook"]) if preset["default_hook"] in hook_keys else 0
            sel_hook_key = c2.selectbox(
                "고객 유인용 증정 사이드(미끼 메뉴)",
                options=hook_keys,
                index=def_hook_idx,
                key=f"mkt_hook_sel_{sel_preset_key}",
            )
            hook_info = SIDE_HOOK_OPTIONS[sel_hook_key]

            c3, c4 = st.columns(2)
            in_cond = c3.text_input(
                "혜택 제공 조건",
                value=preset["condition"],
                key=f"mkt_cond_{sel_preset_key}",
            )
            in_time = c4.text_input(
                "집중 공략 시간대",
                value=preset["time_slot"],
                key=f"mkt_time_{sel_preset_key}",
            )
            in_extra = st.text_input(
                "추가 강조 문구 (선택)",
                placeholder="예: 12월 금요일 저녁은 조기 마감될 수 있으니 미리 예약해 주세요!",
                key="mkt_extra_note",
            )

            gen_pack = generate_channel_copy_pack(
                campaign_title=sel_preset_key,
                target_desc=preset["target"],
                time_slot=in_time,
                hero_meat=hero_meat_clean,
                hook_item_name=hook_info["name"],
                hook_price=hook_info["price"],
                condition_text=in_cond,
                extra_note=in_extra,
            )
            st.session_state["mkt_current_pack"] = gen_pack
            st.session_state["mkt_pack_sig"] = hashlib.md5(
                f"{sel_preset_key}|{hero_meat_clean}|{sel_hook_key}|{in_cond}|{in_time}|{in_extra}".encode("utf-8")
            ).hexdigest()[:8]
            st.session_state["mkt_current_meta"] = {
                "캠페인명": sel_preset_key,
                "타겟구분": preset["target"],
                "주력메뉴": hero_meat_clean,
                "증정혜택": f"{in_cond} → {hook_info['name']}",
                "증정원가": hook_info["est_cost"],
            }

            st.caption(f"🎯 **타겟:** {preset['target']}  |  🔑 **핵심 키워드:** `{', '.join(preset['keywords'])}`")
            if st.button("📌 이 기획안을 시트에 '진행중 캠페인'으로 등록 + 원고 스튜디오 세팅", type="primary", use_container_width=True):
                with st.spinner("캠페인을 구글 시트('마케팅_캠페인')에 등록 중..."):
                    new_id = append_marketing_campaign(
                        db_id,
                        {
                            **st.session_state["mkt_current_meta"],
                            "상태": "진행중",
                            "플레이스원고": f"{gen_pack['naver_title']}\n\n{gen_pack['naver_body']}",
                            "당근원고": gen_pack["daangn_post"],
                            "숏폼대본": gen_pack["shortform_script"],
                            "성과메모": f"슬로건: {preset['headline']}",
                        },
                    )
                st.cache_data.clear()
                st.session_state["mkt_flash_msg"] = f"✅ 캠페인 [{new_id}]이 등록되었습니다! 이제 2번 탭에서 원고를 확인하거나 4번 탭에서 텔레그램 실행팩을 발송하세요."
                st.rerun()

    with cmo_right:
        render_section_banner(
            "2. 프로모션 마진 · 손익 시뮬레이터",
            badge="원가 훼손 방지",
            subtitle="할인 대신 고효율 사이드를 증정할 때의 실제 순이익",
            accent="emerald",
        )
        with st.container(border=True):
            sim_ticket = st.number_input(
                "예상 테이블당 평균 결제액 (원)",
                min_value=40000,
                max_value=500000,
                value=int(preset["avg_table_sales"]),
                step=5000,
                key=f"mkt_sim_ticket_{sel_preset_key}",
            )
            sim_gift_cost = st.number_input(
                f"증정 '{hook_info['name']}' 실제 식재료 원가 (원)",
                min_value=500,
                max_value=20000,
                value=int(hook_info["est_cost"]),
                step=100,
                key=f"mkt_sim_gcost_{sel_hook_key}",
            )
            sim_extra_teams = st.slider(
                "캠페인으로 하루 추가 유치할 목표 테이블 수 (팀/일)",
                min_value=1,
                max_value=15,
                value=4,
            )

            # 평균 변동원가율 약 28% 가정 + 증정 원가 차감
            est_var_cost_rate = 0.28
            net_margin_per_table = int(round(sim_ticket * (1.0 - est_var_cost_rate))) - sim_gift_cost
            monthly_added_sales = sim_ticket * sim_extra_teams * 30
            monthly_added_profit = net_margin_per_table * sim_extra_teams * 30
            perceived_benefit_ratio = round((hook_info["price"] / sim_ticket) * 100, 1)
            real_cost_burden_ratio = round((sim_gift_cost / sim_ticket) * 100, 1)

            st.markdown(
                f"""
                <div style="background:#ECFDF5; border:1px solid #A7F3D0; border-radius:10px; padding:0.8rem 0.95rem; margin-top:4px;">
                    <div style="font-size:0.8rem; font-weight:700; color:#065F46;">고객 체감 혜택 vs 실제 매장 원가 부담</div>
                    <div style="font-size:0.95rem; font-weight:800; color:#0F172A; margin-top:4px;">
                        고객 체감 <span style="color:#2563EB;">{hook_info['price']:,}원 ({perceived_benefit_ratio}%)</span> 혜택
                        ↔ 실제 원가 <span style="color:#059669;">{sim_gift_cost:,}원 ({real_cost_burden_ratio}%)</span>
                    </div>
                    <hr style="border:none; border-top:1px dashed #6EE7B7; margin:8px 0;">
                    <div style="font-size:0.82rem; color:#1E293B; line-height:1.6;">
                        • 추가 1테이블당 공헌이익: <b>+{net_margin_per_table:,}원</b><br>
                        • 하루 <b>+{sim_extra_teams}테이블</b> 유치 시 월 추가 매출: <b style="color:#1D4ED8;">+{monthly_added_sales:,}원</b><br>
                        • 월 순증 공헌이익(원가·증정비 차감 후): <b style="color:#047857; font-size:0.98rem;">+{monthly_added_profit:,}원</b>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if not df_margin.empty:
            with st.expander(f"🥩 구이 메뉴별 실시간 마진 순위 ({latest_meat_ym} 매입단가 기준)", expanded=False):
                st.dataframe(
                    df_margin,
                    use_container_width=True,
                    hide_index=True,
                    row_height=28,
                    column_config={
                        "판매가": st.column_config.NumberColumn("판매가", format="%,d원"),
                        "1인분원가": st.column_config.NumberColumn("1인분원가", format="%,d원"),
                        "원가율(%)": st.column_config.NumberColumn("원가율", format="%.1f%%"),
                        "1인분마진": st.column_config.NumberColumn("1인분마진", format="%,d원"),
                    },
                )

# ------------------------------------------------------------------------------
# [탭 2] 플레이스 · 당근 · 릴스/클립 · 체험단 원고 스튜디오
# ------------------------------------------------------------------------------
with tab_studio:
    pack = st.session_state.get("mkt_current_pack", {})
    p_sig = st.session_state.get("mkt_pack_sig", "init")
    render_section_banner(
        "채널별 3분 복붙 원고 스튜디오 (SEO 리서처 & 시즐 스튜디오 에이전트)",
        badge="복사 즉시 업로드",
        subtitle="1번 탭에서 선택한 캠페인 설정에 맞춰 네이버·당근·릴스/클립·체험단 원고가 자동 완성됩니다",
        accent="blue",
    )

    st_c1, st_c2 = st.columns(2)
    with st_c1:
        with st.container(border=True):
            st.markdown("##### 🟢 1. 네이버 스마트플레이스 '새소식' & 예약 쿠폰")
            st.caption("스마트플레이스 → 새소식 쓰기 (주 2회: 화요일 회식용 / 금요일 주말가족용 권장)")
            ed_nv_title = st.text_input("새소식 제목", value=pack.get("naver_title", ""), key=f"ed_mkt_nv_title_{p_sig}")
            ed_nv_body = st.text_area("새소식 본문 (우측 상단 복사 가능)", value=pack.get("naver_body", ""), height=255, key=f"ed_mkt_nv_body_{p_sig}")
            st.markdown("**예약 쿠폰 세팅 문구**")
            st.code(pack.get("naver_coupon", ""), language=None)

        with st.container(border=True):
            st.markdown("##### 📝 3. 블로그 · 릴스 체험단 촬영 가이드라인")
            st.caption("체험단 선정 인플루언서에게 전달할 필수 키워드 및 5대 필수 컷 지시서입니다.")
            st.text_area("체험단 브리프", value=pack.get("reviewer_guide", ""), height=175, key=f"ed_mkt_rev_guide_{p_sig}")

    with st_c2:
        with st.container(border=True):
            st.markdown("##### 🥕 2. 당근마켓 '동네소식' 원고 (구미·금곡·정자동 타겟)")
            st.caption("당근 비즈니스 → 소식 작성 (성남사랑상품권·아동수당카드 강점 자동 반영)")
            ed_daangn = st.text_area("당근 동네소식 원고", value=pack.get("daangn_post", ""), height=255, key=f"ed_mkt_daangn_{p_sig}")

        with st.container(border=True):
            st.markdown("##### 🎬 4. 인스타 릴스 · 네이버 클립 · 유튜브 쇼츠 15초 콘티 & 캡션")
            st.caption("특히 '네이버 클립'에 장소태그 [분당그릴]을 달아 올리면 플레이스 상단에 자동 노출됩니다.")
            ed_sf = st.text_area("15초 숏폼 대본 및 해시태그 캡션", value=pack.get("shortform_script", ""), height=245, key=f"ed_mkt_sf_{p_sig}")

# ------------------------------------------------------------------------------
# [탭 3] 리뷰 답글 생성기 & 50인 단체회식 제안서 (리뷰·CRM 에이전트)
# ------------------------------------------------------------------------------
with tab_crm:
    crm_left, crm_right = st.columns(2)

    with crm_left:
        render_section_banner(
            "1. 네이버 리뷰 키워드 감지형 맞춤 답글 생성기",
            badge="복붙 티 제로 · SEO 반영",
            subtitle="고객 리뷰를 붙여넣으면 언급된 메뉴·서비스를 콕 집어 정성 답글 2종을 작성합니다",
            accent="emerald",
        )
        with st.container(border=True):
            rv_c1, rv_c2 = st.columns([1.1, 1.2])
            rv_cust = rv_c1.text_input("고객 닉네임 (선택)", value="고객", placeholder="예: 미금미식가")
            rv_type = rv_c2.selectbox("방문 유형", ["일반/모임", "직장 회식/단체", "가족 외식", "커플/데이트"])
            rv_input = st.text_area(
                "고객님이 남긴 리뷰 원문 붙여넣기",
                height=115,
                placeholder="예: 미금역 회식으로 갔는데 직원분이 목살이랑 삼겹살을 처음부터 끝까지 다 구워주셔서 너무 편했어요! 파김치랑 제주젓갈볶음밥도 진짜 별미네요.",
            )
            rep_warm, rep_short = generate_smart_review_replies(rv_input, visit_type=rv_type, customer_name=rv_cust)
            st.markdown("**🅰️ 정통 오너 톤 (정중하고 따뜻한 장문형 — 블로그/장문 리뷰 추천)**")
            st.code(rep_warm, language=None)
            st.markdown("**🅱️ 담백·센스 톤 (영수증 짧은 리뷰 추천)**")
            st.code(rep_short, language=None)

    with crm_right:
        render_section_banner(
            "2. 최대 50인 단체회식 맞춤 견적 · 좌석 안내문",
            badge="카톡·문자 즉시 전송",
            subtitle="전화로 회식 문의가 왔을 때 인원·예산만 넣으면 총무 전달용 안내문이 완성됩니다",
            accent="indigo",
        )
        with st.container(border=True):
            b2b_c1, b2b_c2 = st.columns(2)
            b2b_org = b2b_c1.text_input("단체 / 기업명", value="판교·미금 팀 회식", placeholder="예: OO기업 개발팀")
            b2b_dt = b2b_c2.text_input("희망 일시 메모", value="12월 중 평일 저녁 18:30", placeholder="예: 12/18(목) 19:00")

            b2b_c3, b2b_c4 = st.columns(2)
            b2b_hc = b2b_c3.number_input("예상 인원 (명)", min_value=4, max_value=55, value=20, step=1)
            b2b_budget = b2b_c4.number_input("1인당 예상 예산 (원)", min_value=25000, max_value=100000, value=40000, step=5000)

            proposal_txt = generate_b2b_group_proposal(
                headcount=b2b_hc,
                budget_per_person=b2b_budget,
                date_time_str=b2b_dt,
                org_name=b2b_org,
            )
            st.markdown("**📩 총무/간사 전달용 카톡·문자 안내문 (우측 상단 복사 아이콘 클릭)**")
            st.code(proposal_txt, language=None)

# ------------------------------------------------------------------------------
# [탭 4] 채널 실행 오퍼레이터 — 텔레그램 실행팩 발송 & 홈페이지 배너 원클릭 배포
# ------------------------------------------------------------------------------
with tab_ops:
    pack = st.session_state.get("mkt_current_pack", {})
    p_sig = st.session_state.get("mkt_pack_sig", "init")
    ops_left, ops_right = st.columns(2)

    with ops_left:
        render_section_banner(
            "1. 텔레그램 [이번 주 3분 복붙 실행팩] 발송",
            badge="현장 실행 자동화",
            subtitle="대표님 또는 매니저 스마트폰 텔레그램으로 이번 주 플레이스·당근 복붙 원고를 즉시 전송합니다",
            accent="blue",
        )
        with st.container(border=True):
            tg_target_mode = st.radio(
                "수신 대상 선택",
                ["대표 + 매니저 모두", "대표만", "매니저만"],
                horizontal=True,
                key="mkt_tg_target",
            )
            tg_msg_edit = st.text_area(
                "발송할 텔레그램 실행팩 본문 (수정 가능)",
                value=pack.get("tg_pack", ""),
                height=290,
                key=f"mkt_tg_msg_area_{p_sig}",
            )
            if st.button("📨 지금 텔레그램으로 실행팩 발송하기", type="primary", use_container_width=True):
                bot_token = str(app_cfg.get("telegram_bot_token", "")).strip()
                owner_ids = [x.strip() for x in re.split(r"[,;\s]+", str(app_cfg.get("telegram_chat_id", ""))) if x.strip()]
                mgr_ids = [x.strip() for x in re.split(r"[,;\s]+", str(app_cfg.get("manager_telegram_chat_id", ""))) if x.strip()]

                recipients = []
                if tg_target_mode in ("대표만", "대표 + 매니저 모두"):
                    recipients.extend(owner_ids)
                if tg_target_mode in ("매니저만", "대표 + 매니저 모두"):
                    recipients.extend(mgr_ids)
                recipients = list(dict.fromkeys(recipients))

                if not bot_token or not recipients:
                    st.error("환경설정 탭에 텔레그램 봇 토큰 또는 수신자 채팅 ID가 등록되어 있지 않습니다.")
                else:
                    sent_ok = 0
                    for cid in recipients:
                        try:
                            resp = requests.post(
                                f"https://api.telegram.org/bot{bot_token}/sendMessage",
                                json={"chat_id": cid, "text": tg_msg_edit[:4000]},
                                timeout=6,
                            )
                            if resp.status_code == 200:
                                sent_ok += 1
                        except Exception:
                            pass
                    if sent_ok > 0:
                        st.success(f"✅ 총 {sent_ok}곳의 텔레그램 채팅방으로 이번 주 마케팅 실행팩을 발송했습니다!")
                    else:
                        st.error("텔레그램 전송에 실패했습니다. 봇 토큰과 채팅 ID를 확인해 주세요.")

    with ops_right:
        render_section_banner(
            "2. 공식 홈페이지(bdgrill.kr) 상단 이벤트 배너 배포",
            badge="AEO · 웹 즉시반영",
            subtitle="현재 캠페인 혜택을 공식 홈페이지 최상단 공지 배너에 원클릭으로 게시합니다",
            accent="emerald",
        )
        with st.container(border=True):
            cur_hp_notice = app_cfg.get("hp_notice", "")
            st.caption(f"현재 적용 중인 배너: `{cur_hp_notice or '(비어 있음)'}`")
            new_hp_notice = st.text_input(
                "새로 게시할 상단 1줄 이벤트 배너 문구",
                value=pack.get("hp_banner", cur_hp_notice),
                key=f"mkt_hp_banner_in_{p_sig}",
            )
            st.caption("💡 비워두고 배포하면 상단 공지 배너가 깔끔하게 숨겨집니다.")

            if st.button("🌐 공식 홈페이지(bdgrill.kr) 상단 배너 즉시 반영", type="primary", use_container_width=True):
                with st.spinner("환경설정 저장 및 GitHub Pages(bdgrill.kr) 자동 배포 중..."):
                    upd_cfg = dict(app_cfg)
                    upd_cfg["hp_notice"] = new_hp_notice.strip()
                    save_store_settings(db_id, upd_cfg)

                    hp_menu_df = load_homepage_menu(db_id)
                    info_payload = {
                        "site_url": upd_cfg.get("hp_site_url", "https://bdgrill.kr/"),
                        "store_name": upd_cfg.get("store_title", selected_store),
                        "address": upd_cfg.get("store_address", "경기도 성남시 분당구 미금일로 74번길 13-3 1층"),
                        "phone": upd_cfg.get("store_phone", "031-713-0342"),
                        "weekday_hours": upd_cfg.get("hp_weekday_hours", "16:00 – 22:00"),
                        "weekend_hours": upd_cfg.get("hp_weekend_hours", "12:00 – 22:00"),
                        "break_time": upd_cfg.get("hp_break_time", "15:00 – 17:00"),
                        "notice": new_hp_notice.strip(),
                    }
                    gen_files = render_homepage_files(hp_menu_df, info_payload)
                    gh_token = upd_cfg.get("hp_github_token", "") or get_secret("GITHUB_TOKEN", "")
                    gh_repo = upd_cfg.get("hp_github_repo", "bdgrill-admin/store-salary-auto")
                    gh_branch = upd_cfg.get("hp_github_branch", "main")

                    ok, msg = push_files_to_github(
                        token=gh_token,
                        repo=gh_repo,
                        branch=gh_branch,
                        files_map={
                            "docs/index.html": gen_files["index.html"],
                            "docs/llms.txt": gen_files["llms.txt"],
                            "docs/sitemap.xml": gen_files["sitemap.xml"],
                        },
                    )
                st.cache_data.clear()
                if ok:
                    st.success(f"✅ 홈페이지 배너 배포 완료! ({msg})")
                else:
                    st.warning(f"시트에는 저장되었으나 GitHub 자동 배포에는 토큰 설정이 필요합니다: {msg} ('홈페이지관리' 메뉴 2번 탭 참고)")

# ------------------------------------------------------------------------------
# [탭 5] 구글 비즈니스 프로필(구글 지도) 공식 '소식(Posts) & 사진' 간헐적 자동화
# ------------------------------------------------------------------------------
with tab_gbp:
    pending_gbp = (
        df_gbp_queue[df_gbp_queue["상태"] == "대기"].copy()
        if (not df_gbp_queue.empty and "상태" in df_gbp_queue.columns)
        else pd.DataFrame()
    )
    render_section_banner(
        "1. 구글 비즈니스 프로필(구글 지도) 공식 소식 · 매장사진 간헐적 예약 큐 등록",
        badge=f"대기 {len(pending_gbp)}건 / 누적 {len(df_gbp_queue)}건",
        subtitle="계정 정지 위험이 전혀 없는 사장님 공식 Local Posts & Photos 기능으로 한·영 구글 지도 SEO 점수를 안전하게 끌어올립니다",
        accent="blue",
    )

    gbp_left, gbp_right = st.columns([1.35, 1.15])

    with gbp_left:
        with st.container(border=True):
            st.markdown("##### 📸 사진 일괄 업로드 & 간헐적 일정 편성")
            uploaded_photos = st.file_uploader(
                "업로드할 매장·고기·식사 사진 선택 (여러 장 동시 선택 가능 · JPG/PNG/WEBP)",
                type=["jpg", "jpeg", "png", "webp"],
                accept_multiple_files=True,
                key="gbp_multi_uploader",
            )
            use_stock_if_empty = st.checkbox(
                "파일 미선택 시 분당그릴 기본 고화질 사진 5종(원육·참숯·볶음밥·홀·외관)으로 큐 구성",
                value=not bool(uploaded_photos),
                key="gbp_use_stock_chk",
            )

            iv1, iv2, iv3 = st.columns(3)
            start_pub_dt = iv1.date_input("첫 발행 시작일", value=kst_now().date(), key="gbp_start_dt")
            min_gap_days = iv2.number_input("최소 간격 (일)", min_value=1, max_value=14, value=3, step=1, key="gbp_min_gap")
            max_gap_days = iv3.number_input("최대 간격 (일)", min_value=2, max_value=21, value=6, step=1, key="gbp_max_gap")

            topic_choices = ["🔄 8종 주제 자동 순환 배정 (추천)"] + [t["topic"] for t in GBP_TOPIC_TEMPLATES]
            sel_topic_mode = st.selectbox("소식 원고 주제 배정 방식", options=topic_choices, index=0, key="gbp_topic_mode")
            gbp_custom_note = st.text_input(
                "공통 추가 안내 문구 (선택)",
                placeholder="예: 12월 연말 6인 이상 사전예약 시 등뼈김치찌개+계란찜 무료 증정!",
                key="gbp_custom_note_in",
            )
            gbp_cta_url = st.text_input(
                "소식 하단 [예약하기] 버튼 연결 링크",
                value="https://m.place.naver.com/restaurant/1699124309/booking",
                key="gbp_cta_url_in",
            )

            if st.button("📅 간헐적 발행 큐에 일괄 등록하기 (한·영 SEO 원고 자동 생성)", type="primary", use_container_width=True):
                gh_token = app_cfg.get("hp_github_token", "") or get_secret("GITHUB_TOKEN", "")
                gh_repo = app_cfg.get("hp_github_repo", "bdgrill-admin/store-salary-auto")
                gh_branch = app_cfg.get("hp_github_branch", "main")
                site_url = app_cfg.get("hp_site_url", "https://bdgrill.kr/")

                photo_urls = []
                upload_warns = []
                with st.spinner("사진 최적화 및 간헐적 발행 일정을 생성 중입니다..."):
                    if uploaded_photos:
                        for uf in uploaded_photos:
                            ok_up, url_or_err = optimize_and_upload_gbp_photo_to_github(
                                raw_bytes=uf.getvalue(),
                                orig_filename=uf.name,
                                github_token=gh_token,
                                repo=gh_repo,
                                branch=gh_branch,
                                site_base_url=site_url,
                            )
                            if ok_up:
                                photo_urls.append(url_or_err)
                            else:
                                upload_warns.append(f"{uf.name}: {url_or_err}")
                                photo_urls.append(list(GBP_STOCK_PHOTOS.values())[len(photo_urls) % len(GBP_STOCK_PHOTOS)])
                    elif use_stock_if_empty:
                        photo_urls = list(GBP_STOCK_PHOTOS.values())

                    if not photo_urls:
                        st.warning("업로드할 사진을 선택하거나 기본 사진 사용 옵션을 체크해 주세요.")
                    else:
                        cur_d = start_pub_dt
                        base_offset = len(df_gbp_queue)
                        queue_items = []
                        lo_g = int(min(min_gap_days, max_gap_days))
                        hi_g = int(max(min_gap_days, max_gap_days))

                        for i, p_url in enumerate(photo_urls):
                            if i > 0:
                                cur_d = cur_d + datetime.timedelta(days=random.randint(lo_g, hi_g))
                            if sel_topic_mode.startswith("🔄"):
                                t_idx = (base_offset + i) % len(GBP_TOPIC_TEMPLATES)
                            else:
                                t_idx = topic_choices.index(sel_topic_mode) - 1
                            topic_lbl, post_txt = build_gbp_bilingual_post(t_idx, custom_note=gbp_custom_note)
                            queue_items.append({
                                "예정발행일": cur_d.strftime("%Y-%m-%d"),
                                "주제분류": topic_lbl,
                                "이미지URL": p_url,
                                "한영소식원고": post_txt,
                                "버튼링크": gbp_cta_url,
                            })

                        added_cnt = enqueue_gbp_posts(db_id, queue_items)
                        st.cache_data.clear()
                        warn_sfx = f" (참고: GitHub 토큰 미설정 등으로 기본 이미지 대체 {len(upload_warns)}건)" if upload_warns else ""
                        st.session_state["mkt_flash_msg"] = (
                            f"✅ 총 {added_cnt}건의 구글 비즈니스 공식 소식이 {lo_g}~{hi_g}일 간헐적 간격으로 예약 큐에 등록되었습니다!{warn_sfx}"
                        )
                        st.rerun()

    with gbp_right:
        with st.container(border=True):
            st.markdown("##### 👀 한·영 구글 지도 SEO 원고 미리보기")
            prev_idx = 0 if sel_topic_mode.startswith("🔄") else (topic_choices.index(sel_topic_mode) - 1)
            prev_topic, prev_body = build_gbp_bilingual_post(prev_idx, custom_note=gbp_custom_note)
            st.caption(f"주제 예시: **{prev_topic}** (판교·분당 내국인 + 구글맵 외국인 유저 동시 타겟)")
            st.code(prev_body, language=None)

        with st.expander("🔑 Google Business Profile 공식 API 무인 연동 설정 (선택)", expanded=False):
            st.caption(
                "구글 비즈니스 프로필 API 승인 완료 시 아래 인증값을 저장해 두면 `gbp_auto_poster.py` 및 즉시 발행 버튼이 **100% 무인으로 구글 지도에 직접 업로드**합니다. "
                "(미설정 시에는 안전한 **텔레그램 사진+원고 원클릭 전송 모드**로 작동합니다.)"
            )
            in_gbp_cid = st.text_input("Google OAuth Client ID", value=app_cfg.get("gbp_client_id", ""), key="cfg_gbp_cid")
            in_gbp_sec = st.text_input("Google OAuth Client Secret", value=app_cfg.get("gbp_client_secret", ""), type="password", key="cfg_gbp_sec")
            in_gbp_rtk = st.text_input("Google OAuth Refresh Token", value=app_cfg.get("gbp_refresh_token", ""), type="password", key="cfg_gbp_rtk")
            in_gbp_loc = st.text_input(
                "GBP Location Resource Name",
                value=app_cfg.get("gbp_location_name", ""),
                placeholder="예: accounts/123456789/locations/987654321",
                key="cfg_gbp_loc",
            )
            in_gbp_url = st.text_input(
                "구글 비즈니스 관리 페이지 바로가기 URL",
                value=app_cfg.get("gbp_manage_url", "https://business.google.com/locations"),
                key="cfg_gbp_murl",
            )
            if st.button("💾 구글 비즈니스 API 설정 저장", use_container_width=True, key="btn_save_gbp_cfg"):
                upd_c = dict(app_cfg)
                upd_c.update({
                    "gbp_client_id": in_gbp_cid.strip(),
                    "gbp_client_secret": in_gbp_sec.strip(),
                    "gbp_refresh_token": in_gbp_rtk.strip(),
                    "gbp_location_name": in_gbp_loc.strip(),
                    "gbp_manage_url": in_gbp_url.strip(),
                })
                save_store_settings(db_id, upd_c)
                st.cache_data.clear()
                st.success("구글 비즈니스 연동 설정이 저장되었습니다!")
                st.rerun()

    render_section_banner(
        "2. 구글 비즈니스 발행 대기 큐 현황 & 원클릭 즉시 실행",
        badge=f"대기 {len(pending_gbp)}건",
        subtitle="예정일이 도래한 소식을 공식 API로 즉시 발행하거나 대표님 텔레그램으로 사진+원고를 전송합니다",
        accent="emerald",
    )
    if df_gbp_queue.empty:
        st.info("아직 큐에 등록된 구글 비즈니스 소식이 없습니다. 위에서 사진을 올려 간헐적 발행 큐를 생성해 보세요.")
    else:
        if not pending_gbp.empty:
            next_item = pending_gbp.sort_values("예정발행일", ascending=True).iloc[0]
            has_gbp_api = bool(
                app_cfg.get("gbp_client_id", "").strip()
                and app_cfg.get("gbp_refresh_token", "").strip()
                and app_cfg.get("gbp_location_name", "").strip()
            )
            act1, act2 = st.columns(2)
            with act1:
                btn_api_lbl = (
                    f"🚀 대기 1순위 [{next_item['큐ID']} · {next_item['예정발행일']}] 공식 API 무인 업로드"
                    if has_gbp_api
                    else f"📨 대기 1순위 [{next_item['큐ID']} · {next_item['예정발행일']}] 사진+원고 텔레그램 발송"
                )
                if st.button(btn_api_lbl, type="primary", use_container_width=True, key="btn_run_next_gbp"):
                    with st.spinner("구글 비즈니스 소식 발행 처리 중..."):
                        if has_gbp_api:
                            ok_api, res_msg = publish_gbp_local_post_official_api(
                                client_id=app_cfg.get("gbp_client_id", ""),
                                client_secret=app_cfg.get("gbp_client_secret", ""),
                                refresh_token=app_cfg.get("gbp_refresh_token", ""),
                                location_resource_name=app_cfg.get("gbp_location_name", ""),
                                summary_text=str(next_item.get("한영소식원고", "")),
                                image_url=str(next_item.get("이미지URL", "")),
                                cta_url=str(next_item.get("버튼링크", "")),
                            )
                            if ok_api:
                                mark_gbp_queue_item(db_id, int(next_item["_sheet_row"]), "발행완료", res_msg)
                                st.cache_data.clear()
                                st.session_state["mkt_flash_msg"] = f"✅ [{next_item['큐ID']}] {res_msg}"
                                st.rerun()
                            else:
                                st.error(res_msg)
                        else:
                            bot_tk = str(app_cfg.get("telegram_bot_token", "")).strip()
                            owner_ids = [x.strip() for x in re.split(r"[,;\s]+", str(app_cfg.get("telegram_chat_id", ""))) if x.strip()]
                            sent_n = send_gbp_post_pack_to_telegram(
                                bot_token=bot_tk,
                                chat_ids=owner_ids,
                                summary_text=str(next_item.get("한영소식원고", "")),
                                image_url=str(next_item.get("이미지URL", "")),
                                gbp_manage_url=app_cfg.get("gbp_manage_url", "https://business.google.com/locations"),
                            )
                            if sent_n > 0:
                                now_hm = kst_now().strftime("%m/%d %H:%M")
                                mark_gbp_queue_item(db_id, int(next_item["_sheet_row"]), "발행완료", f"텔레그램 발송 완료 ({now_hm})")
                                st.cache_data.clear()
                                st.session_state["mkt_flash_msg"] = f"✅ [{next_item['큐ID']}] 사진과 한·영 원고를 대표님 텔레그램으로 발송하고 완료 처리했습니다!"
                                st.rerun()
                            else:
                                st.error("텔레그램 전송 실패: 환경설정 탭의 봇 토큰 및 채팅 ID를 확인해 주세요.")
            with act2:
                if st.button(f"✓ [{next_item['큐ID']}] 직접 업로드 완료로 상태 변경", use_container_width=True, key="btn_mark_done_gbp"):
                    now_hm = kst_now().strftime("%m/%d %H:%M")
                    mark_gbp_queue_item(db_id, int(next_item["_sheet_row"]), "발행완료", f"수동 완료 체크 ({now_hm})")
                    st.cache_data.clear()
                    st.session_state["mkt_flash_msg"] = f"✅ [{next_item['큐ID']}] 항목을 발행완료 처리했습니다."
                    st.rerun()

        q_cols = [c for c in ["큐ID", "예정발행일", "주제분류", "상태", "발행결과", "이미지URL", "한영소식원고"] if c in df_gbp_queue.columns]
        st.dataframe(
            df_gbp_queue[q_cols],
            use_container_width=True,
            hide_index=True,
            row_height=30,
            column_config={
                "이미지URL": st.column_config.LinkColumn("사진 링크"),
            },
        )

# ------------------------------------------------------------------------------
# [탭 6] 그로스 성과 애널리스트 — 월별 매출 회복 추이 & 캠페인 이력 관리
# ------------------------------------------------------------------------------
with tab_growth:
    render_section_banner(
        "1. 월별 매출 추이 vs 5,500만 원 회복 목표선 (그로스 애널리스트)",
        badge="실시간 매출시트 연동",
        subtitle="캠페인 집행에 따른 월별 매출 반등 흐름을 추적합니다",
        accent="indigo",
    )
    if df_sales.empty:
        st.info("매출관리 시트에서 불러온 월별 매출 데이터가 없습니다.")
    else:
        chart_df = df_sales.copy()
        chart_df["목표선(5,500만)"] = TARGET_SALES
        st.line_chart(
            chart_df.set_index("정산월")[["총매출", "목표선(5,500만)"]],
            height=260,
        )

    render_section_banner(
        "2. 등록된 마케팅 캠페인 이력 및 성과 메모 관리",
        badge=f"총 {len(df_campaigns)}건",
        subtitle="진행한 캠페인의 실제 현장 반응(예약 증가, 쿠폰 사용 팀 수 등)을 기록해 다음 기획에 반영합니다",
        accent="slate",
    )
    if df_campaigns.empty:
        st.info("아직 등록된 캠페인이 없습니다. [1. CMO 캠페인 기획] 탭에서 첫 캠페인을 등록해 보세요!")
    else:
        show_c_cols = [c for c in ["캠페인ID", "등록일자", "목표월", "캠페인명", "주력메뉴", "증정혜택", "상태", "성과메모"] if c in df_campaigns.columns]
        st.dataframe(
            df_campaigns.iloc[::-1][show_c_cols],
            use_container_width=True,
            hide_index=True,
            row_height=30,
        )

        with st.expander("✏️ 캠페인 상태 변경 / 현장 성과 메모 기록", expanded=False):
            c_records = df_campaigns.iloc[::-1].to_dict("records")
            c_labels = [f"[{r.get('캠페인ID', '')}] {r.get('캠페인명', '')} ({r.get('상태', '')})" for r in c_records]
            sel_c_idx = st.selectbox("관리할 캠페인 선택", options=range(len(c_labels)), format_func=lambda i: c_labels[i])
            target_c = c_records[sel_c_idx]
            status_opts = ["진행중", "완료", "보류"]
            cur_st_idx = status_opts.index(target_c.get("상태")) if target_c.get("상태") in status_opts else 0

            u1, u2 = st.columns([1.0, 2.5])
            new_st = u1.selectbox("상태 변경", options=status_opts, index=cur_st_idx, key="mkt_upd_st")
            new_mm = u2.text_input("현장 성과 메모 (예: 주말 예약 9팀 증가, 볶음밥 쿠폰 14건 사용)", value=str(target_c.get("성과메모", "")), key="mkt_upd_mm")
            if st.button("💾 캠페인 상태·성과 저장", type="primary"):
                with st.spinner("캠페인 성과 저장 중..."):
                    update_campaign_status_and_memo(db_id, int(target_c["_sheet_row"]), new_st, new_mm)
                st.cache_data.clear()
                st.session_state["mkt_flash_msg"] = f"✅ [{target_c.get('캠페인ID')}] 상태 및 성과 메모가 업데이트되었습니다."
                st.rerun()
