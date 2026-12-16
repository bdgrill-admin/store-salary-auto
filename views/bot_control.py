"""
================================================================================
[파일명] views/bot_control.py
[역할] 대표자/관리자 전용 '미니 PC 자동화 봇 관제 · Git 원격 업데이트' 페이지
[주요 기능]
  1. 미니 PC 관제 에이전트 생존 상태(하트비트) · 실행 커밋 버전 · 대기 명령 현황 요약
  2. 원클릭 원격 제어: 최신 코드 업데이트(git pull + 상시봇 재시작) · 전체 재시작 · 생존 점검
  3. 봇별 상태 카드: 상시 데몬 / 예약 작업 구분, ON/OFF 전환, 즉시 1회 실행, 개별 재시작
  4. 원격 명령 큐 모니터링 및 대기 명령 취소 · 이력 정리
  5. 실행/오류 로그 필터 조회 · 전용 Private Git 저장소 설정 · 봇 카탈로그 편집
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
from ui_styles import apply_base_theme, render_section_banner
from bot_hub_utils import (
    AGENT_BOT_ID,
    BOT_KINDS,
    COMMAND_LABELS,
    TAB_BOT_REGISTRY,
    TAB_BOT_COMMANDS,
    TAB_BOT_LOGS,
    load_bot_hub_bundle,
    evaluate_agent_health,
    toggle_bot_enabled,
    enqueue_bot_command,
    cancel_pending_command,
    prune_completed_commands,
    save_bot_catalog_config,
    build_agent_env_snippet,
)

# =========================================================================
# 1. 기본 테마 · 상단 헤더 · 매장 선택
# =========================================================================
apply_base_theme(max_width=1360)

all_stores_map = load_all_stores(include_inactive=False)
store_names = list(all_stores_map.keys())

h1, h2, h3 = st.columns([2.7, 1.0, 0.7], vertical_alignment="center")
with h1:
    st.markdown(
        """
        <div style="padding:0.1rem 0 0.35rem 0;">
            <div class="app-title">▪&nbsp;&nbsp;자동화 봇 관제</div>
            <div class="app-subtitle">미니 PC 상시·예약 봇 상태 모니터링 · ON/OFF · 전용 Private Git 원격 업데이트</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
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
# 2. 대표자 / 관리자 비밀번호 인증 (환경설정과 인증 세션 공유)
# =========================================================================
if not st.session_state.get("authenticated", False):
    st.write("")
    _, c_mid, _ = st.columns([1.1, 1.4, 1.1])
    with c_mid:
        with st.container(border=True):
            st.markdown(f"#### [{store_title}] 대표자 / 관리자 전용")
            st.caption("미니 PC 자동화 봇 제어 및 원격 코드 업데이트를 위해 관리자 비밀번호를 입력하세요.")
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
    st.error(f"구글 시트 봇 관제 허브를 불러오지 못했습니다: {e}")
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
poll_interval_sec = max(15, int(float(app_cfg.get("bot_poll_interval_sec", "30") or 30)))

health = evaluate_agent_health(df_bots, offline_alert_min=offline_alert_min)

managed_bots = df_bots[df_bots["봇ID"] != AGENT_BOT_ID].copy()
daemon_bots = managed_bots[managed_bots["구분"] == "상시데몬"].copy()
sched_bots = managed_bots[managed_bots["구분"] != "상시데몬"].copy()

enabled_cnt = int(managed_bots["사용여부"].sum()) if not managed_bots.empty else 0
total_cnt = len(managed_bots)
pending_cmds_df = (
    df_cmds[df_cmds["상태"].isin(["대기", "실행중"])].copy()
    if not df_cmds.empty
    else pd.DataFrame(columns=df_cmds.columns)
)
pending_cnt = len(pending_cmds_df)
error_bots_cnt = (
    int((managed_bots["실행상태"] == "오류").sum())
    if not managed_bots.empty
    else 0
)

# 직전 액션 피드백 표시
flash = st.session_state.pop("bot_ctrl_flash", None)
if flash:
    level_f, msg_f = flash
    if level_f == "success":
        st.success(msg_f)
    elif level_f == "warning":
        st.warning(msg_f)
    else:
        st.info(msg_f)


def _set_flash_and_rerun(level: str, message: str):
    st.session_state["bot_ctrl_flash"] = (level, message)
    st.rerun()


