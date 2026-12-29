"""
================================================================================
[파일명] views/schedule_submit.py
[역할] 파트타임 직원이 전용 링크(bdgrill.kr/schedule)로 접속해
       1) 드롭다운·모바일 키보드 팝업 없이 원터치 칩만으로 5초 내 희망/휴무 스케줄을 신청하고
       2) 상단 [📅 확정 시간표 확인] 탭에서 본인 확정 일정 및 매장 전체 시간표를 조회하는 모바일 전용 페이지
[보안 원칙] 시급 · 예상 급여 · 인건비 관련 데이터는 본 페이지에서 일절 로드·표시하지 않습니다.
================================================================================
"""

from __future__ import annotations

import datetime
import html
import importlib
import re
from urllib.parse import unquote
import streamlit as st

import schedule_utils as _su_sub_mod

if not hasattr(_su_sub_mod, "load_part_identity_hints"):
    _su_sub_mod = importlib.reload(_su_sub_mod)

from staff_doc_utils import verify_staff_doc_token
from store_registry import (
    MASTER_DB_ID,
    get_db_cache_version,
    load_all_stores,
    load_store_settings,
)
from ui_styles import apply_base_theme, format_hhmm4
from schedule_utils import (
    DAY_NAMES,
    OFF_REQUEST_TOKEN,
    WEEKDAY_TIME_PRESETS,
    WEEKEND_TIME_PRESETS,
    clear_schedule_caches,
    get_selectable_weeks,
    get_week_dates,
    load_part_identity_hints,
    load_schedule_bundle,
    normalize_time_cell,
    summarize_daily_staff,
    upsert_employee_request,
)

