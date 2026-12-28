"""
================================================================================
[파일명] views/schedule_submit.py
[역할] 파트타임 직원이 전용 링크(bdgrill.kr/schedule)로 접속해
       1) 확정된 본인 출근 일정 및 매장 전체 주간 시간표를 언제든 조회하고
       2) 드롭다운 없이 원터치 칩 버튼(5초 신청 + 지난주 복사)으로 희망/휴무를 제출하는 모바일 페이지
[보안 원칙] 시급 · 예상 급여 · 인건비 관련 데이터는 본 페이지에서 일절 로드·표시하지 않습니다.
================================================================================
"""

from __future__ import annotations

import datetime
import html
from urllib.parse import unquote
import streamlit as st

from store_registry import (
    MASTER_DB_ID,
    get_db_cache_version,
    load_all_stores,
    load_store_settings,
)
from ui_styles import apply_base_theme, format_hhmm4, render_section_banner
from schedule_utils import (
    DAY_NAMES,
    OFF_REQUEST_TOKEN,
    WEEKDAY_TIME_PRESETS,
    WEEKEND_TIME_PRESETS,
    clear_schedule_caches,
    get_selectable_weeks,
    get_week_dates,
    load_schedule_bundle,
    normalize_time_cell,
    summarize_daily_staff,
    upsert_employee_request,
)

apply_base_theme(max_width=680)
st.markdown(
    """
    <style>
        [data-testid="stSidebar"], [data-testid="collapsedControl"] { display: none !important; }
        .emp-day-card {
            padding: 8px 2px 4px 2px;
            border-bottom: 1px dashed #E2E8F0;
        }
        .emp-day-title {
            font-size: 0.94rem;
            font-weight: 800;
            margin-bottom: 2px;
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

st.markdown(
    f"""
    <div class="page-hero" style="padding:0.8rem 1rem;">
        <div class="page-hero-title">▪&nbsp;&nbsp;[{html.escape(store_title)}] 주간 스케줄 확인 · 신청</div>
    </div>
    """,
    unsafe_allow_html=True,
)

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

week_options, default_w_idx = get_selectable_weeks()
qp_week = unquote(str(st.query_params.get("week", "") or "")).strip()
qp_emp = unquote(str(st.query_params.get("emp", "") or "")).strip()

week_labels = list(week_options.keys())
resolved_w_idx = default_w_idx
if qp_week:
    for idx_w, lbl_w in enumerate(week_labels):
        if week_options[lbl_w].strftime("%Y-%m-%d") == qp_week:
            resolved_w_idx = idx_w
            break

PLACEHOLDER = "본인 이름을 선택하세요"
emp_opts = [PLACEHOLDER] + active_part_names
resolved_emp_idx = emp_opts.index(qp_emp) if (qp_emp and qp_emp in emp_opts) else 0

c_w, c_n = st.columns(2)
with c_w:
    sel_week_label = st.selectbox("1. 주차 선택", options=week_labels, index=resolved_w_idx)
    sel_monday = week_options[sel_week_label]
    week_str = sel_monday.strftime("%Y-%m-%d")
    prev_week_str = (sel_monday - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
    week_dates = get_week_dates(sel_monday)

with c_n:
    sel_emp = st.selectbox("2. 본인 이름 선택", options=emp_opts, index=resolved_emp_idx)

if sel_emp == PLACEHOLDER:
    st.info("위에서 **주차**와 **본인 이름**을 선택하면 내 확정 시간표 조회 및 출근 신청 화면이 바로 열립니다.")
    st.stop()

# ---- 1) 해당 주차 확정 시간표가 있으면 최상단에 '내 확정 출근 일정 + 매장 전체 시간표' 즉시 표시 ----
df_conf_week = (
    df_weekly[(df_weekly["주차"].str.strip() == week_str) & (df_weekly["구분"].str.strip() == "확정")].copy()
    if not df_weekly.empty
    else df_weekly.iloc[0:0]
)
is_week_confirmed = not df_conf_week.empty

if is_week_confirmed:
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
            f'📅 {html.escape(sel_week_label)} 확정 근무표: 배정된 출근 일정이 없습니다 (휴무)</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

    with st.expander("📋 매장 전체 확정 시간표 보기", expanded=False):
        daily_sum = summarize_daily_staff(df_conf_week)
        for d_i, d_nm in enumerate(DAY_NAMES):
            info = daily_sum[d_nm]
            md = week_dates[d_i].strftime("%m/%d")
            if info["count"] == 0:
                st.markdown(f"- **{d_nm}({md})**: 배정 없음")
            else:
                crew_txt = ", ".join(
                    f"**{n}({t})**" if n == sel_emp else f"{n}({t})"
                    for n, t in info["all"]
                )
                st.markdown(f"- **{d_nm}({md})** `[{info['count']}명]`: {crew_txt}")

# ---- 2) 고정 템플릿 · 기존 제출 · 지난주 내 스케줄 조회 ----
emp_fixed_row = {}
is_fixed_emp = False
if not df_fixed.empty:
    matched_f = df_fixed[df_fixed["이름"].str.strip() == sel_emp]
    if not matched_f.empty:
        emp_fixed_row = matched_f.iloc[0].to_dict()
        is_fixed_emp = str(emp_fixed_row.get("구분", "")).strip() == "고정"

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


def _render_chip_request_form():
    if is_fixed_emp:
        render_section_banner(
            f"{sel_emp} 님 — 고정 스케줄 (예외 휴무·변경만 터치)",
            badge="5초 터치 신청",
            subtitle="평소 고정 시간이 선택되어 있습니다. 빠지는 날만 '❌휴무요청'을 터치해 제출하세요.",
            accent="blue",
        )
    else:
        render_section_banner(
            f"{sel_emp} 님 — 출근 희망시간 터치 신청",
            badge="5초 터치 신청",
            subtitle="출근 가능한 요일의 시간 버튼만 톡톡 터치해 제출해 주세요.",
            accent="emerald",
        )

    if prev_req_row:
        st.caption(f"✓ 최근 제출 내역이 불러와졌습니다 ({str(prev_req_row.get('수정일시', ''))[:16]}). 다시 제출하면 최신 내용으로 변경됩니다.")

    # 원터치 빠른 채우기 버튼 (지난주 내 시간 그대로 / 전체 휴무)
    qb1, qb2 = st.columns(2)
    with qb1:
        if st.button("📋 지난주 내 시간 그대로 채우기", disabled=(not bool(last_week_my_row)), width="stretch", key=f"btn_lw_copy_{store_name}_{week_str}_{sel_emp}"):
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
        if st.button("🧹 전체 휴무로 비우기", width="stretch", key=f"btn_all_off_{store_name}_{week_str}_{sel_emp}"):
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
                f'<span style="font-size:0.73rem;background:#DBEAFE;color:#1E40AF;padding:1px 7px;border-radius:999px;font-weight:700;">고정 {html.escape(fixed_val)}</span>'
                if fixed_val
                else ""
            )
            st.markdown(
                f'<div class="emp-day-card"><div class="emp-day-title" style="color:{day_color};">'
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
            st.success(f"✅ **{sel_emp}** 님의 {sel_week_label} 스케줄 신청이 완료되었습니다!\n\n• 접수 내역: `{preview_txt}`")


if is_week_confirmed:
    with st.expander("📝 확정된 스케줄에 변동·추가 희망사항 전달하기", expanded=False):
        _render_chip_request_form()
else:
    _render_chip_request_form()
