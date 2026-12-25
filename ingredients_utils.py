"""
================================================================================
[파일명] ingredients_utils.py
[역할] 식자재(해담썬 등) 품목 마스터 · 원클릭 발주/문자 생성 · 입고 검수 ·
       거래원장 PDF 자동 파싱 · 단가 인상 감시 · 월말정산 연동 공용 모듈
[구글 시트 탭 구조 (매장 통합근태DB 내)]
  1. 식자재_품목마스터  : 거래처별 주방 발주명 · 단위 · 카테고리 · 주기 · 단가 · 원장 매칭명
  2. 식자재_발주내역    : 일자별 발주 품목 · 수량 · 예상단가 · 입고 검수 상태 · 실입고수량
  3. 식자재_원장히스토리 : 해담썬 거래원장 PDF 파싱 내역 (월별 매입 · 단가 변동 · 발주 대조)
================================================================================
"""

import io
import re
import datetime
from collections import Counter, defaultdict
from urllib.parse import quote
import pandas as pd
import streamlit as st

from store_registry import (
    get_cached_spreadsheet,
    get_db_cache_version,
    bump_db_cache_version,
    col_index_to_letter,
)
from settlement_utils import (
    TAB_ENTRIES,
    ENTRIES_HEADERS,
    MISC_HEADERS,
    MEAT_HEADERS,
    clean_int,
    clean_float,
    normalize_ym,
    load_settlement_bundle,
    save_month_settlement,
)

KST = datetime.timezone(datetime.timedelta(hours=9))

# =========================================================================
# 1. 상수 · 시트명 · 헤더 정의
# =========================================================================
DEFAULT_SUPPLIER = "해담썬"
DEFAULT_SUPPLIER_PHONE = "010-3299-9461"
DEFAULT_SUPPLIER_CONTACT = ""

TAB_ING_MASTER = "식자재_품목마스터"
TAB_ING_ORDERS = "식자재_발주내역"
TAB_ING_LEDGER = "식자재_원장히스토리"

CATEGORIES = [
    "신선·채소",
    "계란·쌀·반찬",
    "양념·소스·육수",
    "세제·소모품",
]

CATEGORY_EMOJI = {
    "신선·채소": "🥬",
    "계란·쌀·반찬": "🥚",
    "양념·소스·육수": "🧂",
    "세제·소모품": "🧴",
}

ORDER_STATUSES = [
    "발주완료",
    "입고완료",
    "수량차이",
    "미입고",
    "반품",
]

MASTER_HEADERS = [
    "거래처", "품목코드", "발주명", "발주단위", "카테고리",
    "기본수량", "평균주기일", "최근단가", "직전단가", "최근발주일",
    "원장품목명", "연간발주횟수", "메모", "사용여부",
]

ORDER_HEADERS = [
    "발주ID", "발주일", "입고예정일", "거래처", "품목코드", "발주명",
    "발주수량", "단위", "예상단가", "예상금액", "입고상태",
    "실입고수량", "실제단가", "발주자", "비고", "등록시각",
]

LEDGER_HEADERS = [
    "정산월", "거래처", "매입일자", "전표번호", "구분",
    "원장품목명", "규격", "수량", "단가", "금액", "품목코드",
]

KOR_DOW = ["월", "화", "수", "목", "금", "토", "일"]


