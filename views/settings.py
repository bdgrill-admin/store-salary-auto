"""
================================================================================
[파일명] views/settings.py
[역할] 대표님/관리자 전용 '매장 통합 시스템 환경설정 & 다매장 관리' 페이지
[구성 (5개 독립 섹션 · 섹션별 개별 저장으로 오저장 방지)]
  1. 보안 · 매장 기본 : 비밀번호(마스킹) · 매니저 권한 · 출퇴근/보건증 · 근로계약서 기본값
  2. 급여 · 정산      : 정산 기준일 · 통장 표기 · 세무사 이메일 · 공제율 · 목표 인건비율
  3. 웨이팅 · 입금    : 웨이팅 안내/마감 문구 · 문자 ON/OFF · 발신번호 · 실시간 입금 영업시간
  4. 알림 · 발주 · 소모품 : 텔레그램 분기 · 이메일 웹앱 · 식자재/원장 · 영수증 용지 · 봇 폴링 주기
  5. 다매장 · 연동 점검 : 지점 시트 ID 등록/수정 · 외부 서비스 원클릭 연결 테스트 4종
================================================================================
"""

from __future__ import annotations

import datetime
import json
import re

import requests
import streamlit as st

from store_registry import (
    DEFAULT_CONTRACT_FOLDER_ID,
    bump_db_cache_version,
    get_gspread_client,
    load_all_stores,
    load_store_settings,
    save_all_stores,
    send_telegram_target,
    update_store_setting_keys,
)
from ui_styles import (
    apply_base_theme,
    format_hhmm4,
    format_kr_phone,
    render_auth_gate,
    render_page_header,
    render_section_banner,
)
from waiting_utils import (
    DEFAULT_WAIT_TIME_NOTICE,
    extract_spreadsheet_id,
    sync_waiting_public_mirror,
)
from staff_alimtalk_utils import STAFF_ALIMTALK_TEMPLATE_SPECS

TG_TARGET_OPTIONS = ["대표", "매니저", "모두", "끄기"]
SECTION_OPTIONS = [
    "보안 · 매장 기본",
    "급여 · 정산",
    "웨이팅 · 입금",
    "알림 · 발주 · 소모품",
    "다매장 · 연동 점검",
]


def normalize_tg_target(val: str, default: str = "대표") -> str:
    v = str(val).strip()
    if v.upper() == "FALSE" or v == "끄기":
        return "끄기"
    if v.upper() == "TRUE":
        return default
    if v in ("대표", "대표만"):
        return "대표"
    if v in ("매니저", "매니저만"):
        return "매니저"
    if v in ("모두", "둘 다"):
        return "모두"
    return default


def _save_partial(db_id: str, store_name: str, updates: dict, msg: str) -> None:
    with st.spinner("구글 시트 '환경설정' 탭에 저장 중..."):
        update_store_setting_keys(db_id, updates, store_name=store_name)
        bump_db_cache_version(db_id, clear_settings=True)
        load_all_stores.clear()
    st.session_state["settings_flash"] = msg
    st.rerun()


def _read_current_month_sales(sales_sheet_id: str, target_date: datetime.date) -> int:
    if not sales_sheet_id:
        return 0
    try:
        from settlement_utils import load_sales_map

        ym_key = f"{target_date.year % 100:02d}.{target_date.month:02d}"
        return int(load_sales_map(sales_sheet_id).get(ym_key, 0))
    except Exception:
        return 0


apply_base_theme(max_width=1200)

all_stores_map = load_all_stores(include_inactive=True)
store_names = list(all_stores_map.keys())

selected_store = render_page_header(
    "환경설정",
    store_names,
    store_key="settings_store_sel",
    refresh_key="settings_refresh_btn",
    on_refresh=lambda: (load_all_stores.clear(), load_store_settings.clear()),
    header_key="page_top_hdr_settings",
)

store_cfg = all_stores_map[selected_store]
db_id = store_cfg["db_id"]
current_cfg = load_store_settings(db_id, selected_store)
active_admin_pwd = str(current_cfg.get("admin_password", "0524")).strip()
store_title = str(current_cfg.get("store_title") or selected_store).strip()

if not render_auth_gate(
    store_title=store_title,
    description="매장 환경설정 변경 및 다매장 관리를 위해 관리자 비밀번호를 입력하세요.",
    admin_password=active_admin_pwd,
    form_key=f"settings_auth_form_{selected_store}",
):
    st.stop()

flash_msg = st.session_state.pop("settings_flash", None)
if flash_msg:
    st.success(flash_msg)

st.caption(
    f"현재 선택된 **[{selected_store}]**의 설정은 구글 시트(`환경설정` 탭)에 섹션별로 안전하게 병합 저장되며, 다른 탭의 값과 누적 데이터는 보존됩니다."
)

nav_key = f"settings_nav_{selected_store}"
if nav_key not in st.session_state or st.session_state[nav_key] not in SECTION_OPTIONS:
    st.session_state[nav_key] = SECTION_OPTIONS[0]

active_section = (
    st.segmented_control(
        "환경설정 영역 선택",
        options=SECTION_OPTIONS,
        key=nav_key,
        label_visibility="collapsed",
        width="stretch",
    )
    or SECTION_OPTIONS[0]
)

st.write("")

