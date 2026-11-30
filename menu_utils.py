"""
================================================================================
[파일명] menu_utils.py
[역할] 분당그릴 메뉴 및 판매가 히스토리 관리 모듈
[주요 기능]
  1. 메뉴별 부위 매칭, 1인분 제공 중량(g), 판매가 시계열 히스토리(적용시작월~적용종료월) 관리
  2. 구글 스프레드시트 '메뉴_판매가이력' 탭 CRUD 및 캐싱
  3. 특정 정산월(YY.MM) 기준 부위별 유효 판매가·중량 조회 (원가변동 분석 연동)
  4. 신규 판매가 인상/변경 등록 시 이전 가격 종료월 자동 갱신
================================================================================
"""

import re
import datetime
import pandas as pd
import streamlit as st
from store_registry import get_gspread_client
from settlement_utils import normalize_ym, prev_ym, clean_int

TAB_MENU_HISTORY = "메뉴_판매가이력"
MENU_HEADERS = [
    "메뉴ID", "카테고리", "메뉴명", "매칭부위", "중량g", "판매가",
    "적용시작월", "적용종료월", "현재적용", "메모"
]


def get_default_menu_history_df() -> pd.DataFrame:
    """초기 메뉴 및 판매가 히스토리 기본 마스터 데이터셋."""
    rows = [
        ("M01", "구이", "특숙성삼겹살", "삼겹살", 180, 18000, "24.01", "99.12", "TRUE", "대표 시그니처"),
        ("M02", "구이", "특숙성목살", "목살", 180, 18000, "24.01", "99.12", "TRUE", "대표 구이"),
        ("M03", "구이", "갈매기살", "갈매기살", 180, 19000, "24.01", "99.12", "TRUE", "특수부위"),
        ("M04", "구이", "항정살", "항정살", 160, 19000, "24.01", "99.12", "TRUE", "프리미엄"),
        ("M05", "구이", "가브리살", "가브리살", 180, 19000, "24.01", "99.12", "TRUE", "특수부위"),
        ("M06", "구이", "꼬들살", "꼬들살", 180, 18000, "24.01", "99.12", "TRUE", "별미 특수부위"),
        ("M07", "구이", "늑간살", "늑간살", 180, 19000, "24.01", "99.12", "TRUE", "갈비살 특수부위"),
        ("M08", "구이", "양념갈비", "돼지갈비", 300, 20000, "24.01", "99.12", "TRUE", "특제 양념구이"),
        ("M09", "세트", "특숙성삼겹세트", "-", 500, 49000, "24.01", "99.12", "TRUE", "2~3인 세트"),
        ("M10", "세트", "특수모듬세트", "-", 500, 51000, "24.01", "99.12", "TRUE", "특수부위 3종 모듬"),
        ("M11", "더하기", "제주젓갈볶음밥", "-", 0, 9000, "24.01", "99.12", "TRUE", "식사 1순위"),
        ("M12", "더하기", "등뼈김치찌개", "-", 0, 9000, "24.01", "99.12", "TRUE", "묵은지 찌개"),
        ("M13", "더하기", "명태회비빔막국수", "-", 0, 6000, "24.01", "99.12", "TRUE", "별미 막국수"),
        ("M14", "더하기", "시골동치미막국수", "-", 0, 6000, "24.01", "99.12", "TRUE", "동치미 물막국수"),
        ("M15", "더하기", "계란찜", "-", 0, 4000, "24.01", "99.12", "TRUE", "곁들임 사이드"),
    ]
    return pd.DataFrame(rows, columns=MENU_HEADERS)


