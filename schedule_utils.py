"""
================================================================================
[파일명] schedule_utils.py
[역할] 다매장 파트타임 주간 스케줄 관리 백엔드 · 카톡 텍스트 · 시간표 PNG 생성 모듈
[시트 스키마 (지점별 통합근태DB 내)]
  1. 주간스케줄_고정 : 이름 | 구분(고정/유동) | 월 | 화 | 수 | 목 | 금 | 토 | 일 | 메모
  2. 주간스케줄      : 주차 | 구분(확정/직원요청) | 이름 | 월 | 화 | 수 | 목 | 금 | 토 | 일 | 메모 | 수정일시
================================================================================
"""

import io
import json
import os
import re
import datetime
import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

from store_registry import (
    get_cached_spreadsheet,
    bump_db_cache_version,
    col_index_to_letter,
)

KST = datetime.timezone(datetime.timedelta(hours=9))
DAY_NAMES = ["월", "화", "수", "목", "금", "토", "일"]

FIXED_HEADERS = ["이름", "구분", "월", "화", "수", "목", "금", "토", "일", "메모"]
WEEKLY_HEADERS = ["주차", "구분", "이름", "월", "화", "수", "목", "금", "토", "일", "메모", "수정일시"]

WEEKDAY_TIME_PRESETS = ["휴무", "16:00", "17:00", "17:30", "18:00", "직접입력"]
WEEKEND_TIME_PRESETS = ["휴무", "11:30", "12:00", "17:00", "17:30", "18:00", "12:00/17:00", "직접입력"]
OFF_REQUEST_TOKEN = "❌휴무요청"

DEFAULT_TARGET_TO = {
    "월": {"lunch": 0, "dinner": 3},
    "화": {"lunch": 0, "dinner": 3},
    "수": {"lunch": 0, "dinner": 3},
    "목": {"lunch": 0, "dinner": 3},
    "금": {"lunch": 0, "dinner": 4},
    "토": {"lunch": 2, "dinner": 4},
    "일": {"lunch": 2, "dinner": 4},
}


def kst_now() -> datetime.datetime:
    return datetime.datetime.now(KST)


def kst_today() -> datetime.date:
    return kst_now().date()


def get_week_monday(ref_date: datetime.date) -> datetime.date:
    """해당 날짜가 속한 주의 월요일을 반환합니다."""
    return ref_date - datetime.timedelta(days=ref_date.weekday())


def get_week_dates(monday: datetime.date) -> list:
    """월요일 기준 월~일 7일의 datetime.date 리스트를 반환합니다."""
    return [monday + datetime.timedelta(days=i) for i in range(7)]


def get_selectable_weeks(ref_date: datetime.date = None) -> tuple:
    """선택 가능한 주차 옵션 딕셔너리({라벨: 월요일_date})와 기본 선택 인덱스를 반환합니다."""
    today = ref_date or kst_today()
    this_mon = get_week_monday(today)
    weeks = [
        ("이번 주", this_mon),
        ("다음 주", this_mon + datetime.timedelta(days=7)),
        ("다다음 주", this_mon + datetime.timedelta(days=14)),
    ]
    options = {}
    for tag, mon in weeks:
        sun = mon + datetime.timedelta(days=6)
        label = f"{tag} ({mon.strftime('%m/%d')} 월 ~ {sun.strftime('%m/%d')} 일)"
        options[label] = mon
    # 목~일에는 기본적으로 '다음 주'(인덱스 1), 월~수에도 스케줄 작성은 '다음 주'가 기본 편리
    default_idx = 1
    return options, default_idx


def _clean_int_val(val) -> int:
    s = re.sub(r"[^\d.-]", "", str(val or "").strip())
    if not s or s in ("-", ".", "-."):
        return 0
    try:
        return max(0, int(round(float(s))))
    except Exception:
        return 0


def _extract_active_part_info(rows: list) -> tuple[list[str], dict[str, int]]:
    """'파트타임' 탭 원본 행에서 재직 중 실근무자명 목록과 {실근무자명: 시급} 맵을 함께 추출합니다."""
    if len(rows) < 2:
        return [], {}
    headers = [c.strip() for c in rows[0]]
    names: list[str] = []
    wage_map: dict[str, int] = {}
    for r in rows[1:]:
        d = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
        reg_nm = d.get("이름", "").strip()
        act_nm = d.get("실근무자", "").strip()
        memo_nm = d.get("메모", "").strip()
        st_val = d.get("상태", "재직").strip()
        if not reg_nm or st_val == "퇴사":
            continue
        real_nm = act_nm or (memo_nm if (memo_nm and "퇴사" not in memo_nm and len(memo_nm) <= 5) else reg_nm)
        if real_nm not in names:
            names.append(real_nm)
        w_val = _clean_int_val(d.get("시급", 0))
        if w_val > 0:
            wage_map[real_nm] = w_val
    return names, wage_map