# ==============================================================================
# [섹션 1] 보안 · 매장 기본
# ==============================================================================
if active_section == "보안 · 매장 기본":
    with st.form(f"settings_form_basic_{selected_store}"):
        render_section_banner("비밀번호 및 매니저 접근 권한", badge="보안 마스킹", accent="slate")
        with st.container(border=True):
            cur_mgr_pin = str(current_cfg.get("manager_pin", "0524")).strip()
            cur_admin_pw = str(current_cfg.get("admin_password", "0524")).strip()
            if cur_mgr_pin and cur_admin_pw and cur_mgr_pin == cur_admin_pw:
                st.warning("현재 매니저 PIN과 대표자 비밀번호가 동일합니다. 보안을 위해 다르게 설정하시는 것을 권장합니다.")

            s1, s2 = st.columns(2)
            in_mgr_pin = s1.text_input(
                "매니저 전용 PIN 번호 (출퇴근 승인 · 직원 관리 · 매뉴얼)",
                value=cur_mgr_pin,
                type="password",
                max_chars=20,
            )
            in_admin_pwd = s2.text_input(
                "대표자/관리자 비밀번호 (급여 정산 · 환경설정 · 원가분석)",
                value=cur_admin_pw,
                type="password",
                max_chars=20,
            )
            in_allow_mgr_payroll = st.checkbox(
                "매니저에게도 '급여 정산' 페이지 열람 허용 (체크 해제 시 대표자 비밀번호만 허용)",
                value=(current_cfg.get("allow_mgr_payroll", "FALSE").upper() == "TRUE"),
            )

        render_section_banner("출퇴근 입력 단위 · 보건증 경고 기준", badge="매장 운영", accent="blue")
        with st.container(border=True):
            a1, a2 = st.columns(2)
            cur_step_min = max(1, min(60, int(current_cfg.get("att_time_step_min", "10") or 10)))
            cur_health_days = max(7, min(90, int(current_cfg.get("health_alert_days", "30") or 30)))
            in_att_step_min = a1.number_input(
                "출퇴근 시간 입력 단위 (분, 예: 10분 단위 선택)",
                min_value=1,
                max_value=60,
                value=cur_step_min,
                step=1,
            )
            in_health_days = a2.number_input(
                "보건증 만료 사전 경고 기준일 (만료 며칠 전부터 알림 표시)",
                min_value=7,
                max_value=90,
                value=cur_health_days,
                step=1,
            )

        render_section_banner("사업장 정보 · 근로계약서 기본 근무조건", badge="계약서 템플릿", accent="indigo")
        with st.container(border=True):
            c1, c2, c3 = st.columns([1.2, 1.0, 1.2])
            in_store_title = c1.text_input("사업체명 (계약서 · 웨이팅 표기)", value=current_cfg.get("store_title", selected_store))
            in_owner_name = c2.text_input("대표자 성명", value=current_cfg.get("owner_name", "이용석"))
            in_store_phone = c3.text_input("매장 전화번호", value=current_cfg.get("store_phone", "031-713-0342"), placeholder="숫자만 입력 (예: 0317130342)")

            in_store_addr = st.text_input(
                "사업장 소재지 (근무장소)",
                value=current_cfg.get("store_address", "경기도 성남시 분당구 미금일로 74번길 13-3 1층"),
            )

            c4, c5, c6 = st.columns(3)
            in_w_start = c4.text_input("기본 소정근로 시작시간", value=current_cfg.get("default_work_start", "17:00"), placeholder="숫자 4자리 (예: 1700)")
            in_w_end = c5.text_input("기본 소정근로 종료시간", value=current_cfg.get("default_work_end", "22:00"), placeholder="숫자 4자리 (예: 2200)")
            in_break_m = c6.number_input(
                "기본 휴게시간 (분)",
                min_value=0,
                max_value=180,
                value=int(current_cfg.get("default_break_min", "30") or 30),
                step=10,
            )
            in_job_desc = st.text_input(
                "기본 업무의 내용",
                value=current_cfg.get("default_job_desc", "홀 서빙 및 주방 보조 등 매장 운영 전반"),
            )

        if st.form_submit_button(f"[{selected_store}] 보안 · 매장 기본 설정 저장", type="primary", width="stretch"):
            if not in_mgr_pin.strip() or not in_admin_pwd.strip():
                st.error("비밀번호는 비워둘 수 없습니다.")
            else:
                _save_partial(
                    db_id,
                    selected_store,
                    {
                        "manager_pin": in_mgr_pin.strip(),
                        "admin_password": in_admin_pwd.strip(),
                        "allow_mgr_payroll": "TRUE" if in_allow_mgr_payroll else "FALSE",
                        "att_time_step_min": str(int(in_att_step_min)),
                        "health_alert_days": str(int(in_health_days)),
                        "store_title": in_store_title.strip() or selected_store,
                        "owner_name": in_owner_name.strip(),
                        "store_phone": format_kr_phone(in_store_phone),
                        "store_address": in_store_addr.strip(),
                        "default_work_start": format_hhmm4(in_w_start),
                        "default_work_end": format_hhmm4(in_w_end),
                        "default_break_min": str(int(in_break_m)),
                        "default_job_desc": in_job_desc.strip(),
                    },
                    f"✅ [{selected_store}] 보안 · 매장 기본 설정을 저장했습니다.",
                )

# ==============================================================================
# [섹션 2] 급여 · 정산
# ==============================================================================
elif active_section == "급여 · 정산":
    with st.form(f"settings_form_payroll_{selected_store}"):
        render_section_banner("월별 급여 정산일 · 세무사 수신처 · 통장 표기", badge="급여정산", accent="blue")
        with st.container(border=True):
            p1, p2 = st.columns(2)
            in_pay_day = p1.number_input(
                "매월 급여 정산 기준일 (예: 5일 = 전월 5일 ~ 당월 4일)",
                min_value=1,
                max_value=28,
                value=int(current_cfg.get("payroll_start_day", "5") or 5),
                step=1,
            )
            in_bank_prefix = p2.text_input(
                "은행 대량이체 통장 표기 매장명 (예: 분당그릴11월급여)",
                value=current_cfg.get("bank_transfer_prefix", selected_store),
            )
            in_tax_email = st.text_input(
                "세무사 기본 수신 이메일 (여러 곳이면 쉼표 , 로 구분)",
                value=current_cfg.get("tax_accountant_email", ""),
                placeholder="예: tax@example.com, bdgrill0524@gmail.com",
            )
            in_auto_payslip = st.checkbox(
                "정산 확정 시 '직원 개별 급여명세서 동시 발송' 체크박스 기본 활성화",
                value=(current_cfg.get("auto_send_payslip", "TRUE").upper() == "TRUE"),
            )

        render_section_banner("파트타임 세금 공제율 · 인건비율 목표 경고선", badge="세율 · 경영지표", accent="indigo")
        with st.container(border=True):
            r1, r2, r3 = st.columns(3)
            in_base_rate = r1.number_input(
                "파트타임 기본 공제율 (%)",
                min_value=0.0,
                max_value=20.0,
                value=float(current_cfg.get("part_base_tax_rate", "0.9") or 0.9),
                step=0.1,
                format="%.1f",
            )
            in_high_rate = r2.number_input(
                "기준금액 이상 상향 공제율 (%)",
                min_value=0.0,
                max_value=20.0,
                value=float(current_cfg.get("part_high_tax_rate", "3.3") or 3.3),
                step=0.1,
                format="%.1f",
            )
            in_high_thresh = r3.number_input(
                "상향 공제율 적용 기준금액 (세전 원)",
                min_value=0,
                max_value=10000000,
                value=int(float(current_cfg.get("part_high_tax_threshold", "1000000") or 1000000)),
                step=100000,
            )

            in_target_labor = st.number_input(
                "매출 대비 목표 인건비율 경고 기준선 (%) — 초과 시 급여정산·경영분석 화면에 경고 표시",
                min_value=5.0,
                max_value=80.0,
                value=float(current_cfg.get("target_labor_ratio", "28.0") or 28.0),
                step=0.5,
                format="%.1f",
            )

        if st.form_submit_button(f"[{selected_store}] 급여 · 정산 설정 저장", type="primary", width="stretch"):
            _save_partial(
                db_id,
                selected_store,
                {
                    "payroll_start_day": str(int(in_pay_day)),
                    "tax_accountant_email": in_tax_email.strip(),
                    "bank_transfer_prefix": in_bank_prefix.strip(),
                    "auto_send_payslip": "TRUE" if in_auto_payslip else "FALSE",
                    "part_base_tax_rate": f"{in_base_rate:g}",
                    "part_high_tax_rate": f"{in_high_rate:g}",
                    "part_high_tax_threshold": str(int(in_high_thresh)),
                    "target_labor_ratio": f"{in_target_labor:.1f}",
                },
                f"✅ [{selected_store}] 급여 · 정산 설정을 저장했습니다.",
            )