def _status_badge_spec(raw_status: str, enabled: bool) -> tuple[str, str, str]:
    s = str(raw_status or "").strip()
    if not enabled:
        return "일시정지(OFF)", "gray", ":material/pause_circle:"
    if s in ("실행중", "온라인", "정상"):
        return s, "green", ":material/check_circle:"
    if s in ("대기중", "대기", "예약대기"):
        return s, "blue", ":material/schedule:"
    if s in ("업데이트중", "재시작중"):
        return s, "orange", ":material/sync:"
    if s == "오류":
        return "오류", "red", ":material/error:"
    if s in ("중지됨", "종료"):
        return s, "orange", ":material/stop_circle:"
    return s or "미연결", "gray", ":material/link_off:"


# =========================================================================
# 4. 상단 KPI 요약 & 미니 PC 원격 통합 제어 바
# =========================================================================
k1, k2, k3, k4 = st.columns(4)
with k1:
    with st.container(border=True):
        st.caption("미니 PC 관제 에이전트")
        st.badge(
            health["label"],
            color=health["color"],
            icon=":material/check_circle:" if health["state"] == "online" else ":material/sensors:",
        )
        st.caption(f"최근 응답: {health['elapsed_label']} · {health['host_pid']}")
with k2:
    with st.container(border=True):
        st.caption("동기화 코드 버전")
        st.markdown(f"**`{health['commit']}`**")
        st.caption(f"브랜치 `{repo_branch}` · 자동 Pull {'ON' if auto_pull_on else 'OFF'}")
with k3:
    with st.container(border=True):
        st.caption("관리 대상 자동화 봇")
        st.markdown(f"**{enabled_cnt} / {total_cnt}개 활성**")
        err_txt = f" · 오류 {error_bots_cnt}건" if error_bots_cnt else " · 오류 없음"
        st.caption(f"상시 {len(daemon_bots)} · 예약 {len(sched_bots)}{err_txt}")
with k4:
    with st.container(border=True):
        st.caption("원격 명령 대기열")
        st.markdown(f"**대기·진행 {pending_cnt}건**")
        st.caption(f"마지막 조회: {loaded_at[11:]} (폴링 {poll_interval_sec}초)")

if health["state"] == "unlinked":
    st.info(
        f"[{store_title}] 1단계 통합관리 웹앱 관제 허브가 활성화되었습니다. "
        f"구글 시트(`{TAB_BOT_REGISTRY}`, `{TAB_BOT_COMMANDS}`, `{TAB_BOT_LOGS}`)가 준비되었으며, "
        "2단계 미니 PC 에이전트 연동이 완료되면 아래 원격 버튼과 ON/OFF 스위치가 미니 PC에 즉시 반영됩니다."
    )
elif health["state"] == "offline":
    st.error(
        f"미니 PC 에이전트가 {health['elapsed_label']} 이후 응답이 없습니다 "
        f"(마지막 하트비트: {health['last_seen']}). 미니 PC 전원·인터넷 또는 에이전트 실행 상태를 확인해 주세요."
    )
elif health["state"] == "warn":
    st.warning(f"미니 PC 응답이 지연되고 있습니다 ({health['elapsed_label']}). 잠시 후 새로고침하거나 점검 명령을 보내보세요.")