def _extract_active_reg_list(rows: list) -> list[dict]:
    """'정규직' 탭에서 재직 중인 정규직 직원 목록({'name', 'memo'})을 추출합니다."""
    if len(rows) < 2:
        return []
    headers = [c.strip() for c in rows[0]]
    out: list[dict] = []
    seen: set[str] = set()
    for r in rows[1:]:
        d = {headers[j]: (r[j].strip() if j < len(r) else "") for j in range(len(headers)) if headers[j]}
        reg_nm = d.get("이름", "").strip()
        act_nm = d.get("실근무자", "").strip()
        st_val = d.get("상태", "재직").strip()
        if not reg_nm or st_val == "퇴사":
            continue
        real_nm = act_nm or reg_nm
        if real_nm not in seen:
            seen.add(real_nm)
            out.append({"name": real_nm, "memo": d.get("메모", "").strip()})
    return out


def _extract_active_part_names(rows: list) -> list:
    names, _ = _extract_active_part_info(rows)
    return names


@st.cache_data(ttl=20, show_spinner="주간 스케줄 데이터를 불러오는 중...")
def load_schedule_rich_bundle(db_id: str, cache_ver: int = 0):
    """
    단 1회 values_batch_get으로 파트타임(시급 포함), 정규직, 주간스케줄_고정, 주간스케줄, 정규직근태변동을 통합 로드합니다.
    반환: (active_part_names, df_fixed, df_weekly, part_wage_map, active_reg_list, reg_change_records)
    """
    _ = cache_ver
    ss = get_cached_spreadsheet(db_id)
    titles = [ws.title.strip() for ws in ss.worksheets()]

    reg_chg_tab = (
        "정규직근태변동"
        if "정규직근태변동" in titles
        else ("정직원근태변동" if "정직원근태변동" in titles else "")
    )
    base_candidates = ["파트타임", "정규직", "주간스케줄_고정", "주간스케줄"]
    if reg_chg_tab:
        base_candidates.append(reg_chg_tab)
    target_tabs = [t for t in base_candidates if t in titles]

    values_map = {}
    if target_tabs:
        res = ss.values_batch_get([f"'{t}'!A:Q" for t in target_tabs])
        for tab_name, vr in zip(target_tabs, res.get("valueRanges", [])):
            values_map[tab_name] = vr.get("values", [])

    active_part_names, part_wage_map = _extract_active_part_info(values_map.get("파트타임", []))
    active_reg_list = _extract_active_reg_list(values_map.get("정규직", []))

    def _to_df(rows: list, expected_cols: list):
        out = []
        if len(rows) >= 2:
            headers = [c.strip() for c in rows[0]]
            for r in rows[1:]:
                d = {
                    headers[j]: (_clean_text_cell(r[j]) if j < len(r) else "")
                    for j in range(len(headers))
                    if headers[j]
                }
                if any(d.values()):
                    out.append(d)
        df = pd.DataFrame(out)
        for col in expected_cols:
            if col not in df.columns:
                df[col] = ""
        return df[expected_cols].copy()

    df_fixed = _to_df(values_map.get("주간스케줄_고정", []), FIXED_HEADERS)
    if not df_fixed.empty:
        df_fixed = df_fixed[df_fixed["이름"].str.strip() != ""].copy()
        df_fixed["구분"] = df_fixed["구분"].apply(lambda x: "고정" if str(x).strip() == "고정" else "유동")

    df_weekly = _to_df(values_map.get("주간스케줄", []), WEEKLY_HEADERS)
    if not df_weekly.empty:
        df_weekly = df_weekly[
            (df_weekly["주차"].str.strip() != "") & (df_weekly["이름"].str.strip() != "")
        ].copy()

    reg_change_records: list[dict] = []
    if reg_chg_tab and reg_chg_tab in values_map:
        rc_rows = values_map[reg_chg_tab]
        if len(rc_rows) >= 2:
            rc_hdr = [c.strip() for c in rc_rows[0]]
            for r in rc_rows[1:]:
                rec = {rc_hdr[j]: (_clean_text_cell(r[j]) if j < len(r) else "") for j in range(len(rc_hdr)) if rc_hdr[j]}
                if rec.get("발생일") and rec.get("이름"):
                    reg_change_records.append(rec)

    return active_part_names, df_fixed, df_weekly, part_wage_map, active_reg_list, reg_change_records


def load_schedule_bundle(db_id: str, cache_ver: int = 0):
    """기존 호출부 하위 호환용 래퍼 (동일 캐시 공유)."""
    active_part_names, df_fixed, df_weekly, _, _, _ = load_schedule_rich_bundle(db_id, cache_ver=cache_ver)
    return active_part_names, df_fixed, df_weekly


def _get_or_create_ws(ss, title: str, headers: list):
    titles = [ws.title.strip() for ws in ss.worksheets()]
    if title in titles:
        ws = ss.worksheet(title)
        first = ws.row_values(1)
        if not first:
            ws.append_row(headers, value_input_option="RAW")
        return ws
    ws = ss.add_worksheet(title=title, rows=500, cols=len(headers) + 2)
    ws.append_row(headers, value_input_option="RAW")
    return ws