# ==============================================================================
# [섹션 3] 웨이팅 · 입금 (신규 분리)
# ==============================================================================
elif active_section == "웨이팅 · 입금":
    with st.form(f"settings_form_waiting_pay_{selected_store}"):
        render_section_banner(
            "현장 QR · 태블릿 웨이팅 설정",
            badge="bdgrill.kr/waiting-kiosk",
            subtitle="저장 즉시 입구 키오스크 · QR 등록 · 손님 대기표 화면에 반영됩니다",
            accent="rose",
        )
        with st.container(border=True):
            wc1, wc2, wc3 = st.columns([1.0, 1.1, 1.2])
            in_waiting_open = wc1.checkbox(
                "현장 웨이팅 접수 열림 (해제 시 마감 보호화면 표시)",
                value=(str(current_cfg.get("waiting_open", "TRUE")).strip().upper() != "FALSE"),
            )
            in_waiting_sms = wc2.checkbox(
                "접수 · 호출 · 재호출 솔라피 문자 자동 발송",
                value=(str(current_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"),
            )
            in_solapi_sender = wc3.text_input(
                "솔라피 발신번호 (비우면 미니PC 기본값 사용)",
                value=str(current_cfg.get("solapi_sender_phone", "") or ""),
                placeholder="숫자만 입력 (예: 0317130342)",
            )

            in_wait_notice = st.text_area(
                "대기시간 안내 문구 (비워두면 기본 1안 문구 자동 적용)",
                value=str(current_cfg.get("waiting_time_notice", "") or DEFAULT_WAIT_TIME_NOTICE),
                height=86,
            )
            in_wait_close_msg = st.text_input(
                "웨이팅 마감 시 손님 화면 안내 문구 (비워두면 기본 문구 사용)",
                value=str(current_cfg.get("waiting_close_msg", "") or ""),
                placeholder=f"현재 현장 웨이팅 접수가 마감되었습니다. 입장 가능 여부는 매장 직원에게 문의해 주세요. ({current_cfg.get('store_phone', '031-713-0342')})",
            )

            st.divider()
            in_ata_on = st.checkbox(
                "카카오 알림톡 우선 발송 사용 (건당 13원 · 승인 완료 가동 중 / 미수신·오류 시 자동 문자 대체)",
                value=(str(current_cfg.get("waiting_alimtalk_enabled", "TRUE")).strip().upper() != "FALSE"),
            )
            at1, at2 = st.columns(2)
            in_kakao_pfid = at1.text_input(
                "카카오 발신프로필 ID (pfId)",
                value=str(current_cfg.get("solapi_kakao_pfid", "KA01PF261225061853202yUAHSTb3dLi") or ""),
            )
            in_tpl_reg = at2.text_input(
                "접수 완료 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_wait_reg", "KA01TP261225063316409tbjE6jdmqOB") or ""),
            )
            at3, at4 = st.columns(2)
            in_tpl_call = at3.text_input(
                "입장 호출 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_wait_call", "KA01TP261225063708982OB0bo3JlDNg") or ""),
            )
            in_tpl_recall = at4.text_input(
                "재호출 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_wait_recall", "KA01TP2612250638003748ck0Y2rF6Ll") or ""),
            )
            in_mirror_id = st.text_input(
                "초경량 단독 대기표 공개 캐시 시트 URL 또는 ID (연결 시 카톡 대기표 0.15초 즉시 조회)",
                value=str(current_cfg.get("waiting_public_mirror_id", "") or ""),
                placeholder="빈 구글 스프레드시트 주소(URL) 또는 ID 붙여넣기",
            )
            st.caption(
                "💡 0.15초 초고속 모드 연결 방법: 내 구글 드라이브에서 **빈 스프레드시트 1개 생성** → "
                "`bdgrill-app@project-bcfe9dda-aea6-40b5-89f.iam.gserviceaccount.com` **편집자 공유** + "
                "**링크가 있는 모든 사용자(뷰어)** 설정 후 시트 주소를 위에 붙여넣고 저장하세요. (연락처 등 개인정보는 0% 저장됩니다)"
            )

        render_section_banner("실시간 계좌입금 · 지역화폐 모니터링", badge="영업시간 · 잔액제거", accent="emerald")
        with st.container(border=True):
            pay_c1, pay_c2 = st.columns([1.5, 1.0])
            in_pay_tg_chat_id = pay_c1.text_input(
                "계좌입금·지역화폐 알림 전용 텔레그램 방/토픽 ID (토픽은 '방ID:토픽ID', 복수는 쉼표 구분)",
                value=current_cfg.get("payment_telegram_chat_id", ""),
                placeholder="예: -1005848413300:3",
            )
            in_pay_webhook_secret = pay_c2.text_input(
                "웹훅 보안키 (MacroDroid 전송 시 일치 확인용)",
                value=current_cfg.get("payment_webhook_secret", "bdgrill-pay-0524"),
                type="password",
                max_chars=50,
            )
            in_show_pay_board = st.checkbox(
                "입금 · 웨이팅 보드 상단에 '실시간 입금 · 지역화폐' 모니터 패널 표시",
                value=(current_cfg.get("show_payment_board", "TRUE").upper() == "TRUE"),
            )
            in_pay_biz_only = st.checkbox(
                "영업시간 내 수신된 계좌입금·지역화폐 결제만 알림/기록 (영업시간 외 및 주말 브레이크타임 자동 무시)",
                value=(current_cfg.get("payment_biz_hours_only", "TRUE").upper() == "TRUE"),
            )
            wd_c1, wd_c2 = st.columns(2)
            in_pay_biz_start = wd_c1.text_input(
                "평일(월~금) 영업 시작 (HH:MM)",
                value=current_cfg.get("payment_biz_start", "16:00"),
                placeholder="16:00",
            )
            in_pay_biz_end = wd_c2.text_input(
                "평일(월~금) 영업 종료 (HH:MM)",
                value=current_cfg.get("payment_biz_end", "22:00"),
                placeholder="22:00",
            )
            wk_c1, wk_c2 = st.columns(2)
            in_pay_wknd_start = wk_c1.text_input(
                "주말(토·일) 영업 시작 (HH:MM)",
                value=current_cfg.get("payment_wknd_biz_start", "12:00"),
                placeholder="12:00",
            )
            in_pay_wknd_end = wk_c2.text_input(
                "주말(토·일) 영업 종료 (HH:MM)",
                value=current_cfg.get("payment_wknd_biz_end", "22:00"),
                placeholder="22:00",
            )
            brk_c1, brk_c2 = st.columns(2)
            in_pay_wknd_brk_start = brk_c1.text_input(
                "주말 브레이크 시작 (선택 · 비우면 없음)",
                value=current_cfg.get("payment_wknd_break_start", "15:00"),
                placeholder="15:00",
            )
            in_pay_wknd_brk_end = brk_c2.text_input(
                "주말 브레이크 종료 (선택 · 비우면 없음)",
                value=current_cfg.get("payment_wknd_break_end", "17:00"),
                placeholder="17:00",
            )
            in_pay_excluded_senders = st.text_input(
                "계좌입금 알림 제외 입금자명 (대표 본인 이체 등 제외, 여러 명이면 쉼표 , 로 구분)",
                value=current_cfg.get("payment_excluded_senders", "이용석"),
                placeholder="예: 이용석, 분당그릴",
            )
            st.caption(
                f"MacroDroid 웹훅 `dbId`: `{db_id}` · 영업시간 내 알림만 잔액 제거 후 `입금확인로그` 시트 기록 및 전용 텔레그램 방으로 전송됩니다."
            )

        if st.form_submit_button(f"[{selected_store}] 웨이팅 · 입금 설정 저장", type="primary", width="stretch"):
            clean_mirror_id = extract_spreadsheet_id(in_mirror_id)
            new_wait_cfg = {
                "waiting_open": "TRUE" if in_waiting_open else "FALSE",
                "waiting_sms_enabled": "TRUE" if in_waiting_sms else "FALSE",
                "solapi_sender_phone": format_kr_phone(in_solapi_sender),
                "waiting_alimtalk_enabled": "TRUE" if in_ata_on else "FALSE",
                "solapi_kakao_pfid": in_kakao_pfid.strip(),
                "solapi_tpl_wait_reg": in_tpl_reg.strip(),
                "solapi_tpl_wait_call": in_tpl_call.strip(),
                "solapi_tpl_wait_recall": in_tpl_recall.strip(),
                "waiting_time_notice": in_wait_notice.strip() or DEFAULT_WAIT_TIME_NOTICE,
                "waiting_close_msg": in_wait_close_msg.strip(),
                "waiting_public_mirror_id": clean_mirror_id,
                "payment_telegram_chat_id": in_pay_tg_chat_id.strip(),
                "payment_webhook_secret": in_pay_webhook_secret.strip(),
                "show_payment_board": "TRUE" if in_show_pay_board else "FALSE",
                "payment_biz_hours_only": "TRUE" if in_pay_biz_only else "FALSE",
                "payment_biz_start": format_hhmm4(in_pay_biz_start) or "16:00",
                "payment_biz_end": format_hhmm4(in_pay_biz_end) or "22:00",
                "payment_wknd_biz_start": format_hhmm4(in_pay_wknd_start) or "12:00",
                "payment_wknd_biz_end": format_hhmm4(in_pay_wknd_end) or "22:00",
                "payment_wknd_break_start": format_hhmm4(in_pay_wknd_brk_start),
                "payment_wknd_break_end": format_hhmm4(in_pay_wknd_brk_end),
                "payment_excluded_senders": in_pay_excluded_senders.strip(),
            }
            if clean_mirror_id and clean_mirror_id != db_id:
                merged_for_sync = {**current_cfg, **new_wait_cfg}
                sync_waiting_public_mirror(db_id, app_cfg=merged_for_sync)
            _save_partial(
                db_id,
                selected_store,
                new_wait_cfg,
                f"✅ [{selected_store}] 웨이팅 · 입금 설정을 저장했습니다.",
            )

