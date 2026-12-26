"""
================================================================================
[파일명] views/waiting_public.py
[역할] 손님이 보는 모든 모바일 화면 통합:
       1) 매장 입구 QR 접수 화면 (?waiting=분당그릴)
       2) 손님 문자(SMS) 링크 실시간 대기표 화면 (?waiting=분당그릴&ticket=W...)
[디자인 원칙]
  - bdgrill.kr 공식 브랜드 톤(한지 아이보리 #FAF8F4 · 먹색 #1C1A17 · 낙관 주홍 #A32920 · Noto Serif KR)
    및 공식 로고(logo-full.png / logo-seal.png) 100% 일치
  - 이모지·예상 대기시간 완전 배제, 따뜻하고 수긍되는 대기 안내 문구 적용
  - 방문 인원 2인 이상부터 선택 가능
================================================================================
"""

from __future__ import annotations

import html
from urllib.parse import unquote

import streamlit as st

from store_registry import MASTER_DB_ID, load_all_stores, load_store_settings
from ui_styles import apply_base_theme
from waiting_utils import (
    ACTIVE_STATUSES,
    DEFAULT_WAIT_TIME_NOTICE,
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
    load_brand_logos_b64,
    load_waiting_today,
    normalize_phone,
    register_waiting_entry,
    update_waiting_status,
)

