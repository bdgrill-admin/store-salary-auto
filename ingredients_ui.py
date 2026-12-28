"""
================================================================================
[파일명] ingredients_ui.py
[역할] 월말정산 내 '식자재 원장 · 단가' 탭 전용 UI 모듈
       - 발주는 텔레그램 봇(화이트보드 사진 -> 솔라피 MMS)이 전담하고,
         웹앱에서는 대표님 전용 월말 원장 PDF 대조 · 단가 감시 · 월말정산 자동 반영 ·
         텔레그램 발주/입고 이력 조회(삭제) · 봇용 89종 품목 마스터 관리만 깔끔하게 제공
================================================================================
"""

import pandas as pd
import streamlit as st

from store_registry import load_store_settings, update_store_setting_keys
from ui_styles import format_kr_phone
from ingredients_utils import (
    DEFAULT_SUPPLIER,
    DEFAULT_SUPPLIER_PHONE,
    DEFAULT_SUPPLIER_CONTACT,
    CATEGORIES,
    get_default_master_df,
    load_ingredients_bundle,
    save_master_df,
    delete_order_rows,
    parse_haedamsun_pdf,
    match_ledger_to_master,
    detect_price_changes,
    reconcile_orders_with_ledger,
    upsert_ledger_rows,
    sync_month_to_settlement,
)


