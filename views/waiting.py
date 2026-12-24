"""
================================================================================
[파일명] views/waiting.py
[역할] 매장 카운터/홀 현장용 실시간 QR 웨이팅 관리 보드
[주요 기능]
  1. 10초 자동 갱신 대기 목록 (호출중 우선 강조 + 대기 경과 시간 실시간 표기)
  2. 원터치 [📢 입장 호출] -> 집 미니PC 경유 솔라피 자동 문자 발송
  3. 원터치 [✅ 입장 완료] / [📢 재호출] / [❌ 노쇼·취소]
  4. 웨이팅 접수중/마감 원클릭 토글 + QR 어려운 어르신용 5초 현장 수기 등록
  5. 매장 입구 코팅용 A4 QR 안내판 즉시 미리보기 & HTML 다운로드 (Ctrl+P 바로 인쇄)
================================================================================
"""

from __future__ import annotations

import html
from urllib.parse import unquote

import streamlit as st
import streamlit.components.v1 as components

from store_registry import (
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
)
from ui_styles import apply_base_theme
from waiting_utils import (
    ACTIVE_STATUSES,
    DEFAULT_WAIT_TIME_NOTICE,
    STATUS_CALLED,
    STATUS_CANCELLED,
    STATUS_NOSHOW,
    STATUS_SEATED,
    STATUS_WAITING,
    build_a4_qr_poster_html,
    elapsed_minutes_since,
    enqueue_waiting_sms,
    get_waiting_qr_url,
    get_waiting_ticket_url,
    is_valid_mobile_digits,
    kst_now,
    kst_today_str,
    load_waiting_today,
    make_qr_png_bytes,
    mask_phone,
    normalize_phone,
    register_waiting_entry,
    update_waiting_status,
)