@st.cache_data(ttl=180, show_spinner=False)
def load_menu_history(db_id: str) -> pd.DataFrame:
    """구글 시트 '메뉴_판매가이력' 탭 로드 (없으면 탭 자동 생성 후 기본값 반환)."""
    if not db_id:
        return get_default_menu_history_df()

    try:
        gc = get_gspread_client()
        ss = gc.open_by_key(db_id)
        existing_titles = [ws.title.strip() for ws in ss.worksheets()]

        if TAB_MENU_HISTORY not in existing_titles:
            # 탭 자동 신설 및 기본값 시드
            ws = ss.add_worksheet(title=TAB_MENU_HISTORY, rows=100, cols=12)
            default_df = get_default_menu_history_df()
            rows_to_save = [MENU_HEADERS] + default_df.astype(str).values.tolist()
            ws.update(values=rows_to_save, range_name="A1")
            return default_df

        ws = ss.worksheet(TAB_MENU_HISTORY)
        values = ws.get_all_values()
        if len(values) < 2:
            default_df = get_default_menu_history_df()
            rows_to_save = [MENU_HEADERS] + default_df.astype(str).values.tolist()
            ws.update(values=rows_to_save, range_name="A1")
            return default_df

        raw_headers = [str(c).strip() for c in values[0]]
        data = []
        for r in values[1:]:
            if not any(str(c).strip() for c in r):
                continue
            rec = {}
            for idx, h in enumerate(MENU_HEADERS):
                if h in raw_headers:
                    ci = raw_headers.index(h)
                    rec[h] = r[ci] if ci < len(r) else ""
                else:
                    rec[h] = r[idx] if idx < len(r) else ""
            data.append(rec)

        df = pd.DataFrame(data, columns=MENU_HEADERS)
        if not df.empty:
            df["중량g"] = df["중량g"].apply(clean_int)
            df["판매가"] = df["판매가"].apply(clean_int)
            df["적용시작월"] = df["적용시작월"].apply(normalize_ym)
            df["적용종료월"] = df["적용종료월"].apply(lambda v: "99.12" if str(v).strip() in ("", "-", "9999.12") else normalize_ym(v))
            df["현재적용"] = df["현재적용"].astype(str).str.upper() == "TRUE"
        return df
    except Exception as e:
        st.warning(f"메뉴_판매가이력 로드 실패 (기본값 사용): {e}")
        return get_default_menu_history_df()


def save_menu_history(db_id: str, df: pd.DataFrame) -> bool:
    """메뉴_판매가이력 데이터프레임을 구글 시트에 일괄 저장하고 캐시 무효화."""
    if not db_id or df is None:
        return False
    try:
        gc = get_gspread_client()
        ss = gc.open_by_key(db_id)
        existing_titles = [ws.title.strip() for ws in ss.worksheets()]
        if TAB_MENU_HISTORY not in existing_titles:
            ws = ss.add_worksheet(title=TAB_MENU_HISTORY, rows=max(100, len(df) + 20), cols=12)
        else:
            ws = ss.worksheet(TAB_MENU_HISTORY)

        df_save = df.copy()
        for col in MENU_HEADERS:
            if col not in df_save.columns:
                df_save[col] = ""
        df_save = df_save[MENU_HEADERS]

        df_save["현재적용"] = df_save["현재적용"].apply(lambda v: "TRUE" if bool(v) else "FALSE")
        df_save["적용시작월"] = df_save["적용시작월"].apply(normalize_ym)
        df_save["적용종료월"] = df_save["적용종료월"].apply(lambda v: "99.12" if str(v).strip() in ("", "-", "9999.12") else normalize_ym(v))

        out_rows = [MENU_HEADERS] + df_save.astype(str).values.tolist()
        ws.clear()
        ws.update(values=out_rows, range_name="A1")
        load_menu_history.clear()
        return True
    except Exception as e:
        st.error(f"메뉴_판매가이력 저장 실패: {e}")
        return False


