"""
================================================================================
[파일명] ingredients_ui.py
[역할] 식자재 발주 작성(원클릭 장바구니 + 문자 생성/전송) 및 입고 검수 공용 UI 컴포넌트
       - views/order_submit.py (점장 모바일 전용 ?order=분당그릴)
       - views/ingredients.py  (관리자 통합 관리 페이지)
       두 화면에서 동일한 UX와 검증된 로직을 공유합니다.
================================================================================
"""

import html
import datetime
import pandas as pd
import streamlit as st

from store_registry import dispatch_telegram_alert
from ingredients_utils import (
    DEFAULT_SUPPLIER,
    DEFAULT_SUPPLIER_PHONE,
    CATEGORIES,
    CATEGORY_EMOJI,
    ORDER_STATUSES,
    kst_today,
    get_next_delivery_date,
    format_kor_date,
    compute_reorder_recommendations,
    build_order_sms_text,
    build_sms_links,
    append_order_rows,
    update_order_receiving,
)


def _render_sms_action_buttons(phone: str, sms_text: str):
    """아이폰(iOS) 및 갤럭시(Android) 문자앱 바로 열기 버튼 HTML 렌더링."""
    ios_url, android_url = build_sms_links(phone, sms_text)
    phone_esc = html.escape(phone)
    st.markdown(
        f"""
        <div style="display:flex; flex-wrap:wrap; gap:8px; margin:8px 0 6px 0;">
            <a href="{ios_url}"
               style="flex:1 1 180px; text-align:center; text-decoration:none;
                      background:#059669; color:#FFFFFF; font-weight:700; font-size:0.92rem;
                      padding:0.62rem 0.9rem; border-radius:10px; display:inline-block;">
                📱 아이폰 문자앱 열기 ({phone_esc})
            </a>
            <a href="{android_url}"
               style="flex:1 1 180px; text-align:center; text-decoration:none;
                      background:#2563EB; color:#FFFFFF; font-weight:700; font-size:0.92rem;
                      padding:0.62rem 0.9rem; border-radius:10px; display:inline-block;">
                📱 갤럭시 문자앱 열기 ({phone_esc})
            </a>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_order_composer(
    db_id: str,
    store_title: str,
    master_df: pd.DataFrame,
    orders_df: pd.DataFrame,
    app_cfg: dict | None = None,
    supplier_phone: str = DEFAULT_SUPPLIER_PHONE,
    show_price: bool = False,
    key_prefix: str = "ord",
    default_notify_telegram: bool = True,
):
    """
    @st.fragment 기반 고속 원클릭 식자재 발주 컴포저.
    수량 +/- 및 품목 담기 시 전체 페이지나 시트를 다시 읽지 않고 즉시 반응합니다.
    """
    rec_df = compute_reorder_recommendations(master_df, orders_df, today=kst_today())
    cart_key = f"{key_prefix}_cart"
    saved_key = f"{key_prefix}_last_saved"
    if cart_key not in st.session_state:
        st.session_state[cart_key] = {}
    if saved_key not in st.session_state:
        st.session_state[saved_key] = None

    @st.fragment
    def _composer_body():
        cart: dict = st.session_state[cart_key]
        today = kst_today()
        default_deliv = get_next_delivery_date(today)

        # 1) 상단 발주 기본 정보 (입고예정일 · 발주자)
        with st.container(border=True):
            c1, c2 = st.columns([1.3, 1.0], vertical_alignment="bottom")
            with c1:
                delivery_date = st.date_input(
                    "입고 예정일",
                    value=default_deliv,
                    key=f"{key_prefix}_deliv_date",
                    help="해담썬은 월~토 배송(일요일 휴무)입니다. 토요일 발주 시 월요일이 자동 선택됩니다.",
                )
            with c2:
                ordered_by = st.selectbox(
                    "발주자",
                    ["점장", "매니저", "대표", "주방"],
                    index=0,
                    key=f"{key_prefix}_ordered_by",
                )

            if delivery_date.weekday() == 6:
                st.warning("해담썬은 일요일 배송 휴무입니다. 월요일로 변경하는 것을 권장합니다.", icon=":material/warning:")
            elif today.weekday() == 5 and delivery_date.weekday() == 0:
                st.caption("토요일 발주 → 일요일 휴무 자동 반영되어 월요일 입고로 설정되었습니다.")

        # 방금 발주 저장 직후라면 상단에 문자 발송 배너 표시
        last_saved = st.session_state.get(saved_key)
        if last_saved:
            with st.container(border=True):
                st.success(
                    f"발주 저장 완료 ({last_saved['order_id']} · {last_saved['count']}품목) — 아래 버튼으로 해담썬에 문자를 바로 보내세요!",
                    icon=":material/check_circle:",
                )
                _render_sms_action_buttons(supplier_phone, last_saved["sms_text"])
                st.code(last_saved["sms_text"], language=None)
                if st.button("새 발주 작성하기", key=f"{key_prefix}_reset_saved", width="stretch"):
                    st.session_state[saved_key] = None
                    st.rerun(scope="fragment")

        # 2) 카테고리 선택 + 빠른 검색
        due_df = rec_df[rec_df["추천여부"] == True] if not rec_df.empty else pd.DataFrame()
        due_count = len(due_df)

        cat_options = [
            f"🔥 오늘추천 ({due_count})",
            "🥬 신선·채소",
            "🥚 계란·쌀·반찬",
            "🧂 양념·소스·육수",
            "🧴 세제·소모품",
            "📋 전체",
        ]
        sel_cat = st.segmented_control(
            "카테고리 선택",
            options=cat_options,
            default=cat_options[0] if due_count > 0 else cat_options[1],
            label_visibility="collapsed",
            key=f"{key_prefix}_cat_seg",
        )
        if not sel_cat:
            sel_cat = cat_options[0] if due_count > 0 else cat_options[1]

        search_q = st.text_input(
            "품목 검색",
            placeholder="품목 빠른 검색 (예: 홀마늘, 소사나, 하이퐁, 대파, 계란...)",
            label_visibility="collapsed",
            key=f"{key_prefix}_search",
        ).strip()

        # 필터 적용
        view_df = rec_df.copy()
        if search_q:
            q_low = search_q.lower()
            mask = (
                view_df["발주명"].str.lower().str.contains(q_low, na=False)
                | view_df["원장품목명"].str.lower().str.contains(q_low, na=False)
                | view_df["메모"].str.lower().str.contains(q_low, na=False)
            )
            view_df = view_df[mask]
        elif sel_cat.startswith("🔥"):
            view_df = due_df.copy()
        elif sel_cat.startswith("📋"):
            view_df = view_df.sort_values("연간발주횟수", ascending=False)
        else:
            # 앞의 이모지 제거해 카테고리명 매칭
            pure_cat = sel_cat.split(" ", 1)[-1].strip()
            view_df = view_df[view_df["카테고리"] == pure_cat].sort_values("연간발주횟수", ascending=False)

        # 오늘추천 탭이면 일괄담기 편의 버튼 제공
        if not search_q and sel_cat.startswith("🔥") and not due_df.empty:
            with st.container(horizontal=True, vertical_alignment="center"):
                st.caption("평균 발주 주기에 도달한 정기 품목입니다. 필요한 항목만 톡톡 눌러 담으세요.")
                if st.button(
                    f"추천 {due_count}종 한번에 담기",
                    icon=":material/add_shopping_cart:",
                    key=f"{key_prefix}_add_all_due",
                    width="content",
                ):
                    for _, rr in due_df.iterrows():
                        cd = str(rr["품목코드"])
                        if cd not in cart:
                            cart[cd] = {
                                "code": cd,
                                "name": str(rr["발주명"]),
                                "unit": str(rr["발주단위"]),
                                "qty": int(rr["기본수량"]),
                                "price": int(rr["최근단가"]),
                                "memo": "",
                            }
                    st.rerun(scope="fragment")

        # 3) 품목 리스트 (모바일 1탭 담기 + 빠른 +/-)
        if view_df.empty:
            st.info("해당 조건에 맞는 품목이 없습니다. 다른 카테고리를 누르거나 검색어를 지워보세요.")
        else:
            for _, row in view_df.iterrows():
                code = str(row["품목코드"])
                name = str(row["발주명"])
                unit = str(row["발주단위"])
                def_qty = max(1, int(row["기본수량"]))
                price = int(row["최근단가"])
                badge = str(row.get("추천상태", ""))
                last_d = str(row.get("실제최근일", ""))
                elapsed = int(row.get("경과일", 0))
                cyc = float(row.get("평균주기일", 0.0))

                cur_qty = int(cart[code]["qty"]) if code in cart else 0

                # 보조 설명 한 줄
                meta_parts = []
                if badge:
                    meta_parts.append(badge)
                if last_d:
                    short_d = last_d[5:].replace("-", "/")
                    meta_parts.append(f"최근 {short_d}({elapsed}일전)")
                if cyc > 0 and cyc < 180:
                    meta_parts.append(f"주기 {cyc:g}일")
                if show_price and price > 0:
                    meta_parts.append(f"약 {price:,}원")
                meta_str = " · ".join(meta_parts)

                with st.container(border=True):
                    c_info, c_ctrl = st.columns([1.85, 1.35], vertical_alignment="center")
                    with c_info:
                        if cur_qty > 0:
                            st.markdown(f"**:blue[{name}]** &nbsp; `{cur_qty}{unit}`")
                        else:
                            st.markdown(f"**{name}**")
                        if meta_str:
                            st.caption(meta_str)
                    with c_ctrl:
                        if cur_qty == 0:
                            if st.button(
                                f"+ 담기 ({def_qty}{unit})",
                                key=f"{key_prefix}_add_{code}",
                                width="stretch",
                            ):
                                cart[code] = {
                                    "code": code,
                                    "name": name,
                                    "unit": unit,
                                    "qty": def_qty,
                                    "price": price,
                                    "memo": "",
                                }
                                st.rerun(scope="fragment")
                        else:
                            with st.container(horizontal=True, horizontal_alignment="right"):
                                if st.button("−", key=f"{key_prefix}_dec_{code}", width="content"):
                                    if cur_qty <= 1:
                                        cart.pop(code, None)
                                    else:
                                        cart[code]["qty"] = cur_qty - 1
                                    st.rerun(scope="fragment")
                                if st.button("＋", key=f"{key_prefix}_inc_{code}", width="content"):
                                    cart[code]["qty"] = cur_qty + 1
                                    st.rerun(scope="fragment")
                                if st.button("✕", key=f"{key_prefix}_del_{code}", width="content"):
                                    cart.pop(code, None)
                                    st.rerun(scope="fragment")

        # 4) 목록에 없는 비정기 품목 직접 추가
        with st.expander("➕ 목록에 없는 품목 직접 추가 (예: 상추 5천원어치, 감자 등)"):
            with st.form(key=f"{key_prefix}_custom_form", clear_on_submit=True, border=False):
                cc1, cc2, cc3 = st.columns([2.2, 0.9, 1.0])
                with cc1:
                    c_name = st.text_input("품목명", placeholder="예: 상추(5천원어치), 미나리")
                with cc2:
                    c_qty = st.number_input("수량", min_value=1, value=1, step=1)
                with cc3:
                    c_unit = st.text_input("단위", value="개", placeholder="박스/kg/단")
                if st.form_submit_button("장바구니에 추가", width="stretch"):
                    if c_name.strip():
                        cust_code = f"CUSTOM_{len(cart) + 1}_{c_name.strip()[:8]}"
                        cart[cust_code] = {
                            "code": "",
                            "name": c_name.strip(),
                            "unit": c_unit.strip(),
                            "qty": int(c_qty),
                            "price": 0,
                            "memo": "수기추가",
                        }
                        st.rerun(scope="fragment")

        # 5) 하단 장바구니 요약 · 문자 미리보기 · 발주 확정 저장
        st.divider()
        cart_list = [v for v in cart.values() if int(v.get("qty", 0)) > 0]
        if not cart_list:
            st.info("위에서 오늘 발주할 품목의 [+ 담기] 버튼을 누르면 문자 내용이 자동으로 만들어집니다.")
            return

        est_total = sum(int(x["qty"]) * int(x.get("price", 0)) for x in cart_list)
        with st.container(border=True):
            h_left, h_right = st.columns([2.2, 1.0], vertical_alignment="center")
            with h_left:
                title_txt = f"🛒 발주 장바구니 ({len(cart_list)}품목)"
                if show_price and est_total > 0:
                    title_txt += f" · 예상 약 {est_total:,}원"
                st.markdown(f"#### {title_txt}")
            with h_right:
                if st.button("장바구니 비우기", key=f"{key_prefix}_clear_cart", width="stretch"):
                    st.session_state[cart_key] = {}
                    st.rerun(scope="fragment")

            # 담긴 항목 빠르게 확인/삭제
            for idx, item in enumerate(cart_list):
                k_lookup = item["code"] or next((k for k, v in cart.items() if v is item), "")
                sub_p = f" ({int(item['qty']) * int(item.get('price', 0)):,}원)" if (show_price and item.get("price", 0) > 0) else ""
                with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
                    st.markdown(f"• **{item['name']}** — `{item['qty']}{item['unit']}`{sub_p}")
                    with st.container(horizontal=True, horizontal_alignment="right"):
                        if st.button("−", key=f"{key_prefix}_cdec_{idx}_{k_lookup}", width="content"):
                            if item["qty"] <= 1:
                                cart.pop(k_lookup, None)
                            else:
                                cart[k_lookup]["qty"] = item["qty"] - 1
                            st.rerun(scope="fragment")
                        if st.button("＋", key=f"{key_prefix}_cinc_{idx}_{k_lookup}", width="content"):
                            cart[k_lookup]["qty"] = item["qty"] + 1
                            st.rerun(scope="fragment")
                        if st.button("✕", key=f"{key_prefix}_cdel_{idx}_{k_lookup}", width="content"):
                            cart.pop(k_lookup, None)
                            st.rerun(scope="fragment")

            order_note = st.text_input(
                "해담썬 전달 메모 (선택)",
                placeholder="예: 상추 5천원어치로 부탁드려요 / 일찍 배송 부탁드립니다",
                key=f"{key_prefix}_order_note",
            )

            sms_text = build_order_sms_text(
                cart_list,
                delivery_date=delivery_date,
                store_title=store_title,
                note=order_note,
            )

            st.caption("해담썬 발주 문자 미리보기 (우측 상단 아이콘으로 복사 가능)")
            st.code(sms_text, language=None)

            send_tg = st.checkbox(
                "대표님 텔레그램으로 발주 내역 자동 알림 보내기",
                value=default_notify_telegram,
                key=f"{key_prefix}_send_tg",
            )

            if st.button(
                f"✅ 발주 확정 저장 & 문자 발송 준비 ({len(cart_list)}품목)",
                type="primary",
                key=f"{key_prefix}_submit_order",
                width="stretch",
            ):
                with st.spinner("구글 시트에 발주 내역을 저장하는 중..."):
                    order_id, saved_est = append_order_rows(
                        db_id=db_id,
                        cart_items=cart_list,
                        order_date=today,
                        delivery_date=delivery_date,
                        ordered_by=ordered_by,
                        supplier=DEFAULT_SUPPLIER,
                        note=order_note,
                        master_df=master_df,
                    )
                if send_tg:
                    tg_msg = (
                        f"📦 [{store_title} 해담썬 발주 등록]\n"
                        f"• 입고예정: {format_kor_date(delivery_date)} (발주자: {ordered_by})\n"
                        f"• 품목수: {len(cart_list)}종 / 예상 약 {saved_est:,}원\n"
                        f"─────────────\n"
                        + "\n".join(f"- {x['name']} {x['qty']}{x['unit']}" for x in cart_list)
                    )
                    if order_note.strip():
                        tg_msg += f"\n※ {order_note.strip()}"
                    try:
                        if app_cfg:
                            dispatch_telegram_alert(app_cfg, "tg_target_order", tg_msg, default_target="대표")
                    except Exception:
                        pass

                st.session_state[saved_key] = {
                    "order_id": order_id,
                    "count": len(cart_list),
                    "sms_text": sms_text,
                }
                st.session_state[cart_key] = {}
                st.rerun()

    _composer_body()


def render_receiving_panel(
    db_id: str,
    orders_df: pd.DataFrame,
    show_price: bool = False,
    key_prefix: str = "rcv",
):
    """
    간이전표(감열지)를 대체하는 스마트폰/PC 입고 검수 패널.
    - 입고 대기 중인 발주 건을 [전체 정상 입고] 1탭으로 완료하거나,
      품목별 수량차이 / 미입고 / 반품 상태를 수정해 시트에 기록합니다.
    """
    if orders_df is None or orders_df.empty:
        st.info("아직 기록된 발주 내역이 없습니다. [오늘 발주하기]에서 발주를 저장하면 다음날 이곳에서 10초 만에 입고 검수할 수 있습니다.")
        return

    df_all = orders_df.copy()
    pending_df = df_all[df_all["입고상태"] == "발주완료"].copy()

    if not pending_df.empty:
        st.markdown("#### 🚚 입고 검수 대기 건")
        st.caption("물건이 도착하면 [전체 정상 입고]를 누르거나, 누락·수량차이·반품 품목만 수정 후 저장하세요.")

        for (deliv_d, oid), grp in pending_df.groupby(["입고예정일", "발주ID"], sort=False):
            with st.container(border=True):
                h1, h2 = st.columns([2.2, 1.2], vertical_alignment="center")
                with h1:
                    est_amt = int(grp["예상금액"].sum())
                    p_str = f" · 예상 {est_amt:,}원" if (show_price and est_amt > 0) else ""
                    st.markdown(f"**📅 {deliv_d} 입고 예정** (`{len(grp)}품목`{p_str})")
                    st.caption(f"발주ID: {oid} · 발주일: {grp['발주일'].iloc[0]} · 발주자: {grp['발주자'].iloc[0]}")
                with h2:
                    if st.button(
                        "✅ 전체 정상 입고",
                        type="primary",
                        key=f"{key_prefix}_okall_{oid}",
                        width="stretch",
                    ):
                        updated = df_all.copy()
                        mask = updated["발주ID"] == oid
                        updated.loc[mask, "입고상태"] = "입고완료"
                        updated.loc[mask, "실입고수량"] = updated.loc[mask, "발주수량"]
                        with st.spinner("입고 완료 저장 중..."):
                            update_order_receiving(db_id, updated)
                        st.success(f"{deliv_d} 입고 건({len(grp)}품목) 정상 입고 완료!")
                        st.rerun()

                # 개별 품목 검수 에디터 (누락/반품/수량차이 기록용)
                edit_cols = ["발주명", "발주수량", "단위", "입고상태", "실입고수량", "비고"]
                sub_edit = grp[edit_cols].copy()
                edited_sub = st.data_editor(
                    sub_edit,
                    hide_index=True,
                    width="stretch",
                    key=f"{key_prefix}_ed_{oid}",
                    column_config={
                        "발주명": st.column_config.TextColumn("품목명", disabled=True),
                        "발주수량": st.column_config.NumberColumn("발주", disabled=True, width="small"),
                        "단위": st.column_config.TextColumn("단위", disabled=True, width="small"),
                        "입고상태": st.column_config.SelectboxColumn("검수상태", options=ORDER_STATUSES, required=True),
                        "실입고수량": st.column_config.NumberColumn("실입고", min_value=0, step=1, width="small"),
                        "비고": st.column_config.TextColumn("사유/메모", width="medium"),
                    },
                )
                if st.button("💾 개별 검수 내용 저장", key=f"{key_prefix}_save_{oid}", width="stretch"):
                    updated = df_all.copy()
                    for orig_idx, (_, new_row) in zip(grp.index.tolist(), edited_sub.iterrows()):
                        st_val = str(new_row["입고상태"])
                        if st_val == "발주완료":
                            st_val = "입고완료"
                        updated.at[orig_idx, "입고상태"] = st_val
                        updated.at[orig_idx, "실입고수량"] = int(new_row["실입고수량"])
                        updated.at[orig_idx, "비고"] = str(new_row["비고"] or "").strip()
                    with st.spinner("검수 내역 저장 중..."):
                        update_order_receiving(db_id, updated)
                    st.success("개별 입고 검수 내역이 저장되었습니다.")
                    st.rerun()
    else:
        st.success("현재 입고 대기 중인 발주 건이 없습니다. 모든 최근 발주 건이 검수 완료되었습니다.", icon=":material/check_circle:")

    # 최근 발주·입고 이력 조회
    st.divider()
    st.markdown("#### 📋 최근 발주 · 입고 이력")
    f1, f2 = st.columns([1.4, 1.0])
    with f1:
        status_filter = st.segmented_control(
            "상태 필터",
            options=["전체", "미입고·차이·반품만", "입고완료"],
            default="전체",
            label_visibility="collapsed",
            key=f"{key_prefix}_hist_filter",
        ) or "전체"
    with f2:
        q_hist = st.text_input("품목 검색", placeholder="품목명 검색", label_visibility="collapsed", key=f"{key_prefix}_hist_q").strip()

    hist = df_all.sort_values(["입고예정일", "등록시각"], ascending=[False, False]).copy()
    if status_filter == "미입고·차이·반품만":
        hist = hist[hist["입고상태"].isin(["수량차이", "미입고", "반품"])]
    elif status_filter == "입고완료":
        hist = hist[hist["입고상태"] == "입고완료"]
    if q_hist:
        hist = hist[hist["발주명"].str.contains(q_hist, case=False, na=False)]

    show_cols = ["입고예정일", "발주명", "발주수량", "단위", "입고상태", "실입고수량", "발주자", "비고"]
    if show_price:
        show_cols.insert(4, "예상금액")

    if hist.empty:
        st.caption("조건에 해당하는 이력이 없습니다.")
    else:
        st.dataframe(
            hist[show_cols].head(100),
            hide_index=True,
            width="stretch",
            column_config={
                "예상금액": st.column_config.NumberColumn("예상금액", format="%d원"),
            },
        )
