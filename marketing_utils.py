"""
================================================================================
[파일명] marketing_utils.py
[역할] 분당그릴 6인 AI 마케팅 에이전트팀 백엔드 엔진 및 구글 시트('마케팅_캠페인') 연동 모듈
[주요 기능]
  1. 실시간 경영 데이터 연동: 매출관리(월별매출) · 고기원가 · 메뉴판매가 · 입금확인로그 교차 분석
  2. CMO 전략 에이전트: 고마진 부위 자동 추천 및 증정 혜택 손익분기(BEP) 시뮬레이션
  3. 플레이스·당근·릴스/클립·체험단 4종 채널 원고 및 텔레그램 '3분 복붙 실행팩' 생성
  4. 고객 리뷰 키워드 감지형 맞춤 답글 생성기 & 50인 단체회식 맞춤 견적 제안서 생성기
  5. 구글 시트 '마케팅_캠페인' 탭 자동 생성 · 등록 · 상태 변경 · 성과 메모 관리
================================================================================
"""

import re
import datetime
import pandas as pd
import streamlit as st

from store_registry import get_gspread_client
from settlement_utils import clean_int, normalize_ym

KST = datetime.timezone(datetime.timedelta(hours=9))

CAMPAIGN_SHEET_NAME = "마케팅_캠페인"
CAMPAIGN_HEADERS = [
    "캠페인ID",
    "등록일자",
    "목표월",
    "캠페인명",
    "타겟구분",
    "주력메뉴",
    "증정혜택",
    "증정원가",
    "상태",
    "플레이스원고",
    "당근원고",
    "숏폼대본",
    "성과메모",
]

SIDE_HOOK_OPTIONS = {
    "제주젓갈볶음밥 (판매가 9,000원)": {"name": "제주젓갈볶음밥", "price": 9000, "est_cost": 2500},
    "등뼈김치찌개 (판매가 9,000원)": {"name": "등뼈김치찌개", "price": 9000, "est_cost": 2800},
    "명태회비빔막국수 (판매가 6,000원)": {"name": "명태회비빔막국수", "price": 6000, "est_cost": 1800},
    "시골동치미막국수 (판매가 6,000원)": {"name": "시골동치미막국수", "price": 6000, "est_cost": 1600},
    "폭신 뚝배기 계란찜 (판매가 4,000원)": {"name": "계란찜", "price": 4000, "est_cost": 1100},
    "등뼈김치찌개 + 계란찜 세트 (판매가 13,000원)": {"name": "등뼈김치찌개 + 계란찜", "price": 13000, "est_cost": 3900},
    "음료/주류 1병 증정 (판매가 2,000~5,000원)": {"name": "탄산음료 또는 주류 1병", "price": 5000, "est_cost": 1500},
}

