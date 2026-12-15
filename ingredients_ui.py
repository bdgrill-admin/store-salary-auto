"""
================================================================================
[파일명] ingredients_ui.py
[역할] 초간편 식자재 원클릭 발주(타일 키패드 + 상단 즉시 장바구니/문자발송)
       및 1탭 입고 검수 공용 UI 모듈
================================================================================
"""

import html
import pandas as pd
import streamlit as st

from store_registry import dispatch_telegram_alert
from ingredients_utils import (
    DEFAULT_SUPPLIER,
    DEFAULT_SUPPLIER_PHONE,
    ORDER_STATUSES,
    kst_today,
    get_next_delivery_date,
    format_kor_date,
    compute_reorder_recommendations,
    build_order_sms_text,
    build_sms_links,
    append_order_rows,
    update_order_receiving,
    delete_order_rows,
)

# 주방 화이트보드 핵심 상시 품목 (연 25회+ 주력 품목 + 화이트보드 단골 품목 -> 한 화면에 쏙!)
CORE_FREQUENT_MIN_ORDERS = 25
CORE_PINNED_CODES = {"HD012", "HD072"}  # 깻잎(소분), 칵테일 냅킨


def _inject_compact_order_css(key_prefix: str):
    """모바일(390px)에서도 3열 키패드처럼 촘촘하고 깔끔하게 배치되는 전용 CSS."""
    st.markdown(
        f"""
        <style>
        /* 발주 품목 타일 그리드: 아이폰 2~3열, PC 5~6열 자동 균등 배치 */
        .st-key-{key_prefix}_tile_grid {{
            gap: 6px !important;
        }}
        .st-key-{key_prefix}_tile_grid > div {{
            flex: 1 1 112px !important;
            min-width: 104px !important;
            max-width: 210px !important;
        }}
        .st-key-{key_prefix}_tile_grid button {{
            width: 100% !important;
            min-height: 2.85rem !important;
            padding: 0.32rem 0.45rem !important;
            font-size: 0.85rem !important;
            font-weight: 700 !important;
            line-height: 1.2 !important;
            border-radius: 10px !important;
            white-space: normal !important;
        }}
        /* 상단 장바구니 수량 +/- 소형 버튼 */
        .st-key-{key_prefix}_cart_box button {{
            min-height: 2.05rem !important;
            padding: 0.15rem 0.55rem !important;
            font-weight: 700 !important;
        }}
        @media (max-width: 640px) {{
            .st-key-{key_prefix}_tile_grid > div {{
                flex: 1 1 30% !important;
                min-width: 96px !important;
            }}
            .st-key-{key_prefix}_tile_grid button {{
                font-size: 0.81rem !important;
                min-height: 2.75rem !important;
            }}
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_sms_action_buttons(phone: str, sms_text: str):
    """아이폰(iOS) 및 갤럭시(Android) 문자앱 바로 열기 버튼."""
    ios_url, android_url = build_sms_links(phone, sms_text)
    phone_esc = html.escape(phone)
    st.markdown(
        f"""
        <div style="display:flex; flex-wrap:wrap; gap:8px; margin:6px 0 8px 0;">
            <a href="{ios_url}"
               style="flex:1 1 155px; text-align:center; text-decoration:none;
                      background:#059669; color:#FFFFFF; font-weight:800; font-size:0.93rem;
                      padding:0.68rem 0.8rem; border-radius:10px; display:inline-block;">
                아이폰 문자 보내기
            </a>
            <a href="{android_url}"
               style="flex:1 1 155px; text-align:center; text-decoration:none;
                      background:#2563EB; color:#FFFFFF; font-weight:800; font-size:0.93rem;
                      padding:0.68rem 0.8rem; border-radius:10px; display:inline-block;">
                갤럭시 문자 보내기
            </a>
        </div>
        <div style="font-size:0.76rem; color:#64748B; margin-bottom:6px;">
            수신번호: <b>{phone_esc}</b> (버튼을 누르면 문자앱에 내용이 자동 입력됩니다)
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
    초간편 1화면 발주 컴포저 (@st.fragment):
    1) 상단 1줄 상태바 (입고일 · 설정 팝오버)
    2) 품목을 누르면 상단에 바로 뜨는 컴팩트 장바구니 + [저장 & 문자 보내기]
    3) 한 화면에 20여 개 핵심 품목이 쫙 보이는 3열 타일 키패드 (1탭 담기/빼기)
    """
    _inject_compact_order_css(key_prefix)
    rec_df = compute_reorder_recommendations(master_df, orders_df, today=kst_today())

    cart_key = f"{key_prefix}_cart"
    saved_key = f"{key_prefix}_last_saved"
    deliv_key = f"{key_prefix}_deliv_date"
    who_key = f"{key_prefix}_ordered_by"
    tg_key = f"{key_prefix}_send_tg"

    if cart_key not in st.session_state:
        st.session_state[cart_key] = {}
    if saved_key not in st.session_state:
        st.session_state[saved_key] = None
    if deliv_key not in st.session_state:
        st.session_state[deliv_key] = get_next_delivery_date(kst_today())
    if who_key not in st.session_state:
        st.session_state[who_key] = "점장"
    if tg_key not in st.session_state:
        st.session_state[tg_key] = default_notify_telegram

    def _toggle_tile(cd: str, nm: str, un: str, dq: int, pr: int):
        c = st.session_state[cart_key]
        if cd in c and int(c[cd].get("qty", 0)) > 0:
            c.pop(cd, None)
        else:
            c[cd] = {"code": cd, "name": nm, "unit": un, "qty": dq, "price": pr, "memo": ""}

    def _adj_cart(kl: str, delta: int):
        c = st.session_state[cart_key]
        if kl not in c:
            return
        nxt = int(c[kl].get("qty", 0)) + delta
        if nxt <= 0:
            c.pop(kl, None)
        else:
            c[kl]["qty"] = nxt

    def _del_cart(kl: str):
        st.session_state[cart_key].pop(kl, None)

    def _clear_cart():
        st.session_state[cart_key] = {}

    def _reset_saved():
        st.session_state[saved_key] = None

    def _add_custom(search_k: str):
        q = str(st.session_state.get(search_k, "")).strip()
        if not q:
            return
        c = st.session_state[cart_key]
        cust_key = f"CUSTOM_{len(c) + 1}_{q[:10]}"
        c[cust_key] = {"code": "", "name": q, "unit": "", "qty": 1, "price": 0, "memo": "직접입력"}
        st.session_state[search_k] = ""

    @st.fragment
    def _composer_body():
        cart: dict = st.session_state[cart_key]
        today = kst_today()
        delivery_date = st.session_state[deliv_key]
        ordered_by = st.session_state[who_key]
        send_tg = st.session_state[tg_key]

        # -----------------------------------------------------------------
        # 1. 초슬림 1줄 설정바 (평소엔 건드릴 필요 없음 — 필요할 때만 팝오버 클릭)
        # -----------------------------------------------------------------
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            warn_sun = " (일요일 휴무)" if delivery_date.weekday() == 6 else ""
            st.markdown(
                f"**{format_kor_date(delivery_date)} 입고**{warn_sun} &nbsp;·&nbsp; `{ordered_by}`"
            )
            with st.popover("날짜·발주자", width="content"):
                st.date_input(
                    "입고 예정일",
                    key=deliv_key,
                    help="토요일 발주 시 일요일 휴무를 건너뛰어 월요일이 자동 선택됩니다.",
                )
                st.selectbox("발주자", ["점장", "매니저", "대표", "주방"], key=who_key)
                st.checkbox("대표님 텔레그램 알림", key=tg_key)

        # -----------------------------------------------------------------
        # 2. 발주 저장 완료 직후 -> 문자 바로 보내기 박스 (최상단 고정!)
        # -----------------------------------------------------------------
        last_saved = st.session_state.get(saved_key)
        if last_saved:
            with st.container(border=True):
                st.success(f"저장 완료 ({last_saved['count']}품목) — 아래 버튼으로 문자를 보내세요.")
                _render_sms_action_buttons(supplier_phone, last_saved["sms_text"])
                with st.expander("문자 내용 확인 / 복사", expanded=False):
                    st.code(last_saved["sms_text"], language=None)
                st.button("새 발주 시작", key=f"{key_prefix}_reset_saved", width="stretch", on_click=_reset_saved)

        # -----------------------------------------------------------------
        # 3. 담은 품목 즉시 조절 & 바로 저장/문자 (품목 담았을 때만 상단에 컴팩트 표시!)
        # -----------------------------------------------------------------
        cart_list = [v for v in cart.values() if int(v.get("qty", 0)) > 0]
        if cart_list:
            est_total = sum(int(x["qty"]) * int(x.get("price", 0)) for x in cart_list)
            with st.container(border=True, key=f"{key_prefix}_cart_box"):
                with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
                    hdr_txt = f"**발주 목록 ({len(cart_list)}종)**"
                    if show_price and est_total > 0:
                        hdr_txt += f" &nbsp;·&nbsp; 약 {est_total:,}원"
                    st.markdown(hdr_txt)
                    st.button("전체 비우기", key=f"{key_prefix}_clear_cart", width="content", on_click=_clear_cart)

                # 담긴 품목 초압축 1줄씩 (이름 + [−] [＋] [✕])
                for idx, item in enumerate(cart_list):
                    k_lookup = item["code"] or next((k for k, v in cart.items() if v is item), "")
                    sub_p = (
                        f" ({int(item['qty']) * int(item.get('price', 0)):,}원)"
                        if (show_price and item.get("price", 0) > 0)
                        else ""
                    )
                    with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
                        st.markdown(f"**{item['name']}** &nbsp; `{item['qty']}{item['unit']}`{sub_p}")
                        with st.container(horizontal=True, horizontal_alignment="right"):
                            st.button(
                                "−",
                                key=f"{key_prefix}_cdec_{idx}_{k_lookup}",
                                width="content",
                                on_click=_adj_cart,
                                args=(k_lookup, -1),
                            )
                            st.button(
                                "＋",
                                key=f"{key_prefix}_cinc_{idx}_{k_lookup}",
                                width="content",
                                on_click=_adj_cart,
                                args=(k_lookup, 1),
                            )
                            st.button(
                                "✕",
                                key=f"{key_prefix}_cdel_{idx}_{k_lookup}",
                                width="content",
                                on_click=_del_cart,
                                args=(k_lookup,),
                            )

                order_note = st.text_input(
                    "메모",
                    placeholder="추가 메모 (선택 · 예: 상추 5천원어치, 일찍 부탁드립니다)",
                    label_visibility="collapsed",
                    key=f"{key_prefix}_order_note",
                )

                sms_text = build_order_sms_text(
                    cart_list,
                    delivery_date=delivery_date,
                    store_title=store_title,
                    note=order_note,
                )

                if st.button(
                    f"발주 저장 & 문자 준비 ({len(cart_list)}종)",
                    type="primary",
                    key=f"{key_prefix}_submit_order",
                    width="stretch",
                ):
                    with st.spinner("저장 중..."):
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
                    if send_tg and app_cfg:
                        tg_msg = (
                            f"[{store_title} 해담썬 발주]\n"
                            f"• 입고: {format_kor_date(delivery_date)} ({ordered_by})\n"
                            f"• {len(cart_list)}종 / 약 {saved_est:,}원\n"
                            + "\n".join(f"- {x['name']} {x['qty']}{x['unit']}" for x in cart_list)
                        )
                        if order_note.strip():
                            tg_msg += f"\n※ {order_note.strip()}"
                        try:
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

        # -----------------------------------------------------------------
        # 4. 초간편 카테고리 탭 (5개) + 검색/즉시직접담기
        # -----------------------------------------------------------------
        cat_tabs = ["자주주문", "채소", "계란·반찬", "양념", "소모품"]
        sel_cat = st.segmented_control(
            "카테고리",
            options=cat_tabs,
            default=cat_tabs[0],
            label_visibility="collapsed",
            key=f"{key_prefix}_cat_seg",
        ) or cat_tabs[0]

        search_q = st.text_input(
            "검색",
            placeholder="품목 검색 또는 직접 입력 (예: 홀마늘, 소사나, 상추 5천원)",
            label_visibility="collapsed",
            key=f"{key_prefix}_search",
        ).strip()

        # 품목 필터링
        if search_q:
            q_low = search_q.lower()
            view_df = rec_df[
                rec_df["발주명"].str.lower().str.contains(q_low, na=False)
                | rec_df["원장품목명"].str.lower().str.contains(q_low, na=False)
                | rec_df["메모"].str.lower().str.contains(q_low, na=False)
            ].sort_values("연간발주횟수", ascending=False)
        elif sel_cat == "자주주문":
            # 먼저 연간 발주 상위 핵심 품목(25회+) + 화이트보드 단골을 뽑아 1화면(24종)에 고정 -> 그 안에서 오늘 추천(★)을 앞으로!
            core_pool = rec_df[
                (rec_df["연간발주횟수"] >= CORE_FREQUENT_MIN_ORDERS)
                | (rec_df["품목코드"].isin(CORE_PINNED_CODES))
            ].sort_values("연간발주횟수", ascending=False).head(24)
            view_df = core_pool.sort_values(by=["추천여부", "연간발주횟수"], ascending=[False, False])
        elif sel_cat == "채소":
            view_df = rec_df[rec_df["카테고리"] == "신선·채소"].sort_values("연간발주횟수", ascending=False)
        elif sel_cat == "계란·반찬":
            view_df = rec_df[rec_df["카테고리"] == "계란·쌀·반찬"].sort_values("연간발주횟수", ascending=False)
        elif sel_cat == "양념":
            view_df = rec_df[rec_df["카테고리"] == "양념·소스·육수"].sort_values("연간발주횟수", ascending=False)
        else:
            view_df = rec_df[rec_df["카테고리"] == "세제·소모품"].sort_values("연간발주횟수", ascending=False)

        # 검색어에 딱 맞는 품목이 없어도 1탭으로 수기 추가 가능!
        if search_q:
            st.button(
                f"+ '{search_q}' 발주 목록에 추가",
                key=f"{key_prefix}_quick_custom",
                width="stretch",
                on_click=_add_custom,
                args=(f"{key_prefix}_search",),
            )

        # -----------------------------------------------------------------
        # 5. 3열 타일 키패드 (1탭으로 담기/빼기 · ★ = 오늘 주기 도달 추천)
        # -----------------------------------------------------------------
        st.caption("눌러서 담기/빼기 · ★ 시킬 때 된 품목 (수량 변경은 위 목록에서 −/＋)")
        if view_df.empty:
            st.caption("검색 결과가 없습니다. 위 [+ 발주 목록에 추가] 버튼으로 바로 담으세요.")
        else:
            with st.container(horizontal=True, key=f"{key_prefix}_tile_grid"):
                for _, row in view_df.iterrows():
                    code = str(row["품목코드"])
                    name = str(row["발주명"])
                    unit = str(row["발주단위"])
                    def_qty = max(1, int(row["기본수량"]))
                    price = int(row["최근단가"])
                    is_due = bool(row.get("추천여부", False))

                    in_cart = code in cart and int(cart[code].get("qty", 0)) > 0
                    if in_cart:
                        cur_q = int(cart[code]["qty"])
                        lbl = f"✓ {name} {cur_q}{unit}"
                        btn_type = "primary"
                    else:
                        prefix = "★ " if is_due else ""
                        lbl = f"{prefix}{name} {def_qty}{unit}"
                        btn_type = "secondary"

                    st.button(
                        lbl,
                        key=f"{key_prefix}_tile_{code}",
                        type=btn_type,
                        on_click=_toggle_tile,
                        args=(code, name, unit, def_qty, price),
                    )

    _composer_body()


def render_receiving_panel(
    db_id: str,
    orders_df: pd.DataFrame,
    master_df: pd.DataFrame | None = None,
    ledger_df: pd.DataFrame | None = None,
    show_price: bool = False,
    key_prefix: str = "rcv",
):
    """
    1초 입고 확인 · 취소/삭제 패널:
    - 평상시: [이상 없음 · 전체 입고 완료] 1탭, 실수 발주는 [발주 취소(삭제)]
    - 최근 발주 · 입고 이력에서 체크 후 [선택 항목 삭제]로 테스트/오입력 건 즉시 삭제
    """
    if orders_df is None or orders_df.empty:
        st.info("기록된 발주 내역이 없습니다. 발주 후 물건이 도착하면 이곳에서 1탭으로 입고 확인합니다.")
        return

    df_all = orders_df.copy()
    pending_df = df_all[df_all["입고상태"] == "발주완료"].copy()

    if not pending_df.empty:
        for (deliv_d, oid), grp in pending_df.groupby(["입고예정일", "발주ID"], sort=False):
            with st.container(border=True):
                est_amt = int(grp["예상금액"].sum())
                p_str = f" · 약 {est_amt:,}원" if (show_price and est_amt > 0) else ""
                st.markdown(f"**{deliv_d} 입고 건** (`{len(grp)}종`{p_str})")

                # 품목 요약 한 줄로 깔끔하게 확인
                summary_chips = " · ".join(
                    f"{r['발주명']} {int(r['발주수량'])}{r['단위']}" for _, r in grp.iterrows()
                )
                st.caption(summary_chips)

                b_ok, b_del = st.columns([2.2, 1.0])
                with b_ok:
                    if st.button(
                        "이상 없음 · 전체 입고 완료",
                        type="primary",
                        key=f"{key_prefix}_okall_{oid}",
                        width="stretch",
                    ):
                        updated = df_all.copy()
                        mask = updated["발주ID"] == oid
                        updated.loc[mask, "입고상태"] = "입고완료"
                        updated.loc[mask, "실입고수량"] = updated.loc[mask, "발주수량"]
                        with st.spinner("저장 중..."):
                            update_order_receiving(db_id, updated)
                        st.success(f"{deliv_d} 입고 완료 처리되었습니다.")
                        st.rerun()
                with b_del:
                    if st.button(
                        "발주 취소(삭제)",
                        key=f"{key_prefix}_cancel_{oid}",
                        width="stretch",
                    ):
                        del_codes = grp["품목코드"].dropna().astype(str).tolist()
                        keep_df = df_all[df_all["발주ID"] != oid].copy()
                        with st.spinner("삭제 중..."):
                            delete_order_rows(db_id, keep_df, del_codes, master_df=master_df, ledger_df=ledger_df)
                        st.success(f"{deliv_d} 발주 건이 취소(삭제)되었습니다.")
                        st.rerun()

                # 누락/차이/반품 있을 때만 펼치는 초간단 상세 수정
                with st.expander("누락 · 수량차이 · 반품 입력", expanded=False):
                    edit_cols = ["발주명", "발주수량", "단위", "입고상태", "실입고수량", "비고"]
                    edited_sub = st.data_editor(
                        grp[edit_cols].copy(),
                        hide_index=True,
                        width="stretch",
                        key=f"{key_prefix}_ed_{oid}",
                        column_config={
                            "발주명": st.column_config.TextColumn("품목", disabled=True),
                            "발주수량": st.column_config.NumberColumn("발주", disabled=True, width="small"),
                            "단위": st.column_config.TextColumn("단위", disabled=True, width="small"),
                            "입고상태": st.column_config.SelectboxColumn("상태", options=ORDER_STATUSES, required=True),
                            "실입고수량": st.column_config.NumberColumn("실입고", min_value=0, step=1, width="small"),
                            "비고": st.column_config.TextColumn("메모", width="medium"),
                        },
                    )
                    if st.button("검수 수정 저장", key=f"{key_prefix}_save_{oid}", width="stretch"):
                        updated = df_all.copy()
                        for orig_idx, (_, new_row) in zip(grp.index.tolist(), edited_sub.iterrows()):
                            st_val = str(new_row["입고상태"])
                            if st_val == "발주완료":
                                st_val = "입고완료"
                            updated.at[orig_idx, "입고상태"] = st_val
                            updated.at[orig_idx, "실입고수량"] = int(new_row["실입고수량"])
                            updated.at[orig_idx, "비고"] = str(new_row["비고"] or "").strip()
                        with st.spinner("저장 중..."):
                            update_order_receiving(db_id, updated)
                        st.success("검수 내역이 저장되었습니다.")
                        st.rerun()
    else:
        st.success("입고 대기 중인 발주 건이 없습니다.")

    # 최근 이력 조회 및 선택 삭제 (테스트/오입력 정리용)
    with st.expander("최근 발주 · 입고 이력", expanded=False):
        only_issues = st.checkbox("미입고 · 차이 · 반품 건만 보기", value=False, key=f"{key_prefix}_only_issues")
        hist = df_all.sort_values(["입고예정일", "등록시각"], ascending=[False, False]).copy()
        if only_issues:
            hist = hist[hist["입고상태"].isin(["수량차이", "미입고", "반품"])]
        hist_head = hist.head(60).copy()

        show_cols = ["입고예정일", "발주명", "발주수량", "단위", "입고상태", "실입고수량", "비고"]
        if show_price:
            show_cols.insert(4, "예상금액")

        if hist_head.empty:
            st.caption("해당 내역이 없습니다.")
        else:
            disp_df = hist_head[show_cols].copy()
            disp_df.insert(0, "삭제", False)
            edited_hist = st.data_editor(
                disp_df,
                hide_index=True,
                width="stretch",
                key=f"{key_prefix}_hist_editor",
                disabled=show_cols,
                column_config={
                    "삭제": st.column_config.CheckboxColumn("삭제", width="small"),
                    "예상금액": st.column_config.NumberColumn("예상금액", format="%d원"),
                },
            )
            checked_orig_indices = [
                orig_idx
                for orig_idx, (_, er) in zip(hist_head.index.tolist(), edited_hist.iterrows())
                if bool(er["삭제"])
            ]
            if checked_orig_indices:
                if st.button(
                    f"선택한 {len(checked_orig_indices)}건 삭제",
                    type="primary",
                    key=f"{key_prefix}_del_hist_btn",
                    width="content",
                ):
                    del_codes = df_all.loc[checked_orig_indices, "품목코드"].dropna().astype(str).tolist()
                    keep_df = df_all.drop(index=checked_orig_indices).copy()
                    with st.spinner("삭제 중..."):
                        delete_order_rows(db_id, keep_df, del_codes, master_df=master_df, ledger_df=ledger_df)
                    st.success(f"{len(checked_orig_indices)}건이 삭제되었습니다.")
                    st.rerun()