# ==============================================================================
# [섹션 4] 알림 · 발주 · 소모품 (영수증 용지 현황 + 기준 통합)
# ==============================================================================
elif active_section == "알림 · 발주 · 소모품":
    render_section_banner(
        "카드 영수증 용지 현황 · 입고 완료 처리",
        badge="텔레그램 /용지입고 연동",
        subtitle="택배 착불 문자 확인 후 아래 버튼 또는 텔레그램 '/용지입고' 입력 시 매장 알림이 즉시 해제됩니다",
        accent="amber",
    )
    with st.container(border=True):
        _kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))
        _rp_today = _kst_now.date()
        _rp_last_str = str(current_cfg.get("receipt_paper_last_date", "2026-12-10")).strip()
        _rp_cum_val = int(float(current_cfg.get("receipt_paper_cum_sales", "0") or 0))
        _rp_th_sales = max(1, int(float(current_cfg.get("receipt_paper_sales_threshold", "60000000") or 60000000)))
        _rp_th_days = max(1, int(float(current_cfg.get("receipt_paper_days_threshold", "45") or 45)))
        _rp_vendor_tel = str(current_cfg.get("receipt_paper_vendor_phone", "1544-4549")).strip() or "1544-4549"
        try:
            _rp_elapsed_d = max(0, (_rp_today - datetime.date.fromisoformat(_rp_last_str[:10])).days)
        except Exception:
            _rp_elapsed_d = 0
        _rp_is_alert = (
            current_cfg.get("receipt_paper_need_order", "FALSE").upper() == "TRUE"
            or _rp_elapsed_d >= _rp_th_days
            or _rp_cum_val >= _rp_th_sales
        )
        _rp_usage_pct = round(_rp_cum_val / 79000000 * 100, 1)

        rm1, rm2, rm3, rm4 = st.columns(4)
        rm1.metric("매장 알림 상태", "🔴 주문 필요 노출" if _rp_is_alert else "🟢 정상 (숨김)")
        rm2.metric("마지막 입고일", _rp_last_str or "미등록", delta=f"{_rp_elapsed_d}일 경과", delta_color="off")
        rm3.metric("입고 후 누적 실매출", f"{_rp_cum_val:,}원", delta=f"기준 {_rp_th_sales // 10000:,}만 원", delta_color="off")
        rm4.metric("예상 박스 소진율", f"{_rp_usage_pct:.1f}%", delta=f"포스사 {_rp_vendor_tel}", delta_color="off")

        rb1, rb2 = st.columns([2.2, 1.0])
        with rb1:
            if st.button(
                f"📦 영수증 용지 입고 완료 처리 ({_rp_today.strftime('%Y-%m-%d')} 리셋 · 알림 해제)",
                type="primary",
                width="stretch",
                key=f"btn_rp_restock_{selected_store}",
            ):
                cur_m_sales = _read_current_month_sales(store_cfg.get("sales_id", ""), _rp_today)
                _save_partial(
                    db_id,
                    selected_store,
                    {
                        "receipt_paper_last_date": _rp_today.strftime("%Y-%m-%d"),
                        "receipt_paper_base_sales": str(cur_m_sales),
                        "receipt_paper_cum_sales": "0",
                        "receipt_paper_need_order": "FALSE",
                        "receipt_paper_last_alert_at": "",
                        "receipt_paper_last_alert_sales": "0",
                    },
                    f"✅ [{selected_store}] 영수증 용지 입고 완료({_rp_today.strftime('%Y-%m-%d')}) 반영 및 알림 해제 완료!",
                )
        with rb2:
            _rp_forced_on = current_cfg.get("receipt_paper_need_order", "FALSE").upper() == "TRUE"
            if _rp_forced_on:
                if st.button(
                    "알림 끄기 (오클릭 취소)",
                    width="stretch",
                    key=f"btn_rp_force_off_{selected_store}",
                    help="마지막 입고일과 누적 실매출은 유지한 채 수동으로 켠 알림만 끕니다.",
                ):
                    _still_by_rule = (_rp_last_str != "" and _rp_elapsed_d >= _rp_th_days) or (_rp_cum_val >= _rp_th_sales)
                    _off_msg = (
                        f"✅ [{selected_store}] 수동 알림 플래그를 껐지만, 입고 기준(경과일·누적 매출) 도달 상태라 배너는 유지됩니다."
                        if _still_by_rule
                        else f"✅ [{selected_store}] 수동 알림을 껐습니다. (마지막 입고일·누적 매출 유지)"
                    )
                    _save_partial(
                        db_id,
                        selected_store,
                        {"receipt_paper_need_order": "FALSE"},
                        _off_msg,
                    )
            elif not _rp_is_alert:
                if st.button("주문 필요 알림 켜기", width="stretch", key=f"btn_rp_force_on_{selected_store}"):
                    _save_partial(
                        db_id,
                        selected_store,
                        {"receipt_paper_need_order": "TRUE"},
                        "매장 출퇴근기록부 상단에 '카드 영수증 용지 주문 필요' 배너를 표시했습니다.",
                    )
            else:
                st.caption("입고 기준 도달 알림은 입고 완료 버튼 또는 텔레그램 `/용지입고`로 해제됩니다.")

    with st.form(f"settings_form_notify_{selected_store}"):
        render_section_banner("텔레그램 봇 토큰 · 업무별 수신 분기", badge="알림 분기", accent="indigo")
        with st.container(border=True):
            in_tg_token = st.text_input(
                "텔레그램 봇 토큰 (TELEGRAM_BOT_TOKEN)",
                value=current_cfg.get("telegram_bot_token", ""),
                type="password",
            )
            id_c1, id_c2 = st.columns(2)
            in_tg_chat_id = id_c1.text_input(
                "대표 텔레그램 채팅/토픽 ID ('방ID:토픽ID', 복수는 쉼표 구분)",
                value=current_cfg.get("telegram_chat_id", ""),
                placeholder="예: -1005848413300:23 또는 8402872291",
            )
            in_mgr_tg_chat_id = id_c2.text_input(
                "매니저 텔레그램 채팅/토픽 ID ('방ID:토픽ID', 복수는 쉼표 구분)",
                value=current_cfg.get("manager_telegram_chat_id", ""),
                placeholder="예: 555666777 또는 -1001234567890:2",
            )
            st.divider()
            cur_t_health = normalize_tg_target(current_cfg.get("tg_target_health") or current_cfg.get("tg_alert_health", "모두"), default="모두")
            cur_t_contract = normalize_tg_target(current_cfg.get("tg_target_contract") or current_cfg.get("tg_alert_contract", "모두"), default="모두")
            cur_t_reg = normalize_tg_target(current_cfg.get("tg_target_reg_change") or current_cfg.get("tg_alert_reg_change", "대표"), default="대표")
            cur_t_wage = normalize_tg_target(current_cfg.get("tg_target_wage_change") or current_cfg.get("tg_alert_wage_change", "대표"), default="대표")
            cur_t_payroll = normalize_tg_target(current_cfg.get("tg_target_payroll") or current_cfg.get("tg_alert_payroll", "대표"), default="대표")

            al1, al2, al3 = st.columns(3)
            in_target_health = al1.selectbox("보건증 만료 대상자 알림", options=TG_TARGET_OPTIONS, index=TG_TARGET_OPTIONS.index(cur_t_health))
            in_target_contract = al2.selectbox("전자 근로계약서 서명 완료", options=TG_TARGET_OPTIONS, index=TG_TARGET_OPTIONS.index(cur_t_contract))
            in_target_payroll = al3.selectbox("월별 급여 정산 확정 보고", options=TG_TARGET_OPTIONS, index=TG_TARGET_OPTIONS.index(cur_t_payroll))
            al4, al5, _ = st.columns(3)
            in_target_reg_change = al4.selectbox("정규직 특근·휴무 등록/수정/삭제", options=TG_TARGET_OPTIONS, index=TG_TARGET_OPTIONS.index(cur_t_reg))
            in_target_wage_change = al5.selectbox("신규 파트타임 등록 · 시급 변경", options=TG_TARGET_OPTIONS, index=TG_TARGET_OPTIONS.index(cur_t_wage))

        render_section_banner(
            "직원 인사 · 노무 카카오 알림톡 (근로계약서 · 급여명세서 · 주간스케줄 · 보건증)",
            badge="@분당그릴 공식채널 연동",
            subtitle="템플릿 승인 전(빈칸)에는 동일 내용의 문자로 즉시 자동 대체 발송되며, 승인된 KA01TP... ID를 넣으면 알림톡(13원)으로 전환됩니다",
            accent="rose",
        )
        with st.container(border=True):
            in_staff_ata_on = st.checkbox(
                "직원용 카카오 알림톡 우선 발송 사용 (발신프로필 ID는 '웨이팅 · 입금' 탭의 카카오 pfId 공통 사용)",
                value=(str(current_cfg.get("staff_alimtalk_enabled", "TRUE")).strip().upper() != "FALSE"),
            )
            st1, st2 = st.columns(2)
            in_tpl_con_req = st1.text_input(
                "①-1 근로계약서 서명 요청 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_staff_contract_req", "") or ""),
                placeholder="예: KA01TP... (비워두면 문자 자동발송)",
            )
            in_tpl_con_done = st2.text_input(
                "①-2 근로계약서 체결·사본교부 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_staff_contract_done", "") or ""),
                placeholder="예: KA01TP... (비워두면 문자 자동발송)",
            )
            st3, st4 = st.columns(2)
            in_tpl_payslip = st3.text_input(
                "② 모바일 급여명세서 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_staff_payslip", "") or ""),
                placeholder="예: KA01TP... (비워두면 문자 자동발송)",
            )
            in_tpl_health = st4.text_input(
                "④ 보건증 만료·갱신 안내 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_staff_health", "") or ""),
                placeholder="예: KA01TP... (비워두면 문자 자동발송)",
            )
            st5, st6 = st.columns(2)
            in_tpl_sched_req = st5.text_input(
                "③-1 주간 스케줄 신청 요청 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_staff_sched_req", "") or ""),
                placeholder="예: KA01TP... (비워두면 문자 자동발송)",
            )
            in_tpl_sched_conf = st6.text_input(
                "③-2 확정 주간 근무표 통보 템플릿 ID",
                value=str(current_cfg.get("solapi_tpl_staff_sched_conf", "") or ""),
                placeholder="예: KA01TP... (비워두면 문자 자동발송)",
            )

        render_section_banner("거래처 발주 · 거래원장 · 이메일 웹앱", badge="자동화 봇 연동", accent="emerald")
        with st.container(border=True):
            hds_c1, hds_c2, hds_c3 = st.columns([0.9, 1.1, 1.4])
            in_hds_contact = hds_c1.text_input(
                "식자재 담당자명 (선택)",
                value=str(current_cfg.get("haedamsun_contact", "") or ""),
                placeholder="비워두면 '식자재 담당자'",
            )
            in_hds_phone = hds_c2.text_input(
                "식자재 발주 문자 수신번호",
                value=str(current_cfg.get("haedamsun_phone", "010-3299-9461") or "010-3299-9461"),
                placeholder="숫자만 입력 (예: 01032999461)",
            )
            in_ledger_email = hds_c3.text_input(
                "거래원장 수신 공용 이메일",
                value=str(current_cfg.get("ledger_email", "bdgrill0524@gmail.com") or "bdgrill0524@gmail.com"),
            )
            em_c1, em_c2 = st.columns([1.8, 1.2])
            in_webapp_url = em_c1.text_input("Apps Script 웹앱 URL (DRIVE_UPLOAD_WEBAPP_URL)", value=current_cfg.get("drive_webapp_url", ""))
            in_sender_email = em_c2.text_input("발신 대표 이메일 / 테스트 수신 주소", value=current_cfg.get("sender_email", "bdgrill0524@gmail.com"))

        render_section_banner("영수증 용지 알림 기준 · 미니PC 폴링 주기", badge="운영 파라미터", accent="amber")
        with st.container(border=True):
            in_rp_enabled = st.checkbox(
                "카드 영수증 용지 주문 필요 알림 사용 (도달 시 출퇴근기록부 배너 + 대표님 텔레그램 알림)",
                value=(current_cfg.get("receipt_paper_enabled", "TRUE").upper() == "TRUE"),
            )
            rp_c1, rp_c2, rp_c3 = st.columns([1.2, 1.1, 0.9])
            in_rp_vendor = rp_c1.text_input("포스사 주문 전화번호", value=current_cfg.get("receipt_paper_vendor_phone", "1544-4549"), placeholder="숫자만 입력 (예: 15444549)")
            in_rp_sales_th = rp_c2.number_input(
                "주문 알림 누적매출 기준 (원)",
                min_value=10000000,
                max_value=200000000,
                value=int(float(current_cfg.get("receipt_paper_sales_threshold", "60000000") or 60000000)),
                step=5000000,
                help="평균 1박스 소진 약 7,900만 원 → 기본 6,000만 원 도달 시 선제 알림",
            )
            in_rp_days_th = rp_c3.number_input(
                "안전 백업 경과일 기준 (일)",
                min_value=15,
                max_value=120,
                value=int(float(current_cfg.get("receipt_paper_days_threshold", "45") or 45)),
                step=1,
            )

            st.divider()
            bp1, bp2 = st.columns(2)
            cur_poll_s = max(3, min(300, int(float(current_cfg.get("bot_poll_interval_sec", "5") or 5))))
            cur_off_m = max(3, min(60, int(float(current_cfg.get("bot_offline_alert_min", "10") or 10))))
            in_bot_poll_sec = bp1.number_input(
                "미니PC 명령큐 폴링 주기 (초 · 낮을수록 웨이팅 문자 빨라짐, 권장 5초)",
                min_value=3,
                max_value=300,
                value=cur_poll_s,
                step=1,
            )
            in_bot_offline_min = bp2.number_input(
                "미니PC 오프라인 경고 기준 (분)",
                min_value=3,
                max_value=60,
                value=cur_off_m,
                step=1,
            )

        if st.form_submit_button(f"[{selected_store}] 알림 · 발주 · 소모품 설정 저장", type="primary", width="stretch"):
            _save_partial(
                db_id,
                selected_store,
                {
                    "telegram_bot_token": in_tg_token.strip(),
                    "telegram_chat_id": in_tg_chat_id.strip(),
                    "manager_telegram_chat_id": in_mgr_tg_chat_id.strip(),
                    "tg_target_health": in_target_health,
                    "tg_target_contract": in_target_contract,
                    "tg_target_payroll": in_target_payroll,
                    "tg_target_reg_change": in_target_reg_change,
                    "tg_target_wage_change": in_target_wage_change,
                    "tg_alert_health": "FALSE" if in_target_health == "끄기" else "TRUE",
                    "tg_alert_contract": "FALSE" if in_target_contract == "끄기" else "TRUE",
                    "tg_alert_payroll": "FALSE" if in_target_payroll == "끄기" else "TRUE",
                    "tg_alert_reg_change": "FALSE" if in_target_reg_change == "끄기" else "TRUE",
                    "tg_alert_wage_change": "FALSE" if in_target_wage_change == "끄기" else "TRUE",
                    "haedamsun_contact": in_hds_contact.strip(),
                    "haedamsun_phone": format_kr_phone(in_hds_phone) or "010-3299-9461",
                    "ledger_email": in_ledger_email.strip() or "bdgrill0524@gmail.com",
                    "drive_webapp_url": in_webapp_url.strip(),
                    "sender_email": in_sender_email.strip(),
                    "receipt_paper_enabled": "TRUE" if in_rp_enabled else "FALSE",
                    "receipt_paper_vendor_phone": format_kr_phone(in_rp_vendor) or "1544-4549",
                    "receipt_paper_sales_threshold": str(int(in_rp_sales_th)),
                    "receipt_paper_days_threshold": str(int(in_rp_days_th)),
                    "bot_poll_interval_sec": str(int(in_bot_poll_sec)),
                    "bot_offline_alert_min": str(int(in_bot_offline_min)),
                    "staff_alimtalk_enabled": "TRUE" if in_staff_ata_on else "FALSE",
                    "solapi_tpl_staff_contract_req": in_tpl_con_req.strip(),
                    "solapi_tpl_staff_contract_done": in_tpl_con_done.strip(),
                    "solapi_tpl_staff_payslip": in_tpl_payslip.strip(),
                    "solapi_tpl_staff_sched_req": in_tpl_sched_req.strip(),
                    "solapi_tpl_staff_sched_conf": in_tpl_sched_conf.strip(),
                    "solapi_tpl_staff_health": in_tpl_health.strip(),
                },
                f"✅ [{selected_store}] 알림 · 발주 · 소모품 설정을 저장했습니다.",
            )

    with st.expander("📋 솔라피 카카오 알림톡 템플릿 6종 검수 등록용 표준 문구 · 버튼 URL 보기", expanded=False):
        st.caption("솔라피 콘솔(카카오 > 알림톡 템플릿 > 새 템플릿)에 그대로 복사해 검수 요청하시면 됩니다. 검수 대기 중에도 위 기능이 문자로 정상 작동합니다.")
        for spec in STAFF_ALIMTALK_TEMPLATE_SPECS:
            st.markdown(f"**▪ {spec['title']}** (`{spec['key']}`)")
            if spec["button_name"]:
                st.caption(f"버튼(웹링크): `{spec['button_name']}` → 모바일/PC URL: `{spec['button_url']}`")
            st.code(spec["body"], language="text")