# =========================================================================
# 2. 해담썬 1년 거래원장(2026-01~12, 3,835만 원) 기반 초기 품목 마스터 (89종, 99.0% 커버)
# =========================================================================
DEFAULT_HAEDAMSUN_MASTER = [
    # --- 신선·채소 ---
    ("해담썬", "HD001", "새송이버섯", "박스", "신선·채소", 2, 3.1, 8900, 9500, "2026-12-14", "[HJ-가락] 새송이 BOX|[HJ-가락] 새송이 - kG", 113, "화이트보드: 새송이", "TRUE"),
    ("해담썬", "HD002", "대파", "단", "신선·채소", 10, 3.2, 2900, 2400, "2026-12-14", "[HJ] 국산대파 - 1단", 110, "국산대파 1단", "TRUE"),
    ("해담썬", "HD003", "우거지", "kg", "신선·채소", 4, 3.3, 4000, 3700, "2026-12-14", "[HJ-냉장] 데친배추우거지 (1KG 한국)", 104, "데친배추우거지 1kg", "TRUE"),
    ("해담썬", "HD004", "무순", "팩", "신선·채소", 2, 3.5, 1500, 1700, "2026-12-12", "[HJ-냉장] 무순(중.국내산.150g )팩", 96, "150g 팩", "TRUE"),
    ("해담썬", "HD005", "콩나물", "박스", "신선·채소", 1, 3.9, 3800, 3800, "2026-12-14", "[HJ-냉장] 에이원 콩나물 ( 일자 3.5Kg/BOX)", 90, "3.5kg 1박스", "TRUE"),
    ("해담썬", "HD006", "홀마늘", "kg", "신선·채소", 2, 3.4, 12000, 9500, "2026-12-11", "[HJ-냉장] 꼭지제거 통마늘 KG|[HJ-냉장] 통마늘/홀마늘 (냉장 1KG/ 한국)", 101, "꼭지제거 통마늘 1kg", "TRUE"),
    ("해담썬", "HD007", "상추", "봉", "신선·채소", 1, 6.1, 4900, 5800, "2026-12-14", "[HJ-] 상추 - 소분", 56, "소분 (시세변동)", "TRUE"),
    ("해담썬", "HD008", "청양고추", "kg", "신선·채소", 5, 6.2, 9500, 5600, "2026-12-14", "[HJ-냉장] 청양고추A급-kg|[HJ-냉장] 청양고추소분", 56, "A급 1kg", "TRUE"),
    ("해담썬", "HD009", "간마늘", "kg", "신선·채소", 2, 6.8, 8000, 12000, "2026-12-14", "[HJ-냉장] 간마늘 ( 한국) -1kg", 50, "국산 1kg", "TRUE"),
    ("해담썬", "HD010", "무", "박스", "신선·채소", 1, 7.1, 9200, 13000, "2026-12-14", "[HJ] 무우- BOX 국산", 49, "국산 무 1박스", "TRUE"),
    ("해담썬", "HD011", "부추", "단", "신선·채소", 1, 7.7, 3800, 2000, "2026-12-08", "부추(단)", 45, "1단", "TRUE"),
    ("해담썬", "HD012", "깻잎(소분)", "봉", "신선·채소", 5, 12.9, 460, 460, "2026-12-14", "[HJ-가락] 깻잎 - 소분", 14, "소분 단위", "TRUE"),
    ("해담썬", "HD013", "깻잎(박스)", "박스", "신선·채소", 1, 18.2, 18500, 13000, "2026-11-06", "[HJ-가락] 깻잎 1BOX", 17, "1BOX", "TRUE"),
    ("해담썬", "HD014", "레몬", "개", "신선·채소", 6, 18.1, 680, 1400, "2026-12-04", "레몬(140과 100g이상/EA 미국)", 19, "140과 개당", "TRUE"),
    ("해담썬", "HD015", "간생강", "kg", "신선·채소", 1, 26.1, 8500, 8500, "2026-12-01", "[HJ-냉장] 간생강 - (국산)", 13, "국산", "TRUE"),
    ("해담썬", "HD016", "양파 15kg", "망", "신선·채소", 1, 34.0, 25000, 19500, "2026-11-30", "[HJ] 양파1 5K (실온P특품/국내산)", 10, "국내산 15kg", "TRUE"),
    ("해담썬", "HD017", "감자", "kg", "신선·채소", 3, 189.0, 2500, 4500, "2026-10-17", "[HJ] 감자 - 소분 - KG", 2, "소분 kg", "TRUE"),
    ("해담썬", "HD018", "당근", "개", "신선·채소", 1, 245.0, 800, 800, "2026-11-27", "[장수] 수입세척당근 -EA", 2, "개당", "TRUE"),
    # --- 계란·쌀·반찬 ---
    ("해담썬", "HD019", "계란", "판", "계란·쌀·반찬", 6, 2.6, 6500, 7000, "2026-12-14", "[계란1] 왕란", 131, "왕란 1판(30구)", "TRUE"),
    ("해담썬", "HD020", "쌈무", "개", "계란·쌀·반찬", 2, 3.0, 6500, 6500, "2026-12-12", "웰빙 쌈무(냉장 와사비맛 2.8Kg*4EA/BOX 한국)|[HJ-냉장] 쌈무-와사비 3KG", 101, "와사비맛 2.8kg", "TRUE"),
    ("해담썬", "HD021", "쌀 20kg", "포", "계란·쌀·반찬", 1, 5.7, 62000, 60000, "2026-12-12", "[HJ-쌀7] 청결미25 금박골 20kg|[HJ-쌀] 청결미25 산들미 20kg|[HJ-쌀] 삼시세끼 (국내산)", 60, "금박골/산들미 20kg", "TRUE"),
    ("해담썬", "HD022", "와사비", "개", "계란·쌀·반찬", 1, 6.1, 12000, 12000, "2026-12-08", "[HJ-냉동] 움트리 생와사비705(750g*12EA/BOX)", 55, "움트리 생와사비 750g", "TRUE"),
    ("해담썬", "HD023", "계란지단", "봉", "계란·쌀·반찬", 1, 19.7, 8500, 8000, "2026-12-11", "풍림푸드 계란지단(냉동 채_고명용 700g*10EA/BOX 한국)", 18, "냉동 채 700g", "TRUE"),
    ("해담썬", "HD024", "포기김치 10kg", "박스", "계란·쌀·반찬", 2, 20.1, 16000, 16000, "2026-12-03", "[대박11]포기김치", 17, "10kg", "TRUE"),
    ("해담썬", "HD025", "갈치속젓갈", "통", "계란·쌀·반찬", 1, 85.0, 12000, 12000, "2026-11-05", "[HJ-냉장] 갈치속젓갈 1kg", 4, "1kg", "TRUE"),
    ("해담썬", "HD026", "오징어젓갈", "개", "계란·쌀·반찬", 1, 30.0, 20000, 20000, "2026-11-18", "[HJ-냉장] 오징어젓갈 -진공 2KG", 1, "진공 2kg", "TRUE"),
    # --- 양념·소스·육수 ---
    ("해담썬", "HD027", "설탕 3kg", "봉", "양념·소스·육수", 2, 12.7, 7500, 7500, "2026-12-11", "[HJ-공] 하얀설탕 - 중 - (큐원 3Kg)|[HJ-공] 하얀설탕 - 중 - (백설 3Kg)", 28, "큐원/백설 3kg", "TRUE"),
    ("해담썬", "HD028", "참기름 1.8L", "통", "양념·소스·육수", 2, 12.6, 26000, 25000, "2026-12-07", "오쉐프 옛날참기름(실온 1.8L 1.65Kg*6EA/BOX)|오뚜기 고소한참기름(실온 1.8L 1.65Kg*6EA/BOX)", 25, "오쉐프 1.8L", "TRUE"),
    ("해담썬", "HD029", "미원 3kg", "봉", "양념·소스·육수", 1, 16.6, 32000, 30500, "2026-12-01", "[HJ-공] 대상 미원(실온 단미 3Kg*7EA/BOX)", 21, "대상 3kg", "TRUE"),
    ("해담썬", "HD030", "대두유 1.8L", "통", "양념·소스·육수", 2, 16.6, 7800, 7800, "2026-12-01", "[HJ-공] 대두유(백설) - 소 1.8L", 21, "백설 식용유 1.8L", "TRUE"),
    ("해담썬", "HD031", "김치용 고춧가루", "봉", "양념·소스·육수", 2, 16.8, 22000, 22000, "2026-11-20", "[HJ-동성] 홍초농가 고춧가루(실온 김치용 2.5Kg 중국)", 19, "홍초농가 2.5kg", "TRUE"),
    ("해담썬", "HD032", "다시다 2kg", "봉", "양념·소스·육수", 1, 21.4, 32000, 31500, "2026-10-30", "[HJ-공] 다시다 (CJ백설) - 소고기 2kg", 15, "CJ 소고기 2kg", "TRUE"),
    ("해담썬", "HD033", "비빔다데기 2kg", "개", "양념·소스·육수", 2, 19.4, 13500, 13200, "2026-12-08", "다데기(고향,비빔,냉면장)2kg|냉면비빔장 (고향 2kg*6ea/box)|냉면비빔장(춘향이 2KG*6EA/BOX)", 18, "고향 냉면장 2kg", "TRUE"),
    ("해담썬", "HD034", "볶음참깨 1kg", "봉", "양념·소스·육수", 2, 22.9, 9000, 9000, "2026-11-28", "[HJ-깨류] 볶음참깨", 15, "1kg", "TRUE"),
    ("해담썬", "HD035", "사계절쌈장 14kg", "통", "양념·소스·육수", 1, 29.8, 44000, 42000, "2026-11-27", "해찬들 사계절쌈장(실온 14Kg/EA)", 12, "해찬들 14kg", "TRUE"),
    ("해담썬", "HD036", "참맛기름 1.8L", "통", "양념·소스·육수", 1, 25.7, 9000, 14000, "2026-10-29", "[청]참맛기름1.8L|[청]참고소한기름1.8L", 12, "1.8L", "TRUE"),
    ("해담썬", "HD037", "혼다시 1kg", "봉", "양념·소스·육수", 1, 32.6, 10500, 10500, "2026-10-29", "다시노모도 혼다시(실온 1Kg*10EA/BOX)", 10, "1kg", "TRUE"),
    ("해담썬", "HD038", "재래식된장 14kg", "통", "양념·소스·육수", 1, 36.8, 36000, 36000, "2026-10-30", "[HJ] 해찬들 재래식된장 -14Kg", 9, "해찬들 14kg", "TRUE"),
    ("해담썬", "HD039", "멸치액젓", "병", "양념·소스·육수", 2, 31.1, 13700, 10500, "2026-12-14", "하선정 멸치액젓(실온 알뜰형 3Kg*5EA/BOX)", 9, "하선정 3kg", "TRUE"),
    ("해담썬", "HD040", "2배사과식초", "병", "양념·소스·육수", 2, 43.1, 5000, 3500, "2026-12-14", "오뚜기 2배사과식초(실온 1.8L 1.8Kg*6EA/BOX)", 9, "오뚜기 1.8L", "TRUE"),
    ("해담썬", "HD041", "중식용 고춧가루", "봉", "양념·소스·육수", 2, 44.7, 22000, 22000, "2026-12-01", "[HJ-동성] 고추가루 중식용", 8, "2.5kg", "TRUE"),
    ("해담썬", "HD042", "다시멸치", "박스", "양념·소스·육수", 1, 45.0, 25000, 25000, "2026-11-17", "[HJ-냉동] 다시멸치(국물용 고급 1.5KG/ 국산)", 8, "국산 국물용 1.5kg", "TRUE"),
    ("해담썬", "HD043", "맛소금 2kg", "봉", "양념·소스·육수", 1, 51.3, 5800, 5800, "2026-11-10", "대상 맛소금(실온 2Kg*6EA/BOX)", 7, "대상 2kg", "TRUE"),
    ("해담썬", "HD044", "보리새우 1kg", "봉", "양념·소스·육수", 1, 59.0, 23500, 19000, "2026-11-11", "[HJ] 보리새우(1KG*10EA/BOX 중국산)", 6, "1kg", "TRUE"),
    ("해담썬", "HD045", "베트남 통건고추", "봉", "양념·소스·육수", 1, 64.0, 15000, 15000, "2026-12-01", "[HJ-동성] 베트남초 통건고추-1KG", 6, "1kg", "TRUE"),
    ("해담썬", "HD046", "양조식초 18L", "통", "양념·소스·육수", 1, 56.0, 14000, 14000, "2026-10-24", "[HJ-공] 오뚜기 양조식초(실온 18L)", 6, "오뚜기 18L 말통", "TRUE"),
    ("해담썬", "HD047", "부산찌개된장 14kg", "통", "양념·소스·육수", 1, 72.5, 58500, 58500, "2026-10-26", "미화합동 부산찌개된장(실온 지함 14Kg/EA)", 5, "미화합동 14kg", "TRUE"),
    ("해담썬", "HD048", "냉면육수(농축)", "통", "양념·소스·육수", 2, 81.2, 9000, 9000, "2026-12-11", "면사랑 냉면육수(농축 동치미맛_2.1Kg)", 5, "면사랑 동치미맛 2.1kg", "TRUE"),
    ("해담썬", "HD049", "참치액젓 1.8L", "병", "양념·소스·육수", 1, 61.0, 21000, 13500, "2026-09-23", "참치액젓(한라 1.8L*8EA/Box)", 5, "한라 1.8L (단가인상 주의)", "TRUE"),
    ("해담썬", "HD050", "국간장 1.8L", "병", "양념·소스·육수", 1, 74.2, 8000, 8000, "2026-11-24", "[HJ-공] 삼화국간장(1.8L)", 5, "삼화 1.8L", "TRUE"),
    ("해담썬", "HD051", "미림 18L", "통", "양념·소스·육수", 1, 87.7, 60500, 60500, "2026-09-23", "롯데칠성 미림(실온 18L 18Kg/EA 한국)", 4, "18L 말통", "TRUE"),
    ("해담썬", "HD052", "건다시마 1kg", "봉", "양념·소스·육수", 1, 65.3, 12000, 12000, "2026-09-23", "프레시원 건다시마(실온 FO용 국물용 1Kg*20EA/BOX 한국)", 4, "국물용 1kg", "TRUE"),
    ("해담썬", "HD053", "캡사이신소스", "병", "양념·소스·육수", 1, 85.0, 6500, 6500, "2026-10-26", "[HJ-공] 캡사이신소스 (청우 550g*12EA/Box)", 4, "청우 550g", "TRUE"),
    ("해담썬", "HD054", "통후추", "통", "양념·소스·육수", 1, 82.8, 9200, 9200, "2026-12-14", "후추(오토,알후추,통)450g|맷돌표 통후추(실온 600g*50EA/BOX)|흑후추(알 파우치 소연 400G*20EA/BOX)", 5, "오토 알후추 450g", "TRUE"),
    ("해담썬", "HD055", "흑후추분말 1kg", "봉", "양념·소스·육수", 1, 134.5, 19200, 19200, "2026-11-09", "오토 흑후추분말(실온 95% 1Kg*15EA/BOX)", 3, "오토 1kg", "TRUE"),
    ("해담썬", "HD056", "월계수잎", "봉", "양념·소스·육수", 1, 131.5, 7500, 7500, "2026-10-05", "오씨아니 월계수잎(실온 230g*4EA/BOX)", 3, "230g", "TRUE"),
    ("해담썬", "HD057", "이온물엿 8kg", "통", "양념·소스·육수", 1, 123.5, 9800, 10500, "2026-11-28", "[HJ-공] 이온물엿(화미 8KG/EA)|[HJ-공] 옥수수 이온물엿 8kg", 3, "8kg", "TRUE"),
    ("해담썬", "HD058", "들깨진기름 1.8L", "통", "양념·소스·육수", 1, 251.0, 15000, 15000, "2026-10-16", "[청]들깨진기름1.8L", 2, "1.8L", "TRUE"),
    ("해담썬", "HD059", "돼지불고기양념 10kg", "통", "양념·소스·육수", 1, 110.0, 30500, 30500, "2026-11-23", "청정원 돼지불고기양념(실온 10Kg/EA)|[HJ-공] 백설 돼지불고기양념장[말통]", 2, "10kg 말통", "TRUE"),
    ("해담썬", "HD060", "천일염 20kg", "포", "양념·소스·육수", 1, 117.0, 21000, 21000, "2026-07-11", "농협 천일염(실온 20Kg/EA 한국)", 2, "농협 20kg", "TRUE"),
    ("해담썬", "HD061", "꽃소금 3kg", "봉", "양념·소스·육수", 1, 202.0, 14000, 14000, "2026-09-14", "[HJ-공] 꽃소금3kg- (조선,재제염)", 2, "3kg", "TRUE"),
    ("해담썬", "HD062", "고추장 3kg", "통", "양념·소스·육수", 1, 30.0, 9500, 9500, "2026-11-06", "해찬들 태양초고추장 - 3kg", 1, "해찬들 3kg", "TRUE"),
    ("해담썬", "HD063", "굴소스 2kg", "팩", "양념·소스·육수", 1, 30.0, 12000, 12000, "2026-09-23", "이금기 굴소스(실온 팬더_스파우트팩 2Kg*6EA/BOX 홍콩)", 1, "이금기 2kg", "TRUE"),
    # --- 세제·소모품 ---
    ("해담썬", "HD064", "하이퐁", "통", "세제·소모품", 1, 5.0, 15000, 15000, "2026-12-12", "[HJ-세제]하이퐁 주방세제(11.8L_12kg EA)", 70, "주방세제 11.8L", "TRUE"),
    ("해담썬", "HD065", "소사나", "통", "세제·소모품", 1, 7.9, 9200, 8500, "2026-12-08", "하이코리아 석쇠크리너(13kg EA)|프레시 석쇠크린(13L EA)|소사나 석쇠크리너(14L EA)", 41, "석쇠크리너 13~14L", "TRUE"),
    ("해담썬", "HD066", "종이컵", "박스", "세제·소모품", 1, 12.1, 9500, 9500, "2026-12-02", "종이컵(서진,1000개/BOX)|프레시원 종이컵(FO용 6.5온스_1000입)", 28, "1000입 1박스", "TRUE"),
    ("해담썬", "HD067", "쓰레기봉투 50L", "묶음", "세제·소모품", 2, 20.2, 6600, 4500, "2026-12-12", "쓰레기봉투(흰색_50L_62*83cm_50매 30EA/BOX)", 18, "흰색 50매 (단가인상 주의)", "TRUE"),
    ("해담썬", "HD068", "물티슈", "박스", "세제·소모품", 1, 19.4, 9800, 9800, "2026-12-02", "[HJ-공] 자연속에 물티슈(일반_400매 BOX)|[HJ - 공] 물티슈- 유한크린텍 A", 17, "400매 1박스", "TRUE"),
    ("해담썬", "HD069", "키친타올", "묶음", "세제·소모품", 1, 17.4, 1700, 1700, "2026-12-07", "파로마 키친타올(153매*2롤)|프레시원 키친타올(FO용 150매*2롤 12EA/BOX)", 15, "2롤", "TRUE"),
    ("해담썬", "HD070", "페이퍼타올", "박스", "세제·소모품", 1, 24.5, 25000, 22000, "2026-12-07", "프레시원 페이퍼타올(핸드타올_4500매 BOX)|팜파스 페이퍼타올(2P_5000매 BOX)", 12, "핸드타올 1박스", "TRUE"),
    ("해담썬", "HD071", "미트페이퍼", "롤", "세제·소모품", 1, 33.6, 25000, 22000, "2026-12-05", "[HJ-공] 미트페이퍼 -(1롤)", 11, "1롤 (쿠팡가 비교 권장)", "TRUE"),
    ("해담썬", "HD072", "칵테일 냅킨", "박스", "세제·소모품", 1, 33.8, 26000, 28000, "2026-11-03", "냅킨(무지_갈색_6500매 BOX)|칵테일냅킨(무지_6500매 BOX)|[HJ-공] 네프킨", 10, "무지 6500매 1박스", "TRUE"),
    ("해담썬", "HD073", "위생장갑", "통", "세제·소모품", 1, 36.0, 6000, 12000, "2026-11-20", "위생장갑(유니 200매*20EA/BOX)", 9, "200매 (화이트보드: 유니장갑)", "TRUE"),
    ("해담썬", "HD074", "니트릴장갑(검정 M)", "통", "세제·소모품", 1, 37.1, 7300, 7300, "2026-12-05", "니트릴(라텍스_검정_M_100매 10EA/BOX)", 9, "100매", "TRUE"),
    ("해담썬", "HD075", "니트릴장갑(검정 S)", "통", "세제·소모품", 1, 50.2, 7300, 8300, "2026-11-23", "니트릴(라텍스_검정_S_100매 10EA/BOX)", 7, "100매", "TRUE"),
    ("해담썬", "HD076", "니트릴장갑(검정 L)", "통", "세제·소모품", 1, 98.0, 7300, 13000, "2026-11-16", "니트릴(라텍스)_검정_L_100매 10EA/BOX)", 4, "100매", "TRUE"),
    ("해담썬", "HD077", "부탄가스", "줄", "세제·소모품", 1, 25.2, 5200, 5000, "2026-11-16", "부탄가스(NEW MEGA (220G*4입)*7EA/BOX)", 9, "4입 1줄", "TRUE"),
    ("해담썬", "HD078", "롤백(특대)", "롤", "세제·소모품", 1, 58.0, 9000, 9000, "2026-11-14", "프레시원 롤백(롤팩특대_36*50cm_500매)", 6, "36x50cm 500매", "TRUE"),
    ("해담썬", "HD079", "롤백(중)", "롤", "세제·소모품", 2, 59.0, 5600, 5600, "2026-09-21", "프레시원 롤백(롤팩중_30*40cm_500매)", 5, "30x40cm 500매", "TRUE"),
    ("해담썬", "HD080", "롤백(소)", "롤", "세제·소모품", 1, 281.0, 4500, 4500, "2026-11-05", "프레시원 롤백(롤팩소_25*35cm_500매)", 2, "25x35cm 500매", "TRUE"),
    ("해담썬", "HD081", "식기세척기 린스", "통", "세제·소모품", 1, 70.8, 11000, 11000, "2026-11-23", "[HJ-세제] 다모아 식기세척기- 린스 20kg", 5, "20kg", "TRUE"),
    ("해담썬", "HD082", "식기세척기 세제", "통", "세제·소모품", 1, 69.0, 11000, 11000, "2026-04-15", "[HJ-세제] 다모아 식기세척기- 세제 20kg", 2, "20kg", "TRUE"),
    ("해담썬", "HD083", "철수세미", "개", "세제·소모품", 1, 70.3, 5500, 5500, "2026-12-08", "[HJ] 철수세미", 4, "주방용", "TRUE"),
    ("해담썬", "HD084", "면장갑", "묶음", "세제·소모품", 1, 72.0, 6500, 3000, "2026-12-08", "면장갑(백색 국산 10켤레)", 4, "10켤레 (단가급등 확인)", "TRUE"),
    ("해담썬", "HD085", "고무장갑(대)", "켤레", "세제·소모품", 1, 95.5, 4000, 4000, "2026-11-16", "보생 고무장갑(대_10호_노랑 공업용 150EA/BOX)", 3, "10호 노랑", "TRUE"),
    ("해담썬", "HD086", "점보롤", "묶음", "세제·소모품", 1, 94.0, 6300, 6300, "2026-11-23", "점보롤(2겹_4입 4EA/BOX)|프레시원 점보롤(1겹_340m*4롤 4EA/BOX)", 4, "4롤", "TRUE"),
    ("해담썬", "HD087", "3M 수세미", "개", "세제·소모품", 1, 130.0, 4200, 4200, "2026-10-14", "3M 수세미(양면_스폰지_90*150mm_1매 120EA/BOX)", 2, "양면 스폰지", "TRUE"),
    ("해담썬", "HD088", "은사수세미", "개", "세제·소모품", 10, 41.3, 500, 500, "2026-09-12", "새하얀 은사수세미(행주수세미_14*18cm_1입 500EA/BOX)", 4, "행주수세미", "TRUE"),
    ("해담썬", "HD089", "쿠킹호일", "개", "세제·소모품", 1, 328.0, 4000, 4000, "2026-11-27", "쿠킹호일(영진 (30CM*30호*50EA/BOX)|삼진 쿠킹호일(30cm*30m 50EA/BOX)", 2, "30cm", "TRUE"),
]