CAMPAIGN_PRESETS = {
    "🍻 [회식 선점] 최대 50인 직장인 단체회식 · 풀그릴링 패키지": {
        "target": "판교·정자·미금·오리역 직장인 회식 총무 및 모임 간사 (6~50인)",
        "time_slot": "평일 18:00 ~ 21:30",
        "condition": "네이버 6인 이상 사전 예약 시",
        "default_hook": "등뼈김치찌개 + 계란찜 세트 (판매가 13,000원)",
        "avg_table_sales": 165000,
        "keywords": ["미금역 회식", "미금역 단체회식", "미금역 구워주는 고기집", "분당 한돈인증점"],
        "headline": "막내도 고기 안 굽고 대화에만 집중하는 미금역 50석 참숯 한돈 회식",
    },
    "🥩 [시그니처] 한돈인증 특숙성목살 × 제주젓갈볶음밥 미식 공식": {
        "target": "미금·분당 미식 커플 및 3~4인 모임 고객",
        "time_slot": "평일 저녁 & 주말 전 시간대",
        "condition": "네이버 사전 예약 후 구이 세트 주문 시",
        "default_hook": "제주젓갈볶음밥 (판매가 9,000원)",
        "avg_table_sales": 92000,
        "keywords": ["미금역 삼겹살", "미금역 목살", "미금역 맛집", "제주젓갈볶음밥"],
        "headline": "육즙 터지는 백탄 참숯 특숙성목살에 파김치 한 점, 마무리는 제주젓갈볶음밥",
    },
    "⏰ [얼리버드] 평일 16~18시 이른 저녁 입장 스페셜 혜택": {
        "target": "구미·금곡동 이른 저녁 식사 고객 및 퇴근 빠른 소규모 모임",
        "time_slot": "평일(월~금) 16:00 ~ 18:00 입장 테이블",
        "condition": "평일 오후 6시 이전 입장(또는 예약) 시",
        "default_hook": "등뼈김치찌개 (판매가 9,000원)",
        "avg_table_sales": 78000,
        "keywords": ["미금역 고기집", "구미동 삼겹살", "미금역 저녁맛집", "성남사랑상품권 맛집"],
        "headline": "평일 6시 전 여유롭게 오시면 묵은지 푹 끓인 등뼈김치찌개를 대접합니다",
    },
    "👨‍👩‍👧 [로컬 가족외식] 주말 점심 · 성남사랑상품권 & 아동수당카드 환영": {
        "target": "구미동·금곡동·정자동 아이 동반 가족 외식 고객",
        "time_slot": "주말(토·일) 점심 12:00 ~ 15:00 및 초저녁",
        "condition": "가족 방문 후 플레이스 쿠폰 제시 또는 예약 시",
        "default_hook": "폭신 뚝배기 계란찜 (판매가 4,000원)",
        "avg_table_sales": 88000,
        "keywords": ["분당 가족외식", "구미동 아기랑 식당", "성남사랑상품권 고기집", "성남 아동수당카드 사용처"],
        "headline": "아이 먹을 고기까지 직원이 다 구워주는 한돈인증점 · 지역화폐·아동수당카드 환영",
    },
    "🌧️ [날씨·번개] 비·눈·추운 날 백탄 참숯불 × 등뼈김치찌개 데이": {
        "target": "미금역 인근 퇴근길 직장인 및 동네 단골",
        "time_slot": "당일 저녁 16:00 ~ 21:30",
        "condition": "당근·플레이스 소식 화면 제시 시",
        "default_hook": "등뼈김치찌개 (판매가 9,000원)",
        "avg_table_sales": 82000,
        "keywords": ["미금역 삼겹살", "미금역 김치찌개", "구미동 고기집", "미금역 먹자골목 맛집"],
        "headline": "쌀쌀한 날 따뜻한 백탄 참숯 화로 앞에서 구워주는 한돈과 진한 등뼈김치찌개",
    },
}


def kst_now() -> datetime.datetime:
    return datetime.datetime.now(KST)