# 원격 통합 액션 바
with st.container(border=True):
    st.markdown("**미니 PC 원격 통합 명령**")
    with st.container(horizontal=True):
        if st.button(
            "최신 코드 업데이트 · 상시봇 재시작",
            type="primary",
            icon=":material/system_update_alt:",
            key="btn_global_git_pull_restart",
        ):
            cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "GIT_PULL_RESTART", params=f"branch={repo_branch}")
            if dup:
                _set_flash_and_rerun("warning", f"이미 동일한 업데이트 명령({cmd_id})이 대기 중입니다.")
            _set_flash_and_rerun("success", f"최신 코드 업데이트 및 상시봇 재시작 명령({cmd_id})을 미니 PC 명령큐에 등록했습니다.")

        if st.button(
            "코드만 동기화",
            icon=":material/download:",
            key="btn_global_git_pull_only",
        ):
            cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "GIT_PULL_ONLY", params=f"branch={repo_branch}")
            if dup:
                _set_flash_and_rerun("warning", f"이미 동일한 코드 동기화 명령({cmd_id})이 대기 중입니다.")
            _set_flash_and_rerun("success", f"코드 동기화 명령({cmd_id})을 등록했습니다.")

        if st.button(
            "전체 상시봇 재시작",
            icon=":material/restart_alt:",
            key="btn_global_restart_all",
        ):
            cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "RESTART_ALL")
            if dup:
                _set_flash_and_rerun("warning", f"이미 전체 재시작 명령({cmd_id})이 대기 중입니다.")
            _set_flash_and_rerun("success", f"전체 상시봇 재시작 명령({cmd_id})을 등록했습니다.")

        if st.button(
            "미니 PC 생존 · 버전 점검",
            icon=":material/radar:",
            key="btn_global_ping",
        ):
            cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "PING")
            if dup:
                _set_flash_and_rerun("warning", f"이미 생존 점검 명령({cmd_id})이 대기 중입니다.")
            _set_flash_and_rerun("success", f"미니 PC 생존·버전 점검 명령({cmd_id})을 등록했습니다.")

        if st.button(
            "설정 즉시 동기화",
            icon=":material/sync:",
            key="btn_global_sync_cfg",
        ):
            cmd_id, dup = enqueue_bot_command(db_id, AGENT_BOT_ID, "SYNC_CONFIG")
            if dup:
                _set_flash_and_rerun("warning", f"이미 설정 동기화 명령({cmd_id})이 대기 중입니다.")
            _set_flash_and_rerun("success", f"봇 설정 즉시 동기화 명령({cmd_id})을 등록했습니다.")

# =========================================================================
# 5. 메인 탭 구성
# =========================================================================
tab_bots, tab_cmds, tab_logs, tab_cfg = st.tabs(
    [
        f"봇 상태 · 제어 ({total_cnt})",
        f"원격 명령 큐 (대기 {pending_cnt})",
        f"실행 · 오류 로그 ({len(df_logs)})",
        "Git 저장소 · 봇 목록 설정",
    ]
)