def get_default_master_df() -> pd.DataFrame:
    df = pd.DataFrame(DEFAULT_HAEDAMSUN_MASTER, columns=MASTER_HEADERS)
    return _normalize_master_df(df)


def _normalize_master_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=MASTER_HEADERS)
    out = df.copy()
    for c in MASTER_HEADERS:
        if c not in out.columns:
            out[c] = ""
    out = out[MASTER_HEADERS].copy()
    for c in ["거래처", "품목코드", "발주명", "발주단위", "카테고리", "최근발주일", "원장품목명", "메모"]:
        out[c] = out[c].fillna("").astype(str).str.strip()
    out["기본수량"] = out["기본수량"].apply(lambda v: max(1, clean_int(v)))
    out["평균주기일"] = out["평균주기일"].apply(lambda v: round(clean_float(v), 1))
    out["최근단가"] = out["최근단가"].apply(clean_int)
    out["직전단가"] = out["직전단가"].apply(clean_int)
    out["연간발주횟수"] = out["연간발주횟수"].apply(clean_int)
    out["사용여부"] = out["사용여부"].astype(str).str.upper().isin(["TRUE", "1", "Y", "YES", "사용"])
    out = out[out["발주명"] != ""].reset_index(drop=True)
    return out


def _normalize_orders_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=ORDER_HEADERS)
    out = df.copy()
    for c in ORDER_HEADERS:
        if c not in out.columns:
            out[c] = ""
    out = out[ORDER_HEADERS].copy()
    for c in ["발주ID", "발주일", "입고예정일", "거래처", "품목코드", "발주명", "단위", "입고상태", "발주자", "비고", "등록시각"]:
        out[c] = out[c].fillna("").astype(str).str.strip()
    for c in ["발주수량", "예상단가", "예상금액", "실입고수량", "실제단가"]:
        out[c] = out[c].apply(clean_int)
    out = out[out["발주명"] != ""].reset_index(drop=True)
    return out


