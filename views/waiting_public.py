"""
================================================================================
[파일명] views/waiting_public.py
[역할] 매장 입구 QR 코드(?waiting=매장명)로 접속하는 손님 전용 모바일 웨이팅 접수 · 실시간 대기표 페이지
[보안/편의]
  - 사이드바 및 내부 관리 메뉴 원천 숨김
  - 중복 연락처 등록 방지 (이미 대기 중이면 기존 본인 대기표로 자동 연결)
  - 10초 자동 갱신 실시간 내 순서 확인 + 입장 호출 시 시각 강조 배너 + 손님 직접 취소 지원
  - 개인정보 수집·이용 동의 체크 + 당일 영업 종료 후 연락처 자동 파기
================================================================================
"""

from __future__ import annotations

from urllib.parse import unquote

import streamlit as st

from store_registry import MASTER_DB_ID, load_all_stores, load_store_settings
from ui_styles import apply_base_theme
from waiting_utils import (
    ACTIVE_STATUSES,
    STATUS_CALLED,
    STATUS_CANCELLED,
    STATUS_NOSHOW,
    STATUS_SEATED,
    STATUS_WAITING,
    compute_ticket_position,
    elapsed_minutes_since,
    enqueue_waiting_sms,
    get_waiting_ticket_url,
    is_valid_mobile_digits,
    kst_now,
    kst_today_str,
    load_waiting_today,
    normalize_phone,
    register_waiting_entry,
    update_waiting_status,
)

