"""
================================================================================
[파일명] views/schedule.py
[역할] 매니저/관리자 전용 '주간 스케줄 터치 보드 · T/O 구멍 신호등 · 정규직 휴무 연동 ·
       관리자 전용 인건비/15h 가드레일 · 2터치 대타 교체 · 카톡/이미지 공유' 페이지
================================================================================
"""

from __future__ import annotations

import datetime
import html
import importlib
import json
import pandas as pd
import streamlit as st

import schedule_utils as _su_mod
import schedule_board_component as _sbc_mod
import staff_alimtalk_utils as _sau_sched_mod

if not hasattr(_su_mod, "load_schedule_rich_bundle"):
    _su_mod = importlib.reload(_su_mod)
if not hasattr(_sbc_mod, "mount_touch_schedule_board"):
    _sbc_mod = importlib.reload(_sbc_mod)
if not hasattr(_sau_sched_mod, "enqueue_schedule_request_notify_batch"):
    _sau_sched_mod = importlib.reload(_sau_sched_mod)

from store_registry import (
    bump_db_cache_version,
    get_db_cache_version,
    load_all_stores,
    load_store_settings,
    update_store_setting_keys,
)
from staff_alimtalk_utils import (
    build_brand_schedule_url,
    enqueue_schedule_confirmed_notify_batch,
    enqueue_schedule_request_notify_batch,
    is_valid_staff_phone,
    load_staff_phone_map,
    resolve_staff_phone,
)
from ui_styles import (
    apply_base_theme,
    format_hhmm4,
    render_auth_gate,
    render_page_header,
    render_section_banner,
)
from schedule_utils import (
    DAY_NAMES,
    FIXED_HEADERS,
    OFF_REQUEST_TOKEN,
    _clean_text_cell,
    build_kakao_schedule_text,
    clear_schedule_caches,
    estimate_weekly_labor_stats,
    generate_schedule_png,
    get_selectable_weeks,
    get_week_dates,
    load_schedule_rich_bundle,
    normalize_time_cell,
    parse_reg_off_config,
    parse_target_to_config,
    resolve_weekly_reg_offs,
    save_confirmed_week_schedule,
    save_fixed_templates,
    summarize_daily_staff,
)
from schedule_board_component import mount_touch_schedule_board

apply_base_theme(max_width=1380)