def _clean_qty(val):
    fv = clean_float(val)
    if abs(fv - round(fv)) < 1e-6:
        return int(round(fv))
    return round(fv, 2)


def _normalize_ledger_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=LEDGER_HEADERS)
    out = df.copy()
    for c in LEDGER_HEADERS:
        if c not in out.columns:
            out[c] = ""
    out = out[LEDGER_HEADERS].copy()
    for c in ["정산월", "거래처", "매입일자", "전표번호", "구분", "원장품목명", "규격", "품목코드"]:
        out[c] = out[c].fillna("").astype(str).str.strip().replace({"nan": "", "None": ""})
    out["수량"] = out["수량"].apply(_clean_qty)
    for c in ["단가", "금액"]:
        out[c] = out[c].apply(clean_int)
    out = out[out["매입일자"] != ""].reset_index(drop=True)
    return out


# =========================================================================
# 3. 날짜 · 자동 발주 추천 · 문자 생성 유틸
# =========================================================================
def kst_today() -> datetime.date:
    return datetime.datetime.now(KST).date()


def kst_now_str() -> str:
    return datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


def get_next_delivery_date(order_date: datetime.date | None = None) -> datetime.date:
    """해담썬은 월~토 배송(일요일 휴무)이므로 토요일 발주 시 월요일로 자동 지정."""
    base = order_date or kst_today()
    nxt = base + datetime.timedelta(days=1)
    if nxt.weekday() == 6:  # Sunday -> Monday
        nxt = nxt + datetime.timedelta(days=1)
    return nxt


def format_kor_date(d: datetime.date) -> str:
    return f"{d.month}/{d.day}({KOR_DOW[d.weekday()]})"


def compute_reorder_recommendations(
    master_df: pd.DataFrame,
    orders_df: pd.DataFrame,
    today: datetime.date | None = None,
) -> pd.DataFrame:
    """
    마스터의 평균주기일 + 최근발주일(및 최신 발주내역)을 종합해
    '오늘 시킬 때 된 품목' 긴급도(경과일 / 평균주기일)를 계산합니다.
    """
    ref_day = today or kst_today()
    if master_df is None or master_df.empty:
        return pd.DataFrame()

    df = master_df[master_df["사용여부"] == True].copy()
    if df.empty:
        return df

    # 발주내역의 최근 발주일/입고예정일 반영
    latest_order_by_code = {}
    if orders_df is not None and not orders_df.empty:
        valid_o = orders_df[orders_df["입고상태"] != "미입고"].copy()
        for _, r in valid_o.iterrows():
            code = str(r.get("품목코드", "")).strip()
            dt_s = str(r.get("입고예정일") or r.get("발주일") or "").strip()
            if code and re.match(r"^\d{4}-\d{2}-\d{2}$", dt_s):
                if dt_s > latest_order_by_code.get(code, ""):
                    latest_order_by_code[code] = dt_s

    elapsed_list = []
    ratio_list = []
    badge_list = []
    eff_last_list = []
    is_due_list = []

    for _, r in df.iterrows():
        code = str(r["품목코드"]).strip()
        m_last = str(r["최근발주일"]).strip()
        o_last = latest_order_by_code.get(code, "")
        eff_last = max(m_last, o_last) if (m_last or o_last) else ""
        eff_last_list.append(eff_last)

        cyc = float(r["평균주기일"] or 0.0)
        freq = int(r["연간발주횟수"] or 0)
        if eff_last and re.match(r"^\d{4}-\d{2}-\d{2}$", eff_last):
            try:
                last_dt = datetime.date.fromisoformat(eff_last)
                elapsed = (ref_day - last_dt).days
            except Exception:
                elapsed = 0
        else:
            elapsed = 0

        elapsed_list.append(elapsed)
        ratio = round(elapsed / cyc, 2) if cyc > 0 else 0.0
        ratio_list.append(ratio)

        # 정기 품목(연 5회 이상) 중에서 주기 도달 시 추천 배지 부여
        if freq >= 5 and cyc > 0 and elapsed >= 1:
            if ratio >= 1.0:
                badge_list.append("추천")
                is_due_list.append(True)
            elif ratio >= 0.8:
                badge_list.append("곧필요")
                is_due_list.append(True)
            else:
                badge_list.append("")
                is_due_list.append(False)
        else:
            badge_list.append("")
            is_due_list.append(False)

    df["실제최근일"] = eff_last_list
    df["경과일"] = elapsed_list
    df["주기비율"] = ratio_list
    df["추천상태"] = badge_list
    df["추천여부"] = is_due_list

    # 정렬: 추천(긴급도 높은 순) -> 연간발주횟수 많은 순
    df = df.sort_values(
        by=["추천여부", "연간발주횟수", "주기비율"],
        ascending=[False, False, False],
    ).reset_index(drop=True)
    return df


def build_order_sms_text(
    cart_items: list[dict],
    delivery_date: datetime.date,
    store_title: str = "분당그릴",
    note: str = "",
) -> str:
    """해담썬 발주 문자 포맷 생성 (화이트보드 실사용 명칭/단위 그대로)."""
    header = f"[{store_title} 식자재 발주] {format_kor_date(delivery_date)} 입고"
    lines = [header]
    for it in cart_items:
        qty = clean_int(it.get("qty", 0))
        if qty <= 0:
            continue
        name = str(it.get("name", "")).strip()
        unit = str(it.get("unit", "")).strip()
        extra = str(it.get("memo", "")).strip()
        if extra:
            lines.append(f"- {name} {qty}{unit} ({extra})")
        else:
            lines.append(f"- {name} {qty}{unit}")
    if note and note.strip():
        lines.append(f"※ {note.strip()}")
    return "\n".join(lines)


def build_sms_links(phone: str, body: str) -> tuple[str, str]:
    """iOS(아이폰) 및 Android(갤럭시) 문자앱 바로 열기 딥링크 반환."""
    digits = re.sub(r"[^0-9]", "", str(phone or DEFAULT_SUPPLIER_PHONE))
    encoded = quote(body or "", safe="")
    ios_url = f"sms:{digits}&body={encoded}"
    android_url = f"sms:{digits}?body={encoded}"
    return ios_url, android_url