# -------------------------------------------------------------------------
# [탭 1] 봇 상태 · 제어 카드 대시보드
# -------------------------------------------------------------------------
with tab_bots:
    def _render_bot_card(row: pd.Series, is_daemon: bool):
        bid = str(row["봇ID"]).strip()
        bname = str(row["봇이름"]).strip() or bid
        bkind = str(row["구분"]).strip()
        bscript = str(row["스크립트경로"]).strip() or "-"
        bsched = str(row["실행스케줄"]).strip() or "-"
        benabled = bool(row["사용여부"])
        bstatus = str(row["실행상태"]).strip()
        blast = str(row["마지막실행"]).strip() or "기록 없음"
        bres = str(row["마지막결과"]).strip() or "대기"
        bmsg = str(row["최근메시지"]).strip() or "-"
        btopic = str(row["텔레그램토픽"]).strip()
        bmemo = str(row["메모"]).strip()

        badge_lbl, badge_col, badge_ico = _status_badge_spec(bstatus, benabled)

        with st.container(border=True):
            top_l, top_r = st.columns([2.2, 1.2], vertical_alignment="center")
            with top_l:
                st.markdown(f"**{bname}**")
                st.caption(f"`{bid}` · `{bscript}`")
            with top_r:
                with st.container(horizontal=True, horizontal_alignment="right"):
                    st.badge(badge_lbl, color=badge_col, icon=badge_ico)

            meta_parts = [f"스케줄: **{bsched}**", f"최근 실행: {blast} ({bres})"]
            if btopic:
                meta_parts.append(f"관제 토픽: `{btopic}`")
            st.caption("  |  ".join(meta_parts))
            st.caption(f"상태 메모: {bmsg}")
            if bmemo:
                st.caption(f"설명: {bmemo}")

            with st.container(horizontal=True):
                if is_daemon:
                    if st.button(
                        "재시작",
                        icon=":material/restart_alt:",
                        key=f"btn_restart_{bid}",
                        disabled=not benabled,
                    ):
                        cid, dup = enqueue_bot_command(db_id, bid, "RESTART_BOT")
                        if dup:
                            _set_flash_and_rerun("warning", f"[{bname}] 이미 재시작 명령({cid})이 대기 중입니다.")
                        _set_flash_and_rerun("success", f"[{bname}] 재시작 명령({cid})을 등록했습니다.")
                else:
                    if st.button(
                        "즉시 1회 실행",
                        icon=":material/play_arrow:",
                        key=f"btn_run_now_{bid}",
                        disabled=not benabled,
                    ):
                        cid, dup = enqueue_bot_command(db_id, bid, "RUN_NOW")
                        if dup:
                            _set_flash_and_rerun("warning", f"[{bname}] 이미 즉시 실행 명령({cid})이 대기 중입니다.")
                        _set_flash_and_rerun("success", f"[{bname}] 즉시 실행 명령({cid})을 등록했습니다.")

                if benabled:
                    if st.button(
                        "일시정지(OFF)",
                        icon=":material/pause_circle:",
                        key=f"btn_disable_{bid}",
                    ):
                        ok, msg = toggle_bot_enabled(db_id, bid, bname, bkind, enabled=False)
                        _set_flash_and_rerun("success" if ok else "warning", msg)
                else:
                    if st.button(
                        "다시 켜기(ON)",
                        type="primary",
                        icon=":material/play_circle:",
                        key=f"btn_enable_{bid}",
                    ):
                        ok, msg = toggle_bot_enabled(db_id, bid, bname, bkind, enabled=True)
                        _set_flash_and_rerun("success" if ok else "warning", msg)

    # 섹션 A: 상시 가동 데몬
    render_section_banner(
        "상시 가동 봇 (24시간 백그라운드 데몬)",
        badge=f"{len(daemon_bots)}개",
        subtitle="코드 업데이트 시 미니 PC 에이전트가 변경된 데몬만 자동 재시작합니다.",
        accent="emerald",
    )
    if daemon_bots.empty:
        st.caption("등록된 상시 데몬 봇이 없습니다. [Git 저장소 · 봇 목록 설정] 탭에서 추가할 수 있습니다.")
    else:
        for i in range(0, len(daemon_bots), 2):
            cols = st.columns(2)
            for j in range(2):
                if i + j < len(daemon_bots):
                    with cols[j]:
                        _render_bot_card(daemon_bots.iloc[i + j], is_daemon=True)

    # 섹션 B: 예약 실행 봇
    render_section_banner(
        "예약 실행 봇 (정기 스케줄 작업)",
        badge=f"{len(sched_bots)}개",
        subtitle="지정 시각 자동 실행 외에 필요할 때 원격으로 즉시 1회 실행하거나 일시정지할 수 있습니다.",
        accent="blue",
    )
    if sched_bots.empty:
        st.caption("등록된 예약 실행 봇이 없습니다.")
    else:
        for i in range(0, len(sched_bots), 2):
            cols = st.columns(2)
            for j in range(2):
                if i + j < len(sched_bots):
                    with cols[j]:
                        _render_bot_card(sched_bots.iloc[i + j], is_daemon=False)