# ==============================================================================
# [섹션 5] 다매장 · 연동 점검
# ==============================================================================
else:
    render_section_banner(
        "외부 연동 상태 실시간 점검 (원클릭 테스트)",
        badge="진단 도구",
        subtitle="구글 시트 · 텔레그램 · 이메일 · 입금 웹훅 연결을 한 번에 점검합니다",
        accent="amber",
    )
    d1, d2 = st.columns(2)
    with d1:
        with st.container(border=True):
            st.markdown("**1. 구글 시트 DB 연결**")
            st.caption(f"[{selected_store}] 통합근태DB 연결 상태 확인")
            if st.button("시트 연결 테스트", width="stretch", key="diag_sheet_btn"):
                try:
                    gc = get_gspread_client()
                    ss = gc.open_by_key(db_id)
                    tab_names = [ws.title for ws in ss.worksheets()]
                    st.success(f"연결 정상! ({len(tab_names)}개 탭 확인)")
                except Exception as e:
                    st.error(f"연결 실패: {e}")

    with d2:
        with st.container(border=True):
            st.markdown("**2. 텔레그램 봇 알림**")
            st.caption("등록된 대표·매니저 채팅 ID로 테스트 전송")
            if st.button("텔레그램 테스트 발송", width="stretch", key="diag_tg_btn"):
                bot_token = current_cfg.get("telegram_bot_token", "").strip()
                owner_ids = [x.strip() for x in re.split(r"[,;\s]+", str(current_cfg.get("telegram_chat_id", ""))) if x.strip()]
                mgr_ids = [x.strip() for x in re.split(r"[,;\s]+", str(current_cfg.get("manager_telegram_chat_id", ""))) if x.strip()]
                if not bot_token or (not owner_ids and not mgr_ids):
                    st.warning("텔레그램 봇 토큰 또는 수신 채팅 ID가 비어 있습니다.")
                else:
                    sent_logs = []
                    for role_label, id_list in [("대표", owner_ids), ("매니저", mgr_ids)]:
                        for cid in dict.fromkeys(id_list):
                            _, status_msg = send_telegram_target(
                                bot_token,
                                cid,
                                f"✅ [{selected_store}] 환경설정 연동 테스트 메시지입니다. ({role_label} 수신)",
                                timeout=6,
                            )
                            sent_logs.append(f"{role_label}({cid}): {status_msg}")
                    st.success(" / ".join(sent_logs))

    d3, d4 = st.columns(2)
    with d3:
        with st.container(border=True):
            st.markdown("**3. Apps Script 이메일**")
            st.caption("설정된 웹앱 URL·발신 이메일로 테스트 메일 발송")
            if st.button("이메일 테스트 발송", width="stretch", key="diag_email_btn"):
                webapp_url = current_cfg.get("drive_webapp_url", "").strip()
                test_to = current_cfg.get("sender_email", "").strip()
                if not webapp_url or not test_to:
                    st.warning("웹앱 URL 또는 이메일 주소가 비어 있습니다.")
                else:
                    try:
                        payload = {
                            "action": "send_email",
                            "secretKey": str(current_cfg.get("payment_webhook_secret", "") or "").strip(),
                            "toEmail": test_to,
                            "subject": f"[{selected_store}] 시스템 이메일 연동 테스트",
                            "body": f"{selected_store} 통합 관리 시스템에서 발송한 테스트 메일입니다.",
                        }
                        res = requests.post(
                            webapp_url,
                            data=json.dumps(payload),
                            headers={"Content-Type": "text/plain; charset=utf-8"},
                            allow_redirects=True,
                            timeout=20,
                        )
                        if res.json().get("ok"):
                            st.success(f"발송 성공! ({test_to})")
                        else:
                            st.error(f"실패: {res.json().get('error')}")
                    except Exception as e:
                        st.error(f"오류: {e}")

    with d4:
        with st.container(border=True):
            st.markdown("**4. 계좌입금 · 지역화폐 웹훅**")
            st.caption("테스트 입금 전송 (잔액 제거 · 시트 · 텔레그램 확인)")
            if st.button("입금 알림 테스트", width="stretch", key="diag_pay_btn"):
                webapp_url = current_cfg.get("drive_webapp_url", "").strip()
                secret_key = current_cfg.get("payment_webhook_secret", "").strip()
                if not webapp_url:
                    st.warning("Apps Script 웹앱 URL이 비어 있습니다.")
                else:
                    try:
                        payload = {
                            "action": "payment_alert",
                            "secretKey": secret_key,
                            "dbId": db_id,
                            "storeName": selected_store,
                            "source": "우리은행",
                            "title": "우리WON뱅킹 입금 알림",
                            "body": "[우리은행] 1002-***-123456 입금 1,000원 테스트손님 잔액 99,999,999원",
                            "ignoreBusinessHours": "TRUE",
                        }
                        res = requests.post(
                            webapp_url,
                            data=json.dumps(payload),
                            headers={"Content-Type": "text/plain; charset=utf-8"},
                            allow_redirects=True,
                            timeout=20,
                        )
                        rj = res.json()
                        if rj.get("ok"):
                            st.success(f"성공! ({rj.get('category', '계좌입금')} / {rj.get('amount', 0):,}원)")
                        else:
                            st.error(f"실패: {rj.get('error')}")
                    except Exception as e:
                        st.error(f"오류: {e}")

    render_section_banner(
        "미니PC · 웨이팅 현재 동작 요약",
        subtitle="상세 재시작·로그 확인은 좌측 '자동화 봇 관제' 메뉴에서 진행하세요",
        accent="slate",
    )
    with st.container(border=True):
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("미니PC 폴링 주기", f"{int(float(current_cfg.get('bot_poll_interval_sec', '5') or 5))}초")
        m2.metric("웨이팅 접수 상태", "🟢 열림" if str(current_cfg.get("waiting_open", "TRUE")).upper() != "FALSE" else "🔴 마감")
        m3.metric("웨이팅 문자 발송", "ON" if str(current_cfg.get("waiting_sms_enabled", "TRUE")).upper() != "FALSE" else "OFF")
        m4.metric("입금 모니터 표시", "ON" if str(current_cfg.get("show_payment_board", "TRUE")).upper() == "TRUE" else "OFF")

    render_section_banner(
        "등록된 매장 목록 · 시트 ID 관리",
        subtitle="신규 지점 오픈 시 아래에서 시트 ID만 등록하면 전 메뉴 매장 선택에 즉시 추가됩니다",
        accent="blue",
    )
    for s_name, s_info in all_stores_map.items():
        with st.expander(f"▪ {s_name} ({'운영중' if s_info.get('active', True) else '비활성'})", expanded=(s_name == selected_store)):
            with st.form(f"edit_store_form_{s_name}"):
                sc1, sc2 = st.columns([2.0, 1.0])
                ed_db_id = sc1.text_input("통합근태DB 시트 ID (필수)", value=s_info.get("db_id", ""))
                ed_pin = sc2.text_input("매니저 PIN", value=s_info.get("manager_pin", "0524"), type="password")

                sc3, sc4, sc5 = st.columns(3)
                ed_hist_id = sc3.text_input("급여히스토리 시트 ID", value=s_info.get("hist_id", ""))
                ed_sales_id = sc4.text_input("매출관리 시트 ID", value=s_info.get("sales_id", ""))
                ed_folder_id = sc5.text_input("계약서 드라이브 폴더 ID", value=s_info.get("folder_id", DEFAULT_CONTRACT_FOLDER_ID))

                ed_active = st.checkbox("매장 선택 메뉴에 표시 (활성화)", value=s_info.get("active", True))

                if st.form_submit_button(f"[{s_name}] 지점 시트 정보 수정 저장", width="stretch"):
                    if not ed_db_id.strip():
                        st.error("통합근태DB 시트 ID는 필수입니다.")
                    else:
                        all_stores_map[s_name] = {
                            "db_id": ed_db_id.strip(),
                            "hist_id": ed_hist_id.strip(),
                            "sales_id": ed_sales_id.strip(),
                            "folder_id": ed_folder_id.strip() or DEFAULT_CONTRACT_FOLDER_ID,
                            "manager_pin": ed_pin.strip() or "0524",
                            "active": ed_active,
                        }
                        save_all_stores(all_stores_map)
                        st.cache_data.clear()
                        st.session_state["settings_flash"] = f"✅ [{s_name}] 지점 정보가 저장되었습니다!"
                        st.rerun()

    with st.expander("신규 매장(2호점 등) 추가 등록", expanded=False):
        with st.form("add_new_store_form", clear_on_submit=True):
            nc1, nc2, nc3 = st.columns([1.2, 2.0, 1.0])
            new_s_name = nc1.text_input("신규 매장명*", placeholder="예: 감동한점")
            new_s_db = nc2.text_input("통합근태DB 시트 ID*", placeholder="구글 시트 URL의 /d/ 뒤 문자열")
            new_s_pin = nc3.text_input("초기 매니저 PIN", value="0524", type="password")

            nc4, nc5, nc6 = st.columns(3)
            new_s_hist = nc4.text_input("급여히스토리 시트 ID (선택)")
            new_s_sales = nc5.text_input("매출관리 시트 ID (선택)")
            new_s_folder = nc6.text_input("계약서 드라이브 폴더 ID", value=DEFAULT_CONTRACT_FOLDER_ID)

            if st.form_submit_button("신규 매장 등록하기", type="primary", width="stretch"):
                clean_sn = new_s_name.strip()
                if not clean_sn or not new_s_db.strip():
                    st.error("신규 매장명과 통합근태DB 시트 ID를 입력해 주세요.")
                elif clean_sn in all_stores_map:
                    st.error("이미 등록된 매장명입니다.")
                else:
                    all_stores_map[clean_sn] = {
                        "db_id": new_s_db.strip(),
                        "hist_id": new_s_hist.strip(),
                        "sales_id": new_s_sales.strip(),
                        "folder_id": new_s_folder.strip() or DEFAULT_CONTRACT_FOLDER_ID,
                        "manager_pin": new_s_pin.strip() or "0524",
                        "active": True,
                    }
                    save_all_stores(all_stores_map)
                    st.cache_data.clear()
                    st.session_state["settings_flash"] = f"🎉 [{clean_sn}] 매장이 등록되었습니다! 상단 매장 선택 메뉴에서 바로 전환할 수 있습니다."
                    st.rerun()
