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

import io
import json
import re
import datetime
import pandas as pd
import streamlit as st
from store_registry import (
    get_cached_spreadsheet,
    get_db_cache_version,
    bump_db_cache_version,
    col_index_to_letter,
)
from settlement_utils import (
    MEAT_MENU_SPECS,
    MEAT_ALIAS_MAP,
    normalize_ym,
    prev_ym,
    clean_int,
    clean_float,
    _clean_str,
    _clean_bool,
)

TAB_MENU_HISTORY = "메뉴_판매가이력"
MENU_HEADERS = [
    "메뉴ID", "카테고리", "메뉴명", "매칭부위", "중량g", "판매가",
    "적용시작월", "적용종료월", "현재적용", "메모"
]

TAB_MENU_SALES = "월별_메뉴판매량"
MENU_SALES_HEADERS = [
    "정산월", "메뉴명", "판매수량", "매출액", "출처", "메모"
]

DEFAULT_SET_RECIPES: dict[str, dict[str, int]] = {
    "특숙성삼겹세트": {"삼겹살": 250, "목살": 250},
    "특수모듬세트": {"가브리살": 170, "갈매기살": 170, "늑간살": 160},
}

_SET_NAME_ALIASES = {
    "특숙성삼겹세트": "특숙성삼겹세트",
    "특숙성삼겹목살세트": "특숙성삼겹세트",
    "삼겹목살세트": "특숙성삼겹세트",
    "삼겹세트": "특숙성삼겹세트",
    "특숙성세트": "특숙성삼겹세트",
    "특수모듬세트": "특수모듬세트",
    "특수모둠세트": "특수모듬세트",
    "특수부위모듬세트": "특수모듬세트",
    "특수부위모둠세트": "특수모듬세트",
    "특수세트": "특수모듬세트",
    "특수부위세트": "특수모듬세트",
    "모듬세트": "특수모듬세트",
    "모둠세트": "특수모듬세트",
}

_CUT_KEYWORDS = [
    ("삼겹살", ["특숙성삼겹", "숙성삼겹", "삼겹살", "삼겹"]),
    ("목살", ["특숙성목살", "숙성목살", "목살"]),
    ("갈매기살", ["통갈매기", "갈매기살", "갈매기"]),
    ("항정살", ["항정살", "항정"]),
    ("가브리살", ["가브리살", "가브리", "등겹살"]),
    ("꼬들살", ["꼬들살", "꼬들", "뒷고기"]),
    ("늑간살", ["갈비사잇살", "갈비사이살", "늑간살", "늑간"]),
    ("돼지갈비", ["수제양념갈비", "양념갈비", "돼지갈비", "양념돼지갈비"]),
]


def get_default_menu_history_df() -> pd.DataFrame:
    """초기 메뉴 및 판매가 히스토리 기본 마스터 데이터셋."""
    rows = [
        ("M01", "구이", "특숙성삼겹살", "삼겹살", 180, 18000, "24.01", "99.12", "TRUE", "대표 시그니처"),
        ("M02", "구이", "특숙성목살", "목살", 180, 18000, "24.01", "99.12", "TRUE", "대표 구이"),
        ("M03", "구이", "갈매기살", "갈매기살", 180, 19000, "24.01", "99.12", "TRUE", "특수부위"),
        ("M04", "구이", "항정살", "항정살", 160, 19000, "24.01", "99.12", "TRUE", "프리미엄"),
        ("M05", "구이", "가브리살", "가브리살", 180, 20000, "24.01", "99.12", "TRUE", "특수부위"),
        ("M06", "구이", "꼬들살", "꼬들살", 180, 18000, "24.01", "99.12", "TRUE", "별미 특수부위"),
        ("M07", "구이", "늑간살", "늑간살", 180, 19000, "24.01", "99.12", "TRUE", "갈비살 특수부위"),
        ("M08", "구이", "양념갈비", "돼지갈비", 300, 20000, "24.01", "99.12", "TRUE", "특제 양념구이"),
        ("M09", "세트", "특숙성삼겹세트", "-", 500, 48000, "24.01", "99.12", "TRUE", "2~3인 세트"),
        ("M10", "세트", "특수모듬세트", "-", 500, 51000, "24.01", "99.12", "TRUE", "특수부위 3종 모듬"),
        ("M11", "더하기", "제주젓갈볶음밥", "-", 0, 9000, "24.01", "99.12", "TRUE", "식사 1순위"),
        ("M12", "더하기", "등뼈김치찌개", "-", 0, 9000, "24.01", "99.12", "TRUE", "묵은지 찌개"),
        ("M13", "더하기", "명태회비빔막국수", "-", 0, 6000, "24.01", "99.12", "TRUE", "별미 막국수"),
        ("M14", "더하기", "시골동치미막국수", "-", 0, 6000, "24.01", "99.12", "TRUE", "동치미 물막국수"),
        ("M15", "더하기", "계란찜", "-", 0, 4000, "24.01", "99.12", "TRUE", "곁들임 사이드"),
    ]
    return pd.DataFrame(rows, columns=MENU_HEADERS)


def _safe_write_menu_ws(ws, rows: list[list]) -> None:
    """ws.clear() 없이 새 데이터를 A1부터 덮어쓴 뒤 잔여 행만 안전하게 비웁니다."""
    old_row_cnt = len(ws.get_all_values())
    max_cols = max((len(r) for r in rows), default=1)
    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    new_row_cnt = len(rows)
    if old_row_cnt > new_row_cnt:
        end_col = col_index_to_letter(max(max_cols, ws.col_count))
        ws.batch_clear([f"A{new_row_cnt + 1}:{end_col}{old_row_cnt}"])


def _fetch_menu_history_live(db_id: str) -> pd.DataFrame:
    """구글 시트 '메뉴_판매가이력' 탭 실시간 로드 (오류 시 예외 전파하여 빈/기본값 캐시 오염 방지)."""
    if not db_id:
        return get_default_menu_history_df()

    ss = get_cached_spreadsheet(db_id)
    existing_titles = [ws.title.strip() for ws in ss.worksheets()]

    if TAB_MENU_HISTORY not in existing_titles:
        ws = ss.add_worksheet(title=TAB_MENU_HISTORY, rows=100, cols=12)
        default_df = get_default_menu_history_df()
        rows_to_save = [MENU_HEADERS] + default_df.astype(str).values.tolist()
        ws.update(values=rows_to_save, range_name="A1", value_input_option="RAW")
        return default_df

    ws = ss.worksheet(TAB_MENU_HISTORY)
    values = ws.get_all_values()
    if len(values) < 2:
        default_df = get_default_menu_history_df()
        rows_to_save = [MENU_HEADERS] + default_df.astype(str).values.tolist()
        ws.update(values=rows_to_save, range_name="A1", value_input_option="RAW")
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
        df["적용종료월"] = df["적용종료월"].apply(
            lambda v: "99.12" if _clean_str(v) in ("", "-", "9999.12") else (normalize_ym(v) or "99.12")
        )
        df["현재적용"] = df["현재적용"].apply(_clean_bool)
    return df


