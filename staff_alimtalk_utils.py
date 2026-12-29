"""
================================================================================
[파일명] staff_alimtalk_utils.py
[역할] 분당그릴 인사·노무·매장운영 직원용 카카오 알림톡(솔라피 v4 · 문자 자동대체) 통합 발송 모듈
[지원 알림 6종 (1순위 + 2순위)]
  1. contract_req  : 신규 입사자 전자 근로계약서 작성·서명 요청 (bdgrill.kr/contract?id=...)
  2. contract_done : 전자 근로계약서 체결 완료 및 모바일 사본 교부 증빙
  3. payslip       : 월 급여명세서 모바일 교부 (근로기준법 필수 기재항목 요약)
  4. sched_req     : 주간 스케줄 출근 희망·휴무 신청 링크 발송 (본인 이름 자동 선택)
  5. sched_conf    : 개인별 확정 주간 근무표 개별 통보
  6. health_cert   : 보건증 만료 임박(D-30 · D-7 · 만료) 직원 본인 직통 안내
[동작 원칙]
  - 템플릿 ID가 등록·승인되어 있으면 공식 '@분당그릴 ✓' 카카오 알림톡(13원) 우선 발송
  - 템플릿 미등록(검수 전) 또는 카카오톡 미수신 번호인 경우 자동으로 깔끔한 LMS/SMS 대체 발송
================================================================================
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlencode

import streamlit as st

from bot_hub_utils import AGENT_BOT_ID, enqueue_bot_command, enqueue_bot_commands_batch
from staff_doc_utils import (
    build_brand_docs_query,
    build_brand_docs_url,
    make_staff_doc_token,
    record_staff_doc_requests,
    record_staff_doc_requests_batch,
)
from store_registry import MASTER_DB_ID, get_cached_spreadsheet

BRAND_CONTRACT_URL = "https://bdgrill.kr/contract"
BRAND_SCHEDULE_URL = "https://bdgrill.kr/schedule"
BRAND_DOCS_URL = "https://bdgrill.kr/docs"

# 솔라피 콘솔(카카오 알림톡 템플릿 검수 신청용) 표준 본문 및 버튼 규격
STAFF_ALIMTALK_TEMPLATE_SPECS: list[dict[str, str]] = [
    {
        "key": "solapi_tpl_staff_contract_req",
        "title": "분당그릴 근로계약서 서명 요청",
        "button_name": "근로계약서 서명하기",
        "button_url": "https://bdgrill.kr/contract?id=#{contract_id}",
        "body": (
            "[#{store_name}] 전자 근로계약서 서명 안내\n\n"
            "안녕하세요, #{emp_name}님.\n"
            "근로조건 확인 및 전자 근로계약서 서명을 요청드립니다.\n\n"
            "• 근로개시일: #{start_date}\n"
            "• 임금조건: #{pay_info}\n\n"
            "아래 버튼을 눌러 인적사항 입력 및 전자서명을 진행해 주시기 바랍니다.\n"
            "※ 본 메시지는 채용 확정 직원에게만 발송됩니다."
        ),
    },
    {
        "key": "solapi_tpl_staff_contract_done",
        "title": "분당그릴 근로계약서 체결 완료",
        "button_name": "근로계약서 확인하기",
        "button_url": "https://bdgrill.kr/contract?id=#{contract_id}",
        "body": (
            "[#{store_name}] 전자 근로계약서 체결 완료\n\n"
            "#{emp_name}님의 전자 근로계약서 서명 및 사본 교부가 완료되었습니다.\n\n"
            "• 근로개시일: #{start_date}\n"
            "• 임금조건: #{pay_info}\n"
            "• 체결일시: #{signed_at}\n\n"
            "아래 버튼에서 체결된 근로계약 내용 및 추가 제출 서류를 언제든 확인하실 수 있습니다."
        ),
    },
    {
        "key": "solapi_tpl_staff_payslip",
        "title": "분당그릴 모바일 급여명세서 안내",
        "button_name": "",
        "button_url": "",
        "body": (
            "[#{store_name}] #{pay_ym} 급여명세서 안내\n\n"
            "#{emp_name}님의 정산분 급여명세서를 교부해 드립니다.\n\n"
            "• 정산기간: #{period_str}\n"
            "• 근무내역: #{work_summary}\n"
            "• 세전합계: #{gross_pay}원\n"
            "• 공제세액: -#{deduct_pay}원\n"
            "• 실입금액: #{net_pay}원\n"
            "• 입금계좌: #{bank_info}\n\n"
            "급여 산출 내역 관련 문의는 매장 관리자에게 연락해 주시기 바랍니다."
        ),
    },
    {
        "key": "solapi_tpl_staff_sched_req",
        "title": "분당그릴 주간 스케줄 신청 안내",
        "button_name": "주간 스케줄 신청하기",
        "button_url": "https://bdgrill.kr/schedule?#{sched_query}",
        "body": (
            "[#{store_name}] 주간 근무 스케줄 신청 안내\n\n"
            "#{emp_name}님, #{week_label} 근무 편성을 위해 출근 가능 시간(또는 휴무 요청)을 제출해 주시기 바랍니다.\n\n"
            "아래 버튼을 누르면 본인 이름이 선택된 신청 화면으로 이동합니다.\n"
            "※ 본 메시지는 #{store_name} 재직 직원에게만 발송됩니다."
        ),
    },
    {
        "key": "solapi_tpl_staff_sched_conf",
        "title": "분당그릴 확정 주간 근무표 안내",
        "button_name": "",
        "button_url": "",
        "body": (
            "[#{store_name}] #{week_label} 확정 근무표 안내\n\n"
            "#{emp_name}님의 확정 출근 일정을 안내해 드립니다.\n\n"
            "• 배정일수: 주 #{shift_count}회\n"
            "• 확정일정:\n"
            "#{shift_lines}\n\n"
            "일정 변동이 필요한 경우 최소 24시간 전 매장 관리자에게 사전 연락해 주시기 바랍니다."
        ),
    },
    {
        "key": "solapi_tpl_staff_health",
        "title": "분당그릴 보건증 및 인사서류 제출 안내",
        "button_name": "보건증·서류 제출하기",
        "button_url": "https://bdgrill.kr/docs?#{docs_query}",
        "body": (
            "[#{store_name}] 보건증 · 인사서류 제출 안내\n\n"
            "#{emp_name}님, 식품위생법 및 인사·세무 관리를 위해 아래 서류 확인 및 제출을 요청드립니다.\n\n"
            "• 확인항목: #{expiry_date} (#{dday_label})\n\n"
            "아래 버튼을 눌러 스마트폰 사진 촬영 또는 파일 선택으로 제출해 주시기 바랍니다.\n"
            "※ 본 메시지는 #{store_name} 근무 직원에게만 발송됩니다."
        ),
    },
]


def normalize_staff_phone(raw: str) -> tuple[str, str]:
    """입력 연락처에서 (숫자만_digits, 하이픈포맷_formatted)을 반환합니다."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 11 and digits.startswith("01"):
        return digits, f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"
    if len(digits) == 10 and digits.startswith("01"):
        return digits, f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    if len(digits) == 8 and not digits.startswith("0"):
        full = "010" + digits
        return full, f"{full[:3]}-{full[3:7]}-{full[7:]}"
    return digits, str(raw or "").strip()


