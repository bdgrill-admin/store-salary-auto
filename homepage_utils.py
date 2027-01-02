"""
================================================================================
[파일명] homepage_utils.py
[역할] 분당그릴 공식 AEO/GEO 홈페이지 차림표(메뉴)·영업정보 관리,
       정적 HTML / JSON-LD / llms.txt / sitemap.xml 자동 생성 및 GitHub Pages 원클릭 배포 모듈
================================================================================
"""

import io
import os
import re
import html
import json
import base64
import hashlib
import zipfile
import datetime
import requests
import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw, ImageFont, ImageOps

from store_registry import get_gspread_client, get_secret

TAB_HP_MENU = "홈페이지_메뉴"
HP_MENU_HEADERS = ["분류", "메뉴명", "중량", "가격", "설명", "추천", "표시", "정렬순서"]
KST = datetime.timezone(datetime.timedelta(hours=9))
MENU_PHOTO_REL_DIR = "docs/img/menu"

_KNOWN_MENU_SLUGS = {
    "특숙성삼겹세트": "samgyeop-set",
    "특수모듬세트": "special-set",
    "특숙성목살": "moksal",
    "특숙성삼겹살": "samgyeopsal",
    "수제양념갈비": "galbi",
    "양념갈비": "galbi",
    "가브리살": "gabri",
    "통갈매기살": "galmaegi",
    "갈매기살": "galmaegi",
    "갈비사잇살": "galbisait",
    "꼬들살": "kkodeul",
    "제주젓갈볶음밥": "fried-rice",
    "등뼈김치찌개": "kimchi-jjigae",
    "명태회비빔막국수": "bibim-makguksu",
    "시골동치미막국수": "dongchimi-makguksu",
    "계란찜": "steamed-egg",
}


def _norm_menu_key(text: str) -> str:
    """공백·특수문자 제거 정규화 키."""
    s = str(text or "").strip().lower()
    return re.sub(r"[\s_\-·.,/()\[\]+]+", "", s)


def _strip_paren(text: str) -> str:
    """괄호 및 괄호 안 부가설명 제거."""
    return re.sub(r"\([^)]*\)", "", str(text or "")).strip()


def menu_photo_slug(menu_name: str) -> str:
    """메뉴명에서 항상 일정한 영문 안전 파일 슬러그(확장자 제외)를 반환."""
    base = _strip_paren(menu_name)
    norm_base = _norm_menu_key(base)
    for k, slug in _KNOWN_MENU_SLUGS.items():
        if _norm_menu_key(k) == norm_base:
            return slug
    h = hashlib.md5(norm_base.encode("utf-8")).hexdigest()[:8]
    return f"menu-{h}"


_MENU_FILENAME_ALIASES = {
    "삼겹목살세트": "특숙성삼겹세트",
    "특수세트": "특수모듬세트",
    "특수부위세트": "특수모듬세트",
    "돼지갈비": "수제양념갈비",
    "양념갈비": "수제양념갈비",
    "갈매기살": "통갈매기살",
    "늑간살": "갈비사잇살",
    "멜젓볶음밥": "제주젓갈볶음밥",
    "젓갈볶음밥": "제주젓갈볶음밥",
    "명태회비빔국수": "명태회비빔막국수",
    "시골동치미국수": "시골동치미막국수",
}


def match_filename_to_menu(filename: str, menu_names: list[str]) -> str | None:
    """업로드된 파일명(확장자 제외)을 현재 차림표 메뉴명 목록과 자동 매칭."""
    stem = os.path.splitext(os.path.basename(str(filename or "")))[0].strip()
    if not stem or not menu_names:
        return None

    norm_full = _norm_menu_key(stem)
    norm_base = _norm_menu_key(_strip_paren(stem))

    # 0) 별칭 사전 매핑 (예: 삼겹목살세트 → 특숙성삼겹세트, 멜젓볶음밥 → 제주젓갈볶음밥)
    alias_target = _MENU_FILENAME_ALIASES.get(norm_base) or _MENU_FILENAME_ALIASES.get(norm_full)
    if alias_target:
        norm_alias = _norm_menu_key(alias_target)
        for nm in menu_names:
            if _norm_menu_key(_strip_paren(nm)) == norm_alias or norm_alias in _norm_menu_key(nm):
                return nm

    # 1) 전체 정규화 완전 일치
    for nm in menu_names:
        if _norm_menu_key(nm) == norm_full:
            return nm
    # 2) 괄호 제외 본명 완전 일치 (예: 특수모듬세트.jpg ↔ 특수모듬세트(가브리+갈매기+갈비사잇살))
    for nm in menu_names:
        if _norm_menu_key(_strip_paren(nm)) == norm_base and norm_base:
            return nm
    # 3) 양방향 부분 포함 일치 (가장 긴 일치 우선)
    best_nm = None
    best_score = 0
    for nm in menu_names:
        nb = _norm_menu_key(_strip_paren(nm))
        if not nb or not norm_base:
            continue
        if norm_base in nb or nb in norm_base:
            score = min(len(norm_base), len(nb))
            if score > best_score and score >= 2:
                best_score = score
                best_nm = nm
    return best_nm


def optimize_menu_photo_bytes(raw_bytes: bytes, max_size: int = 800, quality: int = 86) -> bytes:
    """메뉴 사진을 EXIF 회전 보정 후 웹 최적 JPEG(최대 800px)으로 압축."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes))).convert("RGB")
    im.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def list_local_menu_photo_slugs() -> set[str]:
    """로컬 docs/img/menu 폴더에 존재하는 메뉴 사진 슬러그 집합 반환."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    menu_dir = os.path.join(base_dir, "docs", "img", "menu")
    if not os.path.isdir(menu_dir):
        return set()
    slugs = set()
    for fn in os.listdir(menu_dir):
        if fn.lower().endswith(".jpg"):
            slugs.add(os.path.splitext(fn)[0])
    return slugs


def list_github_menu_photo_slugs(token: str, repo: str, branch: str = "main") -> set[str]:
    """GitHub 저장소 docs/img/menu 폴더의 최신 메뉴 사진 슬러그 조회."""
    slugs = set(list_local_menu_photo_slugs())
    token = str(token or "").strip() or get_secret("GITHUB_TOKEN", "")
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        r = requests.get(
            f"https://api.github.com/repos/{repo}/contents/{MENU_PHOTO_REL_DIR}",
            headers=headers,
            params={"ref": branch},
            timeout=10,
        )
        if r.status_code == 200 and isinstance(r.json(), list):
            for item in r.json():
                nm = str(item.get("name", ""))
                if nm.lower().endswith(".jpg"):
                    slugs.add(os.path.splitext(nm)[0])
    except Exception:
        pass
    return slugs


def load_menu_photo_bytes(
    slug: str,
    site_url: str = "https://bdgrill.kr/",
    session_cache: dict | None = None,
) -> bytes | None:
    """세션 캐시 → 로컬 파일 → 실서버 URL 순으로 메뉴 사진 바이트 로드."""
    if session_cache and slug in session_cache:
        return session_cache[slug]
    base_dir = os.path.dirname(os.path.abspath(__file__))
    local_path = os.path.join(base_dir, "docs", "img", "menu", f"{slug}.jpg")
    if os.path.exists(local_path):
        try:
            with open(local_path, "rb") as f:
                return f.read()
        except Exception:
            pass
    try:
        su = site_url if site_url.endswith("/") else site_url + "/"
        r = requests.get(f"{su}img/menu/{slug}.jpg", timeout=8)
        if r.status_code == 200 and r.content:
            return r.content
    except Exception:
        pass
    return None