def _clean_text_cell(val) -> str:
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except Exception:
        pass
    s = str(val).strip()
    if s.lower() in ("nan", "none", "nat", "<na>"):
        return ""
    return s


def _safe_replace_sheet_rows(ws, header_row: list, data_rows: list, prev_row_count: int, prev_col_count: int = 0):
    """ws.clear() 선행 삭제 없이 먼저 A1에 덮어쓴 뒤, 남는 하단·우측 잔여 셀만 안전하게 비웁니다."""
    all_rows = [header_row] + data_rows
    col_count = max([len(header_row)] + [len(r) for r in all_rows]) if all_rows else 1
    ws.update(range_name="A1", values=all_rows, value_input_option="RAW")
    new_len = len(all_rows)
    clear_ranges = []
    max_col = max(col_count, int(prev_col_count or 0))
    if prev_row_count > new_len:
        end_col = col_index_to_letter(max_col)
        clear_ranges.append(f"A{new_len + 1}:{end_col}{prev_row_count}")
    if prev_col_count > col_count and new_len >= 1:
        extra_start = col_index_to_letter(col_count + 1)
        extra_end = col_index_to_letter(prev_col_count)
        clear_ranges.append(f"{extra_start}1:{extra_end}{new_len}")
    if clear_ranges:
        ws.batch_clear(clear_ranges)


def save_fixed_templates(db_id: str, df_fixed_edited: pd.DataFrame):
    """'주간스케줄_고정' 탭 전체를 안전하게(선행 clear 없음) RAW 모드로 저장합니다."""
    ss = get_cached_spreadsheet(db_id)
    ws = _get_or_create_ws(ss, "주간스케줄_고정", FIXED_HEADERS)

    existing_rows = ws.get_all_values()
    prev_len = len(existing_rows)
    prev_cols = max([len(r) for r in existing_rows], default=0)

    clean = df_fixed_edited.copy()
    for c in FIXED_HEADERS:
        if c not in clean.columns:
            clean[c] = ""
    clean = clean[FIXED_HEADERS].copy()
    for c in FIXED_HEADERS:
        clean[c] = clean[c].apply(_clean_text_cell)
    clean = clean[clean["이름"] != ""]
    clean["구분"] = clean["구분"].apply(lambda x: "고정" if x == "고정" else "유동")
    for d in DAY_NAMES:
        clean[d] = clean[d].apply(normalize_time_cell)

    _safe_replace_sheet_rows(ws, FIXED_HEADERS, clean.values.tolist(), prev_len, prev_cols)
    bump_db_cache_version(db_id)


def upsert_employee_request(db_id: str, week_str: str, emp_name: str, day_values: dict, memo: str = ""):
    """직원이 제출한 특정 주차의 희망/예외 스케줄('직원요청')을 저장(덮어쓰기)합니다."""
    ss = get_cached_spreadsheet(db_id)
    ws = _get_or_create_ws(ss, "주간스케줄", WEEKLY_HEADERS)

    rows = ws.get_all_values()
    now_str = kst_now().strftime("%Y-%m-%d %H:%M:%S")
    clean_emp = _clean_text_cell(emp_name)
    new_row = [
        week_str,
        "직원요청",
        clean_emp,
        *[normalize_time_cell(day_values.get(d, ""), preserve_off_token=True) for d in DAY_NAMES],
        _clean_text_cell(memo),
        now_str,
    ]

    # 중복 요청 행이 존재하더라도 조회(iloc[-1])와 일치하도록 마지막 매칭 행을 갱신합니다.
    found_row_idx = None
    for idx, r in enumerate(rows[1:], start=2):
        if (
            len(r) >= 3
            and r[0].strip() == week_str
            and r[1].strip() == "직원요청"
            and r[2].strip() == clean_emp
        ):
            found_row_idx = idx

    if found_row_idx:
        end_col = col_index_to_letter(len(WEEKLY_HEADERS))
        ws.update(
            range_name=f"A{found_row_idx}:{end_col}{found_row_idx}",
            values=[new_row],
            value_input_option="RAW",
        )
    else:
        ws.append_row(new_row, value_input_option="RAW")
    bump_db_cache_version(db_id)