def is_valid_staff_phone(raw: str) -> bool:
    digits, _ = normalize_staff_phone(raw)
    return len(digits) in (10, 11) and digits.startswith("01")


def build_brand_contract_url(contract_id: str, store_name: str = "분당그릴") -> str:
    """직원에게 보낼 공식 브랜드 도메인(bdgrill.kr/contract) 서명/확인 링크를 생성합니다."""
    cid = str(contract_id or "").strip()
    sname = str(store_name or "분당그릴").strip()
    if sname and sname != "분당그릴":
        q = urlencode({"id": cid, "store": sname})
        return f"{BRAND_CONTRACT_URL}?{q}"
    return f"{BRAND_CONTRACT_URL}?{urlencode({'id': cid})}"


def build_brand_schedule_query(
    store_name: str = "분당그릴",
    emp_name: str = "",
    week_str: str = "",
    db_id: str = "",
) -> str:
    params: dict[str, str] = {}
    sname = str(store_name or "분당그릴").strip()
    if sname and sname != "분당그릴":
        params["store"] = sname
    clean_emp = str(emp_name or "").strip()
    if clean_emp:
        params["emp"] = clean_emp
        params["tok"] = make_staff_doc_token(str(db_id or MASTER_DB_ID).strip(), clean_emp)
    if str(week_str or "").strip():
        params["week"] = str(week_str).strip()
    return urlencode(params)


def build_brand_schedule_url(
    store_name: str = "분당그릴",
    emp_name: str = "",
    week_str: str = "",
    db_id: str = "",
) -> str:
    q = build_brand_schedule_query(store_name=store_name, emp_name=emp_name, week_str=week_str, db_id=db_id)
    return f"{BRAND_SCHEDULE_URL}?{q}" if q else BRAND_SCHEDULE_URL