@st.cache_data(ttl=180, show_spinner=False)
def _load_menu_history_cached(db_id: str, cache_ver: int = 0) -> pd.DataFrame:
    _ = cache_ver
    return _fetch_menu_history_live(db_id)


def load_menu_history(db_id: str) -> pd.DataFrame:
    """구글 시트 '메뉴_판매가이력' 탭 로드 (없으면 탭 자동 생성 후 기본값 반환)."""
    if not db_id:
        return get_default_menu_history_df()
    try:
        return _load_menu_history_cached(db_id, get_db_cache_version(db_id))
    except Exception as e:
        st.warning(f"메뉴_판매가이력 로드 실패 (기본값 사용): {e}")
        return get_default_menu_history_df()


load_menu_history.clear = _load_menu_history_cached.clear


def save_menu_history(db_id: str, df: pd.DataFrame) -> bool:
    """메뉴_판매가이력 데이터프레임을 구글 시트에 일괄 저장하고 캐시 무효화."""
    if not db_id or df is None:
        return False
    try:
        ss = get_cached_spreadsheet(db_id)
        existing_titles = [ws.title.strip() for ws in ss.worksheets()]
        if TAB_MENU_HISTORY not in existing_titles:
            ws = ss.add_worksheet(title=TAB_MENU_HISTORY, rows=max(100, len(df) + 20), cols=12)
        else:
            ws = ss.worksheet(TAB_MENU_HISTORY)

        out_rows = [MENU_HEADERS]
        for _, r in df.iterrows():
            m_id = _clean_str(r.get("메뉴ID", ""))
            m_nm = _clean_str(r.get("메뉴명", ""))
            if not m_id and not m_nm:
                continue
            cat = _clean_str(r.get("카테고리", "")) or "구이"
            part = _clean_str(r.get("매칭부위", "")) or "-"
            w_g = int(clean_int(r.get("중량g", 0)))
            price = int(clean_int(r.get("판매가", 0)))
            s_ym = normalize_ym(r.get("적용시작월", "")) or "24.01"
            raw_end = _clean_str(r.get("적용종료월", ""))
            e_ym = "99.12" if raw_end in ("", "-", "9999.12") else (normalize_ym(raw_end) or "99.12")
            is_cur = "TRUE" if _clean_bool(r.get("현재적용", False)) else "FALSE"
            memo = _clean_str(r.get("메모", ""))
            out_rows.append([m_id, cat, m_nm, part, w_g, price, s_ym, e_ym, is_cur, memo])

        _safe_write_menu_ws(ws, out_rows)
        _load_menu_history_cached.clear()
        bump_db_cache_version(db_id)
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


# =========================================================================
# 2. 세트 구성 · 부위 매칭 · 월별 메뉴 판매량 시트 CRUD
# =========================================================================
def _norm_key(text: str) -> str:
    s = re.sub(r"\([^)]*\)", "", str(text or "")).strip().lower()
    s = re.sub(r"\*[^*]*\*", "", s)
    s = s.replace("set", "세트")
    return re.sub(r"[\s_\-·.,/()\[\]+*]+", "", s)


def parse_set_recipes(app_cfg: dict | None) -> dict[str, dict[str, int]]:
    """환경설정의 meat_set_recipes_json을 파싱하거나 기본 세트 구성(g)을 반환합니다."""
    recipes = {k: dict(v) for k, v in DEFAULT_SET_RECIPES.items()}
    if not app_cfg:
        return recipes
    raw = str(app_cfg.get("meat_set_recipes_json", "")).strip()
    if not raw:
        return recipes
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            parsed: dict[str, dict[str, int]] = {}
            for s_name, cuts in loaded.items():
                sn = str(s_name).strip()
                if not sn or not isinstance(cuts, dict):
                    continue
                cut_map = {}
                for c_nm, g_val in cuts.items():
                    g = clean_int(g_val)
                    if str(c_nm).strip() and g > 0:
                        cut_map[str(c_nm).strip()] = g
                if cut_map:
                    parsed[sn] = cut_map
            if parsed:
                return parsed
    except Exception:
        pass
    return recipes


def serialize_set_recipes(recipes: dict[str, dict[str, int]]) -> str:
    return json.dumps(recipes, ensure_ascii=False)