apply_base_theme(max_width=480)
st.markdown(
    """
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@500;600;700&display=swap" rel="stylesheet" />
    <style>
        :root {
            --bg: #FAF8F4;
            --bg-warm: #F2EEE6;
            --surface: #FFFFFF;
            --ink: #1C1A17;
            --ink-soft: #4A453E;
            --muted: #7A7369;
            --line: #E4DDD2;
            --line-strong: #CFC5B6;
            --seal: #A32920;
            --serif: 'Noto Serif KR', Georgia, serif;
            --sans: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
        }
        html, body, [data-testid="stAppViewContainer"], [data-testid="stApp"] {
            background-color: #FAF8F4 !important;
            color: #1C1A17 !important;
        }
        [data-testid="stSidebar"], [data-testid="collapsedControl"],
        header[data-testid="stHeader"], footer,
        [data-testid="stToolbar"], [data-testid="stDecoration"],
        [data-testid="stStatusWidget"], [data-testid="stBottom"],
        [class*="viewerBadge"], [class*="stAppDeployButton"] { display: none !important; }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 1.35rem !important;
            padding-bottom: 2.5rem !important;
            padding-left: 1.15rem !important;
            padding-right: 1.15rem !important;
            max-width: 460px !important;
        }

        /* 브랜드 헤더 */
        .bg-pub-head {
            text-align: center;
            padding-bottom: 1.1rem;
            border-bottom: 1.5px solid #1C1A17;
            margin-bottom: 1.1rem;
        }
        .bg-pub-logo-full {
            height: 92px;
            width: auto;
            margin: 0 auto 0.5rem auto;
            display: block;
        }
        .bg-pub-brand-bar {
            display: inline-flex;
            align-items: center;
            gap: 9px;
            justify-content: center;
        }
        .bg-pub-seal {
            width: 30px;
            height: 30px;
            object-fit: contain;
        }
        .bg-pub-brand-nm {
            font-family: var(--serif);
            font-size: 1.25rem;
            font-weight: 700;
            color: #1C1A17;
            letter-spacing: 0.03em;
        }
        .bg-pub-sub {
            font-size: 0.76rem;
            color: #7A7369;
            letter-spacing: 0.1em;
            font-weight: 600;
            margin-top: 0.2rem;
        }

        /* 대기 현황 카드 (고시인성) */
        .bg-pub-ledger {
            background: #FFFFFF;
            border: 1px solid #C8BEB0;
            border-top: 2.5px solid #1C1A17;
            padding: 1.05rem 1.1rem;
            margin-bottom: 1.1rem;
            box-shadow: 0 3px 10px rgba(28, 26, 23, 0.04);
        }
        .bg-pub-ledger-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: #FAF7F2;
            border: 1px solid #E2D9CB;
            padding: 0.7rem 0.9rem;
            margin-bottom: 0.75rem;
        }
        .bg-pub-k {
            font-size: 0.94rem;
            font-weight: 800;
            color: #1C1A17;
        }
        .bg-pub-cnt {
            font-family: var(--serif);
            font-size: 1.85rem;
            font-weight: 700;
            color: #A32920;
            line-height: 1;
        }
        .bg-pub-cnt.zero {
            color: #1C1A17;
        }
        .bg-pub-cnt span {
            font-family: var(--sans);
            font-size: 0.95rem;
            font-weight: 800;
            color: #1C1A17;
            margin-left: 3px;
        }
        .bg-pub-notice-box {
            background: #FAF8F4;
            border: 1px solid #E4DDD2;
            border-left: 4px solid #A32920;
            padding: 0.75rem 0.88rem;
            text-align: left;
        }
        .bg-pub-notice-title {
            font-size: 0.82rem;
            font-weight: 800;
            color: #A32920;
            margin-bottom: 4px;
        }
        .bg-pub-notice {
            font-size: 0.88rem;
            color: #1C1A17;
            line-height: 1.6;
            font-weight: 500;
        }
        .bg-pub-notice strong {
            font-weight: 800;
            color: #1C1A17;
            background: linear-gradient(transparent 62%, #F3DFDC 62%);
        }

        /* 대기표(SMS 링크 화면) 에디토리얼 슬립 */
        .bg-slip {
            background: #FFFFFF;
            border: 1px solid #CFC5B6;
            border-top: 2.5px solid #1C1A17;
            padding: 1.65rem 1.35rem 1.4rem 1.35rem;
            text-align: center;
            margin-bottom: 0.95rem;
        }
        .bg-slip-called {
            border-color: #A32920;
            border-top: 3px solid #A32920;
            background: #FFFDFC;
        }
        .bg-slip-kicker {
            font-size: 0.73rem;
            font-weight: 700;
            letter-spacing: 0.16em;
            color: #A32920;
            text-transform: uppercase;
        }
        .bg-slip-kicker-muted {
            color: #7A7369;
        }
        .bg-slip-num {
            font-family: var(--serif);
            font-size: 3.25rem;
            font-weight: 700;
            color: #1C1A17;
            line-height: 1.1;
            margin: 0.55rem 0 0.35rem 0;
            font-variant-numeric: tabular-nums;
        }
        .bg-slip-num small {
            font-size: 1.25rem;
            font-weight: 600;
            margin-left: 3px;
        }
        .bg-slip-guest {
            font-size: 0.96rem;
            font-weight: 700;
            color: #1C1A17;
            margin-bottom: 1rem;
        }
        .bg-slip-row {
            border-top: 1px solid #E4DDD2;
            border-bottom: 1px solid #E4DDD2;
            background: #FAF8F4;
            padding: 0.85rem 1rem;
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            margin-bottom: 0.9rem;
        }
        .bg-slip-row-lbl {
            font-size: 0.82rem;
            font-weight: 600;
            color: #7A7369;
        }
        .bg-slip-row-val {
            font-family: var(--serif);
            font-size: 1.25rem;
            font-weight: 700;
            color: #1C1A17;
        }
        .bg-call-box {
            background: #A32920;
            color: #FFFFFF;
            padding: 1.05rem 1rem;
            margin: 0.6rem 0 0.95rem 0;
            text-align: center;
        }
        .bg-call-title {
            font-family: var(--serif);
            font-size: 1.15rem;
            font-weight: 700;
            margin-bottom: 4px;
        }
        .bg-call-sub {
            font-size: 0.84rem;
            color: #FCE8E6;
            line-height: 1.45;
        }
        .bg-slip-foot {
            font-size: 0.8rem;
            color: #4A453E;
            line-height: 1.58;
            text-align: left;
        }
        .bg-slip-meta {
            font-size: 0.76rem;
            color: #7A7369;
            margin-top: 0.75rem;
            padding-top: 0.65rem;
            border-top: 1px dashed #E4DDD2;
        }
        .bg-quiet-note {
            font-size: 0.76rem;
            color: #7A7369;
            line-height: 1.55;
            text-align: center;
            margin-top: 0.75rem;
        }

        /* Streamlit 위젯 톤 정돈 (bdgrill.kr 스타일) */
        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 3px !important;
            border-color: #CFC5B6 !important;
            background-color: #FFFFFF !important;
            box-shadow: none !important;
        }
        [data-testid="stWidgetLabel"] p {
            color: #1C1A17 !important;
            font-weight: 600 !important;
            font-size: 0.86rem !important;
        }
        div[data-baseweb="input"] > div {
            border-radius: 3px !important;
            border-color: #CFC5B6 !important;
            background-color: #FAF8F4 !important;
        }
        div[data-baseweb="input"] input {
            color: #1C1A17 !important;
        }
        .stButton > button,
        .stFormSubmitButton > button {
            border-radius: 3px !important;
            font-weight: 700 !important;
            min-height: 2.75rem !important;
        }
        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"] {
            background-color: #A32920 !important;
            border-color: #A32920 !important;
            color: #FFFFFF !important;
        }
        .stButton > button[kind="secondary"] {
            background-color: #FFFFFF !important;
            border-color: #CFC5B6 !important;
            color: #1C1A17 !important;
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
wait_notice = str(app_cfg.get("waiting_time_notice") or DEFAULT_WAIT_TIME_NOTICE).strip()

logo_full_b64, logo_seal_b64 = load_brand_logos_b64()
ticket_param = str(st.query_params.get("ticket", "") or "").strip()


def _format_wait_notice_html(raw: str) -> str:
    h = html.escape(str(raw or DEFAULT_WAIT_TIME_NOTICE).strip())
    for phrase in (
        "예상 대기시간 안내가 어렵습니다.",
        "정확한 예상 대기시간은 안내드리지 못하고 있습니다.",
        "가장 먼저 카카오톡(문자)으로 모시겠습니다.",
        "가장 먼저 문자로 모시겠습니다.",
    ):
        if phrase in h:
            h = h.replace(phrase, f"<strong>{phrase}</strong>")
    h = h.replace("</strong> 자리가", "</strong><br/>자리가")
    return h


def _md_html(raw_html: str) -> None:
    """빈 줄 + 4칸 들여쓰기로 인한 CommonMark 코드블록 오인 방지."""
    compact = "\n".join(line.strip() for line in raw_html.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def _render_compact_brand_header(use_full_logo: bool = False):
    s_esc = html.escape(store_title)
    if use_full_logo and logo_full_b64:
        _md_html(
            f"""
            <div class="bg-pub-head">
                <img class="bg-pub-logo-full" src="data:image/png;base64,{logo_full_b64}" alt="{s_esc}" />
                <div class="bg-pub-sub">공식 한돈인증점 · 참숯 숙성구이 전문점</div>
            </div>
            """
        )
    else:
        seal_tag = (
            f'<img class="bg-pub-seal" src="data:image/png;base64,{logo_seal_b64}" alt="{s_esc}" />'
            if logo_seal_b64
            else ""
        )
        _md_html(
            f"""
            <div class="bg-pub-head">
                <div class="bg-pub-brand-bar">{seal_tag}<span class="bg-pub-brand-nm">{s_esc}</span></div>
                <div class="bg-pub-sub">WAITING TICKET · 실시간 대기 안내</div>
            </div>
            """
        )


@st.fragment(run_every="15s")
def render_live_ticket_view(wait_id: str):
    today_str = kst_today_str()
    _render_compact_brand_header(use_full_logo=False)

    try:
        df_today = load_waiting_today(db_id, today_str)
    except Exception as e:
        st.error(f"대기 정보를 불러오는 중 오류가 발생했습니다: {e}")
        return

    ticket, teams_ahead, total_active = compute_ticket_position(df_today, wait_id)
    now_hm = kst_now().strftime("%H:%M:%S")

    if ticket is None:
        st.markdown(
            """
            <div class="bg-slip">
                <div class="bg-slip-kicker bg-slip-kicker-muted">TICKET EXPIRED</div>
                <div style="font-family:var(--serif);font-size:1.25rem;font-weight:700;margin:14px 0 8px 0;">
                    오늘 접수된 대기 내역을 찾을 수 없습니다
                </div>
                <div style="font-size:0.84rem;color:#7A7369;line-height:1.55;">
                    전일 대기표는 영업 종료 후 개인정보 보호를 위해 자동 파기됩니다.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button("새로 웨이팅 등록하기", type="primary", width="stretch"):
            st.query_params.pop("ticket", None)
            st.rerun()
        return

    status = str(ticket.get("상태", STATUS_WAITING)).strip()
    num = int(ticket.get("대기번호", 0) or 0)
    name = html.escape(str(ticket.get("성함", "")).strip())
    party = int(ticket.get("인원수", 2) or 2)
    baby = str(ticket.get("유아의자", "N")).strip().upper() == "Y"
    reg_t = html.escape(str(ticket.get("등록시각", ""))[:5])
    call_t = html.escape(str(ticket.get("호출시각", ""))[:5])
    waited_min = elapsed_minutes_since(today_str, str(ticket.get("등록시각", "")))
    baby_txt = " · 아기의자 요청" if baby else ""
    notice_esc = html.escape(wait_notice)

    if status == STATUS_CALLED:
        st.markdown(
            f"""
            <div class="bg-slip bg-slip-called">
                <div class="bg-slip-kicker">NOW CALLING · 입장 안내</div>
                <div class="bg-slip-num">{num:02d}<small>번</small></div>
                <div class="bg-slip-guest">{name} ({party}명{baby_txt})</div>
                <div class="bg-call-box">
                    <div class="bg-call-title">지금 입장 순서가 되었습니다</div>
                    <div class="bg-call-sub">5분 이내에 매장 카운터로 와주시기 바랍니다.</div>
                </div>
                <div class="bg-slip-meta">
                    호출 시각 {call_t or now_hm[:5]} · 매장 문의 <a href="tel:{html.escape(store_phone)}" style="color:#1C1A17;font-weight:700;">{html.escape(store_phone)}</a>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif status == STATUS_WAITING:
        ahead_label = "바로 다음 순서" if teams_ahead == 0 else f"{teams_ahead}팀"
        notice_rich = _format_wait_notice_html(wait_notice)
        st.markdown(
            f"""
            <div class="bg-slip">
                <div class="bg-slip-kicker">WAITING · 대기 접수됨</div>
                <div class="bg-slip-num">{num:02d}<small>번</small></div>
                <div class="bg-slip-guest">{name} ({party}명{baby_txt})</div>
                <div class="bg-slip-row">
                    <span class="bg-slip-row-lbl" style="color:#1C1A17;font-weight:800;font-size:0.92rem;">내 앞 대기 팀</span>
                    <span class="bg-slip-row-val" style="color:#A32920;font-size:1.5rem;">{ahead_label}</span>
                </div>
                <div class="bg-pub-notice-box">
                    <div class="bg-pub-notice-title">대기시간 안내</div>
                    <div class="bg-pub-notice">{notice_rich}</div>
                </div>
                <div class="bg-slip-meta">
                    접수 {reg_t} ({waited_min}분 경과) · 현재 전체 대기 {total_active}팀
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    elif status == STATUS_SEATED:
        st.markdown(
            f"""
            <div class="bg-slip">
                <div class="bg-slip-kicker bg-slip-kicker-muted">SEATED · 입장 완료</div>
                <div class="bg-slip-num">{num:02d}<small>번</small></div>
                <div class="bg-slip-guest">{name} ({party}명)</div>
                <div style="font-size:0.88rem;color:#4A453E;line-height:1.6;">
                    입장이 완료되었습니다.<br/>분당그릴에서 따뜻하고 편안한 식사 시간 되시기 바랍니다.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        lbl = "미입장(노쇼)으로 대기가 종료되었습니다" if status == STATUS_NOSHOW else "웨이팅이 취소되었습니다"
        st.markdown(
            f"""
            <div class="bg-slip">
                <div class="bg-slip-kicker bg-slip-kicker-muted">CLOSED · 대기 종료</div>
                <div class="bg-slip-num">{num:02d}<small>번</small></div>
                <div class="bg-slip-guest">{name} ({party}명)</div>
                <div style="font-size:0.86rem;color:#7A7369;">{lbl}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    if status in ACTIVE_STATUSES:
        c1, c2 = st.columns(2)
        with c1:
            if st.button("현황 새로고침", width="stretch", key="pub_wait_refresh"):
                load_waiting_today.clear()
                st.rerun()
        with c2:
            if st.button("웨이팅 취소", width="stretch", key="pub_wait_cancel_ask"):
                st.session_state["_pub_confirm_cancel"] = True

        if st.session_state.get("_pub_confirm_cancel"):
            with st.container(border=True):
                st.markdown(
                    '<div style="font-size:0.88rem;font-weight:700;color:#1C1A17;margin-bottom:8px;">'
                    "웨이팅을 취소하시겠습니까? 취소 후에는 처음부터 다시 등록하셔야 합니다.</div>",
                    unsafe_allow_html=True,
                )
                cc1, cc2 = st.columns(2)
                with cc1:
                    if st.button("네, 취소합니다", type="primary", width="stretch", key="pub_wait_cancel_yes"):
                        update_waiting_status(db_id, wait_id, STATUS_CANCELLED, sms_note="손님 직접 취소")
                        st.session_state.pop("_pub_confirm_cancel", None)
                        st.rerun()
                with cc2:
                    if st.button("대기 유지", width="stretch", key="pub_wait_cancel_no"):
                        st.session_state.pop("_pub_confirm_cancel", None)
                        st.rerun()
        st.markdown(
            f'<div class="bg-quiet-note">15초마다 자동으로 갱신됩니다 (최근 확인 {now_hm})<br/>'
            f"호출 알림 수신 후 5분 내 미입장 시 다음 순서로 넘어갈 수 있습니다.</div>",
            unsafe_allow_html=True,
        )
    else:
        if st.button("새로 웨이팅 등록하기", type="primary", width="stretch", key="pub_wait_rereg"):
            st.query_params.pop("ticket", None)
            st.rerun()


# ==============================================================================
# 분기 1: 문자 링크(?ticket=...) 또는 접수 직후 -> 실시간 대기표 화면
# ==============================================================================
if ticket_param:
    render_live_ticket_view(ticket_param)
    st.stop()


# ==============================================================================
# 분기 2: 입구 QR 신규 웨이팅 접수 화면 (2인 이상)
# ==============================================================================
_render_compact_brand_header(use_full_logo=True)

today_str = kst_today_str()
try:
    df_today_init = load_waiting_today(db_id, today_str)
    active_cnt = int(df_today_init["상태"].isin(ACTIVE_STATUSES).sum()) if not df_today_init.empty else 0
except Exception:
    active_cnt = 0

if not waiting_open:
    close_msg = html.escape(
        str(
            app_cfg.get("waiting_close_msg")
            or "현재 현장 웨이팅 접수가 마감되었습니다. 입장 가능 여부는 매장 직원에게 문의해 주세요."
        ).strip()
    )
    st.markdown(
        f"""
        <div class="bg-slip">
            <div class="bg-slip-kicker">WAITING CLOSED</div>
            <div style="font-family:var(--serif);font-size:1.28rem;font-weight:700;margin:14px 0 8px 0;">
                현장 웨이팅 접수가 마감되었습니다
            </div>
            <div style="font-size:0.86rem;color:#4A453E;line-height:1.6;">{close_msg}</div>
            <div class="bg-slip-meta">매장 문의: <a href="tel:{html.escape(store_phone)}" style="color:#1C1A17;font-weight:700;">{html.escape(store_phone)}</a></div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.stop()

st.markdown(
    f"""
    <div class="bg-pub-ledger">
        <div class="bg-pub-ledger-top">
            <span class="bg-pub-k">현재 대기 팀</span>
            <span class="bg-pub-cnt {'zero' if active_cnt == 0 else ''}">{active_cnt}<span>팀</span></span>
        </div>
        <div class="bg-pub-notice-box">
            <div class="bg-pub-notice-title">대기시간 안내</div>
            <div class="bg-pub-notice">{_format_wait_notice_html(wait_notice)}</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

with st.container(border=True):
    st.markdown(
        '<div style="font-family:var(--serif);font-size:1.08rem;font-weight:700;color:#1C1A17;margin-bottom:2px;">웨이팅 등록 (2인 이상)</div>',
        unsafe_allow_html=True,
    )
    party_choice = st.segmented_control(
        "방문 인원",
        options=["2명", "3명", "4명", "5명", "6명", "7명 이상"],
        default="2명",
        key="pub_wait_party_seg",
    )
    if not party_choice:
        party_choice = "2명"
    if party_choice == "7명 이상":
        party_num = int(
            st.number_input("정확한 방문 인원수", min_value=7, max_value=30, value=7, step=1, key="pub_wait_party_extra")
        )
    else:
        party_num = max(2, int(party_choice.replace("명", "")))

    with st.form("pub_waiting_form", border=False):
        in_name = st.text_input("성함 (또는 호칭)", placeholder="예: 홍길동", max_chars=20)
        in_phone = st.text_input("휴대폰 번호 (카카오톡 알림톡 · 문자 호출)", placeholder="010-1234-5678", max_chars=20)
        in_baby = st.checkbox("아기의자가 필요합니다", value=False)
        in_agree = st.checkbox(
            "[필수] 호출 알림 발송용 연락처 수집·이용 동의 (당일 영업 종료 후 자동 파기)",
            value=False,
        )
        submitted = st.form_submit_button(f"웨이팅 등록하기 ({party_num}명)", type="primary", width="stretch")

    if submitted:
        digits, _ = normalize_phone(in_phone)
        if not in_name.strip():
            st.error("성함(또는 호칭)을 입력해 주세요.")
        elif not is_valid_mobile_digits(digits):
            st.error("입장 호출 문자를 받으실 휴대폰 번호(010-XXXX-XXXX)를 정확히 입력해 주세요.")
        elif not in_agree:
            st.error("개인정보 수집·이용 동의에 체크해 주세요.")
        else:
            with st.spinner("웨이팅을 등록하고 있습니다..."):
                ticket, is_existing, teams_ahead, total_active = register_waiting_entry(
                    db_id=db_id,
                    name=in_name.strip(),
                    party_size=max(2, party_num),
                    phone=in_phone.strip(),
                    baby_chair=in_baby,
                    memo="",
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
                        notify_ops_room=True,
                        app_cfg=app_cfg,
                    )
            st.query_params["ticket"] = ticket["대기ID"]
            st.rerun()

st.markdown(
    f'<div class="bg-quiet-note">'
    f"이미 등록하신 번호로 다시 입력하시면 기존 대기표로 바로 연결됩니다.<br/>"
    f"호출 문자 수신 후 5분 내 미입장 시 다음 순서로 넘어갈 수 있습니다. ({html.escape(store_phone)})"
    f"</div>",
    unsafe_allow_html=True,
)