@st.cache_data(ttl=45, show_spinner=False)
def load_staff_phone_map(db_id: str) -> dict[str, str]:
    """
    '파트타임' · '정규직' 명부의 '연락처' 컬럼을 1순위로,
    '근로계약서' 탭에 기록된 '연락처'를 2순위로 통합하여 {이름/실근무자: '010-XXXX-XXXX'} 맵을 반환합니다.
    """
    if not db_id:
        return {}
    phone_map: dict[str, str] = {}
    try:
        ss = get_cached_spreadsheet(db_id)
        res = ss.values_batch_get(["'파트타임'!A:Q", "'정규직'!A:S", "'근로계약서'!A:AI"])
        vrs = res.get("valueRanges", [])
        part_rows = vrs[0].get("values", []) if len(vrs) >= 1 else []
        reg_rows = vrs[1].get("values", []) if len(vrs) >= 2 else []
        con_rows = vrs[2].get("values", []) if len(vrs) >= 3 else []

        # 2순위 먼저 채움 (근로계약서 연락처)
        if len(con_rows) >= 2:
            ch = [str(c).strip() for c in con_rows[0]]
            c_nm_i = ch.index("직원명") if "직원명" in ch else -1
            c_ph_i = ch.index("연락처") if "연락처" in ch else -1
            if c_nm_i >= 0 and c_ph_i >= 0:
                for r in con_rows[1:]:
                    nm = r[c_nm_i].strip() if len(r) > c_nm_i else ""
                    ph = r[c_ph_i].strip() if len(r) > c_ph_i else ""
                    if nm and is_valid_staff_phone(ph):
                        _, fmt = normalize_staff_phone(ph)
                        phone_map[nm] = fmt

        # 1순위 덮어쓰기 (파트타임 · 정규직 명부 연락처)
        for rows in (part_rows, reg_rows):
            if len(rows) < 2:
                continue
            hdr = [str(c).strip() for c in rows[0]]
            nm_i = hdr.index("이름") if "이름" in hdr else -1
            act_i = hdr.index("실근무자") if "실근무자" in hdr else -1
            ph_i = hdr.index("연락처") if "연락처" in hdr else -1
            if nm_i < 0 or ph_i < 0:
                continue
            for r in rows[1:]:
                ph = r[ph_i].strip() if len(r) > ph_i else ""
                if not is_valid_staff_phone(ph):
                    continue
                _, fmt = normalize_staff_phone(ph)
                nm = r[nm_i].strip() if len(r) > nm_i else ""
                act = r[act_i].strip() if (act_i >= 0 and len(r) > act_i) else ""
                if nm:
                    phone_map[nm] = fmt
                if act:
                    phone_map[act] = fmt
    except Exception:
        pass
    return phone_map


def resolve_staff_phone(emp_name: str, direct_phone: str = "", phone_map: dict[str, str] | None = None) -> str:
    """직접 입력된 번호가 유효하면 우선 사용하고, 없으면 명부/계약서 통합 맵에서 조회합니다."""
    if is_valid_staff_phone(direct_phone):
        _, fmt = normalize_staff_phone(direct_phone)
        return fmt
    pmap = phone_map or {}
    nm = str(emp_name or "").strip()
    if nm and nm in pmap:
        return pmap[nm]
    return ""


def build_staff_notify_command(
    *,
    db_id: str,
    store_name: str,
    notify_type: str,
    emp_name: str,
    to_phone: str,
    subject: str,
    sms_text: str,
    tpl_setting_key: str,
    variables: dict[str, str],
    app_cfg: dict | None = None,
) -> tuple[bool, str, dict | None]:
    """단건/다건 공용 SEND_STAFF_NOTIFY 명령 딕셔너리를 조립합니다."""
    digits, _ = normalize_staff_phone(to_phone)
    if not is_valid_staff_phone(digits):
        return False, "유효한 휴대폰 번호가 없습니다.", None

    cfg = app_cfg or {}
    staff_ata_on = str(cfg.get("staff_alimtalk_enabled", "TRUE")).strip().upper() != "FALSE"
    pf_id = str(cfg.get("solapi_kakao_pfid", "") or "").strip()
    template_id = str(cfg.get(tpl_setting_key, "") or "").strip()
    from_phone = str(cfg.get("solapi_sender_phone", "") or "").strip()

    payload = {
        "db_id": db_id,
        "store_name": store_name,
        "notify_type": notify_type,
        "emp_name": str(emp_name or "").strip(),
        "to_phone": digits,
        "from_phone": from_phone,
        "subject": str(subject or f"[{store_name}] 안내")[:40],
        "sms_text": sms_text,
        "alimtalk_enabled": bool(staff_ata_on and pf_id and template_id),
        "pf_id": pf_id,
        "template_id": template_id,
        "variables": variables,
    }
    cmd_item = {
        "target_bot_id": AGENT_BOT_ID,
        "command_type": "SEND_STAFF_NOTIFY",
        "params": json.dumps(payload, ensure_ascii=False),
        "requester": f"인사알림({notify_type})",
        "alimtalk_enabled": payload["alimtalk_enabled"],
    }
    return True, "", cmd_item


