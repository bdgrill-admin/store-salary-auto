"""
================================================================================
[파일명] views/staff.py
[역할] 관리자/매니저 전용 '직원 · 시급/계좌 · 보건증 만료 관리 및 전자 근로계약서 발급' 페이지
================================================================================
"""

import re
import json
import datetime
from urllib.parse import urlencode
import requests
import pandas as pd
import streamlit as st
from store_registry import (
    load_all_stores,
    load_store_settings,
    get_cached_spreadsheet,
    get_db_cache_version,
    bump_db_cache_version,
    col_index_to_letter,
    kst_today,
    dispatch_telegram_alert,
)
from staff_alimtalk_utils import (
    build_brand_contract_url,
    enqueue_contract_completed_notify,
    enqueue_contract_request_notify,
    enqueue_health_cert_notify,
    is_valid_staff_phone,
    load_staff_phone_map,
    normalize_staff_phone,
    resolve_staff_phone,
)
from ui_styles import apply_base_theme, render_section_banner, render_page_header, render_auth_gate

STORES = load_all_stores()

PART_COLS = ["입사일자", "퇴사일자", "이름", "실근무자", "주민번호", "은행명", "계좌번호", "시급", "상태", "메모", "이메일", "텔레그램ID", "보건증만료일", "연락처"]
REG_COLS = ["입사일자", "퇴사일자", "이름", "실근무자", "주민번호", "은행명", "계좌번호", "계약급여", "제세금", "계산급여", "상태", "메모", "이메일", "텔레그램ID", "보건증만료일", "연락처"]

BANK_OPTIONS = [
    "KB국민", "신한은행", "우리은행", "하나은행", "NH농협", "IBK기업은행",
    "카카오뱅크", "토스뱅크", "케이뱅크", "새마을금고", "신협", "우체국",
    "SC제일은행", "부산은행", "대구은행(iM뱅크)", "광주은행", "전북은행", "경남은행", "수협은행",
]

BANK_ALIAS_MAP = {
    "국민": "KB국민", "국민은행": "KB국민", "신한": "신한은행", "우리": "우리은행",
    "하나": "하나은행", "농협": "NH농협", "농협은행": "NH농협", "기업": "IBK기업은행",
    "기업은행": "IBK기업은행", "카카오": "카카오뱅크", "토스": "토스뱅크", "케이": "케이뱅크",
}