st.markdown(
    """
    <style>
    .stButton button {
        white-space: nowrap !important;
        font-weight: 700 !important;
    }
    details[data-testid="stExpander"] summary {
        font-size: 0.88rem !important;
        font-weight: 700 !important;
        color: #334155 !important;
    }
    @media (max-width: 768px) {
        .st-key-page_top_hdr_sched div[data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap !important;
            gap: 0.35rem !important;
        }
        .st-key-page_top_hdr_sched div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(1) {
            flex: 1 1 auto !important;
            min-width: 0 !important;
            width: auto !important;
        }
        .st-key-page_top_hdr_sched div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
            flex: 0 1 112px !important;
            min-width: 96px !important;
            width: auto !important;
        }
        .st-key-page_top_hdr_sched div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(3) {
            flex: 0 0 auto !important;
            min-width: 88px !important;
            width: auto !important;
        }
        .st-key-sched_ctrl_bar div[data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            gap: 0.4rem !important;
        }
        .st-key-sched_ctrl_bar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(n+2) {
            min-width: calc(50% - 0.25rem) !important;
            flex: 1 1 calc(50% - 0.25rem) !important;
            width: calc(50% - 0.25rem) !important;
        }
        .sec-banner-sub {
            display: none !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

STORES = load_all_stores()


def _refresh_schedule_store():
    cur_s = st.session_state.get("sched_store_sel")
    if cur_s in STORES:
        bump_db_cache_version(STORES[cur_s]["db_id"], clear_settings=True)
    else:
        for _cfg in STORES.values():
            bump_db_cache_version(_cfg["db_id"], clear_settings=True)
    clear_schedule_caches()


selected_store = render_page_header(
    "주간스케줄",
    list(STORES.keys()),
    store_key="sched_store_sel",
    refresh_key="sched_refresh_btn",
    header_key="page_top_hdr_sched",
    on_refresh=_refresh_schedule_store,
)

store_cfg = STORES[selected_store]
db_id = store_cfg["db_id"]
app_cfg = load_store_settings(db_id, selected_store)
active_admin_pwd = str(app_cfg.get("admin_password", "0524")).strip()
active_mgr_pin = str(app_cfg.get("manager_pin") or store_cfg.get("manager_pin") or "0524").strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()

if not render_auth_gate(
    store_title=store_title,
    description="주간 스케줄 편성 및 확정을 위해 비밀번호를 입력하세요.",
    admin_password=active_admin_pwd,
    form_key=f"sched_pin_form_{selected_store}",
    allow_manager=True,
    manager_pin=active_mgr_pin,
):
    st.stop()

# ---- 관리자 전용 권한 분리 (대표자 비밀번호 vs 매니저 PIN) ----
distinct_pins = bool(active_admin_pwd and active_mgr_pin and active_admin_pwd != active_mgr_pin)
is_owner_admin = bool(st.session_state.get("authenticated", False)) or (not distinct_pins)

try:
    (
        active_part_names,
        df_fixed,
        df_weekly,
        part_wage_map,
        active_reg_list,
        reg_change_records,
    ) = load_schedule_rich_bundle(db_id, cache_ver=get_db_cache_version(db_id))
except Exception as e:
    st.error(f"스케줄 시트 연결 오류: {e}")
    st.stop()


def build_fixed_template_table(active_names: list, df_fix: pd.DataFrame) -> pd.DataFrame:
    fix_map = {}
    if df_fix is not None and not df_fix.empty:
        for _, r in df_fix.iterrows():
            nm = _clean_text_cell(r.get("이름", ""))
            if nm:
                fix_map[nm] = r.to_dict()

    rows = []
    seen = set()
    for nm in active_names:
        seen.add(nm)
        base = fix_map.get(nm, {})
        rows.append({
            "이름": nm,
            "구분": "고정" if _clean_text_cell(base.get("구분", "")) == "고정" else "유동",
            **{d: normalize_time_cell(base.get(d, "")) for d in DAY_NAMES},
            "메모": _clean_text_cell(base.get("메모", "")),
        })
    for nm, base in fix_map.items():
        if nm not in seen:
            rows.append({
                "이름": nm,
                "구분": "고정" if _clean_text_cell(base.get("구분", "")) == "고정" else "유동",
                **{d: normalize_time_cell(base.get(d, "")) for d in DAY_NAMES},
                "메모": _clean_text_cell(base.get("메모", "")),
            })
    return pd.DataFrame(rows, columns=FIXED_HEADERS)


def build_draft_schedule(
    active_names: list,
    df_fix_sync: pd.DataFrame,
    df_conf_week: pd.DataFrame,
    df_req_week: pd.DataFrame,
    mode: str = "existing",
    df_prev_conf: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    mode:
      - 'existing': 이미 확정된 스케줄 우선, 없으면 고정 템플릿 + 직원요청 자동 병합
      - 'copy_prev': 지난주 확정 시간표를 그대로 복사
      - 'fixed_only': 고정 직원 기본 시간표만 채우기
      - 'merge_requests': 고정 템플릿에 직원 요청(휴무요청 제거 + 시간 변경/유동 신청) 일괄 병합
    """
    fix_map = {_clean_text_cell(r.get("이름", "")): r.to_dict() for _, r in df_fix_sync.iterrows() if _clean_text_cell(r.get("이름", ""))} if not df_fix_sync.empty else {}
    conf_map = {_clean_text_cell(r.get("이름", "")): r.to_dict() for _, r in df_conf_week.iterrows() if _clean_text_cell(r.get("이름", ""))} if not df_conf_week.empty else {}
    req_map = {_clean_text_cell(r.get("이름", "")): r.to_dict() for _, r in df_req_week.iterrows() if _clean_text_cell(r.get("이름", ""))} if not df_req_week.empty else {}
    prev_map = (
        {_clean_text_cell(r.get("이름", "")): r.to_dict() for _, r in df_prev_conf.iterrows() if _clean_text_cell(r.get("이름", ""))}
        if (df_prev_conf is not None and not df_prev_conf.empty)
        else {}
    )

    all_names = list(active_names)
    for m in (conf_map, req_map, fix_map):
        for nm in m.keys():
            if nm and nm not in all_names:
                all_names.append(nm)

    use_existing = (mode == "existing") and bool(conf_map)
    rows = []
    for nm in all_names:
        f_row = fix_map.get(nm, {})
        c_row = conf_map.get(nm, {})
        r_row = req_map.get(nm, {})
        p_row = prev_map.get(nm, {})
        emp_gubun = "고정" if _clean_text_cell(f_row.get("구분", "")) == "고정" else "유동"

        row_dict = {"이름": nm, "구분": emp_gubun}
        if mode == "copy_prev" and p_row:
            for d in DAY_NAMES:
                row_dict[d] = normalize_time_cell(p_row.get(d, ""))
            row_dict["메모"] = _clean_text_cell(r_row.get("메모", "")) or _clean_text_cell(f_row.get("메모", ""))
        elif mode == "copy_prev":
            for d in DAY_NAMES:
                row_dict[d] = normalize_time_cell(f_row.get(d, "")) if emp_gubun == "고정" else ""
            row_dict["메모"] = _clean_text_cell(f_row.get("메모", ""))
        elif use_existing:
            for d in DAY_NAMES:
                row_dict[d] = normalize_time_cell(c_row.get(d, ""))
            row_dict["메모"] = _clean_text_cell(c_row.get("메모", "")) or _clean_text_cell(r_row.get("메모", ""))
        elif mode == "fixed_only":
            for d in DAY_NAMES:
                row_dict[d] = normalize_time_cell(f_row.get(d, "")) if emp_gubun == "고정" else ""
            row_dict["메모"] = _clean_text_cell(f_row.get("메모", ""))
        else:
            # merge_requests: 고정 직원도 요청 제출 시 요청 우선(❌휴무요청은 빈칸 처리), 미제출 시 고정 유지
            for d in DAY_NAMES:
                if r_row:
                    raw_rq = normalize_time_cell(r_row.get(d, ""), preserve_off_token=True)
                    row_dict[d] = "" if raw_rq == OFF_REQUEST_TOKEN else normalize_time_cell(raw_rq)
                else:
                    row_dict[d] = normalize_time_cell(f_row.get(d, "")) if emp_gubun == "고정" else ""
            row_dict["메모"] = _clean_text_cell(r_row.get("메모", "")) or _clean_text_cell(f_row.get("메모", ""))

        rows.append(row_dict)

    return pd.DataFrame(rows, columns=["이름", "구분", *DAY_NAMES, "메모"])


def _rows_payload_to_df(rows_payload: list[dict]) -> pd.DataFrame:
    out = []
    for item in (rows_payload or []):
        nm = _clean_text_cell(item.get("이름", ""))
        if not nm:
            continue
        out.append({
            "이름": nm,
            "구분": "고정" if _clean_text_cell(item.get("구분", "")) == "고정" else "유동",
            **{d: normalize_time_cell(item.get(d, "")) for d in DAY_NAMES},
            "메모": _clean_text_cell(item.get("메모", "")),
        })
    return pd.DataFrame(out, columns=["이름", "구분", *DAY_NAMES, "메모"])


df_fixed_synced = build_fixed_template_table(active_part_names, df_fixed)
target_to_cfg = parse_target_to_config(app_cfg)
reg_off_cfg = parse_reg_off_config(app_cfg, active_reg_list)
default_close_hhmm = str(app_cfg.get("default_work_end") or "22:00").strip() or "22:00"

_dialog_opened = False


# ==============================================================================
# 모달 1: 대표자 비밀번호 추가 인증 (매니저 PIN 로그인 상태에서 인건비 열람 시도 시)
# ==============================================================================
@st.dialog("대표자 전용 기능 인증")
def _open_owner_unlock_dialog():
    st.caption("시급 및 주간 예상 인건비 가드레일은 **대표자(관리자) 전용** 정보입니다.")
    with st.form("sched_owner_unlock_form", border=False):
        pw = st.text_input("대표자 비밀번호 입력", type="password", placeholder="대표자 비밀번호")
        c1, c2 = st.columns(2)
        ok_sub = c1.form_submit_button("잠금 해제", type="primary", width="stretch")
        no_sub = c2.form_submit_button("취소", width="stretch")
    if no_sub:
        st.rerun()
    if ok_sub:
        if pw.strip() == active_admin_pwd:
            st.session_state["authenticated"] = True
            st.session_state[f"sched_show_cost_{selected_store}"] = True
            st.rerun()
        else:
            st.error("대표자 비밀번호가 일치하지 않습니다.")


# ==============================================================================
# 모달 2: 요일별 목표 인원(T/O) & 정규직 주간 고정휴무 설정
# ==============================================================================
@st.dialog("요일별 기준 인원(T/O) · 정규직 고정 휴무일 설정", width="large")
def _open_schedule_config_dialog():
    st.caption("한 번 저장해 두면 매주 스케줄 보드 상단에서 **부족/초과 신호등**과 **정규직 휴무일**을 자동으로 대조해 줍니다.")
    with st.form(f"sched_cfg_form_{selected_store}", border=False):
        st.markdown("**1. 요일별 파트타임 목표 인원 (T/O)**")
        wd_cols = st.columns(5)
        new_to: dict[str, dict[str, int]] = {}
        for i, d in enumerate(DAY_NAMES[:5]):
            with wd_cols[i]:
                d_val = st.number_input(
                    f"{d}요일 저녁",
                    min_value=0,
                    max_value=15,
                    value=int(target_to_cfg[d]["dinner"]),
                    step=1,
                    key=f"cfg_to_wd_{d}",
                )
                new_to[d] = {"lunch": 0, "dinner": int(d_val)}

        wk1, wk2, wk3, wk4 = st.columns(4)
        sat_l = wk1.number_input("토요일 점심", min_value=0, max_value=15, value=int(target_to_cfg["토"]["lunch"]), step=1)
        sat_d = wk2.number_input("토요일 저녁", min_value=0, max_value=15, value=int(target_to_cfg["토"]["dinner"]), step=1)
        sun_l = wk3.number_input("일요일 점심", min_value=0, max_value=15, value=int(target_to_cfg["일"]["lunch"]), step=1)
        sun_d = wk4.number_input("일요일 저녁", min_value=0, max_value=15, value=int(target_to_cfg["일"]["dinner"]), step=1)
        new_to["토"] = {"lunch": int(sat_l), "dinner": int(sat_d)}
        new_to["일"] = {"lunch": int(sun_l), "dinner": int(sun_d)}

        st.divider()
        st.markdown("**2. 정규직 직원 주간 고정 휴무요일** *(정규직근태변동의 대휴/특근도 매주 자동 합산됩니다)*")
        new_reg_offs: dict[str, list[str]] = {}
        if not active_reg_list:
            st.caption("등록된 재직 정규직 직원이 없습니다.")
        else:
            r_cols = st.columns(min(3, len(active_reg_list)))
            for idx_r, remp in enumerate(active_reg_list):
                r_nm = remp["name"]
                with r_cols[idx_r % len(r_cols)]:
                    picked_days = st.multiselect(
                        f"{r_nm} 고정 휴무요일",
                        options=DAY_NAMES,
                        default=[x for x in reg_off_cfg.get(r_nm, []) if x in DAY_NAMES],
                        key=f"cfg_roff_{r_nm}",
                    )
                    new_reg_offs[r_nm] = picked_days

        b1, b2 = st.columns([2.0, 1.0])
        save_cfg = b1.form_submit_button("기준 설정 저장", type="primary", width="stretch")
        cancel_cfg = b2.form_submit_button("닫기", width="stretch")

    if cancel_cfg:
        st.rerun()
    if save_cfg:
        update_store_setting_keys(
            db_id,
            {
                "sched_target_to_json": json.dumps(new_to, ensure_ascii=False),
                "sched_reg_off_json": json.dumps(new_reg_offs, ensure_ascii=False),
            },
            store_name=selected_store,
        )
        load_store_settings.clear()
        st.session_state["sched_kakao_banner"] = "✅ 요일별 기준 인원(T/O) 및 정규직 고정 휴무일이 저장되었습니다."
        st.rerun()


# ==============================================================================
# 모달 3: 미제출/선택 직원 신청 링크 카카오 알림톡 발송
# ==============================================================================
@st.dialog("주간 스케줄 신청 카카오 알림톡 발송")
def _open_sched_req_dialog(sel_week_label: str, week_str: str, submitted_emp_set: set[str], staff_pmap: dict):
    st.caption(f"**{sel_week_label}** 아직 제출하지 않은 직원이 기본 체크되어 있습니다. 링크 터치 시 본인 이름이 자동 선택됩니다.")
    if not active_part_names:
        st.info("재직 중인 파트타임 직원이 없습니다.")
        return
    chk_map, ph_map = {}, {}
    for idx_e, emp_nm in enumerate(active_part_names):
        already = emp_nm in submitted_emp_set
        ph_v = resolve_staff_phone(emp_nm, "", staff_pmap)
        tag_lbl = "✓ 제출완료" if already else "미제출"
        c1, c2 = st.columns([1.35, 1.25], vertical_alignment="center")
        with c1:
            chk_map[idx_e] = st.checkbox(
                f"{emp_nm} ({tag_lbl})",
                value=(not already and bool(ph_v)),
                key=f"dlg_sreq_chk_{week_str}_{idx_e}",
            )
        with c2:
            ph_map[idx_e] = st.text_input(
                "휴대폰 번호",
                value=ph_v,
                placeholder="숫자만 입력 (예: 01012345678)",
                label_visibility="collapsed",
                key=f"dlg_sreq_ph_{week_str}_{idx_e}",
            )
    b1, b2 = st.columns(2)
    with b1:
        if st.button("선택 직원에게 신청 링크 발송", type="primary", width="stretch", key=f"dlg_sreq_go_{week_str}"):
            batch_targets, fail_list = [], []
            for idx_e, emp_nm in enumerate(active_part_names):
                if not chk_map.get(idx_e):
                    continue
                t_ph = ph_map.get(idx_e, "").strip()
                if not is_valid_staff_phone(t_ph):
                    fail_list.append(f"{emp_nm}(번호미입력)")
                    continue
                batch_targets.append({"emp_name": emp_nm, "to_phone": t_ph})
            ok_names, batch_fails = enqueue_schedule_request_notify_batch(
                db_id=db_id,
                store_name=selected_store,
                week_label=sel_week_label,
                week_str=week_str,
                targets=batch_targets,
                app_cfg=app_cfg,
            )
            fail_list.extend(batch_fails)
            tail = f" / 미발송: {', '.join(fail_list)}" if fail_list else ""
            st.session_state["sched_kakao_banner"] = f"💬 주간 스케줄 신청 안내 {len(ok_names)}명 일괄 발송 요청 완료!{tail}"
            st.rerun()
    with b2:
        if st.button("닫기", width="stretch", key=f"dlg_sreq_close_{week_str}"):
            st.rerun()


def _build_emp_shift_summary(df_sched: pd.DataFrame, emp_nm: str, week_dates: list[datetime.date]) -> tuple[int, str, str]:
    lines_e, short_e = [], []
    if df_sched is not None and not df_sched.empty:
        matched = df_sched[df_sched["이름"].astype(str).str.strip() == emp_nm]
        if not matched.empty:
            sr = matched.iloc[0]
            for d_i, d_nm in enumerate(DAY_NAMES):
                t_val = normalize_time_cell(sr.get(d_nm, ""))
                if t_val:
                    dt_md = week_dates[d_i].strftime("%m/%d")
                    lines_e.append(f"• {d_nm}({dt_md}) {t_val} 출근")
                    short_e.append(f"{d_nm} {t_val}")
    if not lines_e:
        return 0, "• 이번 주 배정된 출근 일정 없음 (휴무)", "이번 주 휴무"
    return len(lines_e), "\n".join(lines_e), " / ".join(short_e)


# ==============================================================================
# 모달 4: 개인별 확정 근무표 카카오 알림톡 발송
# ==============================================================================
@st.dialog("개인별 확정 근무표 카카오 알림톡 발송")
def _open_sched_conf_dialog(sel_week_label: str, week_str: str, week_dates: list[datetime.date], df_target: pd.DataFrame, staff_pmap: dict):
    st.caption(f"**{sel_week_label}** 확정 저장된 시간표 기준으로 각 직원에게 **본인 출근 요일·시간 요약**을 개별 발송합니다. *(시급·인건비 정보는 절대 포함되지 않습니다)*")
    emp_shift_entries = []
    if df_target is not None and not df_target.empty:
        for _, sr in df_target.iterrows():
            e_nm = _clean_text_cell(sr.get("이름", ""))
            if not e_nm:
                continue
            cnt_e, lines_txt, short_txt = _build_emp_shift_summary(df_target, e_nm, week_dates)
            if cnt_e > 0:
                ph_v = resolve_staff_phone(e_nm, "", staff_pmap)
                emp_shift_entries.append({
                    "name": e_nm,
                    "count": cnt_e,
                    "lines": lines_txt,
                    "short": short_txt,
                    "phone": ph_v,
                })

    if not emp_shift_entries:
        st.info("현재 시간표에 출근 시간이 배정된 직원이 없습니다.")
        return

    chk_c, ph_c = {}, {}
    for i_s, ent in enumerate(emp_shift_entries):
        c1, c2 = st.columns([1.6, 1.1], vertical_alignment="center")
        with c1:
            chk_c[i_s] = st.checkbox(
                f"{ent['name']} (주 {ent['count']}회: {ent['short']})",
                value=bool(ent["phone"]),
                key=f"dlg_sconf_chk_{week_str}_{i_s}",
            )
        with c2:
            ph_c[i_s] = st.text_input(
                "휴대폰 번호",
                value=ent["phone"],
                placeholder="숫자만 입력 (예: 01012345678)",
                label_visibility="collapsed",
                key=f"dlg_sconf_ph_{week_str}_{i_s}",
            )

    b1, b2 = st.columns(2)
    with b1:
        if st.button("선택 직원 확정 근무표 일괄 발송", type="primary", width="stretch", key=f"dlg_sconf_go_{week_str}"):
            batch_targets, fail_l = [], []
            for i_s, ent in enumerate(emp_shift_entries):
                if not chk_c.get(i_s):
                    continue
                t_ph = ph_c.get(i_s, "").strip()
                if not is_valid_staff_phone(t_ph):
                    fail_l.append(f"{ent['name']}(번호미입력)")
                    continue
                batch_targets.append({
                    "emp_name": ent["name"],
                    "to_phone": t_ph,
                    "shift_lines": ent["lines"],
                    "shift_count": ent["count"],
                })
            ok_names, batch_fails = enqueue_schedule_confirmed_notify_batch(
                db_id=db_id,
                store_name=selected_store,
                week_label=sel_week_label,
                targets=batch_targets,
                app_cfg=app_cfg,
            )
            fail_l.extend(batch_fails)
            tail = f" / 미발송: {', '.join(fail_l)}" if fail_l else ""
            st.session_state["sched_kakao_banner"] = f"💬 개인별 확정 근무표 {len(ok_names)}명 일괄 발송 요청 완료!{tail}"
            st.rerun()
    with b2:
        if st.button("닫기", width="stretch", key=f"dlg_sconf_close_{week_str}"):
            st.rerun()


# ==============================================================================
# 모달 5: 2터치 대타 · 근무 교체 처리 및 변경자 2명 단독 카톡 발송
# ==============================================================================
@st.dialog("🔄 대타 · 근무 교체 처리")
def _open_substitute_swap_dialog(
    *,
    sel_week_label: str,
    week_str: str,
    week_dates: list[datetime.date],
    day_col: str,
    from_emp: str,
    orig_time: str,
    base_df: pd.DataFrame,
    req_lookup: dict[str, dict],
    staff_pmap: dict,
    show_hours_hint: bool,
):
    d_idx = DAY_NAMES.index(day_col) if day_col in DAY_NAMES else 0
    dt_md = week_dates[d_idx].strftime("%m/%d")
    st.markdown(f"**{day_col}요일 ({dt_md})** &nbsp;·&nbsp; 기존 배정: **{from_emp} (`{orig_time}`)**")

    labor_map = (
        estimate_weekly_labor_stats(base_df, part_wage_map, close_hhmm=default_close_hhmm)["per_emp"]
        if show_hours_hint
        else {}
    )

    DROP_ONLY_OPT = "❌ 대타 없이 해당 요일 휴무 처리 (배정 취소)"
    cand_opts: list[str] = []
    cand_name_map: dict[str, str] = {}

    # 1순위: 해당 요일 휴무인 직원, 2순위: 이미 배정된 직원(더블 타임 등)
    off_rows, busy_rows = [], []
    for _, r in base_df.iterrows():
        nm = _clean_text_cell(r.get("이름", ""))
        if not nm or nm == from_emp:
            continue
        cur_v = normalize_time_cell(r.get(day_col, ""))
        rq_v = normalize_time_cell((req_lookup.get(nm) or {}).get(day_col, ""), preserve_off_token=True)
        rq_tag = ""
        if rq_v and rq_v != OFF_REQUEST_TOKEN:
            rq_tag = f" · 🙋{rq_v} 희망"
        elif rq_v == OFF_REQUEST_TOKEN:
            rq_tag = " · 🏖️휴무요청"
        hr_tag = ""
        if show_hours_hint and nm in labor_map:
            hr_tag = f" (현재 {labor_map[nm]['hours']}h)"

        if not cur_v:
            lbl = f"{nm} — 해당일 휴무{rq_tag}{hr_tag}"
            off_rows.append((lbl, nm))
        else:
            lbl = f"{nm} — 현재 {cur_v} 배정됨{hr_tag}"
            busy_rows.append((lbl, nm))

    for lbl, nm in off_rows + busy_rows:
        cand_opts.append(lbl)
        cand_name_map[lbl] = nm
    cand_opts.append(DROP_ONLY_OPT)

    sel_cand_lbl = st.selectbox("대신 근무할 직원(대타) 선택", options=cand_opts, index=0, key=f"swap_to_{week_str}_{day_col}_{from_emp}")
    to_emp = cand_name_map.get(sel_cand_lbl, "")
    new_time_in = st.text_input("적용할 출근시간", value=orig_time, placeholder="예: 17:00 (숫자 4자리 1700 가능)", key=f"swap_tm_{week_str}_{day_col}_{from_emp}")
    notify_pair = st.checkbox(
        f"💬 확정 저장 즉시 변경된 직원({from_emp}" + (f" · {to_emp}" if to_emp else "") + ")에게만 수정된 근무표 카톡 발송",
        value=True,
        key=f"swap_kk_{week_str}_{day_col}_{from_emp}",
    )

    b1, b2 = st.columns(2)
    with b1:
        if st.button("교체 확정 및 저장", type="primary", width="stretch", key=f"swap_ok_{week_str}_{day_col}_{from_emp}"):
            clean_tm = format_hhmm4(new_time_in) or orig_time
            upd_df = base_df.copy()
            upd_df.loc[upd_df["이름"].astype(str).str.strip() == from_emp, day_col] = ""
            if to_emp:
                existing_to = ""
                m_to = upd_df["이름"].astype(str).str.strip() == to_emp
                if m_to.any():
                    existing_to = normalize_time_cell(upd_df.loc[m_to, day_col].iloc[0])
                merged_tm = f"{existing_to}/{clean_tm}" if (existing_to and existing_to != clean_tm) else clean_tm
                upd_df.loc[m_to, day_col] = merged_tm

            save_confirmed_week_schedule(db_id, week_str, upd_df)
            clear_schedule_caches()

            draft_state_k = f"sched_draft_df_{selected_store}_{week_str}"
            draft_nonce_k = f"sched_seed_ver_{selected_store}_{week_str}"
            st.session_state[draft_state_k] = upd_df.copy()
            st.session_state[draft_nonce_k] = st.session_state.get(draft_nonce_k, 0) + 1

            kakao_note = ""
            if notify_pair:
                targets_pair = []
                for target_nm in ([from_emp, to_emp] if to_emp else [from_emp]):
                    t_ph = resolve_staff_phone(target_nm, "", staff_pmap)
                    if is_valid_staff_phone(t_ph):
                        cnt_e, lines_txt, _ = _build_emp_shift_summary(upd_df, target_nm, week_dates)
                        targets_pair.append({
                            "emp_name": target_nm,
                            "to_phone": t_ph,
                            "shift_lines": lines_txt,
                            "shift_count": cnt_e,
                        })
                if targets_pair:
                    ok_nms, _ = enqueue_schedule_confirmed_notify_batch(
                        db_id=db_id,
                        store_name=selected_store,
                        week_label=f"{sel_week_label} (변경반영)",
                        targets=targets_pair,
                        app_cfg=app_cfg,
                    )
                    if ok_nms:
                        kakao_note = f" · 💬 {', '.join(ok_nms)} 변경 알림톡 발송 완료"

            swap_desc = f"**{from_emp}** ➔ **{to_emp} (`{clean_tm}`)** 대타 교체" if to_emp else f"**{from_emp}** {day_col}요일 배정 제외"
            st.session_state["sched_kakao_banner"] = f"🔄 {day_col}({dt_md}) {swap_desc} 확정 저장 완료!{kakao_note}"
            st.rerun()
    with b2:
        if st.button("취소", width="stretch", key=f"swap_no_{week_str}_{day_col}_{from_emp}"):
            st.rerun()


# ==============================================================================
# 탭 구성 (지연 렌더링 지원)
# ==============================================================================
def _render_tab_plan():
    global _dialog_opened
    week_options, default_w_idx = get_selectable_weeks()
    staff_pmap = load_staff_phone_map(db_id)

    cost_toggle_key = f"sched_show_cost_{selected_store}"
    show_cost_now = bool(is_owner_admin and st.session_state.get(cost_toggle_key, False))

    # ---- 상단 1줄 컨트롤 바 (주차 선택 · 지난주 1초 복사 · 고정+요청 병합 · 기준설정 · 관리자 인건비 가드레일) ----
    with st.container(border=True, key="sched_ctrl_bar"):
        c1, c2, c3, c4, c5 = st.columns([1.35, 0.92, 0.96, 0.90, 0.92], vertical_alignment="center")
        with c1:
            sel_week_label = st.selectbox(
                "작성할 주차 선택",
                options=list(week_options.keys()),
                index=default_w_idx,
                label_visibility="collapsed",
                key=f"sched_week_sel_{selected_store}",
            )
        sel_monday = week_options[sel_week_label]
        week_str = sel_monday.strftime("%Y-%m-%d")
        prev_week_str = (sel_monday - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
        week_dates = get_week_dates(sel_monday)

        df_conf_week = (
            df_weekly[(df_weekly["주차"].str.strip() == week_str) & (df_weekly["구분"].str.strip() == "확정")].copy()
            if not df_weekly.empty
            else pd.DataFrame()
        )
        df_prev_conf = (
            df_weekly[(df_weekly["주차"].str.strip() == prev_week_str) & (df_weekly["구분"].str.strip() == "확정")].copy()
            if not df_weekly.empty
            else pd.DataFrame()
        )
        df_req_week = (
            df_weekly[(df_weekly["주차"].str.strip() == week_str) & (df_weekly["구분"].str.strip() == "직원요청")].copy()
            if not df_weekly.empty
            else pd.DataFrame()
        )

        draft_state_key = f"sched_draft_df_{selected_store}_{week_str}"
        draft_nonce_key = f"sched_seed_ver_{selected_store}_{week_str}"
        st.session_state.setdefault(draft_nonce_key, 0)

        with c2:
            if st.button("📋 지난주 확정 복사", width="stretch", key=f"btn_cp_prev_{selected_store}_{week_str}"):
                if df_prev_conf.empty:
                    st.toast("지난주에 저장된 확정 스케줄이 없어 고정 템플릿으로 채웁니다.")
                new_df = build_draft_schedule(
                    active_part_names, df_fixed_synced, df_conf_week, df_req_week, mode="copy_prev", df_prev_conf=df_prev_conf
                )
                st.session_state[draft_state_key] = new_df
                st.session_state[draft_nonce_key] += 1
                st.rerun()
        with c3:
            if st.button("🙋 고정+직원요청 병합", width="stretch", key=f"btn_mg_req_{selected_store}_{week_str}"):
                new_df = build_draft_schedule(
                    active_part_names, df_fixed_synced, df_conf_week, df_req_week, mode="merge_requests"
                )
                st.session_state[draft_state_key] = new_df
                st.session_state[draft_nonce_key] += 1
                st.rerun()
        with c4:
            if st.button("⚙️ 기준인원 · 정규휴무", width="stretch", key=f"btn_to_cfg_{selected_store}") and not _dialog_opened:
                _dialog_opened = True
                _open_schedule_config_dialog()
        with c5:
            if is_owner_admin:
                cost_btn_lbl = "🙈 인건비 숨기기" if show_cost_now else "🔒 인건비·15h (관리자)"
                if st.button(cost_btn_lbl, width="stretch", key=f"btn_tgl_cost_{selected_store}"):
                    st.session_state[cost_toggle_key] = not show_cost_now
                    st.rerun()
            else:
                if st.button("🔒 인건비·15h (대표전용)", width="stretch", key=f"btn_ask_owner_{selected_store}") and not _dialog_opened:
                    _dialog_opened = True
                    _open_owner_unlock_dialog()

    show_cost_now = bool(is_owner_admin and st.session_state.get(cost_toggle_key, False))

    if st.session_state.get("sched_kakao_banner"):
        st.success(st.session_state.pop("sched_kakao_banner"))

    # ---- 미제출 직원 자동 추출 & 원클릭 신청요청 바 ----
    req_lookup: dict[str, dict] = {}
    if not df_req_week.empty:
        for _, rr in df_req_week.iterrows():
            r_nm = _clean_text_cell(rr.get("이름", ""))
            if r_nm:
                req_lookup[r_nm] = rr.to_dict()

    submitted_emp_set = set(req_lookup.keys())
    missing_req_names = [nm for nm in active_part_names if nm not in submitted_emp_set]
    submit_link = build_brand_schedule_url(selected_store, week_str=week_str)

    with st.container(border=True):
        s_col1, s_col2, s_col3 = st.columns([2.35, 0.95, 0.65], vertical_alignment="center")
        with s_col1:
            if not active_part_names:
                st.caption("등록된 재직 파트타임 직원이 없습니다.")
            elif not missing_req_names:
                st.markdown(
                    f'<div style="font-size:0.83rem;font-weight:700;color:#047857;">'
                    f'✅ 직원 희망·휴무 신청 완료: <b>전원 제출 ({len(submitted_emp_set)}/{len(active_part_names)}명)</b> '
                    f'· 아래 칸 안에 🙋희망 / 🏖️휴무요청이 표시됩니다</div>',
                    unsafe_allow_html=True,
                )
            else:
                miss_preview = " · ".join(missing_req_names[:6]) + (f" 외 {len(missing_req_names) - 6}명" if len(missing_req_names) > 6 else "")
                st.markdown(
                    f'<div style="font-size:0.83rem;line-height:1.45;">'
                    f'<b>직원 신청 {len(submitted_emp_set)}/{len(active_part_names)}명</b> &nbsp;|&nbsp; '
                    f'<span style="color:#B45309;font-weight:800;">미제출 {len(missing_req_names)}명:</span> '
                    f'<span style="color:#475569;font-weight:600;">{html.escape(miss_preview)}</span></div>',
                    unsafe_allow_html=True,
                )
        with s_col2:
            req_btn_lbl = f"💬 신청 카톡 ({len(missing_req_names)}명 미제출)" if missing_req_names else "💬 신청 카톡 재발송"
            if st.button(req_btn_lbl, type="primary" if missing_req_names else "secondary", width="stretch", key=f"btn_req_kk_{selected_store}_{week_str}") and not _dialog_opened:
                _dialog_opened = True
                _open_sched_req_dialog(sel_week_label, week_str, submitted_emp_set, staff_pmap)
        with s_col3:
            with st.popover("🔗 신청링크", width="stretch"):
                st.caption("단톡방 공지용 링크 (개별 카톡은 우측 버튼 사용 시 이름이 자동 선택됩니다)")
                st.code(submit_link, language="text")

    # ---- 초안 초기화 및 신규 입사자 자동 동기화 ----
    if draft_state_key not in st.session_state:
        st.session_state[draft_state_key] = build_draft_schedule(
            active_part_names, df_fixed_synced, df_conf_week, df_req_week, mode="existing"
        )
    else:
        base_draft = st.session_state[draft_state_key]
        existing_nms = {_clean_text_cell(n) for n in base_draft["이름"].tolist()} if ("이름" in base_draft.columns and not base_draft.empty) else set()
        new_hires = [nm for nm in active_part_names if nm and nm not in existing_nms]
        if new_hires:
            fix_lookup = {_clean_text_cell(r.get("이름", "")): r.to_dict() for _, r in df_fixed_synced.iterrows()} if not df_fixed_synced.empty else {}
            add_rows = [
                {
                    "이름": nm,
                    "구분": "고정" if _clean_text_cell((fix_lookup.get(nm) or {}).get("구분", "")) == "고정" else "유동",
                    **{d: "" for d in DAY_NAMES},
                    "메모": "",
                }
                for nm in new_hires
            ]
            st.session_state[draft_state_key] = pd.concat(
                [base_draft, pd.DataFrame(add_rows, columns=["이름", "구분", *DAY_NAMES, "메모"])],
                ignore_index=True,
            )
            st.session_state[draft_nonce_key] += 1

    current_draft_df = st.session_state[draft_state_key]
    weekly_reg_offs = resolve_weekly_reg_offs(sel_monday, active_reg_list, reg_off_cfg, reg_change_records)

    day_headers_payload = [
        {
            "day": d,
            "date": week_dates[i].strftime("%m/%d"),
            "is_weekend": i >= 5,
            "target_lunch": int(target_to_cfg[d]["lunch"]),
            "target_dinner": int(target_to_cfg[d]["dinner"]),
            "reg_offs": weekly_reg_offs.get(d, []),
        }
        for i, d in enumerate(DAY_NAMES)
    ]

    # 중요 보안 원칙: 관리자 인건비 토글이 켜진 상태(show_cost_now == True)일 때만 시급 데이터를 브라우저에 전달합니다!
    prev_week_est_pay = (
        estimate_weekly_labor_stats(df_prev_conf, part_wage_map, close_hhmm=default_close_hhmm)["total_pay"]
        if (show_cost_now and not df_prev_conf.empty)
        else 0
    )

    board_rows_payload = []
    for _, r in current_draft_df.iterrows():
        nm = _clean_text_cell(r.get("이름", ""))
        if not nm:
            continue
        rq_row = req_lookup.get(nm)
        req_days_dict = (
            {d: normalize_time_cell(rq_row.get(d, ""), preserve_off_token=True) for d in DAY_NAMES}
            if rq_row
            else {}
        )
        board_rows_payload.append({
            "name": nm,
            "gubun": "고정" if _clean_text_cell(r.get("구분", "")) == "고정" else "유동",
            "days": {d: normalize_time_cell(r.get(d, "")) for d in DAY_NAMES},
            "memo": _clean_text_cell(r.get("메모", "")),
            "has_req": rq_row is not None,
            "req_days": req_days_dict,
            "req_memo": _clean_text_cell((rq_row or {}).get("메모", "")),
            "wage": int(part_wage_map.get(nm) or 12000) if show_cost_now else 0,
        })

    board_res = mount_touch_schedule_board(
        board_mode="weekly",
        seed_nonce=f"{selected_store}_{week_str}_{st.session_state[draft_nonce_key]}",
        day_headers=day_headers_payload,
        rows=board_rows_payload,
        show_cost_guardrail=show_cost_now,
        close_hhmm=default_close_hhmm,
        lunch_end_hhmm="15:00",
        prev_week_pay=prev_week_est_pay,
        is_confirmed=(not df_conf_week.empty),
        key=f"touch_sched_weekly_{selected_store}",
    )

    board_act = getattr(board_res, "action", None)
    if isinstance(board_act, dict) and board_act.get("ts"):
        act_ts = str(board_act["ts"])
        if act_ts != st.session_state.get("_last_sched_board_ts"):
            st.session_state["_last_sched_board_ts"] = act_ts
            act_type = str(board_act.get("type") or "")
            synced_df = _rows_payload_to_df(board_act.get("rows") or [])
            st.session_state[draft_state_key] = synced_df.copy()

            if act_type == "save_confirm":
                save_confirmed_week_schedule(db_id, week_str, synced_df)
                clear_schedule_caches()
                st.session_state[draft_nonce_key] += 1
                st.session_state["sched_kakao_banner"] = f"✅ [{store_title}] **{sel_week_label}** 주간 스케줄이 확정 저장되었습니다! (출퇴근기록부 및 직원 조회 화면 즉시 반영)"
                st.rerun()

            elif act_type == "save_and_kakao":
                if board_act.get("dirty") or df_conf_week.empty:
                    save_confirmed_week_schedule(db_id, week_str, synced_df)
                    clear_schedule_caches()
                    st.session_state[draft_nonce_key] += 1
                if not _dialog_opened:
                    _dialog_opened = True
                    _open_sched_conf_dialog(sel_week_label, week_str, week_dates, synced_df, staff_pmap)

            elif act_type == "open_swap" and not _dialog_opened:
                _dialog_opened = True
                _open_substitute_swap_dialog(
                    sel_week_label=sel_week_label,
                    week_str=week_str,
                    week_dates=week_dates,
                    day_col=str(board_act.get("day") or "금"),
                    from_emp=str(board_act.get("from_emp") or ""),
                    orig_time=str(board_act.get("shift_time") or "17:00"),
                    base_df=synced_df,
                    req_lookup=req_lookup,
                    staff_pmap=staff_pmap,
                    show_hours_hint=show_cost_now,
                )

    # ---- 하단 단톡방 전체 공유 드로어 (텍스트 복사 + PNG 이미지 다운로드) ----
    latest_share_df = st.session_state[draft_state_key]
    with st.expander("📤 카카오톡 단톡방 공유용 (전체 텍스트 복사 · 시간표 이미지 PNG)", expanded=False):
        kakao_text = build_kakao_schedule_text(store_title, sel_monday, latest_share_df)
        png_bytes = generate_schedule_png(store_title, sel_monday, latest_share_df)
        png_filename = f"{store_title}_주간스케줄_{sel_monday.strftime('%Y%m%d')}.png"

        sh_l, sh_r = st.columns([1.0, 1.25])
        with sh_l:
            st.markdown("**단톡방 복사용 텍스트** *(우측 상단 복사 아이콘 클릭)*")
            st.code(kakao_text, language="text")
        with sh_r:
            st.markdown("**단톡방 공유용 주간 시간표 이미지 (PNG)**")
            st.image(png_bytes, width="stretch")
            st.download_button(
                label="시간표 이미지(PNG) 다운로드",
                data=png_bytes,
                file_name=png_filename,
                mime="image/png",
                type="primary",
                width="stretch",
            )


def _render_tab_fixed():
    render_section_banner(
        "파트타임 고정 · 유동 기본 스케줄 템플릿",
        badge="1회 설정 · 도장 터치",
        subtitle="직원명 옆 [유동/고정] 태그를 터치해 전환하고, 고정 출근 요일에 시간 도장을 찍어 저장하세요",
        accent="indigo",
    )
    if st.session_state.get("sched_tpl_banner"):
        st.success(st.session_state.pop("sched_tpl_banner"))

    tpl_nonce_key = f"sched_tpl_ver_{selected_store}"
    st.session_state.setdefault(tpl_nonce_key, 0)

    tpl_rows_payload = [
        {
            "name": _clean_text_cell(r.get("이름", "")),
            "gubun": "고정" if _clean_text_cell(r.get("구분", "")) == "고정" else "유동",
            "days": {d: normalize_time_cell(r.get(d, "")) for d in DAY_NAMES},
            "memo": _clean_text_cell(r.get("메모", "")),
            "has_req": False,
            "req_days": {},
            "req_memo": "",
            "wage": 0,
        }
        for _, r in df_fixed_synced.iterrows()
        if _clean_text_cell(r.get("이름", ""))
    ]

    tpl_res = mount_touch_schedule_board(
        board_mode="template",
        seed_nonce=f"tpl_{selected_store}_{st.session_state[tpl_nonce_key]}",
        rows=tpl_rows_payload,
        show_cost_guardrail=False,
        key=f"touch_sched_tpl_{selected_store}",
    )
    tpl_act = getattr(tpl_res, "action", None)
    if isinstance(tpl_act, dict) and tpl_act.get("type") == "save_template" and tpl_act.get("ts"):
        t_ts = str(tpl_act["ts"])
        if t_ts != st.session_state.get("_last_sched_tpl_ts"):
            st.session_state["_last_sched_tpl_ts"] = t_ts
            new_tpl_df = _rows_payload_to_df(tpl_act.get("rows") or [])
            save_fixed_templates(db_id, new_tpl_df)
            clear_schedule_caches()
            st.session_state[tpl_nonce_key] += 1
            st.session_state["sched_tpl_banner"] = "✅ 고정 · 유동 기본 스케줄 템플릿이 저장되었습니다."
            st.rerun()


def _render_tab_hist():
    render_section_banner(
        "주간 확정 스케줄 이력 조회",
        badge="과거 기록",
        accent="slate",
    )
    df_all_conf = (
        df_weekly[df_weekly["구분"].str.strip() == "확정"].copy()
        if not df_weekly.empty
        else pd.DataFrame()
    )
    if df_all_conf.empty:
        st.info("아직 확정 저장된 주간 스케줄 이력이 없습니다.")
    else:
        saved_weeks = sorted(df_all_conf["주차"].unique().tolist(), reverse=True)
        sel_hist_w = st.selectbox("조회할 주차 (월요일 기준)", options=saved_weeks, index=0)
        hist_sub = df_all_conf[df_all_conf["주차"] == sel_hist_w][["이름", *DAY_NAMES, "메모", "수정일시"]].copy()

        hist_summary = summarize_daily_staff(hist_sub)
        hist_shifts = sum(info["count"] for info in hist_summary.values())
        st.caption(f"선택 주차 확정 배정: 총 {len(hist_sub)}명 · 총 {hist_shifts}개 시프트")

        try:
            hist_mon = datetime.date.fromisoformat(str(sel_hist_w).strip()[:10])
            hist_png = generate_schedule_png(store_title, hist_mon, hist_sub)
            st.image(hist_png, width="stretch")
        except Exception:
            st.dataframe(hist_sub, width="stretch", hide_index=True, row_height=28)


tab_plan, tab_fixed, tab_hist = st.tabs(
    [
        "1. 주간스케줄 편성 · 공유",
        "2. 고정 · 유동 기본 템플릿",
        "3. 과거 확정 이력",
    ],
    on_change="rerun",
)

if tab_plan.open or (not tab_fixed.open and not tab_hist.open):
    with tab_plan:
        _render_tab_plan()

if tab_fixed.open:
    with tab_fixed:
        _render_tab_fixed()

if tab_hist.open:
    with tab_hist:
        _render_tab_hist()
