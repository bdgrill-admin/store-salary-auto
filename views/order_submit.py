"""
================================================================================
[파일명] views/order_submit.py
[역할] 점장/주방 전용 모바일 식자재 원클릭 발주 · 입고 검수 페이지
       접속 경로: ?order=분당그릴 (사이드바 숨김, 모바일 최적화 레이아웃)
================================================================================
"""

from urllib.parse import unquote
import streamlit as st

from store_registry import load_all_stores, load_store_settings, MASTER_DB_ID
from ui_styles import apply_base_theme
from ingredients_utils import (
    DEFAULT_SUPPLIER,
    DEFAULT_SUPPLIER_PHONE,
    DEFAULT_SUPPLIER_CONTACT,
    load_ingredients_bundle,
)
from ingredients_ui import render_order_composer, render_receiving_panel

apply_base_theme(max_width=760)
st.markdown(
    """
    <style>
        [data-testid="stSidebar"], [data-testid="collapsedControl"] { display: none !important; }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 1.2rem !important;
            padding-left: 0.9rem !important;
            padding-right: 0.9rem !important;
        }
        .stButton button {
            min-height: 2.55rem !important;
            font-weight: 700 !important;
            white-space: nowrap !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

raw_store_param = str(st.query_params.get("order", "")).strip()
all_stores_map = load_all_stores(include_inactive=True)

if raw_store_param and raw_store_param.lower() not in ("1", "true", "default"):
    store_name = raw_store_param
    if store_name not in all_stores_map:
        decoded = unquote(raw_store_param).strip()
        if decoded in all_stores_map:
            store_name = decoded
    if store_name not in all_stores_map:
        st.error(f"등록되지 않은 매장('{raw_store_param}')의 식자재 발주 링크입니다.")
        st.stop()
    store_info = all_stores_map[store_name]
else:
    store_name = "분당그릴"
    store_info = None
    for s_nm, s_inf in all_stores_map.items():
        if s_inf.get("db_id") == MASTER_DB_ID:
            store_name = s_nm
            store_info = s_inf
            break
    if store_info is None and all_stores_map:
        store_name = next(iter(all_stores_map))
        store_info = all_stores_map[store_name]

db_id = store_info.get("db_id", "")
app_cfg = load_store_settings(db_id, store_name)
store_title = str(app_cfg.get("store_title") or store_name).strip()
supplier_phone = str(app_cfg.get("haedamsun_phone") or DEFAULT_SUPPLIER_PHONE).strip()

# 상단 히어로 배너
h1, h2 = st.columns([3.2, 1.0], vertical_alignment="center")
with h1:
    st.markdown(
        f"""
        <div style="padding:0.1rem 0 0.2rem 0;">
            <div style="font-size:1.35rem; font-weight:800; color:#0F172A; letter-spacing:-0.02em;">
                📦 {store_title} 식자재 발주
            </div>
            <div style="font-size:0.84rem; color:#475569; margin-top:2px;">
                거래처: <b>{DEFAULT_SUPPLIER}</b> ({DEFAULT_SUPPLIER_CONTACT} · {supplier_phone})
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with h2:
    if st.button("새로고침", icon=":material/refresh:", key="mob_ord_refresh", width="stretch"):
        load_ingredients_bundle.clear()
        st.rerun()

bundle = load_ingredients_bundle(db_id)
master_df = bundle["master"]
orders_df = bundle["orders"]

pending_cnt = int((orders_df["입고상태"] == "발주완료").sum()) if not orders_df.empty else 0
rcv_label = f"📦 입고 검수 ({pending_cnt}건 대기)" if pending_cnt > 0 else "📦 입고 검수"

tab_order, tab_rcv = st.tabs(["📝 오늘 발주하기", rcv_label])

with tab_order:
    render_order_composer(
        db_id=db_id,
        store_title=store_title,
        master_df=master_df,
        orders_df=orders_df,
        app_cfg=app_cfg,
        supplier_phone=supplier_phone,
        show_price=False,
        key_prefix="mob_ord",
        default_notify_telegram=True,
    )

with tab_rcv:
    render_receiving_panel(
        db_id=db_id,
        orders_df=orders_df,
        show_price=False,
        key_prefix="mob_rcv",
    )