def enqueue_staff_notify(
    *,
    db_id: str,
    store_name: str,
    notify_type: str,
    emp_name: str,
    to_phone: str,
    subject: str,
    sms_text: str,
    tpl_setting_key: str,
    variables: dict[str, str],
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    """
    집 미니PC 관제 허브(봇_명령큐: SEND_STAFF_NOTIFY)를 통해
    솔라피 카카오 알림톡(템플릿 등록 시) 또는 LMS/SMS 문자를 즉시 발송 요청합니다.
    """
    ok_b, err_b, cmd_item = build_staff_notify_command(
        db_id=db_id,
        store_name=store_name,
        notify_type=notify_type,
        emp_name=emp_name,
        to_phone=to_phone,
        subject=subject,
        sms_text=sms_text,
        tpl_setting_key=tpl_setting_key,
        variables=variables,
        app_cfg=app_cfg,
    )
    if not ok_b or cmd_item is None:
        return False, err_b

    try:
        cmd_id, _ = enqueue_bot_command(
            db_id=db_id,
            target_bot_id=cmd_item["target_bot_id"],
            command_type=cmd_item["command_type"],
            params=cmd_item["params"],
            requester=cmd_item["requester"],
            write_log=False,
            skip_dedup=True,
        )
        mode_lbl = "알림톡 우선(카카오 검수중엔 문자 자동대체)" if cmd_item["alimtalk_enabled"] else "문자 발송"
        return True, f"{mode_lbl} 요청 완료 ({cmd_id})"
    except Exception as exc:
        return False, str(exc)


# ==============================================================================
# 1. 전자 근로계약서 서명 요청 & 체결 완료(사본 교부)
# ==============================================================================
def enqueue_contract_request_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    contract_id: str,
    pay_type: str,
    pay_amt: int,
    start_date: str,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    cid = str(contract_id).strip()
    contract_param = f"{cid}&store={store_name}" if (store_name and store_name != "분당그릴") else cid
    sign_url = build_brand_contract_url(cid, store_name)
    pay_info = f"{pay_type} {int(pay_amt):,}원"

    sms_text = (
        f"[{s_title}] 전자 근로계약서 서명 안내\n\n"
        f"안녕하세요, {emp_name}님. {s_title} 근무를 환영합니다.\n"
        f"• 근로개시일: {start_date}\n"
        f"• 임금조건: {pay_info}\n\n"
        f"아래 링크를 눌러 인적사항 입력 및 전자서명을 완료해 주세요.\n"
        f"▶ 서명하기: {sign_url}"
    )
    variables = {
        "#{store_name}": s_title,
        "#{emp_name}": emp_name,
        "#{start_date}": str(start_date),
        "#{pay_info}": pay_info,
        "#{contract_id}": contract_param,
    }
    return enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="계약서서명요청",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] 근로계약서 서명 안내",
        sms_text=sms_text,
        tpl_setting_key="solapi_tpl_staff_contract_req",
        variables=variables,
        app_cfg=app_cfg,
    )


def enqueue_contract_completed_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    contract_id: str,
    pay_type: str,
    pay_amt: int,
    start_date: str,
    signed_at: str,
    drive_link: str = "",
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    cid = str(contract_id).strip()
    contract_param = f"{cid}&store={store_name}" if (store_name and store_name != "분당그릴") else cid
    check_url = build_brand_contract_url(cid, store_name)
    pay_info = f"{pay_type} {int(pay_amt):,}원"
    pdf_line = f"\n• PDF 원본: {drive_link}" if drive_link else ""

    sms_text = (
        f"[{s_title}] 전자 근로계약서 체결 및 교부 완료\n\n"
        f"{emp_name}님의 전자 근로계약서 체결이 완료되었습니다.\n"
        f"• 근로개시일: {start_date}\n"
        f"• 임금조건: {pay_info}\n"
        f"• 체결일시: {signed_at[:16]}\n"
        f"• 계약 요약 확인: {check_url}{pdf_line}"
    )
    variables = {
        "#{store_name}": s_title,
        "#{emp_name}": emp_name,
        "#{start_date}": str(start_date),
        "#{pay_info}": pay_info,
        "#{signed_at}": str(signed_at)[:16],
        "#{contract_id}": contract_param,
    }
    return enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="계약서사본교부",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] 근로계약서 체결 완료",
        sms_text=sms_text,
        tpl_setting_key="solapi_tpl_staff_contract_done",
        variables=variables,
        app_cfg=app_cfg,
    )