def resolve_menu_cut_grams(
    menu_name: str,
    df_menu_history: pd.DataFrame | None,
    ym: str,
    set_recipes: dict[str, dict[str, int]] | None = None,
) -> tuple[str, dict[str, int]]:
    """
    POS 메뉴명을 분석하여 (분류라벨, {부위명: 중량g})를 반환합니다.
    - 세트 메뉴: ('세트', {'삼겹살': 250, '목살': 250})
    - 단품 구이: ('단품', {'삼겹살': 180})
    - 식사/주류/음료 등 비고기: ('비고기', {})
    """
    raw_name = str(menu_name or "").strip()
    if not raw_name:
        return "비고기", {}

    nk = _norm_key(raw_name)
    recipes = set_recipes or DEFAULT_SET_RECIPES

    # 1) 세트 메뉴 우선 매칭 (사용자 등록 세트명 및 별칭 — 단품이 세트명의 부분문자열로 오매칭되지 않도록 역방향 제외)
    for set_nm, cut_grams in recipes.items():
        snk = _norm_key(set_nm)
        if snk and (nk == snk or (len(snk) >= 4 and snk in nk)):
            return "세트", dict(cut_grams)

    for alias_k, canonical_set in _SET_NAME_ALIASES.items():
        if alias_k in nk and canonical_set in recipes:
            return "세트", dict(recipes[canonical_set])

    # 2) 메뉴 마스터(메뉴_판매가이력) 직접 매칭
    if df_menu_history is not None and not df_menu_history.empty:
        norm_ym = normalize_ym(ym)
        for _, r in df_menu_history.iterrows():
            mn = str(r.get("메뉴명", "")).strip()
            if not mn:
                continue
            mnk = _norm_key(mn)
            if nk == mnk or (len(mnk) >= 3 and mnk in nk):
                cat = str(r.get("카테고리", "")).strip()
                part = str(r.get("매칭부위", "")).strip()
                if cat == "구이" and part and part != "-":
                    s_ym = normalize_ym(r.get("적용시작월", "00.01"))
                    e_ym = normalize_ym(r.get("적용종료월", "99.12"))
                    if s_ym <= norm_ym <= e_ym or bool(r.get("현재적용", False)):
                        w = clean_int(r.get("중량g", 180)) or 180
                        return "단품", {part: w}
                elif cat in ("더하기", "식사", "사이드", "주류", "음료"):
                    return "비고기", {}

    # 3) 부위 키워드 자동 매칭 (사이드/식사/주류 키워드 제외)
    non_meat_hints = (
        "볶음밥", "김치찌개", "된장찌개", "찌개", "막국수", "냉면", "국수",
        "계란찜", "공기밥", "공깃밥", "밥", "라면", "소주", "맥주", "하이볼",
        "콜라", "사이다", "음료", "주류", "생수", "술", "참이슬", "처음처럼",
        "새로", "테라", "카스", "켈리", "진로", "청하", "복분자", "막걸리",
    )
    if any(h in nk for h in non_meat_hints):
        return "비고기", {}

    for part_name, kws in _CUT_KEYWORDS:
        if any(kw in nk for kw in kws):
            spec = next((sp for sp in MEAT_MENU_SPECS if sp["부위명"] == part_name), {"중량g": 180, "판매가": 18000})
            w, _ = get_meat_price_and_weight(
                df_menu_history,
                part_name,
                ym,
                fallback_weight=spec["중량g"],
                fallback_price=spec["판매가"],
            )
            # 반접시/추가 등 반량 메뉴 추정 보정
            if "반접시" in nk or "반인분" in nk:
                w = max(50, w // 2)
            return "단품", {part_name: w}

    return "비고기", {}


def _fetch_menu_sales_live(db_id: str) -> pd.DataFrame:
    """구글 시트 '월별_메뉴판매량' 실시간 로드 (API 오류 시 예외를 전파하여 빈 데이터 캐시/덮어쓰기 차단)."""
    empty_df = pd.DataFrame(columns=MENU_SALES_HEADERS)
    if not db_id:
        return empty_df
    ss = get_cached_spreadsheet(db_id)
    titles = {ws.title.strip() for ws in ss.worksheets()}
    if TAB_MENU_SALES not in titles:
        return empty_df
    ws = ss.worksheet(TAB_MENU_SALES)
    vals = ws.get_all_values()
    if len(vals) <= 1:
        return empty_df

    raw_hdr = [str(c).strip() for c in vals[0]]
    idx_map = {h: i for i, h in enumerate(raw_hdr)}
    recs = []
    for r in vals[1:]:
        if not any(str(x).strip() for x in r):
            continue
        rec = {}
        for h in MENU_SALES_HEADERS:
            ci = idx_map.get(h)
            rec[h] = _clean_str(r[ci]) if (ci is not None and ci < len(r)) else ""
        recs.append(rec)
    if not recs:
        return empty_df

    df = pd.DataFrame(recs, columns=MENU_SALES_HEADERS)
    df["정산월"] = df["정산월"].apply(normalize_ym)
    df["메뉴명"] = df["메뉴명"].apply(_clean_str)
    df["판매수량"] = df["판매수량"].apply(clean_int)
    df["매출액"] = df["매출액"].apply(clean_int)
    df = df[(df["정산월"] != "") & (df["메뉴명"] != "")].reset_index(drop=True)
    return df


@st.cache_data(ttl=120, show_spinner=False)
def _load_menu_sales_cached(db_id: str, cache_ver: int = 0) -> pd.DataFrame:
    _ = cache_ver
    return _fetch_menu_sales_live(db_id)


def load_menu_sales(db_id: str) -> pd.DataFrame:
    """구글 시트 '월별_메뉴판매량' 탭에서 전체 월별 메뉴 판매 수량·매출액을 로드합니다."""
    if not db_id:
        return pd.DataFrame(columns=MENU_SALES_HEADERS)
    try:
        return _load_menu_sales_cached(db_id, get_db_cache_version(db_id))
    except Exception:
        return pd.DataFrame(columns=MENU_SALES_HEADERS)


load_menu_sales.clear = _load_menu_sales_cached.clear


def upsert_month_menu_sales(
    db_id: str,
    ym: str,
    df_month: pd.DataFrame,
    default_source: str = "수동입력",
) -> int:
    """특정 정산월(YY.MM)의 메뉴별 판매량을 구글 시트 '월별_메뉴판매량' 탭에 교체 저장합니다."""
    if not db_id:
        return 0
    norm_ym = normalize_ym(ym)
    if not norm_ym:
        return 0
    ss = get_cached_spreadsheet(db_id)
    titles = {ws.title.strip() for ws in ss.worksheets()}
    if TAB_MENU_SALES in titles:
        ws = ss.worksheet(TAB_MENU_SALES)
    else:
        ws = ss.add_worksheet(title=TAB_MENU_SALES, rows=400, cols=10)

    # 반드시 캐시가 아닌 실시간 시트 원본을 읽어 타 정산월 유실 방지
    existing = _fetch_menu_sales_live(db_id)
    kept = existing[existing["정산월"] != norm_ym].copy() if not existing.empty else pd.DataFrame(columns=MENU_SALES_HEADERS)

    new_rows = []
    if df_month is not None and not df_month.empty:
        for _, r in df_month.iterrows():
            nm = _clean_str(r.get("메뉴명", ""))
            qty = clean_int(r.get("판매수량", 0))
            rev = clean_int(r.get("매출액", 0))
            if not nm or (qty <= 0 and rev <= 0):
                continue
            src = _clean_str(r.get("출처", "")) or default_source
            memo = _clean_str(r.get("메모", ""))
            new_rows.append(
                {
                    "정산월": norm_ym,
                    "메뉴명": nm,
                    "판매수량": qty,
                    "매출액": rev,
                    "출처": src,
                    "메모": memo,
                }
            )

    df_new = pd.DataFrame(new_rows, columns=MENU_SALES_HEADERS)
    merged = pd.concat([kept, df_new], ignore_index=True)
    if not merged.empty:
        merged = merged.sort_values(by=["정산월", "매출액", "판매수량"], ascending=[False, False, False]).reset_index(drop=True)

    out_rows = [MENU_SALES_HEADERS]
    for _, r in merged.iterrows():
        out_rows.append(
            [
                _clean_str(r["정산월"]),
                _clean_str(r["메뉴명"]),
                int(clean_int(r["판매수량"])),
                int(clean_int(r["매출액"])),
                _clean_str(r["출처"]),
                _clean_str(r["메모"]),
            ]
        )

    _safe_write_menu_ws(ws, out_rows)
    _load_menu_sales_cached.clear()
    bump_db_cache_version(db_id)
    return len(new_rows)


# =========================================================================
# 3. OK포스 상품별 매출 엑셀 / CSV 스마트 파서
# =========================================================================
def parse_okpos_menu_sales_file(
    file_bytes: bytes,
    filename: str,
    df_menu_history: pd.DataFrame | None = None,
    ym: str = "26.12",
    set_recipes: dict[str, dict[str, int]] | None = None,
) -> tuple[pd.DataFrame, str]:
    """
    OK포스 '상품별 매출현황' 엑셀(.xlsx/.xls) 또는 CSV 파일을 자동 파싱합니다.
    반환: (파싱 DataFrame[메뉴명, 판매수량, 매출액, 매칭구분, 비고], 안내메시지)
    """
    ext = (filename or "").lower().rsplit(".", 1)[-1] if "." in (filename or "") else ""
    raw_df = None
    last_err = None
    if ext == "csv":
        for enc in ("utf-8-sig", "cp949", "euc-kr", "utf-8"):
            try:
                raw_df = pd.read_csv(io.BytesIO(file_bytes), header=None, encoding=enc)
                break
            except Exception as e:
                last_err = e
    else:
        try:
            raw_df = pd.read_excel(io.BytesIO(file_bytes), header=None)
        except Exception as e:
            last_err = e
            # 한국 POS(.xls) 특유의 HTML 테이블 또는 탭 구분 텍스트(TSV) 폴백
            for enc in ("utf-8-sig", "cp949", "euc-kr", "utf-8"):
                try:
                    tables = pd.read_html(io.BytesIO(file_bytes), header=None, encoding=enc)
                    if tables:
                        raw_df = max(tables, key=lambda t: t.shape[0] * t.shape[1])
                        break
                except Exception:
                    pass
                try:
                    cand = pd.read_csv(io.BytesIO(file_bytes), sep="\t", header=None, encoding=enc)
                    if cand is not None and cand.shape[1] >= 2:
                        raw_df = cand
                        break
                except Exception:
                    pass

    if raw_df is None:
        return pd.DataFrame(), f"파일을 읽지 못했습니다: {last_err}"
    if raw_df.empty:
        return pd.DataFrame(), "파일에 데이터가 없습니다."

    # 헤더 행 탐색 (상단 25행 이내 · 우선순위 키워드 순 매칭으로 '상품분류'/'할인수량' 오매칭 차단)
    name_kws = ("상품명", "메뉴명", "품목명", "품명", "상품")
    name_excl = ("코드", "분류", "바코드", "상품권", "그룹")
    qty_kws = ("판매수량", "주문수량", "판매건수", "수량", "건수")
    qty_excl = ("취소", "할인", "반품", "서비스", "객수", "단가", "비율", "구성비")
    rev_kws = ("실매출액", "실매출", "순매출", "매출액", "총매출", "판매금액", "결제금액", "금액")
    rev_excl = ("할인", "취소", "반품", "단가", "비율", "점유", "구성비", "부가세", "세액")

    hdr_row = None
    col_name = col_qty = col_rev = None
    max_scan = min(25, len(raw_df))
    for r_idx in range(max_scan):
        cells = [re.sub(r"\s+", "", _clean_str(v)) for v in raw_df.iloc[r_idx].tolist()]
        n_idx = None
        for kw in name_kws:
            n_idx = next((i for i, c in enumerate(cells) if kw in c and not any(ex in c for ex in name_excl)), None)
            if n_idx is not None:
                break
        q_idx = None
        for kw in qty_kws:
            q_idx = next(
                (i for i, c in enumerate(cells) if i != n_idx and kw in c and not any(ex in c for ex in qty_excl)),
                None,
            )
            if q_idx is not None:
                break
        if n_idx is not None and q_idx is not None:
            r_idx_col = None
            for kw in rev_kws:
                r_idx_col = next(
                    (
                        i
                        for i, c in enumerate(cells)
                        if i not in (n_idx, q_idx) and kw in c and not any(ex in c for ex in rev_excl)
                    ),
                    None,
                )
                if r_idx_col is not None:
                    break
            hdr_row = r_idx
            col_name, col_qty, col_rev = n_idx, q_idx, r_idx_col
            break

    if hdr_row is None or col_name is None or col_qty is None:
        return pd.DataFrame(), "OK포스 상품명·판매수량 헤더 열을 찾지 못했습니다. (상품명, 수량 컬럼이 포함된 엑셀인지 확인해 주세요.)"

    skip_names = {"합계", "소계", "총계", "전체", "total", "subtotal", "nan", ""}
    agg: dict[str, dict[str, int]] = {}
    for idx in range(hdr_row + 1, len(raw_df)):
        row = raw_df.iloc[idx].tolist()
        if col_name >= len(row) or col_qty >= len(row):
            continue
        nm = str(row[col_name] if pd.notna(row[col_name]) else "").strip()
        if not nm or nm.lower() in skip_names or nm.startswith("합계") or nm.startswith("소계") or nm.startswith("총계"):
            continue
        qty = clean_int(row[col_qty])
        rev = clean_int(row[col_rev]) if (col_rev is not None and col_rev < len(row)) else 0
        if qty <= 0 and rev <= 0:
            continue
        if nm not in agg:
            agg[nm] = {"판매수량": 0, "매출액": 0}
        agg[nm]["판매수량"] += qty
        agg[nm]["매출액"] += rev

    if not agg:
        return pd.DataFrame(), "유효한 상품 판매 행을 찾지 못했습니다."

    parsed_rows = []
    meat_cnt = 0
    for nm, vals in agg.items():
        kind, cuts = resolve_menu_cut_grams(nm, df_menu_history, ym, set_recipes=set_recipes)
        if cuts:
            meat_cnt += 1
            cut_desc = " + ".join(f"{c} {g}g" for c, g in cuts.items())
            match_lbl = f"{kind} ({cut_desc})"
        else:
            match_lbl = "비고기/사이드"
        parsed_rows.append(
            {
                "메뉴명": nm,
                "판매수량": vals["판매수량"],
                "매출액": vals["매출액"],
                "매칭구분": match_lbl,
                "출처": "OK포스엑셀",
                "메모": "",
            }
        )

    out_df = pd.DataFrame(parsed_rows).sort_values(by=["매출액", "판매수량"], ascending=False).reset_index(drop=True)
    return out_df, f"총 {len(out_df)}개 메뉴 파싱 완료 (고기 메뉴 {meat_cnt}종 자동 매칭)"


# =========================================================================
# 4. 고기 부위별 원가율 · 실측 로스율 · 매출대비 로스비용 · 경보 분석 엔진
# =========================================================================
# 분당그릴 2025년 1년 통째 누적 실측 기준 로스율(%) 및 계절 피크(2월 저점→8월 고점) 상승폭(%)
BASELINE_MEASURED_LOSS_PCT: dict[str, float] = {
    "삼겹살": 35.3,
    "목살": 29.4,
    "갈매기살": 30.1,
    "가브리살": 39.1,
    "항정살": 32.5,
    "꼬들살": 30.0,
    "늑간살": 30.0,
    "돼지갈비": 25.0,
}

SEASONAL_PEAK_SURGE_PCT: dict[str, float] = {
    "삼겹살": 35.3,
    "목살": 41.3,
    "갈매기살": 63.6,
    "가브리살": 74.7,
    "항정살": 58.3,
    "꼬들살": 40.0,
    "늑간살": 45.0,
    "돼지갈비": 25.0,
}


def _prev_year_ym(ym: str) -> str:
    n = normalize_ym(ym)
    m = re.match(r"^(\d{2})\.(\d{2})$", n)
    if not m:
        return ""
    yy, mm = int(m.group(1)), int(m.group(2))
    return f"{yy - 1:02d}.{mm:02d}"


def infer_price_source(df_meat_sub: pd.DataFrame) -> str:
    """월말정산_고기원가 행들의 단가 출처(원장 가중평균 vs 월말 수기)를 판별합니다."""
    if df_meat_sub is None or df_meat_sub.empty:
        return "미입력"
    has_weighted = False
    has_manual = False
    for _, r in df_meat_sub.iterrows():
        up = clean_int(r.get("kg단가", 0))
        if up <= 0:
            continue
        src = str(r.get("단가출처", "")).strip()
        if "가중" in src or "원장" in src:
            has_weighted = True
        elif "수기" in src or "월말" in src:
            has_manual = True
        else:
            # 출처 미기록 과거 행: 500원 단위 배수가 아니면 원장 가중평균(10원/1원 정밀도)으로 추정
            if up % 500 != 0:
                has_weighted = True
            else:
                has_manual = True
    if has_weighted and has_manual:
        return "가중평균·수기 혼합"
    if has_weighted:
        return "원장 가중평균"
    if has_manual:
        return "월말 수기"
    return "미입력"


def calc_alert_unit_prices(sell_price: int, weight_g: int, loss_pct: float) -> tuple[int, int]:
    """
    현재 판매가·정량·로스율 기준으로 실질 원가율이 33%(주의) / 38%(위험)에 도달하는
    kg당 매입단가 임계치(10원 단위 반올림)를 역산합니다.
    """
    if sell_price <= 0 or weight_g <= 0:
        return 0, 0
    yield_r = max(0.10, 1.0 - (float(loss_pct) / 100.0))
    kg_per_srv = float(weight_g) / 1000.0
    warn_33 = int(round((0.33 * sell_price * yield_r / kg_per_srv) / 10.0) * 10)
    danger_38 = int(round((0.38 * sell_price * yield_r / kg_per_srv) / 10.0) * 10)
    return warn_33, danger_38


def calc_cost_alert_status(
    actual_ratio: float | None,
    loss_pct: float | None,
    buy_kg: float,
    sold_kg: float,
) -> str:
    """실질 원가율 중심의 실전 경보 상태 판정 (항정살·가브리살 고단가 적자 즉시 포착)."""
    if buy_kg <= 0 and sold_kg > 0:
        return "매입 미입력"
    if sold_kg <= 0 and buy_kg > 0:
        return "판매 미입력"
    if actual_ratio is None:
        return "데이터 부족"
    if loss_pct is not None and loss_pct < 0:
        return "재고이월 확인"
    if actual_ratio >= 38.0:
        return "재검토"
    if actual_ratio >= 33.0:
        return "위험"
    if actual_ratio > 28.0:
        return "주의"
    if loss_pct is not None and loss_pct > 36.0:
        return "로스주의"
    return "안정"


def build_period_meat_loss_analysis(
    yms: list[str],
    df_meat: pd.DataFrame,
    df_menu_history: pd.DataFrame,
    df_menu_sales: pd.DataFrame,
    set_recipes: dict[str, dict[str, int]] | None = None,
    period_label: str = "",
) -> dict:
    """
    단월([ym]) 또는 다월([ym1, ym2, ...]) 기간의 부위별 매입(월말정산_고기원가) vs 실판매(월별_메뉴판매량)를
    누적 대조하여 실수율 · 중량로스율 · 매출대비 로스비용률 · 로스금액 · 실질원가율 · 전년동월비 · 경보상태를 산출합니다.
    """
    norm_yms = sorted({normalize_ym(y) for y in (yms or []) if normalize_ym(y)})
    latest_ym = norm_yms[-1] if norm_yms else ""
    recipes = set_recipes or DEFAULT_SET_RECIPES
    lbl = period_label or (norm_yms[0] if len(norm_yms) == 1 else f"{norm_yms[0]} ~ {norm_yms[-1]} ({len(norm_yms)}개월)") if norm_yms else "-"

    # 1) 선택 기간 고기 매입 집계 + 전년 동기간 매입단가(YoY 비교용)
    buy_map: dict[str, dict[str, float]] = {}
    prev_buy_map: dict[str, dict[str, float]] = {}
    price_source_label = "미입력"
    prev_yms = {_prev_year_ym(y) for y in norm_yms if _prev_year_ym(y)}

    if df_meat is not None and not df_meat.empty and norm_yms:
        m_yms_series = df_meat["정산월"].apply(normalize_ym)
        sub_m = df_meat[m_yms_series.isin(norm_yms)]
        price_source_label = infer_price_source(sub_m)
        for _, r in sub_m.iterrows():
            raw_part = str(r.get("부위명", "")).strip()
            part = MEAT_ALIAS_MAP.get(raw_part, raw_part)
            kg_p = clean_int(r.get("kg단가", 0))
            kg_q = clean_float(r.get("총량(kg)", 0.0))
            if not part or (kg_p <= 0 and kg_q <= 0):
                continue
            if part not in buy_map:
                buy_map[part] = {"buy_kg": 0.0, "buy_won": 0.0, "unit_price_sum": 0.0, "unit_price_cnt": 0.0}
            buy_map[part]["buy_kg"] += kg_q
            buy_map[part]["buy_won"] += kg_p * kg_q
            if kg_p > 0:
                buy_map[part]["unit_price_sum"] += float(kg_p)
                buy_map[part]["unit_price_cnt"] += 1.0

        # 전년 동기간 매입 단가 집계
        if prev_yms:
            sub_prev = df_meat[m_yms_series.isin(prev_yms)]
            for _, r in sub_prev.iterrows():
                raw_part = str(r.get("부위명", "")).strip()
                part = MEAT_ALIAS_MAP.get(raw_part, raw_part)
                kg_p = clean_int(r.get("kg단가", 0))
                kg_q = clean_float(r.get("총량(kg)", 0.0))
                if not part or kg_p <= 0:
                    continue
                if part not in prev_buy_map:
                    prev_buy_map[part] = {"kg": 0.0, "won": 0.0, "up_sum": 0.0, "up_cnt": 0.0}
                if kg_q > 0:
                    prev_buy_map[part]["kg"] += kg_q
                    prev_buy_map[part]["won"] += kg_p * kg_q
                prev_buy_map[part]["up_sum"] += float(kg_p)
                prev_buy_map[part]["up_cnt"] += 1.0

    # 2) 선택 기간 메뉴 판매량 집계 (단품 + 세트 부위 분해, 각 월 판매가 기준)
    sold_map: dict[str, dict[str, float]] = {}
    side_agg: dict[str, dict[str, int]] = {}
    if df_menu_sales is not None and not df_menu_sales.empty and norm_yms:
        s_yms_series = df_menu_sales["정산월"].apply(normalize_ym)
        sub_s = df_menu_sales[s_yms_series.isin(norm_yms)]
        for _, r in sub_s.iterrows():
            r_ym = normalize_ym(r.get("정산월", "")) or latest_ym
            m_name = str(r.get("메뉴명", "")).strip()
            qty = clean_int(r.get("판매수량", 0))
            rev = clean_int(r.get("매출액", 0))
            if not m_name or (qty <= 0 and rev <= 0):
                continue

            kind, cut_grams = resolve_menu_cut_grams(m_name, df_menu_history, r_ym, set_recipes=recipes)
            if not cut_grams:
                if m_name not in side_agg:
                    side_agg[m_name] = {"판매수량": 0, "매출액": 0}
                side_agg[m_name]["판매수량"] += qty
                side_agg[m_name]["매출액"] += rev
                continue

            total_g_per_unit = sum(cut_grams.values()) or 1
            for part_nm, g_unit in cut_grams.items():
                if part_nm not in sold_map:
                    sold_map[part_nm] = {"sold_g": 0.0, "direct_qty": 0.0, "set_g": 0.0, "rev": 0.0}
                add_g = float(qty * g_unit)
                sold_map[part_nm]["sold_g"] += add_g
                if kind == "단품":
                    sold_map[part_nm]["direct_qty"] += float(qty)
                else:
                    sold_map[part_nm]["set_g"] += add_g

                if rev > 0:
                    sold_map[part_nm]["rev"] += float(rev) * (g_unit / total_g_per_unit)
                else:
                    spec = next((sp for sp in MEAT_MENU_SPECS if sp["부위명"] == part_nm), {"중량g": 180, "판매가": 18000})
                    std_w, std_p = get_meat_price_and_weight(
                        df_menu_history, part_nm, r_ym,
                        fallback_weight=spec["중량g"], fallback_price=spec["판매가"],
                    )
                    est_serv = add_g / max(1, std_w)
                    sold_map[part_nm]["rev"] += est_serv * std_p

    side_sales_rows = [{"메뉴명": k, "판매수량": v["판매수량"], "매출액": v["매출액"]} for k, v in side_agg.items()]

    # 3) 부위별 종합 표 구성
    all_parts = [sp["부위명"] for sp in MEAT_MENU_SPECS]
    for p in list(buy_map.keys()) + list(sold_map.keys()):
        if p not in all_parts:
            all_parts.append(p)

    rows = []
    tot_buy_kg = 0.0
    tot_buy_won = 0.0
    tot_sold_kg = 0.0
    tot_sold_servings = 0.0
    tot_rev = 0.0

    matched_buy_kg = 0.0
    matched_buy_won = 0.0
    matched_sold_kg = 0.0
    matched_rev = 0.0
    matched_loss_won = 0
    matched_parts_cnt = 0
    cost_matched_buy_won = 0.0
    cost_matched_rev = 0.0
    cost_matched_loss_won = 0
    cost_matched_cnt = 0
    unmatched_sold_parts: list[str] = []
    unmatched_buy_parts: list[str] = []

    for part in all_parts:
        spec = next((sp for sp in MEAT_MENU_SPECS if sp["부위명"] == part), {"중량g": 180, "판매가": 18000})
        std_w, std_p = get_meat_price_and_weight(
            df_menu_history, part, latest_ym,
            fallback_weight=spec["중량g"], fallback_price=spec["판매가"],
        )

        b_info = buy_map.get(part)
        s_info = sold_map.get(part)
        if not b_info and not s_info:
            continue

        buy_kg = round(b_info["buy_kg"], 2) if b_info else 0.0
        buy_won = int(round(b_info["buy_won"])) if b_info else 0
        if b_info:
            if b_info["buy_kg"] > 0:
                kg_price = int(round(b_info["buy_won"] / b_info["buy_kg"]))
            elif b_info["unit_price_cnt"] > 0:
                kg_price = int(round(b_info["unit_price_sum"] / b_info["unit_price_cnt"]))
            else:
                kg_price = 0
        else:
            kg_price = 0

        # 전년 동기간 대비 단가 변동률 (%)
        yoy_pct = None
        pb = prev_buy_map.get(part)
        if pb and kg_price > 0:
            prev_up = (pb["won"] / pb["kg"]) if pb["kg"] > 0 else (pb["up_sum"] / max(1.0, pb["up_cnt"]))
            if prev_up > 0:
                yoy_pct = round(((kg_price - prev_up) / prev_up) * 100.0, 1)

        sold_kg = round((s_info["sold_g"] / 1000.0), 2) if s_info else 0.0
        servings = round((s_info["sold_g"] / max(1, std_w)), 1) if s_info else 0.0
        est_rev = int(round(s_info["rev"])) if s_info else 0

        diff_kg = round(buy_kg - sold_kg, 2) if (buy_kg > 0 and sold_kg > 0) else None
        loss_pct = round(((buy_kg - sold_kg) / buy_kg) * 100.0, 1) if (buy_kg > 0 and sold_kg > 0) else None
        yield_pct = round(100.0 - loss_pct, 1) if loss_pct is not None else None

        # 로스 원가 금액 & 매출 대비 로스 비용률(%) & 순수 제공고기 원가율(%)
        loss_won = None
        rev_loss_pct = None
        pure_meat_cost_pct = None
        if buy_kg > 0 and sold_kg > 0 and buy_won > 0:
            loss_won = int(round(buy_won * ((buy_kg - sold_kg) / buy_kg)))
            if est_rev > 0:
                rev_loss_pct = round((loss_won / est_rev) * 100.0, 1)
                pure_meat_cost_pct = round(((buy_won - loss_won) / est_rev) * 100.0, 1)

        theory_portion_cost = int(round(kg_price * std_w / 1000.0)) if kg_price > 0 else 0
        theory_ratio = round((theory_portion_cost / std_p) * 100.0, 1) if (theory_portion_cost > 0 and std_p > 0) else None
        actual_ratio = round((buy_won / est_rev) * 100.0, 1) if (buy_won > 0 and est_rev > 0) else None

        # 경보 단가 임계치 (실측 로스율이 유효하면 실측치, 아니면 2025 분당그릴 기준 로스율)
        eff_loss = (
            float(loss_pct)
            if (loss_pct is not None and 5.0 <= loss_pct <= 55.0)
            else BASELINE_MEASURED_LOSS_PCT.get(part, 30.0)
        )
        warn_33_up, danger_38_up = calc_alert_unit_prices(std_p, std_w, eff_loss)

        status = calc_cost_alert_status(actual_ratio, loss_pct, buy_kg, sold_kg)
        if buy_kg <= 0 and sold_kg > 0:
            unmatched_sold_parts.append(part)
        elif sold_kg <= 0 and buy_kg > 0:
            unmatched_buy_parts.append(part)

        tot_buy_kg += buy_kg
        tot_buy_won += buy_won
        tot_sold_kg += sold_kg
        tot_sold_servings += servings
        tot_rev += est_rev

        if buy_kg > 0 and sold_kg > 0:
            matched_buy_kg += buy_kg
            matched_buy_won += buy_won
            matched_sold_kg += sold_kg
            matched_rev += est_rev
            matched_loss_won += (loss_won or 0)
            matched_parts_cnt += 1
            if buy_won > 0:
                cost_matched_buy_won += buy_won
                cost_matched_rev += est_rev
                cost_matched_loss_won += (loss_won or 0)
                cost_matched_cnt += 1

        rows.append(
            {
                "부위명": part,
                "기준중량(g)": std_w,
                "판매가": std_p,
                "매입단가(원/kg)": kg_price,
                "전년동월비(%)": yoy_pct,
                "매입중량(kg)": buy_kg,
                "매입총액(원)": buy_won,
                "판매량(인분)": servings,
                "실판매중량(kg)": sold_kg,
                "로스중량(kg)": diff_kg,
                "실수율(%)": yield_pct,
                "실측로스율(%)": loss_pct,
                "매출대비로스(%)": rev_loss_pct,
                "로스금액(원)": loss_won,
                "순수고기원가율(%)": pure_meat_cost_pct,
                "이론원가율(%)": theory_ratio,
                "실질원가율(%)": actual_ratio,
                "주의단가(33%)": warn_33_up,
                "위험단가(38%)": danger_38_up,
                "추정매출(원)": est_rev,
                "상태": status,
            }
        )

    df_out = pd.DataFrame(rows)
    if not df_out.empty:
        if tot_sold_servings > 0:
            df_out["판매비중(%)"] = df_out["판매량(인분)"].apply(lambda x: round((x / tot_sold_servings) * 100.0, 1))
        else:
            df_out["판매비중(%)"] = 0.0

    # 전체 합계 지표 (매입·판매 모두 존재하는 일치 부위 기준 → 미입력/단가0원 부위 왜곡 차단)
    overall_loss = (
        round(((matched_buy_kg - matched_sold_kg) / matched_buy_kg) * 100.0, 1)
        if (matched_buy_kg > 0 and matched_sold_kg > 0)
        else None
    )
    overall_yield = round(100.0 - overall_loss, 1) if overall_loss is not None else None
    overall_actual_cost = (
        round((cost_matched_buy_won / cost_matched_rev) * 100.0, 1)
        if (cost_matched_buy_won > 0 and cost_matched_rev > 0)
        else None
    )
    overall_rev_loss = (
        round((cost_matched_loss_won / cost_matched_rev) * 100.0, 1)
        if (cost_matched_buy_won > 0 and cost_matched_rev > 0)
        else None
    )
    overall_pure_cost = (
        round(((cost_matched_buy_won - cost_matched_loss_won) / cost_matched_rev) * 100.0, 1)
        if (cost_matched_buy_won > 0 and cost_matched_rev > 0)
        else None
    )

    weighted_theory = None
    if not df_out.empty:
        valid_th = df_out[df_out["이론원가율(%)"].notna()]
        matched_th = valid_th[(valid_th["매입중량(kg)"] > 0) & (valid_th["실판매중량(kg)"] > 0)]
        src_th = matched_th if not matched_th.empty else valid_th
        if not src_th.empty:
            if src_th["추정매출(원)"].sum() > 0:
                weighted_theory = round(
                    float((src_th["이론원가율(%)"] * src_th["추정매출(원)"]).sum() / src_th["추정매출(원)"].sum()),
                    1,
                )
            else:
                weighted_theory = round(float(src_th["이론원가율(%)"].mean()), 1)

    return {
        "ym": latest_ym,
        "included_yms": norm_yms,
        "period_label": lbl,
        "price_source_label": price_source_label,
        "df": df_out,
        "side_sales": pd.DataFrame(side_sales_rows),
        "has_meat_data": tot_buy_kg > 0,
        "has_sales_data": tot_sold_kg > 0,
        "total_buy_kg": round(tot_buy_kg, 1),
        "total_buy_won": int(round(tot_buy_won)),
        "total_sold_kg": round(tot_sold_kg, 1),
        "total_sold_servings": round(tot_sold_servings, 1),
        "total_meat_rev": int(round(tot_rev)),
        "matched_parts_cnt": matched_parts_cnt,
        "matched_buy_kg": round(matched_buy_kg, 1),
        "matched_buy_won": int(round(matched_buy_won)),
        "matched_sold_kg": round(matched_sold_kg, 1),
        "matched_rev": int(round(matched_rev)),
        "overall_loss_won": int(cost_matched_loss_won) if cost_matched_cnt > 0 else None,
        "overall_rev_loss_pct": overall_rev_loss,
        "overall_pure_cost_pct": overall_pure_cost,
        "unmatched_sold_parts": unmatched_sold_parts,
        "unmatched_buy_parts": unmatched_buy_parts,
        "overall_loss_pct": overall_loss,
        "overall_yield_pct": overall_yield,
        "overall_theory_cost_pct": weighted_theory,
        "overall_actual_cost_pct": overall_actual_cost,
    }


def build_meat_loss_and_cost_analysis(
    ym: str,
    df_meat: pd.DataFrame,
    df_menu_history: pd.DataFrame,
    df_menu_sales: pd.DataFrame,
    set_recipes: dict[str, dict[str, int]] | None = None,
) -> dict:
    """단일 정산월(YY.MM)의 부위별 원가·실측 로스율 통합 분석 (build_period_meat_loss_analysis 래퍼)."""
    norm_ym = normalize_ym(ym)
    return build_period_meat_loss_analysis(
        yms=[norm_ym],
        df_meat=df_meat,
        df_menu_history=df_menu_history,
        df_menu_sales=df_menu_sales,
        set_recipes=set_recipes,
        period_label=norm_ym,
    )


def get_verified_2025_benchmark_analysis() -> dict:
    """
    하람F&B + 몬트락(수림파트너) 2025년 일별 원장 전체(7,740.8kg / 1억 4,362만 원)와
    OK포스 2025년 연간 판매내역(5억 1,614만 원 · 5대 주력 부위) 실측 검산 기준선.
    월별_메뉴판매량에 2025년 월별 행이 없어도 연간 벤치마크 비교용으로 바로 조회 가능.
    """
    raw_specs = [
        # (부위명, 중량g, 25년판가, 가중단가, YoY%, 매입kg, 매입액, 판매kg, 판매액, 인분)
        ("삼겹살", 180, 18000, 18018, 6.7, 4309.0, 77639234, 2786.1, 276753000, 15478.1),
        ("목살", 180, 18000, 17231, 10.3, 2477.4, 42689476, 1748.2, 170076000, 9712.1),
        ("갈매기살", 180, 19000, 18800, 13.5, 289.6, 5445325, 202.4, 21278000, 1124.5),
        ("가브리살", 180, 19000, 20383, 9.1, 306.8, 6253840, 186.8, 19625000, 1037.5),
        ("항정살", 160, 19000, 32407, 10.5, 357.9, 11596790, 241.7, 28403000, 1510.4),
    ]
    tot_serv = sum(x[9] for x in raw_specs)
    rows = []
    tot_buy_kg = tot_sold_kg = 0.0
    tot_buy_won = tot_rev = tot_loss_won = 0
    for part, w_g, pr, up, yoy, bkg, bwon, skg, srev, srv in raw_specs:
        diff_kg = round(bkg - skg, 2)
        loss_pct = round((diff_kg / bkg) * 100.0, 1)
        yield_pct = round(100.0 - loss_pct, 1)
        loss_won = int(round(bwon * (diff_kg / bkg)))
        rev_loss_pct = round((loss_won / srev) * 100.0, 1)
        pure_pct = round(((bwon - loss_won) / srev) * 100.0, 1)
        act_pct = round((bwon / srev) * 100.0, 1)
        th_pct = round(((up * w_g / 1000.0) / pr) * 100.0, 1)
        w33, d38 = calc_alert_unit_prices(pr, w_g, loss_pct)
        status = calc_cost_alert_status(act_pct, loss_pct, bkg, skg)
        rows.append(
            {
                "부위명": part,
                "기준중량(g)": w_g,
                "판매가": pr,
                "매입단가(원/kg)": up,
                "전년동월비(%)": yoy,
                "매입중량(kg)": bkg,
                "매입총액(원)": bwon,
                "판매량(인분)": round(srv, 1),
                "판매비중(%)": round((srv / tot_serv) * 100.0, 1),
                "실판매중량(kg)": skg,
                "로스중량(kg)": diff_kg,
                "실수율(%)": yield_pct,
                "실측로스율(%)": loss_pct,
                "매출대비로스(%)": rev_loss_pct,
                "로스금액(원)": loss_won,
                "순수고기원가율(%)": pure_pct,
                "이론원가율(%)": th_pct,
                "실질원가율(%)": act_pct,
                "주의단가(33%)": w33,
                "위험단가(38%)": d38,
                "추정매출(원)": srev,
                "상태": status,
            }
        )
        tot_buy_kg += bkg
        tot_sold_kg += skg
        tot_buy_won += bwon
        tot_rev += srev
        tot_loss_won += loss_won

    df_out = pd.DataFrame(rows)
    ov_loss = round(((tot_buy_kg - tot_sold_kg) / tot_buy_kg) * 100.0, 1)
    ov_act = round((tot_buy_won / tot_rev) * 100.0, 1)
    ov_rloss = round((tot_loss_won / tot_rev) * 100.0, 1)
    ov_pure = round(((tot_buy_won - tot_loss_won) / tot_rev) * 100.0, 1)
    ov_th = round(float((df_out["이론원가율(%)"] * df_out["추정매출(원)"]).sum() / df_out["추정매출(원)"].sum()), 1)

    return {
        "ym": "25.12",
        "included_yms": [f"25.{m:02d}" for m in range(1, 13)],
        "period_label": "2025년 연간 실측 기준 (25.01 ~ 25.12)",
        "price_source_label": "원장 가중평균 (일별 실측)",
        "is_2025_benchmark": True,
        "df": df_out,
        "side_sales": pd.DataFrame(),
        "has_meat_data": True,
        "has_sales_data": True,
        "total_buy_kg": round(tot_buy_kg, 1),
        "total_buy_won": tot_buy_won,
        "total_sold_kg": round(tot_sold_kg, 1),
        "total_sold_servings": round(tot_serv, 1),
        "total_meat_rev": tot_rev,
        "matched_parts_cnt": len(raw_specs),
        "matched_buy_kg": round(tot_buy_kg, 1),
        "matched_buy_won": tot_buy_won,
        "matched_sold_kg": round(tot_sold_kg, 1),
        "matched_rev": tot_rev,
        "overall_loss_won": tot_loss_won,
        "overall_rev_loss_pct": ov_rloss,
        "overall_pure_cost_pct": ov_pure,
        "unmatched_sold_parts": [],
        "unmatched_buy_parts": [],
        "overall_loss_pct": ov_loss,
        "overall_yield_pct": round(100.0 - ov_loss, 1),
        "overall_theory_cost_pct": ov_th,
        "overall_actual_cost_pct": ov_act,
    }


def build_yoy_seasonality_table(df_meat: pd.DataFrame, cut_name: str = "삼겹살") -> pd.DataFrame:
    """선택 부위의 연도별(1월~12월) 월간 kg 매입단가 비교표를 생성합니다."""
    if df_meat is None or df_meat.empty:
        return pd.DataFrame()
    tmp = df_meat.copy()
    tmp["정산월"] = tmp["정산월"].apply(normalize_ym)
    tmp["부위명"] = tmp["부위명"].astype(str).str.strip().map(lambda x: MEAT_ALIAS_MAP.get(x, x))
    tmp["kg단가"] = tmp["kg단가"].apply(clean_int)
    sub = tmp[(tmp["부위명"] == cut_name) & (tmp["kg단가"] > 0)].copy()
    if sub.empty:
        return pd.DataFrame()

    parsed_rows = []
    for _, r in sub.iterrows():
        m = re.match(r"^(\d{2})\.(\d{2})$", str(r["정산월"]))
        if not m:
            continue
        parsed_rows.append({"연도": f"20{m.group(1)}년", "월": int(m.group(2)), "kg단가": int(r["kg단가"])})
    if not parsed_rows:
        return pd.DataFrame()

    pdf = pd.DataFrame(parsed_rows)
    piv = pdf.pivot_table(index="월", columns="연도", values="kg단가", aggfunc="mean").round().astype("Int64")
    years = sorted(piv.columns.tolist())
    piv = piv.reindex(range(1, 13))
    out = pd.DataFrame({"월": [f"{m}월" for m in range(1, 13)]})
    for yr in years:
        out[yr] = piv[yr].values
    if len(years) >= 2:
        y_prev, y_curr = years[-2], years[-1]
        yoy_vals = []
        for a, b in zip(out[y_prev], out[y_curr]):
            if pd.notna(a) and pd.notna(b) and int(a) > 0:
                yoy_vals.append(round(((int(b) - int(a)) / int(a)) * 100.0, 1))
            else:
                yoy_vals.append(None)
        out[f"전년비({y_prev[2:4]}→{y_curr[2:4]})"] = yoy_vals
    return out


def build_multi_month_loss_trend(
    df_meat: pd.DataFrame,
    df_menu_history: pd.DataFrame,
    df_menu_sales: pd.DataFrame,
    set_recipes: dict[str, dict[str, int]] | None = None,
) -> pd.DataFrame:
    """매입 또는 판매량 기록이 존재하는 전체 월에 대한 월별 추이 DataFrame을 생성합니다."""
    months = set()
    if df_meat is not None and not df_meat.empty:
        months.update(df_meat["정산월"].apply(normalize_ym).unique().tolist())
    if df_menu_sales is not None and not df_menu_sales.empty:
        months.update(df_menu_sales["정산월"].apply(normalize_ym).unique().tolist())
    months = sorted([m for m in months if m])
    if not months:
        return pd.DataFrame()

    recs = []
    for ym in months:
        res = build_meat_loss_and_cost_analysis(ym, df_meat, df_menu_history, df_menu_sales, set_recipes=set_recipes)
        if res["total_buy_kg"] <= 0 and res["total_sold_kg"] <= 0:
            continue
        recs.append(
            {
                "정산월": ym,
                "단가출처": res["price_source_label"],
                "매입량(kg)": res["total_buy_kg"],
                "실판매량(kg)": res["total_sold_kg"],
                "실수율(%)": res["overall_yield_pct"],
                "중량로스율(%)": res["overall_loss_pct"],
                "매출대비로스(%)": res["overall_rev_loss_pct"],
                "로스금액(원)": res["overall_loss_won"],
                "실질원가율(%)": res["overall_actual_cost_pct"],
            }
        )
    return pd.DataFrame(recs)
