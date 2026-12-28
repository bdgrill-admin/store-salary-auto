"""
================================================================================
[파일명] app.py
[역할] 분당그릴 근태 · 급여 · 전자근로계약서 시스템의 메인 진입점 (라우터)
[주요 기능]
  1. 웹 브라우저 탭 제목("분당그릴 근태 · 급여 시스템"), 아이콘("🥩"), 와이드 화면 레이아웃 설정
  2. 접속 URL 주소 파라미터(?contract_id=...) 유무에 따른 화면 자동 분기(Routing):
     - [직원 서명 모드] URL에 'contract_id'가 있으면 -> 다른 관리 메뉴를 아예 로드하지 않고
       오직 '전자 근로계약서(views/contract_sign.py)' 서명 페이지만 단독 실행 (보안 유지)
     - [매장 운영/관리 모드] 일반 접속이면 -> 좌측 메뉴바에
       ① 출퇴근 기록부(views/attendance.py)
       ② 급여 정산(views/payroll.py)
       ③ 직원 관리(views/staff.py) 3개 페이지를 구성하여 실행
================================================================================
"""

import importlib
import os
import sys

import streamlit as st


def _sync_hot_reloaded_modules() -> None:
    """
    Streamlit Cloud에서 git push 직후 페이지(views/*.py)만 재실행되고
    기존 메모리의 공용 유틸 모듈(sys.modules)이 구버전으로 남아 ImportError가 나는 현상을 자동 복구합니다.
    """
    base_dir = os.path.dirname(os.path.abspath(__file__))
    pure_backend_mods = (
        "bot_hub_utils",
        "ui_styles",
        "waiting_utils",
        "waiting_kiosk_component",
        "staff_doc_utils",
        "staff_alimtalk_utils",
        "contract_utils",
        "schedule_utils",
        "schedule_board_component",
        "ingredients_ui",
    )
    for mod_name in pure_backend_mods:
        mod_obj = sys.modules.get(mod_name)
        if mod_obj is None:
            continue
        mod_file = os.path.join(base_dir, f"{mod_name}.py")
        try:
            disk_mtime = os.stat(mod_file).st_mtime_ns
        except OSError:
            continue
        if getattr(mod_obj, "__bdgrill_mtime_ns__", None) != disk_mtime:
            mod_obj = importlib.reload(mod_obj)
            setattr(mod_obj, "__bdgrill_mtime_ns__", disk_mtime)


_sync_hot_reloaded_modules()

st.set_page_config(
    page_title="분당그릴 통합 관리 시스템",
    layout="wide",
    initial_sidebar_state="collapsed",  # 최초 접속 시 좌측 사이드바를 접힌 상태로 시작
)

# ------------------------------------------------------------------------------
# 2. 접속 경로(URL 파라미터)에 따른 페이지 분기 처리
# ------------------------------------------------------------------------------
if "contract_id" in st.query_params:
    # [직원 전용] 매니저가 발급한 계약서 링크(?contract_id=xxxx)로 접속한 경우
    # -> 출퇴근 기록부나 급여 정산 등 매장 내부 메뉴는 원천 차단하고 계약서 화면만 연결
    pg = st.navigation([
        st.Page("views/contract_sign.py", title="▪\u00A0\u00A0전자근로계약서", default=True),
    ])
elif "schedule" in st.query_params:
    # [직원 전용] 주간 스케줄 신청 링크(?schedule=매장명)로 접속한 경우
    # -> 매장 내부 메뉴는 차단하고 본인 희망/휴무 신청 화면만 단독 실행
    pg = st.navigation([
        st.Page("views/schedule_submit.py", title="▪\u00A0\u00A0주간스케줄신청", default=True),
    ])
elif "staff_docs" in st.query_params:
    # [직원 전용] 보건증 · 통장사본 · 신분증 모바일 제출 링크(bdgrill.kr/docs)로 접속한 경우
    pg = st.navigation([
        st.Page("views/staff_docs_upload.py", title="▪\u00A0\u00A0서류·보건증제출", default=True),
    ])
elif "waiting" in st.query_params:
    # [손님 전용] 매장 입구 QR 코드(?waiting=매장명)로 접속한 경우
    # -> 매장 내부 메뉴는 원천 차단하고 모바일 웨이팅 접수·실시간 대기표 화면만 단독 실행
    pg = st.navigation([
        st.Page("views/waiting_public.py", title="분당그릴 웨이팅", default=True),
    ])
elif "waiting_board" in st.query_params:
    # [매장 카운터 태블릿 전용] 실시간 입금·지역화폐 + 웨이팅 호출 통합 보드 (?waiting_board=매장명)
    pg = st.navigation([
        st.Page("views/waiting.py", title="입금 · 웨이팅 보드", default=True),
    ])
elif "waiting_kiosk" in st.query_params:
    # [입구 손님 태블릿 전용] 10.1인치 가로모드 터치 숫자패드 키오스크 (?waiting_kiosk=매장명)
    pg = st.navigation([
        st.Page("views/waiting_kiosk.py", title="분당그릴 웨이팅 키오스크", default=True),
    ])
else:
    # [매장/관리자 전용] 역할별 3개 그룹으로 사이드바 정리
    pg = st.navigation({
        "매장 운영": [
            st.Page("views/attendance.py", title="출퇴근기록부", icon=":material/fact_check:", default=True),
            st.Page("views/waiting.py", title="입금 · 웨이팅관리", icon=":material/storefront:"),
            st.Page("views/schedule.py", title="주간스케줄", icon=":material/calendar_month:"),
            st.Page("views/staff.py", title="직원관리", icon=":material/badge:"),
            st.Page("views/manual.py", title="매니저매뉴얼", icon=":material/menu_book:"),
        ],
        "경영 · 정산": [
            st.Page("views/payroll.py", title="급여정산", icon=":material/payments:"),
            st.Page("views/settlement.py", title="월말정산", icon=":material/account_balance:"),
            st.Page("views/menu_mgmt.py", title="고기 원가 · 로스분석", icon=":material/analytics:"),
        ],
        "홍보 · 시스템": [
            st.Page("views/homepage.py", title="홈페이지 · 차림표", icon=":material/public:"),
            st.Page("views/bot_control.py", title="자동화 봇 관제", icon=":material/smart_toy:"),
            st.Page("views/settings.py", title="환경설정", icon=":material/settings:"),
        ],
    })

# ------------------------------------------------------------------------------
# 3. 선택된 페이지 실행
# ------------------------------------------------------------------------------
pg.run()