# ==============================================================================
# 2. 모바일 급여명세서 교부
# ==============================================================================
def enqueue_payslip_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    pay_ym_label: str,
    period_str: str,
    work_summary: str,
    gross_pay: int,
    deduct_pay: int,
    net_pay: int,
    bank_info: str,
    full_slip_text: str,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    variables = {
        "#{store_name}": s_title,
        "#{pay_ym}": pay_ym_label,
        "#{emp_name}": emp_name,
        "#{period_str}": period_str,
        "#{work_summary}": work_summary,
        "#{gross_pay}": f"{int(gross_pay):,}",
        "#{deduct_pay}": f"{int(deduct_pay):,}",
        "#{net_pay}": f"{int(net_pay):,}",
        "#{bank_info}": bank_info or "등록계좌",
    }
    return enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="급여명세서",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] {pay_ym_label} 급여명세서",
        sms_text=full_slip_text,
        tpl_setting_key="solapi_tpl_staff_payslip",
        variables=variables,
        app_cfg=app_cfg,
    )


# ==============================================================================
# 3. 주간 스케줄 신청 링크 발송 & 확정 근무표 개인별 통보
# ==============================================================================
def enqueue_schedule_request_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    week_label: str,
    week_str: str,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    sched_query = build_brand_schedule_query(store_name=store_name, emp_name=emp_name, week_str=week_str, db_id=db_id)
    sched_url = f"{BRAND_SCHEDULE_URL}?{sched_query}" if sched_query else BRAND_SCHEDULE_URL

    sms_text = (
        f"[{s_title}] 주간 근무 스케줄 신청 안내\n\n"
        f"{emp_name}님, {week_label} 근무 스케줄 편성을 위해 출근 가능 시간(또는 휴무 요청)을 제출해 주세요.\n\n"
        f"▶ 바로 신청하기(이름 자동선택):\n{sched_url}"
    )
    variables = {
        "#{store_name}": s_title,
        "#{emp_name}": emp_name,
        "#{week_label}": week_label,
        "#{sched_query}": sched_query,
    }
    return enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="스케줄신청요청",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] 주간 스케줄 신청 안내",
        sms_text=sms_text,
        tpl_setting_key="solapi_tpl_staff_sched_req",
        variables=variables,
        app_cfg=app_cfg,
    )


def enqueue_schedule_confirmed_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    week_label: str,
    shift_lines: str,
    shift_count: int,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    sms_text = (
        f"[{s_title}] {week_label} 확정 근무표 안내\n\n"
        f"{emp_name}님의 확정 출근 일정(주 {shift_count}회)입니다.\n"
        f"{shift_lines}\n\n"
        f"부득이한 변동 사항은 최소 24시간 전 매니저에게 미리 말씀해 주세요."
    )
    variables = {
        "#{store_name}": s_title,
        "#{emp_name}": emp_name,
        "#{week_label}": week_label,
        "#{shift_count}": str(int(shift_count)),
        "#{shift_lines}": shift_lines,
    }
    return enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="확정스케줄통보",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] 확정 주간 근무표 안내",
        sms_text=sms_text,
        tpl_setting_key="solapi_tpl_staff_sched_conf",
        variables=variables,
        app_cfg=app_cfg,
    )


# ==============================================================================
# 4. 보건증 미등록 · 만료 임박 · 경과 및 채용서류 온라인 제출 직통 안내
# ==============================================================================
def enqueue_health_cert_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    expiry_date: str = "",
    days_left: int | None = None,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    docs_query = build_brand_docs_query(
        db_id=db_id,
        store_name=store_name,
        emp_name=emp_name,
        doc_focus="보건증",
    )
    docs_url = f"{BRAND_DOCS_URL}?{docs_query}" if docs_query else BRAND_DOCS_URL

    clean_exp = str(expiry_date or "").strip()
    if not clean_exp or days_left is None:
        exp_disp = "보건증 미등록"
        dday_label = "신규 제출 필요"
        intro_line = f"{emp_name}님, 식품위생법에 따른 보건증(건강진단결과서) 확인이 필요하여 안내해 드립니다."
    else:
        exp_disp = f"만료일 {clean_exp}"
        if days_left < 0:
            dday_label = f"유효기간 {abs(days_left)}일 경과 · 즉시 갱신 필요"
        elif days_left == 0:
            dday_label = "오늘 만료 · 즉시 갱신 필요"
        else:
            dday_label = f"만료 D-{days_left}"
        intro_line = f"{emp_name}님, 식품위생법에 따른 보건증(건강진단결과서) 갱신 시기가 도래하여 안내해 드립니다."

    sms_text = (
        f"[{s_title}] 보건증 온라인 제출 안내\n\n"
        f"{intro_line}\n"
        f"• 현재 상태: {exp_disp} ({dday_label})\n\n"
        f"검진(재발급) 후 아래 링크에서 스마트폰으로 사진만 찍어 올리면 명부에 자동 등록됩니다.\n"
        f"▶ 보건증 바로 제출하기:\n{docs_url}"
    )
    variables = {
        "#{store_name}": s_title,
        "#{emp_name}": emp_name,
        "#{expiry_date}": exp_disp,
        "#{dday_label}": dday_label,
        "#{docs_query}": docs_query,
    }
    ok_res, msg_res = enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="보건증제출안내",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] 보건증 제출 안내",
        sms_text=sms_text,
        tpl_setting_key="solapi_tpl_staff_health",
        variables=variables,
        app_cfg=app_cfg,
    )
    if ok_res:
        record_staff_doc_requests(db_id=db_id, emp_name=emp_name, doc_types=["보건증"], note=dday_label)
    return ok_res, msg_res