# =========================================================================
# 4. 해담썬 거래원장 PDF 100% 정밀 파서 & 단가감시 · 발주대조 엔진
# =========================================================================
def _pdf_col_of(x: float) -> str:
    if x < 80: return "date"
    if x < 112: return "cls"
    if x < 145: return "no"
    if x < 196: return "gubun"
    if x < 282: return "name"
    if x < 335: return "unit"
    if x < 378: return "qty"
    if x < 414: return "svc"
    if x < 464: return "price"
    if x < 516: return "amt"
    if x < 565: return "vat"
    if x < 614: return "paid"
    if x < 659: return "disc"
    if x < 717: return "bal"
    return "memo"


def _join_col_text(frags: list[tuple[float, float, str]]) -> str:
    if not frags:
        return ""
    lines = []
    for x, y, t in sorted(frags, key=lambda it: (-round(it[1], 1), it[0])):
        if not lines or abs(lines[-1][0] - y) > 2.5:
            lines.append([y, [(x, t)]])
        else:
            lines[-1][1].append((x, t))
    out_lines = []
    for _, line_frags in lines:
        line_frags.sort(key=lambda it: it[0])
        out_lines.append("".join(t for _, t in line_frags))
    return re.sub(r"\s+", " ", "".join(out_lines)).strip()


def _parse_pdf_int(frags: list[tuple[float, float, str]]) -> int:
    s = "".join(t for _, _, t in sorted(frags, key=lambda it: (-round(it[1], 1), it[0])))
    s = s.replace(",", "").replace(" ", "").strip()
    if not s or not re.match(r"^-?\d+(?:\.\d+)?$", s):
        return 0
    return int(round(float(s)))


def _parse_pdf_qty(frags: list[tuple[float, float, str]]):
    s = "".join(t for _, _, t in sorted(frags, key=lambda it: (-round(it[1], 1), it[0])))
    s = s.replace(",", "").replace(" ", "").strip()
    if not s or not re.match(r"^-?\d+(?:\.\d+)?$", s):
        return 0
    fv = float(s)
    return int(round(fv)) if abs(fv - round(fv)) < 1e-6 else round(fv, 2)


def parse_haedamsun_pdf(pdf_bytes: bytes, supplier: str = DEFAULT_SUPPLIER) -> dict:
    """
    해담썬(Microsoft Reporting Services 양식) '기간별매출처원장' PDF를
    수량·금액·수금·월계·누계 1원 오차 없이 파싱합니다.
    """
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("PDF 파싱을 위해 pypdf 패키지가 필요합니다. (pip install pypdf)") from exc

    reader = PdfReader(io.BytesIO(pdf_bytes))
    all_rows = []
    payments = []
    monthly_pdf = {}
    grand_pdf = None
    cur_date = ""
    last_kind = ""

    for pno, page in enumerate(reader.pages, start=1):
        frags = []

        def visitor(text, cm, tm, font_dict, font_size):
            t = (text or "").replace("\r", "").replace("\n", "")
            if not t.strip():
                return
            frags.append((tm[4], tm[5], t))

        page.extract_text(visitor_text=visitor)

        hdr_y = None
        for x, y, t in frags:
            if t.strip() == "상품명" and 190 <= x <= 260:
                hdr_y = y
                break
        if hdr_y is None:
            continue

        footer_ys = [y for x, y, t in frags if "출력일시" in t or "검색기간" in t]
        min_body_y = max([y for y in footer_ys if y < hdr_y], default=0) + 5
        body = [(x, y, t) for x, y, t in frags if min_body_y < y < hdr_y - 3]

        anchors = []
        for x, y, t in body:
            ts = t.strip()
            if 80 <= x < 112 and ts in ("매출", "수금", "일계", "월계", "누계"):
                anchors.append((y, ts))
            elif x < 80 and ts in ("전잔고", "일계", "월계", "누계"):
                anchors.append((y, ts))

        anchors.sort(key=lambda a: -a[0])
        dedup_anchors = []
        for y, t in anchors:
            if not dedup_anchors or abs(dedup_anchors[-1][0] - y) > 4.0:
                dedup_anchors.append((y, t))

        # 이전 페이지 마지막 행의 상품명이 다음 페이지 상단으로 줄바꿈된 경우 이어붙이기
        if dedup_anchors and all_rows and last_kind == "매출":
            top_spill = [(x, y, t) for x, y, t in body if y > dedup_anchors[0][0] + 6.0 and 196 <= x < 282]
            if top_spill:
                spill_txt = _join_col_text(top_spill)
                if spill_txt:
                    all_rows[-1]["원장품목명"] = re.sub(
                        r"\s+", " ", f"{all_rows[-1]['원장품목명']} {spill_txt}"
                    ).strip()

        for idx, (ay, akind) in enumerate(dedup_anchors):
            y_top = ay + 6.0
            y_bot = (dedup_anchors[idx + 1][0] + 4.0) if idx + 1 < len(dedup_anchors) else min_body_y
            row_frags = [(x, y, t) for x, y, t in body if y_bot < y <= y_top]

            cols = defaultdict(list)
            for x, y, t in row_frags:
                cols[_pdf_col_of(x)].append((x, y, t))

            d_str = _join_col_text(cols["date"])
            if re.match(r"^\d{4}-\d{2}-\d{2}$", d_str):
                cur_date = d_str

            last_kind = akind
            if akind == "매출":
                all_rows.append({
                    "정산월": cur_date[:7],
                    "거래처": supplier,
                    "매입일자": cur_date,
                    "전표번호": _join_col_text(cols["no"]),
                    "구분": _join_col_text(cols["gubun"]),
                    "원장품목명": _join_col_text(cols["name"]),
                    "규격": _join_col_text(cols["unit"]),
                    "수량": _parse_pdf_qty(cols["qty"]),
                    "단가": _parse_pdf_int(cols["price"]),
                    "금액": _parse_pdf_int(cols["amt"]),
                    "품목코드": "",
                })
            elif akind == "수금":
                payments.append({
                    "일자": cur_date,
                    "정산월": cur_date[:7],
                    "구분": _join_col_text(cols["gubun"]),
                    "수금액": _parse_pdf_int(cols["paid"]),
                    "할인액": _parse_pdf_int(cols["disc"]),
                    "잔고": _parse_pdf_int(cols["bal"]),
                })
            elif akind == "월계":
                ym = cur_date[:7]
                monthly_pdf[ym] = {
                    "qty": _parse_pdf_int(cols["qty"]),
                    "amt": _parse_pdf_int(cols["amt"]),
                    "paid": _parse_pdf_int(cols["paid"]),
                    "bal": _parse_pdf_int(cols["bal"]),
                }
            elif akind == "누계":
                grand_pdf = {
                    "qty": _parse_pdf_int(cols["qty"]),
                    "amt": _parse_pdf_int(cols["amt"]),
                    "paid": _parse_pdf_int(cols["paid"]),
                    "disc": _parse_pdf_int(cols["disc"]),
                    "bal": _parse_pdf_int(cols["bal"]),
                }

    items_df = _normalize_ledger_df(pd.DataFrame(all_rows))
    parsed_qty = int(items_df["수량"].sum()) if not items_df.empty else 0
    parsed_amt = int(items_df["금액"].sum()) if not items_df.empty else 0

    qty_diff = (parsed_qty - grand_pdf["qty"]) if grand_pdf else 0
    amt_diff = (parsed_amt - grand_pdf["amt"]) if grand_pdf else 0
    verified = (grand_pdf is not None) and (qty_diff == 0) and (amt_diff == 0)

    # 월별 집계표
    m_rows = []
    if not items_df.empty:
        for ym, grp in items_df.groupby("정산월"):
            p_m = monthly_pdf.get(ym, {})
            q_sum = int(grp["수량"].sum())
            a_sum = int(grp["금액"].sum())
            m_ok = (not p_m) or (q_sum == p_m.get("qty") and a_sum == p_m.get("amt"))
            m_rows.append({
                "정산월": ym,
                "배송일수": int(grp["매입일자"].nunique()),
                "품목건수": int(len(grp)),
                "총수량": q_sum,
                "매입액": a_sum,
                "검증": "일치" if m_ok else "확인",
            })

    dates = sorted(items_df["매입일자"].unique().tolist()) if not items_df.empty else []
    return {
        "page_count": len(reader.pages),
        "items_df": items_df,
        "payments": payments,
        "monthly_df": pd.DataFrame(m_rows),
        "grand_pdf": grand_pdf or {},
        "parsed_qty": parsed_qty,
        "parsed_amt": parsed_amt,
        "qty_diff": qty_diff,
        "amt_diff": amt_diff,
        "verified": verified,
        "period_start": dates[0] if dates else "",
        "period_end": dates[-1] if dates else "",
    }


def _norm_key(s: str) -> str:
    return re.sub(r"\s+", "", str(s or "").strip().lower())