def render_ingredients_settlement_tab(db_id: str, store_name: str):
    """월말정산 5번째 탭('식자재 원장 · 단가') 본문을 렌더링합니다."""
    if not db_id:
        st.info("매장 DB 시트가 연결되어 있지 않습니다.")
        return

    app_cfg = load_store_settings(db_id, store_name)
    supplier_contact = str(app_cfg.get("haedamsun_contact") or DEFAULT_SUPPLIER_CONTACT).strip()
    supplier_phone = str(app_cfg.get("haedamsun_phone") or DEFAULT_SUPPLIER_PHONE).strip()

    bundle = load_ingredients_bundle(db_id)
    master_df = bundle["master"]
    orders_df = bundle["orders"]
    ledger_df = bundle["ledger"]

    # ------------------------------------------------------------------
    # 1. 월말 식자재 거래원장 PDF 업로드 · 교차 대조 · 월말정산 반영
    # ------------------------------------------------------------------
    with st.expander("월말 식자재 거래원장 PDF 올리기 (자동 대조 · 월말정산 반영)", expanded=ledger_df.empty):
        uploaded_pdf = st.file_uploader(
            "식자재 기간별매출처원장 PDF",
            type=["pdf"],
            label_visibility="collapsed",
            key=f"st_ing_pdf_up_{store_name}",
        )
        if uploaded_pdf is not None:
            pdf_bytes = uploaded_pdf.getvalue()
            cache_sig = (uploaded_pdf.name, len(pdf_bytes))
            if st.session_state.get("st_ing_pdf_sig") != cache_sig:
                with st.spinner("거래원장 PDF 파싱 중..."):
                    try:
                        parsed = parse_haedamsun_pdf(pdf_bytes, supplier=DEFAULT_SUPPLIER)
                        st.session_state["st_ing_pdf_sig"] = cache_sig
                        st.session_state["st_ing_pdf_parsed"] = parsed
                    except Exception as exc:
                        st.error(f"PDF 파싱 오류: {exc}")
                        st.session_state["st_ing_pdf_parsed"] = None

            parsed = st.session_state.get("st_ing_pdf_parsed")
            if parsed and not parsed["items_df"].empty:
                p_df = parsed["items_df"]
                m_df = parsed["monthly_df"]
                badge = "0원 일치" if parsed["verified"] else f"차액 {parsed['amt_diff']:,}원"
                st.success(
                    f"{parsed['period_start']} ~ {parsed['period_end']} · "
                    f"{len(p_df):,}건 · **{parsed['parsed_amt']:,}원** ({badge})"
                )

                b1, b2, b3 = st.columns([1.3, 0.8, 1.3], vertical_alignment="center")
                with b1:
                    if st.button("원장 DB 저장 & 단가 갱신", type="primary", width="stretch", key="st_ing_save_pdf"):
                        with st.spinner("구글 시트 저장 중..."):
                            res = upsert_ledger_rows(db_id, p_df, master_df, supplier=DEFAULT_SUPPLIER)
                        st.success(f"저장 완료 ({res['saved_rows']:,}건 반영 · 마스터 {res['updated_skus']}종 갱신)")
                        st.rerun()
                with b2:
                    ym_opts = m_df["정산월"].tolist() if not m_df.empty else []
                    sel_sync_ym = (
                        st.selectbox(
                            "반영월",
                            ym_opts,
                            index=max(0, len(ym_opts) - 1),
                            label_visibility="collapsed",
                            key="st_ing_sync_ym",
                        )
                        if ym_opts
                        else ""
                    )
                with b3:
                    if sel_sync_ym:
                        row_m = m_df[m_df["정산월"] == sel_sync_ym].iloc[0]
                        if st.button(
                            f"{sel_sync_ym} 월말정산 [식자재] 반영",
                            width="stretch",
                            key="st_ing_sync_btn",
                        ):
                            ym_done = sync_month_to_settlement(
                                db_id, sel_sync_ym, int(row_m["매입액"]), int(row_m["배송일수"])
                            )
                            st.session_state["settle_loaded_sig"] = ""
                            st.success(f"월말정산 [{ym_done}] 식자재({int(row_m['매입액']):,}원) 반영 완료!")
                            st.rerun()

                # 텔레그램 발주·입고 변동 기록과 원장 청구서 자동 대조
                rec_res = reconcile_orders_with_ledger(orders_df, p_df, master_df)
                if rec_res.get("has_overlap"):
                    sm = rec_res["summary"]
                    st.markdown(
                        f"**발주·입고 기록 ↔ 원장 청구 대조 ({rec_res['period']})** — "
                        f"일치 {sm['ok_cnt']}건 / 확인필요 {sm['diff_cnt']}건"
                    )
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

    # ------------------------------------------------------------------
    # 2. 누적 원장 핵심 지표 · 단가 인상 감시 · 월별/품목별 차트
    # ------------------------------------------------------------------
    active_ledger = ledger_df
    if active_ledger.empty and st.session_state.get("st_ing_pdf_parsed"):
        active_ledger = st.session_state["st_ing_pdf_parsed"]["items_df"]

    if active_ledger is None or active_ledger.empty:
        st.info("저장된 식자재 원장이 없습니다. 위에서 거래원장 PDF를 업로드해 주세요.")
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
            <div class="kpi-grid">
                <div class="kpi-card" style="border-left:4px solid #4F46E5;">
                    <div class="kpi-label">식자재 누적 매입</div>
                    <div class="kpi-val">{total_spend:,}원</div>
                    <div class="kpi-sub">{total_days}일 배송 ({matched_l['매입일자'].min()}~{matched_l['매입일자'].max()})</div>
                </div>
                <div class="kpi-card" style="border-left:4px solid #059669;">
                    <div class="kpi-label">월 평균 매입</div>
                    <div class="kpi-val">{avg_monthly:,}원</div>
                    <div class="kpi-sub">1회 평균 {int(total_spend / max(1, total_days)):,}원</div>
                </div>
                <div class="kpi-card" style="border-left:4px solid #E11D48;">
                    <div class="kpi-label">단가 인상 품목</div>
                    <div class="kpi-val">{hike_cnt}개</div>
                    <div class="kpi-sub">직전 단가 대비 +3% 이상</div>
                </div>
                <div class="kpi-card" style="border-left:4px solid #D97706;">
                    <div class="kpi-label">반품 차감 누계</div>
                    <div class="kpi-val">{ret_sum:,}원</div>
                    <div class="kpi-sub">{len(returns_df)}건 차감</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # 단가 인상 감시표
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            st.markdown("#### 단가 인상 감시")
            alert_mode = st.segmented_control(
                "유형",
                options=["공산품·양념 인상", "전체 인상", "전체 변동"],
                default="공산품·양념 인상",
                label_visibility="collapsed",
                key="st_ing_alert_mode",
            ) or "공산품·양념 인상"

        if not alerts_df.empty:
            view_a = alerts_df[alerts_df["발주횟수"] >= 3].copy()
            if alert_mode == "공산품·양념 인상":
                view_a = view_a[(view_a["변동률(%)"] > 0) & (view_a["카테고리"] != "신선·채소")]
            elif alert_mode == "전체 인상":
                view_a = view_a[view_a["변동률(%)"] > 0]
            if view_a.empty:
                st.caption("해당 조건의 단가 변동 품목이 없습니다.")
            else:
                st.dataframe(
                    view_a[["발주명", "카테고리", "직전단가", "최근단가", "변동률(%)", "최근일자", "발주횟수"]],
                    hide_index=True,
                    width="stretch",
                    height=270,
                    column_config={
                        "직전단가": st.column_config.NumberColumn("직전", format="%d원"),
                        "최근단가": st.column_config.NumberColumn("최근", format="%d원"),
                        "변동률(%)": st.column_config.NumberColumn("변동률", format="%+.1f%%"),
                    },
                )

        # 월별 식자재 매입 요약표 (그래프 제거 · 접이식 표)
        with st.expander(f"월별 식자재 매입 합계표 ({m_cnt}개월)", expanded=False):
            m_tbl = (
                matched_l.groupby("정산월", as_index=False)
                .agg(
                    배송일수=("매입일자", "nunique"),
                    품목건수=("원장품목명", "count"),
                    매입액=("금액", "sum"),
                )
                .sort_values("정산월", ascending=False)
            )
            st.dataframe(
                m_tbl,
                hide_index=True,
                width="stretch",
                column_config={
                    "배송일수": st.column_config.NumberColumn("배송일", format="%d일"),
                    "품목건수": st.column_config.NumberColumn("건수", format="%d건"),
                    "매입액": st.column_config.NumberColumn("매입합계", format="%d원"),
                },
            )

    # ------------------------------------------------------------------
    # 3. 텔레그램 발주 · 입고 변동 이력 조회 / 선택 삭제
    # ------------------------------------------------------------------
    ord_cnt = len(orders_df) if orders_df is not None else 0
    with st.expander(f"텔레그램 발주 · 입고 변동 이력 ({ord_cnt}건)", expanded=False):
        if orders_df is None or orders_df.empty:
            st.caption("텔레그램 발주 토픽에 화이트보드 사진을 올리면 이곳에 발주·입고 변동 이력이 자동 누적됩니다.")
        else:
            only_issues = st.checkbox("미입고 · 수량차이 · 반품 건만 보기", value=False, key="st_ing_only_issues")
            hist = orders_df.sort_values(["입고예정일", "등록시각"], ascending=[False, False]).copy()
            if only_issues:
                hist = hist[hist["입고상태"].isin(["수량차이", "미입고", "반품"])]
            hist_head = hist.head(60).copy()
            show_cols = ["입고예정일", "발주명", "발주수량", "단위", "예상금액", "입고상태", "실입고수량", "비고"]
            if hist_head.empty:
                st.caption("해당 내역이 없습니다.")
            else:
                disp_df = hist_head[show_cols].copy()
                disp_df.insert(0, "삭제", False)
                edited_hist = st.data_editor(
                    disp_df,
                    hide_index=True,
                    width="stretch",
                    key="st_ing_hist_ed",
                    disabled=show_cols,
                    column_config={
                        "삭제": st.column_config.CheckboxColumn("삭제", width="small"),
                        "예상금액": st.column_config.NumberColumn("예상금액", format="%d원"),
                    },
                )
                checked_idx = [
                    orig_idx
                    for orig_idx, (_, er) in zip(hist_head.index.tolist(), edited_hist.iterrows())
                    if bool(er["삭제"])
                ]
                if checked_idx:
                    if st.button(f"선택한 {len(checked_idx)}건 삭제", type="primary", key="st_ing_del_hist", width="content"):
                        del_codes = orders_df.loc[checked_idx, "품목코드"].dropna().astype(str).tolist()
                        keep_df = orders_df.drop(index=checked_idx).copy()
                        with st.spinner("삭제 중..."):
                            delete_order_rows(db_id, keep_df, del_codes, master_df=master_df, ledger_df=ledger_df)
                        st.success(f"{len(checked_idx)}건 삭제 완료 (최근발주일 자동 복원)")
                        st.rerun()

    # ------------------------------------------------------------------
    # 4. 텔레그램 봇용 품목 마스터 · 식자재 수신처 관리
    # ------------------------------------------------------------------
    with st.expander(f"봇 판독용 품목 마스터 · 식자재 수신처 관리 ({len(master_df)}종)", expanded=False):
        with st.container(horizontal=True, vertical_alignment="bottom"):
            new_contact = st.text_input(
                "식자재 담당자명",
                value=supplier_contact,
                key="st_ing_contact_in",
            )
            new_phone = st.text_input(
                "식자재 발주 수신번호",
                value=supplier_phone,
                placeholder="숫자만 입력 (예: 01032999461)",
                key="st_ing_phone_in",
            )
            if st.button("수신처 저장", key="st_ing_phone_save", width="content"):
                clean_c = new_contact.strip() or DEFAULT_SUPPLIER_CONTACT
                clean_p = format_kr_phone(new_phone) or DEFAULT_SUPPLIER_PHONE
                update_store_setting_keys(
                    db_id,
                    {"haedamsun_contact": clean_c, "haedamsun_phone": clean_p},
                    store_name,
                )
                st.success(f"'{clean_c} ({clean_p})' 저장 완료 — 다음 텔레그램 발주부터 즉시 반영됩니다.")
                st.rerun()

        edited_master = st.data_editor(
            master_df,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            height=420,
            key=f"st_ing_master_ed_{store_name}",
            column_config={
                "거래처": st.column_config.TextColumn("거래처", default=DEFAULT_SUPPLIER, width="small"),
                "품목코드": st.column_config.TextColumn("코드", width="small"),
                "발주명": st.column_config.TextColumn("발주명", required=True),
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
            if st.button("품목 마스터 저장", type="primary", width="stretch", key="st_ing_master_save"):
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
                st.success(f"품목 마스터({len(save_df)}종) 저장 완료")
                st.rerun()
        with m2:
            if st.button("기본 89종 복원", width="stretch", key="st_ing_master_reset"):
                save_master_df(db_id, get_default_master_df())
                st.success("기본 89종 마스터 복원 완료")
                st.rerun()