# ==============================================================================
# 5. 다건 초고속 일괄 발송 (단 1회 Google Sheets append_rows로 10~20명 0.4초 처리)
# ==============================================================================
def enqueue_payslip_notify_batch(
    *,
    db_id: str,
    store_name: str,
    items: list[dict],
    app_cfg: dict | None = None,
) -> tuple[list[str], list[str]]:
    """
    급여명세서 다건 일괄 큐잉.
    items 원소: {"emp_name", "to_phone", "pay_ym_label", "period_str", "work_summary",
                "gross_pay", "deduct_pay", "net_pay", "bank_info", "full_slip_text"}
    반환: (성공 직원명 리스트, 실패 사유 리스트)
    """
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    cmds = []
    ok_names: list[str] = []
    fail_notes: list[str] = []
    for it in items:
        emp_nm = str(it.get("emp_name") or "").strip()
        pay_ym = str(it.get("pay_ym_label") or "")
        variables = {
            "#{store_name}": s_title,
            "#{pay_ym}": pay_ym,
            "#{emp_name}": emp_nm,
            "#{period_str}": str(it.get("period_str") or ""),
            "#{work_summary}": str(it.get("work_summary") or ""),
            "#{gross_pay}": f"{int(it.get('gross_pay') or 0):,}",
            "#{deduct_pay}": f"{int(it.get('deduct_pay') or 0):,}",
            "#{net_pay}": f"{int(it.get('net_pay') or 0):,}",
            "#{bank_info}": str(it.get("bank_info") or "등록계좌"),
        }
        ok_b, err_b, cmd = build_staff_notify_command(
            db_id=db_id,
            store_name=s_title,
            notify_type="급여명세서",
            emp_name=emp_nm,
            to_phone=str(it.get("to_phone") or ""),
            subject=f"[{s_title}] {pay_ym} 급여명세서",
            sms_text=str(it.get("full_slip_text") or ""),
            tpl_setting_key="solapi_tpl_staff_payslip",
            variables=variables,
            app_cfg=app_cfg,
        )
        if ok_b and cmd is not None:
            cmds.append(cmd)
            ok_names.append(emp_nm)
        else:
            fail_notes.append(f"{emp_nm}({err_b})")

    if cmds:
        try:
            enqueue_bot_commands_batch(db_id=db_id, commands=cmds, write_log=False)
        except Exception as exc:
            return [], fail_notes + [f"{nm}({exc})" for nm in ok_names]
    return ok_names, fail_notes


def enqueue_schedule_request_notify_batch(
    *,
    db_id: str,
    store_name: str,
    week_label: str,
    week_str: str,
    targets: list[dict],
    app_cfg: dict | None = None,
) -> tuple[list[str], list[str]]:
    """주간 스케줄 신청 링크 다건 일괄 큐잉. targets 원소: {'emp_name', 'to_phone'}"""
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    cmds = []
    ok_names: list[str] = []
    fail_notes: list[str] = []
    for t in targets:
        emp_nm = str(t.get("emp_name") or "").strip()
        sched_query = build_brand_schedule_query(store_name=store_name, emp_name=emp_nm, week_str=week_str, db_id=db_id)
        sched_url = f"{BRAND_SCHEDULE_URL}?{sched_query}" if sched_query else BRAND_SCHEDULE_URL
        sms_text = (
            f"[{s_title}] 주간 근무 스케줄 신청 안내\n\n"
            f"{emp_nm}님, {week_label} 근무 스케줄 편성을 위해 출근 가능 시간(또는 휴무 요청)을 제출해 주세요.\n\n"
            f"▶ 바로 신청하기(이름 자동선택):\n{sched_url}"
        )
        variables = {
            "#{store_name}": s_title,
            "#{emp_name}": emp_nm,
            "#{week_label}": week_label,
            "#{sched_query}": sched_query,
        }
        ok_b, err_b, cmd = build_staff_notify_command(
            db_id=db_id,
            store_name=s_title,
            notify_type="스케줄신청요청",
            emp_name=emp_nm,
            to_phone=str(t.get("to_phone") or ""),
            subject=f"[{s_title}] 주간 스케줄 신청 안내",
            sms_text=sms_text,
            tpl_setting_key="solapi_tpl_staff_sched_req",
            variables=variables,
            app_cfg=app_cfg,
        )
        if ok_b and cmd is not None:
            cmds.append(cmd)
            ok_names.append(emp_nm)
        else:
            fail_notes.append(f"{emp_nm}({err_b})")

    if cmds:
        try:
            enqueue_bot_commands_batch(db_id=db_id, commands=cmds, write_log=False)
        except Exception as exc:
            return [], fail_notes + [f"{nm}({exc})" for nm in ok_names]
    return ok_names, fail_notes