apply_base_theme(max_width=1280)
st.markdown(
    """
    <style>
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 1.5rem !important;
            padding-bottom: 2.2rem !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="stHorizontalBlock"] {
            align-items: center !important;
            gap: 0.55rem !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="column"],
        div[class*="st-key-wait_top_hdr"] div[data-testid="stColumn"] {
            display: flex !important;
            align-items: center !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-testid="column"] > div,
        div[class*="st-key-wait_top_hdr"] div[data-testid="stColumn"] > div {
            width: 100% !important;
        }
        div[class*="st-key-wait_top_hdr"] [data-testid="stMarkdownContainer"] {
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }
        div[class*="st-key-wait_top_hdr"] div[data-baseweb="select"] > div {
            min-height: 38px !important;
            height: 38px !important;
        }
        div[class*="st-key-wait_top_hdr"] .stButton > button {
            min-height: 38px !important;
            height: 38px !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
            white-space: nowrap !important;
        }
        .wait-kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 8px;
            margin: 0.35rem 0 0.75rem 0;
        }
        @media (max-width: 720px) {
            .wait-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        }
        .wait-kpi {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 10px;
            padding: 0.58rem 0.85rem;
        }
        .wait-kpi-lbl { font-size: 0.76rem; font-weight: 700; color: #64748B; }
        .wait-kpi-val { font-size: 1.22rem; font-weight: 900; color: #0F172A; margin-top: 2px; }
        .wait-card-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 8px;
            margin-bottom: 0.25rem;
        }
        .wait-num-pill {
            display: inline-block;
            padding: 0.2rem 0.65rem;
            border-radius: 999px;
            font-size: 0.88rem;
            font-weight: 900;
            background: #0F172A;
            color: #FFFFFF;
            margin-right: 6px;
        }
        .wait-num-pill-called {
            background: #059669;
        }
        .wait-name {
            font-size: 1.08rem;
            font-weight: 800;
            color: #0F172A;
        }
        .wait-party {
            display: inline-block;
            margin-left: 6px;
            padding: 0.14rem 0.55rem;
            border-radius: 6px;
            background: #EFF6FF;
            color: #1D4ED8;
            font-size: 0.84rem;
            font-weight: 800;
        }
        .wait-baby {
            display: inline-block;
            margin-left: 4px;
            padding: 0.14rem 0.5rem;
            border-radius: 6px;
            background: #FEF3C7;
            color: #92400E;
            font-size: 0.78rem;
            font-weight: 800;
        }
        .wait-meta {
            font-size: 0.82rem;
            color: #475569;
            margin-top: 2px;
        }
        .wait-status-called {
            font-size: 0.8rem;
            font-weight: 800;
            color: #047857;
            background: #D1FAE5;
            padding: 0.18rem 0.6rem;
            border-radius: 999px;
        }
        .wait-status-wait {
            font-size: 0.8rem;
            font-weight: 800;
            color: #1D4ED8;
            background: #DBEAFE;
            padding: 0.18rem 0.6rem;
            border-radius: 999px;
        }
        /* 태블릿 터치 최적화: 호출·입장·취소 버튼 큼직하게 */
        div[class*="st-key-w_call_"] .stButton > button,
        div[class*="st-key-w_seat_"] .stButton > button,
        div[class*="st-key-w_recall_"] .stButton > button,
        div[class*="st-key-w_noshow_"] .stButton > button,
        div[class*="st-key-w_cancel_"] .stButton > button {
            min-height: 46px !important;
            font-size: 0.96rem !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

IS_DEDICATED_TABLET = "waiting_board" in st.query_params
if IS_DEDICATED_TABLET:
    st.markdown(
        """
        <style>
            [data-testid="stSidebar"], [data-testid="collapsedControl"],
            header[data-testid="stHeader"] { display: none !important; }
            .block-container, div[data-testid="stMainBlockContainer"] {
                padding-top: 0.9rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _md_html(raw_html: str) -> None:
    """빈 줄 + 4칸 들여쓰기로 인해 CommonMark가 HTML을 코드블록으로 오인하는 버그를 원천 차단합니다."""
    compact = "\n".join(line.strip() for line in raw_html.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def _play_tablet_chime(nonce: str):
    """외부 음원 없이 브라우저 내장 Web Audio API로 맑은 2음 벨소리(딩-동)를 울립니다."""
    components.html(
        f"""
        <script>
        (function() {{
            // nonce: {nonce}
            try {{
                var AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (!AudioCtx) return;
                var ctx = new AudioCtx();
                function tone(freq, startSec, durSec, gainVal) {{
                    var osc = ctx.createOscillator();
                    var g = ctx.createGain();
                    osc.type = "sine";
                    osc.frequency.setValueAtTime(freq, ctx.currentTime + startSec);
                    g.gain.setValueAtTime(0.001, ctx.currentTime + startSec);
                    g.gain.exponentialRampToValueAtTime(gainVal, ctx.currentTime + startSec + 0.02);
                    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + startSec + durSec);
                    osc.connect(g);
                    g.connect(ctx.destination);
                    osc.start(ctx.currentTime + startSec);
                    osc.stop(ctx.currentTime + startSec + durSec);
                }}
                tone(659.25, 0.0, 0.35, 0.28);
                tone(880.00, 0.22, 0.55, 0.30);
            }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
    )


STORES = load_all_stores()
store_names = list(STORES.keys())
_qp_store = unquote(str(st.query_params.get("waiting_board", "") or "")).strip()
if _qp_store in STORES:
    st.session_state["wait_store_sel"] = _qp_store
st.session_state.setdefault("wait_store_sel", store_names[0])
if st.session_state["wait_store_sel"] not in STORES:
    st.session_state["wait_store_sel"] = store_names[0]
st.session_state.setdefault("wait_sound_on", True)

_pre_store = st.session_state["wait_store_sel"]
_pre_cfg = load_store_settings(STORES[_pre_store]["db_id"], _pre_store)
_is_open_now = str(_pre_cfg.get("waiting_open", "TRUE")).strip().upper() != "FALSE"

with st.container(key="wait_top_hdr"):
    hc1, hc2, hc3, hc4, hc5 = st.columns([1.95, 0.82, 0.98, 0.82, 0.68], vertical_alignment="center")
    with hc1:
        st.markdown('<div class="app-title" style="white-space:nowrap;">▪&nbsp;&nbsp;웨이팅 호출 보드</div>', unsafe_allow_html=True)
    with hc2:
        selected_store = st.selectbox(
            "매장 선택",
            options=store_names,
            label_visibility="collapsed",
            key="wait_store_sel",
        )
    with hc3:
        toggle_lbl = "🟢 접수중 (마감)" if _is_open_now else "🔴 마감됨 (열기)"
        if st.button(toggle_lbl, width="stretch", key="wait_toggle_open"):
            target_db = STORES[selected_store]["db_id"]
            new_val = "FALSE" if _is_open_now else "TRUE"
            update_store_setting_keys(target_db, {"waiting_open": new_val}, store_name=selected_store)
            st.toast(
                "웨이팅 접수를 열었습니다." if new_val == "TRUE" else "웨이팅 접수를 마감했습니다.",
                icon=":material/check_circle:",
            )
            st.rerun()
    with hc4:
        snd_on = bool(st.session_state.get("wait_sound_on", True))
        snd_lbl = "🔔 알림음 ON" if snd_on else "🔕 알림음 OFF"
        if st.button(snd_lbl, width="stretch", key="wait_sound_toggle"):
            st.session_state["wait_sound_on"] = not snd_on
            if not snd_on:
                st.session_state["_wait_test_chime"] = kst_now().isoformat()
            st.rerun()
    with hc5:
        if st.button("새로고침", icon=":material/refresh:", width="stretch", key="wait_refresh_btn"):
            load_waiting_today.clear()
            load_store_settings.clear()
            st.rerun()

if st.session_state.pop("_wait_test_chime", None):
    _play_tablet_chime("manual_test")

store_cfg = STORES[selected_store]
db_id = store_cfg["db_id"]
app_cfg = load_store_settings(db_id, selected_store)
store_title = str(app_cfg.get("store_title") or selected_store).strip()
store_phone = str(app_cfg.get("store_phone") or "031-713-0342").strip()
from_phone = str(app_cfg.get("solapi_sender_phone") or "").strip()
waiting_sms_enabled = str(app_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"
qr_url = get_waiting_qr_url(selected_store, app_cfg)

flash_msg = st.session_state.pop("wait_flash_msg", None)
if flash_msg:
    st.toast(flash_msg, icon=":material/check_circle:")


@st.fragment(run_every="10s")
def render_live_waiting_board():
    today_str = kst_today_str()
    now_dt = kst_now()
    try:
        df_today = load_waiting_today(db_id, today_str)
    except Exception as e:
        st.error(f"웨이팅 시트 로드 오류: {e}")
        return

    waiting_df = df_today[df_today["상태"] == STATUS_WAITING] if not df_today.empty else df_today
    called_df = df_today[df_today["상태"] == STATUS_CALLED] if not df_today.empty else df_today
    seated_df = df_today[df_today["상태"] == STATUS_SEATED] if not df_today.empty else df_today
    closed_df = (
        df_today[df_today["상태"].isin((STATUS_NOSHOW, STATUS_CANCELLED))]
        if not df_today.empty
        else df_today
    )

    # 신규 웨이팅 손님 유입 감지 시 '딩-동' 차임벨 자동 재생
    seen_key = f"_wait_seen_{selected_store}_{today_str}"
    cur_waiting_ids = set(waiting_df["대기ID"].astype(str).tolist()) if not waiting_df.empty else set()
    if seen_key not in st.session_state:
        st.session_state[seen_key] = set(cur_waiting_ids)
    else:
        newly_arrived = cur_waiting_ids - st.session_state[seen_key]
        st.session_state[seen_key] = st.session_state[seen_key] | cur_waiting_ids
        if newly_arrived and st.session_state.get("wait_sound_on", True):
            _play_tablet_chime(f"{now_dt.timestamp()}_{len(newly_arrived)}")
            st.toast(f"🆕 새 웨이팅 {len(newly_arrived)}팀이 접수되었습니다!", icon=":material/notifications_active:")

    active_people = (
        int(df_today[df_today["상태"].isin(ACTIVE_STATUSES)]["인원수"].sum())
        if not df_today.empty
        else 0
    )

    _md_html(
        f"""
        <div class="wait-kpi-grid">
            <div class="wait-kpi" style="border-top:3px solid #2563EB;">
                <div class="wait-kpi-lbl">대기 중</div>
                <div class="wait-kpi-val">{len(waiting_df)}팀 <span style="font-size:0.82rem;color:#64748B;font-weight:700;">(활성 총 {active_people}명)</span></div>
            </div>
            <div class="wait-kpi" style="border-top:3px solid #059669;">
                <div class="wait-kpi-lbl">입장 호출 중</div>
                <div class="wait-kpi-val">{len(called_df)}팀</div>
            </div>
            <div class="wait-kpi" style="border-top:3px solid #0F172A;">
                <div class="wait-kpi-lbl">오늘 입장 완료</div>
                <div class="wait-kpi-val">{len(seated_df)}팀</div>
            </div>
            <div class="wait-kpi" style="border-top:3px solid #94A3B8;">
                <div class="wait-kpi-lbl">취소 · 노쇼</div>
                <div class="wait-kpi-val">{len(closed_df)}팀</div>
            </div>
        </div>
        """
    )

    # 호출중을 최상단에, 그 아래 대기중을 순서대로 표시
    if not df_today.empty:
        active_list = df_today[df_today["상태"].isin(ACTIVE_STATUSES)].copy()
        active_list["_ord"] = active_list["상태"].apply(lambda s: 0 if s == STATUS_CALLED else 1)
        active_list = active_list.sort_values(["_ord", "대기번호"]).reset_index(drop=True)
    else:
        active_list = df_today

    if active_list.empty:
        with st.container(border=True):
            st.markdown(
                f'<div style="text-align:center;padding:1.4rem 0.5rem;color:#64748B;">'
                f'<div style="font-size:1.05rem;font-weight:800;color:#334155;">현재 대기 중인 손님이 없습니다</div>'
                f'<div style="font-size:0.82rem;margin-top:4px;">손님이 입구 QR({qr_url})로 등록하면 10초 내 이 화면에 자동으로 표시됩니다. (기준 {now_dt.strftime("%H:%M:%S")})</div>'
                f'</div>',
                unsafe_allow_html=True,
            )
    else:
        for _, row in active_list.iterrows():
            wid = str(row["대기ID"])
            num = int(row["대기번호"])
            name = str(row["성함"])
            party = int(row["인원수"])
            baby = str(row["유아의자"]).upper() == "Y"
            raw_phone = str(row["연락처"])
            masked_p = mask_phone(raw_phone)
            digits_p, _ = normalize_phone(raw_phone)
            status = str(row["상태"])
            reg_t = str(row["등록시각"])[:5]
            call_t = str(row["호출시각"])[:5]
            memo = str(row["비고"]).strip()
            sms_st = str(row["문자상태"]).strip()

            waited_m = elapsed_minutes_since(today_str, str(row["등록시각"]), now_dt)
            called_m = elapsed_minutes_since(today_str, str(row["호출시각"]), now_dt) if status == STATUS_CALLED else 0

            is_called = status == STATUS_CALLED
            pill_cls = "wait-num-pill wait-num-pill-called" if is_called else "wait-num-pill"
            st_badge = (
                f'<span class="wait-status-called">📢 호출중 ({called_m}분 경과)</span>'
                if is_called
                else f'<span class="wait-status-wait">⏳ 대기 {waited_m}분째</span>'
            )
            name_esc = html.escape(name)
            baby_html = '<span class="wait-baby">👶 아기의자</span>' if baby else ""
            memo_html = f" · 메모: <b>{html.escape(memo)}</b>" if memo else ""
            sms_html = f' · <span style="color:#64748B;">({html.escape(sms_st)})</span>' if sms_st else ""
            call_link_html = (
                f' · <a href="tel:{digits_p}" style="color:#2563EB;text-decoration:none;font-weight:700;">📞 전화</a>'
                if is_valid_mobile_digits(digits_p)
                else ""
            )

            with st.container(border=True):
                _md_html(
                    f"""
                    <div class="wait-card-head">
                        <div>
                            <span class="{pill_cls}">#{num:02d}</span>
                            <span class="wait-name">{name_esc}</span>
                            <span class="wait-party">{party}명</span>{baby_html}
                        </div>
                        <div>{st_badge}</div>
                    </div>
                    <div class="wait-meta">
                        접수 {html.escape(reg_t)}{f' · 호출 {html.escape(call_t)}' if is_called and call_t else ''} · {html.escape(masked_p)}{call_link_html}{memo_html}{sms_html}
                    </div>
                    """
                )

                if not is_called:
                    b1, b2, b3 = st.columns([1.4, 1.0, 0.8])
                    with b1:
                        if st.button("📢 입장 호출 (문자)", type="primary", width="stretch", key=f"w_call_{wid}"):
                            t_row = update_waiting_status(
                                db_id, wid, STATUS_CALLED, sms_note="입장호출 문자 요청" if waiting_sms_enabled else "호출됨"
                            )
                            if t_row and waiting_sms_enabled:
                                enqueue_waiting_sms(
                                    db_id=db_id,
                                    store_name=store_title,
                                    event_type="called",
                                    ticket=t_row,
                                    store_phone=store_phone,
                                    from_phone=from_phone,
                                )
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 입장 호출 문자를 발송 요청했습니다."
                            st.rerun()
                    with b2:
                        if st.button("✅ 바로 입장", width="stretch", key=f"w_seat_direct_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_SEATED)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 입장 완료 처리했습니다."
                            st.rerun()
                    with b3:
                        if st.button("❌ 취소", width="stretch", key=f"w_cancel_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_CANCELLED)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 대기를 취소했습니다."
                            st.rerun()
                else:
                    b1, b2, b3 = st.columns([1.4, 1.0, 0.8])
                    with b1:
                        if st.button("✅ 입장 완료", type="primary", width="stretch", key=f"w_seat_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_SEATED)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 입장 완료!"
                            st.rerun()
                    with b2:
                        if st.button("📢 재호출 문자", width="stretch", key=f"w_recall_{wid}"):
                            t_row = update_waiting_status(db_id, wid, STATUS_CALLED, sms_note="재호출 문자 요청")
                            if t_row and waiting_sms_enabled:
                                enqueue_waiting_sms(
                                    db_id=db_id,
                                    store_name=store_title,
                                    event_type="recalled",
                                    ticket=t_row,
                                    store_phone=store_phone,
                                    from_phone=from_phone,
                                )
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 재호출 문자를 요청했습니다."
                            st.rerun()
                    with b3:
                        if st.button("❌ 노쇼", width="stretch", key=f"w_noshow_{wid}"):
                            update_waiting_status(db_id, wid, STATUS_NOSHOW)
                            st.session_state["wait_flash_msg"] = f"#{num:02d} {name}님 노쇼 처리했습니다."
                            st.rerun()

    # 오늘 완료·취소 내역
    done_df = df_today[~df_today["상태"].isin(ACTIVE_STATUSES)] if not df_today.empty else df_today
    if not done_df.empty:
        with st.expander(f"📋 오늘 처리 완료 · 취소 내역 ({len(done_df)}건)", expanded=False):
            disp = done_df[["대기번호", "등록시각", "성함", "인원수", "상태", "호출시각", "완료시각", "비고"]].copy()
            disp["등록시각"] = disp["등록시각"].str[:5]
            disp["호출시각"] = disp["호출시각"].str[:5]
            disp["완료시각"] = disp["완료시각"].str[:5]
            st.dataframe(disp, width="stretch", hide_index=True)


render_live_waiting_board()

st.write("")

# ==============================================================================
# 현장 수기 대리 등록 (QR 사용이 어려운 어르신·워크인 손님용)
# ==============================================================================
with st.expander("➕ 현장 수기 등록 (QR 사용이 어려운 손님 대리 접수)", expanded=False):
    with st.form("staff_manual_waiting_form", clear_on_submit=True):
        mc1, mc2, mc3, mc4 = st.columns([1.2, 0.8, 1.4, 0.8])
        with mc1:
            m_name = st.text_input("성함", placeholder="예: 김철수", max_chars=20)
        with mc2:
            m_party = st.number_input("인원", min_value=1, max_value=30, value=2, step=1)
        with mc3:
            m_phone = st.text_input("휴대폰 번호 (선택·문자발송용)", placeholder="010-1234-5678", max_chars=20)
        with mc4:
            st.write("")
            m_baby = st.checkbox("아기의자", value=False)
        m_memo = st.text_input("메모 (선택)", placeholder="예: 매장 앞 대기중", max_chars=60)
        m_sub = st.form_submit_button("현장 대기 추가", type="primary", width="stretch")

    if m_sub:
        if not m_name.strip():
            st.error("성함을 입력해 주세요.")
        else:
            digits, _ = normalize_phone(m_phone)
            if m_phone.strip() and not is_valid_mobile_digits(digits):
                st.error("휴대폰 번호 형식이 올바르지 않습니다. (번호가 없으면 비워두고 등록 가능)")
            else:
                ticket, is_existing, ahead, total_act = register_waiting_entry(
                    db_id=db_id,
                    name=m_name.strip(),
                    party_size=int(m_party),
                    phone=m_phone.strip(),
                    baby_chair=m_baby,
                    memo=m_memo.strip(),
                    source="수기",
                )
                if not is_existing and waiting_sms_enabled:
                    t_url = get_waiting_ticket_url(selected_store, ticket["대기ID"], app_cfg)
                    enqueue_waiting_sms(
                        db_id=db_id,
                        store_name=store_title,
                        event_type="registered",
                        ticket=ticket,
                        teams_ahead=ahead,
                        total_active=total_act,
                        store_phone=store_phone,
                        from_phone=from_phone,
                        ticket_url=t_url,
                        notify_ops_room=True,
                    )
                st.session_state["wait_flash_msg"] = (
                    f"이미 대기 중인 번호입니다 (#{int(ticket['대기번호']):02d} {ticket['성함']})."
                    if is_existing
                    else f"#{int(ticket['대기번호']):02d} {ticket['성함']}님 ({m_party}명) 등록 완료!"
                )
                st.rerun()

# ==============================================================================
# 매장 입구 QR 안내판 (미리보기 · A4 인쇄 HTML 다운로드)
# ==============================================================================
with st.expander("🖨️ 입구 QR 안내판 (A4 인쇄 · 코팅용)", expanded=False):
    qr_png = make_qr_png_bytes(qr_url)
    qc1, qc2 = st.columns([1.0, 2.0], vertical_alignment="center")
    with qc1:
        if qr_png:
            st.image(qr_png, caption=qr_url, width=210)
        else:
            st.info(f"QR 링크: {qr_url}")
    with qc2:
        st.markdown(f"**입구 QR 연결 주소**: `{qr_url}`")
        st.caption(
            "아래 버튼을 눌러 A4 인쇄용 HTML 파일을 내려받은 뒤, 크롬에서 열어 [A4 바로 인쇄] 버튼으로 출력해 코팅하시면 매장 입구 안내판으로 바로 쓰실 수 있습니다."
        )
        poster_html = build_a4_qr_poster_html(
            store_title=store_title,
            qr_url=qr_url,
            store_phone=store_phone,
            qr_png_bytes=qr_png,
            wait_notice=str(app_cfg.get("waiting_time_notice") or DEFAULT_WAIT_TIME_NOTICE).strip(),
        )
        st.download_button(
            "🖨️ 입구 QR 안내판 (A4 인쇄용 HTML 다운로드)",
            data=poster_html.encode("utf-8"),
            file_name=f"{store_title}_입구_웨이팅_QR안내판_A4.html",
            mime="text/html",
            type="primary",
            width="stretch",
        )
        st.link_button("📱 손님용 QR 화면 미리 열어보기", url=qr_url, width="stretch")
        st.link_button(
            "🖥️ 입구 태블릿(가로모드 키오스크) 미리 열어보기",
            url="https://bdgrill.kr/waiting-kiosk",
            width="stretch",
        )
        st.caption(
            "전용 접속 주소 요약 — ① 입구 손님 태블릿: `bdgrill.kr/waiting-kiosk` · ② 매장 호출 태블릿: `bdgrill.kr/waiting-board` · ③ 입구 QR 스캔: `bdgrill.kr/waiting`"
        )