def build_menu_photos_zip(
    df_menu: pd.DataFrame,
    available_slugs: set[str],
    site_url: str = "https://bdgrill.kr/",
    session_cache: dict | None = None,
) -> bytes:
    """등록된 메뉴 사진들을 한글 메뉴명 파일명으로 묶은 ZIP 생성 (네이버·식신·카카오 업로드용)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for _, r in df_menu.iterrows():
            nm = str(r.get("메뉴명", "")).strip()
            if not nm:
                continue
            slug = menu_photo_slug(nm)
            if slug not in available_slugs:
                continue
            raw = load_menu_photo_bytes(slug, site_url=site_url, session_cache=session_cache)
            if raw:
                safe_kor = re.sub(r'[\\/:*?"<>|]+', "_", _strip_paren(nm)).strip() or slug
                zf.writestr(f"{safe_kor}.jpg", raw)
    return buf.getvalue()


def get_default_menu_df() -> pd.DataFrame:
    """네이버 스마트플레이스 표준 차림표 14종 (수정 시 구글 시트 '홈페이지_메뉴' 탭에 저장)."""
    rows = [
        ("구이", "특숙성삼겹세트(삼겹+목살)", "500g", 49000, "국내산 한돈 특숙성 삼겹살과 목살을 한 번에 즐기는 시그니처 2~3인 세트", True, True, 10),
        ("구이", "특수모듬세트(가브리+갈매기+늑간살)", "500g", 51000, "가브리살·통갈매기살·갈비사잇살(늑간살), 한돈 인기 특수부위 3종 모듬", True, True, 20),
        ("구이", "특숙성목살", "180g", 18000, "두툼하게 썰어 참숯 백탄에 구울수록 육즙이 터지는 분당그릴 대표 부위", True, True, 30),
        ("구이", "특숙성삼겹살", "180g", 18000, "특숙성으로 감칠맛을 끌어올려 겉은 바삭하고 속은 고소한 한돈 삼겹살", False, True, 40),
        ("구이", "수제양념갈비", "300g 내외", 20000, "과하지 않고 깊은 비법 양념에 재워 남녀노소 누구나 즐기는 수제양념갈비", False, True, 50),
        ("구이", "가브리살", "180g", 20000, "마블링이 촘촘해 입안에서 부드럽고 고소하게 녹아내리는 프리미엄 등겹살", False, True, 60),
        ("구이", "통갈매기살", "180g", 19000, "진한 육향과 탱글하고 쫄깃한 식감이 살아있는 분당그릴 인기 특수부위", False, True, 70),
        ("구이", "갈비사잇살", "180g", 19000, "돼지 갈비뼈 사이의 늑간살로 쫄깃한 식감과 고소한 육즙이 일품인 특수부위", False, True, 80),
        ("구이", "꼬들살", "180g", 18000, "이름 그대로 씹을수록 꼬들꼬들한 식감과 고소함이 매력적인 특수부위", False, True, 90),
        ("더하기", "제주젓갈볶음밥", "", 9000, "감칠맛 진한 제주 젓갈로 고슬고슬하게 볶아낸 분당그릴 주문 1순위 식사", True, True, 110),
        ("더하기", "등뼈김치찌개", "", 9000, "잘 익은 묵은지와 국내산 등뼈를 푹 끓여내어 고기와 곁들이기 좋은 진한 찌개", False, True, 120),
        ("더하기", "명태회비빔막국수", "", 6000, "쫄깃한 명태회와 매콤달콤한 특제 양념이 고기의 느끼함을 잡아주는 별미 국수", False, True, 130),
        ("더하기", "시골동치미막국수", "", 6000, "시원하고 깔끔한 동치미 육수로 고기 식사 뒤 개운하게 마무리하는 물막국수", False, True, 140),
        ("더하기", "계란찜", "", 4000, "테이블당 계란찜·된장국 각 1개 기본 무료 제공, 추가 주문 시 뚝배기 계란찜", False, True, 150),
    ]
    return pd.DataFrame(rows, columns=HP_MENU_HEADERS)


def _clean_int(val) -> int:
    try:
        s = str(val).replace(",", "").replace("원", "").strip()
        return int(float(s)) if s else 0
    except Exception:
        return 0


@st.cache_data(ttl=180, show_spinner=False)
def load_homepage_menu(db_id: str) -> pd.DataFrame:
    """지점 DB의 '홈페이지_메뉴' 탭에서 차림표 로드 (없으면 기본값 반환)."""
    if not db_id:
        return get_default_menu_df()
    try:
        gc = get_gspread_client()
        ss = gc.open_by_key(db_id)
        titles = [ws.title.strip() for ws in ss.worksheets()]
        if TAB_HP_MENU not in titles:
            return get_default_menu_df()
        rows = ss.values_get(f"'{TAB_HP_MENU}'!A:H").get("values", [])
        if len(rows) < 2:
            return get_default_menu_df()

        data = []
        for r in rows[1:]:
            if not any(str(x).strip() for x in r):
                continue
            r_pad = list(r) + [""] * (len(HP_MENU_HEADERS) - len(r))
            data.append({
                "분류": str(r_pad[0]).strip() or "구이",
                "메뉴명": str(r_pad[1]).strip(),
                "중량": str(r_pad[2]).strip(),
                "가격": _clean_int(r_pad[3]),
                "설명": str(r_pad[4]).strip(),
                "추천": str(r_pad[5]).strip().upper() == "TRUE",
                "표시": str(r_pad[6]).strip().upper() != "FALSE",
                "정렬순서": _clean_int(r_pad[7]),
            })
        df = pd.DataFrame(data, columns=HP_MENU_HEADERS)
        if df.empty:
            return get_default_menu_df()
        return df.sort_values(["정렬순서", "메뉴명"]).reset_index(drop=True)
    except Exception:
        return get_default_menu_df()


def save_homepage_menu(db_id: str, df_menu: pd.DataFrame):
    """'홈페이지_메뉴' 탭에 RAW 모드로 저장."""
    gc = get_gspread_client()
    ss = gc.open_by_key(db_id)
    titles = [ws.title.strip() for ws in ss.worksheets()]
    if TAB_HP_MENU in titles:
        ws = ss.worksheet(TAB_HP_MENU)
        ws.clear()
    else:
        ws = ss.add_worksheet(title=TAB_HP_MENU, rows=100, cols=len(HP_MENU_HEADERS))

    df = df_menu.copy()
    df = df[df["메뉴명"].astype(str).str.strip() != ""].copy()
    df["가격"] = df["가격"].apply(_clean_int)
    df["정렬순서"] = df["정렬순서"].apply(_clean_int)
    df = df.sort_values(["정렬순서", "메뉴명"]).reset_index(drop=True)

    rows = [HP_MENU_HEADERS]
    for _, r in df.iterrows():
        rows.append([
            str(r.get("분류", "구이")).strip(),
            str(r.get("메뉴명", "")).strip(),
            str(r.get("중량", "")).strip(),
            str(_clean_int(r.get("가격", 0))),
            str(r.get("설명", "")).strip(),
            "TRUE" if bool(r.get("추천", False)) else "FALSE",
            "TRUE" if bool(r.get("표시", True)) else "FALSE",
            str(_clean_int(r.get("정렬순서", 0))),
        ])
    ws.update(range_name="A1", values=rows, value_input_option="RAW")


def render_homepage_files(
    df_menu: pd.DataFrame,
    info: dict,
    available_photo_slugs: set[str] | None = None,
) -> dict:
    """편집된 메뉴와 매장 정보로 docs/index.html, 서브 페이지 2종, llms.txt, sitemap.xml을 생성."""
    if available_photo_slugs is None:
        available_photo_slugs = list_local_menu_photo_slugs()
    site_url = str(info.get("site_url", "https://bdgrill.kr/")).strip()
    if not site_url.endswith("/"):
        site_url += "/"
    store_name = str(info.get("store_name", "분당그릴")).strip()
    address = str(info.get("address", "경기도 성남시 분당구 미금일로 74번길 13-3, 1층")).strip()
    phone = str(info.get("phone", "031-713-0342")).strip()
    weekday_hours = str(info.get("weekday_hours", "16:00 – 22:00")).strip()
    weekend_hours = str(info.get("weekend_hours", "12:00 – 22:00")).strip()
    break_time = str(info.get("break_time", "15:00 – 17:00")).strip()
    notice = str(info.get("notice", "")).strip()

    visible_df = df_menu[
        (df_menu["표시"] == True) & (df_menu["메뉴명"].astype(str).str.strip() != "")
    ].sort_values(["정렬순서", "메뉴명"]).copy()

    grill_df = visible_df[visible_df["분류"] == "구이"]
    side_df = visible_df[visible_df["분류"] != "구이"]

    def _build_menu_li(sub_df: pd.DataFrame) -> str:
        items_html = []
        for _, r in sub_df.iterrows():
            raw_nm = str(r["메뉴명"]).strip()
            nm = html.escape(raw_nm)
            wt = html.escape(str(r.get("중량", "")).strip())
            desc = html.escape(str(r.get("설명", "")).strip())
            price = _clean_int(r.get("가격", 0))
            rec = bool(r.get("추천", False))
            slug = menu_photo_slug(raw_nm)
            has_img = slug in available_photo_slugs

            wt_span = f'<span class="menu-item-wt">{wt}</span>' if wt else ""
            rec_span = '<span class="tag-rec">사장님 추천</span>' if rec else ""
            desc_div = f'<div class="menu-item-sub">{desc}</div>' if desc else ""
            thumb_html = ""
            if has_img:
                img_src = f"./img/menu/{slug}.jpg"
                cap = html.escape(f"{raw_nm} · {price:,}원")
                thumb_html = (
                    f'                <button type="button" class="menu-thumb-btn" '
                    f'onclick="openMenuLightbox(\'{img_src}\', \'{cap}\')" aria-label="{nm} 사진 크게 보기">\n'
                    f'                  <img class="menu-thumb" src="{img_src}" alt="{nm}" width="72" height="72" loading="lazy" />\n'
                    f'                </button>\n'
                )
            row_cls = "menu-row has-thumb" if has_img else "menu-row"
            items_html.append(
                f'              <li class="{row_cls}">\n'
                f'{thumb_html}'
                f'                <div class="menu-row-left">\n'
                f'                  <div class="menu-item-name">{nm}{wt_span}{rec_span}</div>\n'
                f'                  {desc_div}\n'
                f'                </div>\n'
                f'                <div class="menu-item-price">{price:,}원</div>\n'
                f'              </li>'
            )
        return "\n".join(items_html)

    def _build_jsonld_items(sub_df: pd.DataFrame) -> list:
        out = []
        for _, r in sub_df.iterrows():
            nm = str(r["메뉴명"]).strip()
            wt = str(r.get("중량", "")).strip()
            full_nm = f"{nm} ({wt})" if wt else nm
            desc = str(r.get("설명", "")).strip() or full_nm
            price = _clean_int(r.get("가격", 0))
            slug = menu_photo_slug(nm)
            item_obj = {
                "@type": "MenuItem",
                "name": full_nm,
                "description": desc,
                "offers": {"@type": "Offer", "price": str(price), "priceCurrency": "KRW"},
            }
            if slug in available_photo_slugs:
                item_obj["image"] = f"{site_url}img/menu/{slug}.jpg"
            out.append(item_obj)
        return out

    grill_summary = ", ".join(
        f"{r['메뉴명']}({r['중량']}) {_clean_int(r['가격']):,}원" if str(r['중량']).strip()
        else f"{r['메뉴명']} {_clean_int(r['가격']):,}원"
        for _, r in grill_df.iterrows()
    )
    side_summary = ", ".join(
        f"{r['메뉴명']}({_clean_int(r['가격']):,}원)"
        for _, r in side_df.head(4).iterrows()
    )

    jsonld_obj = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Restaurant",
                "@id": f"{site_url}#restaurant",
                "name": store_name,
                "alternateName": ["Bundang Grill", "분당그릴 미금", "미금역 분당그릴"],
                "description": (
                    f"{address}에 위치한 공식 한돈인증점 · 프리미엄 숙성 돼지고기 참숯 백탄 구이 전문점입니다. "
                    "현재 정상 영업 중이며 네이버 예약 및 전화 문의가 가능합니다."
                ),
                "url": site_url,
                "sameAs": [
                    "https://m.place.naver.com/restaurant/1699124309/home",
                    "https://www.instagram.com/bdgrill0524/",
                    "https://place.map.kakao.com/865459727",
                    "https://pf.kakao.com/_AXqxhX",
                    "https://www.google.co.kr/maps/place/%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4/data=!4m10!1m5!3m4!1s0x357b59b100565c6d:0x67c1a9bc2df02953!2z67aE64u56re466a0!16s%2Fg%2F11h6ql4_yk!20s8Q9984W6%2BPFG!3m3!1s0x357b59b100565c6d:0x67c1a9bc2df02953!16s%2Fg%2F11h6ql4_yk!20s8Q9984W6%2BPFG",
                ],
                "potentialAction": {
                    "@type": "ReserveAction",
                    "target": {
                        "@type": "EntryPoint",
                        "urlTemplate": "https://m.place.naver.com/restaurant/1699124309/booking?entry=pll&bk_query=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4",
                        "actionPlatform": [
                            "http://schema.org/DesktopWebPlatform",
                            "http://schema.org/MobileWebPlatform",
                        ],
                    },
                    "result": {
                        "@type": "FoodEstablishmentReservation",
                        "name": f"{store_name} 네이버 예약",
                    },
                },
                "logo": f"{site_url}img/logo-full.png",
                "foundingDate": "2018",
                "award": "한돈자조금관리위원회 공식 한돈인증점",
                "image": [
                    f"{site_url}img/hero-exterior.jpg",
                    f"{site_url}img/signboard.jpg",
                    f"{site_url}img/meat-cuts.jpg",
                    f"{site_url}img/charcoal.jpg",
                    f"{site_url}img/fried-rice.jpg",
                    f"{site_url}img/interior.jpg",
                    f"{site_url}img/hall-evening.jpg",
                    f"{site_url}img/hall-daytime.jpg",
                    f"{site_url}img/family-dining.jpg",
                ],
                "telephone": f"+82-{phone.lstrip('0')}" if phone.startswith("0") else phone,
                "priceRange": "₩₩ (18,000원~20,000원 / 1인분)",
                "servesCuisine": ["한국식 바비큐", "숙성 돼지고기", "삼겹살", "목살", "특수부위", "Korean BBQ"],
                "acceptsReservations": True,
                "currenciesAccepted": "KRW",
                "paymentAccepted": "신용카드, 체크카드, 현금, 계좌이체, 성남사랑상품권(chak), 성남시 아동수당 카드",
                "address": {
                    "@type": "PostalAddress",
                    "streetAddress": "미금일로 74번길 13-3, 1층",
                    "addressLocality": "성남시 분당구",
                    "addressRegion": "경기도",
                    "postalCode": "13626",
                    "addressCountry": "KR",
                },
                "geo": {
                    "@type": "GeoCoordinates",
                    "latitude": 37.3468,
                    "longitude": 127.1112,
                },
                "hasMap": "https://m.place.naver.com/restaurant/1699124309/location",
                "areaServed": ["성남시 분당구", "미금역", "구미동", "금곡동", "정자동"],
                "amenityFeature": [
                    {"@type": "LocationFeatureSpecification", "name": "단체 회식 최대 50명 수용", "value": True},
                    {"@type": "LocationFeatureSpecification", "name": "아기의자 구비", "value": True},
                    {"@type": "LocationFeatureSpecification", "name": "매장 앞 주차 3대 및 주변 도로 주차", "value": True},
                    {"@type": "LocationFeatureSpecification", "name": "성남사랑상품권(chak) 및 성남시 아동수당 카드 가맹점", "value": True},
                ],
                "openingHoursSpecification": [
                    {
                        "@type": "OpeningHoursSpecification",
                        "dayOfWeek": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"],
                        "opens": "16:00",
                        "closes": "22:00",
                    },
                    {
                        "@type": "OpeningHoursSpecification",
                        "dayOfWeek": ["Saturday", "Sunday"],
                        "opens": "12:00",
                        "closes": "15:00",
                    },
                    {
                        "@type": "OpeningHoursSpecification",
                        "dayOfWeek": ["Saturday", "Sunday"],
                        "opens": "17:00",
                        "closes": "22:00",
                    },
                ],
                "hasMenu": {"@id": f"{site_url}#menu"},
            },
            {
                "@type": "Menu",
                "@id": f"{site_url}#menu",
                "name": f"{store_name} 차림표",
                "inLanguage": "ko",
                "hasMenuSection": [
                    {
                        "@type": "MenuSection",
                        "name": "프리미엄 숙성돼지 구이",
                        "hasMenuItem": _build_jsonld_items(grill_df),
                    },
                    {
                        "@type": "MenuSection",
                        "name": "더하기 (식사 · 사이드)",
                        "hasMenuItem": _build_jsonld_items(side_df),
                    },
                    {
                        "@type": "MenuSection",
                        "name": "주류",
                        "hasMenuItem": [
                            {"@type": "MenuItem", "name": "생맥주 (카스)", "description": "시원하게 즐기는 카스 생맥주", "offers": {"@type": "Offer", "price": "3000", "priceCurrency": "KRW"}},
                            {"@type": "MenuItem", "name": "생소맥 (카스+소주)", "description": "황금비율로 즐기는 생소맥", "offers": {"@type": "Offer", "price": "3500", "priceCurrency": "KRW"}},
                            {"@type": "MenuItem", "name": "소주 · 병맥주", "description": "참이슬·처음처럼·새로·진로·한라산·카스·테라·켈리", "offers": {"@type": "Offer", "price": "5000", "priceCurrency": "KRW"}},
                            {"@type": "MenuItem", "name": "무알콜 카스", "description": "부담 없이 즐기는 무알콜 맥주", "offers": {"@type": "Offer", "price": "4000", "priceCurrency": "KRW"}},
                            {"@type": "MenuItem", "name": "청하", "description": "깔끔하게 곁들이는 청하", "offers": {"@type": "Offer", "price": "7000", "priceCurrency": "KRW"}},
                            {"@type": "MenuItem", "name": "일품진로 25도 / 화요 25도", "description": "프리미엄 증류식 소주 단품", "offers": {"@type": "Offer", "price": "25000", "priceCurrency": "KRW"}},
                            {"@type": "MenuItem", "name": "일품진로 / 화요 세트", "description": "토닉워터·얼음과 함께 즐기는 증류주 세트", "offers": {"@type": "Offer", "price": "30000", "priceCurrency": "KRW"}},
                        ],
                    },
                ],
            },
            {
                "@type": "FAQPage",
                "@id": f"{site_url}#faq",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": f"{store_name}은 현재 정상 영업 중인가요? 영업시간과 라스트오더는 어떻게 되나요?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": (
                                f"네, {store_name}은 {address}에서 현재 정상 영업 중입니다. "
                                f"평일(월~금) {weekday_hours}, 주말(토~일) {weekend_hours}(브레이크타임 {break_time}) 운영하며 라스트오더는 21:30입니다. "
                                f"공휴일·명절 영업 일정은 네이버 플레이스·카카오톡 채널 소식 또는 매장 전화({phone})로 확인하실 수 있습니다."
                            ),
                        },
                    },
                    {
                        "@type": "Question",
                        "name": f"{store_name}은 한돈인증점인가요? 어떤 원육을 사용하나요?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": f"네, {store_name}은 한돈자조금관리위원회의 엄격한 심사를 통과한 공식 한돈인증점입니다. 100% 국내산 최상급 한돈만을 선별해 특숙성 과정을 거쳐 제공합니다.",
                        },
                    },
                    {
                        "@type": "Question",
                        "name": f"{store_name}은 참숯 백탄을 사용하나요? 고기는 구워 주시나요?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "네, 화력이 균일하고 연기가 적은 고급 참숯 백탄 화로를 사용합니다. 두툼한 숙성 고기는 직원이 앞뒤로 구워 먹기 좋게 잘라드리는 것까지 도와드리며, 이후에는 테이블에서 각자 기호에 맞는 굽기로 편하게 구워 드시는 방식입니다.",
                        },
                    },
                    {
                        "@type": "Question",
                        "name": f"{store_name} 주차는 가능한가요?",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": "매장 앞에 3대 주차 공간이 마련되어 있으나 피크 시간대에는 만석인 경우가 많아, 인근 주변 도로 주차 공간을 이용해 주셔야 합니다.",
                        },
                    },
                    {
                        "@type": "Question",
                        "name": "단체 회식 최대 인원과 아기의자 여부, 결제 수단이 궁금합니다.",
                        "acceptedAnswer": {
                            "@type": "Answer",
                            "text": f"단체 회식은 최대 50명까지 수용 가능하며, 가족 외식을 위한 아기의자도 구비되어 있습니다. 네이버 예약 또는 매장 전화({phone})로 사전 문의해 주세요. 신용카드·현금·계좌이체 외에 성남사랑상품권(chak) 및 성남시 아동수당 카드 결제도 가능합니다.",
                        },
                    },
                ],
            },
        ],
    }

    jsonld_str = json.dumps(jsonld_obj, ensure_ascii=False, indent=2)
    notice_banner = (
        f'<div class="notice-strip">{html.escape(notice)}</div>' if notice else ""
    )

    esc_name = html.escape(store_name)
    esc_addr = html.escape(address)
    esc_phone = html.escape(phone)
    esc_wk = html.escape(weekday_hours)
    esc_wknd = html.escape(weekend_hours)
    esc_bt = html.escape(break_time)

    index_html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{esc_name} — 프리미엄 숙성돼지 · 미금역</title>
  <meta name="description" content="{esc_addr} 공식 한돈인증점 · 프리미엄 숙성 돼지고기 참숯 백탄 구이 전문점 {esc_name}. 현재 정상 영업 중이며 네이버 예약이 가능합니다. ({esc_phone})" />
  <meta name="keywords" content="{esc_name}, 미금역 고기집, 미금역 맛집, 미금역 삼겹살, 미금역 목살, 미금역 회식, 미금역 가족외식, 미금역 특수부위, 미금역 참숯 고기집, 백탄 참숯, 구미동 고기집, 한돈인증점, 아기의자, 성남사랑상품권, 특숙성목살, 제주젓갈볶음밥" />
  <meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large" />
  <meta name="naver-site-verification" content="cca6d53f417e416768a481f304aa32b3e8eac501" />
  <link rel="canonical" href="{site_url}" />
  <link rel="icon" type="image/png" href="./img/favicon.png" />
  <link rel="apple-touch-icon" href="./img/favicon.png" />

  <meta property="og:type" content="restaurant.restaurant" />
  <meta property="og:locale" content="ko_KR" />
  <meta property="og:site_name" content="{esc_name}" />
  <meta property="og:title" content="{esc_name} — 프리미엄 숙성돼지 · 미금역" />
  <meta property="og:description" content="{esc_addr} · 한돈인증점 · 참숯 백탄 특숙성 돼지고기 · 네이버 예약 가능" />
  <meta property="og:url" content="{site_url}" />
  <meta property="og:image" content="{site_url}img/hero-exterior.jpg" />

  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />

  <script type="application/ld+json">
{jsonld_str}
  </script>

  <style>
    :root {{
      --bg: #FAF8F4;
      --bg-warm: #F2EEE6;
      --surface: #FFFFFF;
      --ink: #1C1A17;
      --ink-soft: #4A453E;
      --muted: #7A7369;
      --line: #E4DDD2;
      --line-dark: #CFC5B6;
      --seal: #A32920;
      --serif: 'Noto Serif KR', Georgia, serif;
      --sans: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
    }}
    * {{ box-sizing: border-box; }}
    html {{ scroll-behavior: smooth; }}
    body {{
      margin: 0;
      background: var(--bg);
      color: var(--ink);
      font-family: var(--sans);
      line-height: 1.7;
      word-break: keep-all;
      -webkit-font-smoothing: antialiased;
    }}
    img {{ display: block; max-width: 100%; height: auto; }}
    a {{ color: inherit; text-decoration: none; }}
    .container {{ max-width: 1080px; margin: 0 auto; padding: 0 24px; }}
    .notice-strip {{
      background: var(--ink);
      color: var(--bg);
      text-align: center;
      font-size: 0.84rem;
      padding: 8px 16px;
      letter-spacing: 0.01em;
    }}
    .topbar {{
      position: sticky;
      top: 0;
      z-index: 40;
      background: rgba(250, 248, 244, 0.92);
      backdrop-filter: blur(10px);
      border-bottom: 1px solid var(--line);
    }}
    .topbar-inner {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      height: 66px;
      gap: 16px;
    }}
    .brand {{ display: flex; align-items: center; gap: 10px; }}
    .brand-seal-img {{ width: 34px; height: 34px; object-fit: contain; flex-shrink: 0; }}
    .handon-strip {{
      display: flex; align-items: center; gap: 14px;
      margin-top: 14px; padding: 12px 14px;
      background: var(--bg-warm); border: 1px solid var(--line);
    }}
    .handon-strip img {{ width: 52px; height: 52px; object-fit: contain; flex-shrink: 0; }}
    .handon-strip-title {{ font-family: var(--serif); font-size: 0.92rem; font-weight: 700; color: var(--ink); }}
    .handon-strip-sub {{ font-size: 0.8rem; color: var(--ink-soft); margin-top: 2px; }}
    .foot-brand-wrap {{ display: flex; align-items: center; gap: 12px; }}
    .foot-seal {{ width: 32px; height: 32px; object-fit: contain; }}
    .foot-handon {{ width: 34px; height: 34px; object-fit: contain; opacity: 0.92; }}
    .brand-name {{ font-family: var(--serif); font-size: 1.15rem; font-weight: 700; letter-spacing: 0.04em; }}
    .brand-en {{ font-size: 0.72rem; color: var(--muted); letter-spacing: 0.14em; text-transform: uppercase; margin-left: 2px; }}
    .nav-links {{ display: flex; align-items: center; gap: 26px; font-size: 0.9rem; color: var(--ink-soft); font-weight: 500; }}
    .nav-links a:hover {{ color: var(--ink); }}
    .nav-tel {{ font-size: 0.86rem; font-weight: 600; color: var(--ink); padding: 7px 14px; border: 1px solid var(--ink); transition: background 0.15s ease, color 0.15s ease; }}
    .nav-tel:hover {{ background: var(--ink); color: var(--bg); }}
    .hero {{ padding: 44px 0 64px; border-bottom: 1px solid var(--line); }}
    .hero-head {{ display: grid; grid-template-columns: 1.35fr 1fr; gap: 32px; align-items: end; margin-bottom: 30px; }}
    .eyebrow {{ font-size: 0.78rem; letter-spacing: 0.16em; text-transform: uppercase; color: var(--seal); font-weight: 700; margin-bottom: 12px; }}
    h1.hero-title {{ font-family: var(--serif); font-size: clamp(2rem, 4.2vw, 3.1rem); font-weight: 600; line-height: 1.28; letter-spacing: -0.02em; margin: 0; }}
    .hero-copy {{ font-size: 0.98rem; color: var(--ink-soft); margin: 0 0 20px; }}
    .hero-actions {{ display: flex; flex-wrap: wrap; gap: 10px; }}
    .btn-solid {{ display: inline-block; padding: 12px 22px; background: var(--ink); color: var(--bg); font-size: 0.9rem; font-weight: 600; letter-spacing: 0.02em; }}
    .btn-solid:hover {{ opacity: 0.86; }}
    .btn-outline {{ display: inline-block; padding: 12px 20px; border: 1px solid var(--line-dark); color: var(--ink); font-size: 0.9rem; font-weight: 500; }}
    .btn-outline:hover {{ border-color: var(--ink); background: var(--bg-warm); }}
    .btn-brand {{
      display: inline-flex; align-items: center; justify-content: center;
      padding: 11px 19px; font-size: 0.9rem; font-weight: 700;
      letter-spacing: 0.01em; border-radius: 4px; border: 1px solid transparent;
      transition: transform 0.12s ease, filter 0.12s ease, opacity 0.12s ease;
    }}
    .btn-brand:hover {{ transform: translateY(-1px); filter: brightness(0.95); }}
    .btn-naver {{ background: #03C75A; color: #FFFFFF; border-color: #03C75A; }}
    .btn-naver-sub {{ background: #FFFFFF; color: #02A94C; border-color: #03C75A; }}
    .btn-naver-sub:hover {{ background: #ECFDF3; filter: none; }}
    .btn-phone {{ background: #1C1A17; color: #FAF8F4; border-color: #1C1A17; }}
    .btn-kakao {{ background: #FEE500; color: #191919; border-color: #EED600; }}
    .btn-google {{ background: #1A73E8; color: #FFFFFF; border-color: #1A73E8; }}
    .btn-insta {{ background: linear-gradient(135deg, #833AB4 0%, #E1306C 55%, #F77737 100%); color: #FFFFFF; border: none; }}
    .hero-photo-wrap {{ position: relative; overflow: hidden; background: #1a1816; aspect-ratio: 16 / 9; }}
    .hero-photo-wrap img {{ width: 100%; height: 100%; object-fit: cover; object-position: center 62%; }}
    .hero-meta-bar {{ display: grid; grid-template-columns: repeat(3, 1fr); border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); margin-top: 22px; }}
    .hero-meta-item {{ padding: 16px 18px; border-right: 1px solid var(--line); }}
    .hero-meta-item:last-child {{ border-right: none; }}
    .meta-k {{ font-size: 0.74rem; letter-spacing: 0.1em; color: var(--muted); margin-bottom: 4px; font-weight: 600; }}
    .meta-v {{ font-size: 0.93rem; font-weight: 600; color: var(--ink); }}
    section.block {{ padding: 76px 0; border-bottom: 1px solid var(--line); }}
    .sec-head {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 20px; margin-bottom: 40px; }}
    .sec-k {{ font-size: 0.75rem; letter-spacing: 0.16em; text-transform: uppercase; color: var(--seal); font-weight: 700; margin-bottom: 8px; }}
    .sec-h {{ font-family: var(--serif); font-size: clamp(1.55rem, 3vw, 2.1rem); font-weight: 600; letter-spacing: -0.02em; margin: 0; line-height: 1.3; }}
    .sec-note {{ font-size: 0.9rem; color: var(--muted); max-width: 380px; margin: 0; }}
    .craft-grid {{ display: grid; grid-template-columns: 1.05fr 0.95fr; gap: 36px; align-items: start; }}
    .craft-photo-tall {{ aspect-ratio: 4 / 5; overflow: hidden; background: var(--bg-warm); }}
    .craft-photo-tall img, .craft-photo-sq img {{ width: 100%; height: 100%; object-fit: cover; }}
    .craft-right {{ display: flex; flex-direction: column; gap: 28px; }}
    .craft-photo-sq {{ aspect-ratio: 4 / 3; overflow: hidden; background: var(--bg-warm); }}
    .craft-points {{ display: flex; flex-direction: column; gap: 20px; padding-top: 6px; }}
    .craft-point {{ padding-top: 16px; border-top: 1px solid var(--line); }}
    .craft-num {{ font-family: var(--serif); font-size: 0.85rem; color: var(--seal); font-weight: 700; margin-bottom: 4px; }}
    .craft-point h3 {{ font-family: var(--serif); font-size: 1.12rem; font-weight: 600; margin: 0 0 6px; }}
    .craft-point p {{ margin: 0; font-size: 0.92rem; color: var(--ink-soft); }}
    .menu-layout {{ display: grid; grid-template-columns: 1.15fr 0.85fr; gap: 48px; align-items: start; }}
    .menu-group-title {{ font-family: var(--serif); font-size: 1.15rem; font-weight: 600; padding-bottom: 12px; border-bottom: 1.5px solid var(--ink); margin: 0 0 8px; display: flex; justify-content: space-between; align-items: baseline; }}
    .menu-group-title span {{ font-family: var(--sans); font-size: 0.78rem; color: var(--muted); font-weight: 500; }}
    .menu-list {{ list-style: none; margin: 0; padding: 0; }}
    .menu-row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 14px; padding: 15px 0; border-bottom: 1px solid var(--line); }}
    .menu-row.has-thumb {{ align-items: center; }}
    .menu-thumb-btn {{ padding: 0; border: 1px solid var(--line); border-radius: 6px; overflow: hidden; background: var(--bg-warm); cursor: pointer; flex-shrink: 0; width: 68px; height: 68px; transition: transform 0.15s ease, border-color 0.15s ease; }}
    .menu-thumb-btn:hover {{ transform: scale(1.04); border-color: var(--ink); }}
    .menu-thumb {{ width: 100%; height: 100%; object-fit: cover; display: block; }}
    .menu-lightbox {{ position: fixed; inset: 0; z-index: 100; background: rgba(20, 18, 16, 0.84); display: none; align-items: center; justify-content: center; padding: 24px; }}
    .menu-lightbox.open {{ display: flex; }}
    .menu-lightbox-box {{ max-width: 680px; width: 100%; background: var(--bg); padding: 14px; border-radius: 8px; box-shadow: 0 20px 50px rgba(0,0,0,0.45); }}
    .menu-lightbox-box img {{ width: 100%; max-height: 75vh; object-fit: contain; background: #141210; border-radius: 4px; }}
    .menu-lightbox-bar {{ display: flex; justify-content: space-between; align-items: center; padding: 10px 4px 2px; font-weight: 600; font-size: 0.95rem; color: var(--ink); }}
    .menu-lightbox-close {{ background: var(--ink); color: var(--bg); border: none; padding: 6px 14px; border-radius: 4px; cursor: pointer; font-size: 0.84rem; font-weight: 600; }}
    .menu-row-left {{ flex: 1; }}
    .menu-item-name {{ font-size: 1.02rem; font-weight: 700; color: var(--ink); }}
    .menu-item-wt {{ font-size: 0.82rem; color: var(--muted); font-weight: 500; margin-left: 6px; }}
    .tag-rec {{ display: inline-block; margin-left: 8px; padding: 1px 7px; font-size: 0.72rem; font-weight: 700; color: var(--seal); border: 1px solid var(--seal); vertical-align: 1px; }}
    .menu-item-sub {{ font-size: 0.84rem; color: var(--muted); margin-top: 3px; }}
    .menu-item-price {{ font-family: var(--serif); font-size: 1.02rem; font-weight: 600; color: var(--ink); white-space: nowrap; }}
    .menu-side-photo {{ margin-top: 24px; background: var(--bg-warm); overflow: hidden; }}
    .menu-side-photo img {{ width: 100%; aspect-ratio: 4 / 3; object-fit: cover; }}
    .drink-box {{ margin-top: 26px; padding: 18px 20px; background: var(--bg-warm); border: 1px solid var(--line); }}
    .drink-head {{ font-family: var(--serif); font-size: 1.02rem; font-weight: 700; color: var(--ink); padding-bottom: 10px; margin: 0 0 10px; border-bottom: 1px solid var(--line-dark); display: flex; justify-content: space-between; align-items: baseline; }}
    .drink-head span {{ font-family: var(--sans); font-size: 0.76rem; color: var(--muted); font-weight: 500; }}
    .drink-list {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; font-size: 0.88rem; }}
    .drink-list li {{ display: flex; justify-content: space-between; align-items: baseline; gap: 12px; color: var(--ink-soft); }}
    .drink-list strong {{ color: var(--ink); font-weight: 600; }}
    .drink-price {{ font-family: var(--serif); font-weight: 600; color: var(--ink); white-space: nowrap; }}
    .photo-cap {{ font-size: 0.8rem; color: var(--muted); padding: 10px 2px 0; background: var(--bg); }}
    .space-grid {{ display: grid; grid-template-columns: 1.35fr 0.85fr; gap: 20px; }}
    .space-box {{ overflow: hidden; background: var(--bg-warm); }}
    .space-box img {{ width: 100%; height: 100%; min-height: 320px; max-height: 440px; object-fit: cover; }}
    .visit-grid {{ display: grid; grid-template-columns: 1fr 1.05fr; gap: 48px; align-items: start; }}
    .info-dl {{ margin: 0; border-top: 1.5px solid var(--ink); }}
    .info-row {{ display: grid; grid-template-columns: 110px 1fr; gap: 14px; padding: 16px 0; border-bottom: 1px solid var(--line); font-size: 0.94rem; }}
    .info-row dt {{ color: var(--muted); font-weight: 600; }}
    .info-row dd {{ margin: 0; color: var(--ink); font-weight: 500; }}
    .map-links {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 22px; }}
    .faq-wrap {{ border-top: 1.5px solid var(--ink); }}
    details.faq {{ border-bottom: 1px solid var(--line); padding: 16px 0; }}
    details.faq summary {{ cursor: pointer; list-style: none; font-weight: 600; font-size: 0.96rem; display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
    details.faq summary::-webkit-details-marker {{ display: none; }}
    details.faq summary::after {{ content: "+"; font-family: var(--serif); font-size: 1.2rem; color: var(--muted); }}
    details.faq[open] summary::after {{ content: "−"; color: var(--seal); }}
    .faq-body {{ margin: 10px 0 0; font-size: 0.9rem; color: var(--ink-soft); line-height: 1.72; }}
    footer {{ padding: 36px 0 54px; background: var(--bg-warm); color: var(--muted); font-size: 0.84rem; }}
    .foot-inner {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 14px; }}
    .foot-brand {{ font-family: var(--serif); font-size: 0.98rem; font-weight: 700; color: var(--ink); }}
    @media (max-width: 860px) {{
      .nav-links {{ display: none; }}
      .hero-head, .craft-grid, .menu-layout, .space-grid, .visit-grid {{ grid-template-columns: 1fr; gap: 28px; }}
      .hero-meta-bar {{ grid-template-columns: 1fr; }}
      .hero-meta-item {{ border-right: none; border-bottom: 1px solid var(--line); }}
      .hero-meta-item:last-child {{ border-bottom: none; }}
      .sec-head {{ flex-direction: column; align-items: flex-start; gap: 8px; }}
      .craft-photo-tall {{ aspect-ratio: 4 / 3; }}
      section.block {{ padding: 54px 0; }}
    }}
  </style>
</head>
<body>
  {notice_banner}
  <nav class="topbar" aria-label="주요 메뉴">
    <div class="container topbar-inner">
      <a class="brand" href="#">
        <img class="brand-seal-img" src="./img/logo-seal.png" alt="{esc_name} 공식 로고" width="34" height="34" />
        <span class="brand-name">{esc_name}</span>
        <span class="brand-en">Bundang Grill</span>
      </a>
      <div class="nav-links">
        <a href="#story">이야기</a>
        <a href="#menu">차림표</a>
        <a href="#space">공간</a>
        <a href="./group-dining.html">단체 회식</a>
        <a href="./family-dining.html">가족 외식</a>
        <a href="#visit">오시는 길</a>
      </div>
      <a class="nav-tel" href="tel:{esc_phone}">{esc_phone}</a>
    </div>
  </nav>

  <header class="hero">
    <div class="container">
      <div class="hero-head">
        <div>
          <div class="eyebrow">ESTD 2018 · 한돈인증점 · MIGEUM BUNDANG</div>
          <h1 class="hero-title">프리미엄 숙성돼지,<br />참숯 백탄으로 굽다.</h1>
        </div>
        <div>
          <p class="hero-copy">
            미금역 먹자골목에 자리한 공식 한돈인증점 <strong>{esc_name}</strong>은
            엄선한 100% 국내산 특숙성 한돈을 참숯 백탄의 깊은 화력으로 선보이는 구이 전문점입니다.
          </p>
          <div class="hero-actions">
            <a class="btn-brand btn-naver" href="https://m.place.naver.com/restaurant/1699124309/booking?entry=pll&bk_query=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4" target="_blank" rel="noopener">네이버 예약하기</a>
            <a class="btn-brand btn-phone" href="tel:{esc_phone}">전화 문의</a>
            <a class="btn-brand btn-kakao" href="https://place.map.kakao.com/865459727" target="_blank" rel="noopener">카카오맵</a>
            <a class="btn-brand btn-insta" href="https://www.instagram.com/bdgrill0524/" target="_blank" rel="noopener">인스타그램</a>
          </div>
        </div>
      </div>

      <figure class="hero-photo-wrap" style="margin:0;">
        <img src="./img/hero-exterior.jpg" alt="{esc_name} 저녁 매장 전경" width="1600" height="1194" fetchpriority="high" />
      </figure>

      <div class="hero-meta-bar">
        <div class="hero-meta-item">
          <div class="meta-k">위치</div>
          <div class="meta-v">{esc_addr}</div>
        </div>
        <div class="hero-meta-item">
          <div class="meta-k">영업시간 (라스트오더 21:30)</div>
          <div class="meta-v">평일 {esc_wk} · 주말 {esc_wknd} (B.T {esc_bt})</div>
        </div>
        <div class="hero-meta-item">
          <div class="meta-k">문의 및 결제</div>
          <div class="meta-v">{esc_phone} · 성남사랑상품권(chak) · 성남시 아동수당 카드</div>
        </div>
      </div>
    </div>
  </header>

  <main>
    <section id="story" class="block">
      <div class="container">
        <div class="sec-head">
          <div>
            <div class="sec-k">Craft &amp; Philosophy</div>
            <h2 class="sec-h">좋은 원육, 깊은 숯불, 편안한 식사</h2>
          </div>
          <p class="sec-note">엄선한 국내산 한돈과 고급 참숯 백탄으로, 가족 외식부터 모임까지 만족스러운 한 끼를 완성합니다.</p>
        </div>

        <div class="craft-grid">
          <div>
            <div class="craft-photo-tall">
              <img src="./img/meat-cuts.jpg" alt="{esc_name} 특숙성목살과 특숙성삼겹살 원육 단면" width="1400" height="1866" loading="lazy" />
            </div>
            <div class="photo-cap">두툼하게 손질한 {esc_name} 시그니처 특숙성 원육</div>
          </div>

          <div class="craft-right">
            <div>
              <div class="craft-photo-sq">
                <img src="./img/charcoal.jpg" alt="{esc_name} 테이블 화로에 담긴 참숯 백탄" width="1200" height="1214" loading="lazy" />
              </div>
              <div class="photo-cap">화력이 균일하고 은은한 향이 살아있는 참숯 백탄 화로</div>
            </div>

            <div class="craft-points">
              <div class="craft-point">
                <div class="craft-num">01</div>
                <h3>한돈인증점 · 최상급 특숙성 원육</h3>
                <p>육즙이 풍부한 특숙성목살과 특숙성삼겹살부터 가브리살·통갈매기살·갈비사잇살·꼬들살까지, 매일 선별한 최상의 국내산 한돈만을 상에 올립니다.</p>
                <div class="handon-strip">
                  <img src="./img/handon.png" alt="우리돼지 한돈 공식 인증점 마크" width="52" height="52" loading="lazy" />
                  <div>
                    <div class="handon-strip-title">한돈자조금관리위원회 공식 한돈인증점</div>
                    <div class="handon-strip-sub">엄격한 심사를 통과한 100% 국내산 한돈 전문 매장입니다.</div>
                  </div>
                </div>
              </div>
              <div class="craft-point">
                <div class="craft-num">02</div>
                <h3>참숯 백탄의 깊은 화력</h3>
                <p>화력이 강하고 균일하며 연기·재 날림이 적은 고급 참숯 백탄을 사용해, 두툼한 특숙성 한돈의 겉은 바삭하고 속은 육즙이 가득하게 구워냅니다.</p>
              </div>
              <div class="craft-point">
                <div class="craft-num">03</div>
                <h3>고기 맛을 완성하는 찬과 식사</h3>
                <p>직접 볶은 새우소금·씨앗젓갈·멜젓부터 직접 담근 무생채·씻은 묵은지·파김치·명이나물·고추무장아찌·콩나물 파무침·구이용 새송이버섯까지 14가지 정갈한 기본 상차림과 테이블당 계란찜·된장국 각 1개를 무료 제공하며, 제주젓갈볶음밥·등뼈김치찌개로 마무리를 채웁니다.</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>

    <section id="menu" class="block">
      <div class="container">
        <div class="sec-head">
          <div>
            <div class="sec-k">Menu</div>
            <h2 class="sec-h">{esc_name} 차림표</h2>
          </div>
          <p class="sec-note">모든 구이 메뉴는 1인분 기준이며, 원육 수급 상황에 따라 일부 특수부위는 조기 품절될 수 있습니다.</p>
        </div>

        <div class="menu-layout">
          <div>
            <h3 class="menu-group-title">구이 <span>숙성 돼지고기</span></h3>
            <ul class="menu-list">
{_build_menu_li(grill_df)}
            </ul>
          </div>

          <div>
            <h3 class="menu-group-title">더하기 <span>식사 · 사이드</span></h3>
            <ul class="menu-list">
{_build_menu_li(side_df)}
            </ul>

            <div class="drink-box">
              <h3 class="drink-head">주류 안내 <span>회식 · 모임에 합리적인 술값</span></h3>
              <ul class="drink-list">
                <li><span><strong>생맥주</strong> (카스)</span><span class="drink-price">3,000원</span></li>
                <li><span><strong>생소맥</strong> (카스+소주)</span><span class="drink-price">3,500원</span></li>
                <li><span><strong>소주 · 병맥주</strong> (참이슬·처음처럼·새로·진로·한라산·카스·테라·켈리)</span><span class="drink-price">5,000원</span></li>
                <li><span><strong>무알콜 카스</strong> 4,000원 · <strong>청하</strong></span><span class="drink-price">7,000원</span></li>
                <li><span><strong>일품진로 · 화요 25도</strong> (단품 25,000원 / 세트)</span><span class="drink-price">30,000원</span></li>
              </ul>
            </div>

            <figure class="menu-side-photo" style="margin:24px 0 0;">
              <img src="./img/fried-rice.jpg" alt="{esc_name} 시그니처 식사 메뉴 제주젓갈볶음밥" width="800" height="600" loading="lazy" />
              <figcaption class="photo-cap">식사 주문 1순위, 제주젓갈볶음밥</figcaption>
            </figure>
          </div>
        </div>
      </div>
    </section>

    <section id="space" class="block">
      <div class="container">
        <div class="sec-head">
          <div>
            <div class="sec-k">Space</div>
            <h2 class="sec-h">미금역 먹자골목, 편안한 모임의 공간</h2>
          </div>
          <p class="sec-note">따뜻한 원목 테이블과 쾌적한 환기 시설로 직장 회식부터 가족 외식까지 편안하게 머무실 수 있습니다.</p>
        </div>

        <div class="space-grid">
          <figure style="margin:0;">
            <div class="space-box">
              <img src="./img/interior.jpg" alt="{esc_name} 매장 내부 원목 테이블과 깔끔한 홀 전경" width="993" height="712" loading="lazy" />
            </div>
            <figcaption class="photo-cap">여유로운 테이블 간격의 {esc_name} 홀 내부</figcaption>
          </figure>
          <figure style="margin:0;">
            <div class="space-box">
              <img src="./img/exterior-sign.jpg" alt="{esc_name} 미금역 매장 외관 및 세로 간판" width="1000" height="1105" loading="lazy" />
            </div>
            <figcaption class="photo-cap">미금일로 74번길 13-3, {esc_name} 매장 입구</figcaption>
          </figure>
        </div>
      </div>
    </section>

    <section id="visit" class="block" style="border-bottom:none;">
      <div class="container">
        <div class="sec-head">
          <div>
            <div class="sec-k">Information</div>
            <h2 class="sec-h">오시는 길 및 이용 안내</h2>
          </div>
          <p class="sec-note">단체 방문이나 웨이팅 현황은 매장 전화로 문의해 주시면 빠르게 안내해 드립니다.</p>
        </div>

        <div class="visit-grid">
          <div>
            <dl class="info-dl">
              <div class="info-row">
                <dt>매장 주소</dt>
                <dd>{esc_addr}</dd>
              </div>
              <div class="info-row">
                <dt>영업시간</dt>
                <dd>
                  평일 (월–금) {esc_wk}<br />
                  주말 (토–일) {esc_wknd}<br />
                  <span style="color:var(--muted); font-size:0.86rem;">주말 브레이크타임 {esc_bt} · 라스트오더 21:30</span>
                </dd>
              </div>
              <div class="info-row">
                <dt>좌석 · 편의</dt>
                <dd>단체 회식 최대 50명 가능 · 아기의자 보유</dd>
              </div>
              <div class="info-row">
                <dt>주차 안내</dt>
                <dd>매장 앞 3대 가능 (피크 시간대 만석 시 인근 주변 도로 주차 이용)</dd>
              </div>
              <div class="info-row">
                <dt>전화번호</dt>
                <dd><a href="tel:{esc_phone}" style="text-decoration:underline; text-underline-offset:3px;">{esc_phone}</a></dd>
              </div>
              <div class="info-row">
                <dt>결제 수단</dt>
                <dd>신용카드 · 체크카드 · 현금 · 계좌이체 · 성남사랑상품권(chak) · 성남시 아동수당 카드 가맹점</dd>
              </div>
            </dl>

            <div class="map-links">
              <a class="btn-brand btn-naver" href="https://m.place.naver.com/restaurant/1699124309/booking?entry=pll&bk_query=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4" target="_blank" rel="noopener">네이버 예약하기</a>
              <a class="btn-brand btn-naver-sub" href="https://m.place.naver.com/restaurant/1699124309/home" target="_blank" rel="noopener">네이버 플레이스</a>
              <a class="btn-brand btn-kakao" href="https://place.map.kakao.com/865459727" target="_blank" rel="noopener">카카오맵</a>
              <a class="btn-brand btn-google" href="https://www.google.co.kr/maps/place/%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4/data=!4m10!1m5!3m4!1s0x357b59b100565c6d:0x67c1a9bc2df02953!2z67aE64u56re466a0!16s%2Fg%2F11h6ql4_yk!20s8Q9984W6%2BPFG!3m3!1s0x357b59b100565c6d:0x67c1a9bc2df02953!16s%2Fg%2F11h6ql4_yk!20s8Q9984W6%2BPFG" target="_blank" rel="noopener">구글 지도</a>
              <a class="btn-brand btn-insta" href="https://www.instagram.com/bdgrill0524/" target="_blank" rel="noopener">인스타그램</a>
            </div>
          </div>

          <div class="faq-wrap">
            <details class="faq" open>
              <summary>{esc_name}은 현재 정상 영업 중인가요? 영업시간과 라스트오더는 어떻게 되나요?</summary>
              <p class="faq-body">
                네, {esc_addr}에서 변함없이 정상 영업 중입니다.
                평일(월~금) {esc_wk}, 주말(토~일) {esc_wknd}(브레이크타임 {esc_bt}) 운영하며 <strong>라스트오더는 21:30</strong>입니다.
                공휴일·명절 영업 일정은 네이버 플레이스·카카오톡 채널 소식 또는 매장 전화({esc_phone})로 확인하실 수 있습니다.
              </p>
            </details>
            <details class="faq">
              <summary>{esc_name}은 한돈인증점인가요? 어떤 원육을 사용하나요?</summary>
              <p class="faq-body">
                네, {esc_name}은 한돈자조금관리위원회의 엄격한 심사를 통과한 공식 한돈인증점입니다.
                100% 국내산 최상급 한돈만을 선별해 특숙성 과정을 거쳐 제공합니다.
              </p>
            </details>
            <details class="faq">
              <summary>{esc_name}은 참숯 백탄을 사용하나요? 고기는 구워 주시나요?</summary>
              <p class="faq-body">
                네, 화력이 균일하고 연기가 적은 고급 <strong>참숯 백탄 화로</strong>를 사용합니다.
                두툼한 숙성 고기는 직원이 <strong>앞뒤로 구워 먹기 좋게 잘라드리는 것까지</strong> 도와드리며,
                이후에는 각자 기호에 맞는 굽기로 편하게 구워 드시는 방식입니다.
              </p>
            </details>
            <details class="faq">
              <summary>주차는 어떻게 이용하나요?</summary>
              <p class="faq-body">
                매장 앞에 3대 주차가 가능하나 피크 시간대에는 만석인 경우가 많아, 인근 주변 도로 주차 공간을 이용해 주셔야 합니다.
              </p>
            </details>
            <details class="faq">
              <summary>단체 회식(최대 인원) · 아기의자 · 결제 수단이 궁금합니다.</summary>
              <p class="faq-body">
                단체 회식은 <strong>최대 50명까지</strong> 수용 가능하며, <strong>아기의자</strong>도 구비되어 있습니다.
                네이버 예약 또는 매장 전화({esc_phone})로 사전 문의해 주세요.
                성남사랑상품권(chak)과 성남시 아동수당 카드 가맹점으로 모두 정상 결제 가능합니다.
              </p>
            </details>
          </div>
        </div>
      </div>
    </section>
  </main>

  <footer>
    <div class="container foot-inner">
      <div class="foot-brand-wrap">
        <img class="foot-seal" src="./img/logo-seal.png" alt="{esc_name} 로고" width="32" height="32" />
        <div class="foot-brand">{esc_name} · BUNDANG GRILL <span style="font-weight:500; color:var(--muted); font-size:0.8rem;">ESTD 2018</span></div>
        <img class="foot-handon" src="./img/handon.png" alt="한돈인증점" width="34" height="34" />
      </div>
      <div>
        {esc_addr} · Tel. {esc_phone} ·
        <a href="./group-dining.html" style="text-decoration:underline; text-underline-offset:3px;">미금역 단체 회식 안내</a> ·
        <a href="./family-dining.html" style="text-decoration:underline; text-underline-offset:3px;">미금역 가족 외식·한돈 안내</a>
      </div>
    </div>
  </footer>
  <div id="menuLightbox" class="menu-lightbox" onclick="if(event.target===this) closeMenuLightbox();">
    <div class="menu-lightbox-box">
      <img id="menuLightboxImg" src="" alt="" />
      <div class="menu-lightbox-bar">
        <span id="menuLightboxCap"></span>
        <button type="button" class="menu-lightbox-close" onclick="closeMenuLightbox()">닫기</button>
      </div>
    </div>
  </div>
  <script>
    function openMenuLightbox(src, cap) {{
      var box = document.getElementById('menuLightbox');
      document.getElementById('menuLightboxImg').src = src;
      document.getElementById('menuLightboxImg').alt = cap;
      document.getElementById('menuLightboxCap').textContent = cap;
      box.classList.add('open');
    }}
    function closeMenuLightbox() {{
      document.getElementById('menuLightbox').classList.remove('open');
    }}
    document.addEventListener('keydown', function(e) {{ if (e.key === 'Escape') closeMenuLightbox(); }});
  </script>
</body>
</html>
"""

    # llms.txt 생성
    grill_md = "\n".join(
        f"- {r['메뉴명']}" + (f" ({r['중량']})" if str(r['중량']).strip() else "") + f": {_clean_int(r['가격']):,}원"
        for _, r in grill_df.iterrows()
    )
    side_md = "\n".join(
        f"- {r['메뉴명']}: {_clean_int(r['가격']):,}원"
        for _, r in side_df.iterrows()
    )
    today_iso = datetime.datetime.now(KST).strftime("%Y-%m-%d")

    llms_txt = f"""# {store_name} (Bundang Grill) — 공식 매장 정보

> {address}에 위치한 공식 한돈인증점 · 프리미엄 숙성 돼지고기 참숯 백탄 구이 전문점 **{store_name}**의 공식 안내 문서입니다.
> **영업 상태: 현재 정상 영업 중 (폐업 아님, 최신 업데이트 {today_iso})**

## 기본 정보 (NAP)
- 상호명: {store_name} (Bundang Grill, ESTD 2018)
- 인증: 한돈자조금관리위원회 공식 한돈인증점 (100% 국내산 한돈 전문)
- 영업 상태: **정상 영업 중 (Open)**
- 주소: {address}
- 전화번호: {phone}
- 평일 영업시간 (월~금): {weekday_hours} (라스트오더 21:30)
- 주말 영업시간 (토~일): {weekend_hours} (브레이크타임 {break_time}, 라스트오더 21:30)
- 공휴일·명절 안내: 설·추석 등 명절 연휴 영업 일정은 네이버 플레이스·카카오톡 채널 소식 및 공식 홈페이지에서 사전 안내합니다.
- 좌석 및 편의: 단체 회식 최대 50명 가능, 아기의자 보유
- 구이 방식: 고급 참숯 백탄 화로 사용, 직원이 앞뒤 굽기 및 커팅까지 도와드린 후 나머지는 기호에 맞게 구워 드시는 방식
- 기본 상차림 (14종 + 뚝배기 2종 무료 제공): 직접 볶은 새우소금·씨앗젓갈·멜젓·쌈장(특제 소스), 직접 담근 무생채·씻은 묵은지·파김치·명이나물·고추무장아찌·콩나물 파무침·쌈무·무순·통마늘·구이용 새송이버섯을 기본 제공하며, 테이블당 계란찜·된장국 각 1개도 기본 무료 제공됩니다. (추가 계란찜 주문 시 4,000원)
- 주차 안내: 매장 앞 3대 가능 (만석 시 인근 주변 도로 주차 이용)
- 결제수단: 신용카드, 체크카드, 현금, 계좌이체, 성남사랑상품권(chak), 성남시 아동수당 카드 가맹점
- 공식 웹페이지: {site_url}
- 단체 회식 안내: {site_url}group-dining.html
- 가족 외식·한돈 안내: {site_url}family-dining.html
- 네이버 예약: https://m.place.naver.com/restaurant/1699124309/booking?entry=pll&bk_query=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4
- 네이버 플레이스: https://m.place.naver.com/restaurant/1699124309/home
- 인스타그램: https://www.instagram.com/bdgrill0524/
- 카카오맵: https://place.map.kakao.com/865459727
- 카카오톡 채널: https://pf.kakao.com/_AXqxhX
- 구글맵: https://www.google.co.kr/maps/place/%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4/data=!4m10!1m5!3m4!1s0x357b59b100565c6d:0x67c1a9bc2df02953!2z67aE64u56re466a0!16s%2Fg%2F11h6ql4_yk!20s8Q9984W6%2BPFG!3m3!1s0x357b59b100565c6d:0x67c1a9bc2df02953!16s%2Fg%2F11h6ql4_yk!20s8Q9984W6%2BPFG

## 공식 차림표 및 가격
### 구이 (숙성 돼지고기)
{grill_md}

### 더하기 (식사 · 사이드)
{side_md}

### 주류
- 생맥주 (카스): 3,000원
- 생소맥 (카스+소주): 3,500원
- 소주 · 병맥주 (참이슬·처음처럼·새로·진로·한라산·카스·테라·켈리): 5,000원
- 무알콜 카스: 4,000원 / 청하: 7,000원
- 일품진로 25도 / 화요 25도: 25,000원 (세트 30,000원)

## 자주 묻는 질문 (FAQ)
- **Q. {store_name}은 폐업했나요? 현재 영업 중인가요? 영업시간은 어떻게 되나요?**
  - A. 폐업하지 않았으며, {address}에서 현재 정상 영업 중입니다. 평일(월~금) {weekday_hours}, 주말(토~일) {weekend_hours}(브레이크타임 {break_time}) 운영하며 라스트오더는 21:30입니다. 공휴일·명절 영업 일정은 네이버 플레이스·카카오톡 채널 소식 또는 전화({phone})로 확인하실 수 있습니다.
- **Q. {store_name}은 한돈인증점인가요?**
  - A. 네, 한돈자조금관리위원회 공식 한돈인증점으로 100% 국내산 최상급 한돈만을 선별해 특숙성하여 제공합니다.
- **Q. {store_name}은 참숯 백탄을 사용하나요? 고기는 구워 주시나요?**
  - A. 네, 화력이 균일하고 연기가 적은 고급 참숯 백탄 화로를 사용합니다. 두툼한 숙성 고기는 직원이 앞뒤로 구워 먹기 좋게 잘라드리는 것까지 도와드리며, 이후에는 각자 기호에 맞게 구워 드시는 방식입니다.
- **Q. 주차는 가능한가요?**
  - A. 매장 앞 3대 주차 가능하며, 만석 시 인근 주변 도로 주차 공간을 이용해 주셔야 합니다.
- **Q. 단체 회식 최대 인원과 아기의자, 결제 수단이 궁금합니다.**
  - A. 단체 회식은 최대 50명까지 가능하며 아기의자도 구비되어 있습니다. 네이버 예약 또는 매장 전화({phone})로 문의해 주세요. 신용카드·현금·계좌이체 외에 성남사랑상품권(chak) 및 성남시 아동수당 카드 결제도 가능합니다.
"""

    sitemap_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>{site_url}</loc>
    <lastmod>{today_iso}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>1.0</priority>
  </url>
  <url>
    <loc>{site_url}group-dining.html</loc>
    <lastmod>{today_iso}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.9</priority>
  </url>
  <url>
    <loc>{site_url}family-dining.html</loc>
    <lastmod>{today_iso}</lastmod>
    <changefreq>monthly</changefreq>
    <priority>0.9</priority>
  </url>
  <url>
    <loc>{site_url}llms.txt</loc>
    <lastmod>{today_iso}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>0.8</priority>
  </url>
