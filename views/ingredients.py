"""
================================================================================
[파일명] views/ingredients.py
[역할] 식자재(해담썬) 초간편 발주 · 입고 확인 · 월말 원장 PDF 대조/단가감시 · 마스터 관리
================================================================================
"""

from urllib.parse import urlencode
import pandas as pd
import streamlit as st

from store_registry import (
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
)
from ui_styles import apply_base_theme
from ingredients_utils import (
    DEFAULT_SUPPLIER,
    DEFAULT_SUPPLIER_PHONE,
    DEFAULT_SUPPLIER_CONTACT,
    CATEGORIES,
    get_default_master_df,
    load_ingredients_bundle,
    save_master_df,
    parse_haedamsun_pdf,
    match_ledger_to_master,
    detect_price_changes,
    reconcile_orders_with_ledger,
    upsert_ledger_rows,
    sync_month_to_settlement,
)
from ingredients_ui import render_order_composer, render_receiving_panel

APP_BASE_URL = "https://store-salary-auto-5xqyisbltbombukh3zltva.streamlit.app/"

apply_base_theme(max_width=1320)
st.markdown(
    """
    <style>
    .block-container, div[data-testid="stMainBlockContainer"] {
        padding-top: 1.4rem !important;
    }
    .stButton button {
        white-space: nowrap !important;
        font-weight: 600 !important;
    }
    .ing-kpi-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 8px;
        margin: 0.25rem 0 0.75rem 0;
    }
    @media (max-width: 900px) {
        .ing-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .ing-kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 0.62rem 0.85rem;
    }
    .ing-kpi-lbl { font-size: 0.76rem; font-weight: 700; color: #64748B; }
    .ing-kpi-val { font-size: 1.24rem; font-weight: 800; color: #0F172A; margin-top: 2px; }
    .ing-kpi-sub { font-size: 0.72rem; color: #475569; margin-top: 1px; }
    </style>
    """,
    unsafe_allow_html=True,
)

STORES = load_all_stores()

h1, h2, h3, h4 = st.columns([2.2, 0.9, 1.1, 0.7], vertical_alignment="center")
with h1:
    st.markdown('<div class="app-title">▪&nbsp;&nbsp;식자재 발주 · 입고</div>', unsafe_allow_html=True)
with h2:
    selected_store = st.selectbox(
        "매장",
        list(STORES.keys()),
        index=0,
        label_visibility="collapsed",
        key="ing_store_sel",
    )
with h3:
    order_link = f"{APP_BASE_URL}?{urlencode({'order': selected_store})}"
    with st.popover("점장 모바일 링크", width="stretch"):
        st.caption("점장님 아이폰 사파리에서 열어 [홈 화면에 추가] 하세요.")
        st.code(order_link, language=None)
with h4:
    if st.button("새로고침", width="stretch", key="ing_refresh_btn"):
        load_ingredients_bundle.clear()
        st.rerun()

store_cfg = STORES[selected_store]
db_id = store_cfg.get("db_id", "")
app_cfg = load_store_settings(db_id, selected_store)
active_mgr_pin = str(app_cfg.get("manager_pin") or store_cfg.get("manager_pin") or "0524").strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()
supplier_phone = str(app_cfg.get("haedamsun_phone") or DEFAULT_SUPPLIER_PHONE).strip()

# PIN 인증
is_unlocked = st.session_state.get("authenticated", False) or st.session_state.get("staff_mgr_unlocked", False)
if not is_unlocked:
    st.write("")
    _, c_mid, _ = st.columns([1.1, 1.4, 1.1])
    with c_mid:
        with st.container(border=True):
            st.markdown(f"#### [{store_title}] 관리자 / 매니저 전용")
            with st.form(key=f"ing_pin_form_{selected_store}", border=False):
                pin = st.text_input("비밀번호", type="password", placeholder="비밀번호 입력", label_visibility="collapsed")
                if st.form_submit_button("잠금 해제", type="primary", width="stretch"):
                    if pin.strip() == active_mgr_pin:
                        st.session_state["staff_mgr_unlocked"] = True
                        st.rerun()
                    else:
                        st.error("비밀번호가 올바르지 않습니다.")
    st.stop()

bundle = load_ingredients_bundle(db_id)
master_df = bundle["master"]
orders_df = bundle["orders"]
ledger_df = bundle["ledger"]

pending_cnt = int((orders_df["입고상태"] == "발주완료").sum()) if not orders_df.empty else 0
rcv_tab_lbl = f"입고 확인 ({pending_cnt})" if pending_cnt > 0 else "입고 확인"

