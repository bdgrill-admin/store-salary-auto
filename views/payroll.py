"""
================================================================================
[파일명] views/payroll.py
[역할] 매장 통합 월별 급여 정산 · 명세서 일괄 발송 · 매출 대비 인건비 경영 분석 페이지
[주요 기능]
1. store_registry 및 '환경설정' 탭과 실시간 연동 (다매장 목록, 공제율, 목표 인건비율 경고선, 정산 기준일)
2. 정규직 급여 계산 구조: 계산급여 = 계약급여 - 제세금 / 입금급여 = 계산급여 +/- 변동급여
3. 해당 정산 기간 내 '정규직근태변동' 내역 자동 조회 및 정규직 급여 표 상단 요약 표시, 정산 확정 시 '정산반영여부' 자동 '완료' 처리
4. 정규직 중도 입·퇴사자 일할 계산기 및 원클릭 표 적용
5. Apps Script 웹앱 연동 세무사(.txt) & 직원 개별 급여명세서 일괄 발송
================================================================================
"""

import io
import html
import importlib
import re
import time
import json
import hashlib
import base64
import datetime
import smtplib
import requests
import pandas as pd
import streamlit as st
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

import staff_alimtalk_utils as _sau_mod

if not hasattr(_sau_mod, "enqueue_payslip_notify_batch"):
    _sau_mod = importlib.reload(_sau_mod)

from contract_utils import create_new_contract
from store_registry import (
    load_all_stores,
    load_store_settings,
    get_secret,
    get_gspread_client,
    get_cached_spreadsheet,
    get_db_cache_version,
    bump_db_cache_version,
    col_index_to_letter,
    dispatch_telegram_alert,
    send_telegram_target,
)
from staff_alimtalk_utils import (
    enqueue_contract_request_notify,
    enqueue_docs_request_notify,
    enqueue_payslip_notify,
    enqueue_payslip_notify_batch,
    is_valid_staff_phone,
    load_staff_phone_map,
    normalize_staff_phone,
    resolve_staff_phone,
)
from staff_doc_utils import validate_korean_rrn
from ui_styles import (
    apply_base_theme,
    clean_account_digits,
    format_kr_phone,
    format_kr_rrn,
    render_auth_gate,
    render_page_header,
    render_section_banner,
)

PAYROLL_BANK_OPTIONS = [
    "KB국민", "신한은행", "우리은행", "하나은행", "NH농협", "IBK기업은행",
    "카카오뱅크", "토스뱅크", "케이뱅크", "새마을금고", "신협", "우체국",
    "SC제일은행", "부산은행", "대구은행(iM뱅크)", "광주은행", "전북은행", "경남은행", "수협은행",
]

STORES = load_all_stores()
SENDER_APP_PASSWORD = get_secret("SENDER_APP_PASSWORD", "")
KST = datetime.timezone(datetime.timedelta(hours=9))


def kst_today() -> datetime.date:
    return datetime.datetime.now(KST).date()


def get_ongoing_period(ref_date: datetime.date, start_day: int = 5):
    """현재 날짜(ref_date)가 속해 있는 진행 중 정산 기간(start_day ~ 익월 start_day-1)을 반환합니다."""
    start_day = min(28, max(1, int(start_day or 5)))
    if ref_date.day >= start_day:
        m_start = ref_date.replace(day=start_day)
        if ref_date.month == 12:
            next_m = ref_date.replace(year=ref_date.year + 1, month=1, day=start_day)
        else:
            next_m = ref_date.replace(month=ref_date.month + 1, day=start_day)
        m_end = next_m - datetime.timedelta(days=1)
    else:
        if ref_date.month == 1:
            m_start = ref_date.replace(year=ref_date.year - 1, month=12, day=start_day)
        else:
            m_start = ref_date.replace(month=ref_date.month - 1, day=start_day)
        m_end = ref_date.replace(day=start_day) - datetime.timedelta(days=1)
    return m_start, m_end