def match_ledger_to_master(ledger_df: pd.DataFrame, master_df: pd.DataFrame) -> pd.DataFrame:
    """원장 품목명을 마스터 품목코드/발주명에 자동 매핑합니다."""
    if ledger_df is None or ledger_df.empty:
        return pd.DataFrame(columns=LEDGER_HEADERS + ["발주명", "카테고리"])

    out = ledger_df.copy()
    exact_map = {}
    norm_map = {}
    code_to_info = {}

    if master_df is not None and not master_df.empty:
        for _, r in master_df.iterrows():
            code = str(r["품목코드"]).strip()
            kname = str(r["발주명"]).strip()
            cat = str(r["카테고리"]).strip()
            code_to_info[code] = (kname, cat)
            aliases = [a.strip() for a in str(r.get("원장품목명", "")).split("|") if a.strip()]
            for al in aliases:
                exact_map[al] = code
                norm_map[_norm_key(al)] = code
            if kname:
                norm_map.setdefault(_norm_key(kname), code)

    codes = []
    knames = []
    cats = []
    for _, r in out.iterrows():
        erp = str(r.get("원장품목명", "")).strip()
        existing_code = str(r.get("품목코드", "")).strip()
        code = exact_map.get(erp) or norm_map.get(_norm_key(erp)) or existing_code
        if not code:
            # 짧은 별칭 부분 매칭 (신중하게 3글자 이상만)
            nk = _norm_key(erp)
            for al_norm, c in norm_map.items():
                if len(al_norm) >= 4 and (al_norm in nk or nk in al_norm):
                    code = c
                    break
        codes.append(code or "")
        info = code_to_info.get(code, ("(미등록)", "기타"))
        knames.append(info[0])
        cats.append(info[1])

    out["품목코드"] = codes
    out["발주명"] = knames
    out["카테고리"] = cats
    return out


def detect_price_changes(
    ledger_df: pd.DataFrame,
    master_df: pd.DataFrame,
    min_pct: float = 3.0,
) -> pd.DataFrame:
    """
    원장 내 단가 변동(초기/직전 대비 최근 단가 인상·인하) 품목을 추출합니다.
    """
    if ledger_df is None or ledger_df.empty:
        return pd.DataFrame()

    matched = match_ledger_to_master(ledger_df, master_df)
    pos = matched[(matched["수량"] > 0) & (matched["단가"] > 0)].copy()
    if pos.empty:
        return pd.DataFrame()

    pos = pos.sort_values(["매입일자", "전표번호"])
    alerts = []

    # 동일 원장품목명 단위로 비교 (규격 변경으로 인한 오탐 최소화)
    for erp_name, grp in pos.groupby("원장품목명"):
        prices = grp["단가"].tolist()
        dates = grp["매입일자"].tolist()
        if len(prices) < 2:
            continue
        first_p = int(prices[0])
        last_p = int(prices[-1])
        # 직전 다른 단가
        prev_p = first_p
        prev_d = dates[0]
        for idx in range(len(prices) - 2, -1, -1):
            if prices[idx] != last_p:
                prev_p = int(prices[idx])
                prev_d = dates[idx]
                break

        if prev_p <= 0 or last_p == prev_p:
            continue

        pct_vs_prev = round((last_p - prev_p) / prev_p * 100.0, 1)
        pct_vs_first = round((last_p - first_p) / first_p * 100.0, 1) if first_p > 0 else 0.0
        if abs(pct_vs_prev) < min_pct and abs(pct_vs_first) < min_pct:
            continue

        kname = str(grp["발주명"].iloc[-1])
        cat = str(grp["카테고리"].iloc[-1])
        alerts.append({
            "상태": "인상" if last_p > prev_p else "인하",
            "발주명": kname if kname != "(미등록)" else erp_name[:22],
            "카테고리": cat,
            "원장품목명": erp_name,
            "직전단가": prev_p,
            "직전일자": prev_d,
            "최근단가": last_p,
            "최근일자": dates[-1],
            "변동액": last_p - prev_p,
            "변동률(%)": pct_vs_prev,
            "발주횟수": int(grp["매입일자"].nunique()),
            "누적매입액": int(grp["금액"].sum()),
        })

    if not alerts:
        return pd.DataFrame()

    res = pd.DataFrame(alerts)
    res = res.sort_values(by=["변동률(%)", "누적매입액"], ascending=[False, False]).reset_index(drop=True)
    return res


def reconcile_orders_with_ledger(
    orders_df: pd.DataFrame,
    ledger_df: pd.DataFrame,
    master_df: pd.DataFrame,
) -> dict:
    """
    매장 발주/입고 기록과 해담썬 원장 PDF 청구 내역을 날짜·품목코드 기준으로 교차 대조합니다.
    """
    if orders_df is None or orders_df.empty or ledger_df is None or ledger_df.empty:
        return {"has_overlap": False, "rows": pd.DataFrame(), "summary": {}}

    matched_l = match_ledger_to_master(ledger_df, master_df)
    l_dates = sorted(matched_l["매입일자"].unique().tolist())
    o_dates = sorted(orders_df["입고예정일"].unique().tolist())
    if not l_dates or not o_dates:
        return {"has_overlap": False, "rows": pd.DataFrame(), "summary": {}}

    overlap_start = max(l_dates[0], o_dates[0])
    overlap_end = min(l_dates[-1], o_dates[-1])
    if overlap_start > overlap_end:
        return {"has_overlap": False, "rows": pd.DataFrame(), "summary": {}}

    sub_o = orders_df[(orders_df["입고예정일"] >= overlap_start) & (orders_df["입고예정일"] <= overlap_end)].copy()
    sub_l = matched_l[(matched_l["매입일자"] >= overlap_start) & (matched_l["매입일자"] <= overlap_end)].copy()
    if sub_o.empty and sub_l.empty:
        return {"has_overlap": False, "rows": pd.DataFrame(), "summary": {}}

    # (일자, 품목코드 또는 발주명) 기준 집계
    o_agg = defaultdict(lambda: {"name": "", "order_qty": 0, "recv_qty": 0, "exp_amt": 0, "status": set()})
    for _, r in sub_o.iterrows():
        key = (r["입고예정일"], r["품목코드"] or r["발주명"])
        o_agg[key]["name"] = r["발주명"]
        o_agg[key]["order_qty"] += int(r["발주수량"])
        st_v = str(r["입고상태"])
        rq = int(r["실입고수량"]) if st_v in ("입고완료", "수량차이", "미입고", "반품") else int(r["발주수량"])
        o_agg[key]["recv_qty"] += rq
        o_agg[key]["exp_amt"] += int(r["예상금액"])
        o_agg[key]["status"].add(st_v)

    l_agg = defaultdict(lambda: {"name": "", "bill_qty": 0, "bill_amt": 0})
    for _, r in sub_l.iterrows():
        key = (r["매입일자"], r["품목코드"] or r["원장품목명"])
        l_agg[key]["name"] = r["발주명"] if r["발주명"] != "(미등록)" else r["원장품목명"]
        l_agg[key]["bill_qty"] += int(r["수량"])
        l_agg[key]["bill_amt"] += int(r["금액"])

    all_keys = sorted(set(o_agg.keys()) | set(l_agg.keys()), reverse=True)
    comp_rows = []
    ok_cnt = 0
    diff_cnt = 0
    for dt_s, code in all_keys:
        ov = o_agg.get((dt_s, code))
        lv = l_agg.get((dt_s, code))
        name = (ov["name"] if ov else "") or (lv["name"] if lv else code)
        o_qty = ov["order_qty"] if ov else 0
        r_qty = ov["recv_qty"] if ov else 0
        b_qty = lv["bill_qty"] if lv else 0
        e_amt = ov["exp_amt"] if ov else 0
        b_amt = lv["bill_amt"] if lv else 0

        if ov and lv:
            if b_qty == r_qty:
                verdict = "일치"
                ok_cnt += 1
            else:
                verdict = "수량불일치"
                diff_cnt += 1
        elif lv and not ov:
            verdict = "미발주 청구"
            diff_cnt += 1
        else:
            verdict = "원장 미청구"
            diff_cnt += 1

        comp_rows.append({
            "일자": dt_s,
            "판정": verdict,
            "품목명": name,
            "발주수량": o_qty,
            "실입고수량": r_qty,
            "원장청구수량": b_qty,
            "예상금액": e_amt,
            "원장청구액": b_amt,
            "차액": b_amt - e_amt,
        })

    comp_df = pd.DataFrame(comp_rows)
    return {
        "has_overlap": True,
        "period": f"{overlap_start} ~ {overlap_end}",
        "rows": comp_df,
        "summary": {
            "ok_cnt": ok_cnt,
            "diff_cnt": diff_cnt,
            "total_expected": int(comp_df["예상금액"].sum()),
            "total_billed": int(comp_df["원장청구액"].sum()),
        },
    }


# =========================================================================
# 5. 구글 시트 CRUD (캐싱 + 자동 탭 생성 + 마스터 시드)
# =========================================================================
def _ensure_tab(ss, tab_name: str, headers: list[str], rows: int = 2000):
    try:
        ws = ss.worksheet(tab_name)
    except Exception:
        ws = ss.add_worksheet(title=tab_name, rows=rows, cols=max(len(headers) + 2, 16))
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
    return ws


