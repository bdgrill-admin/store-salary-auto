"""
================================================================================
[파일명] views/bot_control.py
[역할] 대표자/관리자 전용 '미니 PC 자동화 봇 관제' 페이지 (직관형 리스트 컨트롤 센터)
[설계 원칙]
  1. 상단 1줄 상태·제어 바: 미니 PC 연결 상태 · 활성 수 · 핵심 버튼 2개 + 기타 팝오버
  2. 1줄 리스트형 관제 보드: 2열 카드 대신 상시(2)·예약(7, 하루 시간표 순) 압축 리스트
  3. 운영자 언어 중심: 영문 파일명·PID·커밋 전문은 기본 행에서 숨기고 [정보] 팝오버로 분리
  4. 탭 3개 슬림 구성: [봇 제어] / [실행 이력 · 명령] / [연동 설정]
================================================================================
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from store_registry import (
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
)
from ui_styles import apply_base_theme
from bot_hub_utils import (
    AGENT_BOT_ID,
    BOT_KINDS,
    COMMAND_LABELS,
    TAB_BOT_REGISTRY,
    TAB_BOT_COMMANDS,
    TAB_BOT_LOGS,
    now_kst,
    parse_kst_dt,
    format_elapsed_kor,
    load_bot_hub_bundle,
    evaluate_agent_health,
    toggle_bot_enabled,
    enqueue_bot_command,
    cancel_pending_command,
    prune_completed_commands,
    save_bot_catalog_config,
    build_agent_env_snippet,
)

# 하루 운영 시간표 기준 정렬 순서
SCHEDULE_DISPLAY_ORDER = {
    "okpos_booking_sync": 1,
    "sns_bot": 2,
    "reviewnote_auto": 10,
    "naver_booking_alert": 20,
    "naver_review_auto": 30,
    "google_review_auto": 40,
    "haedamsun_order_bot": 50,
    "okpos_sales_sync": 60,
    "okpos_cash_settlement": 70,
    "okpos_menu_sales_sync": 80,
    "vendor_ledger_sync": 90,
}

# =========================================================================
# 1. 기본 테마 · 컴팩트 리스트 스타일 · 상단 헤더
# =========================================================================
apply_base_theme(max_width=1180)
st.markdown(
    """
    <style>
    .block-container, div[data-testid="stMainBlockContainer"] {
        padding-top: 1.5rem !important;
        padding-bottom: 2.2rem !important;
    }
    .bot-group-hdr {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        margin: 0.85rem 0 0.35rem 0.1rem;
    }
    .bot-group-title {
        font-size: 0.92rem;
        font-weight: 800;
        color: #0F172A;
        letter-spacing: -0.015em;
    }
    .bot-group-sub {
        font-size: 0.78rem;
        color: #64748B;
    }
    .bot-row-divider {
        border: 0;
        border-top: 1px solid #F1F5F9;
        margin: 0.32rem 0 !important;
    }
    .bot-name {
        font-size: 0.95rem;
        font-weight: 700;
        color: #0F172A;
        line-height: 1.28;
    }
    .bot-name-off {
        font-size: 0.95rem;
        font-weight: 700;
        color: #94A3B8;
        line-height: 1.28;
    }
    .bot-meta {
        font-size: 0.8rem;
        color: #64748B;
        line-height: 1.3;
        margin-top: 2px;
    }
    .bot-meta-err {
        font-size: 0.8rem;
        color: #DC2626;
        font-weight: 600;
        line-height: 1.3;
        margin-top: 2px;
    }
    .bot-status-line {
        font-size: 0.84rem;
        color: #475569;
        margin-top: 4px;
    }
    /* 리스트 행 버튼 높이를 슬림하게 통일 */
    .stButton > button,
    .stPopover > button {
        min-height: 2.15rem !important;
        padding-top: 0.25rem !important;
        padding-bottom: 0.25rem !important;
        font-size: 0.84rem !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

all_stores_map = load_all_stores(include_inactive=False)
store_names = list(all_stores_map.keys())

h1, h2, h3 = st.columns([2.9, 0.95, 0.65], vertical_alignment="center")
with h1:
    st.markdown('<div class="app-title">▪&nbsp;&nbsp;자동화 봇 관제</div>', unsafe_allow_html=True)
with h2:
    selected_store = st.selectbox(
        "관제 매장",
        store_names,
        index=0,
        label_visibility="collapsed",
        key="bot_ctrl_store_sel",
    )
with h3:
    if st.button("새로고침", icon=":material/refresh:", width="stretch", key="bot_ctrl_refresh"):
        load_bot_hub_bundle.clear()
        load_store_settings.clear()
        st.rerun()

store_cfg = all_stores_map[selected_store]
db_id = store_cfg.get("db_id", "")
app_cfg = load_store_settings(db_id, selected_store)
active_admin_pwd = str(app_cfg.get("admin_password", "0524")).strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()

# =========================================================================
# 2. 대표자 / 관리자 비밀번호 인증
# =========================================================================
if not st.session_state.get("authenticated", False):
    st.write("")
    _, c_mid, _ = st.columns([1.1, 1.4, 1.1])
    with c_mid:
        with st.container(border=True):
            st.markdown(f"#### [{store_title}] 대표자 / 관리자 전용")
            st.caption("미니 PC 자동화 봇 제어를 위해 관리자 비밀번호를 입력하세요.")
            with st.form("bot_ctrl_auth_form", border=False):
                pwd = st.text_input(
                    "관리자 비밀번호",
                    type="password",
                    placeholder="관리자 비밀번호 입력",
                    label_visibility="collapsed",
                )
                if st.form_submit_button("잠금 해제", type="primary", width="stretch"):
                    if pwd.strip() == active_admin_pwd:
                        st.session_state["authenticated"] = True
                        st.rerun()
                    else:
                        st.error("비밀번호가 일치하지 않습니다.")
    st.stop()

# =========================================================================
# 3. 시트 허브 데이터 로드
# =========================================================================
try:
    bundle = load_bot_hub_bundle(db_id, auto_seed=True)
except Exception as e:
    st.error(f"관제 데이터를 불러오지 못했습니다: {e}")
    if st.button("다시 시도", icon=":material/refresh:", type="primary"):
        load_bot_hub_bundle.clear()
        st.rerun()
    st.stop()

df_bots: pd.DataFrame = bundle["bots"]
df_cmds: pd.DataFrame = bundle["commands"]
df_logs: pd.DataFrame = bundle["logs"]
loaded_at: str = bundle["loaded_at"]

offline_alert_min = max(3, int(float(app_cfg.get("bot_offline_alert_min", "10") or 10)))
repo_url = str(app_cfg.get("bot_repo_url", "https://github.com/bdgrill-admin/bdgrill-mini-bots.git")).strip()
repo_branch = str(app_cfg.get("bot_repo_branch", "main")).strip() or "main"
auto_pull_on = str(app_cfg.get("bot_auto_pull", "TRUE")).strip().upper() == "TRUE"
poll_interval_sec = max(10, int(float(app_cfg.get("bot_poll_interval_sec", "15") or 15)))

health = evaluate_agent_health(df_bots, offline_alert_min=offline_alert_min)
short_commit = (health["commit"].split("|")[0].strip() if health["commit"] else "미확인")[:12]

managed_bots = df_bots[df_bots["봇ID"] != AGENT_BOT_ID].copy()
if not managed_bots.empty:
    managed_bots["_ord"] = managed_bots["봇ID"].map(lambda x: SCHEDULE_DISPLAY_ORDER.get(str(x).strip(), 99))
    managed_bots = managed_bots.sort_values("_ord", kind="stable").drop(columns=["_ord"]).reset_index(drop=True)

daemon_bots = managed_bots[managed_bots["구분"] == "상시데몬"].copy().reset_index(drop=True)
sched_bots = managed_bots[managed_bots["구분"] != "상시데몬"].copy().reset_index(drop=True)

enabled_cnt = int(managed_bots["사용여부"].sum()) if not managed_bots.empty else 0
total_cnt = len(managed_bots)
pending_cmds_df = (
    df_cmds[df_cmds["상태"].isin(["대기", "실행중"])].copy()
    if not df_cmds.empty
    else pd.DataFrame(columns=df_cmds.columns)
)
pending_cnt = len(pending_cmds_df)
error_bots_cnt = int((managed_bots["실행상태"] == "오류").sum()) if not managed_bots.empty else 0

# 직전 액션 피드백 (경량 toast + 간결 배너)
flash = st.session_state.pop("bot_ctrl_flash", None)
if flash:
    level_f, msg_f = flash
    if level_f == "success":
        st.toast(msg_f, icon=":material/check_circle:")
    elif level_f == "warning":
        st.toast(msg_f, icon=":material/warning:")
    else:
        st.toast(msg_f, icon=":material/info:")


def _set_flash_and_rerun(level: str, message: str):
    st.session_state["bot_ctrl_flash"] = (level, message)
    st.rerun()


def _format_last_run_compact(raw_ts: str, raw_result: str, is_daemon: bool) -> str:
    dt = parse_kst_dt(raw_ts)
    if dt is None:
        return "아직 실행 이력 없음"
    if is_daemon:
        _, elapsed_lbl = format_elapsed_kor(dt)
        return f"정상 응답 ({elapsed_lbl})"
    today_kst = now_kst().date()
    time_part = dt.strftime("%H:%M")
    date_part = f"오늘 {time_part}" if dt.date() == today_kst else dt.strftime("%m/%d %H:%M")
    res_txt = str(raw_result or "").strip()
    if res_txt and res_txt != "대기":
        return f"최근 {date_part} {res_txt}"
    return f"최근 {date_part}"


def _inline_status_badge(raw_status: str, enabled: bool) -> str:
    s = str(raw_status or "").strip()
    if not enabled:
        return ":gray-badge[:material/pause_circle: 꺼짐]"
    if s in ("실행중", "온라인", "정상"):
        return ":green-badge[:material/check_circle: 실행중]"
    if s in ("대기중", "대기", "예약대기"):
        return ":blue-badge[:material/schedule: 대기중]"
    if s in ("업데이트중", "재시작중"):
        return ":orange-badge[:material/sync: 처리중]"
    if s == "오류":
        return ":red-badge[:material/error: 오류]"
    if s in ("중지됨", "종료"):
        return ":orange-badge[:material/stop_circle: 중지됨]"
    return ":gray-badge[:material/link_off: 미연결]"


# =========================================================================
# 4. 상단 1줄 상태 요약 & 핵심 제어 바
# =========================================================================
with st.container(border=True):
    bar_left, bar_right = st.columns([2.2, 1.8], vertical_alignment="center")
    with bar_left:
        if health["state"] == "online":
            pc_badge = ":green-badge[:material/check_circle: 미니 PC 정상 연결]"
        elif health["state"] == "warn":
            pc_badge = ":orange-badge[:material/schedule: 미니 PC 응답 지연]"
        elif health["state"] in ("offline", "error"):
            pc_badge = ":red-badge[:material/error: 미니 PC 연결 끊김]"
        else:
            pc_badge = ":gray-badge[:material/link_off: 미니 PC 연결 대기]"

        badges_line = f"{pc_badge}  :blue-badge[활성 {enabled_cnt}/{total_cnt}]"
        if error_bots_cnt > 0:
            badges_line += f"  :red-badge[오류 {error_bots_cnt}건]"
        if pending_cnt > 0:
            badges_line += f"  :orange-badge[명령 처리중 {pending_cnt}건]"
        st.markdown(badges_line)

        sub_parts = [
            f"응답 {health['elapsed_label']}",
            f"버전 {short_commit}",
            f"자동업데이트 {'켜짐' if auto_pull_on else '꺼짐'}",
            f"조회 {loaded_at[11:16]}",
        ]
        st.markdown(f'<div class="bot-status-line">{" · ".join(sub_parts)}</div>', unsafe_allow_html=True)

    with bar_right:
        with st.container(horizontal=True, horizontal_alignment="right"):
            if st.button(
                "최신 코드 반영",
                type="primary",
                icon=":material/system_update_alt:",
                key="btn_global_git_pull_restart",
            ):
                cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "GIT_PULL_RESTART", params=f"branch={repo_branch}")
                if dup:
                    _set_flash_and_rerun("warning", "이미 최신 코드 반영이 대기 중입니다.")
                _set_flash_and_rerun("success", "최신 코드 반영을 요청했습니다. (30초 내 자동 처리)")

            if st.button(
                "전체 재시작",
                icon=":material/restart_alt:",
                key="btn_global_restart_all",
            ):
                cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "RESTART_ALL")
                if dup:
                    _set_flash_and_rerun("warning", "이미 전체 재시작이 대기 중입니다.")
                _set_flash_and_rerun("success", "전체 상시 봇 재시작을 요청했습니다. (30초 내 자동 처리)")

            with st.popover("기타", icon=":material/more_horiz:"):
                st.caption(f"호스트: {health['host_pid']} · 커밋: {health['commit']}")
                if st.button("코드만 동기화 (재시작 없음)", icon=":material/download:", width="stretch", key="btn_pull_only"):
                    _, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "GIT_PULL_ONLY", params=f"branch={repo_branch}")
                    _set_flash_and_rerun("warning" if dup else "success", "이미 대기 중입니다." if dup else "코드 동기화를 요청했습니다.")
                if st.button("미니 PC 생존 · 버전 점검", icon=":material/radar:", width="stretch", key="btn_ping"):
                    _, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "PING")
                    _set_flash_and_rerun("warning" if dup else "success", "이미 점검 요청이 대기 중입니다." if dup else "생존 점검을 요청했습니다.")
                if st.button("봇 ON/OFF 설정 즉시 동기화", icon=":material/sync:", width="stretch", key="btn_sync_cfg"):
                    _, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "SYNC_CONFIG")
                    _set_flash_and_rerun("warning" if dup else "success", "이미 동기화 대기 중입니다." if dup else "설정 동기화를 요청했습니다.")