tab_ord, tab_rcv, tab_pdf, tab_master = st.tabs([
    "발주하기",
    rcv_tab_lbl,
    "원장 대조 · 단가 감시",
    "품목 · 번호 관리",
])

# =========================================================================
# TAB 1: 초간편 발주 (점장 화면과 동일한 1화면 타일 키패드 + 예상금액 표시)
# =========================================================================
with tab_ord:
    render_order_composer(
        db_id=db_id,
        store_title=store_title,
        master_df=master_df,
        orders_df=orders_df,
        app_cfg=app_cfg,
        supplier_phone=supplier_phone,
        show_price=True,
        key_prefix=f"adm_ord_{selected_store}",
        default_notify_telegram=False,
    )

# =========================================================================
# TAB 2: 1초 입고 확인
# =========================================================================
with tab_rcv:
    render_receiving_panel(
        db_id=db_id,
        orders_df=orders_df,
        master_df=master_df,
        ledger_df=ledger_df,
        show_price=True,
        key_prefix=f"adm_rcv_{selected_store}",
    )

# =========================================================================
# TAB 3: 월말 원장 PDF 대조 · 단가 감시 (핵심 요약 먼저, 업로더는 깔끔하게)
# =========================================================================
with tab_pdf:
    # 1) 월말 PDF 업로더 (필요할 때만 바로 드래그)
    with st.expander("월말 해담썬 거래원장 PDF 올리기 (자동 대조 · 월말정산 반영)", expanded=ledger_df.empty):
        uploaded_pdf = st.file_uploader(
            "해담썬 기간별매출처원장 PDF",
            type=["pdf"],
            label_visibility="collapsed",
            key=f"ing_pdf_up_{selected_store}",
        )
        if uploaded_pdf is not None:
            pdf_bytes = uploaded_pdf.getvalue()
            cache_sig = (uploaded_pdf.name, len(pdf_bytes))
            if st.session_state.get("ing_pdf_sig") != cache_sig:
                with st.spinner("원장 PDF 파싱 중..."):
                    try:
                        parsed = parse_haedamsun_pdf(pdf_bytes, supplier=DEFAULT_SUPPLIER)
                        st.session_state["ing_pdf_sig"] = cache_sig
                        st.session_state["ing_pdf_parsed"] = parsed
                    except Exception as exc:
                        st.error(f"PDF 파싱 오류: {exc}")
                        st.session_state["ing_pdf_parsed"] = None

            parsed = st.session_state.get("ing_pdf_parsed")
            if parsed and not parsed["items_df"].empty:
                p_df = parsed["items_df"]
                m_df = parsed["monthly_df"]
                badge = "0원 일치" if parsed["verified"] else f"차액 {parsed['amt_diff']:,}원"
                st.success(
                    f"{parsed['period_start']} ~ {parsed['period_end']} · "
                    f"{len(p_df):,}건 · **{parsed['parsed_amt']:,}원** ({badge})"
                )

                b1, b2, b3 = st.columns([1.4, 0.8, 1.3], vertical_alignment="center")
                with b1:
                    if st.button("원장 저장 & 단가 갱신", type="primary", width="stretch", key="ing_save_pdf_db"):
                        with st.spinner("저장 중..."):
                            res = upsert_ledger_rows(db_id, p_df, master_df, supplier=DEFAULT_SUPPLIER)
                        st.success(f"저장 완료 ({res['saved_rows']:,}건 반영 · 마스터 {res['updated_skus']}종 갱신)")
                        st.rerun()
                with b2:
                    ym_opts = m_df["정산월"].tolist() if not m_df.empty else []
                    sel_sync_ym = st.selectbox(
                        "반영월", ym_opts, index=max(0, len(ym_opts) - 1),
                        label_visibility="collapsed", key="ing_sync_ym_sel",
                    ) if ym_opts else ""
                with b3:
                    if sel_sync_ym:
                        row_m = m_df[m_df["정산월"] == sel_sync_ym].iloc[0]
                        if st.button(
                            f"{sel_sync_ym} 월말정산 반영",
                            width="stretch",
                            key="ing_sync_settle_btn",
                        ):
                            ym_done = sync_month_to_settlement(
                                db_id, sel_sync_ym, int(row_m["매입액"]), int(row_m["배송일수"])
                            )
                            st.success(f"월말정산 [{ym_done}] 식자재({int(row_m['매입액']):,}원) 반영 완료!")

                rec_res = reconcile_orders_with_ledger(orders_df, p_df, master_df)
                if rec_res.get("has_overlap"):
                    sm = rec_res["summary"]
                    st.markdown(f"**매장 발주 ↔ 원장 청구 대조 ({rec_res['period']})** — 일치 {sm['ok_cnt']}건 / 확인필요 {sm['diff_cnt']}건")
                    st.dataframe(
                        rec_res["rows"],
                        hide_index=True,
                        width="stretch",
                        column_config={
                            "예상금액": st.column_config.NumberColumn("예상액", format="%d원"),
                            "원장청구액": st.column_config.NumberColumn("청구액", format="%d원"),
                            "차액": st.column_config.NumberColumn("차액", format="%+d원"),
                        },
                    )

    # 2) 상시 핵심 지표 + 단가 인상 감시
    active_ledger = ledger_df
    if active_ledger.empty and st.session_state.get("ing_pdf_parsed"):
        active_ledger = st.session_state["ing_pdf_parsed"]["items_df"]

    if active_ledger is None or active_ledger.empty:
        st.info("위에서 해담썬 거래원장 PDF를 올리면 월별 매입과 단가 인상 품목이 자동 분석됩니다.")
    else:
        matched_l = match_ledger_to_master(active_ledger, master_df)
        total_spend = int(matched_l["금액"].sum())
        total_days = int(matched_l["매입일자"].nunique())
        m_cnt = max(1, int(matched_l["정산월"].nunique()))
        avg_monthly = int(total_spend / m_cnt)
        returns_df = matched_l[(matched_l["수량"] < 0) | (matched_l["금액"] < 0)]
        ret_sum = int(returns_df["금액"].sum()) if not returns_df.empty else 0
        alerts_df = detect_price_changes(active_ledger, master_df, min_pct=3.0)
        hike_cnt = int((alerts_df["변동률(%)"] > 0).sum()) if not alerts_df.empty else 0

        st.markdown(
            f"""
            <div class="ing-kpi-grid">
                <div class="ing-kpi-card" style="border-left:4px solid #4F46E5;">
                    <div class="ing-kpi-lbl">누적 매입액</div>
                    <div class="ing-kpi-val">{total_spend:,}원</div>
                    <div class="ing-kpi-sub">{total_days}일 배송 ({matched_l['매입일자'].min()}~{matched_l['매입일자'].max()})</div>
                </div>
                <div class="ing-kpi-card" style="border-left:4px solid #059669;">
                    <div class="ing-kpi-lbl">월 평균 매입</div>
                    <div class="ing-kpi-val">{avg_monthly:,}원</div>
                    <div class="ing-kpi-sub">1회 평균 {int(total_spend / max(1, total_days)):,}원</div>
                </div>
                <div class="ing-kpi-card" style="border-left:4px solid #E11D48;">
                    <div class="ing-kpi-lbl">단가 인상 품목</div>
                    <div class="ing-kpi-val">{hike_cnt}개</div>
                    <div class="ing-kpi-sub">직전 대비 +3% 이상</div>
                </div>
                <div class="ing-kpi-card" style="border-left:4px solid #D97706;">
                    <div class="ing-kpi-lbl">반품 누계</div>
                    <div class="ing-kpi-val">{ret_sum:,}원</div>
                    <div class="ing-kpi-sub">{len(returns_df)}건 차감</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # 단가 인상 감시표 (가장 중요하므로 맨 위!)
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            st.markdown("#### 단가 인상 감시")
            alert_mode = st.segmented_control(
                "유형",
                options=["공산품·양념 인상", "전체 인상", "전체 변동"],
                default="공산품·양념 인상",
                label_visibility="collapsed",
                key="ing_alert_mode",
            ) or "공산품·양념 인상"

        if not alerts_df.empty:
            view_a = alerts_df[alerts_df["발주횟수"] >= 3].copy()
            if alert_mode == "공산품·양념 인상":
                view_a = view_a[(view_a["변동률(%)"] > 0) & (view_a["카테고리"] != "신선·채소")]
            elif alert_mode == "전체 인상":
                view_a = view_a[view_a["변동률(%)"] > 0]
            st.dataframe(
                view_a[["발주명", "카테고리", "직전단가", "최근단가", "변동률(%)", "최근일자", "발주횟수"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "직전단가": st.column_config.NumberColumn("직전", format="%d원"),
                    "최근단가": st.column_config.NumberColumn("최근", format="%d원"),
                    "변동률(%)": st.column_config.NumberColumn("변동률", format="%+.1f%%"),
                },
            )

        # 월별 추이 + 품목별 가격 그래프 (가로 2단으로 컴팩트하게!)
        ch1, ch2 = st.columns([1.0, 1.0])
        with ch1:
            st.markdown("#### 월별 매입 추이")
            m_chart = matched_l.groupby("정산월", as_index=False)["금액"].sum().sort_values("정산월").set_index("정산월")
            st.bar_chart(m_chart["금액"], height=230)
        with ch2:
            st.markdown("#### 품목별 단가 추이")
            pos_l = matched_l[(matched_l["수량"] > 0) & (matched_l["단가"] > 0)].copy()
            sku_opts = [
                s for s in pos_l.groupby("발주명")["금액"].sum().sort_values(ascending=False).index.tolist()
                if s != "(미등록)"
            ]
            if sku_opts:
                sel_sku = st.selectbox("품목", sku_opts, index=0, label_visibility="collapsed", key="ing_sku_trend_sel")
                sub_sku = pos_l[pos_l["발주명"] == sel_sku].sort_values("매입일자")
                st.line_chart(sub_sku.groupby("매입일자")["단가"].last(), height=188)

# =========================================================================
# TAB 4: 품목 · 번호 관리 (간단 편집)
# =========================================================================
with tab_master:
    with st.container(horizontal=True, vertical_alignment="bottom"):
        new_phone = st.text_input(
            f"{DEFAULT_SUPPLIER} 문자 수신번호 ({DEFAULT_SUPPLIER_CONTACT})",
            value=supplier_phone,
            key="ing_supplier_phone_in",
        )
        if st.button("번호 저장", key="ing_save_phone_btn", width="content"):
            clean_p = new_phone.strip() or DEFAULT_SUPPLIER_PHONE
            update_store_setting_keys(db_id, {"haedamsun_phone": clean_p}, selected_store)
            st.success(f"'{clean_p}' 저장 완료")
            st.rerun()

    edited_master = st.data_editor(
        master_df,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        height=460,
        key=f"ing_master_editor_{selected_store}",
        column_config={
            "거래처": st.column_config.TextColumn("거래처", default=DEFAULT_SUPPLIER, width="small"),
            "품목코드": st.column_config.TextColumn("코드", width="small"),
            "발주명": st.column_config.TextColumn("발주명(문자표기)", required=True),
            "발주단위": st.column_config.TextColumn("단위", default="개", width="small"),
            "카테고리": st.column_config.SelectboxColumn("카테고리", options=CATEGORIES, default=CATEGORIES[0]),
            "기본수량": st.column_config.NumberColumn("기본수량", min_value=1, step=1, default=1, width="small"),
            "평균주기일": st.column_config.NumberColumn("주기(일)", min_value=0.0, step=0.5, format="%.1f", width="small"),
            "최근단가": st.column_config.NumberColumn("최근단가", min_value=0, step=100, format="%d원", width="small"),
            "직전단가": st.column_config.NumberColumn("직전단가", min_value=0, step=100, format="%d원", width="small"),
            "최근발주일": st.column_config.TextColumn("최근발주일", width="small"),
            "원장품목명": st.column_config.TextColumn("원장 매칭명", width="medium"),
            "연간발주횟수": st.column_config.NumberColumn("연횟수", min_value=0, step=1, width="small"),
            "메모": st.column_config.TextColumn("메모", width="small"),
            "사용여부": st.column_config.CheckboxColumn("사용", default=True, width="small"),
        },
    )

    m1, m2 = st.columns([2.2, 1.0])
    with m1:
        if st.button("품목 마스터 저장", type="primary", width="stretch", key="ing_save_master_btn"):
            save_df = edited_master.copy()
            existing_codes = set(save_df["품목코드"].fillna("").astype(str).str.strip().tolist())
            next_num = 100
            for idx, r in save_df.iterrows():
                if not str(r.get("거래처", "")).strip():
                    save_df.at[idx, "거래처"] = DEFAULT_SUPPLIER
                if not str(r.get("품목코드", "")).strip():
                    while f"HD{next_num:03d}" in existing_codes:
                        next_num += 1
                    new_c = f"HD{next_num:03d}"
                    save_df.at[idx, "품목코드"] = new_c
                    existing_codes.add(new_c)
            with st.spinner("저장 중..."):
                save_master_df(db_id, save_df)
            st.success(f"품목 마스터({len(save_df)}종) 저장 완료!")
            st.rerun()
    with m2:
        if st.button("기본 89종 복원", width="stretch", key="ing_reset_master_btn"):
            save_master_df(db_id, get_default_master_df())
            st.success("기본 89종 마스터 복원 완료!")
            st.rerun()