def save_confirmed_week_schedule(db_id: str, week_str: str, df_confirmed: pd.DataFrame):
    """특정 주차의 '확정' 스케줄을 안전하게 저장합니다 (다른 주차·직원요청·추가컬럼 보존, 선행 clear 없음)."""
    ss = get_cached_spreadsheet(db_id)
    ws = _get_or_create_ws(ss, "주간스케줄", WEEKLY_HEADERS)

    existing_rows = ws.get_all_values()
    prev_len = len(existing_rows)
    prev_cols = max([len(r) for r in existing_rows], default=0)
    header_row = list(existing_rows[0]) if existing_rows and existing_rows[0] else list(WEEKLY_HEADERS)
    if len(header_row) < len(WEEKLY_HEADERS):
        header_row = list(WEEKLY_HEADERS)
    row_width = len(header_row)

    kept_rows = []
    if prev_len >= 2:
        for r in existing_rows[1:]:
            padded = r + [""] * max(0, row_width - len(r))
            padded = padded[:row_width]
            if padded[0].strip() == week_str and padded[1].strip() == "확정":
                continue
            if any(x.strip() for x in padded):
                kept_rows.append(padded)

    now_str = kst_now().strftime("%Y-%m-%d %H:%M:%S")
    new_rows = []
    for _, row in df_confirmed.iterrows():
        nm = _clean_text_cell(row.get("이름", ""))
        if not nm:
            continue
        day_vals = [normalize_time_cell(row.get(d, "")) for d in DAY_NAMES]
        memo_v = _clean_text_cell(row.get("메모", ""))
        base_vals = [week_str, "확정", nm, *day_vals, memo_v, now_str]
        if len(base_vals) < row_width:
            base_vals.extend([""] * (row_width - len(base_vals)))
        new_rows.append(base_vals)

    _safe_replace_sheet_rows(ws, header_row, kept_rows + new_rows, prev_len, prev_cols)
    bump_db_cache_version(db_id)


def _is_lunch_shift(time_str: str) -> bool:
    """출근시간 문자열에서 첫 시작 시각이 15시 미만이면 점심 시프트로 판별합니다."""
    m = re.search(r"(\d{1,2})\s*:", str(time_str))
    if not m:
        return False
    return int(m.group(1)) < 15


def normalize_time_cell(val, preserve_off_token: bool = False) -> str:
    s = _clean_text_cell(val)
    if preserve_off_token and s == OFF_REQUEST_TOKEN:
        return OFF_REQUEST_TOKEN
    if s in ("", "-", "휴무", "없음", OFF_REQUEST_TOKEN):
        return ""
    return s


def summarize_daily_staff(df_week: pd.DataFrame) -> dict:
    """
    요일별 배치 직원 목록과 인원 수를 계산합니다.
    반환: {day_name: {"count": int, "lunch": [(name, time)], "dinner": [(name, time)], "all": [(name, time)]}}
    """
    summary = {}
    for idx, d in enumerate(DAY_NAMES):
        entries = []
        lunch_list = []
        dinner_list = []
        if df_week is not None and not df_week.empty and d in df_week.columns:
            for _, r in df_week.iterrows():
                nm = _clean_text_cell(r.get("이름", ""))
                t_val = normalize_time_cell(r.get(d, ""))
                if not nm or not t_val:
                    continue
                entries.append((nm, t_val))
                if idx >= 5:
                    # 주말: "12:00/17:00" 같이 더블 시프트면 점심·저녁 양쪽 카운트
                    tokens = [tok.strip() for tok in re.split(r"[/,]+", t_val) if tok.strip()]
                    if len(tokens) >= 2:
                        lunch_list.append((nm, tokens[0]))
                        dinner_list.append((nm, tokens[1]))
                    elif _is_lunch_shift(t_val):
                        lunch_list.append((nm, t_val))
                    else:
                        dinner_list.append((nm, t_val))
                else:
                    dinner_list.append((nm, t_val))

        entries.sort(key=lambda x: (x[1], x[0]))
        lunch_list.sort(key=lambda x: (x[1], x[0]))
        dinner_list.sort(key=lambda x: (x[1], x[0]))
        summary[d] = {
            "count": len(entries),
            "lunch": lunch_list,
            "dinner": dinner_list,
            "all": entries,
        }
    return summary


def build_kakao_schedule_text(store_title: str, monday: datetime.date, df_confirmed: pd.DataFrame) -> str:
    """카카오톡 단톡방에 바로 복사·붙여넣기 가능한 깔끔한 주간 스케줄 텍스트를 생성합니다."""
    dates = get_week_dates(monday)
    sun = dates[-1]
    summary = summarize_daily_staff(df_confirmed)

    lines = [
        f"📅 [{store_title} 주간 파트타임 스케줄]",
        f"기간: {monday.strftime('%m/%d')}(월) ~ {sun.strftime('%m/%d')}(일)",
        "━━━━━━━━━━━━━━━━━━",
    ]
    for idx, d in enumerate(DAY_NAMES):
        dt = dates[idx]
        info = summary[d]
        date_tag = f"{d}({dt.strftime('%m/%d')})"
        if info["count"] == 0:
            lines.append(f"• {date_tag}: 배정 없음")
            continue

        if idx >= 5 and (info["lunch"] and info["dinner"]):
            l_str = ", ".join([f"{n}({t})" for n, t in info["lunch"]])
            d_str = ", ".join([f"{n}({t})" for n, t in info["dinner"]])
            lines.append(f"• {date_tag} [{info['count']}명]")
            lines.append(f"   - 점심: {l_str}")
            lines.append(f"   - 저녁: {d_str}")
        else:
            all_str = ", ".join([f"{n}({t})" for n, t in info["all"]])
            lines.append(f"• {date_tag} [{info['count']}명]: {all_str}")

    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append("※ 출근시간 변동이나 불가 사유 발생 시 매니저에게 미리 연락해 주세요!")
    return "\n".join(lines)