apply_base_theme(max_width=640)
st.markdown(
    """
    <style>
        [data-testid="stSidebar"], [data-testid="collapsedControl"],
        header[data-testid="stHeader"], footer { display: none !important; }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 0.75rem !important;
            padding-bottom: 5.2rem !important;
        }
        /* 상단 주차/모드 세그먼트 버튼 모바일 잘림 방지 */
        div[data-testid="stButtonGroup"] {
            width: 100% !important;
            display: flex !important;
            flex-wrap: nowrap !important;
        }
        div[data-testid="stButtonGroup"] button {
            flex: 1 1 0 !important;
            min-width: 0 !important;
            padding-left: 0.35rem !important;
            padding-right: 0.35rem !important;
            justify-content: center !important;
            white-space: nowrap !important;
            font-size: 0.82rem !important;
        }
        /* 모바일에서도 2열 가로 유지할 컴팩트 바 */
        .st-key-emp_id_bar div[data-testid="stHorizontalBlock"],
        .st-key-emp_qfill_bar div[data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap !important;
            gap: 0.45rem !important;
            align-items: center !important;
        }
        .st-key-emp_id_bar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(1) {
            flex: 1 1 auto !important;
            min-width: 0 !important;
            width: auto !important;
        }
        .st-key-emp_id_bar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
            flex: 0 0 auto !important;
            min-width: 96px !important;
            width: auto !important;
        }
        .st-key-emp_qfill_bar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
            flex: 1 1 50% !important;
            min-width: 0 !important;
            width: 50% !important;
        }
        .emp-hdr-box {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 0.55rem 0.85rem;
            background: #1C1A17;
            color: #FAF8F4;
            border-radius: 10px;
            margin-bottom: 0.55rem;
        }
        .emp-hdr-title {
            font-size: 0.98rem;
            font-weight: 800;
            letter-spacing: -0.01em;
        }
        .emp-hdr-sub {
            font-size: 0.75rem;
            color: #D6CFC4;
            font-weight: 600;
        }
        .emp-who-badge {
            font-size: 0.92rem;
            font-weight: 800;
            color: #0F172A;
            display: flex;
            align-items: center;
            gap: 6px;
        }
        .emp-type-pill {
            font-size: 0.72rem;
            font-weight: 700;
            padding: 2px 7px;
            border-radius: 999px;
            background: #EFF6FF;
            color: #1D4ED8;
            border: 1px solid #BFDBFE;
        }
        .emp-day-card {
            padding: 7px 2px 3px 2px;
            border-top: 1px dashed #E2E8F0;
            margin-top: 4px;
        }
        .emp-day-card.first {
            border-top: none;
            margin-top: 0;
            padding-top: 2px;
        }
        .emp-day-title {
            font-size: 0.91rem;
            font-weight: 800;
            margin-bottom: 3px;
            display: flex;
            align-items: center;
            gap: 6px;
        }
        .emp-conf-box {
            background: #ECFDF5;
            border: 1.5px solid #6EE7B7;
            border-radius: 11px;
            padding: 12px 14px;
            margin: 6px 0 10px 0;
        }
        .emp-shift-chip {
            display: inline-block;
            background: #FFFFFF;
            border: 1px solid #34D399;
            color: #065F46;
            font-size: 0.86rem;
            font-weight: 800;
            padding: 4px 10px;
            border-radius: 999px;
            margin: 3px 4px 3px 0;
            font-variant-numeric: tabular-nums;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

raw_store_param = str(st.query_params.get("schedule", "") or st.query_params.get("store", "")).strip()
all_stores_map = load_all_stores(include_inactive=True)

if raw_store_param and raw_store_param.lower() not in ("1", "true", "default"):
    store_name = raw_store_param
    if store_name not in all_stores_map:
        decoded = unquote(raw_store_param).strip()
        if decoded in all_stores_map:
            store_name = decoded
    if store_name not in all_stores_map:
        st.error(f"등록되지 않은 매장('{raw_store_param}')의 스케줄 링크입니다. 매니저에게 링크를 다시 요청해 주세요.")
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

target_db_id = store_info["db_id"]
app_cfg = load_store_settings(target_db_id, store_name)
store_title = str(app_cfg.get("store_title") or store_name).strip()

try:
    active_part_names, df_fixed, df_weekly = load_schedule_bundle(
        target_db_id, cache_ver=get_db_cache_version(target_db_id)
    )
except Exception as e:
    st.error(f"스케줄 정보를 불러오는 중 오류가 발생했습니다: {e}")
    st.stop()

if not active_part_names:
    st.warning("현재 등록된 재직 파트타임 직원이 없습니다. 매니저에게 문의해 주세요.")
    st.stop()

# ---- URL 파라미터 파싱 (?emp=이름&tok=HMAC토큰&week=YYYY-MM-DD&mode=view) ----
week_options, default_w_idx = get_selectable_weeks()
qp_week = unquote(str(st.query_params.get("week", "") or "")).strip()
qp_emp = unquote(str(st.query_params.get("emp", "") or "")).strip()
qp_tok = str(st.query_params.get("tok", "") or "").strip()
qp_mode = unquote(str(st.query_params.get("mode", "") or "")).strip().lower()

is_token_locked = bool(
    qp_emp
    and qp_emp in active_part_names
    and qp_tok
    and verify_staff_doc_token(target_db_id, qp_emp, qp_tok)
)

full_week_labels = list(week_options.keys())
short_week_labels = []
short_to_monday: dict[str, datetime.date] = {}
for full_lbl in full_week_labels:
    mon_d = week_options[full_lbl]
    tag = full_lbl.split("(")[0].strip().replace(" ", "")
    s_lbl = f"{tag} ({mon_d.strftime('%m/%d')}~)"
    short_week_labels.append(s_lbl)
    short_to_monday[s_lbl] = mon_d

resolved_w_idx = default_w_idx
if qp_week:
    for idx_w, s_lbl in enumerate(short_week_labels):
        if short_to_monday[s_lbl].strftime("%Y-%m-%d") == qp_week:
            resolved_w_idx = idx_w
            break

st.markdown(
    f'<div class="emp-hdr-box">'
    f'<span class="emp-hdr-title">▪&nbsp; {html.escape(store_title)} 주간 스케줄</span>'
    f'<span class="emp-hdr-sub">모바일 간편 신청 · 조회</span>'
    f'</div>',
    unsafe_allow_html=True,
)

# ---- 1) 상단 모드 전환 (신청 링크 접속 시 항상 '📝 희망 스케줄 신청'이 기본 열림!) ----
MODE_APPLY = "📝 희망 스케줄 신청"
MODE_VIEW = "📅 확정 시간표 확인"
if "emp_sched_mode" not in st.session_state:
    st.session_state["emp_sched_mode"] = MODE_VIEW if qp_mode == "view" else MODE_APPLY

active_mode = (
    st.segmented_control(
        "화면 모드",
        options=[MODE_APPLY, MODE_VIEW],
        label_visibility="collapsed",
        width="stretch",
        key="emp_sched_mode",
    )
    or MODE_APPLY
)

# ---- 2) 주차 선택 (키보드 팝업 없는 3탭 세그먼트 버튼) ----
if "emp_sched_week_short" not in st.session_state or st.session_state["emp_sched_week_short"] not in short_week_labels:
    st.session_state["emp_sched_week_short"] = short_week_labels[resolved_w_idx]

sel_short_week = (
    st.segmented_control(
        "주차 선택",
        options=short_week_labels,
        label_visibility="collapsed",
        width="stretch",
        key="emp_sched_week_short",
    )
    or short_week_labels[resolved_w_idx]
)
sel_monday = short_to_monday[sel_short_week]
week_str = sel_monday.strftime("%Y-%m-%d")
prev_week_str = (sel_monday - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
week_dates = get_week_dates(sel_monday)
sel_week_period_txt = f"{week_dates[0].strftime('%m/%d')}(월) ~ {week_dates[-1].strftime('%m/%d')}(일)"

# ---- 3) 본인 확인 및 타인 스케줄 수정 원천 차단 ----
#   - 개인 카톡 알림톡 링크(is_token_locked=True): 본인 이름으로 완전 고정, [이름 변경] 버튼 제거
#   - 공용 링크(is_token_locked=False): 이름 칩 선택 후 본인 휴대폰 뒤 4자리(미등록 시 생년월일 6자리) 인증 필수
authed_session_key = f"emp_sched_verified_{target_db_id}"

if is_token_locked:
    sel_emp = qp_emp
    st.session_state["emp_sched_selected_name"] = qp_emp
    st.session_state["emp_sched_picker_open"] = False
    is_emp_verified = True
else:
    if "emp_sched_selected_name" not in st.session_state:
        st.session_state["emp_sched_selected_name"] = qp_emp if (qp_emp and qp_emp in active_part_names) else ""
    if "emp_sched_picker_open" not in st.session_state:
        st.session_state["emp_sched_picker_open"] = not bool(st.session_state["emp_sched_selected_name"])

    sel_emp = st.session_state["emp_sched_selected_name"]
    if sel_emp and sel_emp not in active_part_names:
        sel_emp = ""
        st.session_state["emp_sched_selected_name"] = ""
        st.session_state["emp_sched_picker_open"] = True

    is_emp_verified = bool(sel_emp and st.session_state.get(authed_session_key) == sel_emp)

df_conf_week = (
    df_weekly[(df_weekly["주차"].str.strip() == week_str) & (df_weekly["구분"].str.strip() == "확정")].copy()
    if not df_weekly.empty
    else df_weekly.iloc[0:0]
)

# [탭 B] 📅 확정 시간표 확인 모드 — 매장 전체 확정 시간표는 공용 열람 허용
if active_mode == MODE_VIEW:
    if df_conf_week.empty:
        st.info(
            f"⏳ **{sel_week_period_txt}** 주차는 아직 매니저가 시간표를 확정하기 전입니다.\n\n"
            f"상단 **[📝 희망 스케줄 신청]** 탭에서 희망 출근시간을 제출해 주세요."
        )
    else:
        if sel_emp and is_emp_verified:
            my_conf_rows = df_conf_week[df_conf_week["이름"].str.strip() == sel_emp]
            my_shifts = []
            if not my_conf_rows.empty:
                my_r = my_conf_rows.iloc[-1]
                for d_i, d_nm in enumerate(DAY_NAMES):
                    tv = normalize_time_cell(my_r.get(d_nm, ""))
                    if tv:
                        my_shifts.append((d_nm, week_dates[d_i].strftime("%m/%d"), tv))

            if my_shifts:
                chips_html = "".join(
                    f'<span class="emp-shift-chip">{html.escape(d_nm)}({html.escape(md)}) {html.escape(tv)} 출근</span>'
                    for d_nm, md, tv in my_shifts
                )
                st.markdown(
                    f'<div class="emp-conf-box">'
                    f'<div style="font-size:0.92rem;font-weight:800;color:#065F46;margin-bottom:5px;">'
                    f'✅ {html.escape(sel_emp)} 님의 확정 출근 일정 (주 {len(my_shifts)}회)</div>'
                    f'<div>{chips_html}</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
            else:
                st.markdown(
                    f'<div class="emp-conf-box" style="background:#F8FAFC;border-color:#CBD5E1;">'
                    f'<div style="font-size:0.9rem;font-weight:800;color:#334155;">'
                    f'📅 {sel_week_period_txt} 확정 근무표: 배정된 출근 일정이 없습니다 (휴무)</div>'
                    f'</div>',
                    unsafe_allow_html=True,
                )

        with st.container(border=True):
            st.markdown(f"**📋 {store_title} 전체 확정 시간표 ({sel_week_period_txt})**")
            daily_sum = summarize_daily_staff(df_conf_week)
            for d_i, d_nm in enumerate(DAY_NAMES):
                info = daily_sum[d_nm]
                md = week_dates[d_i].strftime("%m/%d")
                if info["count"] == 0:
                    st.markdown(f"- **{d_nm}({md})**: 배정 없음")
                else:
                    crew_txt = ", ".join(
                        f"**🟦{n}({t})**" if (is_emp_verified and n == sel_emp) else f"{n}({t})"
                        for n, t in info["all"]
                    )
                    st.markdown(f"- **{d_nm}({md})** `[{info['count']}명]`: {crew_txt}")
    st.stop()


# ---- [탭 A] 📝 희망 스케줄 신청 모드: 이름 선택 및 본인 인증 ----
def _on_emp_pill_picked():
    picked = st.session_state.get("emp_name_pills_widget")
    if picked and picked in active_part_names:
        if picked != st.session_state.get("emp_sched_selected_name"):
            st.session_state.pop(authed_session_key, None)
        st.session_state["emp_sched_selected_name"] = picked
        st.session_state["emp_sched_picker_open"] = False


if not is_token_locked and (st.session_state["emp_sched_picker_open"] or not sel_emp):
    with st.container(border=True):
        st.markdown("**🙋 본인 이름을 터치해 선택하세요** *(키보드 입력 불필요)*")
        st.pills(
            "본인 이름",
            options=active_part_names,
            default=(sel_emp if sel_emp in active_part_names else None),
            selection_mode="single",
            label_visibility="collapsed",
            key="emp_name_pills_widget",
            on_change=_on_emp_pill_picked,
        )
    if not sel_emp:
        st.caption(f"선택 주차: **{sel_week_period_txt}** · 위에서 본인 이름을 터치하면 본인 확인 후 신청창이 열립니다.")
        st.stop()

# 고정 스케줄 템플릿 조회
emp_fixed_row = {}
is_fixed_emp = False
if not df_fixed.empty:
    matched_f = df_fixed[df_fixed["이름"].str.strip() == sel_emp]
    if not matched_f.empty:
        emp_fixed_row = matched_f.iloc[0].to_dict()
        is_fixed_emp = str(emp_fixed_row.get("구분", "")).strip() == "고정"

tp_txt = "고정 스케줄" if is_fixed_emp else "유동 스케줄"
if is_token_locked:
    with st.container(border=True):
        st.markdown(
            f'<div class="emp-who-badge">'
            f'<span>🔒 {html.escape(sel_emp)} 님</span>'
            f'<span class="emp-type-pill">{tp_txt} · 본인 전용</span>'
            f'</div>'
            f'<div style="font-size:0.76rem;color:#64748B;font-weight:600;margin-top:1px;">대상 기간: {sel_week_period_txt}</div>',
            unsafe_allow_html=True,
        )
else:
    with st.container(border=True, key="emp_id_bar"):
        id_c1, id_c2 = st.columns([2.3, 0.9], vertical_alignment="center")
        with id_c1:
            lock_ico = "🔒" if is_emp_verified else "🙋"
            st.markdown(
                f'<div class="emp-who-badge">'
                f'<span>{lock_ico} {html.escape(sel_emp)} 님</span>'
                f'<span class="emp-type-pill">{tp_txt}</span>'
                f'</div>'
                f'<div style="font-size:0.76rem;color:#64748B;font-weight:600;margin-top:1px;">대상 기간: {sel_week_period_txt}</div>',
                unsafe_allow_html=True,
            )
        with id_c2:
            if st.button("이름 변경", width="stretch", key="btn_change_emp_nm"):
                st.session_state.pop(authed_session_key, None)
                st.session_state["emp_sched_picker_open"] = True
                st.rerun()

# 공용 링크(또는 토큰 미포함 링크) 접속 시 본인 휴대폰 뒤 4자리(미등록 시 생년월일 6자리) 확인 게이트
if not is_emp_verified:
    hints_map = load_part_identity_hints(target_db_id, cache_ver=get_db_cache_version(target_db_id))
    emp_hint = hints_map.get(sel_emp, {})
    exp_tail4 = str(emp_hint.get("phone_tail4") or "").strip()
    exp_birth6 = str(emp_hint.get("birth6") or "").strip()

    with st.container(border=True):
        if not exp_tail4 and not exp_birth6:
            st.warning(
                f"**{sel_emp}** 님은 아직 명부에 본인 확인용 연락처가 등록되어 있지 않습니다. "
                "매니저에게 카카오톡 개인 신청 링크를 요청해 주세요."
            )
            st.stop()

        if exp_tail4:
            prompt_lbl = f"🔐 **{sel_emp}** 님 본인 확인 — 휴대폰 번호 **뒤 4자리**를 입력해 주세요"
            ph_txt = "숫자 4자리 (예: 5678)"
            max_len = 4
        else:
            prompt_lbl = f"🔐 **{sel_emp}** 님 본인 확인 — 생년월일 **6자리(YYMMDD)**를 입력해 주세요"
            ph_txt = "숫자 6자리 (예: 070628)"
            max_len = 6

        st.markdown(prompt_lbl)
        with st.form(f"emp_verify_form_{sel_emp}", border=False):
            pin_in = st.text_input(
                "본인 확인 번호",
                type="password",
                max_chars=max_len,
                placeholder=ph_txt,
                label_visibility="collapsed",
            )
            v_ok = st.form_submit_button("본인 확인 후 신청창 열기", type="primary", width="stretch")

        if v_ok:
            digits_in = re.sub(r"\D", "", pin_in or "")
            matched_ok = (exp_tail4 and digits_in == exp_tail4) or (not exp_tail4 and exp_birth6 and digits_in == exp_birth6)
            if matched_ok:
                st.session_state[authed_session_key] = sel_emp
                st.rerun()
            else:
                st.error("입력하신 확인 번호가 일치하지 않습니다. 본인 정보로 다시 확인해 주세요.")
    st.stop()


# ==============================================================================
# [탭 A · 기본] 📝 희망 스케줄 5초 터치 신청 모드 (항상 바로 열림!)
# ==============================================================================
prev_req_row = {}
last_week_my_row = {}
if not df_weekly.empty:
    matched_r = df_weekly[
        (df_weekly["주차"].str.strip() == week_str)
        & (df_weekly["구분"].str.strip() == "직원요청")
        & (df_weekly["이름"].str.strip() == sel_emp)
    ]
    if not matched_r.empty:
        prev_req_row = matched_r.iloc[-1].to_dict()

    matched_lw_conf = df_weekly[
        (df_weekly["주차"].str.strip() == prev_week_str)
        & (df_weekly["구분"].str.strip() == "확정")
        & (df_weekly["이름"].str.strip() == sel_emp)
    ]
    if not matched_lw_conf.empty:
        last_week_my_row = matched_lw_conf.iloc[-1].to_dict()
    else:
        matched_lw_req = df_weekly[
            (df_weekly["주차"].str.strip() == prev_week_str)
            & (df_weekly["구분"].str.strip() == "직원요청")
            & (df_weekly["이름"].str.strip() == sel_emp)
        ]
        if not matched_lw_req.empty:
            last_week_my_row = matched_lw_req.iloc[-1].to_dict()


def _build_day_presets(day_idx: int) -> tuple[list[str], str]:
    d_nm = DAY_NAMES[day_idx]
    is_wknd = day_idx >= 5
    f_val = normalize_time_cell(emp_fixed_row.get(d_nm, "")) if is_fixed_emp else ""
    base_p = list(WEEKEND_TIME_PRESETS if is_wknd else WEEKDAY_TIME_PRESETS)
    if is_fixed_emp and f_val:
        return [OFF_REQUEST_TOKEN] + [x for x in base_p if x != "휴무"], f_val
    return base_p, f_val


if prev_req_row:
    st.success(f"✓ 제출된 신청 내역이 있습니다 ({str(prev_req_row.get('수정일시', ''))[5:16]}). 수정 후 다시 제출하면 최신 내용으로 반영됩니다.")
elif is_fixed_emp:
    st.caption("💡 평소 고정 출근시간이 선택되어 있습니다. 빠지는 날만 **❌휴무요청**을 터치해 제출하세요.")
else:
    st.caption("💡 출근 가능한 요일의 **출근시간 버튼만 톡톡 터치**해 제출해 주세요.")

with st.container(key="emp_qfill_bar"):
    qb1, qb2 = st.columns(2)
    with qb1:
        if st.button("📋 지난주 내 시간 복사", disabled=(not bool(last_week_my_row)), width="stretch", key=f"btn_lw_copy_{store_name}_{week_str}_{sel_emp}"):
            for d_i, d_nm in enumerate(DAY_NAMES):
                presets_d, f_val_d = _build_day_presets(d_i)
                lw_v = normalize_time_cell(last_week_my_row.get(d_nm, ""))
                pill_k = f"sub_pill_{store_name}_{week_str}_{sel_emp}_{d_nm}"
                cust_k = f"sub_cust_{store_name}_{week_str}_{sel_emp}_{d_nm}"
                if not lw_v:
                    st.session_state[pill_k] = OFF_REQUEST_TOKEN if (is_fixed_emp and f_val_d) else "휴무"
                    st.session_state[cust_k] = ""
                elif lw_v in presets_d:
                    st.session_state[pill_k] = lw_v
                    st.session_state[cust_k] = ""
                else:
                    st.session_state[pill_k] = "직접입력"
                    st.session_state[cust_k] = lw_v
            st.rerun()
    with qb2:
        if st.button("🧹 전체 휴무 초기화", width="stretch", key=f"btn_all_off_{store_name}_{week_str}_{sel_emp}"):
            for d_i, d_nm in enumerate(DAY_NAMES):
                _, f_val_d = _build_day_presets(d_i)
                pill_k = f"sub_pill_{store_name}_{week_str}_{sel_emp}_{d_nm}"
                cust_k = f"sub_cust_{store_name}_{week_str}_{sel_emp}_{d_nm}"
                st.session_state[pill_k] = OFF_REQUEST_TOKEN if (is_fixed_emp and f_val_d) else "휴무"
                st.session_state[cust_k] = ""
            st.rerun()

chosen_days: dict[str, str] = {}
with st.container(border=True):
    for idx, d in enumerate(DAY_NAMES):
        dt = week_dates[idx]
        presets, fixed_val = _build_day_presets(idx)
        prev_val = normalize_time_cell(prev_req_row.get(d, ""), preserve_off_token=True) if prev_req_row else ""

        if prev_req_row:
            init_val = prev_val if prev_val else (OFF_REQUEST_TOKEN if (is_fixed_emp and fixed_val) else "휴무")
        elif fixed_val:
            init_val = fixed_val
        else:
            init_val = "휴무"

        if init_val in presets:
            def_pill = init_val
            def_custom = ""
        else:
            def_pill = "직접입력"
            def_custom = init_val

        pill_key = f"sub_pill_{store_name}_{week_str}_{sel_emp}_{d}"
        cust_key = f"sub_cust_{store_name}_{week_str}_{sel_emp}_{d}"
        if pill_key not in st.session_state:
            st.session_state[pill_key] = def_pill
        if cust_key not in st.session_state and def_custom:
            st.session_state[cust_key] = def_custom

        day_color = "#DC2626" if idx == 6 else ("#2563EB" if idx == 5 else "#0F172A")
        fixed_tag = (
            f'<span style="font-size:0.72rem;background:#DBEAFE;color:#1E40AF;padding:1px 7px;border-radius:999px;font-weight:700;">고정 {html.escape(fixed_val)}</span>'
            if fixed_val
            else ""
        )
        first_cls = " first" if idx == 0 else ""
        st.markdown(
            f'<div class="emp-day-card{first_cls}"><div class="emp-day-title" style="color:{day_color};">'
            f'{d}요일 ({dt.strftime("%m/%d")}) {fixed_tag}</div></div>',
            unsafe_allow_html=True,
        )

        picked_pill = (
            st.pills(
                f"{d}요일 출근시간",
                options=presets,
                selection_mode="single",
                label_visibility="collapsed",
                key=pill_key,
            )
            or (OFF_REQUEST_TOKEN if (is_fixed_emp and fixed_val) else "휴무")
        )

        if picked_pill == "직접입력":
            custom_t = st.text_input(
                f"{d}요일 직접입력",
                placeholder="숫자 4자리 입력 (예: 1630)",
                label_visibility="collapsed",
                key=cust_key,
            )
            chosen_days[d] = format_hhmm4(custom_t)
        elif picked_pill == "휴무":
            chosen_days[d] = ""
        else:
            chosen_days[d] = picked_pill

    active_preview = [
        f"{d}({chosen_days[d]})"
        for d in DAY_NAMES
        if chosen_days.get(d) and chosen_days.get(d) != OFF_REQUEST_TOKEN
    ]
    off_req_preview = [d for d in DAY_NAMES if chosen_days.get(d) == OFF_REQUEST_TOKEN]
    preview_txt = f"출근 희망 {len(active_preview)}일: " + (", ".join(active_preview) if active_preview else "전체 휴무")
    if off_req_preview:
        preview_txt += f"  |  휴무요청: {', '.join(off_req_preview)}"
    st.caption(f"📌 선택 요약 — {preview_txt}")

    memo_in = st.text_input(
        "매니저에게 남길 메모 (선택)",
        value=str(prev_req_row.get("메모", "")),
        placeholder="예: 수요일 시험이라 18시 출근 가능 / 대타 추가 근무 가능",
        key=f"sub_memo_{store_name}_{week_str}_{sel_emp}",
    )

    if st.button("희망 스케줄 제출하기", type="primary", width="stretch", key=f"sub_go_{store_name}_{week_str}_{sel_emp}"):
        with st.spinner("매니저에게 스케줄 요청을 전달하는 중..."):
            upsert_employee_request(target_db_id, week_str, sel_emp, chosen_days, memo_in)
            clear_schedule_caches()
        st.success(f"✅ **{sel_emp}** 님의 {sel_week_period_txt} 스케줄 신청이 완료되었습니다!\n\n• 접수 내역: `{preview_txt}`")