apply_base_theme(max_width=520)
st.markdown(
    """
    <style>
        [data-testid="stSidebar"], [data-testid="collapsedControl"],
        header[data-testid="stHeader"] { display: none !important; }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 1.1rem !important;
            padding-bottom: 2.2rem !important;
            padding-left: 1rem !important;
            padding-right: 1rem !important;
        }
        .wq-hero {
            background: linear-gradient(135deg, #0F172A 0%, #1E293B 100%);
            color: #FFFFFF;
            border-radius: 16px;
            padding: 1.25rem 1.25rem 1.1rem 1.25rem;
            text-align: center;
            border-bottom: 4px solid #D97706;
            margin-bottom: 0.9rem;
            box-shadow: 0 4px 16px rgba(15, 23, 42, 0.12);
        }
        .wq-hero-sub {
            font-size: 0.78rem;
            font-weight: 700;
            color: #FCD34D;
            letter-spacing: 0.08em;
            margin-bottom: 0.25rem;
        }
        .wq-hero-title {
            font-size: 1.55rem;
            font-weight: 900;
            color: #FFFFFF;
            letter-spacing: -0.02em;
            margin: 0;
        }
        .wq-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            margin-top: 0.7rem;
            padding: 0.3rem 0.85rem;
            border-radius: 999px;
            font-size: 0.84rem;
            font-weight: 800;
        }
        .wq-pill-open { background: rgba(16, 185, 129, 0.2); color: #A7F3D0; border: 1px solid rgba(52, 211, 153, 0.45); }
        .wq-pill-closed { background: rgba(239, 68, 68, 0.2); color: #FECACA; border: 1px solid rgba(248, 113, 113, 0.45); }

        .wq-ticket {
            background: #FFFFFF;
            border: 2px solid #CBD5E1;
            border-radius: 16px;
            padding: 1.35rem 1.2rem;
            text-align: center;
            box-shadow: 0 6px 20px rgba(15, 23, 42, 0.07);
            margin-bottom: 0.85rem;
        }
        .wq-ticket-called {
            background: #ECFDF5;
            border: 2.5px solid #059669;
            box-shadow: 0 8px 24px rgba(5, 150, 105, 0.18);
        }
        .wq-ticket-num {
            font-size: 3.1rem;
            font-weight: 900;
            color: #0F172A;
            line-height: 1.05;
            letter-spacing: -0.03em;
            margin: 0.3rem 0 0.4rem 0;
        }
        .wq-ticket-badge {
            display: inline-block;
            padding: 0.28rem 0.85rem;
            border-radius: 999px;
            font-size: 0.86rem;
            font-weight: 800;
        }
        .wq-badge-wait { background: #EFF6FF; color: #1D4ED8; }
        .wq-badge-called { background: #059669; color: #FFFFFF; }
        .wq-badge-done { background: #F1F5F9; color: #475569; }
        .wq-badge-cancel { background: #FEF2F2; color: #B91C1C; }

        .wq-ahead-box {
            background: #F8FAFC;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            padding: 0.85rem 0.9rem;
            margin: 0.9rem 0 0.7rem 0;
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 8px;
        }
        .wq-ahead-lbl { font-size: 0.76rem; font-weight: 700; color: #64748B; }
        .wq-ahead-val { font-size: 1.22rem; font-weight: 900; color: #0F172A; margin-top: 2px; }
        .wq-called-banner {
            background: #059669;
            color: #FFFFFF;
            border-radius: 12px;
            padding: 0.95rem 1rem;
            margin: 0.85rem 0 0.75rem 0;
            font-size: 1.04rem;
            font-weight: 800;
            line-height: 1.45;
        }
        .wq-meta {
            font-size: 0.84rem;
            color: #475569;
            line-height: 1.55;
            margin-top: 0.35rem;
        }
        .wq-note {
            font-size: 0.78rem;
            color: #64748B;
            line-height: 1.5;
            text-align: center;
            margin-top: 0.55rem;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


def _resolve_store() -> tuple[str, dict]:
    raw_param = str(st.query_params.get("waiting", "") or st.query_params.get("store", "")).strip()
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


store_name, store_info = _resolve_store()
db_id = str(store_info.get("db_id") or MASTER_DB_ID).strip()
app_cfg = load_store_settings(db_id, store_name)

store_title = str(app_cfg.get("store_title") or store_name).strip()
store_phone = str(app_cfg.get("store_phone") or "031-713-0342").strip()
from_phone = str(app_cfg.get("solapi_sender_phone") or "").strip()
waiting_open = str(app_cfg.get("waiting_open", "TRUE")).strip().upper() != "FALSE"
waiting_sms_enabled = str(app_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"
avg_min_per_team = max(5, min(60, int(float(app_cfg.get("waiting_avg_min_per_team") or 12))))

ticket_param = str(st.query_params.get("ticket", "") or "").strip()


@st.fragment(run_every="10s")
def render_live_ticket_view(wait_id: str):
    today_str = kst_today_str()
    try:
        df_today = load_waiting_today(db_id, today_str)
    except Exception as e:
        st.error(f"대기 정보를 불러오는 중 오류가 발생했습니다: {e}")
        return

    ticket, teams_ahead, total_active = compute_ticket_position(df_today, wait_id)
    now_hm = kst_now().strftime("%H:%M:%S")

    st.markdown(
        f"""
        <div class="wq-hero">
            <div class="wq-hero-sub">실시간 웨이팅 현황</div>
            <div class="wq-hero-title">{store_title}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if ticket is None:
        st.warning("오늘 접수된 대기표를 찾을 수 없습니다. (전일 대기표는 영업 마감 시 자동 초기화됩니다)")
        if st.button("새로 웨이팅 등록하기", type="primary", width="stretch"):
            st.query_params.pop("ticket", None)
            st.rerun()
        return

    status = str(ticket.get("상태", STATUS_WAITING)).strip()
    num = int(ticket.get("대기번호", 0) or 0)
    name = str(ticket.get("성함", "")).strip()
    party = int(ticket.get("인원수", 1) or 1)
    baby = str(ticket.get("유아의자", "N")).strip().upper() == "Y"
    reg_t = str(ticket.get("등록시각", ""))[:5]
    call_t = str(ticket.get("호출시각", ""))[:5]
    waited_min = elapsed_minutes_since(today_str, str(ticket.get("등록시각", "")))

    baby_badge = " · 아기의자" if baby else ""

    if status == STATUS_CALLED:
        st.markdown(
            f"""
            <div class="wq-ticket wq-ticket-called">
                <span class="wq-ticket-badge wq-badge-called">📢 입장 호출 중</span>
                <div class="wq-ticket-num">{num:02d}번</div>
                <div class="wq-called-banner">
                    지금 입장 차례입니다!<br/>
                    5분 내 매장 카운터로 와주세요.
                </div>
                <div class="wq-meta">
                    <b>{name}</b>님 · <b>{party}명</b>{baby_badge}<br/>
                    호출 시각: {call_t or now_hm[:5]} · 문의 {store_phone}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif status == STATUS_WAITING:
        est_min = (teams_ahead + 1) * avg_min_per_team
        ahead_label = "바로 다음 차례!" if teams_ahead == 0 else f"{teams_ahead}팀"
        st.markdown(
            f"""
            <div class="wq-ticket">
                <span class="wq-ticket-badge wq-badge-wait">⏳ 대기 중</span>
                <div class="wq-ticket-num">{num:02d}번</div>
                <div class="wq-ahead-box">
                    <div>
                        <div class="wq-ahead-lbl">내 앞 대기</div>
                        <div class="wq-ahead-val">{ahead_label}</div>
                    </div>
                    <div>
                        <div class="wq-ahead-lbl">예상 대기시간</div>
                        <div class="wq-ahead-val">약 {est_min}분</div>
                    </div>
                </div>
                <div class="wq-meta">
                    <b>{name}</b>님 · <b>{party}명</b>{baby_badge}<br/>
                    접수 시각: {reg_t} ({waited_min}분 경과) · 전체 대기 {total_active}팀
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif status == STATUS_SEATED:
        st.markdown(
            f"""
            <div class="wq-ticket">
                <span class="wq-ticket-badge wq-badge-done">✅ 입장 완료</span>
                <div class="wq-ticket-num">{num:02d}번</div>
                <div class="wq-meta">
                    <b>{name}</b>님 ({party}명) 입장 완료되었습니다.<br/>
                    분당그릴에서 맛있고 편안한 식사 되세요!
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        lbl = "노쇼 처리됨" if status == STATUS_NOSHOW else "웨이팅 취소됨"
        st.markdown(
            f"""
            <div class="wq-ticket">
                <span class="wq-ticket-badge wq-badge-cancel">{lbl}</span>
                <div class="wq-ticket-num">{num:02d}번</div>
                <div class="wq-meta">
                    <b>{name}</b>님 ({party}명)의 대기가 종료되었습니다.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if status in ACTIVE_STATUSES:
        c1, c2 = st.columns(2)
        with c1:
            if st.button("🔄 지금 새로고침", width="stretch", key="pub_wait_refresh"):
                load_waiting_today.clear()
                st.rerun()
        with c2:
            if st.button("웨이팅 취소", width="stretch", key="pub_wait_cancel_ask"):
                st.session_state["_pub_confirm_cancel"] = True

        if st.session_state.get("_pub_confirm_cancel"):
            st.warning("정말 웨이팅을 취소하시겠습니까? 취소 후에는 처음부터 다시 접수하셔야 합니다.")
            cc1, cc2 = st.columns(2)
            with cc1:
                if st.button("네, 취소합니다", type="primary", width="stretch", key="pub_wait_cancel_yes"):
                    update_waiting_status(db_id, wait_id, STATUS_CANCELLED, sms_note="손님 직접 취소")
                    st.session_state.pop("_pub_confirm_cancel", None)
                    st.rerun()
            with cc2:
                if st.button("유지하기", width="stretch", key="pub_wait_cancel_no"):
                    st.session_state.pop("_pub_confirm_cancel", None)
                    st.rerun()
        st.markdown(
            f'<div class="wq-note">이 화면은 10초마다 자동 새로고침됩니다 · 최근 확인 {now_hm}<br/>'
            f'차례가 되면 입력하신 번호로 입장 안내 문자가 발송됩니다.</div>',
            unsafe_allow_html=True,
        )
    else:
        if st.button("새로 웨이팅 등록하기", type="primary", width="stretch", key="pub_wait_rereg"):
            st.query_params.pop("ticket", None)
            st.rerun()


# ==============================================================================
# 분기 1: 이미 대기표 ID가 있는 경우 -> 실시간 대기표 화면
# ==============================================================================
if ticket_param:
    render_live_ticket_view(ticket_param)
    st.stop()


# ==============================================================================
# 분기 2: 입구 QR 신규 웨이팅 접수 화면
# ==============================================================================
today_str = kst_today_str()
try:
    df_today_init = load_waiting_today(db_id, today_str)
    active_cnt = int(df_today_init["상태"].isin(ACTIVE_STATUSES).sum()) if not df_today_init.empty else 0
except Exception:
    active_cnt = 0

if waiting_open:
    pill_html = f'<div class="wq-pill wq-pill-open">🟢 웨이팅 접수 중 · 현재 대기 {active_cnt}팀</div>'
else:
    pill_html = '<div class="wq-pill wq-pill-closed">🔴 현재 웨이팅 접수 마감</div>'

st.markdown(
    f"""
    <div class="wq-hero">
        <div class="wq-hero-sub">숙성 한돈 참숯구이 전문점</div>
        <div class="wq-hero-title">{store_title} 웨이팅</div>
        {pill_html}
    </div>
    """,
    unsafe_allow_html=True,
)

if not waiting_open:
    close_msg = str(
        app_cfg.get("waiting_close_msg")
        or "현재 현장 웨이팅 접수가 마감되었습니다. 입장 가능 여부는 매장 직원에게 문의해 주세요."
    ).strip()
    st.info(close_msg)
    st.markdown(
        f'<div class="wq-note">매장 문의: <a href="tel:{store_phone}">{store_phone}</a></div>',
        unsafe_allow_html=True,
    )
    st.stop()

with st.container(border=True):
    st.markdown("#### 대기 정보를 입력해 주세요")
    party_choice = st.radio(
        "방문 인원",
        options=["2명", "3명", "4명", "5명", "6명", "7명 이상"],
        index=0,
        horizontal=True,
        key="pub_wait_party_radio",
    )
    if party_choice == "7명 이상":
        party_num = int(
            st.number_input("정확한 인원수", min_value=7, max_value=30, value=7, step=1, key="pub_wait_party_extra")
        )
    else:
        party_num = int(party_choice.replace("명", ""))

    with st.form("pub_waiting_form", border=False):
        in_name = st.text_input("성함 (호칭)", placeholder="예: 홍길동", max_chars=20)
        in_phone = st.text_input("휴대폰 번호 (입장 호출 문자 수신)", placeholder="예: 010-1234-5678", max_chars=20)
        in_baby = st.checkbox("아기의자가 필요합니다", value=False)
        in_memo = st.text_input("요청사항 (선택)", placeholder="예: 유모차 있음, 1명 조금 늦게 합류", max_chars=60)
        in_agree = st.checkbox(
            "[필수] 웨이팅 호출 문자 발송을 위한 연락처 수집·이용에 동의합니다 (당일 영업 종료 후 자동 파기)",
            value=False,
        )
        submitted = st.form_submit_button("웨이팅 등록하기", type="primary", width="stretch")

    if submitted:
        digits, _ = normalize_phone(in_phone)
        if not in_name.strip():
            st.error("성함(또는 호칭)을 입력해 주세요.")
        elif not is_valid_mobile_digits(digits):
            st.error("입장 호출 문자를 받으실 휴대폰 번호(010-XXXX-XXXX)를 정확히 입력해 주세요.")
        elif not in_agree:
            st.error("개인정보 수집·이용 동의에 체크해 주세요.")
        else:
            with st.spinner("웨이팅을 접수하고 있습니다..."):
                ticket, is_existing, teams_ahead, total_active = register_waiting_entry(
                    db_id=db_id,
                    name=in_name.strip(),
                    party_size=party_num,
                    phone=in_phone.strip(),
                    baby_chair=in_baby,
                    memo=in_memo.strip(),
                    source="QR",
                )
                if not is_existing and waiting_sms_enabled:
                    t_url = get_waiting_ticket_url(store_name, ticket["대기ID"], app_cfg)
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
                        notify_order_room=True,
                    )
            st.query_params["ticket"] = ticket["대기ID"]
            st.rerun()

st.markdown(
    f'<div class="wq-note">'
    f'• 이미 등록하신 번호를 다시 입력하시면 기존 대기표로 자동 연결됩니다.<br/>'
    f'• 호출 문자 수신 후 5분 내 미입장 시 다음 순서로 넘어갈 수 있습니다. ({store_phone})'
    f'</div>',
    unsafe_allow_html=True,
)