@st.cache_resource
def _load_pil_fonts():
    reg_candidates = [
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
        "C:/Windows/Fonts/malgun.ttf",
    ]
    bold_candidates = [
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf",
        "C:/Windows/Fonts/malgunbd.ttf",
    ]
    reg_path = next((p for p in reg_candidates if os.path.exists(p)), None)
    bold_path = next((p for p in bold_candidates if os.path.exists(p)), reg_path)

    def _mk(path, size):
        if path:
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
        return ImageFont.load_default()

    return {
        "title": _mk(bold_path, 34),
        "sub": _mk(reg_path, 21),
        "th": _mk(bold_path, 22),
        "th_sub": _mk(reg_path, 17),
        "name": _mk(bold_path, 22),
        "cell": _mk(bold_path, 20),
        "muted": _mk(reg_path, 20),
        "foot": _mk(bold_path, 20),
        "note": _mk(reg_path, 17),
    }


@st.cache_data(ttl=300, max_entries=32, show_spinner=False)
def _generate_schedule_png_cached(
    store_title: str,
    monday_iso: str,
    rows_tuple: tuple[tuple[str, tuple[str, ...]], ...],
    counts_tuple: tuple[int, ...],
) -> bytes:
    monday = datetime.date.fromisoformat(monday_iso)
    fonts = _load_pil_fonts()
    dates = get_week_dates(monday)
    sun = dates[-1]
    rows_data = [(nm, list(vals)) for nm, vals in rows_tuple]
    counts_by_day = {DAY_NAMES[i]: counts_tuple[i] for i in range(len(DAY_NAMES))}

    width = 1240
    margin = 36
    header_h = 112
    th_h = 70
    row_h = 62
    foot_h = 64
    bottom_pad = 54
    num_rows = max(len(rows_data), 1)
    height = margin + header_h + 18 + th_h + (num_rows * row_h) + foot_h + bottom_pad + margin

    img = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(img)

    # 1) 상단 다크 네이비 배너
    banner_box = (margin, margin, width - margin, margin + header_h)
    draw.rounded_rectangle(banner_box, radius=18, fill=(15, 23, 42))
    draw.text(
        (margin + 28, margin + 20),
        f"[{store_title}] 주간 파트타임 출근 스케줄",
        fill=(255, 255, 255),
        font=fonts["title"],
    )
    draw.text(
        (margin + 28, margin + 68),
        f"기간: {monday.strftime('%Y.%m.%d')} (월) ~ {sun.strftime('%m.%d')} (일)   |   표시된 시각은 출근시간 기준",
        fill=(203, 213, 225),
        font=fonts["sub"],
    )

    # 2) 표 영역 좌표
    table_top = margin + header_h + 18
    table_left = margin
    table_right = width - margin
    table_w = table_right - table_left
    name_col_w = 176
    day_col_w = (table_w - name_col_w) / 7.0

    table_bottom = table_top + th_h + (num_rows * row_h) + foot_h
    draw.rounded_rectangle(
        (table_left, table_top, table_right, table_bottom),
        radius=14,
        fill=(255, 255, 255),
        outline=(203, 213, 225),
        width=2,
    )

    # 헤더 행 배경
    draw.rectangle((table_left + 1, table_top + 1, table_right - 1, table_top + th_h), fill=(241, 245, 249))

    def _draw_centered(cx, cy, text, font, fill):
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        draw.text((cx - tw / 2, cy - th / 2 - 2), text, fill=fill, font=font)

    _draw_centered(table_left + name_col_w / 2, table_top + th_h / 2, "이름", fonts["th"], (30, 41, 59))

    for i, d in enumerate(DAY_NAMES):
        x0 = table_left + name_col_w + i * day_col_w
        cx = x0 + day_col_w / 2
        if i == 5:
            day_color = (29, 78, 216)
            hdr_bg = (239, 246, 255)
        elif i == 6:
            day_color = (220, 38, 38)
            hdr_bg = (254, 242, 242)
        else:
            day_color = (30, 41, 59)
            hdr_bg = (241, 245, 249)
        draw.rectangle((x0, table_top + 1, x0 + day_col_w - 1, table_top + th_h), fill=hdr_bg)
        _draw_centered(cx, table_top + 24, f"{d}요일", fonts["th"], day_color)
        _draw_centered(cx, table_top + 51, dates[i].strftime("%m/%d"), fonts["th_sub"], (100, 116, 139))

    # 본문 행
    if not rows_data:
        _draw_centered(
            table_left + table_w / 2,
            table_top + th_h + row_h / 2,
            "확정된 출근 스케줄이 없습니다.",
            fonts["muted"],
            (100, 116, 139),
        )
    else:
        for r_idx, (emp_name, vals) in enumerate(rows_data):
            y0 = table_top + th_h + r_idx * row_h
            y1 = y0 + row_h
            cy = (y0 + y1) / 2
            row_bg = (255, 255, 255) if r_idx % 2 == 0 else (248, 250, 252)
            draw.rectangle((table_left + 1, y0, table_right - 1, y1), fill=row_bg)
            draw.line([(table_left, y0), (table_right, y0)], fill=(226, 232, 240), width=1)

            _draw_centered(table_left + name_col_w / 2, cy, emp_name, fonts["name"], (15, 23, 42))

            for i, val in enumerate(vals):
                x0 = table_left + name_col_w + i * day_col_w
                cx = x0 + day_col_w / 2
                if not val:
                    _draw_centered(cx, cy, "-", fonts["muted"], (203, 213, 225))
                else:
                    if i >= 5 and _is_lunch_shift(val):
                        pill_bg = (254, 243, 199)
                        pill_bd = (245, 158, 11)
                        pill_tx = (146, 64, 14)
                    else:
                        pill_bg = (219, 234, 254)
                        pill_bd = (59, 130, 246)
                        pill_tx = (30, 58, 138)
                    pad_x = 10
                    pill_box = (x0 + pad_x, y0 + 11, x0 + day_col_w - pad_x, y1 - 11)
                    draw.rounded_rectangle(pill_box, radius=10, fill=pill_bg, outline=pill_bd, width=1)
                    _draw_centered(cx, cy, val, fonts["cell"], pill_tx)

    # 하단 합계 행 (요일별 인원수)
    fy0 = table_top + th_h + num_rows * row_h
    fy1 = fy0 + foot_h
    fcy = (fy0 + fy1) / 2
    draw.rectangle((table_left + 1, fy0, table_right - 1, fy1 - 1), fill=(241, 245, 249))
    draw.line([(table_left, fy0), (table_right, fy0)], fill=(148, 163, 184), width=2)
    _draw_centered(table_left + name_col_w / 2, fcy, "출근 인원", fonts["foot"], (15, 23, 42))

    for i, d in enumerate(DAY_NAMES):
        x0 = table_left + name_col_w + i * day_col_w
        cx = x0 + day_col_w / 2
        cnt = counts_by_day[d]
        cnt_color = (5, 150, 105) if cnt >= 2 else ((220, 38, 38) if cnt == 0 else (217, 119, 6))
        _draw_centered(cx, fcy, f"{cnt}명", fonts["foot"], cnt_color)

    # 세로 구분선
    draw.line([(table_left + name_col_w, table_top), (table_left + name_col_w, table_bottom)], fill=(203, 213, 225), width=2)
    for i in range(1, 7):
        vx = table_left + name_col_w + i * day_col_w
        draw.line([(vx, table_top), (vx, table_bottom)], fill=(226, 232, 240), width=1)

    # 하단 안내 문구
    draw.text(
        (margin + 6, table_bottom + 16),
        "※ 출근시간 변동 또는 불가 사유 발생 시 매니저에게 미리 연락해 주세요.",
        fill=(100, 116, 139),
        font=fonts["note"],
    )

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_schedule_png(store_title: str, monday: datetime.date, df_confirmed: pd.DataFrame) -> bytes:
    """모바일/카톡 단톡방 공유에 최적화된 고해상도 주간 시간표 PNG 이미지를 생성합니다 (동일 데이터 재렌더링 캐시)."""
    summary = summarize_daily_staff(df_confirmed)
    rows_list: list[tuple[str, tuple[str, ...]]] = []
    if df_confirmed is not None and not df_confirmed.empty:
        for _, r in df_confirmed.iterrows():
            nm = _clean_text_cell(r.get("이름", ""))
            if not nm:
                continue
            vals = tuple(normalize_time_cell(r.get(d, "")) for d in DAY_NAMES)
            if any(vals):
                rows_list.append((nm, vals))
    counts_tuple = tuple(int(summary[d]["count"]) for d in DAY_NAMES)
    return _generate_schedule_png_cached(
        str(store_title),
        monday.isoformat(),
        tuple(rows_list),
        counts_tuple,
    )