@st.cache_data(ttl=120, show_spinner="마케팅 경영 데이터를 분석하는 중...")
def load_marketing_dashboard_data(db_id: str, sales_id: str) -> dict:
    gc = get_gspread_client()
    db_ss = gc.open_by_key(db_id)
    titles = [w.title.strip() for w in db_ss.worksheets()]

    target_tabs = [t for t in ["월말정산_고기원가", "메뉴_판매가이력", "입금확인로그", CAMPAIGN_SHEET_NAME] if t in titles]
    val_map = {}
    if target_tabs:
        res = db_ss.values_batch_get([f"'{t}'!A:Z" for t in target_tabs])
        for t_nm, vr in zip(target_tabs, res.get("valueRanges", [])):
            val_map[t_nm] = vr.get("values", [])

    # 1) 최신 고기 매입단가 & 메뉴별 마진 순위
    meat_cost_map = {}
    latest_meat_ym = ""
    meat_rows = val_map.get("월말정산_고기원가", [])
    if len(meat_rows) >= 2:
        ym_list = sorted({normalize_ym(r[0]) for r in meat_rows[1:] if len(r) >= 3 and clean_int(r[2]) > 0})
        if ym_list:
            latest_meat_ym = ym_list[-1]
            for r in meat_rows[1:]:
                if len(r) >= 3 and normalize_ym(r[0]) == latest_meat_ym and clean_int(r[2]) > 0:
                    meat_cost_map[r[1].strip()] = clean_int(r[2])

    margin_rows = []
    active_menus = []
    menu_rows = val_map.get("메뉴_판매가이력", [])
    if len(menu_rows) >= 2:
        m_hdr = [h.strip() for h in menu_rows[0]]
        for r in menu_rows[1:]:
            d = {m_hdr[i]: (r[i].strip() if i < len(r) else "") for i in range(len(m_hdr)) if m_hdr[i]}
            if d.get("현재적용", "").upper() == "TRUE":
                active_menus.append(d)
                if d.get("카테고리") == "구이":
                    part = d.get("매칭부위", "").strip()
                    wt = clean_int(d.get("제공중량(g)", 180)) or 180
                    price = clean_int(d.get("판매가", 0))
                    kg_cost = meat_cost_map.get(part, 0)
                    unit_cost = int(round(kg_cost * (wt / 1000.0))) if kg_cost > 0 else 0
                    cost_pct = round((unit_cost / price) * 100, 1) if (price > 0 and unit_cost > 0) else 0.0
                    margin_rows.append({
                        "메뉴명": d.get("메뉴명", ""),
                        "부위": part,
                        "중량(g)": wt,
                        "판매가": price,
                        "1인분원가": unit_cost,
                        "원가율(%)": cost_pct,
                        "1인분마진": price - unit_cost if unit_cost > 0 else price,
                    })
    df_margin = pd.DataFrame(margin_rows)
    if not df_margin.empty:
        df_margin = df_margin.sort_values(["원가율(%)", "1인분마진"], ascending=[True, False]).reset_index(drop=True)

    # 2) 월별 매출 추이 로드
    sales_list = []
    if sales_id:
        try:
            s_ss = gc.open_by_key(sales_id)
            s_rows = s_ss.worksheet("월별매출").get_all_values()
            s_dict = {}
            for r in s_rows[1:]:
                if len(r) >= 2 and r[0].strip():
                    ym = normalize_ym(r[0].strip())
                    amt = clean_int(r[1])
                    if ym and amt > 0:
                        s_dict[ym] = amt
            for ym in sorted(s_dict.keys()):
                sales_list.append({"정산월": ym, "총매출": s_dict[ym]})
        except Exception:
            pass
    df_sales = pd.DataFrame(sales_list)

    # 3) 입금확인로그 내 지역화폐(chak) vs 계좌입금 비중 분석
    pay_rows = val_map.get("입금확인로그", [])
    chak_cnt, chak_amt, bank_cnt, bank_amt = 0, 0, 0, 0
    if len(pay_rows) >= 2:
        p_hdr = [h.strip() for h in pay_rows[0]]
        g_idx = p_hdr.index("구분") if "구분" in p_hdr else 1
        a_idx = p_hdr.index("금액") if "금액" in p_hdr else 3
        for r in pay_rows[1:]:
            g_v = r[g_idx].strip() if len(r) > g_idx else ""
            a_v = clean_int(r[a_idx]) if len(r) > a_idx else 0
            if a_v <= 0 or "취소" in g_v:
                continue
            if "chak" in g_v.lower() or "상품권" in g_v or "지역" in g_v:
                chak_cnt += 1
                chak_amt += a_v
            else:
                bank_cnt += 1
                bank_amt += a_v

    # 4) 등록된 마케팅 캠페인 시트 로드
    camp_rows = val_map.get(CAMPAIGN_SHEET_NAME, [])
    camp_list = []
    if len(camp_rows) >= 2:
        c_hdr = [h.strip() for h in camp_rows[0]]
        for r_idx, r in enumerate(camp_rows[1:], start=2):
            d = {c_hdr[i]: (r[i].strip() if i < len(r) else "") for i in range(len(c_hdr)) if c_hdr[i]}
            if d.get("캠페인명") or d.get("캠페인ID"):
                d["_sheet_row"] = r_idx
                camp_list.append(d)
    df_campaigns = pd.DataFrame(camp_list)

    return {
        "latest_meat_ym": latest_meat_ym,
        "df_margin": df_margin,
        "df_sales": df_sales,
        "df_campaigns": df_campaigns,
        "chak_stats": {
            "chak_cnt": chak_cnt,
            "chak_amt": chak_amt,
            "bank_cnt": bank_cnt,
            "bank_amt": bank_amt,
        },
    }