def _safe_write_ws_rows(ws, rows: list[list], min_cols: int = 1):
    """ws.clear() 선행 삭제 없이 A1 덮어쓰기 후 하단 잔여 행만 안전하게 비웁니다."""
    prev_len = 0
    prev_cols = 0
    try:
        old_vals = ws.get_all_values()
        prev_len = len(old_vals)
        prev_cols = max([len(r) for r in old_vals], default=0)
    except Exception:
        prev_len = 0
    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    new_len = len(rows)
    col_cnt = max([min_cols] + [len(r) for r in rows]) if rows else min_cols
    if prev_len > new_len:
        end_col = col_index_to_letter(max(col_cnt, prev_cols))
        ws.batch_clear([f"A{new_len + 1}:{end_col}{prev_len}"])


@st.cache_data(ttl=120, show_spinner=False)
def _load_ingredients_bundle_cached(db_id: str, cache_ver: int = 0) -> dict:
    _ = cache_ver
    ss = get_cached_spreadsheet(db_id)
    title_map = {ws.title.strip(): ws.title for ws in ss.worksheets()}
    target_defs = [
        (TAB_ING_MASTER, MASTER_HEADERS, "master"),
        (TAB_ING_ORDERS, ORDER_HEADERS, "orders"),
        (TAB_ING_LEDGER, LEDGER_HEADERS, "ledger"),
    ]
    ranges = []
    present = []
    for t_nm, hdrs, key in target_defs:
        if t_nm in title_map:
            ranges.append(f"'{title_map[t_nm]}'!A:Z")
            present.append((t_nm, hdrs, key))
        else:
            _ensure_tab(ss, t_nm, hdrs)

    raw_map = {}
    if ranges:
        res = ss.values_batch_get(ranges)
        for (_, hdrs, key), vr in zip(present, res.get("valueRanges", [])):
            vals = vr.get("values", [])
            if len(vals) > 1:
                hdr = vals[0]
                w = len(hdr)
                padded = [r + [""] * (w - len(r)) if len(r) < w else r[:w] for r in vals[1:]]
                raw_map[key] = pd.DataFrame(padded, columns=hdr)

    df_master = _normalize_master_df(raw_map.get("master", pd.DataFrame(columns=MASTER_HEADERS)))
    if df_master.empty:
        df_master = get_default_master_df()
        try:
            _write_master_raw(ss, df_master)
        except Exception:
            pass

    df_orders = _normalize_orders_df(raw_map.get("orders", pd.DataFrame(columns=ORDER_HEADERS)))
    df_ledger = _normalize_ledger_df(raw_map.get("ledger", pd.DataFrame(columns=LEDGER_HEADERS)))
    return {
        "master": df_master,
        "orders": df_orders,
        "ledger": df_ledger,
    }


def load_ingredients_bundle(db_id: str) -> dict:
    """식자재 마스터 · 발주내역 · 원장히스토리 3개 탭을 1회 배치 호출로 로드합니다."""
    if not db_id:
        return {
            "master": get_default_master_df(),
            "orders": pd.DataFrame(columns=ORDER_HEADERS),
            "ledger": pd.DataFrame(columns=LEDGER_HEADERS),
        }
    return _load_ingredients_bundle_cached(db_id, cache_ver=get_db_cache_version(db_id))


load_ingredients_bundle.clear = _load_ingredients_bundle_cached.clear


def _write_master_raw(ss, df_master: pd.DataFrame):
    ws = _ensure_tab(ss, TAB_ING_MASTER, MASTER_HEADERS, rows=max(len(df_master) + 50, 300))
    norm = _normalize_master_df(df_master)
    rows = [MASTER_HEADERS]
    for _, r in norm.iterrows():
        rows.append([
            str(r["거래처"]),
            str(r["품목코드"]),
            str(r["발주명"]),
            str(r["발주단위"]),
            str(r["카테고리"]),
            int(r["기본수량"]),
            float(r["평균주기일"]),
            int(r["최근단가"]),
            int(r["직전단가"]),
            str(r["최근발주일"]),
            str(r["원장품목명"]),
            int(r["연간발주횟수"]),
            str(r["메모"]),
            "TRUE" if bool(r["사용여부"]) else "FALSE",
        ])
    _safe_write_ws_rows(ws, rows, min_cols=len(MASTER_HEADERS))


def save_master_df(db_id: str, df_master: pd.DataFrame):
    ss = get_cached_spreadsheet(db_id)
    _write_master_raw(ss, df_master)
    _load_ingredients_bundle_cached.clear()
    bump_db_cache_version(db_id)


def append_order_rows(
    db_id: str,
    cart_items: list[dict],
    order_date: datetime.date,
    delivery_date: datetime.date,
    ordered_by: str = "점장",
    supplier: str = DEFAULT_SUPPLIER,
    note: str = "",
    master_df: pd.DataFrame | None = None,
) -> tuple[str, int]:
    """
    발주 품목 리스트를 식자재_발주내역 시트에 저장하고,
    마스터의 최근발주일을 입고예정일 기준으로 자동 갱신합니다.
    """
    ss = get_cached_spreadsheet(db_id)
    ws = _ensure_tab(ss, TAB_ING_ORDERS, ORDER_HEADERS, rows=3000)

    now_ts = kst_now_str()
    o_str = order_date.isoformat()
    d_str = delivery_date.isoformat()
    order_id = f"ORD-{order_date.strftime('%Y%m%d')}-{datetime.datetime.now(KST).strftime('%H%M%S')}"

    rows_to_append = []
    updated_codes = set()
    total_exp = 0

    for it in cart_items:
        qty = clean_int(it.get("qty", 0))
        if qty <= 0:
            continue
        code = str(it.get("code", "")).strip()
        name = str(it.get("name", "")).strip()
        unit = str(it.get("unit", "")).strip()
        price = clean_int(it.get("price", 0))
        amt = qty * price
        total_exp += amt
        item_memo = str(it.get("memo", "")).strip()
        full_memo = " / ".join([x for x in [item_memo, note.strip()] if x])
        rows_to_append.append([
            order_id,
            o_str,
            d_str,
            supplier,
            code,
            name,
            qty,
            unit,
            price,
            amt,
            "발주완료",
            qty,  # 기본 실입고수량 = 발주수량 (입고검수 시 수정)
            0,
            ordered_by,
            full_memo,
            now_ts,
        ])
        if code:
            updated_codes.add(code)

    if rows_to_append:
        ws.append_rows(rows_to_append, value_input_option="RAW")

    # 마스터의 최근발주일 업데이트 (다음날 스마트 추천에서 중복 추천 방지)
    if updated_codes and master_df is not None and not master_df.empty:
        m_copy = master_df.copy()
        changed = False
        for idx, r in m_copy.iterrows():
            if str(r["품목코드"]).strip() in updated_codes:
                if d_str > str(r["최근발주일"]).strip():
                    m_copy.at[idx, "최근발주일"] = d_str
                    changed = True
        if changed:
            _write_master_raw(ss, m_copy)

    load_ingredients_bundle.clear()
    bump_db_cache_version(db_id)
    return order_id, total_exp


def update_order_receiving(db_id: str, edited_orders_df: pd.DataFrame):
    """입고 검수 결과(입고상태 · 실입고수량 · 비고)를 식자재_발주내역 시트에 안전하게 반영합니다."""
    ss = get_cached_spreadsheet(db_id)
    ws = _ensure_tab(ss, TAB_ING_ORDERS, ORDER_HEADERS, rows=3000)

    norm = _normalize_orders_df(edited_orders_df)
    rows = [ORDER_HEADERS]
    for _, r in norm.iterrows():
        rows.append([
            str(r["발주ID"]),
            str(r["발주일"]),
            str(r["입고예정일"]),
            str(r["거래처"]),
            str(r["품목코드"]),
            str(r["발주명"]),
            int(r["발주수량"]),
            str(r["단위"]),
            int(r["예상단가"]),
            int(r["예상금액"]),
            str(r["입고상태"]),
            int(r["실입고수량"]),
            int(r["실제단가"]),
            str(r["발주자"]),
            str(r["비고"]),
            str(r["등록시각"]),
        ])
    _safe_write_ws_rows(ws, rows, min_cols=len(ORDER_HEADERS))
    load_ingredients_bundle.clear()
    bump_db_cache_version(db_id)