def clear_schedule_caches() -> None:
    load_schedule_rich_bundle.clear()
    load_part_identity_hints.clear()


@st.cache_data(ttl=45, show_spinner=False)
def load_part_identity_hints(db_id: str, cache_ver: int = 0) -> dict[str, dict[str, str]]:
    """
    공용 링크(bdgrill.kr/schedule) 본인 확인용으로 서버 메모리에서만 대조할
    {실근무자명: {'phone_tail4': '3086', 'birth6': '830612'}} 힌트 맵을 반환합니다.
    (절대 전체 번호·주민번호·시급을 화면에 노출하지 않습니다.)
    """
    _ = cache_ver
    if not db_id:
        return {}
    hints: dict[str, dict[str, str]] = {}
    try:
        ss = get_cached_spreadsheet(db_id)
        titles = {ws.title.strip() for ws in ss.worksheets()}
        ranges, keys = [], []
        if "파트타임" in titles:
            ranges.append("'파트타임'!A:Q")
            keys.append("파트타임")
        if "근로계약서" in titles:
            ranges.append("'근로계약서'!A:AI")
            keys.append("근로계약서")
        if not ranges:
            return {}
        res = ss.values_batch_get(ranges)
        vmap = {k: vr.get("values", []) for k, vr in zip(keys, res.get("valueRanges", []))}

        con_phone_tail: dict[str, str] = {}
        con_rows = vmap.get("근로계약서", [])
        if len(con_rows) >= 2:
            ch = [str(c).strip() for c in con_rows[0]]
            nm_i = ch.index("직원명") if "직원명" in ch else -1
            ph_i = ch.index("연락처") if "연로처" in ch else (ch.index("연락처") if "연락처" in ch else -1)
            if nm_i >= 0 and ph_i >= 0:
                for r in con_rows[1:]:
                    nm = r[nm_i].strip() if len(r) > nm_i else ""
                    ph_d = re.sub(r"\D", "", r[ph_i] if len(r) > ph_i else "")
                    if nm and len(ph_d) >= 8:
                        con_phone_tail[nm] = ph_d[-4:]

        part_rows = vmap.get("파트타임", [])
        if len(part_rows) >= 2:
            phdr = [str(c).strip() for c in part_rows[0]]
            for r in part_rows[1:]:
                d = {phdr[j]: (r[j].strip() if j < len(r) else "") for j in range(len(phdr)) if phdr[j]}
                reg_nm = d.get("이름", "").strip()
                act_nm = d.get("실근무자", "").strip()
                memo_nm = d.get("메모", "").strip()
                if not reg_nm or d.get("상태", "재직").strip() == "퇴사":
                    continue
                real_nm = act_nm or (memo_nm if (memo_nm and "퇴사" not in memo_nm and len(memo_nm) <= 5) else reg_nm)
                ph_d = re.sub(r"\D", "", d.get("연락처", ""))
                tail4 = ph_d[-4:] if len(ph_d) >= 8 else (con_phone_tail.get(real_nm) or con_phone_tail.get(reg_nm) or "")
                rrn_d = re.sub(r"\D", "", d.get("주민번호", ""))
                birth6 = rrn_d[:6] if len(rrn_d) >= 6 else ""
                hints[real_nm] = {"phone_tail4": tail4, "birth6": birth6}
    except Exception:
        pass
    return hints