# -------------------------------------------------------------------------
# [탭 2] 원격 명령 큐
# -------------------------------------------------------------------------
with tab_cmds:
    render_section_banner(
        "대기 · 실행 중인 원격 명령",
        badge=f"{pending_cnt}건",
        subtitle=f"미니 PC 에이전트가 {poll_interval_sec}초 주기로 이 대기열을 확인하고 처리 결과를 기록합니다.",
        accent="indigo",
    )

    if pending_cmds_df.empty:
        st.caption("현재 대기 중이거나 실행 중인 원격 명령이 없습니다.")
    else:
        for _, crow in pending_cmds_df.iterrows():
            cid = str(crow["명령ID"]).strip()
            ctarget = str(crow["대상봇ID"]).strip()
            ctype = str(crow["명령종류"]).strip()
            cstatus = str(crow["상태"]).strip()
            creq_at = str(crow["요청시각"]).strip()
            cparam = str(crow["파라미터"]).strip()
            clabel = COMMAND_LABELS.get(ctype, ctype)

            with st.container(border=True):
                cc1, cc2 = st.columns([3.2, 0.9], vertical_alignment="center")
                with cc1:
                    st.markdown(f"**{clabel}** · 대상 `{ctarget}`")
                    param_txt = f" · 파라미터 `{cparam}`" if cparam else ""
                    st.caption(f"{cid} · 요청 {creq_at}{param_txt}")
                with cc2:
                    if cstatus == "대기":
                        if st.button("대기 취소", icon=":material/cancel:", width="stretch", key=f"cancel_{cid}"):
                            ok = cancel_pending_command(db_id, cid)
                            if ok:
                                _set_flash_and_rerun("info", f"대기 명령({cid})을 취소했습니다.")
                            else:
                                _set_flash_and_rerun("warning", f"명령({cid})이 이미 실행되었거나 취소할 수 없습니다.")
                    else:
                        st.badge("실행중", color="orange", icon=":material/sync:")

    render_section_banner(
        "최근 원격 명령 처리 이력",
        badge=f"총 {len(df_cmds)}건",
        accent="slate",
    )
    if df_cmds.empty:
        st.caption("아직 등록된 원격 명령 이력이 없습니다.")
    else:
        disp_cmds = df_cmds.copy()
        disp_cmds["명령내용"] = disp_cmds["명령종류"].map(lambda x: COMMAND_LABELS.get(x, x))
        show_cols = ["요청시각", "대상봇ID", "명령내용", "상태", "처리시각", "결과메시지", "실행버전", "명령ID"]
        st.dataframe(
            disp_cmds[show_cols].head(50),
            hide_index=True,
            width="stretch",
        )
        if len(df_cmds) > 30:
            if st.button("오래된 완료 명령 정리 (최근 30건만 유지)", icon=":material/cleaning_services:", key="btn_prune_cmds"):
                removed = prune_completed_commands(db_id, keep_recent=30)
                _set_flash_and_rerun("info", f"완료된 오래된 명령 {removed}건을 정리했습니다.")

    with st.expander("고급: 직접 원격 명령 등록하기"):
        bot_id_choices = list(df_bots["봇ID"].astype(str).tolist()) if not df_bots.empty else [AGENT_BOT_ID]
        with st.form("manual_cmd_form"):
            mc1, mc2 = st.columns(2)
            sel_target = mc1.selectbox("대상 봇 ID", options=bot_id_choices, index=0)
            sel_cmd = mc2.selectbox(
                "명령 종류",
                options=list(COMMAND_LABELS.keys()),
                format_func=lambda k: f"{COMMAND_LABELS[k]} ({k})",
            )
            in_param = st.text_input("추가 파라미터 (선택)", placeholder="예: --dry-run 또는 branch=main")
            if st.form_submit_button("원격 명령 등록", type="primary", width="stretch"):
                cid, dup = enqueue_bot_command(db_id, sel_target, sel_cmd, params=in_param.strip())
                if dup:
                    _set_flash_and_rerun("warning", f"동일한 대기 명령({cid})이 이미 등록되어 있습니다.")
                _set_flash_and_rerun("success", f"원격 명령({cid})을 등록했습니다.")

# -------------------------------------------------------------------------
# [탭 3] 실행 · 오류 로그
# -------------------------------------------------------------------------
with tab_logs:
    render_section_banner(
        "미니 PC 봇 실행 · 업데이트 · 오류 로그",
        badge=f"{len(df_logs)}건",
        subtitle="최신 이벤트가 상단에 표시됩니다.",
        accent="amber",
    )

    f1, f2 = st.columns([2.2, 1.4], vertical_alignment="bottom")
    with f1:
        sel_level = st.segmented_control(
            "로그 레벨 필터",
            options=["전체", "ERROR", "WARN", "SUCCESS", "INFO"],
            default="전체",
            key="bot_log_level_filter",
        )
    with f2:
        log_bot_opts = ["전체 봇"] + sorted(
            [x for x in df_bots["봇ID"].astype(str).unique().tolist() if x]
        )
        sel_log_bot = st.selectbox("봇 필터", options=log_bot_opts, index=0, key="bot_log_bot_filter")

    filtered_logs = df_logs.copy()
    if not filtered_logs.empty:
        if sel_level and sel_level != "전체":
            filtered_logs = filtered_logs[filtered_logs["레벨"].str.upper() == sel_level]
        if sel_log_bot != "전체 봇":
            filtered_logs = filtered_logs[filtered_logs["봇ID"] == sel_log_bot]

    if filtered_logs.empty:
        st.caption("조건에 해당하는 실행 로그가 없습니다.")
    else:
        st.dataframe(
            filtered_logs.head(200),
            hide_index=True,
            width="stretch",
        )