def apply_clean_style():
    apply_base_theme(max_width=1360)
    st.markdown(
        """
        <style>
        .app-header {
            padding: 0.1rem 0 0.4rem 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


apply_clean_style()


def get_settlement_period(base_date: datetime.date, start_day: int = 5):
    start_day = min(28, max(1, int(start_day or 5)))
    if start_day == 1:
        # 매월 1일 기준일 때는 직전 완료된 달력월(전월 1일 ~ 전월 말일)을 정산 기간으로 반환
        first_of_this_month = base_date.replace(day=1)
        end_date = first_of_this_month - datetime.timedelta(days=1)
        start_date = end_date.replace(day=1)
        return start_date, end_date
    if base_date.day >= start_day:
        end_date = base_date.replace(day=start_day - 1)
        first_of_this_month = base_date.replace(day=1)
        prev_month_last = first_of_this_month - datetime.timedelta(days=1)
        start_date = prev_month_last.replace(day=start_day)
    else:
        first_of_this_month = base_date.replace(day=1)
        prev_month_last = first_of_this_month - datetime.timedelta(days=1)
        end_date = prev_month_last.replace(day=start_day - 1)
        prev_prev_last = prev_month_last.replace(day=1) - datetime.timedelta(days=1)
        start_date = prev_prev_last.replace(day=start_day)
    return start_date, end_date


def normalize_ym_label(val: str) -> str:
    s = str(val).strip()
    m = re.match(r"^(?:20)?(\d{2})[-./년\s]+(\d{1,2})월?$", s)
    if m:
        return f"{m.group(1)}.{int(m.group(2)):02d}"
    return s


def parse_sheet_date(val):
    if not val:
        return None
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%y-%m-%d", "%Y. %m. %d", "%y.%m.%d"):
        try:
            return datetime.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_hhmm_to_minutes(val):
    if pd.isna(val) or val is None:
        return 0
    s = str(val).strip()
    if not s or s == "0":
        return 0
    if ":" in s:
        parts = s.split(":")
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            return 0
    m_kor = re.search(r"(?:(\d+)\s*시간)?\s*(?:(\d+)\s*분)?", s)
    if m_kor and (m_kor.group(1) or m_kor.group(2)):
        h = int(m_kor.group(1) or 0)
        m = int(m_kor.group(2) or 0)
        return h * 60 + m
    return 0


def minutes_to_hhmm(total_min: int):
    total_min = int(round(total_min))
    h = total_min // 60
    m = total_min % 60
    return f"{h:02d}:{m:02d}"


def clean_int(val):
    if pd.isna(val) or val is None or str(val).strip() == "":
        return 0
    digits = re.sub(r"[^\d.+-]", "", str(val).strip())
    if digits in ("", "+", "-", "."):
        return 0
    try:
        return int(round(float(digits)))
    except ValueError:
        return 0


def parse_rate(val):
    if pd.isna(val) or val is None or str(val).strip() == "":
        return 0.0
    raw_s = str(val).strip()
    has_pct = "%" in raw_s
    s = raw_s.replace("%", "").strip()
    try:
        num = float(s)
        if has_pct:
            return num / 100.0
        return num / 100.0 if num >= 0.5 else num
    except ValueError:
        return 0.0


def format_ssn(ssn_str):
    if ssn_str is None:
        return ""
    try:
        if pd.isna(ssn_str):
            return ""
    except Exception:
        pass
    raw = str(ssn_str).strip()
    if not raw or raw.lower() in ("nan", "none", "nat", "<na>"):
        return ""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 13:
        return f"{digits[:6]}-{digits[6:]}"
    return raw


def parse_reg_change_amount_info(gubun_str: str, unit_str: str, memo_str: str, hours_per_day: float = 8.0):
    """정규직 근태변동 행에서 부호(+1/-1/0), 환산 일수, 표시용 단위 라벨, 시간 누락 여부를 반환합니다."""
    g = str(gubun_str or "").strip()
    u = str(unit_str or "").strip()
    m = str(memo_str or "").strip()

    if "대체" in g:
        sign = 0
        short_g = "대체휴무"
    elif any(k in g for k in ("기타", "결근", "차감", "휴무", "➖", "-")):
        sign = -1
        short_g = "기타휴무"
    else:
        sign = 1
        short_g = "추가출근"

    missing_hour_num = False
    if "시간" in u:
        target_txt = u if re.search(r"\d", u) else m
        m_hm = re.search(r"(\d+)\s*시간\s*(\d+)\s*분", target_txt)
        m_h = re.search(r"(\d+(?:\.\d+)?)\s*시간", target_txt)
        if m_hm:
            hrs = int(m_hm.group(1)) + int(m_hm.group(2)) / 60.0
        elif m_h:
            hrs = float(m_h.group(1))
        else:
            m_any = re.search(r"(\d+(?:\.\d+)?)", u)
            if m_any:
                hrs = float(m_any.group(1))
            else:
                hrs = 0.0
                if sign != 0:
                    missing_hour_num = True
        equiv_days = hrs / float(hours_per_day) if hours_per_day > 0 else 0.0
        unit_label = f"{hrs:g}시간" if hrs > 0 else "시간미기재"
    else:
        m_d = re.search(r"(\d+(?:\.\d+)?)", u)
        days = float(m_d.group(1)) if m_d else 1.0
        equiv_days = days
        unit_label = f"{days:g}일"

    return sign, equiv_days, unit_label, short_g, missing_hour_num


# =========================================================================
# 1. 관리자 보안 로그인 잠금 ('환경설정' 비밀번호 및 매니저 허용 여부 연동)
# =========================================================================
_payroll_stores = list(STORES.keys())
st.session_state.setdefault("payroll_store_sel", _payroll_stores[0])
if st.session_state["payroll_store_sel"] not in STORES:
    st.session_state["payroll_store_sel"] = _payroll_stores[0]
_boot_store = st.session_state["payroll_store_sel"]
boot_cfg = load_store_settings(STORES[_boot_store]["db_id"], _boot_store)
active_admin_pwd = str(boot_cfg.get("admin_password", "0524")).strip()
active_mgr_pin = str(boot_cfg.get("manager_pin") or STORES[_boot_store].get("manager_pin") or "0524").strip()
allow_mgr = str(boot_cfg.get("allow_mgr_payroll", "FALSE")).upper() == "TRUE"

_is_payroll_authed = bool(
    st.session_state.get("authenticated", False)
    or (allow_mgr and st.session_state.get("staff_mgr_unlocked", False))
)
if not _is_payroll_authed:
    _boot_store = render_page_header(
        "급여정산",
        _payroll_stores,
        store_key="payroll_store_sel",
        refresh_key="payroll_auth_refresh_btn",
        on_refresh=lambda: load_store_settings.clear(),
        header_key="page_top_hdr_payroll_auth",
    )
    boot_cfg = load_store_settings(STORES[_boot_store]["db_id"], _boot_store)
    active_admin_pwd = str(boot_cfg.get("admin_password", "0524")).strip()
    active_mgr_pin = str(boot_cfg.get("manager_pin") or STORES[_boot_store].get("manager_pin") or "0524").strip()
    allow_mgr = str(boot_cfg.get("allow_mgr_payroll", "FALSE")).upper() == "TRUE"
    _boot_title = str(boot_cfg.get("store_title") or _boot_store).strip()
    if not render_auth_gate(
        store_title=_boot_title,
        description="월별 급여 정산 · 명세서 발송 · 인건비 경영분석을 위해 비밀번호를 입력하세요.",
        admin_password=active_admin_pwd,
        form_key=f"payroll_auth_form_{_boot_store}",
        allow_manager=allow_mgr,
        manager_pin=active_mgr_pin,
    ):
        st.stop()


# =========================================================================
# 2. 통합근태DB · 파트타임 · 정규직 · 정규직근태변동 시트 로드 및 월 급여 계산
# =========================================================================
@st.cache_data(ttl=60, show_spinner="통합근태DB에서 근무 및 직원 정보를 불러오는 중...")
def fetch_and_calculate_salary(
    db_id: str,
    start_date: datetime.date,
    end_date: datetime.date,
    base_tax_rate: float,
    high_tax_rate: float,
    high_tax_threshold: int,
    ongoing_start: datetime.date = None,
    ongoing_end: datetime.date = None,
    cache_ver: int = 0,
):
    _ = cache_ver
    db_ss = get_cached_spreadsheet(db_id)
    titles = [s.title.strip() for s in db_ss.worksheets()]

    reg_change_tab = (
        "정규직근태변동"
        if "정규직근태변동" in titles
        else ("정직원근태변동" if "정직원근태변동" in titles else "")
    )
    target_tabs = [t for t in ["통합근태DB", "파트타임", "정규직"] if t in titles]
    if reg_change_tab:
        target_tabs.append(reg_change_tab)
    has_contract_tab = "근로계약서" in titles
    has_docs_tab = "직원서류" in titles

    values_map = {}
    batch_ranges = [f"'{t}'!A:Z" for t in target_tabs]
    batch_keys = list(target_tabs)
    if has_contract_tab:
        batch_ranges.append("'근로계약서'!A:AI")
        batch_keys.append("근로계약서")
    if has_docs_tab:
        batch_ranges.append("'직원서류'!A:K")
        batch_keys.append("직원서류")
    if batch_ranges:
        res = db_ss.values_batch_get(batch_ranges)
        for tab_name, vr in zip(batch_keys, res.get("valueRanges", [])):
            values_map[tab_name] = vr.get("values", [])

    contract_status_map: dict[str, str] = {}
    con_rows = values_map.get("근로계약서", [])
    if len(con_rows) >= 2:
        c_hdr = [str(c).strip() for c in con_rows[0]]
        c_nm_i = c_hdr.index("직원명") if "직원명" in c_hdr else -1
        c_st_i = c_hdr.index("상태") if "상태" in c_hdr else -1
        if c_nm_i >= 0 and c_st_i >= 0:
            for cr in con_rows[1:]:
                cnm = cr[c_nm_i].strip() if len(cr) > c_nm_i else ""
                cst = cr[c_st_i].strip() if len(cr) > c_st_i else ""
                if not cnm:
                    continue
                if cst == "서명완료":
                    contract_status_map[cnm] = "done"
                elif cnm not in contract_status_map:
                    contract_status_map[cnm] = "wait"

    # '직원서류' 탭에 서면 계약서 스캔본 업로드 또는 '기존계약확인' 처리된 기존 직원도 계약 완료('done')로 인정
    doc_rows = values_map.get("직원서류", [])
    if len(doc_rows) >= 2:
        d_hdr = [str(c).strip() for c in doc_rows[0]]
        d_nm_i = d_hdr.index("직원명") if "직원명" in d_hdr else -1
        d_tp_i = d_hdr.index("서류종류") if "서류종류" in d_hdr else -1
        d_url_i = d_hdr.index("드라이브링크") if "드라이브링크" in d_hdr else -1
        d_src_i = d_hdr.index("제출경로") if "제출경로" in d_hdr else -1
        if d_nm_i >= 0 and d_tp_i >= 0:
            legacy_latest: dict[str, str] = {}
            for dr in doc_rows[1:]:
                dnm = dr[d_nm_i].strip() if len(dr) > d_nm_i else ""
                dtp = dr[d_tp_i].strip() if len(dr) > d_tp_i else ""
                if not dnm or dtp != "근로계약서":
                    continue
                durl = dr[d_url_i].strip() if (d_url_i >= 0 and len(dr) > d_url_i) else ""
                dsrc = dr[d_src_i].strip() if (d_src_i >= 0 and len(dr) > d_src_i) else ""
                if durl or dsrc == "기존계약확인":
                    legacy_latest[dnm] = "done"
                elif dsrc == "기존계약해제":
                    legacy_latest[dnm] = ""
            for dnm, dst in legacy_latest.items():
                if dst == "done" and contract_status_map.get(dnm) != "done":
                    contract_status_map[dnm] = "done"

    warnings = []
    attendance_map = {}
    last_att_date_by_emp: dict[str, datetime.date] = {}
    period_all_mins = {}
    period_pending_cnt = 0
    ongoing_all_mins = {}
    ongoing_approved_mins = {}
    ongoing_pending_cnt = 0

    att_rows = values_map.get("통합근태DB", [])
    att_detail_records = []
    weekdays_kr = ["월", "화", "수", "목", "금", "토", "일"]
    if len(att_rows) >= 2:
        headers = [c.strip() for c in att_rows[0]]
        col_idx = {h: i for i, h in enumerate(headers) if h}

        d_i = col_idx.get("날짜", 0)
        n_i = col_idx.get("이름", 1)
        t_i = col_idx.get("근무타임", 2)
        s_i = col_idx.get("시작시간", 3)
        e_i = col_idx.get("종료시간", 4)
        hm_i = col_idx.get("총시간(h:m)", 5)
        app_i = col_idx.get("매니저확인", 7)
        memo_i = col_idx.get("비고", 8)

        emp_mins = {}
        emp_dates = {}

        for row_num, r in enumerate(att_rows[1:], start=2):
            if len(r) <= max(d_i, n_i, hm_i):
                continue
            raw_d = str(r[d_i]).strip()
            emp_name = str(r[n_i]).strip()
            if not raw_d or not emp_name:
                continue

            d_obj = parse_sheet_date(raw_d)
            if not d_obj:
                warnings.append(f"⚠️ [{emp_name}] {raw_d} (DB {row_num}행): 날짜 형식 오류")
                continue

            hm_val = str(r[hm_i]).strip()
            mins = parse_hhmm_to_minutes(hm_val)
            is_checked = str(r[app_i]).strip().upper() == "TRUE" if len(r) > app_i else False

            if mins > 0:
                prev_last = last_att_date_by_emp.get(emp_name)
                if prev_last is None or d_obj > prev_last:
                    last_att_date_by_emp[emp_name] = d_obj

            if ongoing_start and ongoing_end and (ongoing_start <= d_obj <= ongoing_end) and mins > 0:
                ongoing_all_mins[emp_name] = ongoing_all_mins.get(emp_name, 0) + mins
                if is_checked:
                    ongoing_approved_mins[emp_name] = ongoing_approved_mins.get(emp_name, 0) + mins
                else:
                    ongoing_pending_cnt += 1

            if start_date <= d_obj <= end_date:
                if mins <= 0:
                    warnings.append(f"⚠️ [{emp_name}] {d_obj.strftime('%m-%d')} (DB {row_num}행): 근무시간 누락/오류 ({hm_val})")
                    continue

                period_all_mins[emp_name] = period_all_mins.get(emp_name, 0) + mins
                s_t = r[s_i].strip() if len(r) > s_i else ""
                e_t = r[e_i].strip() if len(r) > e_i else ""
                t_val = r[t_i].strip() if len(r) > t_i else ""
                m_note = r[memo_i].strip() if len(r) > memo_i else ""
                clean_note = " / ".join(
                    [ln.strip() for ln in m_note.splitlines() if ln.strip() and "매니저 승인 완료" not in ln and "매니저 확인 완료" not in ln]
                )

                att_detail_records.append({
                    "실근무자": emp_name,
                    "날짜": d_obj.strftime("%Y-%m-%d"),
                    "일자(요일)": f"{d_obj.strftime('%m-%d')} ({weekdays_kr[d_obj.weekday()]})",
                    "구분": t_val,
                    "출퇴근시간": f"{s_t} ~ {e_t}" if (s_t or e_t) else "",
                    "근무시간": minutes_to_hhmm(mins),
                    "분": mins,
                    "승인여부": is_checked,
                    "매니저확인": "✓ 승인완료" if is_checked else "🚨 미승인(제외)",
                    "비고": clean_note,
                })

                if not is_checked:
                    period_pending_cnt += 1
                    warnings.append(
                        f"🚨 [{emp_name}] {d_obj.strftime('%m-%d')} ({s_t}~{e_t}, {hm_val}): **매니저 미확인 상태 (급여 집계 제외됨)**"
                    )
                    continue

                emp_mins[emp_name] = emp_mins.get(emp_name, 0) + mins
                emp_dates.setdefault(emp_name, []).append(d_obj.strftime("%m-%d"))

        for emp_name, t_min in emp_mins.items():
            unique_dates = sorted(list(set(emp_dates.get(emp_name, []))))
            attendance_map[emp_name] = {
                "total_min": t_min,
                "total_hhmm": minutes_to_hhmm(t_min),
                "work_dates": ", ".join(unique_dates),
            }

    def parse_tab_records(tab_name: str, req_col: str = "이름"):
        all_rows = values_map.get(tab_name, [])
        if len(all_rows) < 2:
            return []
        headers = [c.strip() for c in all_rows[0]]
        records = []
        for row_num, r in enumerate(all_rows[1:], start=2):
            row_dict = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
            if row_dict.get(req_col):
                row_dict["_sheet_row"] = row_num
                records.append(row_dict)
        return records

    part_records = parse_tab_records("파트타임")
    part_list = []
    processed_lookup_names = set()
    lookup_to_report_meta = {}

    period_all_gross, period_all_net, period_approved_net = 0, 0, 0
    ongoing_all_gross, ongoing_all_net, ongoing_approved_net = 0, 0, 0

    all_att_names = set(attendance_map.keys()) | set(period_all_mins.keys()) | set(ongoing_all_mins.keys())

    # 동일 근무자(lookup_name) 중복 행(퇴사+재입사 등) 이중 지급 방지: 재직 행 최우선 1개만 매칭
    dedup_part_records = []
    lookup_index_map = {}
    for rec in part_records:
        report_name = str(rec.get("이름", "")).strip()
        if not report_name:
            continue
        act_val = str(rec.get("실근무자", "")).strip()
        memo_val = str(rec.get("메모", "")).strip()
        if act_val:
            l_nm = act_val
        elif memo_val and "퇴사" not in memo_val and len(memo_val) <= 5 and memo_val in all_att_names:
            l_nm = memo_val
        else:
            l_nm = report_name

        rec_status = str(rec.get("상태", "재직")).strip()
        is_active_rec = rec_status != "퇴사"
        item_pair = (l_nm, rec, is_active_rec)
        if l_nm not in lookup_index_map:
            lookup_index_map[l_nm] = len(dedup_part_records)
            dedup_part_records.append(item_pair)
        else:
            prev_idx = lookup_index_map[l_nm]
            _, _, prev_active = dedup_part_records[prev_idx]
            # 기존이 퇴사이고 새 행이 재직이거나, 같은 상태끼리는 최신(하단) 행을 우선 채택
            if is_active_rec or (not prev_active):
                dedup_part_records[prev_idx] = item_pair

    roster_meta_map: dict[tuple[str, str], dict] = {}
    part_period_changes: list[dict] = []
    inactive_45d_part: list[dict] = []
    proxy_account_list: list[dict] = []
    ref_inactive_dt = max(end_date, kst_today())

    for lookup_name, rec, is_active_rec in dedup_part_records:
        report_name = str(rec.get("이름", "")).strip()
        act_val = str(rec.get("실근무자", "")).strip()
        memo_val = str(rec.get("메모", "")).strip()

        wage = clean_int(rec.get("시급", 0))
        processed_lookup_names.add(lookup_name)
        lookup_to_report_meta[lookup_name] = {
            "report_name": report_name,
            "wage": wage,
        }
        roster_meta_map[("파트타임", report_name)] = {
            "sheet_row": int(rec.get("_sheet_row", 0) or 0),
            "name": report_name,
            "actual": act_val,
            "lookup_name": lookup_name,
            "status": str(rec.get("상태", "재직")).strip(),
            "join_date": str(rec.get("입사일자", "")).strip(),
            "retire_date": str(rec.get("퇴사일자", "")).strip(),
            "phone": str(rec.get("연락처", "")).strip(),
            "wage": wage,
        }

        p_join_dt = parse_sheet_date(rec.get("입사일자", ""))
        p_ret_dt = parse_sheet_date(rec.get("퇴사일자", ""))
        if p_join_dt and start_date <= p_join_dt <= end_date:
            part_period_changes.append({"type": "신규입사", "name": report_name, "actual": act_val, "date": p_join_dt.strftime("%Y-%m-%d")})
        if p_ret_dt and start_date <= p_ret_dt <= end_date:
            part_period_changes.append({"type": "퇴사정산", "name": report_name, "actual": act_val, "date": p_ret_dt.strftime("%Y-%m-%d")})

        # 최근 45일 이상 출근 기록이 없는 재직 파트타임 자동 감지 (입사 30일 이상 경과자 대상)
        if is_active_rec:
            joined_long_enough = (p_join_dt is None) or ((ref_inactive_dt - p_join_dt).days >= 30)
            last_d = last_att_date_by_emp.get(lookup_name) or last_att_date_by_emp.get(report_name)
            days_since_att = (ref_inactive_dt - last_d).days if last_d else 999
            if joined_long_enough and days_since_att >= 45 and period_all_mins.get(lookup_name, 0) == 0 and ongoing_all_mins.get(lookup_name, 0) == 0:
                inactive_45d_part.append({
                    "sheet_row": int(rec.get("_sheet_row", 0) or 0),
                    "name": report_name,
                    "actual": act_val,
                    "join_date": str(rec.get("입사일자", "")).strip(),
                    "last_att": last_d.strftime("%Y-%m-%d") if last_d else "기록없음",
                    "days_idle": days_since_att if last_d else None,
                })

        # 선택 기간 실시간 합계 (미승인 포함)
        p_all_m = period_all_mins.get(lookup_name, 0)
        if p_all_m > 0:
            g_all = int(round(wage * (p_all_m / 60.0)))
            r_all = high_tax_rate if g_all >= high_tax_threshold else base_tax_rate
            period_all_gross += g_all
            period_all_net += int(round(g_all * (1.0 - r_all)))

        # 현재 진행 중 정산월 실시간 합계 (미승인 포함)
        o_all_m = ongoing_all_mins.get(lookup_name, 0)
        if o_all_m > 0:
            og_all = int(round(wage * (o_all_m / 60.0)))
            or_all = high_tax_rate if og_all >= high_tax_threshold else base_tax_rate
            ongoing_all_gross += og_all
            ongoing_all_net += int(round(og_all * (1.0 - or_all)))

        o_app_m = ongoing_approved_mins.get(lookup_name, 0)
        if o_app_m > 0:
            og_app = int(round(wage * (o_app_m / 60.0)))
            or_app = high_tax_rate if og_app >= high_tax_threshold else base_tax_rate
            ongoing_approved_net += int(round(og_app * (1.0 - or_app)))

        att = attendance_map.get(lookup_name, {"total_min": 0, "total_hhmm": "00:00", "work_dates": ""})
        if att["total_min"] == 0:
            continue

        if act_val and act_val != report_name:
            proxy_account_list.append({
                "gubun": "파트타임",
                "holder": report_name,
                "worker": act_val,
                "bank": str(rec.get("은행명", "")).strip(),
                "account": str(rec.get("계좌번호", "")).strip(),
            })

        gross_pay = int(round(wage * (att["total_min"] / 60.0)))
        rate_float = high_tax_rate if gross_pay >= high_tax_threshold else base_tax_rate
        rate_str = f"{rate_float * 100:g}%"
        net_pay = int(round(gross_pay * (1.0 - rate_float)))
        period_approved_net += net_pay

        disp_memo = f"[실근무: {act_val}] {memo_val}".strip() if (act_val and act_val != report_name) else memo_val
        part_list.append({
            "이름": report_name,
            "주민번호": format_ssn(rec.get("주민번호", "")),
            "은행명": str(rec.get("은행명", "")).strip(),
            "계좌번호": str(rec.get("계좌번호", "")).strip(),
            "시급": wage,
            "총시간": att["total_hhmm"],
            "총급여": gross_pay,
            "기타급여": 0,
            "공제율": rate_str,
            "최종급여": net_pay,
            "기타급여사유": "",
            "비고": disp_memo,
            "근무일자": att["work_dates"],
            "텔레그램ID": str(rec.get("텔레그램ID", "")).strip(),
            "이메일": str(rec.get("이메일", "")).strip(),
            "연락처": str(rec.get("연락처", "")).strip(),
        })

    for emp_n, att in attendance_map.items():
        if emp_n not in processed_lookup_names and att["total_min"] > 0:
            warnings.append(f"⚠️ [{emp_n}] '파트타임' 탭에 등록되지 않은 근무자입니다. 사이드바 '직원 관리'에서 등록해 주세요.")
            part_list.append({
                "이름": emp_n,
                "주민번호": "",
                "은행명": "",
                "계좌번호": "",
                "시급": 0,
                "총시간": att["total_hhmm"],
                "총급여": 0,
                "기타급여": 0,
                "공제율": f"{base_tax_rate * 100:g}%",
                "최종급여": 0,
                "기타급여사유": "",
                "비고": "명부 미등록",
                "근무일자": att["work_dates"],
                "텔레그램ID": "",
                "이메일": "",
                "연락처": "",
            })

    REG_HOURS_PER_DAY = 8.0
    raw_rc_all = parse_tab_records(reg_change_tab, req_col="발생일") if reg_change_tab else []
    rc_names_in_period = set()
    for _rc_r in raw_rc_all:
        _rc_dt = parse_sheet_date(_rc_r.get("발생일", ""))
        if _rc_dt and start_date <= _rc_dt <= end_date:
            _rc_nm = str(_rc_r.get("이름", "")).strip()
            if _rc_nm:
                rc_names_in_period.add(_rc_nm)

    ins_records = parse_tab_records("정규직")
    reg_calc_pay_map = {}
    ins_base_rows = []
    reg_prorate_candidates: list[dict] = []
    total_period_days_calc = max(1, (end_date - start_date).days + 1)

    for rec in ins_records:
        name = str(rec.get("이름", "")).strip()
        if not name:
            continue
        act_reg = str(rec.get("실근무자", "")).strip()
        status = str(rec.get("상태", "재직")).strip()
        join_raw = str(rec.get("입사일자", "")).strip()
        join_dt = parse_sheet_date(join_raw) if join_raw else None
        retire_raw = str(rec.get("퇴사일자", "")).strip()
        retire_dt = parse_sheet_date(retire_raw) if retire_raw else None
        if status == "퇴사":
            # 정산 시작일 이후 중도 퇴사자이거나 해당 기간 근태변동이 있는 경우 누락하지 않고 포함
            if not ((retire_dt and retire_dt >= start_date) or (name in rc_names_in_period)):
                continue
            warnings.append(
                f"⚠️ [정규직 {name}] 퇴사 상태(퇴사일: {retire_raw or '미입력'})이나 이번 정산기간 내 근무/변동 대상이라 표에 포함되었습니다. 일할 계산기를 확인해 주세요."
            )

        contract_pay = clean_int(rec.get("계약급여", 0))
        old_net = clean_int(rec.get("계산급여", 0)) or clean_int(rec.get("최종급여", 0))
        tax_val = clean_int(rec.get("제세금", 0))
        if tax_val == 0 and contract_pay > 0 and 0 < old_net < contract_pay:
            tax_val = contract_pay - old_net
        calc_pay = max(0, contract_pay - tax_val) if contract_pay > 0 else old_net
        reg_calc_pay_map[name] = calc_pay
        ins_base_rows.append((name, rec, contract_pay, tax_val, calc_pay))

        roster_meta_map[("정규직", name)] = {
            "sheet_row": int(rec.get("_sheet_row", 0) or 0),
            "name": name,
            "actual": act_reg,
            "lookup_name": act_reg or name,
            "status": status,
            "join_date": join_raw,
            "retire_date": retire_raw,
            "phone": str(rec.get("연락처", "")).strip(),
            "contract_pay": contract_pay,
            "tax_val": tax_val,
        }
        if act_reg and act_reg != name:
            proxy_account_list.append({
                "gubun": "정규직",
                "holder": name,
                "worker": act_reg,
                "bank": str(rec.get("은행명", "")).strip(),
                "account": str(rec.get("계좌번호", "")).strip(),
            })

        is_mid_join = bool(join_dt and start_date < join_dt <= end_date)
        is_mid_retire = bool(retire_dt and start_date <= retire_dt < end_date)
        if is_mid_join or is_mid_retire:
            eff_s = max(start_date, join_dt) if (join_dt and join_dt > start_date) else start_date
            eff_e = min(end_date, retire_dt) if (retire_dt and retire_dt < end_date) else end_date
            w_days = max(1, (eff_e - eff_s).days + 1) if eff_e >= eff_s else 1
            est_prorated = int(round((calc_pay / total_period_days_calc) * w_days, -1)) if calc_pay > 0 else 0
            tags = []
            if is_mid_join:
                tags.append(f"{join_dt.strftime('%m/%d')} 중도입사")
            if is_mid_retire:
                tags.append(f"{retire_dt.strftime('%m/%d')} 중도퇴사")
            reg_prorate_candidates.append({
                "name": name,
                "reason": " · ".join(tags),
                "work_days": w_days,
                "total_days": total_period_days_calc,
                "calc_pay": calc_pay,
                "prorated_pay": est_prorated,
                "diff_var": est_prorated - calc_pay,
            })

    # 해당 정산 기간(start_date ~ end_date)의 정규직 특근/휴무 변동 내역 필터링 및 자동 금액 산정
    # 1일 특근/차감 기준액 = 계산급여(세후) × 12 ÷ 365 (원 미만 절사), 시간단위 = 1일 기준액 ÷ 8시간 × 시간
    reg_changes_list = []
    reg_auto_equiv_days = {}
    reg_auto_reasons = {}
    if reg_change_tab:
        for r in raw_rc_all:
            d_obj = parse_sheet_date(r.get("발생일", ""))
            if d_obj and start_date <= d_obj <= end_date:
                emp_nm = str(r.get("이름", "")).strip()
                gubun_s = str(r.get("구분", "")).strip()
                unit_s = str(r.get("일수_시간", "")).strip()
                memo_s = str(r.get("상세메모", "")).strip()
                status_s = str(r.get("정산반영여부", "대기") or "대기").strip()

                sign, equiv_days, unit_lbl, short_g, missing_hr = parse_reg_change_amount_info(
                    gubun_s, unit_s, memo_s, hours_per_day=REG_HOURS_PER_DAY
                )
                if missing_hr:
                    warnings.append(
                        f"⚠️ [정규직 {emp_nm}] {d_obj.strftime('%m-%d')} '{gubun_s}' 시간단위 기록에 시간 숫자가 없어 0원으로 계산되었습니다. 사유란 또는 단위를 확인해 주세요."
                    )

                emp_calc_pay = reg_calc_pay_map.get(emp_nm, 0)
                emp_daily_pay = int((emp_calc_pay * 12) // 365) if emp_calc_pay > 0 else 0
                item_est_amt = sign * int(emp_daily_pay * equiv_days)

                if emp_nm:
                    reg_auto_equiv_days[emp_nm] = reg_auto_equiv_days.get(emp_nm, 0.0) + (sign * equiv_days)
                    # 사유 요약 문구 생성 (메모에서 중복된 '4시간' 등은 깔끔하게 유지)
                    memo_clean = re.sub(r"[/·\s]*\d+(?:\.\d+)?\s*시간\s*$", "", memo_s).strip(" /·")
                    note_part = f"({memo_clean})" if memo_clean else ""
                    reg_auto_reasons.setdefault(emp_nm, []).append((
                        d_obj.strftime("%Y-%m-%d"),
                        f"{d_obj.strftime('%m/%d')} {short_g} {unit_lbl}{note_part}",
                    ))

                reg_changes_list.append({
                    "발생일": d_obj.strftime("%Y-%m-%d"),
                    "이름": emp_nm,
                    "구분": gubun_s,
                    "적용단위": unit_lbl,
                    "산정금액": f"{item_est_amt:+,}원" if sign != 0 else "0원 (대체)",
                    "사유 및 정산 메모": memo_s,
                    "반영여부": status_s,
                })

    ins_list = []
    for name, rec, contract_pay, tax_val, calc_pay in ins_base_rows:
        daily_pay = int((calc_pay * 12) // 365) if calc_pay > 0 else 0
        net_equiv = reg_auto_equiv_days.get(name, 0.0)
        if abs(net_equiv) > 1e-9 and daily_pay > 0:
            s_dir = 1 if net_equiv >= 0 else -1
            auto_var_pay = s_dir * int(abs(net_equiv) * daily_pay)
        else:
            auto_var_pay = 0

        sorted_rsns = [txt for _, txt in sorted(reg_auto_reasons.get(name, []), key=lambda x: x[0])]
        auto_var_rsn = ", ".join(sorted_rsns)
        in_pay = max(0, calc_pay + auto_var_pay)

        ins_list.append({
            "이름": name,
            "주민번호": format_ssn(rec.get("주민번호", "")),
            "은행명": str(rec.get("은행명", "")).strip(),
            "계좌번호": str(rec.get("계좌번호", "")).strip(),
            "계약급여": contract_pay,
            "제세금": tax_val,
            "계산급여": calc_pay,
            "변동급여": auto_var_pay,
            "변동급여사유": auto_var_rsn,
            "입금급여": in_pay,
            "비고": str(rec.get("메모", "") or rec.get("비고", "")).strip(),
            "텔레그램ID": str(rec.get("텔레그램ID", "")).strip(),
            "이메일": str(rec.get("이메일", "")).strip(),
            "연락처": str(rec.get("연락처", "")).strip(),
        })

    df_reg_changes = pd.DataFrame(reg_changes_list)
    if not df_reg_changes.empty:
        df_reg_changes = df_reg_changes.sort_values(["발생일", "이름"], ascending=[True, True]).reset_index(drop=True)

    # 파트타임 인별 상세 근로내역에 예금주명/시급 매핑
    for d_rec in att_detail_records:
        lk_nm = d_rec["실근무자"]
        meta = lookup_to_report_meta.get(lk_nm, {"report_name": lk_nm, "wage": 0})
        r_nm = meta["report_name"]
        w_val = meta["wage"]
        d_rec["이름"] = r_nm
        d_rec["표시이름"] = f"{r_nm} (실근무: {lk_nm})" if r_nm != lk_nm else r_nm
        d_rec["시급"] = w_val
        d_rec["일환산급여"] = int(round(w_val * (d_rec["분"] / 60.0))) if w_val > 0 else 0

    df_att_details = pd.DataFrame(att_detail_records)
    if not df_att_details.empty:
        df_att_details = df_att_details.sort_values(["날짜", "출퇴근시간", "이름"], ascending=[True, True, True]).reset_index(drop=True)

    realtime_info = {
        "period_all_gross": period_all_gross,
        "period_all_net": period_all_net,
        "period_approved_net": period_approved_net,
        "period_pending_cnt": period_pending_cnt,
        "ongoing_all_gross": ongoing_all_gross,
        "ongoing_all_net": ongoing_all_net,
        "ongoing_approved_net": ongoing_approved_net,
        "ongoing_pending_cnt": ongoing_pending_cnt,
        "df_att_details": df_att_details,
        "contract_status_map": contract_status_map,
        "roster_meta_map": roster_meta_map,
        "reg_prorate_candidates": reg_prorate_candidates,
        "part_period_changes": part_period_changes,
        "inactive_45d_part": inactive_45d_part,
        "proxy_account_list": proxy_account_list,
    }
    return pd.DataFrame(ins_list), pd.DataFrame(part_list), warnings, df_reg_changes, realtime_info


def mark_reg_changes_settled(db_id: str, start_date: datetime.date, end_date: datetime.date) -> int:
    """정산 확정 시 해당 정산 기간 내 '정규직근태변동' 시트의 '정산반영여부'를 '완료'로 변경합니다."""
    if not db_id:
        return 0
    ss = get_cached_spreadsheet(db_id)
    title_map = {s.title.strip(): s for s in ss.worksheets()}
    ws = title_map.get("정규직근태변동") or title_map.get("정직원근태변동")
    if ws is None:
        return 0
    rows = ws.get_all_values()
    if len(rows) < 2:
        return 0

    headers = [str(c).strip() for c in rows[0]]
    date_col_idx = headers.index("발생일") if "발생일" in headers else 0
    status_col_idx = headers.index("정산반영여부") if "정산반영여부" in headers else 5
    col_letters = col_index_to_letter(status_col_idx + 1)

    batch_payload = []
    for row_idx, r in enumerate(rows[1:], start=2):
        raw_d = r[date_col_idx].strip() if len(r) > date_col_idx else ""
        if not raw_d:
            continue
        d_obj = parse_sheet_date(raw_d)
        if d_obj and start_date <= d_obj <= end_date:
            cur_status = r[status_col_idx].strip() if len(r) > status_col_idx else ""
            if cur_status != "완료":
                batch_payload.append({
                    "range": f"{col_letters}{row_idx}",
                    "values": [["완료"]],
                })

    if batch_payload:
        ws.batch_update(batch_payload, value_input_option="RAW")
        bump_db_cache_version(db_id)

    return len(batch_payload)


# =========================================================================
# 3. 급여 히스토리 저장 및 매출 연동 경영 분석 함수
# =========================================================================
def _parse_special_amount(raw_val) -> int:
    """과거 급여 탭의 '특이사항' 열에서 선두 금액(예: '172,820', '98,554(하루치추가)')만 안전하게 추출."""
    s = str(raw_val or "").strip()
    if not s:
        return 0
    m = re.match(r"^([+-]?\d{1,3}(?:,\d{3})+|[+-]?\d{4,})(?:\s|\(|$|원)", s)
    if not m:
        return 0
    return clean_int(m.group(1))


def _parse_grid_values(all_rows: list):
    ins_sum, part_sum = 0, 0
    total_part_mins = 0
    reg_items = []
    part_items = []
    mode = None
    col_map = {}

    skip_names = {"소계", "소계(A)", "소계(B)", "합계", "총계", "총계(A+B)", "실지급총계", "실지급액총계"}

    for r in all_rows:
        vals = [str(v).strip() if v is not None else "" for v in r]
        if "이름" in vals and "계약급여" in vals:
            # 같은 시트에 수정본 정규직 표가 다시 나오면 마지막(최종본) 표만 반영
            mode = "정규직"
            col_map = {v: i for i, v in enumerate(vals) if v}
            ins_sum = 0
            reg_items = []
            continue
        elif "이름" in vals and "시급" in vals:
            # 같은 시트에 수정본 파트타임 표가 다시 나오면 마지막(최종본) 표만 반영 (예: 26.07)
            mode = "파트타임"
            col_map = {v: i for i, v in enumerate(vals) if v}
            part_sum = 0
            total_part_mins = 0
            part_items = []
            continue
        elif "파출" in vals and "지급액" in vals:
            mode = None
            col_map = {}
            continue

        has_pay_col = any(k in col_map for k in ("추가최종", "입금급여", "최종급여", "실지급액"))
        if mode and "이름" in col_map and has_pay_col:
            name_val = vals[col_map["이름"]] if col_map["이름"] < len(vals) else ""
            if not name_val or name_val in skip_names or "프롬프트" in name_val:
                continue

            if mode == "정규직":
                net_col_key = "입금급여" if "입금급여" in col_map else ("최종급여" if "최종급여" in col_map else "실지급액")
                base_net = clean_int(vals[col_map[net_col_key]]) if col_map[net_col_key] < len(vals) else 0
                if base_net == 0:
                    continue
                extra_special = 0
                if "입금급여" not in col_map and "특이사항" in col_map and col_map["특이사항"] < len(vals):
                    extra_special = _parse_special_amount(vals[col_map["특이사항"]])
                net_val = base_net + extra_special
                ins_sum += net_val
                gross_val = clean_int(vals[col_map["계약급여"]]) if ("계약급여" in col_map and col_map["계약급여"] < len(vals)) else net_val
                reg_items.append({
                    "구분": "정규직",
                    "이름": name_val,
                    "시급": 0,
                    "근무분": 0,
                    "총급여": gross_val,
                    "최종급여": net_val,
                })
            else:
                net_val = 0
                if "추가최종" in col_map and col_map["추가최종"] < len(vals):
                    net_val = clean_int(vals[col_map["추가최종"]])
                if net_val == 0:
                    for k in ("최종급여", "실지급액", "입금급여"):
                        if k in col_map and col_map[k] < len(vals):
                            net_val = clean_int(vals[col_map[k]])
                            if net_val != 0:
                                break
                if net_val == 0:
                    continue
                part_sum += net_val
                extra_h = clean_int(vals[col_map["기타급여"]]) if ("기타급여" in col_map and col_map["기타급여"] < len(vals)) else 0
                gross_val = (clean_int(vals[col_map["총급여"]]) + extra_h) if ("총급여" in col_map and col_map["총급여"] < len(vals)) else net_val
                wage_val = clean_int(vals[col_map["시급"]]) if ("시급" in col_map and col_map["시급"] < len(vals)) else 0
                mins_val = parse_hhmm_to_minutes(vals[col_map["총시간"]]) if ("총시간" in col_map and col_map["총시간"] < len(vals)) else 0
                total_part_mins += mins_val
                part_items.append({
                    "구분": "파트타임",
                    "이름": name_val,
                    "시급": wage_val,
                    "근무분": mins_val,
                    "총급여": gross_val,
                    "최종급여": net_val,
                })

    return {
        "regular": ins_sum,
        "part": part_sum,
        "total": ins_sum + part_sum,
        "part_mins": total_part_mins,
        "staff": reg_items + part_items,
    }


def save_history_to_gsheet(hist_id: str, df_ins: pd.DataFrame, df_part: pd.DataFrame, target_date: datetime.date):
    sheet_name = target_date.strftime("%y.%m")

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        start_row = 0
        wrote_any = False
        if not df_ins.empty:
            df_ins.to_excel(writer, sheet_name=sheet_name, index=False, startrow=start_row)
            start_row += len(df_ins) + 3
            wrote_any = True
        if not df_part.empty:
            df_part.to_excel(writer, sheet_name=sheet_name, index=False, startrow=start_row)
            wrote_any = True
        if not wrote_any:
            pd.DataFrame({"안내": ["내역 없음"]}).to_excel(writer, sheet_name=sheet_name, index=False)
    excel_bytes = buf.getvalue()

    if not hist_id:
        return "구글 히스토리 시트 ID 미설정 (엑셀 다운로드만 가능)", excel_bytes

    ss = get_cached_spreadsheet(hist_id)

    grid_rows = []
    if not df_ins.empty:
        grid_rows.append(df_ins.columns.tolist())
        grid_rows.extend(df_ins.fillna("").astype(str).values.tolist())
        grid_rows.append([])
        grid_rows.append([])
    if not df_part.empty:
        grid_rows.append(df_part.columns.tolist())
        grid_rows.extend(df_part.fillna("").astype(str).values.tolist())

    title_map = {ws_i.title.strip(): ws_i for ws_i in ss.worksheets()}
    prev_len = 0
    prev_cols = 0
    if sheet_name in title_map:
        ws = title_map[sheet_name]
        try:
            old_vals = ws.get_all_values()
            prev_len = len(old_vals)
            prev_cols = max([len(r) for r in old_vals], default=0)
        except Exception:
            prev_len = 0
    else:
        ws = ss.add_worksheet(title=sheet_name, rows=max(len(grid_rows) + 10, 50), cols=20)

    if grid_rows:
        ws.update(range_name="A1", values=grid_rows, value_input_option="RAW")
        new_len = len(grid_rows)
        new_cols = max([len(r) for r in grid_rows], default=1)
        if prev_len > new_len:
            end_col = col_index_to_letter(max(new_cols, prev_cols, 15))
            ws.batch_clear([f"A{new_len + 1}:{end_col}{prev_len}"])

    return f"구글 시트 탭 [{sheet_name}] 저장 완료", excel_bytes


@st.cache_data(ttl=300, show_spinner="매출 관리 시트에서 월별 매출을 불러오는 중...")
def load_gsheet_sales(sales_id: str) -> pd.DataFrame:
    if not sales_id:
        return pd.DataFrame(columns=["정산월", "총매출"])
    try:
        ss = get_cached_spreadsheet(sales_id)
        try:
            rows = ss.values_get("'월별매출'!A:C").get("values", [])
        except Exception:
            rows = ss.worksheets()[0].get_all_values()
        if len(rows) < 2:
            return pd.DataFrame(columns=["정산월", "총매출"])

        headers = [c.strip() for c in rows[0]]
        ym_idx = headers.index("정산월") if "정산월" in headers else 0
        sales_idx = headers.index("총매출") if "총매출" in headers else 1

        records = []
        for r in rows[1:]:
            if len(r) <= max(ym_idx, sales_idx):
                continue
            ym = normalize_ym_label(r[ym_idx])
            val = clean_int(r[sales_idx])
            if re.match(r"^\d{2}\.\d{2}$", ym) and val > 0:
                records.append({"정산월": ym, "총매출": val})

        df_sales = pd.DataFrame(records)
        if not df_sales.empty:
            df_sales = df_sales.drop_duplicates(subset=["정산월"], keep="last").sort_values("정산월").reset_index(drop=True)
        return df_sales
    except Exception:
        return pd.DataFrame(columns=["정산월", "총매출"])


@st.cache_data(ttl=300, show_spinner="구글 히스토리 시트에서 누적 추이를 분석하는 중...")
def load_gsheet_history(hist_id: str, sales_id: str = ""):
    if not hist_id:
        return pd.DataFrame(), pd.DataFrame()
    try:
        ss = get_cached_spreadsheet(hist_id)
    except Exception:
        return pd.DataFrame(), pd.DataFrame()

    monthly_map = {}
    staff_rows = []
    worksheets = ss.worksheets()
    past_ws_title = None
    month_tabs = []

    for ws in worksheets:
        raw_title = ws.title
        stripped = raw_title.strip()
        if stripped == "과거요약":
            past_ws_title = raw_title
            continue
        sname = normalize_ym_label(stripped)
        if re.match(r"^\d{2}\.\d{2}$", sname):
            month_tabs.append((raw_title, sname))

    batch_titles = []
    if past_ws_title is not None:
        batch_titles.append(past_ws_title)
    batch_titles.extend([raw_t for raw_t, _ in month_tabs])

    values_map = {}
    if batch_titles:
        try:
            res = ss.values_batch_get([f"'{t}'!A:Z" for t in batch_titles])
            for raw_t, vr in zip(batch_titles, res.get("valueRanges", [])):
                values_map[raw_t] = vr.get("values", [])
        except Exception:
            for ws in worksheets:
                if ws.title in batch_titles:
                    values_map[ws.title] = ws.get_all_values()

    if past_ws_title is not None:
        p_rows = values_map.get(past_ws_title, [])
        for r in p_rows[1:]:
            if len(r) < 2:
                continue
            ym = normalize_ym_label(r[0])
            tot_val = clean_int(r[1])
            if re.match(r"^\d{2}\.\d{2}$", ym) and tot_val > 0:
                monthly_map[ym] = {
                    "정산월": ym,
                    "정규직": 0,
                    "파트타임": 0,
                    "총인건비": tot_val,
                    "파트근무분": 0,
                }

    for raw_t, sname in month_tabs:
        parsed = _parse_grid_values(values_map.get(raw_t, []))
        if parsed["total"] > 0:
            monthly_map[sname] = {
                "정산월": sname,
                "정규직": parsed["regular"],
                "파트타임": parsed["part"],
                "총인건비": parsed["total"],
                "파트근무분": parsed["part_mins"],
            }
            for item in parsed["staff"]:
                staff_rows.append({"정산월": sname, **item})

    df_m = pd.DataFrame(list(monthly_map.values()))
    if not df_m.empty:
        df_m = df_m.sort_values("정산월").reset_index(drop=True)

        df_sales = load_gsheet_sales(sales_id)
        if not df_sales.empty:
            df_m = pd.merge(df_m, df_sales, on="정산월", how="left")
            df_m["총매출"] = df_m["총매출"].fillna(0).astype(int)
        else:
            df_m["총매출"] = 0

        df_m["인건비율(%)"] = df_m.apply(
            lambda r: round((r["총인건비"] / r["총매출"] * 100), 1) if r["총매출"] > 0 else 0.0, axis=1
        )
        df_m["고정급비율(%)"] = df_m.apply(
            lambda r: round((r["정규직"] / r["총매출"] * 100), 1) if (r["총매출"] > 0 and r["정규직"] > 0) else 0.0, axis=1
        )
        df_m["변동급비율(%)"] = df_m.apply(
            lambda r: round((r["파트타임"] / r["총매출"] * 100), 1) if (r["총매출"] > 0 and r["파트타임"] > 0) else 0.0, axis=1
        )
        df_m["시간당매출(SPLH)"] = df_m.apply(
            lambda r: int(round(r["총매출"] / (r["파트근무분"] / 60.0))) if (r["총매출"] > 0 and r["파트근무분"] > 0) else 0,
            axis=1,
        )

    df_s = pd.DataFrame(staff_rows)
    if not df_s.empty:
        df_s = df_s.drop_duplicates(subset=["정산월", "구분", "이름"], keep="last").sort_values(["정산월", "구분", "이름"]).reset_index(drop=True)

    return df_m, df_s


# =========================================================================
# 4. 은행 대량이체 엑셀 / 세무사 양식 텍스트 / 개별 급여명세서 / 이메일 발송
# =========================================================================
def build_bulk_transfer_excel(prefix_name: str, df_ins: pd.DataFrame, df_part: pd.DataFrame, end_date: datetime.date):
    rows = []
    skipped_missing_acct = []
    memo = f"{prefix_name}{end_date.month}월급여"

    for df_tmp, pay_col in [(df_ins, "입금급여"), (df_part, "최종급여")]:
        if df_tmp.empty:
            continue
        for _, r in df_tmp.iterrows():
            name = str(r.get("이름", "")).strip()
            amount = clean_int(r.get(pay_col, 0))
            if not name or amount <= 0:
                continue
            bank_nm = str(r.get("은행명", "")).strip()
            acct = re.sub(r"[^0-9]", "", str(r.get("계좌번호", "")))
            if not bank_nm or len(acct) < 7:
                skipped_missing_acct.append(name)
                continue
            rows.append({
                "입금은행": bank_nm,
                "입금계좌번호": acct,
                "이체금액": amount,
                "받는분통장표기": memo,
                "보내는분통장표기": name,
            })

    df_transfer = pd.DataFrame(rows)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df_transfer.to_excel(writer, sheet_name="대량이체", index=False)
    return buf.getvalue(), skipped_missing_acct


def _save_staff_quick_fix_from_payroll(
    *,
    db_id: str,
    gubun: str,
    sheet_row: int,
    orig_name: str,
    new_name: str,
    actual_name: str,
    rrn: str,
    bank: str,
    account: str,
    pay_val: int,
    tax_val: int,
    phone: str,
    join_date_default: str,
) -> str:
    """급여정산 화면을 벗어나지 않고 직원 명부(파트타임·정규직)의 누락 정보를 즉시 보완·저장합니다."""
    ss = get_cached_spreadsheet(db_id)
    ws = ss.worksheet(gubun)
    all_rows = ws.get_all_values()
    default_cols = (
        ["입사일자", "퇴사일자", "이름", "실근무자", "주민번호", "은행명", "계좌번호", "계약급여", "제세금", "계산급여", "상태", "메모", "이메일", "텔레그램ID", "보건증만료일", "연락처"]
        if gubun == "정규직"
        else ["입사일자", "퇴사일자", "이름", "실근무자", "주민번호", "은행명", "계좌번호", "시급", "상태", "메모", "이메일", "텔레그램ID", "보건증만료일", "연락처"]
    )
    headers = [str(c).strip() for c in all_rows[0]] if all_rows else list(default_cols)
    if not all_rows:
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
    else:
        missing_h = [c for c in default_cols if c not in headers]
        if missing_h:
            headers = headers + missing_h
            if ws.col_count < len(headers):
                ws.add_cols(len(headers) - ws.col_count)
            ws.update(range_name="A1", values=[headers], value_input_option="RAW")

    fmt_rrn = format_kr_rrn(rrn)
    _, fmt_ph = normalize_staff_phone(phone) if str(phone or "").strip() else ("", "")
    clean_acct = clean_account_digits(account)

    nm_idx = headers.index("이름")
    target_r = int(sheet_row or 0)
    cur_vals = all_rows[target_r - 1] if (2 <= target_r <= len(all_rows)) else []
    if not (cur_vals and len(cur_vals) > nm_idx and cur_vals[nm_idx].strip() == orig_name.strip()):
        target_r = 0
        for idx, r in enumerate(all_rows[1:], start=2):
            if len(r) > nm_idx and r[nm_idx].strip() == orig_name.strip():
                target_r = idx
                cur_vals = r
                break

    upd_map = {
        "이름": new_name.strip(),
        "실근무자": actual_name.strip(),
        "주민번호": fmt_rrn,
        "은행명": bank.strip(),
        "계좌번호": clean_acct,
        "연락처": fmt_ph,
    }
    if gubun == "정규직":
        upd_map["계약급여"] = str(int(pay_val)) if int(pay_val) > 0 else ""
        upd_map["제세금"] = str(int(tax_val))
        upd_map["계산급여"] = str(max(0, int(pay_val) - int(tax_val))) if int(pay_val) > 0 else ""
    else:
        upd_map["시급"] = str(int(pay_val)) if int(pay_val) > 0 else ""

    if target_r >= 2:
        out_row = [
            str(upd_map[h]) if h in upd_map else (cur_vals[i] if i < len(cur_vals) else "")
            for i, h in enumerate(headers)
        ]
        ws.update(range_name=f"A{target_r}", values=[out_row], value_input_option="RAW")
        action_lbl = "수정 반영"
    else:
        upd_map.setdefault("입사일자", join_date_default)
        upd_map.setdefault("상태", "재직")
        out_row = [str(upd_map.get(h, "")) for h in headers]
        ws.append_row(out_row, value_input_option="RAW")
        action_lbl = "신규 명부 등록"

    bump_db_cache_version(db_id)
    fetch_and_calculate_salary.clear()
    load_staff_phone_map.clear()
    return action_lbl


def _batch_retire_idle_part_staff(db_id: str, targets: list[dict], retire_date_str: str) -> int:
    """장기 미출근 파트타임 재직자를 원클릭으로 퇴사 상태 전환합니다."""
    if not targets:
        return 0
    ss = get_cached_spreadsheet(db_id)
    ws = ss.worksheet("파트타임")
    all_rows = ws.get_all_values()
    if len(all_rows) < 2:
        return 0
    headers = [str(c).strip() for c in all_rows[0]]
    if "이름" not in headers or "상태" not in headers:
        return 0
    nm_i = headers.index("이름")
    st_i = headers.index("상태")
    ret_i = headers.index("퇴사일자") if "퇴사일자" in headers else -1
    st_let = col_index_to_letter(st_i + 1)
    ret_let = col_index_to_letter(ret_i + 1) if ret_i >= 0 else ""

    updates = []
    done_cnt = 0
    for t in targets:
        sr = int(t.get("sheet_row", 0) or 0)
        exp_nm = str(t.get("name", "")).strip()
        if 2 <= sr <= len(all_rows) and len(all_rows[sr - 1]) > nm_i and all_rows[sr - 1][nm_i].strip() == exp_nm:
            row_idx = sr
        else:
            row_idx = next(
                (i for i, r in enumerate(all_rows[1:], start=2) if len(r) > nm_i and r[nm_i].strip() == exp_nm),
                0,
            )
        if row_idx >= 2:
            updates.append({"range": f"{st_let}{row_idx}", "values": [["퇴사"]]})
            if ret_let:
                updates.append({"range": f"{ret_let}{row_idx}", "values": [[retire_date_str]]})
            done_cnt += 1

    if updates:
        ws.batch_update(updates, value_input_option="RAW")
        bump_db_cache_version(db_id)
        fetch_and_calculate_salary.clear()
    return done_cnt


def build_tax_accountant_text(df_ins: pd.DataFrame, df_part: pd.DataFrame):
    output_lines = []

    if not df_ins.empty:
        for _, row in df_ins.iterrows():
            name = str(row.get("이름", "")).strip()
            if not name:
                continue
            c_pay = clean_int(row.get("계약급여", 0))
            in_pay = clean_int(row.get("입금급여", 0))
            var_pay = clean_int(row.get("변동급여", 0))
            var_rsn = str(row.get("변동급여사유", "")).strip()
            var_line = f"*변동급여: {var_pay:+,}원 ({var_rsn})\n" if var_pay != 0 else ""

            line = (
                f"이름: {name}\n"
                f"주민번호: {format_ssn(row.get('주민번호', ''))}\n"
                f"은행명: {row.get('은행명', '')}\n"
                f"계좌번호: {row.get('계좌번호', '')}\n"
                f"근무일자: \n"
                f"시급: \n"
                f"총시간 :\n"
                f"*총급여: {c_pay:,}원\n"
                f"{var_line}"
                f"*최종급여: {in_pay:,}원\n"
            )
            output_lines.append(line)

    if not df_part.empty:
        for _, row in df_part.iterrows():
            name = str(row.get("이름", "")).strip()
            if not name:
                continue
            rate_str = str(row.get("공제율", "0%")).strip()
            if not rate_str.endswith("%"):
                rate_str += "%"
            extra_pay = clean_int(row.get("기타급여", 0))
            extra_rsn = str(row.get("기타급여사유", "")).strip()
            extra_line = (
                f"*기타급여: {extra_pay:+,}원" + (f" ({extra_rsn})\n" if extra_rsn else "\n")
                if extra_pay != 0
                else ""
            )
            line = (
                f"이름: {name}\n"
                f"주민번호: {format_ssn(row.get('주민번호', ''))}\n"
                f"은행명: {row.get('은행명', '')}\n"
                f"계좌번호: {row.get('계좌번호', '')}\n"
                f"근무일자: {row.get('근무일자', '')}\n"
                f"시급: {clean_int(row.get('시급', 0)):,}원\n"
                f"총시간 : {row.get('총시간', '')}\n"
                f"*총급여: {clean_int(row.get('총급여', 0)):,}원\n"
                f"{extra_line}"
                f"*최종급여({rate_str} 차감지급액): {clean_int(row.get('최종급여', 0)):,}원\n"
            )
            output_lines.append(line)

    return "\n".join(output_lines)


def build_individual_payslip_text(store_name: str, row: pd.Series, is_part_time: bool, start_dt: datetime.date, end_dt: datetime.date):
    name = str(row.get("이름", "")).strip()
    period_str = f"{start_dt.strftime('%Y.%m.%d')} ~ {end_dt.strftime('%Y.%m.%d')}"
    bank_info = f"{row.get('은행명', '')} {row.get('계좌번호', '')}".strip()

    if is_part_time:
        gross = clean_int(row.get("총급여", 0))
        extra = clean_int(row.get("기타급여", 0))
        extra_rsn = str(row.get("기타급여사유", "")).strip()
        net = clean_int(row.get("최종급여", 0))
        deduct = max(0, (gross + extra) - net)
        rate_str = str(row.get("공제율", "")).strip()
        extra_str = (
            f"• 기타급여: {extra:+,}원" + (f" ({extra_rsn})\n" if extra_rsn else "\n")
            if extra != 0
            else ""
        )
        return (
            f"🥩 [{store_name}] {end_dt.year}년 {end_dt.month}월분 급여명세서\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"• 성명: {name} 님\n"
            f"• 정산기간: {period_str}\n"
            f"• 입금계좌: {bank_info}\n"
            f"• 시급: {clean_int(row.get('시급', 0)):,}원\n"
            f"• 총 근무시간: {row.get('총시간', '')}\n"
            f"• 세전 총급여: {gross:,}원\n"
            f"{extra_str}"
            f"• 세금 공제({rate_str}): -{deduct:,}원\n"
            f"• 실수령액: {net:,}원\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"• 근무일자: {row.get('근무일자', '')}\n\n"
            f"이번 달도 {store_name}과 함께해 주셔서 진심으로 감사합니다."
        )
    else:
        contract = clean_int(row.get("계약급여", 0))
        tax = clean_int(row.get("제세금", 0))
        calc_pay = clean_int(row.get("계산급여", 0))
        var_pay = clean_int(row.get("변동급여", 0))
        var_rsn = str(row.get("변동급여사유", "")).strip()
        in_pay = clean_int(row.get("입금급여", 0))

        var_str = f"• 변동급여: {var_pay:+,}원" + (f" ({var_rsn})\n" if var_rsn else "\n") if var_pay != 0 else ""

        return (
            f"🥩 [{store_name}] {end_dt.year}년 {end_dt.month}월분 급여명세서\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"• 성명: {name} 님\n"
            f"• 정산기간: {period_str}\n"
            f"• 입금계좌: {bank_info}\n"
            f"• 계약급여: {contract:,}원\n"
            f"• 제세금(4대보험/세금): -{tax:,}원\n"
            f"• 계산급여(기본실수령): {calc_pay:,}원\n"
            f"{var_str}"
            f"• 실수령 입금급여: {in_pay:,}원\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"이번 달도 {store_name}과 함께해 주셔서 진심으로 감사합니다."
        )


def _extract_payslip_notify_fields(store_name: str, row: pd.Series, is_part_time: bool, start_dt: datetime.date, end_dt: datetime.date) -> dict:
    pay_ym_label = f"{end_dt.year}년 {end_dt.month}월분"
    period_str = f"{start_dt.strftime('%Y.%m.%d')} ~ {end_dt.strftime('%Y.%m.%d')}"
    bank_info = f"{row.get('은행명', '')} {row.get('계좌번호', '')}".strip()
    full_text = build_individual_payslip_text(store_name, row, is_part_time, start_dt, end_dt)

    if is_part_time:
        wage_v = clean_int(row.get("시급", 0))
        gross_base = clean_int(row.get("총급여", 0))
        extra_v = clean_int(row.get("기타급여", 0))
        gross_tot = max(0, gross_base + extra_v)
        net_v = clean_int(row.get("최종급여", 0))
        deduct_v = max(0, gross_tot - net_v)
        extra_tag = f" (기타 {extra_v:+,}원)" if extra_v != 0 else ""
        work_summary = f"시급 {wage_v:,}원 · 총 {row.get('총시간', '00:00')}{extra_tag}"
    else:
        contract_v = clean_int(row.get("계약급여", 0))
        tax_v = clean_int(row.get("제세금", 0))
        var_v = clean_int(row.get("변동급여", 0))
        gross_tot = max(0, contract_v + var_v)
        net_v = clean_int(row.get("입금급여", 0))
        deduct_v = max(0, tax_v)
        var_tag = f" (변동 {var_v:+,}원)" if var_v != 0 else ""
        work_summary = f"계약급여 {contract_v:,}원{var_tag}"

    return {
        "pay_ym_label": pay_ym_label,
        "period_str": period_str,
        "work_summary": work_summary,
        "gross_pay": gross_tot,
        "deduct_pay": deduct_v,
        "net_pay": net_v,
        "bank_info": bank_info,
        "full_slip_text": full_text,
    }


def send_email_simple(to_email: str, subject: str, body_text: str, app_cfg: dict, attachment_bytes=None, attachment_name=None):
    if not to_email or "@" not in to_email:
        raise ValueError("유효한 수신자 이메일 주소가 없습니다.")

    webapp_url = app_cfg.get("drive_webapp_url", "").strip()
    if webapp_url:
        payload = {
            "action": "send_email",
            "secretKey": str(app_cfg.get("payment_webhook_secret", "") or "").strip(),
            "toEmail": to_email.strip(),
            "subject": subject,
            "body": body_text,
        }
        if attachment_bytes and attachment_name:
            payload["filename"] = attachment_name
            payload["mimeType"] = "text/plain" if attachment_name.endswith(".txt") else "application/octet-stream"
            payload["base64Data"] = base64.b64encode(attachment_bytes).decode("utf-8")

        res = requests.post(
            webapp_url,
            data=json.dumps(payload),
            headers={"Content-Type": "text/plain; charset=utf-8"},
            allow_redirects=True,
            timeout=30,
        )
        res_json = res.json()
        if not res_json.get("ok"):
            raise RuntimeError(f"Apps Script 메일 발송 실패: {res_json.get('error')}")
        return

    sender_email = app_cfg.get("sender_email", "bdgrill0524@gmail.com")
    if not SENDER_APP_PASSWORD:
        raise ValueError("DRIVE_UPLOAD_WEBAPP_URL 또는 SENDER_APP_PASSWORD가 설정되지 않았습니다.")

    msg = MIMEMultipart()
    msg["From"] = sender_email
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body_text, "plain", "utf-8"))

    if attachment_bytes and attachment_name:
        part = MIMEBase("application", "octet-stream")
        part.set_payload(attachment_bytes)
        encoders.encode_base64(part)
        part.add_header("Content-Disposition", f'attachment; filename="{attachment_name}"')
        msg.attach(part)

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(sender_email, SENDER_APP_PASSWORD)
        server.send_message(msg)


def send_telegram_to_chat(bot_token: str, chat_id: str, message: str):
    ok, _ = send_telegram_target(bot_token, chat_id, message, timeout=5)
    return ok


PAYROLL_SEND_LOG_TAB = "급여발송이력"
PAYROLL_SEND_LOG_HEADERS = [
    "발송일시",
    "정산월",
    "정산기간",
    "이메일제목",
    "수신이메일",
    "총이체합계",
    "대상인원",
    "직원명세서발송",
    "발송상태",
    "발송본문",
]


@st.cache_data(ttl=60, show_spinner=False)
def load_payroll_send_logs(db_id: str) -> pd.DataFrame:
    if not db_id:
        return pd.DataFrame(columns=PAYROLL_SEND_LOG_HEADERS)
    try:
        ss = get_cached_spreadsheet(db_id)
        title_map = {ws.title.strip(): ws.title for ws in ss.worksheets()}
        if PAYROLL_SEND_LOG_TAB not in title_map:
            return pd.DataFrame(columns=PAYROLL_SEND_LOG_HEADERS)
        actual_tab = title_map[PAYROLL_SEND_LOG_TAB]
        rows = ss.values_get(f"'{actual_tab}'!A:J").get("values", [])
        if len(rows) < 2:
            return pd.DataFrame(columns=PAYROLL_SEND_LOG_HEADERS)
        hdrs = [str(c).strip() for c in rows[0]]
        records = []
        for idx, r in enumerate(rows[1:], start=2):
            rec = {hdrs[i]: (str(r[i]).strip() if i < len(r) else "") for i in range(len(hdrs)) if hdrs[i]}
            if any(rec.values()):
                for h in PAYROLL_SEND_LOG_HEADERS:
                    rec.setdefault(h, "")
                rec["_row_order"] = idx
                records.append(rec)
        if not records:
            return pd.DataFrame(columns=PAYROLL_SEND_LOG_HEADERS)
        df_log = pd.DataFrame(records)
        df_log = df_log.sort_values(["발송일시", "_row_order"], ascending=[False, False]).reset_index(drop=True)
        return df_log
    except Exception:
        return pd.DataFrame(columns=PAYROLL_SEND_LOG_HEADERS)


def append_payroll_send_log(db_id: str, log_entry: dict):
    if not db_id:
        return
    ss = get_cached_spreadsheet(db_id)
    title_map = {ws.title.strip(): ws for ws in ss.worksheets()}
    if PAYROLL_SEND_LOG_TAB in title_map:
        ws = title_map[PAYROLL_SEND_LOG_TAB]
        first_row = ws.row_values(1)
        if not first_row:
            ws.update(range_name="A1", values=[PAYROLL_SEND_LOG_HEADERS], value_input_option="RAW")
    else:
        ws = ss.add_worksheet(title=PAYROLL_SEND_LOG_TAB, rows=300, cols=len(PAYROLL_SEND_LOG_HEADERS))
        ws.update(range_name="A1", values=[PAYROLL_SEND_LOG_HEADERS], value_input_option="RAW")

    row_vals = []
    for h in PAYROLL_SEND_LOG_HEADERS:
        val = str(log_entry.get(h, "") or "")
        if h == "발송본문" and len(val) > 45000:
            val = val[:45000] + "\n...(길이 초과 생략)"
        row_vals.append(val)
    ws.append_row(row_vals, value_input_option="RAW")


# =========================================================================
# 5. Streamlit 메인 대시보드 UI
# =========================================================================
head_c1, head_c2 = st.columns([3.2, 1], vertical_alignment="center")
with head_c1:
    st.markdown(
        """
        <div class="app-header">
            <div class="app-title">▪&nbsp;&nbsp;급여정산 · 경영분석</div>
            <div class="app-subtitle">통합근태DB 단일 연동 · 매출 대비 인건비율 · 전년 동월 비교 · 급여명세서 일괄 발송</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with head_c2:
    selected_store = st.selectbox("정산 매장", list(STORES.keys()), key="payroll_store_sel")

def _safe_num_cfg(val, default_v: float, min_v: float = 0.0, max_v: float = 1e12) -> float:
    s = re.sub(r"[^0-9.\-]", "", str(val or "").strip())
    if not s or s in ("-", "."):
        return float(default_v)
    try:
        return min(max_v, max(min_v, float(s)))
    except Exception:
        return float(default_v)


store_cfg = STORES[selected_store]
app_cfg = load_store_settings(store_cfg["db_id"], selected_store)
payroll_start_day = int(_safe_num_cfg(app_cfg.get("payroll_start_day", "5"), 5, 1, 28))

# 환경설정 공제율 및 목표 인건비율 경고선 로드
base_tax_rate = _safe_num_cfg(app_cfg.get("part_base_tax_rate", "0.9"), 0.9, 0.0, 99.0) / 100.0
high_tax_rate = _safe_num_cfg(app_cfg.get("part_high_tax_rate", "3.3"), 3.3, 0.0, 99.0) / 100.0
high_tax_threshold = int(_safe_num_cfg(app_cfg.get("part_high_tax_threshold", "1000000"), 1000000, 0))
target_labor_pct = _safe_num_cfg(app_cfg.get("target_labor_ratio", "28.0"), 28.0, 1.0, 100.0)

tab_calc, tab_trend = st.tabs(
    [
        f"{selected_store} 월별 급여정산",
        f"{selected_store} 매출 · 인건비 경영분석",
    ],
    on_change="rerun",
)

calc_summary_ctx = {"ready": False}

with tab_calc:
    today_kst = kst_today()
    ongoing_s, ongoing_e = get_ongoing_period(today_kst, start_day=payroll_start_day)

    with st.container(border=True):
        ctrl_1, ctrl_2 = st.columns([2.2, 1.0], vertical_alignment="bottom")
        with ctrl_1:
            base_date = st.date_input(f"정산 기준일 (매월 {payroll_start_day}일 기준)", value=today_kst)
        with ctrl_2:
            if st.button("시트 새로고침", width="stretch"):
                bump_db_cache_version(store_cfg["db_id"], clear_settings=True)
                fetch_and_calculate_salary.clear()
                load_payroll_send_logs.clear()
                load_gsheet_history.clear()
                load_gsheet_sales.clear()
                load_staff_phone_map.clear()
                for k in list(st.session_state.keys()):
                    if k.startswith((
                        "applied_ins_", "applied_part_", "payroll_ver_",
                        "payroll_ins_ver_", "payroll_part_ver_",
                        "pending_sync_", "live_part_", "live_ins_",
                        "prev_part_add_mode_", "prorated_overrides",
                    )):
                        st.session_state.pop(k, None)
                st.rerun()

        start_dt, end_dt = get_settlement_period(base_date, start_day=payroll_start_day)
        summary_slot = st.empty()

    try:
        df_ins_raw, df_part_raw, warnings, df_reg_changes, realtime_info = fetch_and_calculate_salary(
            store_cfg["db_id"],
            start_dt,
            end_dt,
            base_tax_rate,
            high_tax_rate,
            high_tax_threshold,
            ongoing_s,
            ongoing_e,
            cache_ver=get_db_cache_version(store_cfg["db_id"]),
        )

        # 상단 컨트롤 카드 안에 반응형으로 집계 기간 + 파트타임 실시간 합계(미승인 포함) 표시
        rt_cards = [
            (
                '<div style="flex:1 1 240px; background:#F8FAFC; border:1px solid #CBD5E1; border-radius:10px; padding:0.7rem 0.95rem;">'
                '<div style="font-size:0.78rem; font-weight:700; color:#475569;">선택 정산 집계 기간</div>'
                f'<div style="font-size:1.05rem; font-weight:800; color:#0F172A; margin-top:2px;">{start_dt.strftime("%Y-%m-%d")} ~ {end_dt.strftime("%Y-%m-%d")}</div>'
                '<div style="font-size:0.78rem; color:#64748B; margin-top:2px;">확정 정산은 매니저 확인 완료 건만 반영</div>'
                '</div>'
            ),
            (
                '<div style="flex:1 1 260px; background:#EFF6FF; border:1px solid #BFDBFE; border-left:4px solid #2563EB; border-radius:10px; padding:0.7rem 0.95rem;">'
                '<div style="font-size:0.78rem; font-weight:700; color:#1E40AF;">파트타임 실시간 전체 합계 (미승인 포함)</div>'
                f'<div style="font-size:1.12rem; font-weight:800; color:#1E3A8A; margin-top:2px;">{realtime_info["period_all_net"]:,}원 '
                f'<span style="font-size:0.8rem; font-weight:600; color:#3B82F6;">(세전 {realtime_info["period_all_gross"]:,}원)</span></div>'
                f'<div style="font-size:0.78rem; color:#475569; margin-top:2px;">승인분 {realtime_info["period_approved_net"]:,}원 · 미승인 {realtime_info["period_pending_cnt"]}건 포함</div>'
                '</div>'
            ),
        ]
        if start_dt != ongoing_s:
            rt_cards.append(
                (
                    '<div style="flex:1 1 260px; background:#ECFDF5; border:1px solid #A7F3D0; border-left:4px solid #059669; border-radius:10px; padding:0.7rem 0.95rem;">'
                    f'<div style="font-size:0.78rem; font-weight:700; color:#065F46;">현재 진행월 ({ongoing_s.strftime("%m/%d")}~{ongoing_e.strftime("%m/%d")}) 파트타임 실시간 누적</div>'
                    f'<div style="font-size:1.12rem; font-weight:800; color:#064E3B; margin-top:2px;">{realtime_info["ongoing_all_net"]:,}원 '
                    f'<span style="font-size:0.8rem; font-weight:600; color:#059669;">(세전 {realtime_info["ongoing_all_gross"]:,}원)</span></div>'
                    f'<div style="font-size:0.78rem; color:#475569; margin-top:2px;">승인분 {realtime_info["ongoing_approved_net"]:,}원 · 미승인 {realtime_info["ongoing_pending_cnt"]}건 포함</div>'
                    '</div>'
                )
            )
        summary_slot.markdown(
            f'<div style="display:flex; flex-wrap:wrap; gap:10px; margin-top:4px;">{"".join(rt_cards)}</div>',
            unsafe_allow_html=True,
        )

        if warnings:
            st.error(f"🚨 확인이 필요한 근태/명부 알림이 **{len(warnings)}건** 있습니다. 정산 확정 전 확인해 주세요.")
            with st.expander(f"상세 내역 보기 ({len(warnings)}건)", expanded=True):
                for w in warnings:
                    st.markdown(f"- {w}")

        period_key = f"{selected_store}_{start_dt.strftime('%Y%m%d')}_{end_dt.strftime('%Y%m%d')}"
        ins_state_key = f"applied_ins_{period_key}"
        part_state_key = f"applied_part_{period_key}"
        ins_ver_key = f"payroll_ins_ver_{period_key}"
        part_ver_key = f"payroll_part_ver_{period_key}"
        ins_live_key = f"live_ins_{period_key}"
        part_live_key = f"live_part_{period_key}"
        ins_sync_key = f"pending_sync_ins_{period_key}"
        part_sync_key = f"pending_sync_part_{period_key}"
        raw_sig_key = f"payroll_raw_sig_{period_key}"

        raw_sig_payload = (
            df_ins_raw.to_json(orient="records", force_ascii=False)
            + "||"
            + df_part_raw.to_json(orient="records", force_ascii=False)
        )
        cur_raw_sig = hashlib.md5(raw_sig_payload.encode("utf-8")).hexdigest()[:12]

        if ins_ver_key not in st.session_state:
            st.session_state[ins_ver_key] = 0
        if part_ver_key not in st.session_state:
            st.session_state[part_ver_key] = 0

        if ins_state_key not in st.session_state or part_state_key not in st.session_state:
            st.session_state[ins_state_key] = df_ins_raw.copy()
            st.session_state[part_state_key] = df_part_raw.copy()
            st.session_state[raw_sig_key] = cur_raw_sig
        elif st.session_state.get(raw_sig_key) != cur_raw_sig:
            # 다른 화면에서 출퇴근 승인·시급/계좌 변경 시 수동 조정(기타급여 등)은 유지한 채 최신 원천 데이터로 자동 갱신
            prev_part_df = st.session_state.get(part_state_key, pd.DataFrame())
            next_part_df = df_part_raw.copy()
            if not prev_part_df.empty and not next_part_df.empty and "이름" in prev_part_df.columns:
                prev_p_map = {str(r.get("이름", "")).strip(): r for _, r in prev_part_df.iterrows()}
                for idx, nr in next_part_df.iterrows():
                    nm_k = str(nr.get("이름", "")).strip()
                    if nm_k in prev_p_map:
                        pr = prev_p_map[nm_k]
                        ex_pay = clean_int(pr.get("기타급여", 0))
                        ex_rsn = str(pr.get("기타급여사유", "")).strip()
                        if ex_pay != 0 or ex_rsn:
                            next_part_df.at[idx, "기타급여"] = ex_pay
                            next_part_df.at[idx, "기타급여사유"] = ex_rsn
                            g_tot = max(0, clean_int(nr.get("총급여", 0)) + ex_pay)
                            r_fl = high_tax_rate if g_tot >= high_tax_threshold else base_tax_rate
                            next_part_df.at[idx, "공제율"] = f"{r_fl * 100:g}%"
                            next_part_df.at[idx, "최종급여"] = int(round(g_tot * (1.0 - r_fl)))
            st.session_state[ins_state_key] = df_ins_raw.copy()
            st.session_state[part_state_key] = next_part_df
            st.session_state[raw_sig_key] = cur_raw_sig
            st.session_state[ins_ver_key] += 1
            st.session_state[part_ver_key] += 1

        cur_ins_ver = st.session_state[ins_ver_key]
        cur_part_ver = st.session_state[part_ver_key]
        cur_ver = f"{cur_ins_ver}_{cur_part_ver}"

        if st.session_state.get("payroll_edit_msg"):
            st.success(st.session_state.pop("payroll_edit_msg"))

        _payroll_dlg_opened = False
        reg_prorate_candidates = realtime_info.get("reg_prorate_candidates", [])
        part_period_changes = realtime_info.get("part_period_changes", [])
        inactive_45d_part = realtime_info.get("inactive_45d_part", [])

        @st.dialog("장기 미출근 재직 파트타임 퇴사 정리")
        def _open_idle_retire_dialog(idle_items: list[dict]):
            st.caption("최근 45일 이상 출근 기록이 없고 이번/진행월 근무도 0시간인 재직자입니다. 과거 급여 기록은 그대로 보존되며 명부 상태만 '퇴사'로 정리됩니다.")
            ret_dt_in = st.date_input("일괄 적용할 퇴사일자", value=end_dt, key=f"dlg_idle_dt_{period_key}")
            sel_map: dict[int, bool] = {}
            for i_idx, it in enumerate(idle_items):
                act_s = f" (실근무: {it['actual']})" if (it.get("actual") and it["actual"] != it["name"]) else ""
                last_s = f"마지막 출근 {it['last_att']} ({it['days_idle']}일 경과)" if it.get("days_idle") else "출근기록 없음"
                sel_map[i_idx] = st.checkbox(
                    f"{it['name']}{act_s} — 입사 {it.get('join_date') or '-'} · {last_s}",
                    value=True,
                    key=f"dlg_idle_chk_{period_key}_{i_idx}",
                )
            b1, b2 = st.columns(2)
            with b1:
                if st.button("선택 인원 퇴사 처리", type="primary", width="stretch", key=f"dlg_idle_ok_{period_key}"):
                    chosen = [it for i_idx, it in enumerate(idle_items) if sel_map.get(i_idx)]
                    cnt = _batch_retire_idle_part_staff(store_cfg["db_id"], chosen, ret_dt_in.strftime("%Y-%m-%d"))
                    st.session_state["payroll_edit_msg"] = f"🧹 장기 미출근 파트타임 {cnt}명을 퇴사 상태로 정리했습니다."
                    st.rerun()
            with b2:
                if st.button("닫기", width="stretch", key=f"dlg_idle_cl_{period_key}"):
                    st.rerun()

        # ---- [2순위 연동] 정산기간 내 중도 입·퇴사(일할 계산 대상) & 장기 미출근자 자동 감지 바 ----
        if reg_prorate_candidates or part_period_changes or inactive_45d_part:
            with st.container(border=True):
                if reg_prorate_candidates:
                    st.markdown("📌 **이번 정산기간 중도 입·퇴사 정규직 (일할 계산 원클릭 적용)**")
                    for cand in reg_prorate_candidates:
                        pc_l, pc_r = st.columns([2.4, 1.3], vertical_alignment="center")
                        with pc_l:
                            st.markdown(
                                f"- **{cand['name']}** ({cand['reason']}) — 기간 내 **{cand['work_days']}일 / {cand['total_days']}일** "
                                f"➔ 일할 계산액 **{cand['prorated_pay']:,}원** (변동 `{cand['diff_var']:+,}원`)"
                            )
                        with pc_r:
                            if st.button(
                                f"⚡ {cand['name']} 일할({cand['prorated_pay']:,}원) 즉시 반영",
                                type="primary",
                                width="stretch",
                                key=f"btn_auto_prorate_{period_key}_{cand['name']}",
                            ):
                                upd_ins_auto = st.session_state.get(ins_live_key, st.session_state[ins_state_key]).copy()
                                upd_ins_auto["변동급여사유"] = upd_ins_auto["변동급여사유"].fillna("").astype(str)
                                for idx_i, r_i in upd_ins_auto.iterrows():
                                    if str(r_i.get("이름", "")).strip() == cand["name"]:
                                        cal_p = max(0, clean_int(r_i.get("계약급여", 0)) - clean_int(r_i.get("제세금", 0)))
                                        upd_ins_auto.at[idx_i, "계산급여"] = cal_p
                                        upd_ins_auto.at[idx_i, "변동급여"] = int(cand["diff_var"])
                                        upd_ins_auto.at[idx_i, "변동급여사유"] = f"일할계산({cand['work_days']}/{cand['total_days']}일·{cand['reason']})"
                                        upd_ins_auto.at[idx_i, "입금급여"] = max(0, cal_p + int(cand["diff_var"]))
                                st.session_state[ins_state_key] = upd_ins_auto
                                st.session_state[ins_live_key] = upd_ins_auto.copy()
                                st.session_state[ins_ver_key] += 1
                                st.session_state["payroll_edit_msg"] = f"✅ [{cand['name']}] 님 일할 계산 금액({cand['prorated_pay']:,}원)을 정규직 표에 반영했습니다."
                                st.rerun()

                if part_period_changes or inactive_45d_part:
                    mv_c1, mv_c2 = st.columns([2.7, 1.1], vertical_alignment="center")
                    with mv_c1:
                        info_bits = []
                        if part_period_changes:
                            chg_txts = [f"{x['type']} **{x['name']}**({x['date'][5:]})" for x in part_period_changes]
                            info_bits.append("파트타임 기간 내 입·퇴사: " + ", ".join(chg_txts))
                        if inactive_45d_part:
                            idle_nms = ", ".join(x["name"] for x in inactive_45d_part[:5])
                            more_s = f" 외 {len(inactive_45d_part) - 5}명" if len(inactive_45d_part) > 5 else ""
                            info_bits.append(f"45일 이상 미출근 재직 파트타임 **{len(inactive_45d_part)}명** ({idle_nms}{more_s})")
                        st.caption("📋 " + " &nbsp;|&nbsp; ".join(info_bits))
                    with mv_c2:
                        if inactive_45d_part:
                            if st.button(
                                f"🧹 미출근 {len(inactive_45d_part)}명 퇴사 정리",
                                width="stretch",
                                key=f"btn_open_idle_ret_{period_key}",
                            ) and not _payroll_dlg_opened:
                                _payroll_dlg_opened = True
                                _open_idle_retire_dialog(inactive_45d_part)

        render_section_banner(
            "1. 정규직 직원 급여 내역",
            badge="월급제 · 고정급",
            subtitle="계산급여 = 계약급여 - 제세금 | 입금급여 = 계산급여 ± 변동급여 (셀 입력 후 Enter 또는 다른 칸 클릭 시 즉시 자동 계산)",
            accent="indigo",
        )

        if not df_reg_changes.empty:
            with st.container(border=True):
                st.markdown(
                    f"📌 **이번 정산 기간({start_dt.strftime('%m/%d')}~{end_dt.strftime('%m/%d')}) 정규직 특근·휴무 자동 반영 내역 ({len(df_reg_changes)}건)** "
                    f"<span style='font-size:0.8rem; color:#475569;'>— 1일 기준액: <code>계산급여 × 12 ÷ 365</code>(원 미만 절사) / 시간단위: <code>1일 ÷ 8시간 × 시간</code> 기준으로 아래 표 <b>변동급여</b>에 자동 세팅되었습니다.</span>",
                    unsafe_allow_html=True,
                )
                st.dataframe(
                    df_reg_changes,
                    width="stretch",
                    hide_index=True,
                    row_height=28,
                )

        df_ins_current = st.session_state[ins_state_key].copy()

        if not df_ins_raw.empty:
            total_period_days = (end_dt - start_dt).days + 1
            with st.expander("정규직 중도 입·퇴사자 일할 계산기 (클릭하여 열기)", expanded=False):
                st.caption("월 중간에 입사하거나 퇴사한 정규직 직원의 근무일수만큼 일할 계산하여 '변동급여' 차감액 및 '입금급여'에 즉시 반영합니다.")
                pc1, pc2, pc3 = st.columns([1.4, 1.0, 1.0])
                reg_names = df_ins_raw["이름"].tolist()
                sel_p_emp = pc1.selectbox("대상 정규직 직원", options=reg_names, key="prorate_emp_sel")
                p_emp_row = df_ins_raw[df_ins_raw["이름"] == sel_p_emp].iloc[0]
                base_calc_pay = clean_int(p_emp_row.get("계산급여", 0))

                p_base_days = pc2.number_input(
                    "기준 총일수 (일)",
                    min_value=28,
                    max_value=31,
                    value=int(total_period_days) if 28 <= total_period_days <= 31 else 30,
                    step=1,
                    key="prorate_base_days",
                )
                p_work_days = pc3.number_input(
                    "실근무 일수 (일)",
                    min_value=1,
                    max_value=31,
                    value=15,
                    step=1,
                    key="prorate_work_days",
                )

                target_in_pay = int(round((base_calc_pay / p_base_days) * p_work_days, -1))
                diff_var_pay = target_in_pay - base_calc_pay

                st.info(
                    f"💡 **[{sel_p_emp}]** 님 일할 계산 결과: 계산급여 `{base_calc_pay:,}원` × (`{p_work_days}일` / `{p_base_days}일`) "
                    f"= 입금급여 **{target_in_pay:,}원** (변동급여 `{diff_var_pay:+,}원` 자동 입력)"
                )
                if st.button(f"⚡ [{sel_p_emp}] 님 입금급여를 {target_in_pay:,}원으로 아래 표에 즉시 적용", type="primary", width="stretch"):
                    upd_ins = st.session_state.get(ins_live_key, df_ins_current).copy()
                    upd_ins["변동급여사유"] = upd_ins["변동급여사유"].fillna("").astype(str)
                    for idx, r in upd_ins.iterrows():
                        if str(r.get("이름", "")).strip() == sel_p_emp:
                            c_p = clean_int(r.get("계약급여", 0))
                            t_p = clean_int(r.get("제세금", 0))
                            cal_p = max(0, c_p - t_p)
                            upd_ins.at[idx, "계산급여"] = cal_p
                            upd_ins.at[idx, "변동급여"] = int(diff_var_pay)
                            upd_ins.at[idx, "변동급여사유"] = f"일할계산({p_work_days}/{p_base_days}일)"
                            upd_ins.at[idx, "입금급여"] = max(0, cal_p + int(diff_var_pay))
                    st.session_state[ins_state_key] = upd_ins
                    st.session_state[ins_live_key] = upd_ins.copy()
                    st.session_state[ins_ver_key] += 1
                    st.session_state["payroll_edit_msg"] = f"✅ [{sel_p_emp}] 님 일할 계산 금액({target_in_pay:,}원)이 정규직 급여 표에 반영되었습니다."
                    st.rerun()

        if df_ins_current.empty and df_ins_raw.empty:
            st.caption("ℹ️ '정규직' 탭에 재직 중인 직원이 없습니다.")
            df_ins_edited = pd.DataFrame(
                columns=[
                    "이름", "주민번호", "은행명", "계좌번호",
                    "계약급여", "제세금", "계산급여", "변동급여", "변동급여사유", "입금급여",
                    "비고", "텔레그램ID", "이메일"
                ]
            )
        else:
            INS_DISPLAY_COLS = [
                "이름", "주민번호", "은행명", "계좌번호",
                "계약급여", "제세금", "계산급여", "변동급여", "변동급여사유", "입금급여",
                "비고", "텔레그램ID", "이메일", "연락처",
            ]
            INS_STR_COLS = ["이름", "주민번호", "은행명", "계좌번호", "변동급여사유", "비고", "텔레그램ID", "이메일", "연락처"]
            INS_NUM_COLS = ["계약급여", "제세금", "계산급여", "변동급여", "입금급여"]

            def _normalize_ins_df(df_in: pd.DataFrame) -> pd.DataFrame:
                out = df_in.copy().reset_index(drop=True)
                for c in INS_DISPLAY_COLS:
                    if c not in out.columns:
                        out[c] = 0 if c in INS_NUM_COLS else ""
                for sc in INS_STR_COLS:
                    out[sc] = out[sc].fillna("").astype(str)
                for nc in INS_NUM_COLS:
                    out[nc] = out[nc].apply(clean_int).astype("int64")
                return out

            def _recompute_ins_df(df_in: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
                out = _normalize_ins_df(df_in)
                derived_changed = False
                if not out.empty:
                    c_l, t_l, v_l, calc_l, in_l = [], [], [], [], []
                    for _, row in out.iterrows():
                        cp = clean_int(row.get("계약급여", 0))
                        tp = clean_int(row.get("제세금", 0))
                        vp = clean_int(row.get("변동급여", 0))
                        cal_p = max(0, cp - tp)
                        in_p = max(0, cal_p + vp)
                        if cal_p != clean_int(row.get("계산급여", 0)) or in_p != clean_int(row.get("입금급여", 0)):
                            derived_changed = True
                        c_l.append(cp)
                        t_l.append(tp)
                        v_l.append(vp)
                        calc_l.append(cal_p)
                        in_l.append(in_p)
                    out["계약급여"] = c_l
                    out["제세금"] = t_l
                    out["변동급여"] = v_l
                    out["계산급여"] = calc_l
                    out["입금급여"] = in_l
                return out, derived_changed

            def _on_ins_editor_change(ed_key: str):
                delta = st.session_state.get(ed_key) or {}
                ed_rows = delta.get("edited_rows") or {}
                del_rows = delta.get("deleted_rows") or []
                add_rows = delta.get("added_rows") or []
                if not (ed_rows or del_rows or add_rows):
                    return
                base = _normalize_ins_df(st.session_state.get(ins_state_key, df_ins_raw))
                for r_idx_raw, changes in ed_rows.items():
                    r_pos = int(r_idx_raw)
                    if 0 <= r_pos < len(base):
                        for col_nm, val in (changes or {}).items():
                            if col_nm in base.columns:
                                base.at[r_pos, col_nm] = clean_int(val) if col_nm in INS_NUM_COLS else ("" if val is None else str(val))
                if del_rows:
                    del_set = {int(i) for i in del_rows if 0 <= int(i) < len(base)}
                    base = base.iloc[[i for i in range(len(base)) if i not in del_set]].reset_index(drop=True)
                for added in add_rows:
                    new_r = {c: (0 if c in INS_NUM_COLS else "") for c in base.columns}
                    for col_nm, val in (added or {}).items():
                        if col_nm in new_r:
                            new_r[col_nm] = clean_int(val) if col_nm in INS_NUM_COLS else ("" if val is None else str(val))
                    base = pd.concat([base, pd.DataFrame([new_r])], ignore_index=True)

                recalc_df, derived_changed = _recompute_ins_df(base)
                st.session_state[ins_live_key] = recalc_df.copy()
                if derived_changed or add_rows or del_rows:
                    st.session_state[ins_state_key] = recalc_df.copy()
                    st.session_state[ins_ver_key] = st.session_state.get(ins_ver_key, 0) + 1

            cur_ins_ver = st.session_state[ins_ver_key]
            df_ins_current = _normalize_ins_df(st.session_state[ins_state_key])

            ins_editor_key = f"editor_ins_{period_key}_{cur_ins_ver}"
            raw_ins_df = st.data_editor(
                df_ins_current,
                num_rows="dynamic",
                width="stretch",
                key=ins_editor_key,
                on_change=_on_ins_editor_change,
                args=(ins_editor_key,),
                column_config={
                    "계약급여": st.column_config.NumberColumn("계약급여", format="%,d", step=1),
                    "제세금": st.column_config.NumberColumn("제세금 (공제)", format="%,d", step=1),
                    "계산급여": st.column_config.NumberColumn("계산급여 (계약-제세금)", format="%,d", disabled=True),
                    "변동급여": st.column_config.NumberColumn("변동급여 (+/-)", format="%,d", step=1),
                    "변동급여사유": st.column_config.TextColumn("변동급여사유"),
                    "입금급여": st.column_config.NumberColumn("입금급여 (실이체액)", format="%,d", disabled=True),
                    "텔레그램ID": None,
                },
            )

            recalc_ins, _ = _recompute_ins_df(raw_ins_df)
            st.session_state[ins_live_key] = recalc_ins.copy()
            ins_delta = st.session_state.get(ins_editor_key, {})
            has_ins_delta = bool(
                ins_delta.get("edited_rows") or ins_delta.get("added_rows") or ins_delta.get("deleted_rows")
            )

            ib1, ib2 = st.columns([3.0, 1.0])
            apply_ins_btn = ib1.button(
                "💾 정규직 급여 수정내역 확정",
                type="primary",
                width="stretch",
                key=f"btn_apply_ins_{period_key}",
            )
            reset_ins_btn = ib2.button(
                "↺ 초기값 복원",
                width="stretch",
                key=f"btn_reset_ins_{period_key}",
            )

            if apply_ins_btn:
                st.session_state[ins_sync_key] = time.time()
                st.session_state[ins_state_key] = recalc_ins.copy()
                if has_ins_delta:
                    st.session_state[ins_ver_key] += 1
                    st.session_state.pop(ins_sync_key, None)
                    st.session_state["payroll_edit_msg"] = "✅ 정규직 급여 수정내역이 확정되었습니다."
                    st.rerun()
            elif has_ins_delta and (time.time() - float(st.session_state.get(ins_sync_key, 0.0))) < 3.0:
                st.session_state[ins_state_key] = recalc_ins.copy()
                st.session_state[ins_ver_key] += 1
                st.session_state.pop(ins_sync_key, None)
                st.session_state["payroll_edit_msg"] = "✅ 정규직 급여 수정내역이 확정되었습니다."
                st.rerun()

            if reset_ins_btn:
                st.session_state[ins_state_key] = df_ins_raw.copy()
                st.session_state[ins_live_key] = df_ins_raw.copy()
                st.session_state[ins_ver_key] += 1
                st.session_state.pop(ins_sync_key, None)
                st.session_state["payroll_edit_msg"] = "↺ 정규직 급여 내역을 시트 기본값(특근 자동세팅 포함)으로 복원했습니다."
                st.rerun()

            df_ins_edited = recalc_ins.copy()

        render_section_banner(
            "2. 파트타임 직원 급여 내역",
            badge="시급제 · 매니저 승인분",
            subtitle=f"세전 {high_tax_threshold:,}원 미만 {base_tax_rate*100:g}% / 이상 {high_tax_rate*100:g}% 공제 (기타급여·사유 입력 시 합계·명세서 자동 반영)",
            accent="blue",
        )
        p_leg_c1, p_leg_c2 = st.columns([3.2, 1.0], vertical_alignment="center")
        with p_leg_c1:
            st.markdown(
                '<div style="font-size:0.8rem; color:#475569; margin-bottom:4px;">'
                '💡 <b>기타급여 · 시급 · 기타급여사유</b> 셀 입력 후 <b>Enter</b>(또는 다른 칸 클릭)만 해도 표 안의 <b>최종급여·공제율</b>과 '
                '아래 실지급 합계·세무사 양식·이체파일까지 즉시 자동 계산됩니다.'
                '</div>',
                unsafe_allow_html=True,
            )
        with p_leg_c2:
            part_row_add_mode = st.checkbox(
                "행 추가/삭제 모드",
                value=False,
                key=f"part_row_add_{selected_store}",
                help="명부 외 임시 행을 직접 추가하거나 행을 삭제할 때 체크하세요.",
            )

        prev_add_mode_key = f"prev_part_add_mode_{period_key}"
        if st.session_state.get(prev_add_mode_key) is not None and st.session_state.get(prev_add_mode_key) != part_row_add_mode:
            if part_live_key in st.session_state:
                st.session_state[part_state_key] = st.session_state[part_live_key].copy()
        st.session_state[prev_add_mode_key] = part_row_add_mode

        PART_DISPLAY_COLS = [
            "이름", "주민번호", "은행명", "계좌번호", "시급", "총시간",
            "총급여", "기타급여", "공제율", "최종급여", "기타급여사유",
            "비고", "근무일자", "텔레그램ID", "이메일", "연락처",
        ]
        PART_STR_COLS = ["이름", "주민번호", "은행명", "계좌번호", "총시간", "공제율", "기타급여사유", "비고", "근무일자", "텔레그램ID", "이메일", "연락처"]
        PART_NUM_COLS = ["시급", "총급여", "기타급여", "최종급여"]

        if not st.session_state[part_state_key].empty and "기타급여" not in st.session_state[part_state_key].columns:
            st.session_state[part_state_key] = df_part_raw.copy()

        def _normalize_part_df(df_in: pd.DataFrame) -> pd.DataFrame:
            out = df_in.copy().reset_index(drop=True)
            for col_c in PART_DISPLAY_COLS:
                if col_c not in out.columns:
                    out[col_c] = 0 if col_c in PART_NUM_COLS else ""
            out = out[PART_DISPLAY_COLS].copy()
            for str_c in PART_STR_COLS:
                out[str_c] = out[str_c].fillna("").astype(str)
            for num_c in PART_NUM_COLS:
                out[num_c] = out[num_c].apply(clean_int).astype("int64")
            return out

        def _recompute_part_rows(work_df: pd.DataFrame, row_meta: list[dict] | None = None) -> tuple[pd.DataFrame, bool]:
            out = _normalize_part_df(work_df)
            derived_changed = False
            if not out.empty:
                p_wage_l, p_extra_l, p_gross_list, p_rate_list, p_net_list = [], [], [], [], []
                for idx, row in out.iterrows():
                    meta = row_meta[idx] if (row_meta is not None and idx < len(row_meta)) else None
                    orig_row = meta["orig_row"] if meta is not None else None
                    ed_cols = meta["edited_cols"] if meta is not None else set()

                    wage = clean_int(row.get("시급", 0))
                    mins = parse_hhmm_to_minutes(row.get("총시간", "00:00"))
                    extra_pay = clean_int(row.get("기타급여", 0))
                    calc_gross = int(round(wage * (mins / 60.0)))

                    if "총급여" in ed_cols:
                        gross_pay = clean_int(row.get("총급여", 0))
                    elif orig_row is None:
                        typed_gross = clean_int(row.get("총급여", 0))
                        gross_pay = typed_gross if (typed_gross > 0 and mins == 0) else calc_gross
                    elif ("시급" in ed_cols or "총시간" in ed_cols) or (
                        wage != clean_int(orig_row.get("시급", 0))
                        or mins != parse_hhmm_to_minutes(orig_row.get("총시간", "00:00"))
                    ):
                        gross_pay = calc_gross
                    else:
                        gross_pay = clean_int(row.get("총급여", 0))

                    taxable_gross = max(0, gross_pay + extra_pay)
                    auto_rate = high_tax_rate if taxable_gross >= high_tax_threshold else base_tax_rate

                    if "공제율" in ed_cols:
                        rate_float = parse_rate(row.get("공제율", 0))
                    elif orig_row is not None:
                        orig_taxable = max(0, clean_int(orig_row.get("총급여", 0)) + clean_int(orig_row.get("기타급여", 0)))
                        orig_auto_fmt = f"{(high_tax_rate if orig_taxable >= high_tax_threshold else base_tax_rate) * 100:g}%"
                        orig_rate_str = str(orig_row.get("공제율", "")).strip()
                        if orig_rate_str and orig_rate_str != orig_auto_fmt:
                            rate_float = parse_rate(orig_rate_str)
                        else:
                            rate_float = auto_rate
                    else:
                        rate_float = auto_rate

                    rate_fmt = f"{rate_float * 100:g}%"
                    calc_drivers_edited = bool(ed_cols & {"시급", "총시간", "총급여", "기타급여", "공제율"})
                    cur_net_val = clean_int(row.get("최종급여", 0))
                    if "최종급여" in ed_cols and not calc_drivers_edited:
                        net_pay = cur_net_val
                    elif calc_drivers_edited or orig_row is None or (cur_net_val == 0 and taxable_gross > 0):
                        net_pay = int(round(taxable_gross * (1.0 - rate_float)))
                    elif (
                        orig_row is not None
                        and (
                            gross_pay != clean_int(orig_row.get("총급여", 0))
                            or extra_pay != clean_int(orig_row.get("기타급여", 0))
                            or rate_fmt != str(orig_row.get("공제율", "")).strip()
                        )
                    ):
                        net_pay = int(round(taxable_gross * (1.0 - rate_float)))
                    else:
                        net_pay = cur_net_val

                    if (
                        gross_pay != clean_int(row.get("총급여", 0))
                        or rate_fmt != str(row.get("공제율", "")).strip()
                        or net_pay != clean_int(row.get("최종급여", 0))
                    ):
                        derived_changed = True

                    p_wage_l.append(wage)
                    p_extra_l.append(extra_pay)
                    p_gross_list.append(gross_pay)
                    p_rate_list.append(rate_fmt)
                    p_net_list.append(net_pay)

                out["시급"] = p_wage_l
                out["총급여"] = p_gross_list
                out["기타급여"] = p_extra_l
                out["공제율"] = p_rate_list
                out["최종급여"] = p_net_list
                for str_c in PART_STR_COLS:
                    out[str_c] = out[str_c].fillna("").astype(str)
                out = out[PART_DISPLAY_COLS].reset_index(drop=True)
            return out, derived_changed

        def _on_part_editor_change(ed_key: str):
            delta = st.session_state.get(ed_key) or {}
            ed_rows = delta.get("edited_rows") or {}
            del_rows = delta.get("deleted_rows") or []
            add_rows = delta.get("added_rows") or []
            if not (ed_rows or del_rows or add_rows):
                return

            base = _normalize_part_df(st.session_state.get(part_state_key, df_part_raw))
            row_meta = [{"orig_row": base.loc[i].copy(), "edited_cols": set()} for i in range(len(base))]

            for r_idx_raw, changes in ed_rows.items():
                r_pos = int(r_idx_raw)
                if 0 <= r_pos < len(base):
                    for col_nm, val in (changes or {}).items():
                        if col_nm in base.columns:
                            base.at[r_pos, col_nm] = clean_int(val) if col_nm in PART_NUM_COLS else ("" if val is None else str(val))
                            row_meta[r_pos]["edited_cols"].add(col_nm)

            if del_rows:
                del_set = {int(i) for i in del_rows if 0 <= int(i) < len(base)}
                keep_idx = [i for i in range(len(base)) if i not in del_set]
                base = base.iloc[keep_idx].reset_index(drop=True)
                row_meta = [row_meta[i] for i in keep_idx]

            for added in add_rows:
                new_r = {c: (0 if c in PART_NUM_COLS else "") for c in PART_DISPLAY_COLS}
                ed_set = set()
                for col_nm, val in (added or {}).items():
                    if col_nm in new_r:
                        new_r[col_nm] = clean_int(val) if col_nm in PART_NUM_COLS else ("" if val is None else str(val))
                        ed_set.add(col_nm)
                base = pd.concat([base, pd.DataFrame([new_r])], ignore_index=True)
                row_meta.append({"orig_row": None, "edited_cols": ed_set})

            recalc_df, derived_changed = _recompute_part_rows(base, row_meta)
            st.session_state[part_live_key] = recalc_df.copy()
            if derived_changed or add_rows or del_rows:
                st.session_state[part_state_key] = recalc_df.copy()
                st.session_state[part_ver_key] = st.session_state.get(part_ver_key, 0) + 1

        cur_part_ver = st.session_state[part_ver_key]
        df_part_current = _normalize_part_df(st.session_state[part_state_key])

        part_editor_key = f"editor_part_{period_key}_{cur_part_ver}_{'dyn' if part_row_add_mode else 'fix'}"
        raw_part_df = st.data_editor(
            df_part_current,
            num_rows="dynamic" if part_row_add_mode else "fixed",
            width="stretch",
            key=part_editor_key,
            on_change=_on_part_editor_change,
            args=(part_editor_key,),
            column_config={
                "시급": st.column_config.NumberColumn("시급", format="%,d", step=10),
                "총급여": st.column_config.NumberColumn("총급여", format="%,d", step=1),
                "기타급여": st.column_config.NumberColumn("기타급여", format="%,d", step=1),
                "최종급여": st.column_config.NumberColumn("최종급여", format="%,d", step=1),
                "기타급여사유": st.column_config.TextColumn("기타급여사유"),
                "텔레그램ID": None,
            },
        )

        fallback_meta = [
            {
                "orig_row": (df_part_current.loc[idx].copy() if idx in df_part_current.index else None),
                "edited_cols": set(),
            }
            for idx in range(len(raw_part_df))
        ]
        recalc_part, _ = _recompute_part_rows(raw_part_df.reset_index(drop=True), fallback_meta)
        st.session_state[part_live_key] = recalc_part.copy()
        part_delta = st.session_state.get(part_editor_key, {})
        has_part_delta = bool(
            part_delta.get("edited_rows") or part_delta.get("added_rows") or part_delta.get("deleted_rows")
        )

        pb1, pb2 = st.columns([3.0, 1.0])
        apply_part_btn = pb1.button(
            "💾 파트타임 급여 수정내역 확정",
            type="primary",
            width="stretch",
            key=f"btn_apply_part_{period_key}",
        )
        reset_part_btn = pb2.button(
            "↺ 초기값 복원",
            width="stretch",
            key=f"btn_reset_part_{period_key}",
        )

        if apply_part_btn:
            st.session_state[part_sync_key] = time.time()
            st.session_state[part_state_key] = recalc_part.copy()
            if has_part_delta:
                st.session_state[part_ver_key] += 1
                st.session_state.pop(part_sync_key, None)
                st.session_state["payroll_edit_msg"] = "✅ 파트타임 급여 수정내역이 확정되었습니다."
                st.rerun()
        elif has_part_delta and (time.time() - float(st.session_state.get(part_sync_key, 0.0))) < 3.0:
            st.session_state[part_state_key] = recalc_part.copy()
            st.session_state[part_ver_key] += 1
            st.session_state.pop(part_sync_key, None)
            st.session_state["payroll_edit_msg"] = "✅ 파트타임 급여 수정내역이 확정되었습니다."
            st.rerun()

        if reset_part_btn:
            st.session_state[part_state_key] = df_part_raw.copy()
            st.session_state[part_live_key] = df_part_raw.copy()
            st.session_state[part_ver_key] += 1
            st.session_state.pop(part_sync_key, None)
            st.session_state["payroll_edit_msg"] = "↺ 파트타임 급여 내역을 시트 기본값으로 복원했습니다."
            st.rerun()

        df_part_edited = recalc_part.copy()

        # =====================================================================
        # [2-2] 파트타임 인별 근로내역 상세 확인 (출근일 · 시간대 · 일급 · 승인상태 검증)
        # =====================================================================
        df_att_details = realtime_info.get("df_att_details", pd.DataFrame())
        with st.expander("🔍 파트타임 인별 근로내역 상세 확인 (일자별 출퇴근 시간 · 일 환산급여 · 승인상태 검증)", expanded=True):
            if df_att_details is None or df_att_details.empty:
                st.caption("선택한 정산 기간에 등록된 파트타임 출퇴근 기록이 없습니다.")
            else:
                part_pay_map = {}
                if not df_part_edited.empty:
                    for _, pr in df_part_edited.iterrows():
                        p_nm = str(pr.get("이름", "")).strip()
                        if p_nm:
                            part_pay_map[p_nm] = pr

                emp_order = []
                if not df_part_edited.empty:
                    for n_v in df_part_edited["이름"].tolist():
                        n_s = str(n_v).strip()
                        if n_s and n_s in set(df_att_details["이름"].tolist()) and n_s not in emp_order:
                            emp_order.append(n_s)
                for n_v in df_att_details["이름"].unique().tolist():
                    if n_v and n_v not in emp_order:
                        emp_order.append(n_v)

                ALL_VIEW_OPT = "📋 전체 직원 일자순 모아보기"
                det_labels = {}
                for e_nm in emp_order:
                    sub_e = df_att_details[df_att_details["이름"] == e_nm]
                    app_e = sub_e[sub_e["승인여부"] == True]
                    pend_cnt = int((sub_e["승인여부"] != True).sum())
                    app_days = app_e["날짜"].nunique()
                    app_hm = minutes_to_hhmm(int(app_e["분"].sum()))
                    disp_nm = sub_e.iloc[0]["표시이름"]
                    if e_nm in part_pay_map:
                        net_v = clean_int(part_pay_map[e_nm].get("최종급여", 0))
                        pend_tag = f" · ⚠️미승인 {pend_cnt}건" if pend_cnt > 0 else ""
                        det_labels[e_nm] = f"{disp_nm} — 출근 {app_days}일({len(app_e)}회) · {app_hm} · 실지급 {net_v:,}원{pend_tag}"
                    else:
                        det_labels[e_nm] = f"{disp_nm} — 총 {len(sub_e)}회 (승인 {len(app_e)}회 / 미승인 {pend_cnt}건)"
                det_labels[ALL_VIEW_OPT] = f"{ALL_VIEW_OPT} (총 {len(df_att_details)}건)"

                sel_det_emp = st.selectbox(
                    "근로내역을 확인할 직원 선택",
                    options=list(det_labels.keys()),
                    format_func=lambda k: det_labels[k],
                    key=f"payroll_det_emp_{period_key}",
                )

                if sel_det_emp == ALL_VIEW_OPT:
                    all_disp = df_att_details[[
                        "일자(요일)", "표시이름", "구분", "출퇴근시간", "근무시간", "일환산급여", "매니저확인", "비고"
                    ]].copy()
                    all_disp = all_disp.rename(columns={"표시이름": "직원명", "일환산급여": "일 환산급여(세전)"})
                    st.dataframe(
                        all_disp,
                        width="stretch",
                        hide_index=True,
                        row_height=29,
                        column_config={
                            "일 환산급여(세전)": st.column_config.NumberColumn("일 환산급여(세전)", format="%,d원"),
                        },
                    )
                else:
                    emp_sub = df_att_details[df_att_details["이름"] == sel_det_emp].copy()
                    app_sub = emp_sub[emp_sub["승인여부"] == True]
                    pend_sub = emp_sub[emp_sub["승인여부"] != True]
                    app_mins_sum = int(app_sub["분"].sum())
                    app_days_cnt = app_sub["날짜"].nunique()

                    if sel_det_emp in part_pay_map:
                        pr_row = part_pay_map[sel_det_emp]
                        w_show = clean_int(pr_row.get("시급", 0))
                        g_show = clean_int(pr_row.get("총급여", 0))
                        ex_show = clean_int(pr_row.get("기타급여", 0))
                        r_show = str(pr_row.get("공제율", "")).strip()
                        n_show = clean_int(pr_row.get("최종급여", 0))
                    else:
                        w_show = int(emp_sub.iloc[0]["시급"]) if not emp_sub.empty else 0
                        g_show = int(round(w_show * (app_mins_sum / 60.0)))
                        ex_show = 0
                        rf_tmp = high_tax_rate if g_show >= high_tax_threshold else base_tax_rate
                        r_show = f"{rf_tmp * 100:g}%"
                        n_show = int(round(g_show * (1.0 - rf_tmp)))

                    emp_sub["일 환산급여(세전)"] = emp_sub["분"].apply(
                        lambda m_v: int(round(w_show * (int(m_v) / 60.0))) if w_show > 0 else 0
                    )

                    pend_html = (
                        f' <span style="color:#DC2626; font-size:0.8rem; font-weight:700;">(미승인 {len(pend_sub)}건 제외됨)</span>'
                        if not pend_sub.empty
                        else ""
                    )
                    ex_html = f" (기타 {ex_show:+,}원)" if ex_show != 0 else ""
                    st.markdown(
                        (
                            '<div style="display:flex; flex-wrap:wrap; gap:8px; margin-bottom:8px;">'
                            '<div style="flex:1 1 150px; background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:0.5rem 0.75rem;">'
                            '<div style="font-size:0.74rem; color:#64748B; font-weight:700;">승인 출근일 / 횟수</div>'
                            f'<div style="font-size:0.98rem; color:#0F172A; font-weight:800;">{app_days_cnt}일 ({len(app_sub)}회){pend_html}</div>'
                            '</div>'
                            '<div style="flex:1 1 160px; background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:0.5rem 0.75rem;">'
                            '<div style="font-size:0.74rem; color:#64748B; font-weight:700;">승인 합계시간</div>'
                            f'<div style="font-size:0.98rem; color:#1D4ED8; font-weight:800;">{minutes_to_hhmm(app_mins_sum)} ({app_mins_sum // 60}시간 {app_mins_sum % 60}분)</div>'
                            '</div>'
                            '<div style="flex:1 1 150px; background:#F8FAFC; border:1px solid #E2E8F0; border-radius:8px; padding:0.5rem 0.75rem;">'
                            '<div style="font-size:0.74rem; color:#64748B; font-weight:700;">적용 시급 · 공제율</div>'
                            f'<div style="font-size:0.98rem; color:#0F172A; font-weight:800;">{w_show:,}원 · {r_show}</div>'
                            '</div>'
                            '<div style="flex:1 1 210px; background:#EFF6FF; border:1px solid #BFDBFE; border-radius:8px; padding:0.5rem 0.75rem;">'
                            '<div style="font-size:0.74rem; color:#1E40AF; font-weight:700;">세전 총급여 → 실입금액</div>'
                            f'<div style="font-size:0.98rem; color:#1E3A8A; font-weight:800;">{g_show:,}원{ex_html} → {n_show:,}원</div>'
                            '</div>'
                            '</div>'
                        ),
                        unsafe_allow_html=True,
                    )

                    emp_disp = emp_sub[[
                        "일자(요일)", "구분", "출퇴근시간", "근무시간", "일 환산급여(세전)", "매니저확인", "비고"
                    ]]
                    st.dataframe(
                        emp_disp,
                        width="stretch",
                        hide_index=True,
                        row_height=29,
                        column_config={
                            "일 환산급여(세전)": st.column_config.NumberColumn("일 환산급여(세전)", format="%,d원"),
                        },
                    )

        sum_reg = int(df_ins_edited["입금급여"].apply(clean_int).sum()) if not df_ins_edited.empty else 0
        sum_part = int(df_part_edited["최종급여"].apply(clean_int).sum()) if not df_part_edited.empty else 0
        total_payout = sum_reg + sum_part

        # 급여히스토리·매출관리·월말정산과 동일하게 정산 시작월(start_dt, 예: 11/05~12/04 -> 26.11)을 정산월 키로 통일
        curr_ym = start_dt.strftime("%y.%m")
        pay_month_ym = end_dt.strftime("%y.%m")
        period_short = f"{start_dt.strftime('%m/%d')}~{end_dt.strftime('%m/%d')}"
        calc_summary_ctx = {
            "ready": True,
            "start_dt": start_dt,
            "end_dt": end_dt,
            "curr_ym": curr_ym,
            "pay_month_ym": pay_month_ym,
            "period_short": period_short,
            "sum_reg": sum_reg,
            "sum_part": sum_part,
            "total_payout": total_payout,
        }

        render_section_banner(
            "3. 세무사 전달 · 은행 이체 · 정산 확정",
            badge=f"총 실이체 합계 {total_payout:,}원",
            subtitle=f"정규직 입금급여(A) {sum_reg:,}원 + 파트타임 실지급(B) {sum_part:,}원 = 총 {total_payout:,}원",
            accent="emerald",
        )

        # ---- [1순위 + 3순위 연동] 급여 지급 전 필수정보 누락 · 주민번호 오류 · 대리계좌 사전 검증 게이트 ----
        contract_status_map = realtime_info.get("contract_status_map", {})
        roster_meta_map = realtime_info.get("roster_meta_map", {})
        proxy_account_list = realtime_info.get("proxy_account_list", [])
        staff_pmap_gate = load_staff_phone_map(store_cfg["db_id"])

        gate_issues: list[dict] = []
        for g_kind, df_chk, net_col, base_pay_col in [
            ("정규직", df_ins_edited, "입금급여", "계약급여"),
            ("파트타임", df_part_edited, "최종급여", "시급"),
        ]:
            if df_chk is None or df_chk.empty:
                continue
            for _, gr in df_chk.iterrows():
                g_nm = str(gr.get("이름", "")).strip()
                if not g_nm:
                    continue
                net_amt = clean_int(gr.get(net_col, 0))
                base_amt = clean_int(gr.get(base_pay_col, 0))
                has_hours = (g_kind == "파트타임" and parse_hhmm_to_minutes(gr.get("총시간", "00:00")) > 0)
                if net_amt <= 0 and not has_hours:
                    continue

                rmeta = roster_meta_map.get((g_kind, g_nm), {})
                act_nm = str(rmeta.get("actual", "")).strip()
                problems = []

                if base_amt <= 0:
                    problems.append(f"{base_pay_col} 미입력")
                bank_s = str(gr.get("은행명", "")).strip()
                acct_s = str(gr.get("계좌번호", "")).strip()
                acct_digits = re.sub(r"\D", "", acct_s)
                if not bank_s or len(acct_digits) < 7:
                    problems.append("계좌누락/자릿수오류")

                rrn_s = str(gr.get("주민번호", "")).strip()
                rrn_ok, rrn_err = validate_korean_rrn(rrn_s)
                if not rrn_ok:
                    problems.append(rrn_err)

                con_st = contract_status_map.get(g_nm) or (contract_status_map.get(act_nm) if act_nm else "") or ""
                if con_st != "done":
                    problems.append("계약서서명대기" if con_st == "wait" else "미계약")

                if problems:
                    ph_resolved = resolve_staff_phone(act_nm or g_nm, str(gr.get("연락처", "")), staff_pmap_gate) or resolve_staff_phone(g_nm, "", staff_pmap_gate)
                    gate_issues.append({
                        "gubun": g_kind,
                        "name": g_nm,
                        "actual": act_nm,
                        "sheet_row": int(rmeta.get("sheet_row", 0) or 0),
                        "rrn": rrn_s,
                        "bank": bank_s,
                        "account": acct_s,
                        "base_pay": base_amt,
                        "tax_val": clean_int(gr.get("제세금", 0)) if g_kind == "정규직" else 0,
                        "phone": ph_resolved,
                        "con_st": con_st,
                        "problems": problems,
                    })

        @st.dialog("급여 정산 필수정보 즉시 보완 · 카톡 요청", width="large")
        def _open_payroll_quick_fix_dialog(issue: dict):
            g_kind = issue["gubun"]
            orig_nm = issue["name"]
            is_reg_q = g_kind == "정규직"
            st.warning(f"**[{g_kind}] {orig_nm}** — 확인 필요 항목: **{', '.join(issue['problems'])}**")
            st.caption("이 팝업에서 바로 저장하면 직원관리 명부와 이번 급여정산 표(세무사 양식·대량이체 엑셀)에 동시 반영됩니다.")

            cur_b = issue["bank"]
            b_opts = PAYROLL_BANK_OPTIONS if (not cur_b or cur_b in PAYROLL_BANK_OPTIONS) else [cur_b] + PAYROLL_BANK_OPTIONS
            b_idx = b_opts.index(cur_b) if cur_b in b_opts else 0

            with st.form(f"dlg_pay_qfix_form_{g_kind}_{orig_nm}", border=False):
                qc1, qc2, qc3 = st.columns([1.15, 1.05, 1.15])
                q_name = qc1.text_input("이름 (통장 예금주명 · 세무신고명)*", value=orig_nm)
                q_actual = qc2.text_input("실근무자 (본인 계좌면 빈칸)", value=issue["actual"] or (orig_nm if issue["sheet_row"] == 0 else ""))
                q_phone = qc3.text_input("휴대폰 번호 (카톡 발송용)", value=issue["phone"], placeholder="숫자만 입력 (예: 01012345678)")

                qc4, qc5, qc6 = st.columns([1.15, 0.95, 1.3])
                q_rrn = qc4.text_input("주민등록번호 (13자리)", value=issue["rrn"], placeholder="숫자 13자리만 입력")
                q_bank = qc5.selectbox("입금 은행명", options=b_opts, index=b_idx)
                q_acct = qc6.text_input("계좌번호", value=clean_account_digits(issue["account"]), placeholder="하이픈(-) 없이 숫자만 입력")

                if is_reg_q:
                    qp1, qp2 = st.columns(2)
                    q_pay = qp1.number_input("계약 월급여 (세전, 원)", min_value=0, value=int(issue["base_pay"] or 3500000), step=50000)
                    q_tax = qp2.number_input("월 제세금 (원)", min_value=0, value=int(issue["tax_val"] or 242320), step=1000)
                else:
                    q_pay = st.number_input("시급 (원)", min_value=0, value=int(issue["base_pay"] or 12000), step=100)
                    q_tax = 0

                sb1, sb2 = st.columns([2.2, 1.0])
                q_save = sb1.form_submit_button("💾 명부 및 급여표에 즉시 저장", type="primary", width="stretch")
                q_close = sb2.form_submit_button("닫기", width="stretch")

            if q_close:
                st.rerun()

            if q_save:
                if not q_name.strip():
                    st.error("이름(예금주명)을 입력해 주세요.")
                    return
                if q_rrn.strip():
                    ok_r, err_r = validate_korean_rrn(q_rrn)
                    if not ok_r:
                        st.error(f"주민등록번호 확인: {err_r}")
                        return
                act_lbl = _save_staff_quick_fix_from_payroll(
                    db_id=store_cfg["db_id"],
                    gubun=g_kind,
                    sheet_row=issue["sheet_row"],
                    orig_name=orig_nm,
                    new_name=q_name.strip(),
                    actual_name="" if q_actual.strip() == q_name.strip() else q_actual.strip(),
                    rrn=q_rrn.strip(),
                    bank=q_bank,
                    account=q_acct.strip(),
                    pay_val=int(q_pay),
                    tax_val=int(q_tax),
                    phone=q_phone.strip(),
                    join_date_default=start_dt.strftime("%Y-%m-%d"),
                )
                for k_cl in (ins_state_key, part_state_key, ins_live_key, part_live_key, raw_sig_key):
                    st.session_state.pop(k_cl, None)
                st.session_state["payroll_edit_msg"] = f"✅ [{g_kind}] **{q_name.strip()}** 님의 정보를 {act_lbl}하고 급여표를 갱신했습니다!"
                st.rerun()

            st.divider()
            st.caption("직원이 직접 입력·촬영하게 하려면 아래 버튼으로 본인 휴대폰에 바로 카톡(문자) 요청을 보낼 수 있습니다.")
            ka1, ka2 = st.columns(2)
            target_worker_nm = issue["actual"] or orig_nm
            with ka1:
                if st.button("💬 근로계약서(주민번호·계좌 입력) 카톡 발송", width="stretch", key=f"qfix_con_{g_kind}_{orig_nm}"):
                    ph_use = q_phone.strip() or issue["phone"]
                    if not is_valid_staff_phone(ph_use):
                        st.error("위 휴대폰 번호 칸에 010 번호를 먼저 입력해 주세요.")
                    else:
                        p_type = "월급" if is_reg_q else "시급"
                        p_amt = int(q_pay) if int(q_pay) > 0 else (3000000 if is_reg_q else 12000)
                        _, fmt_p = normalize_staff_phone(ph_use)
                        new_cid = create_new_contract(
                            st.secrets,
                            {
                                "계약유형": "기간의 정함이 없는 경우",
                                "직원명": target_worker_nm,
                                "근로개시일": start_dt.strftime("%Y-%m-%d"),
                                "임금구분": p_type,
                                "금액": p_amt,
                                "연락처": fmt_p,
                                "사회보험": "고용보험, 산재보험, 국민연금, 건강보험" if is_reg_q else "고용보험, 산재보험",
                                "비밀유지서약": "Y" if is_reg_q else "N",
                                "연소근로자여부": "N",
                            },
                            db_id=store_cfg["db_id"],
                        )
                        bump_db_cache_version(store_cfg["db_id"])
                        fetch_and_calculate_salary.clear()
                        ok_c, msg_c = enqueue_contract_request_notify(
                            db_id=store_cfg["db_id"],
                            store_name=selected_store,
                            emp_name=target_worker_nm,
                            to_phone=fmt_p,
                            contract_id=new_cid,
                            pay_type=p_type,
                            pay_amt=p_amt,
                            start_date=start_dt.strftime("%Y-%m-%d"),
                            app_cfg=app_cfg,
                        )
                        st.session_state["payroll_edit_msg"] = f"💬 [{target_worker_nm}] 님에게 전자 근로계약서 서명 링크를 발송했습니다! ({msg_c if ok_c else '발송오류: ' + msg_c})"
                        st.rerun()
            with ka2:
                if st.button("📎 통장사본 · 신분증 사진제출 카톡 발송", width="stretch", key=f"qfix_doc_{g_kind}_{orig_nm}"):
                    ph_use = q_phone.strip() or issue["phone"]
                    if not is_valid_staff_phone(ph_use):
                        st.error("위 휴대폰 번호 칸에 010 번호를 먼저 입력해 주세요.")
                    else:
                        ok_d, msg_d = enqueue_docs_request_notify(
                            db_id=store_cfg["db_id"],
                            store_name=selected_store,
                            emp_name=target_worker_nm,
                            to_phone=ph_use,
                            needed_docs=["통장사본", "신분증사본"],
                            app_cfg=app_cfg,
                        )
                        st.session_state["payroll_edit_msg"] = f"📎 [{target_worker_nm}] 님에게 통장·신분증 모바일 제출 링크(bdgrill.kr/docs)를 발송했습니다! ({msg_d})"
                        st.rerun()

        if gate_issues or proxy_account_list:
            with st.container(border=True):
                if gate_issues:
                    st.markdown(
                        f"🚨 **이체 · 세무사 발송 전 보완 필요 인원: {len(gate_issues)}명** "
                        f"<span style='font-size:0.8rem; color:#64748B;'>— 버튼을 클릭하면 페이지 이동 없이 즉시 입력하거나 직원에게 카톡으로 요청할 수 있습니다.</span>",
                        unsafe_allow_html=True,
                    )
                    g_cols = st.columns(min(3, len(gate_issues)))
                    for g_i, iss in enumerate(gate_issues):
                        with g_cols[g_i % len(g_cols)]:
                            short_probs = " · ".join(iss["problems"][:2]) + (f" 외 {len(iss['problems']) - 2}" if len(iss["problems"]) > 2 else "")
                            if st.button(
                                f"✎ [{iss['gubun'][:2]}] {iss['name']}: {short_probs}",
                                width="stretch",
                                key=f"btn_gate_fix_{period_key}_{iss['gubun']}_{iss['name']}_{g_i}",
                            ) and not _payroll_dlg_opened:
                                _payroll_dlg_opened = True
                                _open_payroll_quick_fix_dialog(iss)
                if proxy_account_list:
                    px_txts = [
                        f"**{px['holder']}**(예금주·세무신고) ← 실근무 **{px['worker']}**"
                        for px in proxy_account_list
                    ]
                    st.caption("💳 **예금주 ≠ 실근무자(타인·가족 계좌) 사전 확인:** " + " &nbsp;/&nbsp; ".join(px_txts))

        generated_txt = build_tax_accountant_text(df_ins_edited, df_part_edited)

        now_kst_dt = datetime.datetime.now(KST)
        today_str = now_kst_dt.strftime("%Y%m%d")
        txt_filename = f"{selected_store}_급여내역_{today_str}.txt"
        default_subject = f"[{selected_store}] {end_dt.year}년 {end_dt.month}월분 인건비 급여 내역"
        bank_prefix = app_cfg.get("bank_transfer_prefix", selected_store).strip() or selected_store
        bulk_excel_bytes, bulk_skipped_names = build_bulk_transfer_excel(bank_prefix, df_ins_edited, df_part_edited, end_dt)
        bulk_filename = f"{selected_store}_{end_dt.strftime('%Y%m')}_은행대량이체.xlsx"
        default_tax_mail = app_cfg.get("tax_accountant_email", "") or store_cfg.get("tax_email", "")
        default_auto_slip = app_cfg.get("auto_send_payslip", "TRUE").upper() == "TRUE"
        period_full_str = f"{start_dt.strftime('%Y.%m.%d')}~{end_dt.strftime('%Y.%m.%d')}"

        df_send_logs = load_payroll_send_logs(store_cfg["db_id"])
        cur_period_logs = (
            df_send_logs[
                (df_send_logs["정산기간"] == period_full_str)
                | (df_send_logs["정산월"].isin([curr_ym, pay_month_ym]))
            ].reset_index(drop=True)
            if not df_send_logs.empty
            else pd.DataFrame()
        )

        if st.session_state.get("payroll_send_done_msg"):
            st.success(st.session_state.pop("payroll_send_done_msg"))
        if st.session_state.get("payroll_send_warn_msg"):
            st.warning(st.session_state.pop("payroll_send_warn_msg"))

        panel_left, panel_right = st.columns([2.2, 1.1])

        with panel_left:
            with st.container(border=True):
                email_subject = st.text_input("이메일 제목", value=default_subject)
                raw_emails = st.text_input(
                    "수신자 이메일 (여러 곳일 경우 쉼표 , 로 구분)",
                    value=default_tax_mail,
                    placeholder="예: tax@example.com, bdgrill0524@gmail.com",
                )
                txt_sig = hashlib.md5(generated_txt.encode("utf-8")).hexdigest()[:8]
                edited_txt = st.text_area(
                    "세무사 전달용 본문 및 첨부(.txt) 내용 (발송 전 직접 수정 가능)",
                    value=generated_txt,
                    height=260,
                    key=f"tax_txt_{period_key}_{txt_sig}",
                )

        with panel_right:
            with st.container(border=True):
                st.markdown("**파일 다운로드**")
                st.download_button(
                    label="세무사용 .txt 다운로드",
                    data=edited_txt.encode("utf-8"),
                    file_name=txt_filename,
                    mime="text/plain",
                    width="stretch",
                )
                st.download_button(
                    label="은행 대량이체 엑셀 (.xlsx)",
                    data=bulk_excel_bytes,
                    file_name=bulk_filename,
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    width="stretch",
                )
                if bulk_skipped_names:
                    st.caption(f"⚠️ 계좌 미입력으로 이체파일 제외됨: **{', '.join(bulk_skipped_names)}**")

                st.divider()
                st.markdown("**일괄 정산 확정 (Apps Script 메일 연동)**")
                if not cur_period_logs.empty:
                    latest_lg = cur_period_logs.iloc[0]
                    st.markdown(
                        f'<div style="background:#ECFDF5; border:1px solid #A7F3D0; color:#065F46; border-radius:8px; '
                        f'padding:0.45rem 0.65rem; font-size:0.78rem; margin-bottom:0.5rem; line-height:1.4;">'
                        f'<b>✓ 최근 발송됨 ({len(cur_period_logs)}회)</b><br>'
                        f'{html.escape(str(latest_lg["발송일시"]))} · {html.escape(str(latest_lg["수신이메일"]))}</div>',
                        unsafe_allow_html=True,
                    )
                send_to_staff = st.checkbox(
                    "직원 개별 급여명세서 동시 발송 (카카오 알림톡 · 문자 · 이메일)",
                    value=default_auto_slip,
                )
                if warnings:
                    st.caption(f"⚠️ 미확인/확인필요 알림 {len(warnings)}건 있음")

                confirm_clicked = st.button(
                    "정산 확정 및 발송하기",
                    type="primary",
                    width="stretch",
                )

                @st.dialog("모바일 급여명세서 카카오 알림톡 발송")
                def _open_payslip_kakao_dialog():
                    pmap = load_staff_phone_map(store_cfg["db_id"])
                    st.caption("세무사 메일 재발송 없이 선택한 직원 휴대폰으로만 모바일 급여명세서 알림톡(문자 자동대체)을 발송합니다.")
                    items = []
                    for is_pt, df_t in [(False, df_ins_edited), (True, df_part_edited)]:
                        if df_t is None or df_t.empty:
                            continue
                        for _, rr in df_t.iterrows():
                            net_c = "최종급여" if is_pt else "입금급여"
                            nv = clean_int(rr.get(net_c, 0))
                            nm_v = str(rr.get("이름", "")).strip()
                            if not nm_v or nv <= 0:
                                continue
                            ph_v = resolve_staff_phone(nm_v, str(rr.get("연락처", "")), pmap)
                            items.append((is_pt, rr, nm_v, nv, ph_v))

                    if not items:
                        st.info("발송 대상 급여 내역이 없습니다.")
                        return

                    chk_d, ph_d = {}, {}
                    for i_idx, (is_pt, rr, nm_v, nv, ph_v) in enumerate(items):
                        g_lbl = "파트" if is_pt else "정규"
                        c1, c2 = st.columns([1.5, 1.2], vertical_alignment="center")
                        with c1:
                            chk_d[i_idx] = st.checkbox(
                                f"[{g_lbl}] {nm_v} — 실입금 {nv:,}원",
                                value=bool(ph_v),
                                key=f"dlg_ps_chk_{period_key}_{i_idx}",
                            )
                        with c2:
                            ph_d[i_idx] = st.text_input(
                                "휴대폰 번호",
                                value=ph_v,
                                placeholder="숫자만 입력 (예: 01012345678)",
                                label_visibility="collapsed",
                                key=f"dlg_ps_ph_{period_key}_{i_idx}",
                            )

                    b1, b2 = st.columns(2)
                    with b1:
                        if st.button("선택 직원 명세서 발송", type="primary", width="stretch", key=f"dlg_ps_go_{period_key}"):
                            batch_items, fail_names = [], []
                            for i_idx, (is_pt, rr, nm_v, nv, _) in enumerate(items):
                                if not chk_d.get(i_idx):
                                    continue
                                target_ph = ph_d.get(i_idx, "").strip()
                                if not is_valid_staff_phone(target_ph):
                                    fail_names.append(f"{nm_v}(번호미입력)")
                                    continue
                                fields = _extract_payslip_notify_fields(selected_store, rr, is_pt, start_dt, end_dt)
                                batch_items.append({
                                    "emp_name": nm_v,
                                    "to_phone": target_ph,
                                    **fields,
                                })
                            ok_names, batch_fails = enqueue_payslip_notify_batch(
                                db_id=store_cfg["db_id"],
                                store_name=selected_store,
                                items=batch_items,
                                app_cfg=app_cfg,
                            )
                            fail_names.extend(batch_fails)
                            if ok_names:
                                st.session_state["payroll_send_done_msg"] = f"💬 모바일 급여명세서 카톡(문자) 일괄 발송 요청 완료 ({len(ok_names)}명): {', '.join(ok_names)}"
                            if fail_names:
                                st.session_state["payroll_send_warn_msg"] = f"⚠️ 일부 명세서 미발송: {', '.join(fail_names)}"
                            st.rerun()
                    with b2:
                        if st.button("닫기", width="stretch", key=f"dlg_ps_close_{period_key}"):
                            st.rerun()

                if st.button("💬 직원 명세서만 카톡 선택 발송", width="stretch", key=f"btn_only_ps_kakao_{period_key}") and not _payroll_dlg_opened:
                    _payroll_dlg_opened = True
                    _open_payslip_kakao_dialog()

        if confirm_clicked:
            recipient_list = [e.strip() for e in re.split(r"[,;\n]+", raw_emails) if e.strip()]
            if not recipient_list:
                st.error("수신자 이메일 주소를 최소 1개 이상 입력해 주세요.")
            else:
                with st.spinner("구글 시트 히스토리 저장, 세무사 보고 및 직원 개별 명세서 발송 중..."):
                    sent_ts_str = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
                    save_msg, _ = save_history_to_gsheet(store_cfg["hist_id"], df_ins_edited, df_part_edited, start_dt)
                    settled_cnt = mark_reg_changes_settled(store_cfg["db_id"], start_dt, end_dt)

                    intro = f"안녕하세요, {selected_store}입니다.\n{email_subject} 전달드립니다.\n\n========================================\n\n"
                    mail_ok_list, mail_fail_list = [], []
                    for recipient in recipient_list:
                        try:
                            send_email_simple(
                                to_email=recipient,
                                subject=email_subject,
                                body_text=intro + edited_txt,
                                app_cfg=app_cfg,
                                attachment_bytes=edited_txt.encode("utf-8"),
                                attachment_name=txt_filename,
                            )
                            mail_ok_list.append(recipient)
                        except Exception as tax_mail_err:
                            mail_fail_list.append(f"{recipient}(실패: {tax_mail_err})")

                    bot_token = app_cfg.get("telegram_bot_token", "").strip()

                    staff_sent_logs = []
                    if send_to_staff:
                        staff_pmap = load_staff_phone_map(store_cfg["db_id"])
                        kakao_batch_items = []
                        per_emp_channels: list[tuple[str, list[str], bool]] = []
                        for is_part, df_target in [(False, df_ins_edited), (True, df_part_edited)]:
                            if df_target.empty:
                                continue
                            for _, r in df_target.iterrows():
                                net_col_chk = "최종급여" if is_part else "입금급여"
                                if clean_int(r.get(net_col_chk, 0)) <= 0:
                                    continue
                                emp_name = str(r.get("이름", "")).strip()
                                emp_email = str(r.get("이메일", "")).strip()
                                emp_phone = resolve_staff_phone(emp_name, str(r.get("연락처", "")), staff_pmap)
                                if not emp_phone and not emp_email:
                                    continue

                                fields = _extract_payslip_notify_fields(selected_store, r, is_part, start_dt, end_dt)
                                slip_text = fields["full_slip_text"]
                                channels: list[str] = []
                                queued_kakao = False

                                if emp_phone:
                                    kakao_batch_items.append({
                                        "emp_name": emp_name,
                                        "to_phone": emp_phone,
                                        **fields,
                                    })
                                    queued_kakao = True

                                if emp_email:
                                    try:
                                        send_email_simple(
                                            to_email=emp_email,
                                            subject=f"[{selected_store}] {end_dt.year}년 {end_dt.month}월분 급여명세서 ({emp_name} 님)",
                                            body_text=slip_text,
                                            app_cfg=app_cfg,
                                        )
                                        channels.append("이메일")
                                    except Exception as mail_err:
                                        channels.append(f"이메일실패({mail_err})")

                                per_emp_channels.append((emp_name, channels, queued_kakao))

                        kakao_ok_set: set[str] = set()
                        if kakao_batch_items:
                            k_ok_list, _ = enqueue_payslip_notify_batch(
                                db_id=store_cfg["db_id"],
                                store_name=selected_store,
                                items=kakao_batch_items,
                                app_cfg=app_cfg,
                            )
                            kakao_ok_set = set(k_ok_list)

                        for emp_name, ch_list, had_kakao in per_emp_channels:
                            merged_ch = []
                            if had_kakao:
                                merged_ch.append("카톡·문자" if emp_name in kakao_ok_set else "카톡·문자실패")
                            merged_ch.extend(ch_list)
                            if merged_ch:
                                staff_sent_logs.append(f"{emp_name}({', '.join(merged_ch)})")

                    has_staff_fail = any("실패" in s for s in staff_sent_logs)
                    if mail_fail_list and not mail_ok_list:
                        send_status = "실패"
                    elif mail_fail_list or has_staff_fail:
                        send_status = "일부실패"
                    else:
                        send_status = "발송완료"

                    reg_cnt = len(df_ins_edited) if not df_ins_edited.empty else 0
                    part_cnt = len(df_part_edited) if not df_part_edited.empty else 0
                    headcount_str = f"정규 {reg_cnt}명 · 파트 {part_cnt}명"
                    if not send_to_staff:
                        staff_summary_str = "미발송(체크해제)"
                    elif staff_sent_logs:
                        staff_summary_str = ", ".join(staff_sent_logs)
                    else:
                        staff_summary_str = "연락처 등록 직원 없음"

                    rec_log_str = ", ".join(mail_ok_list + mail_fail_list)
                    try:
                        append_payroll_send_log(
                            store_cfg["db_id"],
                            {
                                "발송일시": sent_ts_str,
                                "정산월": curr_ym,
                                "정산기간": period_full_str,
                                "이메일제목": email_subject,
                                "수신이메일": rec_log_str,
                                "총이체합계": f"{total_payout:,}원",
                                "대상인원": headcount_str,
                                "직원명세서발송": staff_summary_str,
                                "발송상태": send_status,
                                "발송본문": edited_txt,
                            },
                        )
                    except Exception:
                        pass

                    bump_db_cache_version(store_cfg["db_id"])
                    fetch_and_calculate_salary.clear()
                    load_payroll_send_logs.clear()
                    load_gsheet_history.clear()
                    load_gsheet_sales.clear()

                    if mail_ok_list:
                        recipients_ok_str = ", ".join(mail_ok_list)
                        transfer_lines = [
                            f"✅ {email_subject} 발송 완료 ({sent_ts_str})",
                            f"• 세무사/지정 수신처({len(mail_ok_list)}곳): {recipients_ok_str}",
                            f"• 총 이체합계: {total_payout:,}원\n",
                        ]
                        if not df_ins_edited.empty:
                            for _, r in df_ins_edited.iterrows():
                                var_val = clean_int(r.get("변동급여", 0))
                                var_rsn = str(r.get("변동급여사유", "")).strip()
                                var_note = f" [변동급여 {var_val:+,}원: {var_rsn}]" if var_val != 0 else ""
                                transfer_lines.append(
                                    f"- [정규직] {r['이름']} ({r['은행명']} {r['계좌번호']}): {clean_int(r['입금급여']):,}원{var_note}"
                                )
                        if not df_part_edited.empty:
                            for _, r in df_part_edited.iterrows():
                                extra_val = clean_int(r.get("기타급여", 0))
                                extra_rsn = str(r.get("기타급여사유", "")).strip()
                                extra_note = f" [기타급여 {extra_val:+,}원: {extra_rsn}]" if extra_val != 0 else ""
                                transfer_lines.append(
                                    f"- [파트] {r['이름']} ({r['은행명']} {r['계좌번호']}): {clean_int(r['최종급여']):,}원{extra_note}"
                                )

                        if settled_cnt > 0:
                            transfer_lines.append(f"\n📌 정규직근태변동 {settled_cnt}건 '완료' 처리")
                        if staff_sent_logs:
                            transfer_lines.append(f"\n📨 직원 개별 명세서 발송: {', '.join(staff_sent_logs)}")

                        dispatch_telegram_alert(app_cfg, "tg_target_payroll", "\n".join(transfer_lines), default_target="대표")

                if mail_ok_list:
                    msg_done = f"✅ 발송 완료 ({sent_ts_str}) — 히스토리 저장({save_msg}) 및 `{', '.join(mail_ok_list)}` 이메일 발송이 기록되었습니다."
                    if settled_cnt > 0:
                        msg_done += f" (정규직근태변동 {settled_cnt}건 '완료' 반영)"
                    if staff_sent_logs:
                        msg_done += f" (직원 명세서: {', '.join(staff_sent_logs)})"
                    st.session_state["payroll_send_done_msg"] = msg_done
                if mail_fail_list:
                    st.session_state["payroll_send_warn_msg"] = f"⚠️ 일부 이메일 발송 실패: {', '.join(mail_fail_list)}"
                st.rerun()

        # -----------------------------------------------------------------
        # [3-2] 이메일 · 급여명세서 발송 내역 (구글 시트 '급여발송이력' 영구 보관)
        # -----------------------------------------------------------------
        with st.container(border=True):
            lg_h1, lg_h2 = st.columns([3.0, 1.0], vertical_alignment="center")
            with lg_h1:
                st.markdown(
                    f"📨 **이메일 · 급여명세서 발송 내역** "
                    f"<span style='font-size:0.8rem; color:#64748B;'>— 총 {len(df_send_logs)}건 기록됨 (이번 정산월 {len(cur_period_logs)}건)</span>",
                    unsafe_allow_html=True,
                )
            with lg_h2:
                log_filter_mode = (
                    st.segmented_control(
                        "발송내역 필터",
                        options=["전체 내역", f"{curr_ym} 정산만"],
                        default="전체 내역",
                        key=f"pay_send_log_flt_{selected_store}_{curr_ym}",
                        label_visibility="collapsed",
                        width="stretch",
                    )
                    or "전체 내역"
                )

            target_logs_df = cur_period_logs if log_filter_mode != "전체 내역" else df_send_logs

            if target_logs_df.empty:
                st.caption("아직 기록된 이메일 발송 내역이 없습니다. 위 [정산 확정 및 발송하기]를 실행하면 발송 시각·수신처·본문이 이곳에 자동 기록됩니다.")
            else:
                disp_logs = pd.DataFrame({
                    "발송일시": target_logs_df["발송일시"],
                    "정산월(기간)": [
                        f"{ym_v} ({pr_v})" if (ym_v and pr_v) else (pr_v or ym_v)
                        for ym_v, pr_v in zip(target_logs_df["정산월"], target_logs_df["정산기간"])
                    ],
                    "상태": target_logs_df["발송상태"].apply(
                        lambda s: f"✓ {s}" if s == "발송완료" else (f"▲ {s}" if s == "일부실패" else f"✕ {s}")
                    ),
                    "수신 이메일": target_logs_df["수신이메일"],
                    "이메일 제목": target_logs_df["이메일제목"],
                    "총 이체합계": target_logs_df["총이체합계"],
                    "대상 인원": target_logs_df["대상인원"],
                    "직원 개별 명세서": target_logs_df["직원명세서발송"],
                })
                st.dataframe(disp_logs, width="stretch", hide_index=True, row_height=30)

                with st.expander("🔍 발송된 이메일 원문(.txt) 상세 확인 및 재다운로드", expanded=False):
                    log_records = target_logs_df.to_dict("records")
                    opt_labels = [
                        f"[{r['발송일시']}] {r['이메일제목']} → {r['수신이메일']} ({r['총이체합계']} · {r['발송상태']})"
                        for r in log_records
                    ]
                    sel_log_idx = st.selectbox(
                        "확인할 발송 기록 선택",
                        options=range(len(opt_labels)),
                        format_func=lambda i: opt_labels[i],
                        key=f"sel_pay_send_detail_{selected_store}_{curr_ym}",
                    )
                    chosen_log = log_records[sel_log_idx]
                    st.caption(
                        f"**발송일시:** {chosen_log['발송일시']} &nbsp;|&nbsp; **정산기간:** {chosen_log['정산기간']} &nbsp;|&nbsp; "
                        f"**수신처:** {chosen_log['수신이메일']} &nbsp;|&nbsp; **직원 명세서:** {chosen_log['직원명세서발송']}"
                    )
                    saved_body = str(chosen_log.get("발송본문", "") or "")
                    if saved_body:
                        st.text_area(
                            "실제 발송된 본문/첨부(.txt) 원문",
                            value=saved_body,
                            height=220,
                            disabled=True,
                            key=f"view_sent_body_{selected_store}_{sel_log_idx}_{chosen_log['발송일시']}",
                        )
                        safe_ts = re.sub(r"[^\d]", "", chosen_log["발송일시"])[:14] or today_str
                        st.download_button(
                            label="📥 당시 발송한 세무사용 .txt 다시 다운로드",
                            data=saved_body.encode("utf-8"),
                            file_name=f"{selected_store}_발송본_{safe_ts}.txt",
                            mime="text/plain",
                            key=f"dl_sent_body_{selected_store}_{sel_log_idx}_{safe_ts}",
                        )
                    else:
                        st.info("저장된 발송 본문이 없습니다.")

    except Exception as e:
        st.error(f"오류가 발생했습니다: {e}")


def _render_payroll_trend_tab():
    df_monthly, df_staff = load_gsheet_history(store_cfg["hist_id"], store_cfg["sales_id"])
    df_sales_all = load_gsheet_sales(store_cfg["sales_id"])

    if calc_summary_ctx.get("ready"):
        c_start_dt = calc_summary_ctx["start_dt"]
        c_end_dt = calc_summary_ctx["end_dt"]
        c_curr_ym = calc_summary_ctx["curr_ym"]
        c_period_short = calc_summary_ctx["period_short"]
        c_sum_reg = calc_summary_ctx["sum_reg"]
        c_sum_part = calc_summary_ctx["sum_part"]
        c_total_payout = calc_summary_ctx["total_payout"]

        # c_curr_ym은 start_dt 기준 귀속 정산월(예: 11/05~12/04 -> 26.11, 급여히스토리 26.11 탭과 1:1 일치)
        c_prev_hist_dt = c_start_dt.replace(day=1) - datetime.timedelta(days=1)
        c_prev_ym = c_prev_hist_dt.strftime("%y.%m")  # 직전 정산월 (예: 26.10)
        c_attr_sales_ym = c_curr_ym  # 귀속 매출월 (예: 26.11)
        c_yoy_ym = f"{(c_start_dt.year - 1) % 100:02d}.{c_start_dt.month:02d}"  # 전년 동정산월 (예: 25.11)
        c_prev_yoy_ym = c_yoy_ym

        c_prev_row = df_monthly[df_monthly["정산월"] == c_prev_ym] if not df_monthly.empty else pd.DataFrame()
        c_yoy_row = df_monthly[df_monthly["정산월"] == c_yoy_ym] if not df_monthly.empty else pd.DataFrame()
        c_cur_sales_row = df_sales_all[df_sales_all["정산월"] == c_attr_sales_ym] if not df_sales_all.empty else pd.DataFrame()
        c_yoy_sales_row = df_sales_all[df_sales_all["정산월"] == c_prev_yoy_ym] if not df_sales_all.empty else pd.DataFrame()
        c_cur_sales_val = int(c_cur_sales_row.iloc[0]["총매출"]) if not c_cur_sales_row.empty else 0
        c_yoy_sales_val = int(c_yoy_sales_row.iloc[0]["총매출"]) if not c_yoy_sales_row.empty else 0

        render_section_banner(
            "이번 정산 요약 및 전월 · 전년 비교",
            badge=f"{c_curr_ym} 정산 ({c_period_short})",
            subtitle=f"급여 집계기간: {c_start_dt.strftime('%Y.%m.%d')}~{c_end_dt.strftime('%Y.%m.%d')} · 전월비교: {c_prev_ym}정산 · 귀속매출/전년비교: {c_attr_sales_ym} vs {c_prev_yoy_ym}",
            accent="slate",
        )

        if c_cur_sales_val > 0 and c_total_payout > 0:
            est_labor_pct = round((c_total_payout / c_cur_sales_val) * 100, 1)
            diff_est = round(est_labor_pct - target_labor_pct, 1)
            if diff_est > 0:
                st.warning(
                    f"🚨 **이번 정산 목표 인건비율({target_labor_pct:.1f}%) 초과 경고:** "
                    f"귀속월({c_attr_sales_ym}) 매출({c_cur_sales_val:,}원) 대비 이번 정산 인건비율이 **{est_labor_pct:.1f}%**로 목표 기준선보다 **+{diff_est:.1f}%p** 높습니다."
                )
            else:
                st.success(
                    f"✅ **이번 정산 목표 인건비율({target_labor_pct:.1f}%) 이내 양호:** "
                    f"귀속월({c_attr_sales_ym}) 매출({c_cur_sales_val:,}원) 대비 이번 정산 인건비율 **{est_labor_pct:.1f}%** (목표 대비 {diff_est:+.1f}%p)"
                )

        def _make_delta_pill(diff_v: int, label_txt: str, inverse: bool = False) -> str:
            if diff_v == 0:
                bg, fg, arr = "#F1F5F9", "#475569", "·"
            elif (diff_v > 0 and not inverse) or (diff_v < 0 and inverse):
                bg, fg, arr = "#ECFDF5", "#047857", ("↑" if diff_v > 0 else "↓")
            else:
                bg, fg, arr = "#FFF1F2", "#BE123C", ("↑" if diff_v > 0 else "↓")
            return (
                f'<div style="display:inline-block; background:{bg}; color:{fg}; font-size:0.73rem; '
                f'font-weight:700; padding:2px 7px; border-radius:999px; margin-top:5px;">'
                f'{arr} {label_txt}</div>'
            )

        def _make_neutral_pill(label_txt: str) -> str:
            return (
                f'<div style="display:inline-block; background:#F1F5F9; color:#334155; font-size:0.73rem; '
                f'font-weight:700; padding:2px 7px; border-radius:999px; margin-top:5px;">'
                f'{label_txt}</div>'
            )

        def _render_kpi_box(title: str, src_tag: str, main_val: str, pill_html: str, foot_txt: str, border_color: str = "#2563EB") -> str:
            return (
                f'<div style="background:#FFFFFF; border:1px solid #E2E8F0; border-top:3px solid {border_color}; '
                f'border-radius:12px; padding:0.75rem 0.85rem; display:flex; flex-direction:column; justify-content:space-between; min-width:0;">'
                f'<div>'
                f'<div style="font-size:0.78rem; font-weight:800; color:#334155; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">{title}</div>'
                f'<div style="font-size:0.69rem; font-weight:600; color:#64748B; margin-top:1px;">{src_tag}</div>'
                f'<div style="font-size:1.14rem; font-weight:800; color:#0F172A; margin-top:5px; letter-spacing:-0.02em; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">{main_val}</div>'
                f'{pill_html}'
                f'</div>'
                f'<div style="font-size:0.71rem; color:#64748B; margin-top:7px; padding-top:5px; border-top:1px dashed #E2E8F0; line-height:1.35;">{foot_txt}</div>'
                f'</div>'
            )

        if not c_prev_row.empty:
            p_reg = int(c_prev_row.iloc[0]["정규직"])
            p_part = int(c_prev_row.iloc[0]["파트타임"])
            p_tot = int(c_prev_row.iloc[0]["총인건비"])

            pill_c1 = _make_delta_pill(c_sum_reg - p_reg, f"{c_sum_reg - p_reg:+,}원 ({c_prev_ym}정산 대비)", inverse=True) if p_reg > 0 else _make_neutral_pill(f"{c_prev_ym} 정규직 내역 없음")
            foot_c1 = f"전월({c_prev_ym} 급여히스토리): {p_reg:,}원" if p_reg > 0 else f"전월({c_prev_ym}) 세부내역 미기록"

            pill_c2 = _make_delta_pill(c_sum_part - p_part, f"{c_sum_part - p_part:+,}원 ({c_prev_ym}정산 대비)", inverse=True) if p_part > 0 else _make_neutral_pill(f"{c_prev_ym} 파트 내역 없음")
            foot_c2 = f"전월({c_prev_ym} 급여히스토리): {p_part:,}원" if p_part > 0 else f"전월({c_prev_ym}) 세부내역 미기록"

            pill_c3 = _make_delta_pill(c_total_payout - p_tot, f"{c_total_payout - p_tot:+,}원 ({c_prev_ym}정산 대비)", inverse=True) if p_tot > 0 else _make_neutral_pill(f"{c_prev_ym} 합계 없음")
            foot_c3 = f"전월({c_prev_ym} 급여히스토리): {p_tot:,}원"
        else:
            pill_c1 = _make_neutral_pill(f"전월({c_prev_ym}) 비교데이터 없음")
            foot_c1 = "출처: 이번 정규직 표 합계"
            pill_c2 = _make_neutral_pill(f"전월({c_prev_ym}) 비교데이터 없음")
            foot_c2 = "출처: 이번 파트타임 표 합계"
            pill_c3 = _make_neutral_pill(f"전월({c_prev_ym}) 비교데이터 없음")
            foot_c3 = "출처: 정규직(A) + 파트타임(B)"

        card1_html = _render_kpi_box(
            "정규직 입금급여 소계(A)",
            f"기준: {c_curr_ym}정산 ({c_period_short})",
            f"{c_sum_reg:,}원",
            pill_c1,
            foot_c1,
            border_color="#4F46E5",
        )
        card2_html = _render_kpi_box(
            "파트타임 실지급 소계(B)",
            f"기준: {c_curr_ym}정산 ({c_period_short})",
            f"{c_sum_part:,}원",
            pill_c2,
            foot_c2,
            border_color="#2563EB",
        )
        card3_html = _render_kpi_box(
            "총 이체 합계(A+B)",
            f"기준: {c_curr_ym}정산 ({c_period_short})",
            f"{c_total_payout:,}원",
            pill_c3,
            foot_c3,
            border_color="#0EA5E9",
        )

        if c_cur_sales_val > 0 and c_yoy_sales_val > 0:
            diff_sales = c_cur_sales_val - c_yoy_sales_val
            pct_sales = diff_sales / c_yoy_sales_val * 100
            card4_val = f"{diff_sales:+,}원 ({pct_sales:+.1f}%)"
            pill_c4 = _make_delta_pill(diff_sales, f"귀속월({c_attr_sales_ym}월) {c_cur_sales_val:,}원", inverse=False)
            foot_c4 = f"작년({c_prev_yoy_ym}월 매출시트): {c_yoy_sales_val:,}원"
        elif c_cur_sales_val > 0:
            card4_val = f"{c_cur_sales_val:,}원"
            pill_c4 = _make_neutral_pill(f"귀속월({c_attr_sales_ym}월) 매출시트")
            foot_c4 = f"작년({c_prev_yoy_ym}월) 매출 데이터 없음"
        elif c_yoy_sales_val > 0:
            card4_val = f"{c_yoy_sales_val:,}원"
            pill_c4 = _make_neutral_pill(f"작년({c_prev_yoy_ym}월) 매출시트")
            foot_c4 = f"올해({c_attr_sales_ym}월) 매출 미입력"
        else:
            card4_val = "매출 미입력"
            pill_c4 = _make_neutral_pill(f"{c_attr_sales_ym}월 매출시트 확인")
            foot_c4 = f"출처: 매출관리 시트 ({c_attr_sales_ym}월)"

        card4_html = _render_kpi_box(
            f"전년 대비 매출 ({c_attr_sales_ym}월)",
            f"비교: {c_attr_sales_ym}월 vs {c_prev_yoy_ym}월 (매출시트)",
            card4_val,
            pill_c4,
            foot_c4,
            border_color="#059669",
        )

        if not c_yoy_row.empty:
            y_tot = int(c_yoy_row.iloc[0]["총인건비"])
            diff_yoy = c_total_payout - y_tot
            pct_yoy = (diff_yoy / y_tot * 100) if y_tot > 0 else 0.0
            card5_val = f"{diff_yoy:+,}원 ({pct_yoy:+.1f}%)"
            pill_c5 = _make_delta_pill(diff_yoy, f"이번({c_curr_ym}정산) {c_total_payout:,}원", inverse=True)
            foot_c5 = f"작년({c_yoy_ym}정산 히스토리): {y_tot:,}원"
        else:
            card5_val = "데이터 없음"
            pill_c5 = _make_neutral_pill(f"작년({c_yoy_ym}정산) 기록 없음")
            foot_c5 = f"출처: 급여히스토리 시트 ({c_yoy_ym})"

        card5_html = _render_kpi_box(
            f"전년 대비 인건비 ({c_curr_ym}정산)",
            f"비교: {c_curr_ym}정산 vs {c_yoy_ym}정산 (히스토리)",
            card5_val,
            pill_c5,
            foot_c5,
            border_color="#64748B",
        )

        st.markdown(
            (
                "<style>"
                ".payroll-summary-5grid { display:grid; grid-template-columns:repeat(5, minmax(0, 1fr)); gap:10px; margin:4px 0 14px 0; }"
                "@media (max-width: 1024px) { .payroll-summary-5grid { grid-template-columns:repeat(2, minmax(0, 1fr)); } }"
                "</style>"
                f'<div class="payroll-summary-5grid">{card1_html}{card2_html}{card3_html}{card4_html}{card5_html}</div>'
            ),
            unsafe_allow_html=True,
        )
        st.divider()

    render_section_banner(
        "누적 매출 · 인건비 평균 요약",
        badge="전체 히스토리 기준",
        accent="indigo",
    )

    if df_monthly.empty:
        st.info(
            "ℹ️ 구글 히스토리 시트에 `과거요약` 탭 또는 `YY.MM` 탭(`25.12`, `26.01` 등)이 있으면 자동으로 경영 분석 리포트가 표시됩니다."
        )
    else:
        has_sales = (df_monthly["총매출"] > 0).any()
        valid_sales_df = df_monthly[df_monthly["총매출"] > 0]

        avg_total = int(df_monthly["총인건비"].mean())
        detailed_df = df_monthly[(df_monthly["정규직"] > 0) | (df_monthly["파트타임"] > 0)]
        part_ratio = (
            (detailed_df["파트타임"].sum() / detailed_df["총인건비"].sum() * 100)
            if (not detailed_df.empty and detailed_df["총인건비"].sum() > 0)
            else 0.0
        )

        if has_sales:
            avg_labor_ratio = valid_sales_df["총인건비"].sum() / valid_sales_df["총매출"].sum() * 100
            diff_target = round(avg_labor_ratio - target_labor_pct, 1)
            if diff_target > 0:
                st.warning(
                    f"🚨 **목표 인건비율({target_labor_pct:.1f}%) 초과 경고:** "
                    f"현재 평균 매출 대비 인건비율이 **{avg_labor_ratio:.1f}%**로 목표 기준선보다 **+{diff_target:.1f}%p** 높습니다."
                )
            else:
                st.success(
                    f"✅ **목표 인건비율({target_labor_pct:.1f}%) 이내 양호:** "
                    f"현재 평균 인건비율 **{avg_labor_ratio:.1f}%** (목표 대비 {diff_target:+.1f}%p)"
                )

        k1, k2, k3, k4 = st.columns(4)
        k1.metric(f"월평균 총 인건비 ({len(df_monthly)}개월)", f"{avg_total:,}원")

        if has_sales:
            avg_sales = int(valid_sales_df["총매출"].mean())
            avg_labor_ratio = valid_sales_df["총인건비"].sum() / valid_sales_df["총매출"].sum() * 100
            valid_splh = valid_sales_df[valid_sales_df["시간당매출(SPLH)"] > 0]
            avg_splh = int(valid_splh["시간당매출(SPLH)"].mean()) if not valid_splh.empty else 0

            k2.metric(f"월평균 매출 ({len(valid_sales_df)}개월 기준)", f"{avg_sales:,}원")
            k3.metric(
                f"평균 인건비율 (목표 {target_labor_pct:.1f}%)",
                f"{avg_labor_ratio:.1f}%",
                delta=f"{avg_labor_ratio - target_labor_pct:+.1f}%p (목표 대비)",
                delta_color="inverse",
            )
            k4.metric("파트타임 시간당 매출(SPLH)", f"{avg_splh:,}원/h" if avg_splh > 0 else "상세집계 후 표시")
        else:
            max_row = df_monthly.loc[df_monthly["총인건비"].idxmax()]
            min_row = df_monthly.loc[df_monthly["총인건비"].idxmin()]
            k2.metric(f"최고 지출 월 ({max_row['정산월']})", f"{int(max_row['총인건비']):,}원")
            k3.metric(f"최저 지출 월 ({min_row['정산월']})", f"{int(min_row['총인건비']):,}원")
            k4.metric("파트타임(변동급) 비중", f"{part_ratio:.1f}%" if part_ratio > 0 else "-")

        def _gradient_cell_style(val, positive_is_good: bool = True, thresholds=(5.0, 15.0, 30.0)):
            try:
                num = float(val)
            except (ValueError, TypeError):
                return ""
            if pd.isna(num) or num == 0:
                return "color: #64748B;"

            is_good = (num > 0) if positive_is_good else (num < 0)
            mag = abs(num)
            t1, t2, t3 = thresholds
            if mag < t1:
                lvl = 0
            elif mag < t2:
                lvl = 1
            elif mag < t3:
                lvl = 2
            else:
                lvl = 3

            blue_palette = [
                "color: #3B82F6; background-color: #EFF6FF; font-weight: 600;",
                "color: #2563EB; background-color: #DBEAFE; font-weight: 700;",
                "color: #1D4ED8; background-color: #BFDBFE; font-weight: 700;",
                "color: #1E3A8A; background-color: #93C5FD; font-weight: 800;",
            ]
            red_palette = [
                "color: #EF4444; background-color: #FEF2F2; font-weight: 600;",
                "color: #DC2626; background-color: #FEE2E2; font-weight: 700;",
                "color: #B91C1C; background-color: #FECACA; font-weight: 700;",
                "color: #7F1D1D; background-color: #FCA5A5; font-weight: 800;",
            ]
            return blue_palette[lvl] if is_good else red_palette[lvl]

        def _apply_col_style(styler, fn, cols):
            valid = [c for c in cols if c in styler.data.columns]
            if not valid:
                return styler
            if hasattr(styler, "map"):
                return styler.map(fn, subset=valid)
            return styler.applymap(fn, subset=valid)

        # ======================================================================
        # 1. 월별 매출 · 인건비 상세 내역 (최신순 정렬 + 구간별 그라데이션)
        # ======================================================================
        render_section_banner(
            "1. 월별 매출 · 인건비 상세 내역",
            badge="최신순",
            subtitle="파란색(긍정: 인건비 절감 · 목표 이내) / 빨간색(부정: 인건비 증가 · 목표 초과) — 폭이 클수록 진함",
            accent="blue",
        )
        df_monthly_disp = df_monthly.copy()
        df_monthly_disp["전월대비인건비증감"] = df_monthly_disp["총인건비"].diff().fillna(0).astype(int)
        df_monthly_disp = df_monthly_disp.sort_values("정산월", ascending=False).reset_index(drop=True)

        if has_sales:
            disp_cols = [
                "정산월", "총매출", "정규직", "파트타임", "총인건비",
                "전월대비인건비증감", "인건비율(%)", "시간당매출(SPLH)"
            ]
        else:
            disp_cols = ["정산월", "정규직", "파트타임", "총인건비", "전월대비인건비증감"]

        styler_monthly = df_monthly_disp[disp_cols].style
        styler_monthly = _apply_col_style(
            styler_monthly,
            lambda v: _gradient_cell_style(v, positive_is_good=False, thresholds=(1_000_000, 2_500_000, 5_000_000)),
            ["전월대비인건비증감"],
        )
        if has_sales:
            styler_monthly = _apply_col_style(
                styler_monthly,
                lambda v: (
                    "color: #64748B;"
                    if (pd.isna(v) or float(v) <= 0)
                    else _gradient_cell_style(float(v) - target_labor_pct, positive_is_good=False, thresholds=(2.0, 5.0, 10.0))
                ),
                ["인건비율(%)"],
            )

        st.dataframe(
            styler_monthly,
            width="stretch",
            hide_index=True,
            column_config={
                "총매출": st.column_config.NumberColumn("총 매출", format="%,d"),
                "정규직": st.column_config.NumberColumn("정규직(상세)", format="%,d"),
                "파트타임": st.column_config.NumberColumn("파트타임(상세)", format="%,d"),
                "총인건비": st.column_config.NumberColumn("총 인건비", format="%,d"),
                "전월대비인건비증감": st.column_config.NumberColumn("전월 대비 증감", format="%+,d"),
                "인건비율(%)": st.column_config.NumberColumn("인건비율", format="%.1f%%"),
                "시간당매출(SPLH)": st.column_config.NumberColumn("시간당 매출", format="%,d원"),
            },
        )

        # ======================================================================
        # 2. 전년 동월 대비(YoY) 매출 · 인건비 증감 현황 (최신순 + 그라데이션)
        # ======================================================================
        df_monthly_calc = df_monthly.copy()
        df_monthly_calc["월번호"] = df_monthly_calc["정산월"].str.split(".").str[1]

        yoy_records = []
        for idx, r in df_monthly_calc.iterrows():
            prev_year_ym = f"{int(r['정산월'][:2]) - 1:02d}.{r['월번호']}"
            match_prev_yr = df_monthly_calc[df_monthly_calc["정산월"] == prev_year_ym]
            if not match_prev_yr.empty:
                pr = match_prev_yr.iloc[0]
                diff_labor = int(r["총인건비"] - pr["총인건비"])
                pct_labor = (diff_labor / pr["총인건비"] * 100) if pr["총인건비"] > 0 else 0.0
                diff_sales = int(r["총매출"] - pr["총매출"]) if (r["총매출"] > 0 and pr["총매출"] > 0) else 0
                pct_sales = (diff_sales / pr["총매출"] * 100) if (r["총매출"] > 0 and pr["총매출"] > 0) else 0.0
                diff_ratio = round(r["인건비율(%)"] - pr["인건비율(%)"], 1) if (r["총매출"] > 0 and pr["총매출"] > 0) else 0.0
                yoy_records.append({
                    "_sort_ym": r["정산월"],
                    "비교월": f"{prev_year_ym} → {r['정산월']}",
                    "작년매출": int(pr["총매출"]),
                    "올해매출": int(r["총매출"]),
                    "매출증감률(%)": round(pct_sales, 1),
                    "작년인건비": int(pr["총인건비"]),
                    "올해인건비": int(r["총인건비"]),
                    "인건비증감액": diff_labor,
                    "인건비증감률(%)": round(pct_labor, 1),
                    "인건비율변화(%p)": diff_ratio,
                })

        if yoy_records:
            render_section_banner(
                "2. 전년 동월 대비(YoY) 매출 · 인건비 증감 현황",
                badge="최신순",
                subtitle="파란색(긍정: 매출 증가 · 인건비/비율 감소) / 빨간색(부정: 매출 감소 · 인건비/비율 증가)",
                accent="indigo",
            )
            df_yoy = (
                pd.DataFrame(yoy_records)
                .sort_values("_sort_ym", ascending=False)
                .drop(columns=["_sort_ym"])
                .reset_index(drop=True)
            )
            styler_yoy = df_yoy.style
            styler_yoy = _apply_col_style(
                styler_yoy,
                lambda v: _gradient_cell_style(v, positive_is_good=True, thresholds=(5.0, 15.0, 30.0)),
                ["매출증감률(%)"],
            )
            styler_yoy = _apply_col_style(
                styler_yoy,
                lambda v: _gradient_cell_style(v, positive_is_good=False, thresholds=(1_000_000, 3_000_000, 5_000_000)),
                ["인건비증감액"],
            )
            styler_yoy = _apply_col_style(
                styler_yoy,
                lambda v: _gradient_cell_style(v, positive_is_good=False, thresholds=(5.0, 15.0, 30.0)),
                ["인건비증감률(%)"],
            )
            styler_yoy = _apply_col_style(
                styler_yoy,
                lambda v: _gradient_cell_style(v, positive_is_good=False, thresholds=(2.0, 5.0, 10.0)),
                ["인건비율변화(%p)"],
            )

            st.dataframe(
                styler_yoy,
                width="stretch",
                hide_index=True,
                column_config={
                    "작년매출": st.column_config.NumberColumn("작년 매출", format="%,d"),
                    "올해매출": st.column_config.NumberColumn("올해 매출", format="%,d"),
                    "매출증감률(%)": st.column_config.NumberColumn("매출 증감률", format="%+.1f%%"),
                    "작년인건비": st.column_config.NumberColumn("작년 인건비", format="%,d"),
                    "올해인건비": st.column_config.NumberColumn("올해 인건비", format="%,d"),
                    "인건비증감액": st.column_config.NumberColumn("인건비 증감액", format="%+,d"),
                    "인건비증감률(%)": st.column_config.NumberColumn("인건비 증감률", format="%+.1f%%"),
                    "인건비율변화(%p)": st.column_config.NumberColumn("인건비율 변화", format="%+.1f%%p"),
                },
            )

        # ======================================================================
        # 3. 월별 매출 · 인건비 및 인건비율 추이 (차트)
        # ======================================================================
        sec_chart_num = "3" if yoy_records else "2"
        render_section_banner(
            f"{sec_chart_num}. 월별 매출 · 인건비 및 인건비율 추이",
            badge="차트",
            accent="emerald",
        )
        if has_sales:
            ch1, ch2 = st.columns(2)
            with ch1:
                with st.container(border=True):
                    st.caption("월별 총매출 vs 총인건비 추이")
                    st.bar_chart(valid_sales_df.set_index("정산월")[["총매출", "총인건비"]], height=300)
            with ch2:
                with st.container(border=True):
                    st.caption("매출 대비 인건비율 추이 (%)")
                    st.line_chart(valid_sales_df.set_index("정산월")[["인건비율(%)"]], height=300)
        else:
            with st.container(border=True):
                st.bar_chart(df_monthly.set_index("정산월")[["총인건비"]], height=320)

        if not df_staff.empty:
            sec_staff_num = "4" if yoy_records else "3"
            render_section_banner(
                f"{sec_staff_num}. 직원별 누적 근무시간 · 급여 요약",
                badge="상세 내역 기준",
                accent="slate",
            )

            f_col1, _ = st.columns([1, 3])
            with f_col1:
                years = sorted(list(set(["전체"] + [f"20{m[:2]}년" for m in df_staff["정산월"].unique()])))
                sel_year = st.selectbox("조회 연도", years, index=0)

            df_filtered = df_staff.copy()
            if sel_year != "전체":
                yy_prefix = sel_year[2:4] + "."
                df_filtered = df_filtered[df_filtered["정산월"].str.startswith(yy_prefix)]

            if not df_filtered.empty:
                summary_list = []
                for (gubun, emp_name), grp in df_filtered.groupby(["구분", "이름"]):
                    months_cnt = grp["정산월"].nunique()
                    total_mins = grp["근무분"].sum()
                    latest_wage = grp.sort_values("정산월").iloc[-1]["시급"]
                    total_gross = grp["총급여"].sum()
                    total_net = grp["최종급여"].sum()
                    summary_list.append({
                        "구분": gubun,
                        "이름": emp_name,
                        "근무개월수": f"{months_cnt}개월",
                        "최신시급": int(latest_wage),
                        "누적근무시간": minutes_to_hhmm(total_mins) if gubun == "파트타임" else "-",
                        "누적세전급여": int(total_gross),
                        "누적실수령액": int(total_net),
                        "누적원천세": int(total_gross - total_net),
                    })

                df_emp_summary = pd.DataFrame(summary_list).sort_values(["구분", "누적실수령액"], ascending=[True, False])
                st.dataframe(
                    df_emp_summary,
                    width="stretch",
                    hide_index=True,
                    column_config={
                        "최신시급": st.column_config.NumberColumn("최신시급", format="%,d"),
                        "누적세전급여": st.column_config.NumberColumn("누적 세전급여", format="%,d"),
                        "누적실수령액": st.column_config.NumberColumn("누적 실수령액", format="%,d"),
                        "누적원천세": st.column_config.NumberColumn("누적 공제세액", format="%,d"),
                    },
                )


if tab_trend.open:
    with tab_trend:
        _render_payroll_trend_tab()