def enqueue_schedule_confirmed_notify_batch(
    *,
    db_id: str,
    store_name: str,
    week_label: str,
    targets: list[dict],
    app_cfg: dict | None = None,
) -> tuple[list[str], list[str]]:
    """확정 주간 근무표 다건 일괄 큐잉. targets 원소: {'emp_name', 'to_phone', 'shift_lines', 'shift_count'}"""
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    cmds = []
    ok_names: list[str] = []
    fail_notes: list[str] = []
    for t in targets:
        emp_nm = str(t.get("emp_name") or "").strip()
        shift_cnt = int(t.get("shift_count") or 0)
        shift_lines = str(t.get("shift_lines") or "")
        sms_text = (
            f"[{s_title}] {week_label} 확정 근무표 안내\n\n"
            f"{emp_nm}님의 확정 출근 일정(주 {shift_cnt}회)입니다.\n"
            f"{shift_lines}\n\n"
            f"부득이한 변동 사항은 최소 24시간 전 매니저에게 미리 말씀해 주세요."
        )
        variables = {
            "#{store_name}": s_title,
            "#{emp_name}": emp_nm,
            "#{week_label}": week_label,
            "#{shift_count}": str(shift_cnt),
            "#{shift_lines}": shift_lines,
        }
        ok_b, err_b, cmd = build_staff_notify_command(
            db_id=db_id,
            store_name=s_title,
            notify_type="확정스케줄통보",
            emp_name=emp_nm,
            to_phone=str(t.get("to_phone") or ""),
            subject=f"[{s_title}] 확정 주간 근무표 안내",
            sms_text=sms_text,
            tpl_setting_key="solapi_tpl_staff_sched_conf",
            variables=variables,
            app_cfg=app_cfg,
        )
        if ok_b and cmd is not None:
            cmds.append(cmd)
            ok_names.append(emp_nm)
        else:
            fail_notes.append(f"{emp_nm}({err_b})")

    if cmds:
        try:
            enqueue_bot_commands_batch(db_id=db_id, commands=cmds, write_log=False)
        except Exception as exc:
            return [], fail_notes + [f"{nm}({exc})" for nm in ok_names]
    return ok_names, fail_notes