# -------------------------------------------------------------------------
# [탭 4] Git 저장소 · 봇 목록 설정 · 2단계 연동 스니펫
# -------------------------------------------------------------------------
with tab_cfg:
    render_section_banner(
        "전용 Private Git 저장소 · 에이전트 동기화 정책",
        badge="웹앱 무중단 분리",
        subtitle="봇 코드는 store-salary-auto와 분리된 Private 저장소에서 동기화하여 영업 중 출퇴근 웹앱 재시작을 방지합니다.",
        accent="indigo",
    )

    with st.form("bot_git_policy_form"):
        with st.container(border=True):
            g1, g2 = st.columns([2.4, 0.8])
            in_repo_url = g1.text_input(
                "봇 전용 Private GitHub 저장소 URL",
                value=repo_url,
                placeholder="https://github.com/bdgrill-admin/bdgrill-mini-bots.git",
            )
            in_repo_branch = g2.text_input(
                "동기화 브랜치",
                value=repo_branch,
                placeholder="main",
            )

            g3, g4, g5 = st.columns([1.4, 1.0, 1.0], vertical_alignment="bottom")
            in_auto_pull = g3.checkbox(
                "GitHub 새 커밋 감지 시 미니 PC 자동 Pull · 상시봇 재시작",
                value=auto_pull_on,
            )
            in_poll_sec = g4.number_input(
                "명령·하트비트 폴링 주기 (초)",
                min_value=15,
                max_value=300,
                value=poll_interval_sec,
                step=5,
            )
            in_offline_min = g5.number_input(
                "미니 PC 오프라인 경고 기준 (분)",
                min_value=3,
                max_value=60,
                value=offline_alert_min,
                step=1,
            )

        if st.form_submit_button(f"[{store_title}] Git · 에이전트 정책 저장", type="primary", width="stretch"):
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
            _set_flash_and_rerun("success", f"[{store_title}] Git 저장소 및 에이전트 동기화 정책을 저장했습니다.")

    render_section_banner(
        "관리 대상 봇 목록 · 스크립트 경로 · 스케줄 편집",
        badge=f"{len(df_bots)}행",
        subtitle="2단계 연동 시 실제 파일명·실행스케줄에 맞춰 수정하거나 신규 봇을 추가할 수 있습니다. (저장 시 실시간 상태는 보존됩니다.)",
        accent="slate",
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
                "봇ID": st.column_config.TextColumn("봇ID (영문 키)", required=True, width="medium"),
                "봇이름": st.column_config.TextColumn("봇 이름", required=True, width="medium"),
                "구분": st.column_config.SelectboxColumn("구분", options=BOT_KINDS, required=True, width="small"),
                "스크립트경로": st.column_config.TextColumn("스크립트 경로", width="medium"),
                "실행스케줄": st.column_config.TextColumn("실행 스케줄", width="medium"),
                "사용여부": st.column_config.CheckboxColumn("사용", width="small"),
                "텔레그램토픽": st.column_config.TextColumn("관제 토픽", width="small"),
                "메모": st.column_config.TextColumn("메모", width="large"),
            },
            key="bot_catalog_data_editor",
        )
        if st.form_submit_button("봇 목록 설정 저장", type="primary", width="stretch"):
            saved_cnt = save_bot_catalog_config(db_id, edited_df)
            _set_flash_and_rerun("success", f"봇 목록 설정 {saved_cnt}건을 저장했습니다. (기존 실행 상태 보존)")

    render_section_banner(
        "2단계 미니 PC 연동용 환경변수(.env) 및 시트 허브 규격",
        badge="미니 PC 적용 가이드",
        accent="emerald",
    )
    with st.container(border=True):
        st.caption(
            "2단계에서 미니 PC `naver_review_auto_bundle\\.env` 하단에 아래 변수를 추가하고 "
            "`mini_pc_agent.py`를 실행하면 이 화면과 즉시 연결됩니다. "
            "(`.env`, `browser_profile/`, `*.json`, `queue_photos/`는 `.gitignore`로 영구 보호)"
        )
        st.code(build_agent_env_snippet(selected_store, db_id, app_cfg), language="ini")
        st.caption(
            f"연동 시트 ID: `{db_id}` · 탭 3종: `{TAB_BOT_REGISTRY}`, `{TAB_BOT_COMMANDS}`, `{TAB_BOT_LOGS}`"
        )