def _get_or_create_campaign_ws(db_id: str):
    gc = get_gspread_client()
    ss = gc.open_by_key(db_id)
    titles = [w.title.strip() for w in ss.worksheets()]
    if CAMPAIGN_SHEET_NAME in titles:
        ws = ss.worksheet(CAMPAIGN_SHEET_NAME)
        if ws.row_count == 0 or not ws.row_values(1):
            ws.append_row(CAMPAIGN_HEADERS, value_input_option="RAW")
        return ws
    ws = ss.add_worksheet(title=CAMPAIGN_SHEET_NAME, rows=300, cols=len(CAMPAIGN_HEADERS))
    ws.append_row(CAMPAIGN_HEADERS, value_input_option="RAW")
    return ws


def append_marketing_campaign(db_id: str, record: dict) -> str:
    ws = _get_or_create_campaign_ws(db_id)
    now_dt = kst_now()
    camp_id = record.get("캠페인ID") or f"MKT-{now_dt.strftime('%y%m%d-%H%M')}"
    row_vals = [
        camp_id,
        record.get("등록일자") or now_dt.strftime("%Y-%m-%d"),
        record.get("목표월") or now_dt.strftime("%y.%m"),
        str(record.get("캠페인명", "")).strip(),
        str(record.get("타겟구분", "")).strip(),
        str(record.get("주력메뉴", "")).strip(),
        str(record.get("증정혜택", "")).strip(),
        str(clean_int(record.get("증정원가", 0))),
        str(record.get("상태", "진행중")).strip(),
        str(record.get("플레이스원고", "")).strip(),
        str(record.get("당근원고", "")).strip(),
        str(record.get("숏폼대본", "")).strip(),
        str(record.get("성과메모", "")).strip(),
    ]
    ws.append_row(row_vals, value_input_option="RAW")
    return camp_id


def update_campaign_status_and_memo(db_id: str, sheet_row: int, new_status: str, new_memo: str):
    ws = _get_or_create_campaign_ws(db_id)
    headers = [h.strip() for h in ws.row_values(1)]
    st_idx = headers.index("상태") if "상태" in headers else 8
    mm_idx = headers.index("성과메모") if "성과메모" in headers else 12
    st_col = chr(ord("A") + st_idx)
    mm_col = chr(ord("A") + mm_idx)
    ws.batch_update(
        [
            {"range": f"{st_col}{int(sheet_row)}", "values": [[str(new_status).strip()]]},
            {"range": f"{mm_col}{int(sheet_row)}", "values": [[str(new_memo).strip()]]},
        ],
        value_input_option="RAW",
    )