def enqueue_health_cert_notify_batch(
    *,
    db_id: str,
    store_name: str,
    targets: list[dict],
    app_cfg: dict | None = None,
) -> tuple[list[str], list[str]]:
    """
    보건증 미등록/만료임박 직원 다건 일괄 큐잉 + '직원서류' 시트 '카톡요청' 진행상태 단 1회 일괄 기록.
    targets 원소: {'emp_name', 'to_phone', 'expiry_date', 'days_left', 'gubun'}
    """
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    cmds = []
    req_log_entries = []
    ok_names: list[str] = []
    fail_notes: list[str] = []

    for t in targets:
        emp_nm = str(t.get("emp_name") or "").strip()
        clean_exp = str(t.get("expiry_date") or "").strip()
        days_left = t.get("days_left")
        docs_query = build_brand_docs_query(
            db_id=db_id,
            store_name=store_name,
            emp_name=emp_nm,
            doc_focus="보건증",
        )
        docs_url = f"{BRAND_DOCS_URL}?{docs_query}" if docs_query else BRAND_DOCS_URL

        if not clean_exp or days_left is None:
            exp_disp = "보건증 미등록"
            dday_label = "신규 제출 필요"
            intro_line = f"{emp_nm}님, 식품위생법에 따른 보건증(건강진단결과서) 확인이 필요하여 안내해 드립니다."
        else:
            exp_disp = f"만료일 {clean_exp}"
            if days_left < 0:
                dday_label = f"유효기간 {abs(days_left)}일 경과 · 즉시 갱신 필요"
            elif days_left == 0:
                dday_label = "오늘 만료 · 즉시 갱신 필요"
            else:
                dday_label = f"만료 D-{days_left}"
            intro_line = f"{emp_nm}님, 식품위생법에 따른 보건증(건강진단결과서) 갱신 시기가 도래하여 안내해 드립니다."

        sms_text = (
            f"[{s_title}] 보건증 온라인 제출 안내\n\n"
            f"{intro_line}\n"
            f"• 현재 상태: {exp_disp} ({dday_label})\n\n"
            f"검진(재발급) 후 아래 링크에서 스마트폰으로 사진만 찍어 올리면 명부에 자동 등록됩니다.\n"
            f"▶ 보건증 바로 제출하기:\n{docs_url}"
        )
        variables = {
            "#{store_name}": s_title,
            "#{emp_name}": emp_nm,
            "#{expiry_date}": exp_disp,
            "#{dday_label}": dday_label,
            "#{docs_query}": docs_query,
        }
        ok_b, err_b, cmd = build_staff_notify_command(
            db_id=db_id,
            store_name=s_title,
            notify_type="보건증제출안내",
            emp_name=emp_nm,
            to_phone=str(t.get("to_phone") or ""),
            subject=f"[{s_title}] 보건증 제출 안내",
            sms_text=sms_text,
            tpl_setting_key="solapi_tpl_staff_health",
            variables=variables,
            app_cfg=app_cfg,
        )
        if ok_b and cmd is not None:
            cmds.append(cmd)
            ok_names.append(emp_nm)
            req_log_entries.append({
                "emp_name": emp_nm,
                "doc_types": ["보건증"],
                "gubun": str(t.get("gubun") or ""),
                "note": dday_label,
            })
        else:
            fail_notes.append(f"{emp_nm}({err_b})")

    if cmds:
        try:
            enqueue_bot_commands_batch(db_id=db_id, commands=cmds, write_log=False)
            record_staff_doc_requests_batch(db_id=db_id, entries=req_log_entries)
        except Exception as exc:
            return [], fail_notes + [f"{nm}({exc})" for nm in ok_names]
    return ok_names, fail_notes


def enqueue_docs_request_notify(
    *,
    db_id: str,
    store_name: str,
    emp_name: str,
    to_phone: str,
    needed_docs: list[str] | None = None,
    app_cfg: dict | None = None,
) -> tuple[bool, str]:
    """보건증 · 통장사본 · 신분증 · 가족관계증명서 등 필요한 인사/급여 서류 제출 링크를 발송합니다."""
    s_title = str((app_cfg or {}).get("store_title") or store_name or "분당그릴").strip()
    docs_list = [str(d).strip() for d in (needed_docs or ["보건증", "통장사본", "신분증사본"]) if str(d).strip()]
    focus = "보건증" if docs_list == ["보건증"] else ""
    docs_query = build_brand_docs_query(
        db_id=db_id,
        store_name=store_name,
        emp_name=emp_name,
        doc_focus=focus,
    )
    docs_url = f"{BRAND_DOCS_URL}?{docs_query}" if docs_query else BRAND_DOCS_URL
    joined_docs = ", ".join(docs_list)

    sms_text = (
        f"[{s_title}] 인사 · 급여 서류 온라인 제출 안내\n\n"
        f"안녕하세요, {emp_name}님.\n"
        f"급여 이체 및 매장 위생·세무 관리를 위해 아래 서류 제출을 부탁드립니다.\n"
        f"• 요청 서류: {joined_docs}\n\n"
        f"아래 링크를 누르면 별도 로그인 없이 휴대폰 카메라 촬영으로 15초 만에 제출하실 수 있습니다.\n"
        f"▶ 서류 바로 제출하기:\n{docs_url}"
    )
    variables = {
        "#{store_name}": s_title,
        "#{emp_name}": emp_name,
        "#{expiry_date}": joined_docs,
        "#{dday_label}": "모바일 사진 제출 요청",
        "#{docs_query}": docs_query,
    }
    ok_res, msg_res = enqueue_staff_notify(
        db_id=db_id,
        store_name=s_title,
        notify_type="인사서류제출요청",
        emp_name=emp_name,
        to_phone=to_phone,
        subject=f"[{s_title}] 서류 제출 안내",
        sms_text=sms_text,
        tpl_setting_key="solapi_tpl_staff_health",
        variables=variables,
        app_cfg=app_cfg,
    )
    if ok_res:
        record_staff_doc_requests(db_id=db_id, emp_name=emp_name, doc_types=docs_list, note="모바일 제출 요청")
    return ok_res, msg_res
