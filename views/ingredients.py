"""
================================================================================
[파일명] views/ingredients.py
[역할] 식자재(해담썬) 발주 · 입고 검수 · 거래원장 PDF 자동 대조 · 단가 감시 · 품목 마스터 관리
[주요 기능]
  1. 점장 모바일 전용 발주 링크(?order=매장명) 원클릭 복사 및 공유
  2. PC/모바일 원클릭 발주 작성 · 해담썬 문자 생성/전송 · 구글 시트 자동 기록
  3. 감열지 간이전표 대체 입고 검수(정상입고 / 수량차이 / 미입고 / 반품)
  4. 해담썬 거래원장 PDF 업로드 → 1원 오차 검증 파싱 · 단가 인상 경고 ·
     발주/입고 기록 교차 대조 · 월말정산 [식자재] 자동 반영
  5. 품목 마스터(주방 발주명 · 단위 · 기본수량 · 원장 매칭명) 직접 편집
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
from ui_styles import apply_base_theme, render_section_banner
from ingredients_utils import (
    DEFAULT_SUPPLIER,
    DEFAULT_SUPPLIER_PHONE,
    DEFAULT_SUPPLIER_CONTACT,
    CATEGORIES,
    MASTER_HEADERS,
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

apply_base_theme(max_width=1380)
st.markdown(
    """
    <style>
    .stButton button {
        white-space: nowrap !important;
        font-weight: 600 !important;
    }
    .ing-kpi-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 10px;
        margin: 0.35rem 0 0.9rem 0;
    }
    @media (max-width: 900px) {
        .ing-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    .ing-kpi-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 0.72rem 0.95rem;
    }
    .ing-kpi-lbl { font-size: 0.78rem; font-weight: 700; color: #64748B; }
    .ing-kpi-val { font-size: 1.32rem; font-weight: 800; color: #0F172A; margin-top: 2px; }
    .ing-kpi-sub { font-size: 0.74rem; color: #475569; margin-top: 2px; }
    </style>
    """,
    unsafe_allow_html=True,
)

STORES = load_all_stores()

h1, h2, h3 = st.columns([2.3, 1.0, 0.85], vertical_alignment="center")
with h1:
    st.markdown('<div class="app-title">▪&nbsp;&nbsp;식자재 발주 · 입고 · 원가감시</div>', unsafe_allow_html=True)
with h2:
    selected_store = st.selectbox(
        "매장 선택",
        list(STORES.keys()),
        index=0,
        label_visibility="collapsed",
        key="ing_store_sel",
    )
with h3:
    if st.button("새로고침", icon=":material/refresh:", width="stretch", key="ing_refresh_btn"):
        load_ingredients_bundle.clear()
        st.rerun()

store_cfg = STORES[selected_store]
db_id = store_cfg.get("db_id", "")
app_cfg = load_store_settings(db_id, selected_store)
active_mgr_pin = str(app_cfg.get("manager_pin") or store_cfg.get("manager_pin") or "0524").strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()
supplier_phone = str(app_cfg.get("haedamsun_phone") or DEFAULT_SUPPLIER_PHONE).strip()

# =========================================================================
# 1. 매니저 / 관리자 PIN 인증 (기존 주간스케줄·급여정산 세션과 연동)
# =========================================================================
is_unlocked = st.session_state.get("authenticated", False) or st.session_state.get("staff_mgr_unlocked", False)
if not is_unlocked:
    st.write("")
    _, c_mid, _ = st.columns([1.1, 1.4, 1.1])
    with c_mid:
        with st.container(border=True):
            st.markdown(f"#### 🔐 [{store_title}] 관리자 / 매니저 전용")
            st.caption("식자재 단가 · 원장 대조 · 품목 마스터 관리를 위해 비밀번호를 입력하세요.")
            with st.form(key=f"ing_pin_form_{selected_store}", border=False):
                pin = st.text_input("비밀번호", type="password", placeholder="비밀번호 입력", label_visibility="collapsed")
                if st.form_submit_button("잠금 해제", type="primary", width="stretch"):
                    if pin.strip() == active_mgr_pin:
                        st.session_state["staff_mgr_unlocked"] = True
                        st.rerun()
                    else:
                        st.error("비밀번호가 올바르지 않습니다.")
    st.stop()

# =========================================================================
# 2. 데이터 로드 + 점장 모바일 전용 발주 링크 배너
# =========================================================================
bundle = load_ingredients_bundle(db_id)
master_df = bundle["master"]
orders_df = bundle["orders"]
ledger_df = bundle["ledger"]

order_link = f"{APP_BASE_URL}?{urlencode({'order': selected_store})}"
with st.expander(f"📱 점장 모바일 전용 발주 링크 ({DEFAULT_SUPPLIER} · {supplier_phone})", expanded=False):
    st.caption("점장님 아이폰 사파리(또는 갤럭시 크롬)에서 아래 주소를 열고 [홈 화면에 추가] 해두시면 앱처럼 바로 발주·입고체크가 가능합니다.")
    st.code(order_link, language=None)

pending_cnt = int((orders_df["입고상태"] == "발주완료").sum()) if not orders_df.empty else 0
rcv_tab_lbl = f"📦 입고 검수 · 이력 ({pending_cnt}대기)" if pending_cnt > 0 else "📦 입고 검수 · 이력"

tab_ord, tab_rcv, tab_pdf, tab_master = st.tabs([
    "📝 발주 · 문자 생성",
    rcv_tab_lbl,
    "📄 원장 PDF 대조 · 단가 감시",
    "⚙️ 품목 마스터 · 거래처 설정",
])

# =========================================================================
# TAB 1: 발주 · 문자 생성
# =========================================================================
with tab_ord:
    render_section_banner(
        f"{DEFAULT_SUPPLIER} 원클릭 발주",
        badge=f"{DEFAULT_SUPPLIER_CONTACT} · {supplier_phone}",
        subtitle="평균 발주 주기 기반 자동 추천 · 1탭 담기 · 아이폰/갤럭시 문자앱 바로 전송",
        accent="emerald",
    )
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
# TAB 2: 입고 검수 · 발주 이력
# =========================================================================
with tab_rcv:
    render_section_banner(
        "간이전표 대체 · 스마트폰 입고 검수",
        badge="입고체크",
        subtitle="물건 도착 후 [전체 정상 입고] 또는 수량차이·미입고·반품 체크 시 월말 원장 대조에 자동 반영됩니다.",
        accent="blue",
    )
    render_receiving_panel(
        db_id=db_id,
        orders_df=orders_df,
        show_price=True,
        key_prefix=f"adm_rcv_{selected_store}",
    )

# =========================================================================
# TAB 3: 원장 PDF 대조 · 단가 감시 · 월말정산 연동
# =========================================================================
with tab_pdf:
    render_section_banner(
        "해담썬 거래원장 PDF 자동 파싱 · 단가 인상 감시",
        badge="1원 오차 검증",
        subtitle="매월 말 해담썬에서 받은 기간별매출처원장 PDF를 올리면 1원 오차 검증 후 단가 급등·발주 불일치를 자동 탐지합니다.",
        accent="indigo",
    )

    uploaded_pdf = st.file_uploader(
        "해담썬 기간별매출처원장 PDF 업로드",
        type=["pdf"],
        key=f"ing_pdf_up_{selected_store}",
        help="해담썬에서 발급한 거래원장 PDF를 그대로 드래그하여 올려주세요.",
    )

    if uploaded_pdf is not None:
        pdf_bytes = uploaded_pdf.getvalue()
        cache_sig = (uploaded_pdf.name, len(pdf_bytes))
        if st.session_state.get("ing_pdf_sig") != cache_sig:
            with st.spinner("거래원장 PDF 전체 페이지를 정밀 분석하는 중..."):
                try:
                    parsed = parse_haedamsun_pdf(pdf_bytes, supplier=DEFAULT_SUPPLIER)
                    st.session_state["ing_pdf_sig"] = cache_sig
                    st.session_state["ing_pdf_parsed"] = parsed
                except Exception as exc:
                    st.error(f"PDF 파싱 중 오류가 발생했습니다: {exc}")
                    st.session_state["ing_pdf_parsed"] = None

        parsed = st.session_state.get("ing_pdf_parsed")
        if parsed and not parsed["items_df"].empty:
            p_df = parsed["items_df"]
            m_df = parsed["monthly_df"]

            if parsed["verified"]:
                st.success(
                    f"PDF {parsed['page_count']}페이지 파싱 완료 ({parsed['period_start']} ~ {parsed['period_end']}) — "
                    f"총 {len(p_df):,}건 · 수량 {parsed['parsed_qty']:,}개 · 합계 {parsed['parsed_amt']:,}원 (PDF 누계 0원 일치 ✅)"
                )
            else:
                st.warning(
                    f"PDF {parsed['page_count']}페이지 파싱 완료 ({parsed['period_start']} ~ {parsed['period_end']}) — "
                    f"합계 {parsed['parsed_amt']:,}원 (수량차 {parsed['qty_diff']}, 금액차 {parsed['amt_diff']:,}원 — 원장 하단 누계 행 유무 확인)"
                )

            act1, act2 = st.columns([1.4, 1.4])
            with act1:
                if st.button(
                    "💾 원장 DB 저장 & 마스터 단가·주기 자동 갱신",
                    type="primary",
                    width="stretch",
                    key="ing_save_pdf_db",
                ):
                    with st.spinner("구글 시트 원장 DB 저장 및 마스터 단가 갱신 중..."):
                        res = upsert_ledger_rows(db_id, p_df, master_df, supplier=DEFAULT_SUPPLIER)
                    st.success(
                        f"저장 완료! 원장 {res['saved_rows']:,}건 반영(누적 {res['total_rows']:,}건) · "
                        f"품목 마스터 {res['updated_skus']}종 단가/주기 자동 갱신됨."
                    )
                    st.rerun()

            with act2:
                if not m_df.empty:
                    ym_opts = m_df["정산월"].tolist()
                    sel_sync_ym = st.selectbox(
                        "월말정산 연동 대상 월",
                        ym_opts,
                        index=len(ym_opts) - 1,
                        label_visibility="collapsed",
                        key="ing_sync_ym_sel",
                    )
                    row_m = m_df[m_df["정산월"] == sel_sync_ym].iloc[0]
                    if st.button(
                        f"🔗 {sel_sync_ym} ({int(row_m['매입액']):,}원) → 월말정산 [식자재] 반영",
                        width="stretch",
                        key="ing_sync_settle_btn",
                    ):
                        with st.spinner("월말정산 시트에 반영 중..."):
                            ym_done = sync_month_to_settlement(
                                db_id,
                                sel_sync_ym,
                                int(row_m["매입액"]),
                                int(row_m["배송일수"]),
                            )
                        st.success(f"월말정산 [{ym_done}] → '식자재' 항목에 {int(row_m['매입액']):,}원이 반영되었습니다!")

            # 업로드된 PDF 월별 집계 & 발주 교차 대조
            with st.expander("📊 업로드된 PDF 월별 매입 집계표", expanded=True):
                st.dataframe(
                    m_df,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "매입액": st.column_config.NumberColumn("매입액", format="%d원"),
                    },
                )

            rec_res = reconcile_orders_with_ledger(orders_df, p_df, master_df)
            if rec_res.get("has_overlap"):
                sm = rec_res["summary"]
                st.markdown(f"#### 🔍 매장 발주/입고 ↔ 원장 청구 교차 대조 ({rec_res['period']})")
                rc1, rc2, rc3 = st.columns(3)
                rc1.metric("일치 품목", f"{sm['ok_cnt']}건")
                rc2.metric("확인 필요(불일치/미발주)", f"{sm['diff_cnt']}건")
                rc3.metric("청구액 - 예상액", f"{sm['total_billed'] - sm['total_expected']:+,}원")
                st.dataframe(
                    rec_res["rows"],
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "예상금액": st.column_config.NumberColumn("예상금액", format="%d원"),
                        "원장청구액": st.column_config.NumberColumn("원장청구액", format="%d원"),
                        "차액": st.column_config.NumberColumn("차액", format="%+d원"),
                    },
                )
            else:
                st.caption("※ 현재 매장 발주 기록과 겹치는 날짜가 없어 원장 단독 분석으로 표시됩니다. 오늘부터 발주를 기록하면 다음 월말 PDF 업로드 시 자동 교차 대조됩니다.")

    # 저장된 누적 원장(또는 방금 올린 PDF) 기반 상시 분석 대시보드
    active_ledger = ledger_df
    if active_ledger.empty and st.session_state.get("ing_pdf_parsed"):
        active_ledger = st.session_state["ing_pdf_parsed"]["items_df"]

    if active_ledger is None or active_ledger.empty:
        st.info("저장된 거래원장 데이터가 아직 없습니다. 위에서 해담썬 거래원장 PDF를 업로드 후 [원장 DB 저장]을 눌러주세요.")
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
                    <div class="ing-kpi-lbl">누적 원장 매입액</div>
                    <div class="ing-kpi-val">{total_spend:,}원</div>
                    <div class="ing-kpi-sub">{matched_l['매입일자'].min()} ~ {matched_l['매입일자'].max()} ({total_days}일 배송)</div>
                </div>
                <div class="ing-kpi-card" style="border-left:4px solid #059669;">
                    <div class="ing-kpi-lbl">월 평균 매입액</div>
                    <div class="ing-kpi-val">{avg_monthly:,}원</div>
                    <div class="ing-kpi-sub">총 {m_cnt}개월 · 1회 평균 {int(total_spend / max(1, total_days)):,}원</div>
                </div>
                <div class="ing-kpi-card" style="border-left:4px solid #E11D48;">
                    <div class="ing-kpi-lbl">단가 인상 감지 품목</div>
                    <div class="ing-kpi-val">{hike_cnt}개</div>
                    <div class="ing-kpi-sub">직전 단가 대비 +3% 이상 상승</div>
                </div>
                <div class="ing-kpi-card" style="border-left:4px solid #D97706;">
                    <div class="ing-kpi-lbl">반품 차감 누계</div>
                    <div class="ing-kpi-val">{ret_sum:,}원</div>
                    <div class="ing-kpi-sub">총 {len(returns_df)}건 반품 처리</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # 1) 월별 매입 추이 차트
        st.markdown("#### 📈 월별 해담썬 매입 추이")
        m_chart = matched_l.groupby("정산월", as_index=False)["금액"].sum().sort_values("정산월")
        m_chart = m_chart.set_index("정산월")
        st.bar_chart(m_chart["금액"], height=240)

        # 2) 단가 인상 감시 보드
        st.markdown("#### 🚨 단가 인상 · 변동 감시 보드")
        if alerts_df.empty:
            st.success("직전 대비 ±3% 이상 단가 변동 품목이 없습니다.")
        else:
            af1, af2 = st.columns([1.4, 1.4])
            with af1:
                alert_mode = st.segmented_control(
                    "변동 유형",
                    options=["🔺 인상 품목만", "전체 변동", "🧴 공산품·양념 인상만"],
                    default="🔺 인상 품목만",
                    label_visibility="collapsed",
                    key="ing_alert_mode",
                ) or "🔺 인상 품목만"
            with af2:
                min_ord_cnt = st.slider("최소 발주 횟수", min_value=2, max_value=15, value=3, key="ing_alert_min_cnt")

            view_a = alerts_df[alerts_df["발주횟수"] >= min_ord_cnt].copy()
            if alert_mode == "🔺 인상 품목만":
                view_a = view_a[view_a["변동률(%)"] > 0]
            elif alert_mode == "🧴 공산품·양념 인상만":
                view_a = view_a[(view_a["변동률(%)"] > 0) & (view_a["카테고리"] != "신선·채소")]

            st.dataframe(
                view_a[["상태", "발주명", "카테고리", "직전단가", "최근단가", "변동액", "변동률(%)", "최근일자", "발주횟수", "누적매입액"]],
                hide_index=True,
                width="stretch",
                column_config={
                    "직전단가": st.column_config.NumberColumn("직전단가", format="%d원"),
                    "최근단가": st.column_config.NumberColumn("최근단가", format="%d원"),
                    "변동액": st.column_config.NumberColumn("변동액", format="%+d원"),
                    "변동률(%)": st.column_config.NumberColumn("변동률", format="%+.1f%%"),
                    "누적매입액": st.column_config.NumberColumn("누적매입액", format="%d원"),
                },
            )

        # 3) 품목별 단가 추이 상세 조회
        st.markdown("#### 🔎 품목별 단가 변동 추이 조회")
        pos_l = matched_l[(matched_l["수량"] > 0) & (matched_l["단가"] > 0)].copy()
        sku_opts = (
            pos_l.groupby("발주명")["금액"].sum().sort_values(ascending=False).index.tolist()
        )
        sku_opts = [s for s in sku_opts if s != "(미등록)"]
        if sku_opts:
            sel_sku = st.selectbox("품목 선택", sku_opts, index=0, key="ing_sku_trend_sel")
            sub_sku = pos_l[pos_l["발주명"] == sel_sku].sort_values("매입일자")
            c_ch, c_tb = st.columns([1.4, 1.0])
            with c_ch:
                trend = sub_sku.groupby("매입일자")["단가"].last()
                st.line_chart(trend, height=230)
            with c_tb:
                st.dataframe(
                    sub_sku[["매입일자", "수량", "단가", "금액"]].sort_values("매입일자", ascending=False).head(15),
                    hide_index=True,
                    width="stretch",
                    height=230,
                    column_config={
                        "단가": st.column_config.NumberColumn("단가", format="%d원"),
                        "금액": st.column_config.NumberColumn("금액", format="%d원"),
                    },
                )

# =========================================================================
# TAB 4: 품목 마스터 · 거래처 설정
# =========================================================================
with tab_master:
    render_section_banner(
        "거래처 번호 및 품목 마스터 관리",
        badge="89종 마스터",
        subtitle="주방 화이트보드 명칭(발주명)·발주단위·기본수량을 수정하면 점장 모바일 발주 화면에 즉시 반영됩니다.",
        accent="slate",
    )

    # 해담썬 발주 문자 번호 설정
    with st.container(border=True):
        p1, p2 = st.columns([2.2, 1.0], vertical_alignment="bottom")
        with p1:
            new_phone = st.text_input(
                f"{DEFAULT_SUPPLIER} 발주 문자 수신 번호 ({DEFAULT_SUPPLIER_CONTACT} 담당자)",
                value=supplier_phone,
                placeholder="010-3299-9461",
                key="ing_supplier_phone_in",
            )
        with p2:
            if st.button("번호 저장", width="stretch", key="ing_save_phone_btn"):
                clean_p = new_phone.strip() or DEFAULT_SUPPLIER_PHONE
                update_store_setting_keys(db_id, {"haedamsun_phone": clean_p}, selected_store)
                st.success(f"발주 수신 번호가 '{clean_p}'(으)로 저장되었습니다.")
                st.rerun()

    st.caption("행을 추가하거나 발주명·단위·기본수량·사용여부를 직접 수정한 뒤 아래 [품목 마스터 저장]을 눌러주세요.")
    edited_master = st.data_editor(
        master_df,
        num_rows="dynamic",
        hide_index=True,
        width="stretch",
        height=520,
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
            "원장품목명": st.column_config.TextColumn("원장 매칭명(| 구분)", width="large"),
            "연간발주횟수": st.column_config.NumberColumn("연횟수", min_value=0, step=1, width="small"),
            "메모": st.column_config.TextColumn("메모", width="medium"),
            "사용여부": st.column_config.CheckboxColumn("사용", default=True, width="small"),
        },
    )

    m_btn1, m_btn2 = st.columns([2.0, 1.0])
    with m_btn1:
        if st.button("💾 품목 마스터 저장", type="primary", width="stretch", key="ing_save_master_btn"):
            # 빈 품목코드 자동 채번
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
            with st.spinner("품목 마스터 저장 중..."):
                save_master_df(db_id, save_df)
            st.success(f"품목 마스터({len(save_df)}종)가 구글 시트에 저장되었습니다.")
            st.rerun()
    with m_btn2:
        if st.button("🔄 해담썬 기본 89종 초기화", width="stretch", key="ing_reset_master_btn"):
            with st.spinner("기본 마스터로 초기화 중..."):
                save_master_df(db_id, get_default_master_df())
            st.success("해담썬 기본 89종 마스터로 복원되었습니다.")
            st.rerun()