def generate_channel_copy_pack(
    campaign_title: str,
    target_desc: str,
    time_slot: str,
    hero_meat: str,
    hook_item_name: str,
    hook_price: int,
    condition_text: str,
    extra_note: str = "",
) -> dict:
    """선택한 캠페인 기획안을 바탕으로 플레이스·당근·숏폼·체험단·홈페이지 배너·텔레그램 실행팩을 생성합니다."""
    extra_line = f"\n✨ {extra_note.strip()}" if extra_note.strip() else ""

    # 1. 네이버 스마트플레이스 새소식
    naver_title = f"[예약혜택] 미금역 참숯 한돈 분당그릴 · {condition_text} {hook_item_name} 증정!"
    naver_body = (
        f"안녕하세요, 2018년부터 미금역 먹자골목을 지켜온 공식 한돈인증점 '분당그릴'입니다.\n\n"
        f"소중한 모임과 외식 자리에서 고기 굽느라 대화 놓치지 마세요.\n"
        f"분당그릴은 백탄 참숯 화로 위에서 숙련된 직원이 첫 점부터 마지막 한 점까지 가장 맛있는 육즙 상태로 직접 구워드립니다.\n\n"
        f"━━━━━━━━━━━━━━━\n"
        f"🎁 이번 주 특별 혜택 안내\n"
        f"• 대상: {condition_text} 방문 고객님\n"
        f"• 혜택: 시그니처 '{hook_item_name}'(정가 {hook_price:,}원) 테이블당 무료 제공!\n"
        f"• 추천 조합: {hero_meat} + 파김치·젓갈 첫 점 + {hook_item_name}\n"
        f"• 이용 시간대: {time_slot}{extra_line}\n"
        f"━━━━━━━━━━━━━━━\n\n"
        f"✔ 단체 회식 최대 50명 수용 가능 (여유로운 원목 테이블 · 쾌적한 환기)\n"
        f"✔ 성남사랑상품권(chak) · 성남시 아동수당 카드 결제 환영 · 아기의자 완비\n\n"
        f"지금 바로 아래 [예약] 버튼을 눌러 원하시는 날짜와 좌석을 편하게 선점해 보세요!\n"
        f"📞 단체/대관 문의: 031-713-0342 (미금일로 74번길 13-3 1층)"
    )

    # 2. 네이버 예약 쿠폰 세팅 문구
    naver_coupon = (
        f"[쿠폰명] {condition_text} '{hook_item_name}' 무료 증정 ({hook_price:,}원 상당)\n"
        f"[사용조건] {time_slot} 방문 · 구이류 3인분(또는 세트) 이상 주문 시 테이블당 1개 제공 (타 쿠폰 중복 불가)"
    )

    # 3. 당근마켓 동네소식 원고 (구미·금곡·정자동 주민 친화형)
    daangn_post = (
        f"[구미·금곡동 이웃님 전용 혜택🥕] {condition_text} '{hook_item_name}' 서비스 드려요!\n\n"
        f"이웃님들 안녕하세요 :) 미금역 먹자골목에서 8년째 참숯으로 한돈 굽고 있는 '분당그릴'입니다.\n\n"
        f"집에서 고기 구우면 연기도 나고 치우기도 번거로우시죠?\n"
        f"저희 매장에 오시면 백탄 참숯 위에서 직원들이 두툼한 {hero_meat}을 처음부터 끝까지 다 구워드립니다. "
        f"부모님도, 아이 동반 가족분들도 편하게 식사만 하시면 돼요!\n\n"
        f"🧡 당근 이웃님 특별 서비스\n"
        f"• 내용: {condition_text} 주문하실 때 직원에게 '당근 보고 왔어요!' 말씀해 주시면 '{hook_item_name}({hook_price:,}원)'을 바로 내어드립니다.\n"
        f"• 시간: {time_slot}{extra_line}\n\n"
        f"💳 성남사랑상품권(chak), 성남시 아동수당 카드 모두 편하게 결제 가능하며 아기의자도 준비되어 있습니다.\n"
        f"오늘 저녁 편안한 외식하러 들러주세요! 감사합니다 :)\n\n"
        f"📍 분당구 미금일로 74번길 13-3 1층 분당그릴 (031-713-0342)"
    )

    # 4. 인스타 릴스 · 네이버 클립 · 유튜브 쇼츠 15초 콘티 & 캡션
    shortform_script = (
        f"[15초 시즐 영상 촬영·편집 가이드 — 릴스 / 네이버 클립 / 쇼츠 동시 업로드]\n\n"
        f"🎬 0~3초 (후킹 & ASMR): 백탄 참숯 위 두툼한 {hero_meat} 올라가며 '치이익-' 육즙 터지는 초근접 샷\n"
        f"   💬 화면 중앙 자막: \"미금역에서 8년째 고기 안 구워도 되는 집🥩\"\n"
        f"🎬 3~9초 (그릴링 & 페어링): 직원이 가위로 두툼하게 자르는 단면 육즙 → 파김치·젓갈 올려 한 입\n"
        f"   💬 자막: \"공식 한돈인증점 백탄 참숯 풀그릴링 · 최대 50명 회식 가능\"\n"
        f"🎬 9~15초 (마무리 & 혜택 CTA): {hook_item_name} 보글보글/고슬고슬 샷\n"
        f"   💬 자막: \"{condition_text} {hook_item_name} 무료 증정! (네이버 '분당그릴' 검색)\"\n\n"
        f"📝 업로드 캡션 (인스타 @bdgrill0524 & 네이버 클립 장소태그 '분당그릴' 필수!):\n"
        f"고기 굽느라 대화 끊기는 회식·외식은 이제 그만🔥\n"
        f"미금역 공식 한돈인증점 #분당그릴 에서는 백탄 참숯 위에서 끝까지 다 구워드립니다.\n"
        f"지금 {condition_text} 방문하시면 시그니처 '{hook_item_name}'까지 서비스로 드려요!\n\n"
        f"📍 경기 성남시 분당구 미금일로74번길 13-3 1층 (미금역 먹자골목)\n"
        f"✔ 단체회식 50석 · 아기의자 · 성남사랑상품권(chak) · 아동수당카드 가맹점\n"
        f"#미금역맛집 #미금역고기집 #미금역삼겹살 #미금역회식 #분당고기집 #분당회식 #구미동맛집 #분당가족외식 #한돈인증점"
    )

    # 5. 블로그·인스타 체험단 브리프
    reviewer_guide = (
        f"[분당그릴 블로그 / 클립 체험단 핵심 가이드]\n"
        f"1. 제목 필수 키워드 (택 2 조합): 미금역 고기집 / 미금역 삼겹살 / 미금역 회식 / 구미동 맛집 + 분당그릴\n"
        f"2. 필수 촬영 컷 5가지:\n"
        f"   ① 매장 외관 및 '한돈자조금 공식 한돈인증점' 마크\n"
        f"   ② 백탄 참숯 화로와 두툼한 {hero_meat} 원육 단면\n"
        f"   ③ 직원이 직접 구워주는 풀 그릴링 움짤(GIF) 또는 5초 영상\n"
        f"   ④ 파김치·묵은지·동치미·젓갈류 상차림 페어링 컷\n"
        f"   ⑤ 시그니처 식사(제주젓갈볶음밥 또는 등뼈김치찌개) 및 50명 단체회식·성남사랑상품권 가능 안내"
    )

    # 6. 홈페이지 상단 1줄 배너 문구 (bdgrill.kr)
    hp_banner = f"🎁 [{campaign_title.split(']')[-1].strip()}] {condition_text} '{hook_item_name}' 무료 증정 · 네이버 예약 오픈 (최대 50명 단체회식 문의 031-713-0342)"

    # 7. 텔레그램 3분 복붙 실행팩
    tg_pack = (
        f"🚀 [분당그릴 이번 주 3분 마케팅 실행팩]\n"
        f"• 캠페인: {campaign_title}\n"
        f"• 핵심타겟: {target_desc}\n"
        f"• 주력조합: {hero_meat} + {hook_item_name} 증정\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"1️⃣ [네이버 플레이스 새소식 복붙]\n"
        f"제목: {naver_title}\n\n{naver_body}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"2️⃣ [당근마켓 동네소식 복붙]\n"
        f"{daangn_post}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"3️⃣ [매장 현장 체크]\n"
        f"• 예약/당근 고객 방문 시 '{hook_item_name}' 누락 없이 제공\n"
        f"• 식사 만족 고객께 네이버 영수증 포토리뷰 & 플레이스 [저장하기] 안내"
    )

    return {
        "naver_title": naver_title,
        "naver_body": naver_body,
        "naver_coupon": naver_coupon,
        "daangn_post": daangn_post,
        "shortform_script": shortform_script,
        "reviewer_guide": reviewer_guide,
        "hp_banner": hp_banner,
        "tg_pack": tg_pack,
    }