if health["state"] == "offline":
    st.error(
        f"미니 PC가 {health['elapsed_label']} 동안 응답이 없습니다. 전원·인터넷 연결을 확인해 주세요.",
        icon=":material/error:",
    )
elif health["state"] == "unlinked":
    st.info(
        "미니 PC 관제 에이전트가 아직 연결되지 않았습니다. [연동 설정] 탭의 안내에 따라 최초 1회 연결해 주세요.",
        icon=":material/info:",
    )

# =========================================================================
# 5. 3개 슬림 탭 구성
# =========================================================================
log_tab_lbl = f"실행 이력 · 명령 (대기 {pending_cnt})" if pending_cnt else "실행 이력 · 명령"
tab_bots, tab_history, tab_cfg = st.tabs(["봇 제어", log_tab_lbl, "연동 설정"])

# -------------------------------------------------------------------------
# [탭 1] 초직관 1줄 리스트형 봇 제어 보드
# -------------------------------------------------------------------------
with tab_bots:
    def _render_bot_row(row: pd.Series, is_daemon: bool, show_divider: bool):
        bid = str(row["봇ID"]).strip()
        bname = str(row["봇이름"]).strip() or bid
        bkind = str(row["구분"]).strip()
        bscript = str(row["스크립트경로"]).strip() or "-"
        bsched = str(row["실행스케줄"]).strip() or "-"
        benabled = bool(row["사용여부"])
        bstatus = str(row["실행상태"]).strip()
        blast = str(row["마지막실행"]).strip()
        bres = str(row["마지막결과"]).strip()
        bmsg = str(row["최근메시지"]).strip()
        btopic = str(row["텔레그램토픽"]).strip()
        bpid = str(row["PID_호스트"]).strip()
        bmemo = str(row["메모"]).strip()

        if show_divider:
            st.markdown('<hr class="bot-row-divider">', unsafe_allow_html=True)

        c_status, c_info, c_act = st.columns([0.9, 3.0, 1.9], vertical_alignment="center")

        with c_status:
            st.markdown(_inline_status_badge(bstatus, benabled))

        with c_info:
            name_cls = "bot-name" if benabled else "bot-name-off"
            last_txt = _format_last_run_compact(blast, bres, is_daemon=is_daemon)
            if bstatus == "오류" and bmsg:
                meta_html = f'<div class="bot-meta-err">{bsched} · {bmsg[:60]}</div>'
            elif not benabled:
                meta_html = f'<div class="bot-meta">{bsched} · 일시정지 상태</div>'
            else:
                meta_html = f'<div class="bot-meta">{bsched} · {last_txt}</div>'
            st.markdown(f'<div class="{name_cls}">{bname}</div>{meta_html}', unsafe_allow_html=True)

        with c_act:
            with st.container(horizontal=True, horizontal_alignment="right"):
                if is_daemon:
                    if st.button(
                        "재시작",
                        icon=":material/restart_alt:",
                        key=f"btn_restart_{bid}",
                        disabled=not benabled,
                    ):
                        _, dup = enqueue_bot_command(db_id, bid, "RESTART_BOT")
                        _set_flash_and_rerun(
                            "warning" if dup else "success",
                            f"[{bname}] 이미 재시작 대기 중입니다." if dup else f"[{bname}] 재시작을 요청했습니다.",
                        )
                else:
                    if st.button(
                        "지금 실행",
                        icon=":material/play_arrow:",
                        key=f"btn_run_now_{bid}",
                        disabled=not benabled,
                    ):
                        _, dup = enqueue_bot_command(db_id, bid, "RUN_NOW")
                        _set_flash_and_rerun(
                            "warning" if dup else "success",
                            f"[{bname}] 이미 실행 대기 중입니다." if dup else f"[{bname}] 즉시 실행을 요청했습니다.",
                        )

                if benabled:
                    if st.button("끄기", key=f"btn_disable_{bid}"):
                        ok, _ = toggle_bot_enabled(db_id, bid, bname, bkind, enabled=False)
                        _set_flash_and_rerun("info" if ok else "warning", f"[{bname}] 일시정지(OFF)로 변경했습니다.")
                else:
                    if st.button("켜기", type="primary", key=f"btn_enable_{bid}"):
                        ok, _ = toggle_bot_enabled(db_id, bid, bname, bkind, enabled=True)
                        _set_flash_and_rerun("success" if ok else "warning", f"[{bname}] 다시 켜기(ON)로 변경했습니다.")

                with st.popover("정보"):
                    st.markdown(f"**{bname}**")
                    if bmemo:
                        st.caption(bmemo)
                    st.caption(f"상태 메모: {bmsg or '-'}")
                    st.caption(f"텔레그램 토픽: {btopic or '-'}")
                    st.caption(f"실행 파일: `{bscript}` ({bid})")
                    if bpid:
                        st.caption(f"프로세스: `{bpid}`")

    # 그룹 1: 상시 실행 봇
    st.markdown(
        f'<div class="bot-group-hdr">'
        f'<span class="bot-group-title">상시 실행 ({len(daemon_bots)})</span>'
        f'<span class="bot-group-sub">24시간 자동 가동 · 코드 수정 시 자동 재시작</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    with st.container(border=True):
        if daemon_bots.empty:
            st.caption("등록된 상시 실행 봇이 없습니다.")
        else:
            for idx in range(len(daemon_bots)):
                _render_bot_row(daemon_bots.iloc[idx], is_daemon=True, show_divider=(idx > 0))

    # 그룹 2: 예약 실행 봇 (하루 시간표 순)
    st.markdown(
        f'<div class="bot-group-hdr">'
        f'<span class="bot-group-title">예약 실행 ({len(sched_bots)})</span>'
        f'<span class="bot-group-sub">하루 시간표 순 · 필요할 때 [지금 실행] 가능</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    with st.container(border=True):
        if sched_bots.empty:
            st.caption("등록된 예약 실행 봇이 없습니다.")
        else:
            for idx in range(len(sched_bots)):
                _render_bot_row(sched_bots.iloc[idx], is_daemon=False, show_divider=(idx > 0))

# -------------------------------------------------------------------------
# [탭 2] 실행 이력 · 원격 명령 통합
# -------------------------------------------------------------------------
with tab_history:
    # 대기/진행 중 명령이 있을 때만 상단 표시
    if not pending_cmds_df.empty:
        st.markdown(
            f'<div class="bot-group-hdr">'
            f'<span class="bot-group-title">처리 중인 원격 명령 ({pending_cnt})</span>'
            f'<span class="bot-group-sub">최대 {poll_interval_sec}초 내 미니 PC가 자동 처리합니다</span>'
            f'</div>',
            unsafe_allow_html=True,
        )
        with st.container(border=True):
            for idx, (_, crow) in enumerate(pending_cmds_df.iterrows()):
                if idx > 0:
                    st.markdown('<hr class="bot-row-divider">', unsafe_allow_html=True)
                cid = str(crow["명령ID"]).strip()
                ctarget = str(crow["대상봇ID"]).strip()
                ctype = str(crow["명령종류"]).strip()
                cstatus = str(crow["상태"]).strip()
                creq_at = str(crow["요청시각"]).strip()
                clabel = COMMAND_LABELS.get(ctype, ctype)

                pc1, pc2 = st.columns([3.5, 0.9], vertical_alignment="center")
                with pc1:
                    st.markdown(f"**{clabel}** · `{ctarget}`")
                    st.caption(f"요청 시각: {creq_at}")
                with pc2:
                    if cstatus == "대기":
                        if st.button("취소", icon=":material/cancel:", width="stretch", key=f"cancel_{cid}"):
                            ok = cancel_pending_command(db_id, cid)
                            _set_flash_and_rerun("info" if ok else "warning", "대기 명령을 취소했습니다." if ok else "이미 처리 시작되었습니다.")
                    else:
                        st.markdown(":orange-badge[:material/sync: 처리중]")

    # 실행 · 오류 로그
    st.markdown(
        f'<div class="bot-group-hdr">'
        f'<span class="bot-group-title">최근 실행 · 오류 로그 ({len(df_logs)})</span>'
        f'<span class="bot-group-sub">최신 순</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    f1, f2 = st.columns([2.2, 1.4], vertical_alignment="bottom")
    with f1:
        sel_level = st.segmented_control(
            "로그 구분",
            options=["전체", "ERROR", "WARN", "SUCCESS", "INFO"],
            default="전체",
            label_visibility="collapsed",
            key="bot_log_level_filter",
        )
    with f2:
        bot_name_map = dict(zip(df_bots["봇ID"].astype(str), df_bots["봇이름"].astype(str))) if not df_bots.empty else {}
        log_bot_opts = ["전체 봇"] + [x for x in df_bots["봇ID"].astype(str).unique().tolist() if x]
        sel_log_bot = st.selectbox(
            "봇 필터",
            options=log_bot_opts,
            format_func=lambda x: "전체 봇" if x == "전체 봇" else bot_name_map.get(x, x),
            index=0,
            label_visibility="collapsed",
            key="bot_log_bot_filter",
        )

    filtered_logs = df_logs.copy()
    if not filtered_logs.empty:
        if sel_level and sel_level != "전체":
            filtered_logs = filtered_logs[filtered_logs["레벨"].str.upper() == sel_level]
        if sel_log_bot != "전체 봇":
            filtered_logs = filtered_logs[filtered_logs["봇ID"] == sel_log_bot]

    if filtered_logs.empty:
        st.caption("표시할 실행 로그가 없습니다.")
    else:
        show_log_cols = [c for c in ["발생시각", "봇이름", "레벨", "이벤트", "소요초", "상세내용"] if c in filtered_logs.columns]
        st.dataframe(filtered_logs[show_log_cols].head(150), hide_index=True, width="stretch")

    # 원격 명령 이력 (접힘)
    with st.expander(f"원격 명령 처리 이력 ({len(df_cmds)}건)", icon=":material/history:"):
        if df_cmds.empty:
            st.caption("아직 명령 이력이 없습니다.")
        else:
            disp_cmds = df_cmds.copy()
            disp_cmds["명령내용"] = disp_cmds["명령종류"].map(lambda x: COMMAND_LABELS.get(x, x))
            st.dataframe(
                disp_cmds[["요청시각", "대상봇ID", "명령내용", "상태", "처리시각", "결과메시지"]].head(50),
                hide_index=True,
                width="stretch",
            )
            if len(df_cmds) > 30:
                if st.button("오래된 완료 명령 정리 (최근 30건 유지)", icon=":material/cleaning_services:", key="btn_prune_cmds"):
                    removed = prune_completed_commands(db_id, keep_recent=30)
                    _set_flash_and_rerun("info", f"완료된 명령 {removed}건을 정리했습니다.")

    with st.expander("고급: 직접 원격 명령 보내기", icon=":material/terminal:"):
        bot_id_choices = list(df_bots["봇ID"].astype(str).tolist()) if not df_bots.empty else [AGENT_BOT_ID]
        with st.form("manual_cmd_form"):
            mc1, mc2 = st.columns(2)
            sel_target = mc1.selectbox("대상 봇", options=bot_id_choices, index=0)
            sel_cmd = mc2.selectbox(
                "명령 종류",
                options=list(COMMAND_LABELS.keys()),
                format_func=lambda k: COMMAND_LABELS[k],
            )
            in_param = st.text_input("추가 옵션 (선택)", placeholder="예: branch=main")
            if st.form_submit_button("명령 보내기", type="primary", width="stretch"):
                _, dup = enqueue_bot_command(db_id, sel_target, sel_cmd, params=in_param.strip())
                _set_flash_and_rerun("warning" if dup else "success", "동일 명령이 대기 중입니다." if dup else "원격 명령을 등록했습니다.")

# -------------------------------------------------------------------------
# [탭 3] 연동 설정 (Git 저장소 · 봇 목록 편집 · .env 스니펫)
# -------------------------------------------------------------------------
with tab_cfg:
    st.markdown(
        '<div class="bot-group-hdr">'
        '<span class="bot-group-title">Private Git 저장소 · 자동 동기화 정책</span>'
        '<span class="bot-group-sub">출퇴근 웹앱과 분리 운영</span>'
        '</div>',
        unsafe_allow_html=True,
    )
    with st.form("bot_git_policy_form"):
        with st.container(border=True):
            g1, g2 = st.columns([2.4, 0.8])
            in_repo_url = g1.text_input(
                "봇 전용 Private 저장소 URL",
                value=repo_url,
                placeholder="https://github.com/bdgrill-admin/bdgrill-mini-bots.git",
            )
            in_repo_branch = g2.text_input("브랜치", value=repo_branch, placeholder="main")

            g3, g4, g5 = st.columns([1.4, 1.0, 1.0], vertical_alignment="bottom")
            in_auto_pull = g3.checkbox("새 커밋 감지 시 자동 업데이트·재시작", value=auto_pull_on)
            in_poll_sec = g4.number_input("폴링 주기 (초)", min_value=10, max_value=300, value=poll_interval_sec, step=5)
            in_offline_min = g5.number_input("오프라인 경고 기준 (분)", min_value=3, max_value=60, value=offline_alert_min, step=1)

        if st.form_submit_button(f"[{store_title}] 연동 정책 저장", type="primary", width="stretch"):
            update_store_setting_keys(
                db_id,
                {
                    "bot_repo_url": in_repo_url.strip(),
                    "bot_repo_branch": in_repo_branch.strip() or "main",
                    "bot_auto_pull": "TRUE" if in_auto_pull else "FALSE",
                    "bot_poll_interval_sec": str(int(in_poll_sec)),
                    "bot_offline_alert_min": str(int(in_offline_min)),
                },
                store_name=selected_store,
            )
            load_store_settings.clear()
            _set_flash_and_rerun("success", "연동 정책을 저장했습니다.")

    st.markdown(
        f'<div class="bot-group-hdr">'
        f'<span class="bot-group-title">등록 봇 목록 편집 ({len(df_bots)}행)</span>'
        f'<span class="bot-group-sub">신규 봇 추가 · 스케줄 문구 수정 (실시간 상태 보존)</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    edit_cols = ["봇ID", "봇이름", "구분", "스크립트경로", "실행스케줄", "사용여부", "텔레그램토픽", "메모"]
    editor_src = df_bots[edit_cols].copy()

    with st.form("bot_catalog_editor_form"):
        edited_df = st.data_editor(
            editor_src,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            column_config={
                "봇ID": st.column_config.TextColumn("봇ID", required=True, width="medium"),
                "봇이름": st.column_config.TextColumn("봇 이름", required=True, width="medium"),
                "구분": st.column_config.SelectboxColumn("구분", options=BOT_KINDS, required=True, width="small"),
                "스크립트경로": st.column_config.TextColumn("실행 파일", width="medium"),
                "실행스케줄": st.column_config.TextColumn("실행 스케줄", width="medium"),
                "사용여부": st.column_config.CheckboxColumn("사용", width="small"),
                "텔레그램토픽": st.column_config.TextColumn("관제 토픽", width="small"),
                "메모": st.column_config.TextColumn("설명", width="large"),
            },
            key="bot_catalog_data_editor",
        )
        if st.form_submit_button("봇 목록 저장", type="primary", width="stretch"):
            saved_cnt = save_bot_catalog_config(db_id, edited_df)
            _set_flash_and_rerun("success", f"봇 목록 {saved_cnt}건을 저장했습니다.")

    with st.expander("미니 PC 연동 정보 · .env 스니펫 보기", icon=":material/settings:"):
        st.caption(f"시트 ID: `{db_id}` · 탭: `{TAB_BOT_REGISTRY}`, `{TAB_BOT_COMMANDS}`, `{TAB_BOT_LOGS}`")
        st.code(build_agent_env_snippet(selected_store, db_id, app_cfg), language="ini")