def delete_order_rows(
    db_id: str,
    keep_orders_df: pd.DataFrame,
    deleted_codes: set[str] | list[str] | None = None,
    master_df: pd.DataFrame | None = None,
    ledger_df: pd.DataFrame | None = None,
):
    """
    식자재_발주내역에서 선택한 행을 삭제하고, 삭제된 품목의 마스터 최근발주일을
    남은 발주내역 및 원장히스토리 기준으로 정확히 복원합니다.
    """
    update_order_receiving(db_id, keep_orders_df)

    codes = {str(c).strip() for c in (deleted_codes or []) if str(c).strip()}
    if not codes or master_df is None or master_df.empty:
        return

    norm_keep = _normalize_orders_df(keep_orders_df)
    m_copy = master_df.copy()
    changed = False

    for idx, r in m_copy.iterrows():
        cd = str(r["품목코드"]).strip()
        if cd not in codes:
            continue
        candidates = []
        if not norm_keep.empty:
            sub_o = norm_keep[(norm_keep["품목코드"] == cd) & (norm_keep["입고상태"] != "미입고")]
            if not sub_o.empty:
                candidates.extend(sub_o["입고예정일"].dropna().astype(str).tolist())
        if ledger_df is not None and not ledger_df.empty:
            sub_l = ledger_df[(ledger_df["품목코드"] == cd) & (ledger_df["수량"] > 0)]
            if not sub_l.empty:
                candidates.extend(sub_l["매입일자"].dropna().astype(str).tolist())
        valid_dates = [d for d in candidates if re.match(r"^\d{4}-\d{2}-\d{2}$", d)]
        restored = max(valid_dates) if valid_dates else ""
        if restored != str(r["최근발주일"]).strip():
            m_copy.at[idx, "최근발주일"] = restored
            changed = True

    if changed:
        ss = get_cached_spreadsheet(db_id)
        _write_master_raw(ss, m_copy)
        load_ingredients_bundle.clear()
        bump_db_cache_version(db_id)


def upsert_ledger_rows(
    db_id: str,
    new_ledger_df: pd.DataFrame,
    master_df: pd.DataFrame,
    supplier: str = DEFAULT_SUPPLIER,
) -> dict:
    """
    업로드된 원장 PDF 기간([min_date, max_date]) 데이터를 중복 없이 안전 교체 저장하고,
    식자재_품목마스터의 최근단가 · 직전단가 · 최근발주일 · 평균주기일 · 연간발주횟수를 자동 갱신합니다.
    """
    if new_ledger_df is None or new_ledger_df.empty:
        return {"saved_rows": 0, "updated_skus": 0}

    ss = get_cached_spreadsheet(db_id)

    matched_new = match_ledger_to_master(new_ledger_df, master_df)
    new_clean = _normalize_ledger_df(matched_new[LEDGER_HEADERS])
    min_d = new_clean["매입일자"].min()
    max_d = new_clean["매입일자"].max()
    sup_aliases = {"해담썬", "식자재"} if supplier in ("해담썬", "식자재") else {supplier}

    ws = _ensure_tab(ss, TAB_ING_LEDGER, LEDGER_HEADERS, rows=max(len(new_clean) + 1000, 4000))
    existing_vals = ws.get_all_values()
    if len(existing_vals) > 1:
        hdr = existing_vals[0]
        w = len(hdr)
        padded = [r + [""] * (w - len(r)) if len(r) < w else r[:w] for r in existing_vals[1:]]
        old_df = _normalize_ledger_df(pd.DataFrame(padded, columns=hdr))
        keep_old = old_df[
            ~(old_df["거래처"].isin(sup_aliases) & (old_df["매입일자"] >= min_d) & (old_df["매입일자"] <= max_d))
        ]
        merged_df = pd.concat([keep_old, new_clean], ignore_index=True)
    else:
        merged_df = new_clean

    merged_df = merged_df.sort_values(["매입일자", "전표번호"]).reset_index(drop=True)

    # 시트 용량 확보 후 선행 clear 없이 안전 저장
    if ws.row_count < len(merged_df) + 20:
        ws.resize(rows=len(merged_df) + 200, cols=len(LEDGER_HEADERS) + 2)

    rows = [LEDGER_HEADERS]
    for _, r in merged_df.iterrows():
        q_v = _clean_qty(r["수량"])
        rows.append([
            str(r["정산월"]),
            str(r["거래처"]),
            str(r["매입일자"]),
            str(r["전표번호"]),
            str(r["구분"]),
            str(r["원장품목명"]),
            str(r["규격"]),
            q_v,
            int(r["단가"]),
            int(r["금액"]),
            str(r["품목코드"]),
        ])
    _safe_write_ws_rows(ws, rows, min_cols=len(LEDGER_HEADERS))

    # 전체 원장 누적 일수 확인 (1개월 PDF 업로드 시 1년 기준 연간발주횟수가 1달치로 축소되지 않도록 보호)
    span_days = 0
    try:
        all_valid_dates = [d for d in merged_df["매입일자"].astype(str).tolist() if re.match(r"^\d{4}-\d{2}-\d{2}$", d)]
        if len(all_valid_dates) >= 2:
            span_days = (
                datetime.date.fromisoformat(max(all_valid_dates)) - datetime.date.fromisoformat(min(all_valid_dates))
            ).days
    except Exception:
        span_days = 0
    is_full_year_span = span_days >= 300

    # 마스터 단가·주기·최근발주일 자동 동기화
    updated_skus = 0
    if master_df is not None and not master_df.empty:
        m_copy = _normalize_master_df(master_df)
        pos = merged_df[(merged_df["수량"].apply(clean_float) > 0) & (merged_df["품목코드"] != "")].copy()
        if not pos.empty:
            for idx, r in m_copy.iterrows():
                code = str(r["품목코드"]).strip()
                sub = pos[pos["품목코드"] == code].sort_values("매입일자")
                if sub.empty:
                    continue
                dates = sorted(sub["매입일자"].unique().tolist())
                last_d = dates[-1]
                if last_d >= str(r["최근발주일"]).strip():
                    m_copy.at[idx, "최근발주일"] = last_d
                priced = sub[sub["단가"] > 0]
                if not priced.empty:
                    last_p = int(priced["단가"].iloc[-1])
                    prev_p = last_p
                    p_list = priced["단가"].tolist()
                    for pv in reversed(p_list[:-1]):
                        if int(pv) != last_p:
                            prev_p = int(pv)
                            break
                    m_copy.at[idx, "최근단가"] = last_p
                    m_copy.at[idx, "직전단가"] = prev_p
                if len(dates) >= 2 and is_full_year_span:
                    intervals = [
                        (datetime.date.fromisoformat(dates[i]) - datetime.date.fromisoformat(dates[i - 1])).days
                        for i in range(1, len(dates))
                    ]
                    m_copy.at[idx, "평균주기일"] = round(sum(intervals) / len(intervals), 1)
                prev_freq = clean_int(r.get("연간발주횟수", 0))
                m_copy.at[idx, "연간발주횟수"] = len(dates) if is_full_year_span else max(prev_freq, len(dates))
                updated_skus += 1
            _write_master_raw(ss, m_copy)

    load_ingredients_bundle.clear()
    bump_db_cache_version(db_id)
    return {
        "saved_rows": len(new_clean),
        "total_rows": len(merged_df),
        "updated_skus": updated_skus,
    }


def sync_month_to_settlement(db_id: str, ym_yyyy_mm: str, total_amt: int, delivery_days: int) -> str:
    """해담썬 월별 원장 매입액을 월말정산_내역 -> '식자재' 항목에 자동 반영합니다."""
    ym_norm = normalize_ym(ym_yyyy_mm)  # e.g. '2026-12' -> '26.12'
    if not ym_norm:
        raise ValueError(f"정산월 형식을 해석할 수 없습니다: {ym_yyyy_mm}")

    bundle = load_settlement_bundle(db_id)
    df_entries = bundle.get("entries", pd.DataFrame(columns=ENTRIES_HEADERS))
    df_misc = bundle.get("misc", pd.DataFrame(columns=MISC_HEADERS))
    df_meat = bundle.get("meat", pd.DataFrame(columns=MEAT_HEADERS))

    sub_e = df_entries[df_entries["정산월"] == ym_norm].copy() if not df_entries.empty else pd.DataFrame(columns=ENTRIES_HEADERS)
    sub_m = df_misc[df_misc["정산월"] == ym_norm].copy() if not df_misc.empty else pd.DataFrame(columns=MISC_HEADERS)
    sub_k = df_meat[df_meat["정산월"] == ym_norm].copy() if not df_meat.empty else pd.DataFrame(columns=MEAT_HEADERS)

    mask = sub_e["항목명"].astype(str).str.strip() == "식자재" if not sub_e.empty else pd.Series(dtype=bool)
    memo_txt = f"해담썬 원장 자동연동 ({delivery_days}회)"
    if not sub_e.empty and mask.any():
        idx = sub_e[mask].index[0]
        sub_e.at[idx, "금액"] = int(total_amt)
        sub_e.at[idx, "횟수"] = int(delivery_days)
        sub_e.at[idx, "메모"] = memo_txt
    else:
        new_row = pd.DataFrame([{
            "정산월": ym_norm,
            "항목명": "식자재",
            "대분류": "변동매입",
            "결제방식": "말일결제",
            "부분합계그룹": "식자재",
            "금액": int(total_amt),
            "횟수": int(delivery_days),
            "결제완료": False,
            "메모": memo_txt,
        }])
        sub_e = pd.concat([sub_e, new_row], ignore_index=True)

    save_month_settlement(db_id, ym_norm, sub_e, sub_m, sub_k)
    try:
        load_settlement_bundle.clear()
    except Exception:
        pass
    return ym_norm