def generate_smart_review_replies(
    review_text: str,
    visit_type: str = "일반/모임",
    customer_name: str = "고객",
) -> tuple:
    """고객 리뷰 원문의 메뉴·경험 키워드를 감지하여 복붙 티 없는 맞춤형 답글 2종을 반환합니다."""
    txt = str(review_text or "").strip()
    c_nm = str(customer_name or "고객").strip() or "고객"

    mentioned = []
    keyword_pairs = [
        (["목살"], "두툼한 육즙이 자랑인 특숙성목살"),
        (["삼겹"], "고소한 풍미의 특숙성삼겹살"),
        (["가브리", "갈매기", "꼬들", "늑간", "특수"], "쫄깃하고 고소한 한돈 특수부위"),
        (["양념갈비", "갈비"], "깊은 특제 양념으로 재운 양념갈비"),
        (["볶음밥", "젓갈"], "분당그릴 식사 주문 1순위인 제주젓갈볶음밥"),
        (["김치찌개", "등뼈", "찌개"], "묵은지와 국내산 등뼈를 푹 끓여낸 등뼈김치찌개"),
        (["막국수", "동치미", "비빔"], "고기와 찰떡궁합인 개운한 막국수"),
        (["파김치", "묵은지", "밑반찬", "반찬"], "고기의 감칠맛을 살려주는 파김치와 정갈한 밑반찬"),
        (["구워", "그릴링", "편하", "편해"], "직원이 참숯 위에서 처음부터 끝까지 직접 구워드리는 그릴링 서비스"),
        (["회식", "단체", "모임"], "편안하게 대화 나누기 좋은 모임·회식 자리"),
        (["아기", "아이", "가족", "부모님"], "온 가족이 편안하게 즐기시는 외식 시간"),
    ]
    for keys, phrase in keyword_pairs:
        if any(k in txt for k in keys):
            mentioned.append(phrase)

    if mentioned:
        praise_ack = f"특히 {', '.join(mentioned[:2])}까지 만족스럽게 즐겨주셔서 준비한 보람이 정말 큽니다."
    else:
        praise_ack = "백탄 참숯의 화력과 공식 한돈인증점의 숙성 원육으로 정성껏 준비한 한 끼가 좋은 기억으로 남으셨다니 정말 기쁩니다."

    next_rec = (
        "다음번 방문하실 때는 고소함이 일품인 특수모듬세트(가브리·갈매기·늑간살)와 진한 등뼈김치찌개 조합도 꼭 한번 맛보시길 추천드립니다."
        if "볶음밥" in txt
        else "다음번에 들러주실 때는 식사 마무리로 감칠맛 진한 시그니처 '제주젓갈볶음밥'도 꼭 함께 경험해 보세요!"
    )

    visit_closing = {
        "직장 회식/단체": "미금역에서 최대 50분까지 고기 굽는 번거로움 없이 편안한 회식 자리를 찾으실 때마다 언제든 믿고 찾아주세요.",
        "가족 외식": "성남사랑상품권과 아동수당 카드도 편하게 사용하실 수 있으니, 가족분들과 맛있는 한돈 생각나실 때 언제든 편히 들러주세요.",
        "커플/데이트": "기분 좋은 저녁 식사가 필요하신 날, 언제든 편안하게 들러주시면 변함없는 맛과 친절로 맞이하겠습니다.",
    }.get(visit_type, "미금역에서 맛있는 참숯 숙성 한돈이 생각나실 때 언제든 편하게 찾아주세요.")

    reply_warm = (
        f"안녕하세요, {c_nm}님! 미금역 참숯 숙성 한돈 전문점 분당그릴을 찾아주시고 정성스러운 리뷰까지 남겨주셔서 진심으로 감사드립니다 :)\n\n"
        f"{praise_ack}\n"
        f"{visit_closing}\n\n"
        f"{next_rec} 늘 초심 잃지 않고 최상의 원육과 깔끔한 상차림으로 기다리겠습니다. 오늘도 기분 좋은 하루 보내세요!"
    )

    reply_concise = (
        f"{c_nm}님, 소중한 발걸음과 따뜻한 후기 깊이 감사드립니다! 🙏\n"
        f"{praise_ack} {next_rec}\n"
        f"앞으로도 미금역에서 가장 편안하게 대접받는 느낌의 고깃집으로 자리 지키겠습니다. 조만간 또 뵙겠습니다 :)"
    )

    return reply_warm, reply_concise