apply_base_theme(max_width=1360)
st.markdown(
    """
    <style>
    .step1-highlight {
        background-color: #FFFBEB;
        border: 2px solid #F59E0B;
        border-radius: 10px;
        padding: 14px 18px;
        margin-bottom: 12px;
    }
    .step1-title {
        font-size: 1.04rem;
        font-weight: 800;
        color: #B45309;
        margin-bottom: 4px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def clean_int(val):
    if pd.isna(val) or val is None or str(val).strip() == "":
        return 0
    digits = re.sub(r"[^\d.-]", "", str(val))
    try:
        return int(round(float(digits)))
    except ValueError:
        return 0


def normalize_bank_name(bank_str: str) -> str:
    b = str(bank_str).strip()
    if not b:
        return ""
    return BANK_ALIAS_MAP.get(b, b)


def format_ssn(ssn_str):
    digits = re.sub(r"\D", "", str(ssn_str).strip())
    if len(digits) == 13:
        return f"{digits[:6]}-{digits[6:]}"
    return str(ssn_str).strip()


def _ssn_digits(ssn_str) -> str:
    d = re.sub(r"\D", "", str(ssn_str or "").strip())
    return d if len(d) == 13 else ""


def _compose_rehire_memo(prev_join: str, prev_retire: str, prev_memo: str, new_memo: str) -> str:
    """재입사 복귀 시 기존 입·퇴사 이력을 메모에 보존합니다 ('퇴사' 포함·5자 초과로 별칭 오인 방지)."""
    pj = str(prev_join or "").strip()
    pr = str(prev_retire or "").strip()
    pm = str(prev_memo or "").strip()
    nm = str(new_memo or "").strip()
    if pm.strip() == "퇴사":
        pm = ""
    span = f"{pj}~{pr}".strip("~") if (pj or pr) else "과거근무"
    tag = f"[이전근무: {span} 퇴사]"
    parts = []
    if tag not in pm and tag not in nm:
        parts.append(tag)
    if pm and pm != nm:
        parts.append(pm)
    if nm:
        parts.append(nm)
    return " ".join(parts).strip()


@st.cache_data(ttl=120, show_spinner="직원 명부를 불러오는 중...")
def load_staff_sheets(db_id: str, cache_ver: int = 0):
    _ = cache_ver
    db_ss = get_cached_spreadsheet(db_id)

    raw_map = {"파트타임": [], "정규직": []}
    try:
        res = db_ss.values_batch_get(["'파트타임'!A:Z", "'정규직'!A:Z"])
        vrs = res.get("valueRanges", [])
        if len(vrs) >= 1:
            raw_map["파트타임"] = vrs[0].get("values", [])
        if len(vrs) >= 2:
            raw_map["정규직"] = vrs[1].get("values", [])
    except Exception:
        titles = [s.title.strip() for s in db_ss.worksheets()]
        for t in ("파트타임", "정규직"):
            if t in titles:
                raw_map[t] = db_ss.worksheet(t).get_all_values()

    def parse_tab(rows: list, expected_cols: list, is_reg: bool = False):
        out = []
        if len(rows) >= 2:
            headers = [c.strip() for c in rows[0]]
            for row_idx, r in enumerate(rows[1:], start=2):
                d = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
                if not d.get("이름"):
                    continue
                if is_reg:
                    c_pay = clean_int(d.get("계약급여", 0))
                    old_net = clean_int(d.get("계산급여", 0)) or clean_int(d.get("최종급여", 0))
                    tax_v = clean_int(d.get("제세금", 0))
                    if tax_v == 0 and c_pay > 0 and 0 < old_net < c_pay:
                        tax_v = c_pay - old_net
                    calc_v = c_pay - tax_v if c_pay > 0 else old_net
                    d["계약급여"] = str(c_pay) if c_pay > 0 else ""
                    d["제세금"] = str(tax_v) if tax_v > 0 else "0"
                    d["계산급여"] = str(calc_v) if calc_v > 0 else ""
                d["_sheet_row"] = row_idx
                out.append(d)
        df = pd.DataFrame(out)
        for col in expected_cols:
            if col not in df.columns:
                df[col] = "재직" if col == "상태" else ""
        if "_sheet_row" not in df.columns:
            df["_sheet_row"] = pd.Series(dtype="int64")
        if "상태" in df.columns:
            df["상태"] = df["상태"].apply(lambda x: x if str(x).strip() in ["재직", "퇴사"] else "재직")
        if "은행명" in df.columns:
            df["은행명"] = df["은행명"].apply(normalize_bank_name)
        if "연락처" in df.columns:
            df["연락처"] = df["연락처"].apply(lambda x: normalize_staff_phone(x)[1] if str(x or "").strip() else "")
        return df[expected_cols + ["_sheet_row"]].copy()

    df_part = parse_tab(raw_map["파트타임"], PART_COLS, is_reg=False)
    df_reg = parse_tab(raw_map["정규직"], REG_COLS, is_reg=True)
    return df_part, df_reg


def notify_new_part_staff(emp_name: str, join_date_str: str, wage: int, memo: str, app_cfg: dict, store_key: str, real_name: str = ""):
    """신규 파트타임 직원 등록 시 설정된 수신 대상(대표/매니저/모두)에게 텔레그램 알림을 전송합니다."""
    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    real_line = f"\n• 실근무자: {real_name}" if real_name and real_name != emp_name else ""
    memo_line = f"\n• 메모: {memo}" if memo else ""
    msg = (
        f"🆕 [{store_title} 신규 파트타임 등록 알림]\n"
        f"• 성명(예금주): {emp_name}{real_line}\n"
        f"• 입사일자: {join_date_str}\n"
        f"• 책정 시급: {wage:,}원{memo_line}"
    )
    dispatch_telegram_alert(app_cfg, "tg_target_wage_change", msg, default_target="대표")


def notify_part_wage_changes(df_old: pd.DataFrame, df_new: pd.DataFrame, app_cfg: dict, store_key: str):
    """파트타임 명부 저장 시 시급이 변경된 직원이 있으면 설정된 수신 대상에게 텔레그램 알림을 전송합니다."""
    old_wage_map = {}
    for _, r in df_old.iterrows():
        nm = str(r.get("이름", "")).strip()
        if nm:
            old_wage_map[nm] = clean_int(r.get("시급", 0))

    changes = []
    for _, r in df_new.iterrows():
        nm = str(r.get("이름", "")).strip()
        if not nm or nm not in old_wage_map:
            continue
        new_w = clean_int(r.get("시급", 0))
        old_w = old_wage_map[nm]
        if new_w != old_w and new_w > 0:
            diff = new_w - old_w
            changes.append(f"• {nm}: {old_w:,}원 ➔ {new_w:,}원 ({diff:+,}원)")

    if not changes:
        return

    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    msg = f"💵 [{store_title} 파트타임 시급 변경 알림]\n" + "\n".join(changes)
    dispatch_telegram_alert(app_cfg, "tg_target_wage_change", msg, default_target="대표")


def send_contract_link_via_webapp(to_email: str, emp_name: str, sign_url: str, app_cfg: dict):
    webapp_url = app_cfg.get("drive_webapp_url", "").strip()
    store_title = app_cfg.get("store_title", "분당그릴").strip() or "분당그릴"
    if not webapp_url or not to_email or "@" not in to_email:
        return False, "이메일 주소 또는 웹앱 URL 미설정"
    payload = {
        "action": "send_email",
        "secretKey": str(app_cfg.get("payment_webhook_secret", "") or "").strip(),
        "toEmail": to_email.strip(),
        "subject": f"[{store_title}] {emp_name}님 전자 근로계약서 서명 요청 안내",
        "body": (
            f"안녕하세요, {emp_name}님. {store_title}입니다.\n\n"
            f"아래 전용 링크를 눌러 스마트폰 또는 PC에서 근로계약서 내용을 확인하시고 전자서명을 완료해 주세요.\n\n"
            f"▶ 서명 링크: {sign_url}\n\n"
            f"감사합니다.\n{store_title} 드림"
        ),
    }
    try:
        res = requests.post(
            webapp_url,
            data=json.dumps(payload),
            headers={"Content-Type": "text/plain; charset=utf-8"},
            allow_redirects=True,
            timeout=20,
        )
        rj = res.json()
        return (True, "이메일 발송 완료") if rj.get("ok") else (False, rj.get("error", "발송 실패"))
    except Exception as e:
        return False, str(e)


def notify_single_part_wage_change(emp_name: str, old_w: int, new_w: int, app_cfg: dict, store_key: str):
    """단건 수정 시 파트타임 시급이 변경된 경우 텔레그램 알림을 전송합니다."""
    if not emp_name or new_w <= 0 or new_w == old_w:
        return
    diff = new_w - old_w
    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    msg = f"💵 [{store_title} 파트타임 시급 변경 알림]\n• {emp_name}: {old_w:,}원 ➔ {new_w:,}원 ({diff:+,}원)"
    dispatch_telegram_alert(app_cfg, "tg_target_wage_change", msg, default_target="대표")


def _ensure_tab_headers(ws, expected_cols: list) -> list:
    headers = [c.strip() for c in ws.row_values(1)]
    if not headers:
        headers = list(expected_cols)
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
        return headers
    missing = [c for c in expected_cols if c not in headers]
    if missing:
        headers = headers + missing
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
    return headers


def update_single_staff_row(
    db_id: str,
    tab_name: str,
    expected_cols: list,
    sheet_row: int,
    updated_dict: dict,
    expected_name: str = "",
    expected_join_date: str = "",
    expected_status: str = "",
):
    """직원 1명의 행만 구글 시트에 즉시 반영합니다 (행 밀림·동명이인 구분 검증 포함, 전체 덮어쓰기 없음)."""
    db_ss = get_cached_spreadsheet(db_id)
    ws = db_ss.worksheet(tab_name)
    headers = _ensure_tab_headers(ws, expected_cols)
    all_rows = ws.get_all_values()
    name_idx = headers.index("이름") if "이름" in headers else None
    join_idx = headers.index("입사일자") if "입사일자" in headers else None
    status_idx = headers.index("상태") if "상태" in headers else None

    target_row = sheet_row
    cur_vals = all_rows[target_row - 1] if 2 <= target_row <= len(all_rows) else []
    if expected_name and name_idx is not None:
        cur_nm = cur_vals[name_idx].strip() if len(cur_vals) > name_idx else ""
        if cur_nm != expected_name.strip():
            matches = [
                (idx, r)
                for idx, r in enumerate(all_rows[1:], start=2)
                if len(r) > name_idx and r[name_idx].strip() == expected_name.strip()
            ]
            if len(matches) > 1 and (expected_join_date or expected_status):
                narrowed = []
                for idx, r in matches:
                    r_join = r[join_idx].strip() if (join_idx is not None and len(r) > join_idx) else ""
                    r_stat = r[status_idx].strip() if (status_idx is not None and len(r) > status_idx) else "재직"
                    if (not expected_join_date or r_join == expected_join_date.strip()) and (
                        not expected_status or r_stat == expected_status.strip()
                    ):
                        narrowed.append((idx, r))
                if len(narrowed) == 1:
                    matches = narrowed
            if len(matches) != 1:
                raise RuntimeError(
                    f"'{expected_name}' 직원의 시트 위치가 변경되었거나 동명이인이 존재합니다. 새로고침 후 다시 수정해 주세요."
                )
            target_row, cur_vals = matches[0]

    row_out = []
    for idx, h in enumerate(headers):
        if h in updated_dict:
            row_out.append(str(updated_dict[h]))
        else:
            row_out.append(cur_vals[idx] if idx < len(cur_vals) else "")
    ws.update(range_name=f"A{target_row}", values=[row_out], value_input_option="RAW")
    bump_db_cache_version(db_id)


def append_single_staff_row(db_id: str, tab_name: str, expected_cols: list, new_dict: dict):
    """신규 직원 1명의 행만 구글 시트 하단에 추가합니다."""
    db_ss = get_cached_spreadsheet(db_id)
    ws = db_ss.worksheet(tab_name)
    headers = _ensure_tab_headers(ws, expected_cols)
    row_out = [str(new_dict.get(h, "")) for h in headers]
    ws.append_row(row_out, value_input_option="RAW")
    bump_db_cache_version(db_id)


def _safe_write_staff_ws(ws, rows: list[list]):
    """ws.clear() 선행 삭제 없이 A1 덮어쓰기 후 잔여 행만 안전하게 제거합니다."""
    old_row_cnt = len(ws.get_all_values())
    max_cols = max((len(r) for r in rows), default=1)
    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    new_row_cnt = len(rows)
    if old_row_cnt > new_row_cnt:
        end_col = col_index_to_letter(max(max_cols, ws.col_count))
        ws.batch_clear([f"A{new_row_cnt + 1}:{end_col}{old_row_cnt}"])


def save_staff_tabs(db_id: str, df_part_edited: pd.DataFrame, df_reg_edited: pd.DataFrame):
    db_ss = get_cached_spreadsheet(db_id)

    p_ws = db_ss.worksheet("파트타임")
    for c in PART_COLS:
        if c not in df_part_edited.columns:
            df_part_edited[c] = "재직" if c == "상태" else ""
    clean_p = df_part_edited[PART_COLS].copy()
    clean_p["은행명"] = clean_p["은행명"].apply(normalize_bank_name)
    clean_p["시급"] = clean_p["시급"].apply(lambda x: str(clean_int(x)) if clean_int(x) > 0 else "")
    clean_p["주민번호"] = clean_p["주민번호"].apply(format_ssn)
    clean_p["연락처"] = clean_p["연락처"].apply(lambda x: normalize_staff_phone(x)[1] if str(x or "").strip() else "")
    clean_p["상태"] = clean_p["상태"].apply(lambda x: x if str(x).strip() in ["재직", "퇴사"] else "재직")
    clean_p = clean_p.fillna("").astype(str)
    clean_p = clean_p[clean_p["이름"].str.strip() != ""]
    _safe_write_staff_ws(p_ws, [PART_COLS] + clean_p.values.tolist())

    r_ws = db_ss.worksheet("정규직")
    for c in REG_COLS:
        if c not in df_reg_edited.columns:
            df_reg_edited[c] = "재직" if c == "상태" else ""
    clean_r = df_reg_edited[REG_COLS].copy()
    clean_r["은행명"] = clean_r["은행명"].apply(normalize_bank_name)

    c_vals, t_vals, calc_vals = [], [], []
    for _, row in clean_r.iterrows():
        c_val = clean_int(row.get("계약급여", 0))
        t_val = clean_int(row.get("제세금", 0))
        calc_val = max(0, c_val - t_val)
        c_vals.append(str(c_val) if c_val > 0 else "")
        t_vals.append(str(t_val))
        calc_vals.append(str(calc_val) if calc_val > 0 else "")
    clean_r["계약급여"] = c_vals
    clean_r["제세금"] = t_vals
    clean_r["계산급여"] = calc_vals

    clean_r["주민번호"] = clean_r["주민번호"].apply(format_ssn)
    clean_r["연락처"] = clean_r["연락처"].apply(lambda x: normalize_staff_phone(x)[1] if str(x or "").strip() else "")
    clean_r["상태"] = clean_r["상태"].apply(lambda x: x if str(x).strip() in ["재직", "퇴사"] else "재직")
    clean_r = clean_r.fillna("").astype(str)
    clean_r = clean_r[clean_r["이름"].str.strip() != ""]
    _safe_write_staff_ws(r_ws, [REG_COLS] + clean_r.values.tolist())
    bump_db_cache_version(db_id)


def _refresh_staff_store():
    cur_s = st.session_state.get("staff_store_sel")
    if cur_s in STORES:
        bump_db_cache_version(STORES[cur_s]["db_id"], clear_settings=True)
    else:
        for _cfg in STORES.values():
            bump_db_cache_version(_cfg["db_id"], clear_settings=True)


selected_store = render_page_header(
    "직원관리",
    list(STORES.keys()),
    store_key="staff_store_sel",
    refresh_key="staff_refresh_btn",
    header_key="page_top_hdr_staff",
    on_refresh=_refresh_staff_store,
)

store_cfg = STORES[selected_store]
app_cfg = load_store_settings(store_cfg["db_id"], selected_store)
active_admin_pwd = str(app_cfg.get("admin_password", "0524")).strip()
active_mgr_pin = str(app_cfg.get("manager_pin") or store_cfg.get("manager_pin") or "0524").strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()

if not render_auth_gate(
    store_title=store_title,
    description="직원 명부 및 시급·계좌 관리를 위해 비밀번호를 입력하세요.",
    admin_password=active_admin_pwd,
    form_key=f"staff_pin_form_{selected_store}",
    allow_manager=True,
    manager_pin=active_mgr_pin,
):
    st.stop()

df_part, df_reg = load_staff_sheets(
    store_cfg["db_id"], cache_ver=get_db_cache_version(store_cfg["db_id"])
)
staff_phone_map = load_staff_phone_map(store_cfg["db_id"])

st.caption("Step 1. 신규 직원은 하단 4번 전자 근로계약서에서 [이름+휴대폰+시급]만 입력해 바로 카톡 발송하거나, 명부에 먼저 등록한 뒤 발송할 수 있습니다.")

today_dt = kst_today()
try:
    alert_threshold_days = max(1, int(float(app_cfg.get("health_alert_days", "30") or 30)))
except Exception:
    alert_threshold_days = 30
health_alerts = []
health_alert_targets = []
health_missing = []

for gubun_label, df_chk in [("파트타임", df_part), ("정규직", df_reg)]:
    if df_chk.empty:
        continue
    for _, r in df_chk.iterrows():
        nm = str(r.get("이름", "")).strip()
        act_nm = str(r.get("실근무자", "")).strip()
        st_val = str(r.get("상태", "재직")).strip()
        exp_str = str(r.get("보건증만료일", "")).strip()
        if not nm or st_val == "퇴사":
            continue
        disp_nm = f"{act_nm} (예금주: {nm})" if (act_nm and act_nm != nm) else nm
        real_worker_nm = act_nm or nm
        emp_ph = resolve_staff_phone(real_worker_nm, str(r.get("연락처", "")), staff_phone_map) or resolve_staff_phone(nm, "", staff_phone_map)
        if not exp_str:
            health_missing.append(f"❔ **[{gubun_label}] {disp_nm}** 님: 보건증 만료일 **미등록**")
            continue
        try:
            exp_dt = datetime.date.fromisoformat(exp_str[:10])
            d_left = (exp_dt - today_dt).days
            if d_left < 0:
                health_alerts.append(f"🚨 **[{gubun_label}] {disp_nm}** 님: 보건증 유효기간이 **{abs(d_left)}일 경과**했습니다! (만료일: `{exp_str}`)")
                health_alert_targets.append({
                    "gubun": gubun_label,
                    "name": real_worker_nm,
                    "disp_name": disp_nm,
                    "expiry": exp_str[:10],
                    "days_left": d_left,
                    "phone": emp_ph,
                })
            elif d_left <= alert_threshold_days:
                health_alerts.append(f"⚠️ **[{gubun_label}] {disp_nm}** 님: 보건증 만료 **D-{d_left}** 입니다. 갱신을 안내해 주세요. (만료일: `{exp_str}`)")
                health_alert_targets.append({
                    "gubun": gubun_label,
                    "name": real_worker_nm,
                    "disp_name": disp_nm,
                    "expiry": exp_str[:10],
                    "days_left": d_left,
                    "phone": emp_ph,
                })
        except Exception:
            health_missing.append(f"❔ **[{gubun_label}] {disp_nm}** 님: 보건증 만료일 형식 확인 필요 (`{exp_str}`)")


@st.dialog("보건증 갱신 카카오 알림톡 발송")
def _open_health_notify_dialog(targets: list[dict], target_db_id: str, target_store: str, cfg: dict):
    st.caption("만료 임박·경과 직원 본인 휴대폰으로 보건증 갱신 안내 알림톡(문자 자동대체)을 즉시 발송합니다.")
    phone_inputs: dict[int, str] = {}
    checked_map: dict[int, bool] = {}
    for idx, t in enumerate(targets):
        d_lbl = f"{abs(t['days_left'])}일 경과" if t["days_left"] < 0 else f"D-{t['days_left']}"
        c_chk, c_ph = st.columns([1.45, 1.25], vertical_alignment="center")
        with c_chk:
            checked_map[idx] = st.checkbox(
                f"[{t['gubun']}] {t['name']} (만료 {t['expiry']} · {d_lbl})",
                value=bool(t["phone"]),
                key=f"dlg_hlth_chk_{idx}",
            )
        with c_ph:
            phone_inputs[idx] = st.text_input(
                "휴대폰 번호",
                value=t["phone"],
                placeholder="010-1234-5678",
                label_visibility="collapsed",
                key=f"dlg_hlth_ph_{idx}",
            )
    b1, b2 = st.columns(2)
    with b1:
        if st.button("선택 직원 카톡 발송", type="primary", width="stretch", key="dlg_hlth_send"):
            ok_cnt, fail_notes = 0, []
            for idx, t in enumerate(targets):
                if not checked_map.get(idx):
                    continue
                ph_val = phone_inputs.get(idx, "").strip()
                if not is_valid_staff_phone(ph_val):
                    fail_notes.append(f"{t['name']}(번호미입력)")
                    continue
                ok, msg = enqueue_health_cert_notify(
                    db_id=target_db_id,
                    store_name=target_store,
                    emp_name=t["name"],
                    to_phone=ph_val,
                    expiry_date=t["expiry"],
                    days_left=int(t["days_left"]),
                    app_cfg=cfg,
                )
                if ok:
                    ok_cnt += 1
                else:
                    fail_notes.append(f"{t['name']}({msg})")
            note_tail = f" / 미발송: {', '.join(fail_notes)}" if fail_notes else ""
            st.session_state["staff_saved_banner"] = f"🏥 보건증 갱신 안내 {ok_cnt}명 발송 요청 완료!{note_tail}"
            st.rerun()
    with b2:
        if st.button("닫기", width="stretch", key="dlg_hlth_close"):
            st.rerun()


if health_alerts or health_missing:
    with st.container(border=True):
        al_c1, al_c2 = st.columns([3.0, 1.2], vertical_alignment="center")
        with al_c1:
            if health_alerts:
                st.error(f"🏥 **보건증 갱신/만료 확인이 필요한 재직 직원이 {len(health_alerts)}명 있습니다!**")
                for ha in health_alerts:
                    st.markdown(f"- {ha}")
            if health_missing:
                st.warning(f"보건증 만료일 **미등록 · 형식 확인 필요** 재직 직원: **{len(health_missing)}명**")
                for hm in health_missing:
                    st.markdown(f"- {hm}")
        with al_c2:
            if health_alert_targets:
                if st.button("💬 본인 카톡으로 갱신 안내 발송", type="primary", width="stretch", key=f"btn_hlth_kakao_{selected_store}"):
                    _open_health_notify_dialog(health_alert_targets, store_cfg["db_id"], selected_store, app_cfg)
            if health_alerts and st.button("📲 텔레그램으로 갱신 명단 알림 전송", width="stretch"):
                bot_token = app_cfg.get("telegram_bot_token", "").strip()
                owner_id = app_cfg.get("telegram_chat_id", "").strip()
                mgr_id = app_cfg.get("manager_telegram_chat_id", "").strip()
                store_title = app_cfg.get("store_title", selected_store)
                if bot_token and (owner_id or mgr_id):
                    clean_lines = [re.sub(r"[*`]", "", x) for x in health_alerts]
                    msg = f"🏥 [{store_title} 보건증 갱신 알림]\n\n" + "\n".join(clean_lines)
                    dispatch_telegram_alert(app_cfg, "tg_target_health", msg, default_target="모두")
                    st.toast("설정된 수신 대상에게 보건증 갱신 알림을 전송했습니다!")
                else:
                    st.warning("환경설정에서 텔레그램 토큰과 채팅 ID를 확인해 주세요.")

if st.session_state.get("staff_saved_banner"):
    st.success(st.session_state["staff_saved_banner"])
    st.session_state["staff_saved_banner"] = ""

sel_ver = st.session_state.setdefault("staff_sel_ver", 0)


def _norm_date_text(s: str) -> str:
    t = str(s).strip()
    digits = re.sub(r"\D", "", t)
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return t


# ==============================================================================
# 1. 파트타임 직원 명부
# ==============================================================================
p_hdr1, p_hdr2 = st.columns([3.2, 1.0], vertical_alignment="center")
with p_hdr1:
    render_section_banner(
        "1. 파트타임 직원 명부",
        badge="시급제",
        subtitle="수정할 직원의 왼쪽 체크박스를 클릭하면 하단 3번 영역이 수정 모드로 전환됩니다",
        accent="blue",
    )
with p_hdr2:
    part_only_active = st.checkbox("재직자만 보기", value=True, key=f"part_active_only_{selected_store}")

df_part_view = df_part[df_part["상태"] != "퇴사"].copy() if (part_only_active and not df_part.empty) else df_part.copy()
df_part_view = df_part_view.reset_index(drop=True)

sel_part_row = None
if df_part_view.empty:
    st.info("표시할 파트타임 직원이 없습니다.")
else:
    p_disp = df_part_view[PART_COLS].copy()
    p_disp["시급"] = p_disp["시급"].apply(lambda x: f"{clean_int(x):,}원" if clean_int(x) > 0 else "")
    p_grid_key = f"part_grid_{selected_store}_{'act' if part_only_active else 'all'}_{sel_ver}"
    p_height = max(180, min(len(p_disp) * 32 + 42, 360))
    p_evt = st.dataframe(
        p_disp,
        use_container_width=True,
        hide_index=True,
        row_height=30,
        height=p_height,
        on_select="rerun",
        selection_mode="single-row",
        key=p_grid_key,
    )
    p_sel_rows = p_evt.selection.rows if p_evt and p_evt.selection else []
    if p_sel_rows:
        sel_part_row = df_part_view.iloc[p_sel_rows[0]].to_dict()

# ==============================================================================
# 2. 정규직 직원 명부
# ==============================================================================
r_hdr1, r_hdr2 = st.columns([3.2, 1.0], vertical_alignment="center")
with r_hdr1:
    render_section_banner(
        "2. 정규직 직원 명부",
        badge="월급제",
        subtitle="수정할 직원의 왼쪽 체크박스를 클릭하면 하단 3번 영역이 수정 모드로 전환됩니다",
        accent="indigo",
    )
with r_hdr2:
    reg_only_active = st.checkbox("재직자만 보기", value=True, key=f"reg_active_only_{selected_store}")

df_reg_view = df_reg[df_reg["상태"] != "퇴사"].copy() if (reg_only_active and not df_reg.empty) else df_reg.copy()
df_reg_view = df_reg_view.reset_index(drop=True)

sel_reg_row = None
if df_reg_view.empty:
    st.info("표시할 정규직 직원이 없습니다.")
else:
    r_disp = df_reg_view[REG_COLS].copy()
    r_disp["계약급여"] = r_disp["계약급여"].apply(lambda x: f"{clean_int(x):,}원" if clean_int(x) > 0 else "")
    r_disp["제세금"] = r_disp["제세금"].apply(lambda x: f"{clean_int(x):,}원")
    r_disp["계산급여"] = r_disp["계산급여"].apply(lambda x: f"{clean_int(x):,}원" if clean_int(x) > 0 else "")
    r_grid_key = f"reg_grid_{selected_store}_{'act' if reg_only_active else 'all'}_{sel_ver}"
    r_height = max(150, min(len(r_disp) * 32 + 42, 280))
    r_evt = st.dataframe(
        r_disp,
        use_container_width=True,
        hide_index=True,
        row_height=30,
        height=r_height,
        on_select="rerun",
        selection_mode="single-row",
        key=r_grid_key,
    )
    r_sel_rows = r_evt.selection.rows if r_evt and r_evt.selection else []
    if r_sel_rows:
        sel_reg_row = df_reg_view.iloc[r_sel_rows[0]].to_dict()

# 파트타임·정규직 두 표 중 가장 최근에 선택된 1명을 수정 대상으로 결정
cur_p_id = int(sel_part_row["_sheet_row"]) if sel_part_row is not None else None
cur_r_id = int(sel_reg_row["_sheet_row"]) if sel_reg_row is not None else None
prev_p_id = st.session_state.get("staff_prev_p_id")
prev_r_id = st.session_state.get("staff_prev_r_id")

active_edit_kind = None
active_edit_row = None
if cur_p_id is not None and cur_r_id is not None:
    if cur_r_id != prev_r_id:
        active_edit_kind, active_edit_row = "정규직", sel_reg_row
    elif cur_p_id != prev_p_id:
        active_edit_kind, active_edit_row = "파트타임", sel_part_row
    else:
        last_kind = st.session_state.get("staff_last_kind", "파트타임")
        if last_kind == "정규직":
            active_edit_kind, active_edit_row = "정규직", sel_reg_row
        else:
            active_edit_kind, active_edit_row = "파트타임", sel_part_row
elif cur_p_id is not None:
    active_edit_kind, active_edit_row = "파트타임", sel_part_row
elif cur_r_id is not None:
    active_edit_kind, active_edit_row = "정규직", sel_reg_row

st.session_state["staff_prev_p_id"] = cur_p_id
st.session_state["staff_prev_r_id"] = cur_r_id
if active_edit_kind:
    st.session_state["staff_last_kind"] = active_edit_kind

# ==============================================================================
# 3. 직원 신규 등록 / 정보 수정 (통합 폼)
# ==============================================================================
is_edit_mode = active_edit_row is not None
if is_edit_mode:
    render_section_banner(
        "3. 직원 신규 등록 / 정보 수정",
        badge=f"수정 모드 · {active_edit_kind}",
        subtitle="입력 중 새로고침 없이 한 번에 저장됩니다 · 신규 등록은 선택 해제 클릭",
        accent="amber",
    )
else:
    render_section_banner(
        "3. 직원 신규 등록 / 정보 수정",
        badge="신규 등록",
        subtitle="기존 직원을 수정하려면 위 명부에서 왼쪽 체크박스를 선택하세요",
        accent="blue",
    )

with st.container(border=True):
    if is_edit_mode:
        sheet_r = int(active_edit_row["_sheet_row"])
        old_name = str(active_edit_row.get("이름", "")).strip()
        is_reg_edit = active_edit_kind == "정규직"

        em_c1, em_c2 = st.columns([3.2, 1.0], vertical_alignment="center")
        with em_c1:
            st.info(f"표에서 선택된 **[{active_edit_kind}] {old_name}** 님의 정보를 수정 중입니다.")
        with em_c2:
            if st.button("신규 등록으로 전환", key=f"btn_reset_staff_sel_{selected_store}_{sel_ver}", use_container_width=True):
                st.session_state["staff_sel_ver"] = sel_ver + 1
                st.session_state["staff_prev_p_id"] = None
                st.session_state["staff_prev_r_id"] = None
                st.rerun()

        cur_bank = normalize_bank_name(active_edit_row.get("은행명", ""))
        bank_opts = BANK_OPTIONS if (not cur_bank or cur_bank in BANK_OPTIONS) else [cur_bank] + BANK_OPTIONS
        bank_idx = bank_opts.index(cur_bank) if cur_bank in bank_opts else 0
        cur_status = str(active_edit_row.get("상태", "재직")).strip()
        status_idx = 1 if cur_status == "퇴사" else 0

        with st.form(key=f"unified_edit_staff_form_{selected_store}_{active_edit_kind}_{sheet_r}_{sel_ver}", border=False):
            if is_reg_edit:
                old_cpay = clean_int(active_edit_row.get("계약급여", 0))
                old_tax = clean_int(active_edit_row.get("제세금", 0))
                er1, er2, er3, er4, er5 = st.columns([1.0, 1.0, 1.1, 1.0, 0.85])
                e_join = er1.text_input("입사일자", value=str(active_edit_row.get("입사일자", "")))
                e_retire = er2.text_input("퇴사일자", value=str(active_edit_row.get("퇴사일자", "")), placeholder="예: 2026-11-20")
                e_name = er3.text_input("이름 (계좌 예금주명)*", value=old_name)
                e_actual = er4.text_input("실근무자 (선택)", value=str(active_edit_row.get("실근무자", "")), placeholder="본인 근무 시 빈칸")
                e_status = er5.selectbox("상태 (퇴사 시 정산 제외)", options=["재직", "퇴사"], index=status_idx)

                ep1, ep2, ep3, ep4 = st.columns([1.1, 1.0, 1.0, 1.3])
                e_cpay = ep1.number_input("계약급여 (세전, 원)", min_value=0, value=old_cpay, step=50000)
                e_tax = ep2.number_input("월 제세금 (공제액)", min_value=0, value=old_tax, step=1000)
                e_bank = ep3.selectbox("은행명", options=bank_opts, index=bank_idx)
                e_acct = ep4.text_input("계좌번호", value=str(active_edit_row.get("계좌번호", "")))

                ec1, ec2, ec3, ec4, ec5, ec6 = st.columns([1.05, 0.95, 1.05, 1.05, 0.85, 1.25])
                e_ssn = ec1.text_input("주민등록번호", value=str(active_edit_row.get("주민번호", "")))
                e_phone = ec2.text_input(
                    "연락처 (카톡용)",
                    value=resolve_staff_phone(old_name, str(active_edit_row.get("연락처", "")), staff_phone_map),
                    placeholder="010-1234-5678",
                )
                e_health = ec3.text_input("보건증 만료일", value=str(active_edit_row.get("보건증만료일", "")))
                e_email = ec4.text_input("이메일 (선택)", value=str(active_edit_row.get("이메일", "")))
                e_tg = ec5.text_input("텔레그램 ID", value=str(active_edit_row.get("텔레그램ID", "")))
                e_memo = ec6.text_input("메모 (직책 / 특이사항)", value=str(active_edit_row.get("메모", "")))
                e_wage = 0
                old_wage = 0
            else:
                old_wage = clean_int(active_edit_row.get("시급", 0))
                ep1, ep2, ep3, ep4, ep5 = st.columns([1.0, 1.0, 1.1, 1.0, 0.85])
                e_join = ep1.text_input("입사일자", value=str(active_edit_row.get("입사일자", "")))
                e_retire = ep2.text_input("퇴사일자", value=str(active_edit_row.get("퇴사일자", "")), placeholder="예: 2026-11-20")
                e_name = ep3.text_input("이름 (계좌 예금주명)*", value=old_name)
                e_actual = ep4.text_input("실근무자 (선택)", value=str(active_edit_row.get("실근무자", "")), placeholder="본인 근무 시 빈칸")
                e_status = ep5.selectbox("상태 (퇴사 시 출퇴근 제외)", options=["재직", "퇴사"], index=status_idx)

                er1, er2, er3, er4 = st.columns([1.0, 1.0, 1.3, 1.2])
                e_wage = er1.number_input("시급 (원)", min_value=0, value=old_wage, step=100)
                e_bank = er2.selectbox("은행명", options=bank_opts, index=bank_idx)
                e_acct = er3.text_input("계좌번호", value=str(active_edit_row.get("계좌번호", "")))
                e_ssn = er4.text_input("주민등록번호", value=str(active_edit_row.get("주민번호", "")))

                ec1, ec2, ec3, ec4, ec5 = st.columns([1.05, 0.95, 1.05, 0.85, 1.35])
                e_phone = ec1.text_input(
                    "연락처 (카톡 알림톡용)",
                    value=resolve_staff_phone(old_name, str(active_edit_row.get("연락처", "")), staff_phone_map),
                    placeholder="010-1234-5678",
                )
                e_health = ec2.text_input("보건증 만료일", value=str(active_edit_row.get("보건증만료일", "")))
                e_email = ec3.text_input("이메일 (선택)", value=str(active_edit_row.get("이메일", "")))
                e_tg = ec4.text_input("텔레그램 ID", value=str(active_edit_row.get("텔레그램ID", "")))
                e_memo = ec5.text_input("메모 (특이사항 / 선호시간)", value=str(active_edit_row.get("메모", "")))
                e_cpay = 0
                e_tax = 0

            if st.form_submit_button(f"[{old_name}] {active_edit_kind} 정보 수정 저장", type="primary", use_container_width=True):
                if not e_name.strip():
                    st.error("직원 이름은 비워둘 수 없습니다.")
                else:
                    if is_reg_edit:
                        calc_v = max(0, int(e_cpay) - int(e_tax))
                        upd_dict = {
                            "입사일자": _norm_date_text(e_join),
                            "퇴사일자": _norm_date_text(e_retire),
                            "이름": e_name.strip(),
                            "실근무자": e_actual.strip(),
                            "주민번호": format_ssn(e_ssn),
                            "은행명": normalize_bank_name(e_bank),
                            "계좌번호": e_acct.strip(),
                            "계약급여": str(int(e_cpay)) if int(e_cpay) > 0 else "",
                            "제세금": str(int(e_tax)),
                            "계산급여": str(calc_v) if calc_v > 0 else "",
                            "상태": e_status,
                            "메모": e_memo.strip(),
                            "이메일": e_email.strip(),
                            "텔레그램ID": e_tg.strip(),
                            "보건증만료일": _norm_date_text(e_health),
                            "연락처": normalize_staff_phone(e_phone)[1] if e_phone.strip() else "",
                        }
                        with st.spinner("저장 중..."):
                            try:
                                update_single_staff_row(
                                    store_cfg["db_id"],
                                    "정규직",
                                    REG_COLS,
                                    sheet_r,
                                    upd_dict,
                                    expected_name=old_name,
                                    expected_join_date=str(active_edit_row.get("입사일자", "")).strip(),
                                    expected_status=cur_status,
                                )
                            except Exception as _st_err:
                                st.error(str(_st_err))
                                st.stop()
                        st.session_state["staff_saved_banner"] = f"[정규직] {e_name.strip()} 님 정보가 저장되었습니다. (계산급여: {calc_v:,}원)"
                    else:
                        upd_dict = {
                            "입사일자": _norm_date_text(e_join),
                            "퇴사일자": _norm_date_text(e_retire),
                            "이름": e_name.strip(),
                            "실근무자": e_actual.strip(),
                            "주민번호": format_ssn(e_ssn),
                            "은행명": normalize_bank_name(e_bank),
                            "계좌번호": e_acct.strip(),
                            "시급": str(int(e_wage)) if int(e_wage) > 0 else "",
                            "상태": e_status,
                            "메모": e_memo.strip(),
                            "이메일": e_email.strip(),
                            "텔레그램ID": e_tg.strip(),
                            "보건증만료일": _norm_date_text(e_health),
                            "연락처": normalize_staff_phone(e_phone)[1] if e_phone.strip() else "",
                        }
                        with st.spinner("저장 중..."):
                            try:
                                update_single_staff_row(
                                    store_cfg["db_id"],
                                    "파트타임",
                                    PART_COLS,
                                    sheet_r,
                                    upd_dict,
                                    expected_name=old_name,
                                    expected_join_date=str(active_edit_row.get("입사일자", "")).strip(),
                                    expected_status=cur_status,
                                )
                            except Exception as _st_err:
                                st.error(str(_st_err))
                                st.stop()
                            notify_single_part_wage_change(e_name.strip(), old_wage, int(e_wage), app_cfg, selected_store)
                        st.session_state["staff_saved_banner"] = f"[파트타임] {e_name.strip()} 님 정보가 저장되었습니다."

                    st.session_state["staff_sel_ver"] = sel_ver + 1
                    st.session_state["staff_prev_p_id"] = None
                    st.session_state["staff_prev_r_id"] = None
                    load_staff_sheets.clear()
                    load_staff_phone_map.clear()
                    st.rerun()
    else:
        emp_type_choice = st.radio("등록할 직원 구분", ["파트타임 (시급제)", "정규직 (월급제)"], horizontal=True, key=f"new_emp_type_{selected_store}")
        is_reg_new = emp_type_choice.startswith("정규직")

        with st.form("new_staff_unified_form", clear_on_submit=True, border=False):
            fc1, fc2, fc3, fc4 = st.columns([1.0, 1.1, 1.1, 1.0])
            new_join_date = fc1.date_input("입사일자", value=kst_today())
            new_name = fc2.text_input("이름 (계좌 예금주명)*", placeholder="예: 홍길동")
            new_actual = fc3.text_input("실근무자 이름 (선택)", placeholder="본인 근무 시 빈칸")
            if is_reg_new:
                new_wage = fc4.number_input("계약 월급여 (세전, 원)", min_value=0, value=3500000, step=50000)
            else:
                new_wage = fc4.number_input("시급 (원)", min_value=0, value=12000, step=100)

            fc5, fc6, fc7, fc8 = st.columns([1.0, 1.3, 1.2, 1.0])
            new_bank = fc5.selectbox("은행명", options=BANK_OPTIONS, index=0)
            new_acct = fc6.text_input("계좌번호", placeholder="예: 3333-01-1234567")
            new_ssn = fc7.text_input("주민등록번호", placeholder="숫자 13자리 입력")
            if is_reg_new:
                new_tax = fc8.number_input("월 제세금 (공제액, 원)", min_value=0, value=242320, step=1000)
            else:
                new_tax = 0
                new_health_exp = fc8.text_input("보건증 만료일 (선택)", placeholder="예: 2027-11-18")

            if is_reg_new:
                mc1, mc2, mc3, mc4, mc5 = st.columns([1.05, 0.95, 1.05, 0.85, 1.35])
                new_phone = mc1.text_input("연락처 (휴대폰 · 카톡용)", placeholder="010-1234-5678")
                new_health_exp = mc2.text_input("보건증 만료일 (선택)", placeholder="예: 2027-11-18")
                new_email = mc3.text_input("이메일 (선택)", placeholder="example@gmail.com")
                new_tg = mc4.text_input("텔레그램 ID (선택)", placeholder="숫자 ID")
                new_memo = mc5.text_input("메모 / 직책 · 특이사항", placeholder="예: 주방 실장")
            else:
                mc1, mc2, mc3, mc4 = st.columns([1.1, 1.1, 0.85, 1.45])
                new_phone = mc1.text_input("연락처 (휴대폰 · 카톡용)", placeholder="010-1234-5678")
                new_email = mc2.text_input("이메일 (선택)", placeholder="example@gmail.com")
                new_tg = mc3.text_input("텔레그램 ID (선택)", placeholder="숫자 ID")
                new_memo = mc4.text_input("메모 / 특이사항 (선호시간 등)", placeholder="예: 주말 마감 선호")

            auto_rehire_merge = st.checkbox(
                "퇴사 명단에 동일인(주민번호 또는 이름 일치)이 있으면 새 행을 만들지 않고 기존 행을 재입사(재직)로 자동 복귀",
                value=True,
                help="동일인 재입사 시 중복 행 생성과 급여 이중 계산을 원천 차단하고, 이전 입·퇴사 기록은 메모에 자동 보존합니다.",
            )

            if st.form_submit_button("신규 직원 등록", type="primary", use_container_width=True):
                clean_nm = new_name.strip()
                clean_act = new_actual.strip()
                in_rrn_d = _ssn_digits(new_ssn)
                if not clean_nm:
                    st.error("직원 이름을 입력해 주세요.")
                else:
                    target_df = df_reg if is_reg_new else df_part
                    target_tab_lbl = "정규직" if is_reg_new else "파트타임"

                    # 1) 전체 명부(파트타임+정규직)에서 재직자 주민번호 중복 차단
                    dup_block_msg = ""
                    rehire_row = None
                    for chk_lbl, chk_df in [("파트타임", df_part), ("정규직", df_reg)]:
                        if chk_df.empty or not in_rrn_d:
                            continue
                        for _, er in chk_df.iterrows():
                            er_st = str(er.get("상태", "재직")).strip()
                            er_rrn_d = _ssn_digits(er.get("주민번호", ""))
                            if er_rrn_d and er_rrn_d == in_rrn_d and er_st != "퇴사":
                                dup_block_msg = (
                                    f"이미 **[{chk_lbl}] {er.get('이름', '')}** 님으로 재직 등록된 주민등록번호입니다. "
                                    f"중복 등록 대신 위 명부에서 해당 직원을 체크해 정보를 수정해 주세요."
                                )
                                break
                        if dup_block_msg:
                            break

                    # 2) 대상 탭 내 동일 이름/실근무자 재직자 중복 차단 & 퇴사자 재입사 매칭
                    if not dup_block_msg and not target_df.empty:
                        check_names = {clean_nm} | ({clean_act} if clean_act else set())
                        for _, er in target_df.iterrows():
                            er_nm = str(er.get("이름", "")).strip()
                            er_act = str(er.get("실근무자", "")).strip()
                            er_st = str(er.get("상태", "재직")).strip()
                            er_rrn_d = _ssn_digits(er.get("주민번호", ""))
                            row_names = {x for x in (er_nm, er_act) if x}

                            # 재직 중인 동일 이름/실근무자 존재 시 무조건 중복 차단
                            if er_st != "퇴사" and (check_names & row_names):
                                dup_block_msg = (
                                    f"**[{target_tab_lbl}]** 명부에 이미 재직 중인 **'{er_nm}'** 님이 있습니다. "
                                    f"동일인이면 위 표에서 체크해 수정하시고, 실제 동명이인(다른 사람)이라면 구분자(예: `{clean_nm}B`)를 붙여 등록해 주세요."
                                )
                                break

                            # 퇴사자 매칭: (a) 주민번호 13자리 일치 -> 100% 동일인 재입사
                            if er_st == "퇴사" and in_rrn_d and er_rrn_d and in_rrn_d == er_rrn_d:
                                rehire_row = er
                                break

                            # 퇴사자 매칭: (b) 이름 일치
                            if er_st == "퇴사" and (check_names & row_names):
                                if in_rrn_d and er_rrn_d and in_rrn_d != er_rrn_d:
                                    dup_block_msg = (
                                        f"퇴사 명단에 동명이인 **'{er_nm}'** 님이 있으나 주민등록번호가 다릅니다. "
                                        f"출퇴근·급여 기록 혼동 방지를 위해 이름 뒤에 구분자(예: `{clean_nm}B`)를 붙여 등록해 주세요."
                                    )
                                    break
                                if auto_rehire_merge:
                                    rehire_row = er
                                else:
                                    dup_block_msg = (
                                        f"퇴사 명단에 **'{er_nm}'** 님 기록이 이미 있습니다. 동일인 재입사라면 위 자동 복귀 옵션을 켜 주시고, "
                                        f"다른 사람(동명이인)이라면 구분자(예: `{clean_nm}B`)를 붙여 등록해 주세요."
                                    )
                                    break

                    if dup_block_msg:
                        st.error(dup_block_msg)
                    else:
                        join_str = new_join_date.strftime("%Y-%m-%d")
                        clean_health = _norm_date_text(new_health_exp)

                        if rehire_row is not None:
                            # 기존 퇴사 행을 새 줄 추가 없이 재직으로 복귀 (미입력 필드는 기존 값 보존)
                            r_sheet_idx = int(rehire_row["_sheet_row"])
                            old_nm_val = str(rehire_row.get("이름", clean_nm)).strip()
                            old_join_val = str(rehire_row.get("입사일자", "")).strip()
                            old_ret_val = str(rehire_row.get("퇴사일자", "")).strip()
                            merged_memo = _compose_rehire_memo(
                                old_join_val,
                                old_ret_val,
                                rehire_row.get("메모", ""),
                                new_memo.strip(),
                            )
                            keep_ssn = format_ssn(new_ssn) if new_ssn.strip() else str(rehire_row.get("주민번호", "")).strip()
                            keep_acct = new_acct.strip() if new_acct.strip() else str(rehire_row.get("계좌번호", "")).strip()
                            keep_bank = new_bank if new_acct.strip() else (normalize_bank_name(rehire_row.get("은행명", "")) or new_bank)
                            keep_email = new_email.strip() if new_email.strip() else str(rehire_row.get("이메일", "")).strip()
                            keep_tg = new_tg.strip() if new_tg.strip() else str(rehire_row.get("텔레그램ID", "")).strip()
                            keep_phone = (
                                normalize_staff_phone(new_phone)[1]
                                if new_phone.strip()
                                else resolve_staff_phone(old_nm_val, str(rehire_row.get("연락처", "")), staff_phone_map)
                            )
                            keep_act = clean_act if clean_act else str(rehire_row.get("실근무자", "")).strip()
                            old_health = str(rehire_row.get("보건증만료일", "")).strip()
                            keep_health = clean_health or old_health

                            if is_reg_new:
                                calc_pay = max(0, int(new_wage) - int(new_tax))
                                upd_rehire = {
                                    "입사일자": join_str,
                                    "퇴사일자": "",
                                    "이름": clean_nm,
                                    "실근무자": keep_act,
                                    "주민번호": keep_ssn,
                                    "은행명": keep_bank,
                                    "계좌번호": keep_acct,
                                    "계약급여": str(int(new_wage)),
                                    "제세금": str(int(new_tax)),
                                    "계산급여": str(calc_pay),
                                    "상태": "재직",
                                    "메모": merged_memo,
                                    "이메일": keep_email,
                                    "텔레그램ID": keep_tg,
                                    "보건증만료일": keep_health,
                                    "연락처": keep_phone,
                                }
                                update_single_staff_row(
                                    store_cfg["db_id"],
                                    "정규직",
                                    REG_COLS,
                                    r_sheet_idx,
                                    upd_rehire,
                                    expected_name=old_nm_val,
                                    expected_join_date=old_join_val,
                                    expected_status="퇴사",
                                )
                            else:
                                upd_rehire = {
                                    "입사일자": join_str,
                                    "퇴사일자": "",
                                    "이름": clean_nm,
                                    "실근무자": keep_act,
                                    "주민번호": keep_ssn,
                                    "은행명": keep_bank,
                                    "계좌번호": keep_acct,
                                    "시급": str(int(new_wage)),
                                    "상태": "재직",
                                    "메모": merged_memo,
                                    "이메일": keep_email,
                                    "텔레그램ID": keep_tg,
                                    "보건증만료일": keep_health,
                                    "연락처": keep_phone,
                                }
                                update_single_staff_row(
                                    store_cfg["db_id"],
                                    "파트타임",
                                    PART_COLS,
                                    r_sheet_idx,
                                    upd_rehire,
                                    expected_name=old_nm_val,
                                    expected_join_date=old_join_val,
                                    expected_status="퇴사",
                                )
                                notify_new_part_staff(
                                    clean_nm,
                                    join_str,
                                    int(new_wage),
                                    f"[재입사 복귀] {merged_memo}".strip(),
                                    app_cfg,
                                    selected_store,
                                    real_name=keep_act,
                                )

                            st.session_state["staff_saved_banner"] = (
                                f"🔄 [{clean_nm}] 님의 기존 퇴사 기록을 찾아 중복 행 추가 없이 **재입사(재직)** 로 복귀 처리했습니다! "
                                f"(기존 계좌·연락처 보존, 이전 근무이력 메모 자동 기록)"
                            )
                            load_staff_sheets.clear()
                            load_staff_phone_map.clear()
                            st.rerun()

                        fmt_new_phone = normalize_staff_phone(new_phone)[1] if new_phone.strip() else ""
                        if is_reg_new:
                            calc_pay = max(0, int(new_wage) - int(new_tax))
                            new_dict = {
                                "입사일자": join_str,
                                "퇴사일자": "",
                                "이름": clean_nm,
                                "실근무자": clean_act,
                                "주민번호": format_ssn(new_ssn),
                                "은행명": new_bank,
                                "계좌번호": new_acct.strip(),
                                "계약급여": str(int(new_wage)),
                                "제세금": str(int(new_tax)),
                                "계산급여": str(calc_pay),
                                "상태": "재직",
                                "메모": new_memo.strip(),
                                "이메일": new_email.strip(),
                                "텔레그램ID": new_tg.strip(),
                                "보건증만료일": clean_health,
                                "연락처": fmt_new_phone,
                            }
                            append_single_staff_row(store_cfg["db_id"], "정규직", REG_COLS, new_dict)
                        else:
                            new_dict = {
                                "입사일자": join_str,
                                "퇴사일자": "",
                                "이름": clean_nm,
                                "실근무자": clean_act,
                                "주민번호": format_ssn(new_ssn),
                                "은행명": new_bank,
                                "계좌번호": new_acct.strip(),
                                "시급": str(int(new_wage)),
                                "상태": "재직",
                                "메모": new_memo.strip(),
                                "이메일": new_email.strip(),
                                "텔레그램ID": new_tg.strip(),
                                "보건증만료일": clean_health,
                                "연락처": fmt_new_phone,
                            }
                            append_single_staff_row(store_cfg["db_id"], "파트타임", PART_COLS, new_dict)
                            notify_new_part_staff(clean_nm, join_str, int(new_wage), new_memo.strip(), app_cfg, selected_store, real_name=clean_act)

                        st.session_state["staff_saved_banner"] = f"[{clean_nm}] 님이 신규 등록되었습니다! 아래 전자 근로계약서에서 직원을 선택해 바로 카톡으로 계약서를 발송하세요."
                        load_staff_sheets.clear()
                        load_staff_phone_map.clear()
                        st.rerun()

# ==============================================================================
# 전자 근로계약서 발급 및 서명 현황 관리
# ==============================================================================
import datetime as _dt
from contract_utils import (
    create_new_contract,
    load_all_contracts,
    delete_contract_by_id,
    extract_birth_and_age_from_rrn,
)

@st.cache_data(ttl=120, show_spinner=False)
def load_contracts_cached(db_id: str, cache_ver: int = 0):
    _ = cache_ver
    return load_all_contracts(st.secrets, db_id=db_id)


st.divider()
render_section_banner(
    f"[{selected_store}] 4. 전자 근로계약서 발급 및 서명 현황",
    badge="전자서명 · 드라이브 보관",
    subtitle="직원 선택 시 명부 기본정보와 환경설정 근무조건이 자동 연동됩니다",
    accent="emerald",
)

APP_BASE_URL = "https://store-salary-auto-5xqyisbltbombukh3zltva.streamlit.app/"


def build_contract_sign_url(contract_id: str, store_name: str) -> str:
    return build_brand_contract_url(contract_id, store_name)

PLACEHOLDER_OPT = "계약서를 발송할 직원을 선택하세요 (신규 입사자는 맨 아래 '+ 직접 입력' 선택)..."
DIRECT_INPUT_OPT = "+ 직접 입력 (명부 등록 전 신규 입사자에게 바로 카톡 발송)"

staff_lookup = {}
staff_options = [PLACEHOLDER_OPT]

for _, r in df_part.iterrows():
    nm = str(r.get("이름", "")).strip()
    act_nm = str(r.get("실근무자", "")).strip()
    st_val = str(r.get("상태", "재직")).strip()
    if nm and st_val != "퇴사":
        disp_act = f" / 실근무: {act_nm}" if act_nm and act_nm != nm else ""
        ph_resolved = resolve_staff_phone(act_nm or nm, str(r.get("연락처", "")), staff_phone_map) or resolve_staff_phone(nm, "", staff_phone_map)
        label = f"[파트타임] {nm}{disp_act} (시급 {clean_int(r.get('시급', 12000)):,}원)"
        staff_options.append(label)
        staff_lookup[label] = {
            "구분": "파트타임",
            "직원명": nm,
            "근로개시일": str(r.get("입사일자", "")).strip(),
            "임금구분": "시급",
            "금액": clean_int(r.get("시급", 12000)) or 12000,
            "주민번호": str(r.get("주민번호", "")).strip(),
            "은행명": normalize_bank_name(r.get("은행명", "")),
            "계좌번호": str(r.get("계좌번호", "")).strip(),
            "이메일": str(r.get("이메일", "")).strip(),
            "연락처": ph_resolved,
        }

for _, r in df_reg.iterrows():
    nm = str(r.get("이름", "")).strip()
    act_nm = str(r.get("실근무자", "")).strip()
    st_val = str(r.get("상태", "재직")).strip()
    if nm and st_val != "퇴사":
        disp_act = f" / 실근무: {act_nm}" if act_nm and act_nm != nm else ""
        ph_resolved = resolve_staff_phone(act_nm or nm, str(r.get("연락처", "")), staff_phone_map) or resolve_staff_phone(nm, "", staff_phone_map)
        label = f"[정규직] {nm}{disp_act} (월급 {clean_int(r.get('계약급여', 3000000)):,}원)"
        staff_options.append(label)
        staff_lookup[label] = {
            "구분": "정규직",
            "직원명": nm,
            "근로개시일": str(r.get("입사일자", "")).strip(),
            "임금구분": "월급",
            "금액": clean_int(r.get("계약급여", 3000000)) or 3000000,
            "주민번호": str(r.get("주민번호", "")).strip(),
            "은행명": normalize_bank_name(r.get("은행명", "")),
            "계좌번호": str(r.get("계좌번호", "")).strip(),
            "이메일": str(r.get("이메일", "")).strip(),
            "연락처": ph_resolved,
        }

staff_options.append(DIRECT_INPUT_OPT)

with st.expander("+ 새 근로계약서 링크 생성하기 (직원 선택 필수)", expanded=True):
    st.markdown(
        """
        <div class="step1-highlight">
            <div class="step1-title">1단계: 계약서를 작성할 직원을 먼저 선택해 주세요 (필수)</div>
            <div style="font-size:0.88rem; color:#78350F;">위 직원 명부에 등록된 재직자를 선택하면 아래에 근로조건 입력창과 기본정보가 자동으로 펼쳐집니다.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    selected_staff_label = st.selectbox(
        "계약 대상 직원 선택",
        options=staff_options,
        index=0,
        key=f"c_staff_selector_{selected_store}",
        label_visibility="collapsed",
    )

    if selected_staff_label == PLACEHOLDER_OPT:
        st.warning("☝️ 위 드롭다운 박스를 클릭해 **계약서를 발급할 직원**을 선택하면 아래에 상세 입력란이 나타납니다.")
    else:
        prefill = staff_lookup.get(selected_staff_label, {})
        default_name = prefill.get("직원명", "")
        default_pay_type = prefill.get("임금구분", "시급")
        default_pay_amt = prefill.get("금액", 12000 if default_pay_type == "시급" else 3000000)

        default_start_date = kst_today()
        raw_sdate = prefill.get("근로개시일", "")
        if raw_sdate:
            try:
                default_start_date = _dt.date.fromisoformat(raw_sdate[:10])
            except Exception:
                pass

        st.divider()
        st.markdown("##### 📝 2단계: 연동된 정보 확인 및 근로조건 입력")

        if prefill:
            st.success(
                f"✅ **[{prefill.get('구분')}] {default_name}** 님의 명부 정보 자동 연동 완료!\n\n"
                f"• **휴대폰**: `{prefill.get('연락처') or '아래에서 입력'}`  |  "
                f"• **입금계좌**: `{prefill.get('은행명') or '서명 시 직원이 직접 입력'} {prefill.get('계좌번호') or ''}`"
            )
        else:
            st.info("💡 **신규 입사자 원스톱 발송 모드:** 이름·휴대폰·시급만 입력해 카톡으로 보내면, 직원이 서명할 때 주민번호·계좌·주소를 직접 입력하고 명부에도 자동 등록됩니다.")

        k_sfx = f"{selected_store}_{selected_staff_label}"

        c_col1, c_col2, c_col3 = st.columns(3)
        with c_col1:
            c_type = st.selectbox(
                "계약 유형",
                ["기간의 정함이 없는 경우", "기간의 정함이 있는 경우"],
                key=f"new_c_type_{k_sfx}",
            )
            c_emp_name = st.text_input(
                "직원 성명*",
                value=default_name,
                disabled=bool(default_name),
                placeholder="예: 홍길동",
                key=f"new_c_name_{k_sfx}",
            )
            c_emp_phone = st.text_input(
                "직원 휴대폰 번호 (카톡 알림톡 발송용)*",
                value=prefill.get("연락처", ""),
                placeholder="예: 010-1234-5678",
                key=f"new_c_phone_{k_sfx}",
            )
            c_start_date = st.date_input("근로개시일", value=default_start_date, key=f"new_c_start_{k_sfx}")
            c_end_date = None
            if c_type == "기간의 정함이 있는 경우":
                c_end_date = st.date_input(
                    "근로종료일",
                    value=default_start_date + _dt.timedelta(days=365),
                    key=f"new_c_end_{k_sfx}",
                )

        with c_col2:
            pay_type_idx = 0 if default_pay_type == "시급" else 1
            c_pay_type = st.selectbox("임금 구분", ["시급", "월급"], index=pay_type_idx, key=f"new_c_pay_type_{k_sfx}")
            c_pay_amt = st.number_input(
                "임금 금액 (원)",
                min_value=0,
                value=int(default_pay_amt) if c_pay_type == default_pay_type else (12000 if c_pay_type == "시급" else 3000000),
                step=100 if c_pay_type == "시급" else 50000,
                key=f"new_c_pay_amt_{k_sfx}",
            )
            c_bonus = st.text_input("상여금", value="없음", key=f"new_c_bonus_{k_sfx}")
            c_other_pay = st.text_input("기타급여(제수당 등)", value="없음", key=f"new_c_other_{k_sfx}")

        with c_col3:
            c_w_start = st.text_input(
                "소정근로 시작시간",
                value=app_cfg.get("default_work_start", "17:00"),
                key=f"new_c_w_start_{k_sfx}",
            )
            c_w_end = st.text_input(
                "소정근로 종료시간",
                value=app_cfg.get("default_work_end", "22:00"),
                key=f"new_c_w_end_{k_sfx}",
            )
            try:
                _def_brk = min(180, max(0, int(float(app_cfg.get("default_break_min", "30") or 30))))
            except Exception:
                _def_brk = 30
            c_break = st.number_input(
                "휴게시간 (분)",
                min_value=0,
                max_value=180,
                value=_def_brk,
                step=10,
                key=f"new_c_break_{k_sfx}",
            )
            c_days = st.number_input("주 근무일수 (일)", min_value=1, max_value=7, value=5, key=f"new_c_days_{k_sfx}")
            c_rest = st.selectbox("주휴요일", ["월", "화", "수", "목", "금", "토", "일"], index=0, key=f"new_c_rest_{k_sfx}")

        c_job = st.text_input(
            "업무의 내용",
            value=app_cfg.get("default_job_desc", "홀 서빙 및 주방 보조 등 매장 운영 전반"),
            key=f"new_c_job_{k_sfx}",
        )
        default_ins = ["고용보험", "산재보험"] if c_pay_type == "시급" else ["고용보험", "산재보험", "국민연금", "건강보험"]
        c_ins = st.multiselect(
            "사회보험 적용여부",
            ["고용보험", "산재보험", "국민연금", "건강보험"],
            default=default_ins,
            key=f"new_c_ins_{k_sfx}",
        )

        c_include_nda = st.checkbox(
            "🔒 비밀유지 및 경업금지 서약서 함께 받기 (레시피·숙성법·원가·거래처 보호 및 퇴직 후 2년 경업금지)",
            value=(prefill.get("구분") == "정규직"),
            key=f"new_c_nda_{k_sfx}",
        )
        # 주민번호 앞자리로 만 18세 미만 자동 감지 (extract_birth_and_age_from_rrn은 (생년월일, 만나이) 튜플 반환)
        _, raw_age = extract_birth_and_age_from_rrn(prefill.get("주민번호", ""))
        try:
            detected_age = int(raw_age) if raw_age is not None and str(raw_age).strip() != "" else None
        except (ValueError, TypeError):
            detected_age = None

        auto_is_minor = (detected_age is not None and detected_age < 18)

        c_is_minor = st.checkbox(
            f"👨‍👩‍👧 연소근로자(만 18세 미만) 계약서 및 친권자(부모님) 동의서 함께 받기"
            + (f" — [자동감지: 현재 만 {detected_age}세]" if auto_is_minor else ""),
            value=auto_is_minor,
            key=f"new_c_minor_{k_sfx}",
        )
        if c_is_minor:
            st.info("📌 연소근로자(만 18세 미만) 선택 시 **가족관계증명서 1부**를 별도로 제출받아 매장에 비치해야 합니다.")

        c_auto_kakao = st.checkbox(
            "💬 발급 즉시 직원 휴대폰으로 카카오 알림톡(문자 자동대체) 발송 — 링크 복사·붙여넣기 불필요",
            value=True,
            key=f"new_c_auto_kakao_{k_sfx}",
        )

        if st.button("💬 전자 근로계약서 발급 및 카톡 발송", type="primary", use_container_width=True):
            final_emp_name = default_name if default_name else c_emp_name.strip()
            _, fmt_c_phone = normalize_staff_phone(c_emp_phone)
            if not final_emp_name:
                st.error("직원 성명을 입력해 주세요.")
            elif c_auto_kakao and not is_valid_staff_phone(c_emp_phone):
                st.error("카톡 알림톡(문자) 발송을 위해 직원 휴대폰 번호(010-XXXX-XXXX)를 정확히 입력해 주세요.")
            else:
                direct_dup_err = ""
                direct_rehire_hint = ""
                if not prefill:
                    for _lbl_k, _df_k in [("파트타임", df_part), ("정규직", df_reg)]:
                        if _df_k.empty:
                            continue
                        for _, _er in _df_k.iterrows():
                            _enm = str(_er.get("이름", "")).strip()
                            _eact = str(_er.get("실근무자", "")).strip()
                            _est = str(_er.get("상태", "재직")).strip()
                            if final_emp_name in (_enm, _eact) and final_emp_name:
                                if _est != "퇴사":
                                    direct_dup_err = (
                                        f"이미 **[{_lbl_k}] {_enm}** 님이 재직 명부에 등록되어 있습니다. "
                                        f"중복 행 생성을 막기 위해 위 **1단계 드롭다운**에서 해당 직원을 선택해 계약서를 발급해 주세요."
                                    )
                                    break
                                elif not direct_rehire_hint:
                                    direct_rehire_hint = (
                                        f"ℹ️ 퇴사 명단에 있는 **'{_enm}'** 님입니다. 직원이 서명을 완료하면 새 줄을 만들지 않고 기존 행이 **재입사(재직)** 로 자동 복귀됩니다."
                                    )
                        if direct_dup_err:
                            break

                if direct_dup_err:
                    st.error(direct_dup_err)
                else:
                    if direct_rehire_hint:
                        st.info(direct_rehire_hint)
                    payload = {
                    "계약유형": c_type,
                    "직원명": final_emp_name,
                    "근로개시일": c_start_date.strftime("%Y-%m-%d"),
                    "근로종료일": c_end_date.strftime("%Y-%m-%d") if c_end_date else "",
                    "업무내용": c_job.strip(),
                    "근무시작": c_w_start.strip(),
                    "근무종료": c_w_end.strip(),
                    "휴게시간(분)": c_break,
                    "주근무일수": c_days,
                    "주휴요일": c_rest,
                    "임금구분": c_pay_type,
                    "금액": c_pay_amt,
                    "상여금": c_bonus.strip(),
                    "기타급여": c_other_pay.strip(),
                    "사회보험": ", ".join(c_ins) if c_ins else "해당없음",
                    "주민번호": prefill.get("주민번호", ""),
                    "은행명": prefill.get("은행명", ""),
                    "계좌번호": prefill.get("계좌번호", ""),
                    "연락처": fmt_c_phone if is_valid_staff_phone(c_emp_phone) else prefill.get("연락처", ""),
                    "이메일": prefill.get("이메일", ""),
                    "비밀유지서약": "Y" if c_include_nda else "N",
                    "연소근로자여부": "Y" if c_is_minor else "N",
                }
                    new_cid = create_new_contract(st.secrets, payload, db_id=store_cfg["db_id"])
                    bump_db_cache_version(store_cfg["db_id"])
                    load_staff_phone_map.clear()
                    sign_url = build_contract_sign_url(new_cid, selected_store)
                    extra_tags = []
                    if c_is_minor:
                        extra_tags.append("친권자 동의서 포함")
                    if c_include_nda:
                        extra_tags.append("비밀유지 서약서 포함")
                    extra_msg = f" ({', '.join(extra_tags)})" if extra_tags else ""

                    if c_auto_kakao and is_valid_staff_phone(c_emp_phone):
                        k_ok, k_msg = enqueue_contract_request_notify(
                            db_id=store_cfg["db_id"],
                            store_name=selected_store,
                            emp_name=final_emp_name,
                            to_phone=fmt_c_phone,
                            contract_id=new_cid,
                            pay_type=c_pay_type,
                            pay_amt=int(c_pay_amt),
                            start_date=c_start_date.strftime("%Y-%m-%d"),
                            app_cfg=app_cfg,
                        )
                        if k_ok:
                            st.success(
                                f"✅ **{final_emp_name}** 님(`{fmt_c_phone}`)에게 전자 근로계약서{extra_msg} 서명 링크를 **카톡 알림톡(문자)**으로 발송 요청했습니다! ({k_msg})"
                            )
                        else:
                            st.warning(f"계약서는 발급되었으나 발송 요청 중 오류가 발생했습니다 ({k_msg}). 아래 링크를 전달해 주세요.")
                    else:
                        st.success(f"✅ **{final_emp_name}** 님의 전자 근로계약서{extra_msg} 링크가 발급되었습니다!")
                    st.code(sign_url, language="text")


@st.dialog("근로계약서 카카오 알림톡 재발송")
def _open_contract_resend_dialog(contract_item: dict, target_db_id: str, target_store: str, cfg: dict, pmap: dict):
    cid_v = str(contract_item.get("계약ID", "")).strip()
    emp_v = str(contract_item.get("직원명", "")).strip()
    is_done_v = contract_item.get("상태") == "서명완료"
    def_ph = resolve_staff_phone(emp_v, str(contract_item.get("연락처", "")), pmap)
    mode_txt = "체결 완료된 근로계약서 확인 링크(사본)" if is_done_v else "전자 근로계약서 작성·서명 요청 링크"
    st.markdown(f"**{emp_v}** 님에게 **{mode_txt}**를 발송합니다.")
    in_ph = st.text_input("수신 휴대폰 번호", value=def_ph, placeholder="010-1234-5678", key=f"dlg_cres_ph_{cid_v}")
    d1, d2 = st.columns(2)
    with d1:
        if st.button("카톡(문자) 발송", type="primary", width="stretch", key=f"dlg_cres_ok_{cid_v}"):
            if not is_valid_staff_phone(in_ph):
                st.error("유효한 휴대폰 번호(010-XXXX-XXXX)를 입력해 주세요.")
            else:
                pay_amt_v = clean_int(contract_item.get("금액", 0))
                pay_type_v = str(contract_item.get("임금구분", "시급"))
                start_v = str(contract_item.get("근로개시일", ""))
                if is_done_v:
                    ok, msg = enqueue_contract_completed_notify(
                        db_id=target_db_id,
                        store_name=target_store,
                        emp_name=emp_v,
                        to_phone=in_ph,
                        contract_id=cid_v,
                        pay_type=pay_type_v,
                        pay_amt=pay_amt_v,
                        start_date=start_v,
                        signed_at=str(contract_item.get("서명일시", "")),
                        drive_link=str(contract_item.get("드라이브PDF링크", "")),
                        app_cfg=cfg,
                    )
                else:
                    ok, msg = enqueue_contract_request_notify(
                        db_id=target_db_id,
                        store_name=target_store,
                        emp_name=emp_v,
                        to_phone=in_ph,
                        contract_id=cid_v,
                        pay_type=pay_type_v,
                        pay_amt=pay_amt_v,
                        start_date=start_v,
                        app_cfg=cfg,
                    )
                if ok:
                    st.session_state["staff_saved_banner"] = f"💬 [{emp_v}] 님에게 {mode_txt}를 발송 요청했습니다! ({msg})"
                    st.rerun()
                else:
                    st.error(f"발송 실패: {msg}")
    with d2:
        if st.button("닫기", width="stretch", key=f"dlg_cres_no_{cid_v}"):
            st.rerun()


st.markdown("#### 발급 및 서명 완료 목록")
try:
    all_contracts = load_contracts_cached(
        store_cfg["db_id"], cache_ver=get_db_cache_version(store_cfg["db_id"])
    )
    if not all_contracts:
        st.info("아직 발급된 전자 근로계약서가 없습니다.")
    else:
        for item in reversed(all_contracts[-20:]):
            cid_val = item.get("계약ID", "")
            emp_nm = item.get("직원명", "")
            is_done = item.get("상태") == "서명완료"
            status_badge = "✓ 서명완료" if is_done else "· 서명대기"
            nda_badge = " · 비밀유지서약포함" if str(item.get("비밀유지서약", "")).upper() == "Y" else ""
            minor_badge = " · 친권자동의포함" if str(item.get("연소근로자여부", "")).upper() == "Y" else ""
            link_url = build_contract_sign_url(cid_val, selected_store)
            item_ph = resolve_staff_phone(emp_nm, str(item.get("연락처", "")), staff_phone_map)

            with st.container(border=True):
                r1, r2, r3 = st.columns([2.7, 2.2, 2.3], vertical_alignment="center")
                with r1:
                    st.markdown(f"**{emp_nm}** · {status_badge}{nda_badge}{minor_badge} ({item.get('계약유형')})")
                    st.caption(
                        f"입사일: {item.get('근로개시일')} | {item.get('임금구분')} {clean_int(item.get('금액', 0)):,}원"
                        + (f" | 📞 {item_ph}" if item_ph else "")
                    )
                with r2:
                    if is_done:
                        st.caption(f"서명일시: {item.get('서명일시')}")
                        st.caption(f"연락처: {item.get('연락처') or item_ph} / 보건증제출: {item.get('보건증제출일')}")
                    else:
                        st.code(link_url, language="text")
                with r3:
                    if is_done:
                        d_col1, d_col2 = st.columns(2)
                        with d_col1:
                            if item.get("드라이브PDF링크"):
                                st.link_button("PDF 열기", item.get("드라이브PDF링크"), width="stretch")
                        with d_col2:
                            if st.button("💬 사본 카톡", key=f"res_done_k_{selected_store}_{cid_val}", width="stretch"):
                                _open_contract_resend_dialog(item, store_cfg["db_id"], selected_store, app_cfg, staff_phone_map)
                    else:
                        b_col1, b_col2 = st.columns(2)
                        with b_col1:
                            if st.button("💬 카톡 발송", type="primary", key=f"resend_{selected_store}_{cid_val}", width="stretch"):
                                _open_contract_resend_dialog(item, store_cfg["db_id"], selected_store, app_cfg, staff_phone_map)
                        with b_col2:
                            if st.button("대기 삭제", key=f"del_c_{selected_store}_{cid_val}", width="stretch"):
                                if delete_contract_by_id(st.secrets, cid_val, db_id=store_cfg["db_id"]):
                                    st.toast(f"[{emp_nm}] 님의 서명대기 계약서를 삭제했습니다.")
                                    st.rerun()
                                else:
                                    st.error("삭제 대상을 찾지 못했습니다.")
except Exception as e:
    st.warning(f"근로계약서 목록을 불러오는 중 오류가 발생했습니다: {e}")