def add_price_change(
    db_id: str,
    menu_id: str,
    new_price: int,
    start_ym: str,
    new_weight: int | None = None,
    memo: str = "",
) -> tuple[bool, str]:
    """
    특정 메뉴의 판매가 인상/변경을 등록합니다.
    - 기존 현재적용 중인 레코드의 적용종료월을 (start_ym의 전월)로 마감 처리
    - 새 레코드를 start_ym ~ 99.12 기간으로 추가 등록
    """
    df = load_menu_history(db_id)
    if df.empty:
        return False, "메뉴 데이터를 불러올 수 없습니다."

    norm_start = normalize_ym(start_ym)
    if not re.match(r"^\d{2}\.\d{2}$", norm_start):
        return False, "적용 시작월 형식이 올바르지 않습니다. (예: 26.12)"

    mask_target = (df["메뉴ID"] == menu_id) & (df["현재적용"] == True)
    if not mask_target.any():
        # 혹시 현재적용 플래그가 없더라도 ID 일치하는 최신 항목 탐색
        mask_id = df["메뉴ID"] == menu_id
        if not mask_id.any():
            return False, f"메뉴ID '{menu_id}'를 찾을 수 없습니다."
        idx_target = df[mask_id].index[-1]
    else:
        idx_target = df[mask_target].index[-1]

    old_row = df.loc[idx_target].to_dict()
    old_start = str(old_row.get("적용시작월", "24.01")).strip()

    if norm_start <= old_start:
        return False, f"신규 적용 시작월({norm_start})은 기존 시작월({old_start})보다 이후여야 합니다."

    # 1. 이전 레코드 마감
    end_ym = prev_ym(norm_start)
    df.loc[idx_target, "적용종료월"] = end_ym
    df.loc[idx_target, "현재적용"] = False

    # 2. 신규 레코드 생성
    weight_val = new_weight if (new_weight is not None and new_weight > 0) else clean_int(old_row.get("중량g", 180))
    new_rec = {
        "메뉴ID": menu_id,
        "카테고리": old_row.get("카테고리", "구이"),
        "메뉴명": old_row.get("메뉴명", ""),
        "매칭부위": old_row.get("매칭부위", "-"),
        "중량g": weight_val,
        "판매가": clean_int(new_price),
        "적용시작월": norm_start,
        "적용종료월": "99.12",
        "현재적용": True,
        "메모": memo or f"{norm_start} 판매가 변경",
    }
    df = pd.concat([df, pd.DataFrame([new_rec])], ignore_index=True)

    ok = save_menu_history(db_id, df)
    if ok:
        return True, f"[{old_row.get('메뉴명')}] {norm_start}부터 판매가 {new_price:,}원(기존 {clean_int(old_row.get('판매가')):,}원은 {end_ym}까지 마감)으로 성공적으로 등록되었습니다."
    return False, "저장 중 오류가 발생했습니다."


def get_meat_price_and_weight(
    df_menu_history: pd.DataFrame,
    part_name: str,
    ym: str,
    fallback_weight: int = 180,
    fallback_price: int = 18000,
) -> tuple[int, int]:
    """
    특정 정산월(ym)과 부위명(part_name)에 해당하는 1인분 중량(g)과 유효 판매가를 반환합니다.
    - 매칭부위가 일치하거나 메뉴명에 부위명이 포함된 항목 중 적용 기간(적용시작월 <= ym <= 적용종료월)인 레코드 탐색
    """
    if df_menu_history is None or df_menu_history.empty:
        return fallback_weight, fallback_price

    norm_ym = normalize_ym(ym)
    clean_part = str(part_name).strip()

    # 1순위: '구이' 카테고리 우선 탐색 (세트 메뉴 제외)
    gui_df = df_menu_history[df_menu_history["카테고리"] == "구이"] if "카테고리" in df_menu_history.columns else df_menu_history
    sub = gui_df[gui_df["매칭부위"] == clean_part] if not gui_df.empty else pd.DataFrame()
    if sub.empty and not gui_df.empty:
        sub = gui_df[gui_df["메뉴명"].str.contains(clean_part, na=False)]

    # 2순위: 전체 메뉴 중 매칭
    if sub.empty:
        sub = df_menu_history[df_menu_history["매칭부위"] == clean_part]
    if sub.empty:
        sub = df_menu_history[df_menu_history["메뉴명"].str.contains(clean_part, na=False)]

    if sub.empty:
        return fallback_weight, fallback_price

    # 기간 매칭 (적용시작월 <= norm_ym <= 적용종료월)
    for _, r in sub.iterrows():
        s_ym = normalize_ym(r.get("적용시작월", "00.01"))
        e_ym = normalize_ym(r.get("적용종료월", "99.12"))
        if s_ym <= norm_ym <= e_ym:
            w = clean_int(r.get("중량g", fallback_weight))
            p = clean_int(r.get("판매가", fallback_price))
            return (w if w > 0 else fallback_weight), (p if p > 0 else fallback_price)

    # 기간 매칭 실패 시 가장 최신(마지막) 레코드 또는 현재적용 레코드 사용
    curr = sub[sub["현재적용"] == True]
    row = curr.iloc[-1] if not curr.empty else sub.iloc[-1]
    w = clean_int(row.get("중량g", fallback_weight))
    p = clean_int(row.get("판매가", fallback_price))
    return (w if w > 0 else fallback_weight), (p if p > 0 else fallback_price)
