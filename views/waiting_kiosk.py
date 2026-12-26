"""
================================================================================
[파일명] views/waiting_kiosk.py
[역할] 매장 입구 태블릿(아이뮤즈 G10 10.1인치 가로모드) 전용 웨이팅 터치 키오스크 페이지
[접속 주소] https://bdgrill.kr/waiting-kiosk (?waiting_kiosk=분당그릴)
================================================================================
"""

from __future__ import annotations

import base64
from urllib.parse import unquote

import streamlit as st

from store_registry import MASTER_DB_ID, load_all_stores, load_store_settings
from ui_styles import apply_base_theme
from waiting_kiosk_component import mount_waiting_kiosk
from waiting_utils import (
    ACTIVE_STATUSES,
    DEFAULT_WAIT_TIME_NOTICE,
    STATUS_CALLED,
    enqueue_waiting_sms,
    format_perk_promise_notice,
    get_waiting_qr_url,
    get_waiting_ticket_url,
    is_valid_mobile_digits,
    kst_today_str,
    load_brand_logos_b64,
    load_waiting_today,
    make_qr_png_bytes,
    mask_guest_name_for_public,
    normalize_phone,
    parse_waiting_memo,
    register_waiting_entry,
    resolve_waiting_perk,
)

apply_base_theme(max_width=1600)
st.markdown(
    """
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@500;600;700&display=swap" rel="stylesheet" />
    <style>
        html, body, [data-testid="stAppViewContainer"], [data-testid="stApp"],
        section[data-testid="stMain"] {
            background-color: #FAF8F4 !important;
            height: 100vh !important;
            height: 100dvh !important;
            overflow: hidden !important;
        }
        [data-testid="stSidebar"], [data-testid="collapsedControl"],
        header[data-testid="stHeader"], footer,
        [data-testid="stToolbar"], [data-testid="stDecoration"],
        [data-testid="stStatusWidget"], [data-testid="stBottom"],
        [class*="viewerBadge"], [class*="stAppDeployButton"],
        [class*="embeddedAppMetaInfoBar"] { display: none !important; }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding: 4px 6px !important;
            margin: 0 !important;
            max-width: 100% !important;
            height: 100vh !important;
            height: 100dvh !important;
            overflow: hidden !important;
        }
        div[data-testid="stVerticalBlock"] {
            gap: 0 !important;
        }
        div[data-testid="stElementContainer"]:has(style),
        div[data-testid="stElementContainer"]:has(link) {
            position: absolute !important;
            width: 0 !important;
            height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            overflow: hidden !important;
            pointer-events: none !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def _resolve_kiosk_store() -> tuple[str, dict]:
    raw_param = str(st.query_params.get("waiting_kiosk", "") or st.query_params.get("store", "")).strip()
    all_stores_map = load_all_stores(include_inactive=True)
    if raw_param and raw_param.lower() not in ("1", "true", "default"):
        cand = raw_param
        if cand not in all_stores_map:
            decoded = unquote(raw_param).strip()
            if decoded in all_stores_map:
                cand = decoded
        if cand in all_stores_map:
            return cand, all_stores_map[cand]

    for s_nm, s_inf in all_stores_map.items():
        if s_inf.get("db_id") == MASTER_DB_ID:
            return s_nm, s_inf
    if all_stores_map:
        first_nm = next(iter(all_stores_map))
        return first_nm, all_stores_map[first_nm]
    return "분당그릴", {"db_id": MASTER_DB_ID}


store_name, store_info = _resolve_kiosk_store()
db_id = str(store_info.get("db_id") or MASTER_DB_ID).strip()

qr_url = get_waiting_qr_url(store_name)
qr_png = make_qr_png_bytes(qr_url)
qr_b64 = base64.b64encode(qr_png).decode("ascii") if qr_png else ""
logo_full_b64, logo_seal_b64 = load_brand_logos_b64()


@st.fragment(run_every="20s")
def render_kiosk_fragment():
    app_cfg = load_store_settings(db_id, store_name)
    store_title = str(app_cfg.get("store_title") or store_name).strip()
    store_phone = str(app_cfg.get("store_phone") or "031-713-0342").strip()
    from_phone = str(app_cfg.get("solapi_sender_phone") or "").strip()
    waiting_open = str(app_cfg.get("waiting_open", "TRUE")).strip().upper() != "FALSE"
    waiting_sms_enabled = str(app_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"
    wait_notice = str(app_cfg.get("waiting_time_notice") or DEFAULT_WAIT_TIME_NOTICE).strip()
    _, active_perk_short, active_perk_notice = resolve_waiting_perk(app_cfg)
    close_msg = str(
        app_cfg.get("waiting_close_msg")
        or f"현재 현장 웨이팅 접수가 마감되었습니다. 입장 가능 여부는 매장 직원에게 문의해 주세요. ({store_phone})"
    ).strip()

    today_str = kst_today_str()
    queue_items: list[dict] = []
    extra_cnt = 0
    try:
        df_today = load_waiting_today(db_id, today_str)
        if not df_today.empty:
            act_df = df_today[df_today["상태"].isin(ACTIVE_STATUSES)].copy()
            act_df["_ord"] = act_df["상태"].apply(lambda s: 0 if s == STATUS_CALLED else 1)
            act_df = act_df.sort_values(["_ord", "대기번호"]).reset_index(drop=True)
            active_cnt = len(act_df)
            max_show = 5 if active_cnt <= 5 else 4
            for _, r in act_df.head(max_show).iterrows():
                queue_items.append(
                    {
                        "num": int(r.get("대기번호", 0) or 0),
                        "name": mask_guest_name_for_public(str(r.get("성함", ""))),
                        "party": int(r.get("인원수", 2) or 2),
                        "called": str(r.get("상태", "")) == STATUS_CALLED,
                    }
                )
            extra_cnt = max(0, active_cnt - max_show)
        else:
            active_cnt = 0
    except Exception:
        active_cnt = 0

    last_receipt = st.session_state.get("_kiosk_last_receipt")

    result = mount_waiting_kiosk(
        store_title=store_title,
        active_cnt=active_cnt,
        queue_items=queue_items,
        extra_cnt=extra_cnt,
        wait_notice=wait_notice,
        perk_short=active_perk_short,
        perk_notice=active_perk_notice,
        waiting_open=waiting_open,
        close_msg=close_msg,
        qr_b64=qr_b64,
        qr_url=qr_url,
        logo_full_b64=logo_full_b64,
        logo_seal_b64=logo_seal_b64,
        receipt=last_receipt,
        key=f"waiting_kiosk_{store_name}",
    )

    submitted = getattr(result, "submitted", None)
    if isinstance(submitted, dict) and submitted.get("phone"):
        sub_ts = str(submitted.get("ts") or "")
        if sub_ts and sub_ts != st.session_state.get("_kiosk_last_ts"):
            st.session_state["_kiosk_last_ts"] = sub_ts
            raw_phone = str(submitted.get("phone") or "").strip()
            digits, _ = normalize_phone(raw_phone)
            if is_valid_mobile_digits(digits):
                tail4 = digits[-4:]
                guest_label = f"{tail4}님"
                party_sz = max(2, min(25, int(submitted.get("party_size") or 2)))
                baby_ch = bool(submitted.get("baby_chair"))

                ticket, is_existing, teams_ahead, total_active = register_waiting_entry(
                    db_id=db_id,
                    name=guest_label,
                    party_size=party_sz,
                    phone=digits,
                    baby_chair=baby_ch,
                    memo="",
                    source="키오스크",
                    app_cfg=app_cfg,
                )
                if not is_existing and waiting_sms_enabled:
                    t_url = get_waiting_ticket_url(
                        store_name,
                        ticket["대기ID"],
                        app_cfg,
                        ticket=ticket,
                        teams_ahead=teams_ahead,
                    )
                    enqueue_waiting_sms(
                        db_id=db_id,
                        store_name=store_title,
                        event_type="registered",
                        ticket=ticket,
                        teams_ahead=teams_ahead,
                        total_active=total_active,
                        store_phone=store_phone,
                        from_phone=from_phone,
                        ticket_url=t_url,
                        notify_ops_room=True,
                        app_cfg=app_cfg,
                    )
                promised_short, _ = parse_waiting_memo(str(ticket.get("비고", "") or ""))
                st.session_state["_kiosk_last_receipt"] = {
                    "nonce": sub_ts,
                    "wait_num": int(ticket["대기번호"]),
                    "name": str(ticket["성함"]),
                    "party_size": int(ticket["인원수"]),
                    "teams_ahead": int(teams_ahead),
                    "is_existing": bool(is_existing),
                    "perk_promise": format_perk_promise_notice(promised_short) if promised_short else "",
                }
                st.rerun()


render_kiosk_fragment()