def parse_target_to_config(app_cfg: dict | None) -> dict[str, dict[str, int]]:
    """환경설정의 'sched_target_to_json'에서 요일·타임별 목표 인원(T/O)을 파싱합니다."""
    out = {d: dict(DEFAULT_TARGET_TO[d]) for d in DAY_NAMES}
    raw = str((app_cfg or {}).get("sched_target_to_json") or "").strip()
    if not raw:
        return out
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            for d in DAY_NAMES:
                item = parsed.get(d)
                if isinstance(item, dict):
                    out[d]["lunch"] = max(0, min(20, int(item.get("lunch", out[d]["lunch"]) or 0)))
                    out[d]["dinner"] = max(0, min(20, int(item.get("dinner", out[d]["dinner"]) or 0)))
    except Exception:
        pass
    return out


def parse_reg_off_config(app_cfg: dict | None, active_reg_list: list[dict] | None = None) -> dict[str, list[str]]:
    """
    환경설정의 'sched_reg_off_json'에서 정규직별 주간 고정 휴무요일({이름: ['월']})을 파싱합니다.
    저장된 설정이 없는 정규직은 명부 메모(예: '월휴무', '화요일 휴무')에서 자동 추론합니다.
    """
    saved: dict[str, list[str]] = {}
    raw = str((app_cfg or {}).get("sched_reg_off_json") or "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    if isinstance(v, list):
                        saved[str(k).strip()] = [d for d in v if d in DAY_NAMES]
                    elif isinstance(v, str) and v in DAY_NAMES:
                        saved[str(k).strip()] = [v]
        except Exception:
            pass

    for emp in (active_reg_list or []):
        nm = str(emp.get("name") or "").strip()
        if not nm or nm in saved:
            continue
        memo = str(emp.get("memo") or "").strip()
        inferred = []
        for d in DAY_NAMES:
            if re.search(rf"(?<!요){d}(?:요일)?\s*휴무", memo):
                inferred.append(d)
        saved[nm] = inferred
    return saved


def resolve_weekly_reg_offs(
    monday: datetime.date,
    active_reg_list: list[dict],
    reg_off_cfg: dict[str, list[str]],
    reg_change_records: list[dict] | None = None,
) -> dict[str, list[str]]:
    """
    선택 주차의 요일별 정규직 휴무자 명단을 반환합니다.
    - 기본 고정 휴무요일(reg_off_cfg) + 해당 주 '정규직근태변동'(대체휴무·기타휴무 추가 / 추가출근 제외) 반영
    """
    dates = get_week_dates(monday)
    date_to_day = {dt.strftime("%Y-%m-%d"): DAY_NAMES[i] for i, dt in enumerate(dates)}
    active_names = {str(x.get("name") or "").strip() for x in (active_reg_list or []) if str(x.get("name") or "").strip()}

    day_offs: dict[str, list[str]] = {d: [] for d in DAY_NAMES}
    for nm, days in (reg_off_cfg or {}).items():
        if active_names and nm not in active_names:
            continue
        for d in days:
            if d in day_offs and nm not in day_offs[d]:
                day_offs[d].append(nm)

    for rec in (reg_change_records or []):
        raw_dt = str(rec.get("발생일") or "").strip()[:10].replace(".", "-").replace("/", "-")
        d_col = date_to_day.get(raw_dt)
        nm = str(rec.get("이름") or "").strip()
        gubun = str(rec.get("구분") or "").strip()
        if not d_col or not nm or (active_names and nm not in active_names):
            continue
        if any(k in gubun for k in ("휴무", "결근", "차감", "대체", "➖", "🔄")):
            tag = f"{nm}(대휴)" if "대체" in gubun else f"{nm}(휴무)"
            if nm not in day_offs[d_col] and tag not in day_offs[d_col]:
                day_offs[d_col].append(tag)
        elif "추가" in gubun or "➕" in gubun:
            day_offs[d_col] = [x for x in day_offs[d_col] if x != nm]

    return day_offs


def _hhmm_str_to_hours(hhmm: str, default_h: float) -> float:
    m = re.match(r"^(\d{1,2})\s*:\s*(\d{2})", str(hhmm or "").strip())
    if not m:
        return default_h
    return int(m.group(1)) + int(m.group(2)) / 60.0


def estimate_shift_hours(
    time_str: str,
    close_hhmm: str = "22:00",
    lunch_end_hhmm: str = "15:00",
) -> float:
    """
    스케줄 셀 문자열('17:00', '12:00/17:00', '17:00~21:30' 등)로부터 예상 근무시간(시간 단위)을 계산합니다.
    """
    clean = normalize_time_cell(time_str)
    if not clean:
        return 0.0
    close_h = _hhmm_str_to_hours(close_hhmm, 22.0)
    if close_h <= 6.0:
        close_h += 24.0
    lunch_end_h = _hhmm_str_to_hours(lunch_end_hhmm, 15.0)

    total_h = 0.0
    tokens = [tok.strip() for tok in re.split(r"[/,]+", clean) if tok.strip()]
    for tok in tokens:
        m_rng = re.match(r"^(\d{1,2}):(\d{2})\s*[~-]\s*(\d{1,2}):(\d{2})$", tok)
        if m_rng:
            sh = int(m_rng.group(1)) + int(m_rng.group(2)) / 60.0
            eh = int(m_rng.group(3)) + int(m_rng.group(4)) / 60.0
            if eh <= sh:
                eh += 24.0
            total_h += min(14.0, max(0.5, eh - sh))
            continue
        m_st = re.match(r"^(\d{1,2}):(\d{2})", tok)
        if m_st:
            sh = int(m_st.group(1)) + int(m_st.group(2)) / 60.0
            if sh < 15.0:
                dur = lunch_end_h - sh if lunch_end_h > sh else 3.0
                total_h += min(10.0, max(2.0, dur))
            else:
                dur = close_h - sh if close_h > sh else 4.5
                total_h += min(12.0, max(2.0, dur))
    return round(total_h, 2)


def estimate_weekly_labor_stats(
    df_week: pd.DataFrame,
    part_wage_map: dict[str, int],
    close_hhmm: str = "22:00",
    lunch_end_hhmm: str = "15:00",
    fallback_wage: int = 12000,
) -> dict:
    """
    [관리자 전용] 주간 배정표 기준 직원별 예상 근무시간 · 주 15시간 초과 여부 · 예상 주간 파트 인건비를 계산합니다.
    """
    per_emp: dict[str, dict] = {}
    total_shifts = 0
    total_hours = 0.0
    total_pay = 0
    over_15h_names: list[str] = []

    if df_week is not None and not df_week.empty:
        for _, r in df_week.iterrows():
            nm = _clean_text_cell(r.get("이름", ""))
            if not nm:
                continue
            emp_shifts = 0
            emp_hours = 0.0
            for d in DAY_NAMES:
                t_val = normalize_time_cell(r.get(d, ""))
                if not t_val:
                    continue
                h = estimate_shift_hours(t_val, close_hhmm=close_hhmm, lunch_end_hhmm=lunch_end_hhmm)
                if h > 0:
                    emp_shifts += 1
                    emp_hours += h
            emp_hours = round(emp_hours, 2)
            wage = int(part_wage_map.get(nm) or fallback_wage)
            est_pay = int(round(emp_hours * wage))
            is_over = emp_hours >= 15.0
            if is_over:
                over_15h_names.append(nm)
            per_emp[nm] = {
                "shifts": emp_shifts,
                "hours": emp_hours,
                "over_15h": is_over,
                "wage": wage,
                "est_pay": est_pay,
            }
            total_shifts += emp_shifts
            total_hours += emp_hours
            total_pay += est_pay

    return {
        "per_emp": per_emp,
        "total_shifts": total_shifts,
        "total_hours": round(total_hours, 1),
        "total_pay": total_pay,
        "over_15h_names": over_15h_names,
    }