def generate_b2b_group_proposal(
    headcount: int,
    budget_per_person: int,
    date_time_str: str = "희망 일시 조율 가능",
    org_name: str = "고객",
) -> str:
    """단체회식 문의 시 카톡/문자로 즉시 발송 가능한 맞춤 견적 & 좌석 안내문을 생성합니다."""
    hc = max(4, int(headcount))
    tables = max(1, (hc + 3) // 4)
    total_budget = hc * int(budget_per_person)

    # 4인 1테이블 기준 추천 세트 구성
    if budget_per_person >= 42000:
        menu_plan = (
            f"• 구이: 특숙성삼겹세트(500g) + 특수모듬세트(500g) 교차 세팅 + 추가 단품 여유\n"
            f"• 식사/찌개: 테이블당 등뼈김치찌개 + 제주젓갈볶음밥 + 계란찜 포함\n"
            f"• 주류/음료: 예산 내 넉넉하게 이용 가능"
        )
    else:
        menu_plan = (
            f"• 구이: 테이블(4인)당 특숙성삼겹세트(500g, 49,000원) + 단품 2인분 구성\n"
            f"• 식사/찌개: 테이블당 등뼈김치찌개 또는 제주젓갈볶음밥 세팅\n"
            f"• 주류/음료: 현장 주문량에 따라 깔끔하게 정산"
        )

    return (
        f"[분당그릴 미금역 · {org_name} 단체회식 맞춤 안내]\n\n"
        f"안녕하세요! 공식 한돈인증점 · 백탄 참숯 구이 전문점 '분당그릴'입니다.\n"
        f"문의주신 {hc}분 단체 모임 관련하여 좌석 및 추천 구성을 안내드립니다.\n\n"
        f"■ 예약 요약\n"
        f"• 일시: {date_time_str}\n"
        f"• 인원: 총 {hc}명 (여유로운 4인석 기준 약 {tables}테이블 연결 배정 · 최대 50석 수용)\n"
        f"• 예상 예산: 1인 {budget_per_person:,}원 기준 (총 약 {total_budget:,}원 내외 맞춤 가능)\n\n"
        f"■ 분당그릴 회식이 편한 3가지 이유\n"
        f"1. 전 테이블 풀 그릴링: 숙련된 직원이 고기를 처음부터 끝까지 구워드려 모든 참석자분이 대화에만 집중하실 수 있습니다.\n"
        f"2. 공식 한돈인증점 특숙성 원육: 호불호 없는 두툼한 특숙성 목살·삼겹살과 특수부위만 엄선합니다.\n"
        f"3. 깔끔한 정산: 법인/개인카드 분할 결제, 현금영수증, 성남사랑상품권(chak) 모두 지원합니다.\n\n"
        f"■ 예산 맞춤 추천 세팅안\n"
        f"{menu_plan}\n\n"
        f"📍 위치: 성남시 분당구 미금일로 74번길 13-3 1층 (미금역 도보 3분)\n"
        f"📞 확정 및 세부 조율: 031-713-0342 (또는 네이버 '분당그릴' 예약)\n"
        f"미리 연락 주시면 도착 시간에 맞춰 참숯 화로와 상차림을 완벽히 준비해 두겠습니다. 감사합니다!"
    )