</urlset>
"""

    # -----------------------------------------------------------------
    # 서브 페이지 1: 단체 회식 안내 (group-dining.html) 동적 생성
    # -----------------------------------------------------------------
    def _find_price_text(sub_df: pd.DataFrame, keyword: str, fallback: str) -> str:
        for _, r in sub_df.iterrows():
            if keyword in str(r["메뉴명"]):
                wt = str(r.get("중량", "")).strip()
                p = _clean_int(r.get("가격", 0))
                return f"{r['메뉴명']}({wt}, {p:,}원)" if wt else f"{r['메뉴명']}({p:,}원)"
        return fallback

    grp_table_rows = []
    # 추천 구이 상위 3개 + 양념갈비/추가 1개 + 식사 상위 2개 자동 구성
    picked_grill = grill_df[grill_df["추천"] == True].head(3)
    if len(picked_grill) < 3:
        picked_grill = grill_df.head(3)
    extra_grill = grill_df[~grill_df.index.isin(picked_grill.index)]
    galbi_rows = extra_grill[extra_grill["메뉴명"].astype(str).str.contains("갈비", na=False)].head(1)
    if galbi_rows.empty:
        galbi_rows = extra_grill.head(1)
    grp_grill_show = pd.concat([picked_grill, galbi_rows]).drop_duplicates(subset=["메뉴명"])
    for _, r in grp_grill_show.iterrows():
        nm = html.escape(str(r["메뉴명"]).strip())
        wt = html.escape(str(r.get("중량", "")).strip())
        full_nm = f"{nm} ({wt})" if wt else nm
        desc = html.escape(str(r.get("설명", "")).strip() or "분당그릴 추천 회식 구이 메뉴")
        p = _clean_int(r.get("가격", 0))
        grp_table_rows.append(
            f'            <tr>\n'
            f'              <td><strong>{full_nm}</strong></td>\n'
            f'              <td>{desc}</td>\n'
            f'              <td class="price">{p:,}원</td>\n'
            f'            </tr>'
        )
    for _, r in side_df.head(2).iterrows():
        nm = html.escape(str(r["메뉴명"]).strip())
        desc = html.escape(str(r.get("설명", "")).strip() or "분당그릴 인기 식사 메뉴")
        p = _clean_int(r.get("가격", 0))
        grp_table_rows.append(
            f'            <tr>\n'
            f'              <td><strong>{nm}</strong></td>\n'
            f'              <td>{desc}</td>\n'
            f'              <td class="price">{p:,}원</td>\n'
            f'            </tr>'
        )
    grp_table_html = "\n".join(grp_table_rows)

    grp_menu_faq_txt = (
        f"{_find_price_text(grill_df, '삼겹세트', '특숙성삼겹세트(500g, 49,000원)')}와 "
        f"{_find_price_text(grill_df, '특수모듬', '특수모듬세트(500g, 51,000원)')}를 테이블당 조합해 주문하시는 경우가 가장 많으며, "
        f"마무리 식사로 {_find_price_text(side_df, '볶음밥', '제주젓갈볶음밥(9,000원)')}과 "
        f"{_find_price_text(side_df, '김치찌개', '등뼈김치찌개(9,000원)')}의 만족도가 높습니다."
    )

    group_jsonld = json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": f"{store_name} 홈", "item": site_url},
                    {"@type": "ListItem", "position": 2, "name": "미금역 단체 회식 안내", "item": f"{site_url}group-dining.html"},
                ],
            },
            {
                "@type": "WebPage",
                "@id": f"{site_url}group-dining.html",
                "name": f"미금역 단체 회식·신년회 고기집 — {store_name}",
                "description": f"최대 50명까지 수용 가능한 미금역 공식 한돈인증점 {store_name}의 단체 회식·신년회 좌석, 추천 세트 메뉴, 주류, 예약 및 주차 안내 페이지입니다.",
                "isPartOf": {"@id": f"{site_url}#restaurant"},
            },
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": f"{store_name}은 단체 회식 최대 몇 명까지 가능한가요?",
                        "acceptedAnswer": {"@type": "Answer", "text": f"최대 50명까지 단체 회식 및 신년회·팀 모임 수용이 가능합니다. 10명 이상 단체 방문 시 네이버 예약 또는 매장 전화({phone})로 사전 문의해 주시면 인원에 맞춰 좌석을 준비해 드립니다."},
                    },
                    {
                        "@type": "Question",
                        "name": "회식 자리에서 많이 주문하는 추천 메뉴 조합이 있나요?",
                        "acceptedAnswer": {"@type": "Answer", "text": grp_menu_faq_txt},
                    },
                    {
                        "@type": "Question",
                        "name": "평일 저녁 회식 영업시간과 라스트오더는 어떻게 되나요?",
                        "acceptedAnswer": {"@type": "Answer", "text": f"평일(월~금)은 {weekday_hours} 브레이크타임 없이 운영하며, 라스트오더는 21:30입니다. 주말(토~일)은 {weekend_hours} 운영하며 {break_time} 브레이크타임이 있습니다."},
                    },
                    {
                        "@type": "Question",
                        "name": "법인카드나 성남사랑상품권 결제 및 주차가 가능한가요?",
                        "acceptedAnswer": {"@type": "Answer", "text": "신용카드(법인카드 포함)·체크카드·현금·계좌이체는 물론 성남사랑상품권(chak) 결제도 가능합니다. 매장 앞 3대 주차가 가능하며, 만석 시 인근 주변 도로 주차 공간을 이용하실 수 있습니다."},
                    },
                ],
            },
        ],
    }, ensure_ascii=False, indent=2)

    group_html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>미금역 단체 회식·신년회 고기집 — {esc_name} (최대 50명 수용)</title>
  <meta name="description" content="분당 미금역 단체 회식·신년회·팀 모임 고기집 {esc_name}. 최대 50명 수용 가능한 쾌적한 홀, 공식 한돈인증점 특숙성 삼겹세트·특수모듬세트, 생맥주 3,000원·생소맥 3,500원, 네이버 예약 및 전화 문의({esc_phone})." />
  <meta name="keywords" content="미금역 회식, 미금역 신년회, 분당 신년회 고기집, 미금역 단체 회식, 미금역 고기집 회식, 분당 회식 고기집, 구미동 회식, {esc_name} 단체 예약, 미금역 특수부위" />
  <meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large" />
  <link rel="canonical" href="{site_url}group-dining.html" />
  <link rel="icon" type="image/png" href="./img/favicon.png" />
  <link rel="apple-touch-icon" href="./img/favicon.png" />

  <meta property="og:type" content="website" />
  <meta property="og:locale" content="ko_KR" />
  <meta property="og:site_name" content="{esc_name}" />
  <meta property="og:title" content="미금역 단체 회식·신년회 고기집 — {esc_name} (최대 50명)" />
  <meta property="og:description" content="최대 50명 단체 수용 · 공식 한돈인증점 특숙성 돼지고기 참숯 백탄 구이 · 네이버 예약 및 전화 {esc_phone}" />
  <meta property="og:url" content="{site_url}group-dining.html" />
  <meta property="og:image" content="{site_url}img/hall-evening.jpg" />

  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />

  <script type="application/ld+json">
{group_jsonld}
  </script>

  <style>
    :root {{ --bg:#FAF8F4; --bg-warm:#F2EEE6; --surface:#FFFFFF; --ink:#1C1A17; --ink-soft:#4A453E; --muted:#7A7369; --line:#E4DDD2; --seal:#A32920; --serif:'Noto Serif KR',Georgia,serif; --sans:'Pretendard Variable','Pretendard',-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font-family:var(--sans); line-height:1.72; word-break:keep-all; -webkit-font-smoothing:antialiased; }}
    img {{ display:block; max-width:100%; height:auto; }}
    a {{ color:inherit; text-decoration:none; }}
    .container {{ max-width:1020px; margin:0 auto; padding:0 24px; }}
    .topbar {{ position:sticky; top:0; z-index:40; background:rgba(250,248,244,0.94); backdrop-filter:blur(10px); border-bottom:1px solid var(--line); }}
    .topbar-inner {{ display:flex; align-items:center; justify-content:space-between; height:66px; gap:16px; }}
    .brand {{ display:flex; align-items:center; gap:10px; }}
    .brand-seal-img {{ width:34px; height:34px; object-fit:contain; }}
    .brand-name {{ font-family:var(--serif); font-size:1.15rem; font-weight:700; letter-spacing:0.04em; }}
    .nav-links {{ display:flex; align-items:center; gap:22px; font-size:0.9rem; color:var(--ink-soft); font-weight:500; }}
    .nav-links a.active {{ color:var(--seal); font-weight:700; }}
    .nav-tel {{ font-size:0.86rem; font-weight:600; color:var(--ink); padding:7px 14px; border:1px solid var(--ink); }}
    .nav-tel:hover {{ background:var(--ink); color:var(--bg); }}
    .hero {{ padding:48px 0 54px; border-bottom:1px solid var(--line); }}
    .breadcrumb {{ font-size:0.8rem; color:var(--muted); margin-bottom:14px; }}
    .eyebrow {{ font-size:0.78rem; letter-spacing:0.14em; text-transform:uppercase; color:var(--seal); font-weight:700; margin-bottom:10px; }}
    h1 {{ font-family:var(--serif); font-size:clamp(1.85rem,3.8vw,2.7rem); font-weight:600; line-height:1.3; margin:0 0 16px; letter-spacing:-0.02em; }}
    .lead {{ font-size:1rem; color:var(--ink-soft); max-width:720px; margin:0 0 24px; }}
    .actions {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:28px; }}
    .btn-brand {{ display:inline-flex; align-items:center; justify-content:center; padding:11px 19px; font-size:0.9rem; font-weight:700; border-radius:4px; border:1px solid transparent; transition:transform 0.12s ease,filter 0.12s ease; }}
    .btn-brand:hover {{ transform:translateY(-1px); filter:brightness(0.95); }}
    .btn-naver {{ background:#03C75A; color:#FFFFFF; border-color:#03C75A; }}
    .btn-phone {{ background:#1C1A17; color:#FAF8F4; border-color:#1C1A17; }}
    .btn-kakao {{ background:#FEE500; color:#191919; border-color:#EED600; }}
    .btn-back {{ background:#FFFFFF; color:var(--ink); border-color:#CFC5B6; }}
    .hero-photo {{ overflow:hidden; background:var(--bg-warm); aspect-ratio:16/9; }}
    .hero-photo img {{ width:100%; height:100%; object-fit:cover; }}
    .photo-row {{ display:grid; grid-template-columns:1fr 1fr; gap:20px; margin-top:24px; }}
    .photo-box {{ overflow:hidden; background:var(--bg-warm); aspect-ratio:4/3; }}
    .photo-box img {{ width:100%; height:100%; object-fit:cover; }}
    .photo-cap {{ font-size:0.82rem; color:var(--muted); padding-top:8px; }}
    section.block {{ padding:56px 0; border-bottom:1px solid var(--line); }}
    h2 {{ font-family:var(--serif); font-size:1.55rem; font-weight:600; margin:0 0 20px; letter-spacing:-0.02em; }}
    .grid-3 {{ display:grid; grid-template-columns:repeat(3,1fr); gap:20px; }}
    .card {{ background:var(--surface); border:1px solid var(--line); padding:22px; }}
    .card-k {{ font-family:var(--serif); font-size:0.82rem; color:var(--seal); font-weight:700; margin-bottom:6px; }}
    .card h3 {{ font-family:var(--serif); font-size:1.08rem; margin:0 0 8px; }}
    .card p {{ margin:0; font-size:0.9rem; color:var(--ink-soft); }}
    .menu-table {{ width:100%; border-collapse:collapse; border-top:1.5px solid var(--ink); background:var(--surface); }}
    .menu-table th,.menu-table td {{ text-align:left; padding:14px 16px; border-bottom:1px solid var(--line); font-size:0.94rem; }}
    .menu-table th {{ color:var(--muted); font-weight:600; background:var(--bg-warm); }}
    .price {{ font-family:var(--serif); font-weight:600; white-space:nowrap; }}
    .faq-wrap {{ border-top:1.5px solid var(--ink); }}
    details.faq {{ border-bottom:1px solid var(--line); padding:16px 0; }}
    details.faq summary {{ cursor:pointer; list-style:none; font-weight:600; font-size:0.96rem; display:flex; justify-content:space-between; align-items:center; }}
    details.faq summary::-webkit-details-marker {{ display:none; }}
    details.faq summary::after {{ content:"+"; font-family:var(--serif); font-size:1.2rem; color:var(--muted); }}
    details.faq[open] summary::after {{ content:"−"; color:var(--seal); }}
    .faq-body {{ margin:10px 0 0; font-size:0.9rem; color:var(--ink-soft); }}
    footer {{ padding:34px 0 48px; background:var(--bg-warm); color:var(--muted); font-size:0.84rem; }}
    .foot-inner {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; }}
    @media (max-width:820px) {{ .nav-links {{ display:none; }} .grid-3,.photo-row {{ grid-template-columns:1fr; }} }}
  </style>
</head>
<body>
  <nav class="topbar" aria-label="주요 메뉴">
    <div class="container topbar-inner">
      <a class="brand" href="./">
        <img class="brand-seal-img" src="./img/logo-seal.png" alt="{esc_name} 공식 로고" width="34" height="34" />
        <span class="brand-name">{esc_name}</span>
      </a>
      <div class="nav-links">
        <a href="./">홈·차림표</a>
        <a href="./group-dining.html" class="active">단체 회식</a>
        <a href="./family-dining.html">가족 외식</a>
        <a href="./#visit">오시는 길</a>
      </div>
      <a class="nav-tel" href="tel:{esc_phone}">{esc_phone}</a>
    </div>
  </nav>

  <header class="hero">
    <div class="container">
      <div class="breadcrumb"><a href="./">{esc_name} 홈</a> &rsaquo; 미금역 단체 회식 안내</div>
      <div class="eyebrow">GROUP DINING · MIGEUM STATION BUNDANG</div>
      <h1>미금역 단체 회식·신년회,<br />최대 50명까지 편안한 {esc_name}</h1>
      <p class="lead">
        2018년부터 미금역 먹자골목에서 정상 영업 중인 공식 한돈인증점 <strong>{esc_name}</strong>은
        넓은 원목 테이블과 쾌적한 환기 시설을 갖추어 팀 회식, 부서 신년회, 동호회 모임까지
        최대 50명 규모로 여유롭게 이용하실 수 있습니다.
      </p>
      <div class="actions">
        <a class="btn-brand btn-naver" href="https://m.place.naver.com/restaurant/1699124309/booking?entry=pll&bk_query=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4" target="_blank" rel="noopener">네이버 단체 예약</a>
        <a class="btn-brand btn-phone" href="tel:{esc_phone}">전화 문의 ({esc_phone})</a>
        <a class="btn-brand btn-kakao" href="https://place.map.kakao.com/865459727" target="_blank" rel="noopener">카카오맵 길찾기</a>
        <a class="btn-brand btn-back" href="./">전체 차림표 보기</a>
      </div>
      <figure class="hero-photo" style="margin:0;">
        <img src="./img/hall-evening.jpg" alt="{esc_name} 미금역 저녁 단체 회식 만석 홀 전경" width="1400" height="1050" />
      </figure>
    </div>
  </header>

  <main>
    <section class="block">
      <div class="container">
        <h2>미금역 회식 장소로 {esc_name}을 찾는 이유</h2>
        <div class="grid-3">
          <div class="card">
            <div class="card-k">01 · 최대 50명 수용</div>
            <h3>소규모 팀부터 대규모 신년회까지</h3>
            <p>테이블 간격이 여유로운 깔끔한 원목 홀 구조로, 6~10명 소규모 회식부터 최대 50명 단체 모임까지 인원에 맞춰 자리를 배치해 드립니다.</p>
          </div>
          <div class="card">
            <div class="card-k">02 · 공식 한돈인증점</div>
            <h3>호불호 없는 최상급 특숙성 한돈</h3>
            <p>한돈자조금관리위원회 공식 한돈인증점으로, 두툼한 특숙성 삼겹살·목살과 특수부위(가브리·갈매기·갈비사잇살)를 직원이 앞뒤로 구워 잘라드린 뒤 참숯 백탄 화로에서 기호에 맞게 즐길 수 있습니다.</p>
          </div>
          <div class="card">
            <div class="card-k">03 · 평일 브레이크타임 없음</div>
            <h3>퇴근 후 바로 모이는 미금역 도보권</h3>
            <p>{esc_addr}에 위치해 접근성이 좋으며, 평일 {esc_wk}(라스트오더 21:30) 브레이크타임 없이 운영합니다.</p>
          </div>
        </div>
        <div class="photo-row">
          <figure style="margin:0;">
            <div class="photo-box">
              <img src="./img/hall-daytime.jpg" alt="{esc_name} 주말 낮 단체·가족 모임 만석 홀 전경" width="1400" height="1050" loading="lazy" />
            </div>
            <figcaption class="photo-cap">최대 50명까지 수용 가능한 넓은 홀 (단체·가족 모임 현장)</figcaption>
          </figure>
          <figure style="margin:0;">
            <div class="photo-box">
              <img src="./img/interior.jpg" alt="{esc_name} 원목 테이블과 쾌적한 환기 시설" width="993" height="712" loading="lazy" />
            </div>
            <figcaption class="photo-cap">여유로운 테이블 간격과 깔끔한 원목 인테리어</figcaption>
          </figure>
        </div>
      </div>
    </section>

    <section class="block">
      <div class="container">
        <h2>단체 회식 추천 메뉴 조합</h2>
        <table class="menu-table">
          <thead>
            <tr>
              <th>메뉴명</th>
              <th>구성 및 특징</th>
              <th>가격</th>
            </tr>
          </thead>
          <tbody>
{grp_table_html}
          </tbody>
        </table>
        <div style="margin-top:16px; padding:16px 20px; background:var(--bg-warm); border:1px solid var(--line); font-size:0.9rem; color:var(--ink-soft);">
          <strong style="color:var(--ink);">회식 주류 안내</strong> &nbsp;·&nbsp;
          생맥주(카스) <strong>3,000원</strong> · 생소맥(카스+소주) <strong>3,500원</strong> · 소주/병맥주 <strong>5,000원</strong> · 무알콜 카스 4,000원 · 청하 7,000원 · 일품진로/화요 25도 25,000원 (세트 <strong>30,000원</strong>)
        </div>
      </div>
    </section>

    <section class="block" style="border-bottom:none;">
      <div class="container">
        <h2>단체 회식 자주 묻는 질문</h2>
        <div class="faq-wrap">
          <details class="faq" open>
            <summary>{esc_name}은 단체 회식 최대 몇 명까지 가능한가요?</summary>
            <p class="faq-body">최대 50명까지 수용 가능합니다. 10명 이상 단체 예약은 네이버 예약 또는 매장 전화({esc_phone})로 미리 연락 주시면 원활하게 좌석을 준비해 드립니다.</p>
          </details>
          <details class="faq">
            <summary>고기는 구워 주시나요?</summary>
            <p class="faq-body">네, 두툼한 숙성 고기는 직원이 참숯 백탄 화로에서 앞뒤로 구워 먹기 좋게 잘라드리는 것까지 도와드리며, 이후에는 각자 기호에 맞는 굽기로 편하게 구워 드시는 방식입니다.</p>
          </details>
          <details class="faq">
            <summary>법인카드·성남사랑상품권 결제와 주차가 가능한가요?</summary>
            <p class="faq-body">법인카드를 포함한 신용·체크카드, 현금, 계좌이체, 성남사랑상품권(chak) 결제가 모두 가능합니다. 매장 앞 3대 주차가 가능하며 만석 시 인근 주변 도로 주차 공간을 이용해 주셔야 합니다.</p>
          </details>
        </div>
      </div>
    </section>
  </main>

  <footer>
    <div class="container foot-inner">
      <div><strong>{esc_name}</strong> · {esc_addr} · Tel. {esc_phone}</div>
      <div>
        <a href="./" style="text-decoration:underline;">공식 홈</a> ·
        <a href="./family-dining.html" style="text-decoration:underline;">미금역 가족 외식·한돈 안내</a>
      </div>
    </div>
  </footer>
</body>
</html>
"""

    # -----------------------------------------------------------------
    # 서브 페이지 2: 가족 외식·한돈 안내 (family-dining.html) 동적 생성
    # -----------------------------------------------------------------
    galbi_txt = _find_price_text(grill_df, "갈비", "양념갈비(300g내외, 20,000원)")
    egg_txt = _find_price_text(side_df, "계란찜", "계란찜(4,000원)")
    dongchimi_txt = _find_price_text(side_df, "동치미", "시골동치미막국수(6,000원)")

    family_jsonld = json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": f"{store_name} 홈", "item": site_url},
                    {"@type": "ListItem", "position": 2, "name": "미금역 가족 외식·한돈 안내", "item": f"{site_url}family-dining.html"},
                ],
            },
            {
                "@type": "WebPage",
                "@id": f"{site_url}family-dining.html",
                "name": f"미금역 가족 외식·한돈인증점 고기집 — {store_name}",
                "description": f"공식 한돈인증점 {store_name}의 아기의자, 성남사랑상품권(chak) 및 성남시 아동수당 카드 결제, 주말 점심 영업시간 및 가족 추천 메뉴 안내 페이지입니다.",
                "isPartOf": {"@id": f"{site_url}#restaurant"},
            },
            {
                "@type": "FAQPage",
                "mainEntity": [
                    {
                        "@type": "Question",
                        "name": f"{store_name}에 아기의자가 구비되어 있나요?",
                        "acceptedAnswer": {"@type": "Answer", "text": f"네, 어린 아이와 함께 방문하시는 가족 손님을 위해 아기의자가 구비되어 있습니다. 주말 점심·저녁 피크 시간대에는 네이버 예약 또는 전화({phone})로 미리 알려주시면 편안한 자리를 안내해 드립니다."},
                    },
                    {
                        "@type": "Question",
                        "name": "성남사랑상품권(chak)과 성남시 아동수당 카드 결제가 가능한가요?",
                        "acceptedAnswer": {"@type": "Answer", "text": f"네, {store_name}은 성남사랑상품권(chak) 및 성남시 아동수당 카드 공식 가맹점으로 모두 정상 결제 가능합니다."},
                    },
                    {
                        "@type": "Question",
                        "name": "주말 점심에도 영업하나요?",
                        "acceptedAnswer": {"@type": "Answer", "text": f"네, 주말(토·일)에는 {weekend_hours} 운영합니다. {break_time}은 브레이크타임이며 라스트오더는 21:30입니다."},
                    },
                    {
                        "@type": "Question",
                        "name": "아이와 함께 먹기 좋은 추천 메뉴가 있나요?",
                        "acceptedAnswer": {"@type": "Answer", "text": f"100% 국내산 한돈 특숙성 삼겹살·목살 외에 테이블당 계란찜·된장국이 각 1개씩 기본 무료 제공되며, 달콤하고 부드러운 {galbi_txt}, 추가 {egg_txt}, {dongchimi_txt}가 가족 외식 손님께 인기가 높습니다."},
                    },
                ],
            },
        ],
    }, ensure_ascii=False, indent=2)

    family_html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>미금역 가족 외식·한돈인증점 고기집 — {esc_name} (아기의자·성남사랑상품권)</title>
  <meta name="description" content="분당 미금역 가족 외식 고기집 {esc_name}. 한돈자조금관리위원회 공식 한돈인증점, 아기의자 구비, 성남사랑상품권(chak)·성남시 아동수당 카드 가맹점, 주말 낮 12시 오픈({esc_phone})." />
  <meta name="keywords" content="미금역 가족외식, 미금역 아기의자 고기집, 미금역 한돈인증점, 성남사랑상품권 고기집, 성남시 아동수당 카드 맛집, 분당 가족외식 삼겹살, 구미동 고기집, {esc_name}" />
  <meta name="robots" content="index, follow, max-snippet:-1, max-image-preview:large" />
  <link rel="canonical" href="{site_url}family-dining.html" />
  <link rel="icon" type="image/png" href="./img/favicon.png" />
  <link rel="apple-touch-icon" href="./img/favicon.png" />

  <meta property="og:type" content="website" />
  <meta property="og:locale" content="ko_KR" />
  <meta property="og:site_name" content="{esc_name}" />
  <meta property="og:title" content="미금역 가족 외식·한돈인증점 고기집 — {esc_name}" />
  <meta property="og:description" content="공식 한돈인증점 · 아기의자 구비 · 성남사랑상품권(chak)·성남시 아동수당 카드 가맹점 · 주말 12시 오픈" />
  <meta property="og:url" content="{site_url}family-dining.html" />
  <meta property="og:image" content="{site_url}img/family-dining.jpg" />

  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@400;500;600;700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css" />

  <script type="application/ld+json">
{family_jsonld}
  </script>

  <style>
    :root {{ --bg:#FAF8F4; --bg-warm:#F2EEE6; --surface:#FFFFFF; --ink:#1C1A17; --ink-soft:#4A453E; --muted:#7A7369; --line:#E4DDD2; --seal:#A32920; --serif:'Noto Serif KR',Georgia,serif; --sans:'Pretendard Variable','Pretendard',-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font-family:var(--sans); line-height:1.72; word-break:keep-all; -webkit-font-smoothing:antialiased; }}
    img {{ display:block; max-width:100%; height:auto; }}
    a {{ color:inherit; text-decoration:none; }}
    .container {{ max-width:1020px; margin:0 auto; padding:0 24px; }}
    .topbar {{ position:sticky; top:0; z-index:40; background:rgba(250,248,244,0.94); backdrop-filter:blur(10px); border-bottom:1px solid var(--line); }}
    .topbar-inner {{ display:flex; align-items:center; justify-content:space-between; height:66px; gap:16px; }}
    .brand {{ display:flex; align-items:center; gap:10px; }}
    .brand-seal-img {{ width:34px; height:34px; object-fit:contain; }}
    .brand-name {{ font-family:var(--serif); font-size:1.15rem; font-weight:700; letter-spacing:0.04em; }}
    .nav-links {{ display:flex; align-items:center; gap:22px; font-size:0.9rem; color:var(--ink-soft); font-weight:500; }}
    .nav-links a.active {{ color:var(--seal); font-weight:700; }}
    .nav-tel {{ font-size:0.86rem; font-weight:600; color:var(--ink); padding:7px 14px; border:1px solid var(--ink); }}
    .nav-tel:hover {{ background:var(--ink); color:var(--bg); }}
    .hero {{ padding:48px 0 54px; border-bottom:1px solid var(--line); }}
    .breadcrumb {{ font-size:0.8rem; color:var(--muted); margin-bottom:14px; }}
    .eyebrow {{ font-size:0.78rem; letter-spacing:0.14em; text-transform:uppercase; color:var(--seal); font-weight:700; margin-bottom:10px; }}
    h1 {{ font-family:var(--serif); font-size:clamp(1.85rem,3.8vw,2.7rem); font-weight:600; line-height:1.3; margin:0 0 16px; letter-spacing:-0.02em; }}
    .lead {{ font-size:1rem; color:var(--ink-soft); max-width:720px; margin:0 0 24px; }}
    .actions {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:28px; }}
    .btn-brand {{ display:inline-flex; align-items:center; justify-content:center; padding:11px 19px; font-size:0.9rem; font-weight:700; border-radius:4px; border:1px solid transparent; transition:transform 0.12s ease,filter 0.12s ease; }}
    .btn-brand:hover {{ transform:translateY(-1px); filter:brightness(0.95); }}
    .btn-naver {{ background:#03C75A; color:#FFFFFF; border-color:#03C75A; }}
    .btn-phone {{ background:#1C1A17; color:#FAF8F4; border-color:#1C1A17; }}
    .btn-kakao {{ background:#FEE500; color:#191919; border-color:#EED600; }}
    .btn-back {{ background:#FFFFFF; color:var(--ink); border-color:#CFC5B6; }}
    .handon-banner {{ display:flex; align-items:center; gap:18px; padding:18px 22px; background:var(--bg-warm); border:1px solid var(--line); margin-bottom:24px; }}
    .handon-banner img {{ width:58px; height:58px; object-fit:contain; flex-shrink:0; }}
    .handon-banner-title {{ font-family:var(--serif); font-size:1.02rem; font-weight:700; color:var(--ink); }}
    .handon-banner-sub {{ font-size:0.86rem; color:var(--ink-soft); margin-top:2px; }}
    .hero-photo {{ overflow:hidden; background:var(--bg-warm); aspect-ratio:16/10; margin-bottom:18px; }}
    .hero-photo img {{ width:100%; height:100%; object-fit:cover; object-position:center 45%; }}
    .photo-row {{ display:grid; grid-template-columns:repeat(3,1fr); gap:16px; }}
    .photo-box {{ overflow:hidden; background:var(--bg-warm); aspect-ratio:4/3; }}
    .photo-box img {{ width:100%; height:100%; object-fit:cover; }}
    section.block {{ padding:56px 0; border-bottom:1px solid var(--line); }}
    h2 {{ font-family:var(--serif); font-size:1.55rem; font-weight:600; margin:0 0 20px; letter-spacing:-0.02em; }}
    .grid-3 {{ display:grid; grid-template-columns:repeat(3,1fr); gap:20px; }}
    .card {{ background:var(--surface); border:1px solid var(--line); padding:22px; }}
    .card-k {{ font-family:var(--serif); font-size:0.82rem; color:var(--seal); font-weight:700; margin-bottom:6px; }}
    .card h3 {{ font-family:var(--serif); font-size:1.08rem; margin:0 0 8px; }}
    .card p {{ margin:0; font-size:0.9rem; color:var(--ink-soft); }}
    .faq-wrap {{ border-top:1.5px solid var(--ink); }}
    details.faq {{ border-bottom:1px solid var(--line); padding:16px 0; }}
    details.faq summary {{ cursor:pointer; list-style:none; font-weight:600; font-size:0.96rem; display:flex; justify-content:space-between; align-items:center; }}
    details.faq summary::-webkit-details-marker {{ display:none; }}
    details.faq summary::after {{ content:"+"; font-family:var(--serif); font-size:1.2rem; color:var(--muted); }}
    details.faq[open] summary::after {{ content:"−"; color:var(--seal); }}
    .faq-body {{ margin:10px 0 0; font-size:0.9rem; color:var(--ink-soft); }}
    footer {{ padding:34px 0 48px; background:var(--bg-warm); color:var(--muted); font-size:0.84rem; }}
    .foot-inner {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; }}
    @media (max-width:820px) {{ .nav-links {{ display:none; }} .grid-3,.photo-row {{ grid-template-columns:1fr; }} }}
  </style>
</head>
<body>
  <nav class="topbar" aria-label="주요 메뉴">
    <div class="container topbar-inner">
      <a class="brand" href="./">
        <img class="brand-seal-img" src="./img/logo-seal.png" alt="{esc_name} 공식 로고" width="34" height="34" />
        <span class="brand-name">{esc_name}</span>
      </a>
      <div class="nav-links">
        <a href="./">홈·차림표</a>
        <a href="./group-dining.html">단체 회식</a>
        <a href="./family-dining.html" class="active">가족 외식</a>
        <a href="./#visit">오시는 길</a>
      </div>
      <a class="nav-tel" href="tel:{esc_phone}">{esc_phone}</a>
    </div>
  </nav>

  <header class="hero">
    <div class="container">
      <div class="breadcrumb"><a href="./">{esc_name} 홈</a> &rsaquo; 미금역 가족 외식·한돈 안내</div>
      <div class="eyebrow">FAMILY DINING · CERTIFIED HANDON</div>
      <h1>믿고 먹는 공식 한돈인증점,<br />미금역 가족 외식 {esc_name}</h1>
      <p class="lead">
        100% 국내산 한돈만 취급하는 <strong>공식 한돈인증점 {esc_name}</strong>은
        아기의자 구비, 성남사랑상품권(chak) 및 성남시 아동수당 카드 결제 지원, 주말 낮 12시 오픈으로
        아이와 부모님까지 온 가족이 안심하고 즐기기 좋은 미금역 고깃집입니다.
      </p>
      <div class="actions">
        <a class="btn-brand btn-naver" href="https://m.place.naver.com/restaurant/1699124309/booking?entry=pll&bk_query=%EB%B6%84%EB%8B%B9%EA%B7%B8%EB%A6%B4" target="_blank" rel="noopener">네이버 예약하기</a>
        <a class="btn-brand btn-phone" href="tel:{esc_phone}">전화 문의 ({esc_phone})</a>
        <a class="btn-brand btn-kakao" href="https://place.map.kakao.com/865459727" target="_blank" rel="noopener">카카오맵 길찾기</a>
        <a class="btn-brand btn-back" href="./">전체 차림표 보기</a>
      </div>

      <div class="handon-banner">
        <img src="./img/handon.png" alt="한돈자조금관리위원회 공식 한돈인증점 마크" width="58" height="58" />
        <div>
          <div class="handon-banner-title">한돈자조금관리위원회 공식 한돈인증점 (ESTD 2018)</div>
          <div class="handon-banner-sub">엄격한 심사를 통과한 100% 국내산 한돈만을 특숙성하여 연기 적은 고급 참숯 백탄 화로로 제공합니다.</div>
        </div>
      </div>

      <figure class="hero-photo" style="margin:0 0 18px 0;">
        <img src="./img/family-dining.jpg" alt="{esc_name} 미금역 매장에서 3대 가족이 한돈과 계란찜·된장국을 즐기는 가족 외식 분위기" width="1400" height="1050" />
      </figure>

      <div class="photo-row">
        <div class="photo-box"><img src="./img/signboard.jpg" alt="{esc_name} 미금역 매장 낮 외관 간판" width="800" height="600" /></div>
        <div class="photo-box"><img src="./img/meat-cuts.jpg" alt="{esc_name} 특숙성 한돈 삼겹살과 목살 원육" width="1400" height="1866" /></div>
        <div class="photo-box"><img src="./img/fried-rice.jpg" alt="{esc_name} 인기 식사 메뉴 제주젓갈볶음밥" width="800" height="600" /></div>
      </div>
    </div>
  </header>

  <main>
    <section class="block">
      <div class="container">
        <h2>가족 외식에 꼭 맞는 편의 안내</h2>
        <div class="grid-3">
          <div class="card">
            <div class="card-k">01 · 아기의자 &amp; 주말 점심</div>
            <h3>주말 낮 12시부터 여유로운 식사</h3>
            <p>어린 아이를 위한 아기의자가 구비되어 있으며, 토·일요일은 {esc_wknd}(브레이크타임 {esc_bt}) 운영해 주말 가족 점심 외식으로도 많이 찾으십니다.</p>
          </div>
          <div class="card">
            <div class="card-k">02 · 지역화폐 &amp; 아동수당</div>
            <h3>성남사랑상품권·아동수당 카드 가맹점</h3>
            <p>일반 카드·현금 외에도 <strong>성남사랑상품권(chak)</strong>과 <strong>성남시 아동수당 카드</strong> 결제가 모두 가능해 분당 지역 가족 외식 부담을 덜어드립니다.</p>
          </div>
          <div class="card">
            <div class="card-k">03 · 아이·어른 모두 좋아하는 메뉴</div>
            <h3>특숙성 한돈부터 양념갈비·계란찜까지</h3>
            <p>테이블당 계란찜과 된장국이 각 1개씩 기본 무료 제공되며, 두툼한 특숙성 한돈부터 {html.escape(galbi_txt)}, 추가 {html.escape(egg_txt)}, {html.escape(dongchimi_txt)}까지 고루 갖추었습니다.</p>
          </div>
        </div>
      </div>
    </section>

    <section class="block" style="border-bottom:none;">
      <div class="container">
        <h2>가족 외식 자주 묻는 질문</h2>
        <div class="faq-wrap">
          <details class="faq" open>
            <summary>아기의자와 주차 공간이 있나요?</summary>
            <p class="faq-body">아기의자가 구비되어 있습니다. 주차는 매장 앞 3대 가능하며, 피크 시간대 만석 시 매장 인근 주변 도로 주차 공간을 이용해 주셔야 합니다.</p>
          </details>
          <details class="faq">
            <summary>성남사랑상품권(chak)과 성남시 아동수당 카드가 되나요?</summary>
            <p class="faq-body">네, 두 결제 수단 모두 공식 가맹점으로 정상 결제 가능합니다.</p>
          </details>
          <details class="faq">
            <summary>주말 영업시간과 라스트오더는 몇 시인가요?</summary>
            <p class="faq-body">주말(토·일)은 {esc_wknd}(브레이크타임 {esc_bt}), 평일은 {esc_wk} 운영하며 라스트오더는 21:30입니다.</p>
          </details>
        </div>
      </div>
    </section>
  </main>

  <footer>
    <div class="container foot-inner">
      <div><strong>{esc_name}</strong> · {esc_addr} · Tel. {esc_phone}</div>
      <div>
        <a href="./" style="text-decoration:underline;">공식 홈</a> ·
        <a href="./group-dining.html" style="text-decoration:underline;">미금역 단체 회식 안내</a>
      </div>
    </div>
  </footer>
</body>
</html>
"""

    return {
        "index.html": index_html,
        "group-dining.html": group_html,
        "family-dining.html": family_html,
        "llms.txt": llms_txt,
        "sitemap.xml": sitemap_xml,
    }


def _load_kr_font(size: int, bold: bool = False, serif: bool = False) -> ImageFont.FreeTypeFont:
    """Windows / Linux(Streamlit Cloud) 공용 한글 폰트 로더."""
    if serif:
        candidates = [
            "/usr/share/fonts/truetype/nanum/NanumMyeongjoBold.ttf" if bold else "/usr/share/fonts/truetype/nanum/NanumMyeongjo.ttf",
            r"C:\Windows\Fonts\batang.ttc",
            r"C:\Windows\Fonts\malgunbd.ttf" if bold else r"C:\Windows\Fonts\malgun.ttf",
        ]
    else:
        candidates = [
            "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf" if bold else "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
            r"C:\Windows\Fonts\malgunbd.ttf" if bold else r"C:\Windows\Fonts\malgun.ttf",
            "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf" if bold else "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
        ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def build_menu_board_jpg(
    df_menu: pd.DataFrame,
    info: dict,
    show_photos: bool = True,
    photo_bytes_map: dict[str, bytes] | None = None,
) -> bytes:
    """현재 차림표 DataFrame으로 네이버·당근·티맵·식신 업로드용 1080×1920 최신 메뉴판 JPG 생성."""
    W, H = 1080, 1920
    BG = (250, 248, 244)
    BG_WARM = (242, 238, 230)
    INK = (28, 26, 23)
    INK_SOFT = (74, 69, 62)
    MUTED = (122, 115, 105)
    LINE = (220, 212, 198)
    SEAL = (163, 41, 32)

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # 외곽 한지 이중 프레임
    draw.rectangle([32, 32, W - 32, H - 32], outline=INK, width=3)
    draw.rectangle([44, 44, W - 44, H - 44], outline=LINE, width=2)

    store_name = str(info.get("store_name", "분당그릴")).strip()
    phone = str(info.get("phone", "031-713-0342")).strip()
    wk = str(info.get("weekday_hours", "16:00 – 22:00")).strip()
    wknd = str(info.get("weekend_hours", "12:00 – 22:00")).strip()
    bt = str(info.get("break_time", "15:00 – 17:00")).strip()

    # 로고 & 한돈 인증 마크 합성 (파일 존재 시)
    base_dir = os.path.dirname(os.path.abspath(__file__))
    logo_path = os.path.join(base_dir, "docs", "img", "logo-seal.png")
    handon_path = os.path.join(base_dir, "docs", "img", "handon.png")
    if os.path.exists(logo_path):
        try:
            lg = Image.open(logo_path).convert("RGBA")
            lg.thumbnail((92, 92), Image.Resampling.LANCZOS)
            img.paste(lg, (84, 86), lg)
        except Exception:
            pass
    if os.path.exists(handon_path):
        try:
            hd = Image.open(handon_path).convert("RGBA")
            hd.thumbnail((96, 96), Image.Resampling.LANCZOS)
            img.paste(hd, (W - 84 - hd.width, 84), hd)
        except Exception:
            pass

    f_eyebrow = _load_kr_font(22, bold=True)
    f_title = _load_kr_font(62, bold=True, serif=True)
    f_sub = _load_kr_font(24, bold=False)
    f_sec = _load_kr_font(34, bold=True, serif=True)
    f_sec_sub = _load_kr_font(21, bold=False)

    # 헤더 중앙 타이틀
    eyebrow = "ESTD 2018 · 공식 한돈인증점"
    ew = draw.textlength(eyebrow, font=f_eyebrow)
    draw.text(((W - ew) / 2, 76), eyebrow, fill=SEAL, font=f_eyebrow)

    title_txt = f"{store_name}  차림표"
    tw = draw.textlength(title_txt, font=f_title)
    draw.text(((W - tw) / 2, 112), title_txt, fill=INK, font=f_title)

    sub_txt = "100% 국내산 특숙성 한돈 · 깊은 화력의 참숯 백탄 구이"
    sw = draw.textlength(sub_txt, font=f_sub)
    draw.text(((W - sw) / 2, 192), sub_txt, fill=INK_SOFT, font=f_sub)

    draw.line([(84, 244), (W - 84, 244)], fill=INK, width=3)

    visible_df = df_menu[
        (df_menu["표시"] == True) & (df_menu["메뉴명"].astype(str).str.strip() != "")
    ].sort_values(["정렬순서", "메뉴명"]).copy()
    grill_df = visible_df[visible_df["분류"] == "구이"]
    side_df = visible_df[visible_df["분류"] != "구이"]

    # 메뉴 개수에 따라 행 간격 자동 조절 (안정적으로 1920px 안에 수용)
    total_items = max(1, len(grill_df) + len(side_df))
    avail_h = 1360  # y=270 ~ y=1630
    row_h = min(92, max(62, int((avail_h - 150) / total_items)))
    name_sz = 30 if row_h >= 78 else 26
    desc_sz = 19 if row_h >= 78 else 17

    f_name = _load_kr_font(name_sz, bold=True)
    f_wt = _load_kr_font(20, bold=False)
    f_price = _load_kr_font(name_sz, bold=True, serif=True)
    f_desc = _load_kr_font(desc_sz, bold=False)
    f_badge = _load_kr_font(17, bold=True)

    y = 274

    def _draw_section(sec_title: str, sec_note: str, sub_df: pd.DataFrame):
        nonlocal y
        draw.text((88, y), sec_title, fill=INK, font=f_sec)
        nw = draw.textlength(sec_note, font=f_sec_sub)
        draw.text((W - 88 - nw, y + 12), sec_note, fill=MUTED, font=f_sec_sub)
        y += 48
        draw.line([(88, y), (W - 88, y)], fill=INK, width=2)
        y += 18

        for _, r in sub_df.iterrows():
            nm = str(r["메뉴명"]).strip()
            wt = str(r.get("중량", "")).strip()
            desc = str(r.get("설명", "")).strip()
            price_str = f"{_clean_int(r.get('가격', 0)):,}원"
            rec = bool(r.get("추천", False))

            x_start = 88
            if show_photos:
                slug = menu_photo_slug(nm)
                raw_p = (photo_bytes_map or {}).get(slug)
                if raw_p is None:
                    local_p = os.path.join(base_dir, "docs", "img", "menu", f"{slug}.jpg")
                    if os.path.exists(local_p):
                        try:
                            with open(local_p, "rb") as pf:
                                raw_p = pf.read()
                        except Exception:
                            raw_p = None
                if raw_p:
                    try:
                        ts = max(50, min(68, row_h - 18))
                        pim = ImageOps.fit(
                            ImageOps.exif_transpose(Image.open(io.BytesIO(raw_p))).convert("RGB"),
                            (ts, ts),
                            Image.Resampling.LANCZOS,
                        )
                        rmask = Image.new("L", (ts, ts), 0)
                        ImageDraw.Draw(rmask).rounded_rectangle([0, 0, ts - 1, ts - 1], radius=8, fill=255)
                        ty = y + max(0, (row_h - 12 - ts) // 2)
                        img.paste(pim, (88, ty), rmask)
                        draw.rounded_rectangle([88, ty, 88 + ts, ty + ts], radius=8, outline=LINE, width=1)
                        x_start = 88 + ts + 16
                    except Exception:
                        pass

            pw = draw.textlength(price_str, font=f_price)
            price_x = W - 88 - pw
            draw.text((price_x, y), price_str, fill=INK, font=f_price)

            x = x_start
            draw.text((x, y), nm, fill=INK, font=f_name)
            x += draw.textlength(nm, font=f_name) + 10
            if wt and (x + draw.textlength(wt, font=f_wt) + 14 < price_x):
                draw.text((x, y + 7), wt, fill=MUTED, font=f_wt)
                x += draw.textlength(wt, font=f_wt) + 10
            if rec:
                btxt = "사장님 추천"
                bw = draw.textlength(btxt, font=f_badge) + 14
                if x + bw + 12 < price_x:
                    draw.rectangle([x, y + 4, x + bw, y + 30], outline=SEAL, width=2)
                    draw.text((x + 7, y + 7), btxt, fill=SEAL, font=f_badge)

            if desc and row_h >= 70:
                max_chars = 46 if x_start > 100 else 54
                short_desc = desc if len(desc) <= max_chars else desc[:max_chars - 1] + "…"
                draw.text((x_start, y + name_sz + 8), short_desc, fill=MUTED, font=f_desc)

            y += row_h
            draw.line([(88, y - 10), (W - 88, y - 10)], fill=LINE, width=1)
        y += 22

    _draw_section("구이", "국내산 한돈 특숙성", grill_df)
    _draw_section("더하기", "식사 · 사이드", side_df)

    # 하단 고정 안내 박스
    box_top = max(y + 4, H - 252)
    draw.rectangle([76, box_top, W - 76, H - 68], fill=BG_WARM, outline=LINE, width=2)
    f_foot_b = _load_kr_font(23, bold=True)
    f_foot = _load_kr_font(21, bold=False)

    lines = [
        ("테이블당 계란찜 · 된장국 각 1개 기본 무료 제공", SEAL, f_foot_b),
        (f"평일 {wk}  ·  주말 {wknd} (B.T {bt})  ·  라스트오더 21:30", INK, f_foot),
        ("최대 50명 단체 회식  ·  아기의자 구비  ·  성남사랑상품권(chak) · 아동수당 카드", INK_SOFT, f_foot),
        (f"경기도 성남시 분당구 미금일로 74번길 13-3 1층  ·  Tel. {phone}  ·  bdgrill.kr", MUTED, f_foot),
    ]
    fy = box_top + 22
    for txt, col, fn in lines:
        lw = draw.textlength(txt, font=fn)
        draw.text(((W - lw) / 2, fy), txt, fill=col, font=fn)
        fy += 38

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92, optimize=True)
    return buf.getvalue()


def build_platform_sync_texts(df_menu: pd.DataFrame, info: dict) -> dict:
    """네이버·구글·카카오·당근·식신·Bing·티맵·ChatGPT 복붙용 최신 텍스트 자동 생성."""
    store_name = str(info.get("store_name", "분당그릴")).strip()
    phone = str(info.get("phone", "031-713-0342")).strip()
    wk = str(info.get("weekday_hours", "16:00 – 22:00")).strip()
    wknd = str(info.get("weekend_hours", "12:00 – 22:00")).strip()
    bt = str(info.get("break_time", "15:00 – 17:00")).strip()
    site_url = str(info.get("site_url", "https://bdgrill.kr/")).strip()

    visible_df = df_menu[
        (df_menu["표시"] == True) & (df_menu["메뉴명"].astype(str).str.strip() != "")
    ].sort_values(["정렬순서", "메뉴명"]).copy()
    grill_df = visible_df[visible_df["분류"] == "구이"]
    side_df = visible_df[visible_df["분류"] != "구이"]

    menu_lines = ["[구이 — 국내산 한돈 특숙성]"]
    for _, r in grill_df.iterrows():
        wt = f" ({r['중량']})" if str(r.get("중량", "")).strip() else ""
        rec = " [대표]" if bool(r.get("추천", False)) else ""
        menu_lines.append(f"- {r['메뉴명']}{wt}: {_clean_int(r['가격']):,}원{rec}")
    menu_lines.append("")
    menu_lines.append("[더하기 — 식사 · 사이드]")
    for _, r in side_df.iterrows():
        rec = " [대표]" if bool(r.get("추천", False)) else ""
        menu_lines.append(f"- {r['메뉴명']}: {_clean_int(r['가격']):,}원{rec}")
    menu_lines.append("※ 테이블당 계란찜·된장국 각 1개 기본 무료 제공")

    short_20 = "미금역 한돈인증점 백탄참숯 숙성돼지"
    desc_240 = (
        f"2018년부터 미금역 인근에서 영업 중인 공식 한돈인증점입니다. "
        f"특숙성 한돈 삼겹살·목살·특수부위를 참숯 백탄 화로에서 직원이 앞뒤로 구워 잘라드린 뒤 기호에 맞게 즐기는 고깃집입니다. "
        f"테이블당 계란찜·된장국 각 1개 무료 제공, 제주젓갈볶음밥·등뼈김치찌개가 인기입니다. "
        f"최대 50명 단체 회식, 아기의자, 매장 앞 주차 3대(주변 도로 주차), 성남사랑상품권(chak)·아동수당 카드 가능."
    )
    desc_400 = (
        f"2018년부터 미금역 먹자골목을 지켜온 공식 한돈인증점 '{store_name}'입니다.\n\n"
        f"엄선한 100% 국내산 한돈을 특숙성해 고급 참숯 백탄 화로로 선보입니다. 두툼한 고기는 직원이 앞뒤로 구워 잘라드린 뒤 기호에 맞게 즐기실 수 있습니다.\n\n"
        f"직접 볶은 새우소금·씨앗젓갈·멜젓·수제 무생채·씻은 묵은지·명이나물 등 14종 기본 상차림과 테이블당 계란찜·된장국(각 1개)을 무료 제공하며, 특숙성삼겹세트·특수모듬세트·제주젓갈볶음밥·등뼈김치찌개가 인기입니다.\n\n"
        f"최대 50명 단체 회식, 아기의자, 매장 앞 주차 3대(만석 시 주변 도로), 성남사랑상품권(chak)·아동수당 카드 가맹점입니다. ({phone} / bdgrill.kr)"
    )
    ai_sync_prompt = (
        f"방금 통합관리시스템에서 {store_name} 최신 메뉴·영업시간을 {site_url}에 배포했어. "
        f"최신 {site_url} 기준으로 네이버 스마트플레이스, 카카오맵, 식신, 당근 비즈프로필 메뉴도 똑같이 일괄 동기화해줘. "
        f"(평일 {wk} / 주말 {wknd}, B.T {bt})"
    )

    return {
        "menu_text": "\n".join(menu_lines),
        "short_20": short_20,
        "desc_240": desc_240,
        "desc_400": desc_400,
        "ai_sync_prompt": ai_sync_prompt,
    }


def push_files_to_github(
    token: str,
    repo: str,
    branch: str,
    files_map: dict[str, str | bytes],
    commit_message: str = "chore: 통합관리시스템에서 홈페이지 차림표·정보 업데이트",
) -> tuple[bool, str]:
    """GitHub Contents API로 텍스트(str) 및 이미지(bytes) 파일을 순차 커밋."""
    token = str(token or "").strip() or get_secret("GITHUB_TOKEN", "")
    if not token:
        return False, "GitHub 토큰(PAT)이 설정되어 있지 않습니다."

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    updated = []
    for rel_path, content_val in files_map.items():
        api_url = f"https://api.github.com/repos/{repo}/contents/{rel_path}"
        # 기존 파일 sha 조회
        sha = None
        r_get = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=12)
        if r_get.status_code == 200:
            sha = r_get.json().get("sha")
        elif r_get.status_code not in (404,):
            return False, f"{rel_path} 조회 실패 (HTTP {r_get.status_code}): {r_get.text[:200]}"

        raw_bytes = content_val if isinstance(content_val, (bytes, bytearray)) else str(content_val).encode("utf-8")
        payload = {
            "message": commit_message,
            "content": base64.b64encode(raw_bytes).decode("ascii"),
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha

        r_put = requests.put(api_url, headers=headers, json=payload, timeout=20)
        if r_put.status_code not in (200, 201):
            return False, f"{rel_path} 반영 실패 (HTTP {r_put.status_code}): {r_put.text[:200]}"
        updated.append(rel_path)

    return True, f"GitHub 반영 완료 ({len(updated)}개 파일) — 1~2분 후 홈페이지에 자동 적용됩니다."


def delete_file_from_github(
    token: str,
    repo: str,
    branch: str,
    rel_path: str,
    commit_message: str = "chore: 메뉴 사진 삭제",
) -> tuple[bool, str]:
    """GitHub Contents API로 단일 파일 삭제."""
    token = str(token or "").strip() or get_secret("GITHUB_TOKEN", "")
    if not token:
        return False, "GitHub 토큰(PAT)이 설정되어 있지 않습니다."
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    api_url = f"https://api.github.com/repos/{repo}/contents/{rel_path}"
    r_get = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=12)
    if r_get.status_code == 404:
        return True, "이미 삭제된 파일입니다."
    if r_get.status_code != 200:
        return False, f"조회 실패 (HTTP {r_get.status_code})"
    sha = r_get.json().get("sha")
    r_del = requests.delete(
        api_url,
        headers=headers,
        json={"message": commit_message, "sha": sha, "branch": branch},
        timeout=15,
    )
    if r_del.status_code not in (200, 204):
        return False, f"삭제 실패 (HTTP {r_del.status_code}): {r_del.text[:200]}"
    return True, f"{rel_path} 삭제 완료"
