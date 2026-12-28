"""
================================================================================
[파일명] views/staff.py
[역할] 관리자/매니저 전용 '직원 명부(1클릭 모던 테이블 · 팝업 등록/관리) · 보건증 · 전자 근로계약서' 페이지
================================================================================
"""

from __future__ import annotations

import datetime
import html
import importlib
import re
import pandas as pd
import streamlit as st

import staff_doc_utils as _sdu_mod
import staff_alimtalk_utils as _sau_mod

if not hasattr(_sdu_mod, "extract_legacy_contract_map"):
    _sdu_mod = importlib.reload(_sdu_mod)
if not hasattr(_sau_mod, "enqueue_health_cert_notify_batch"):
    _sau_mod = importlib.reload(_sau_mod)

from contract_utils import (
    create_new_contract,
    delete_contract_by_id,
    extract_birth_and_age_from_rrn,
    load_all_contracts,
)
from staff_alimtalk_utils import (
    build_brand_contract_url,
    enqueue_contract_completed_notify,
    enqueue_contract_request_notify,
    enqueue_docs_request_notify,
    enqueue_health_cert_notify,
    enqueue_health_cert_notify_batch,
    is_valid_staff_phone,
    load_staff_phone_map,
    normalize_staff_phone,
    resolve_staff_phone,
)
from staff_doc_utils import (
    STAFF_DOCS_TAB,
    build_brand_docs_url,
    calc_health_expiry_from_exam,
    extract_legacy_contract_map,
    load_staff_docs_map,
    load_staff_payroll_insights,
    parse_staff_docs_rows,
    record_legacy_contract_confirmations,
    save_and_upload_staff_document,
    summarize_doc_progress_for_staff,
    summarize_latest_docs_for_staff,
)
from store_registry import (
    bump_db_cache_version,
    dispatch_telegram_alert,
    get_cached_spreadsheet,
    get_db_cache_version,
    kst_today,
    load_all_stores,
    load_store_settings,
)
from ui_styles import (
    apply_base_theme,
    clean_account_digits,
    format_hhmm4,
    format_iso_date8,
    format_kr_phone,
    format_kr_rrn,
    render_auth_gate,
    render_page_header,
    render_section_banner,
)

STORES = load_all_stores()

PART_COLS = [
    "입사일자", "퇴사일자", "이름", "실근무자", "주민번호",
    "은행명", "계좌번호", "시급", "상태", "메모",
    "이메일", "텔레그램ID", "보건증만료일", "연락처",
]
REG_COLS = [
    "입사일자", "퇴사일자", "이름", "실근무자", "주민번호",
    "은행명", "계좌번호", "계약급여", "제세금", "계산급여",
    "상태", "메모", "이메일", "텔레그램ID", "보건증만료일", "연락처",
]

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


# ==============================================================================
# 1클릭 반응형 직원 명부 CCv2 컴포넌트
#   - PC/태블릿: 다이어트 압축 테이블 + 좌측 '직원명' 틀고정(Sticky)
#   - 핸드폰/좁은창: 가로 스크롤 0% 2줄 컴팩트 카드 리스트 + 원터치 통화/계좌복사
# ==============================================================================
_ROSTER_HTML = """
<div id="sr-root" class="sr-outer"></div>
"""

_ROSTER_CSS = """
:host {
  display: block;
  width: 100%;
  font-family: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
}
* { box-sizing: border-box; }
.sr-outer {
  width: 100%;
  container-type: inline-size;
  container-name: srbox;
}
.sr-desktop-wrap {
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  background: #FFFFFF;
  border: 1px solid #CBD5E1;
  border-radius: 10px;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
}
.sr-mobile-list {
  display: none;
  width: 100%;
  background: #FFFFFF;
  border: 1px solid #CBD5E1;
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
}

/* ---- PC / 태블릿 압축 테이블 + 좌측 직원명 Sticky 틀고정 ---- */
table.sr-tbl {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.84rem;
  color: #0F172A;
}
table.sr-tbl thead th {
  background: #F8FAFC;
  color: #475569;
  font-size: 0.76rem;
  font-weight: 800;
  text-align: left;
  padding: 9px 10px;
  border-bottom: 1.5px solid #E2E8F0;
  white-space: nowrap;
}
table.sr-tbl thead th.r { text-align: right; }
table.sr-tbl thead th.c { text-align: center; }
table.sr-tbl thead th.sticky-col {
  position: sticky;
  left: 0;
  z-index: 4;
  background: #F8FAFC;
  border-right: 1px solid #E2E8F0;
}

table.sr-tbl tbody tr {
  cursor: pointer;
  transition: background-color 0.1s ease;
}
table.sr-tbl tbody td {
  padding: 8px 10px;
  vertical-align: middle;
  white-space: nowrap;
  border-bottom: 1px solid #EEF2F6;
  background: #FFFFFF;
}
table.sr-tbl tbody tr:last-child td {
  border-bottom: none;
}
table.sr-tbl tbody td.sticky-col {
  position: sticky;
  left: 0;
  z-index: 3;
  border-right: 1px solid #EEF2F6;
}
table.sr-tbl tbody tr:hover td {
  background: #F1F5F9;
}
table.sr-tbl tbody tr.hlth-miss td {
  background: #FEFCE8;
}
table.sr-tbl tbody tr.hlth-miss td.sticky-col {
  box-shadow: inset 4px 0 0 #F59E0B;
}
table.sr-tbl tbody tr.hlth-miss:hover td {
  background: #FEF9C3;
}
table.sr-tbl tbody tr.hlth-warn td {
  background: #FFF7ED;
}
table.sr-tbl tbody tr.hlth-warn td.sticky-col {
  box-shadow: inset 4px 0 0 #EA580C;
}
table.sr-tbl tbody tr.hlth-warn:hover td {
  background: #FFEDD5;
}
table.sr-tbl tbody tr.hlth-exp td {
  background: #FFF1F2;
}
table.sr-tbl tbody tr.hlth-exp td.sticky-col {
  box-shadow: inset 4px 0 0 #E11D48;
}
table.sr-tbl tbody tr.hlth-exp:hover td {
  background: #FFE4E6;
}
table.sr-tbl tbody tr.retired td {
  background: #FAFAFA;
  color: #64748B;
}
table.sr-tbl tbody tr.retired:hover td {
  background: #F1F5F9;
}
table.sr-tbl tbody td.r {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
table.sr-tbl tbody td.c {
  text-align: center;
}

.sr-name-cell {
  display: flex;
  align-items: center;
  gap: 5px;
}
.sr-nm {
  font-weight: 800;
  color: #0F172A;
  font-size: 0.9rem;
}
tr.retired .sr-nm, .sr-m-card.retired .sr-nm {
  color: #64748B;
}
.sr-sub-tag {
  display: inline-block;
  font-size: 0.7rem;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 999px;
  background: #F1F5F9;
  color: #475569;
  border: 1px solid #CBD5E1;
}
.sr-ret-tag {
  background: #F1F5F9;
  color: #64748B;
  border-color: #CBD5E1;
}
.sr-phone-link {
  font-weight: 700;
  color: #1E293B;
  text-decoration: none;
  font-variant-numeric: tabular-nums;
}
.sr-phone-link:hover {
  color: #1D4ED8;
  text-decoration: underline;
}
.sr-muted {
  color: #94A3B8;
  font-size: 0.78rem;
}
.sr-pay {
  font-weight: 800;
  color: #0F172A;
  font-variant-numeric: tabular-nums;
}
.sr-pay-net {
  font-weight: 800;
  color: #1D4ED8;
  font-variant-numeric: tabular-nums;
}
.sr-pay-sub {
  display: inline-block;
  margin-left: 4px;
  font-size: 0.72rem;
  font-weight: 600;
  color: #64748B;
}
.sr-acct-wrap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-variant-numeric: tabular-nums;
}
.sr-copy-btn {
  border: 1px solid #CBD5E1;
  background: #FFFFFF;
  color: #475569;
  border-radius: 5px;
  padding: 2px 6px;
  font-size: 0.71rem;
  font-weight: 700;
  cursor: pointer;
  font-family: inherit;
}
.sr-copy-btn:hover {
  background: #EFF6FF;
  color: #1D4ED8;
  border-color: #93C5FD;
}
.sr-copy-btn.copied {
  background: #ECFDF5;
  color: #047857;
  border-color: #6EE7B7;
}
.sr-cell-inline {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.sr-con-pill {
  display: inline-flex;
  align-items: center;
  font-size: 0.75rem;
  font-weight: 800;
  padding: 2px 8px;
  border-radius: 999px;
  line-height: 1.35;
}
.sr-con-done {
  background: #ECFDF5;
  color: #047857;
  border: 1px solid #A7F3D0;
}
.sr-con-legacy {
  background: #F0FDF4;
  color: #15803D;
  border: 1px solid #BBF7D0;
}
.sr-con-wait-static {
  background: #FFFBEB;
  color: #B45309;
  border: 1px solid #FDE68A;
}
.sr-act-pill {
  display: inline-flex;
  align-items: center;
  font-family: inherit;
  font-size: 0.75rem;
  font-weight: 800;
  padding: 2px 8px;
  border-radius: 999px;
  line-height: 1.35;
  cursor: pointer;
  font-variant-numeric: tabular-nums;
  transition: transform 0.08s ease, background-color 0.1s ease, box-shadow 0.1s ease;
}
.sr-act-pill:hover {
  transform: translateY(-0.5px);
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.1);
}
.sr-con-miss-btn {
  background: #FFF1F2;
  color: #BE123C;
  border: 1px solid #FDA4AF;
}
.sr-con-miss-btn:hover {
  background: #FFE4E6;
  border-color: #FB7185;
}
.sr-con-wait-btn {
  background: #FFFBEB;
  color: #B45309;
  border: 1px solid #F59E0B;
}
.sr-con-wait-btn:hover {
  background: #FEF3C7;
}
.sr-hlth {
  display: inline-block;
  font-size: 0.75rem;
  font-weight: 700;
  padding: 2px 8px;
  border-radius: 999px;
  font-variant-numeric: tabular-nums;
}
.sr-hlth-ok {
  color: #334155;
  background: #F8FAFC;
  border: 1px solid #E2E8F0;
}
.sr-hlth-miss-btn {
  color: #92400E;
  background: #FEF3C7;
  border: 1px solid #F59E0B;
}
.sr-hlth-miss-btn:hover {
  background: #FDE68A;
}
.sr-hlth-req-btn {
  color: #B45309;
  background: #FFFBEB;
  border: 1px solid #F59E0B;
}
.sr-hlth-req-btn:hover {
  background: #FEF3C7;
}
.sr-hlth-warn-btn {
  color: #9A3412;
  background: #FFEDD5;
  border: 1px solid #FB923C;
}
.sr-hlth-warn-btn:hover {
  background: #FED7AA;
}
.sr-hlth-exp-btn {
  color: #991B1B;
  background: #FEE2E2;
  border: 1px solid #EF4444;
}
.sr-hlth-exp-btn:hover {
  background: #FECACA;
}
.sr-hlth-miss-ret {
  color: #94A3B8;
  font-size: 0.76rem;
}
.sr-pdf-link {
  display: inline-flex;
  align-items: center;
  border: 1px solid #BFDBFE;
  background: #EFF6FF;
  color: #1D4ED8;
  border-radius: 5px;
  padding: 2px 5px;
  font-size: 0.7rem;
  font-weight: 800;
  text-decoration: none;
  line-height: 1.25;
}
.sr-pdf-link:hover {
  background: #DBEAFE;
  border-color: #93C5FD;
}
.sr-meta-cell {
  max-width: 155px;
  overflow: hidden;
  text-overflow: ellipsis;
  color: #64748B;
  font-size: 0.77rem;
  font-variant-numeric: tabular-nums;
}
.sr-manage-btn {
  border: 1px solid #CBD5E1;
  background: #FFFFFF;
  color: #0F172A;
  border-radius: 6px;
  padding: 4px 9px;
  font-size: 0.77rem;
  font-weight: 800;
  cursor: pointer;
  transition: all 0.1s ease;
}
table.sr-tbl tbody tr:hover .sr-manage-btn {
  background: #0F172A;
  border-color: #0F172A;
  color: #FFFFFF;
}

/* ---- 모바일 · 작은 화면 2줄 카드 리스트 (가로 스크롤 0%) ---- */
.sr-m-card {
  padding: 10px 12px;
  border-bottom: 1px solid #EEF2F6;
  background: #FFFFFF;
  cursor: pointer;
  transition: background-color 0.1s ease;
}
.sr-m-card:last-child {
  border-bottom: none;
}
.sr-m-card:active {
  background: #F1F5F9;
}
.sr-m-card.hlth-miss {
  background: #FEFCE8;
  box-shadow: inset 4px 0 0 #F59E0B;
}
.sr-m-card.hlth-warn {
  background: #FFF7ED;
  box-shadow: inset 4px 0 0 #EA580C;
}
.sr-m-card.hlth-exp {
  background: #FFF1F2;
  box-shadow: inset 4px 0 0 #E11D48;
}
.sr-m-card.retired {
  background: #FAFAFA;
  color: #64748B;
}
.sr-m-row1 {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  flex-wrap: wrap;
}
.sr-m-who {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-wrap: wrap;
  min-width: 0;
}
.sr-m-dot {
  color: #CBD5E1;
  font-weight: 700;
}
.sr-m-badges {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  justify-content: flex-end;
  margin-left: auto;
}
.sr-m-row2 {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-top: 6px;
}
.sr-m-sub {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  min-width: 0;
}
.sr-m-tel {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 0.79rem;
  font-weight: 700;
  color: #1E293B;
  text-decoration: none;
  font-variant-numeric: tabular-nums;
  background: rgba(241, 245, 249, 0.85);
  border: 1px solid #E2E8F0;
  border-radius: 6px;
  padding: 2px 7px;
}
.sr-m-tel:active {
  background: #DBEAFE;
  color: #1D4ED8;
}
.sr-m-acct-btn {
  padding: 2px 7px;
  font-size: 0.74rem;
  border-radius: 6px;
}
.sr-m-chev {
  font-size: 0.75rem;
  font-weight: 700;
  color: #64748B;
  white-space: nowrap;
  flex-shrink: 0;
}
.sr-m-memo {
  margin-top: 5px;
  font-size: 0.74rem;
  color: #64748B;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 768px) {
  .sr-desktop-wrap { display: none; }
  .sr-mobile-list { display: block; }
}
@container srbox (max-width: 700px) {
  .sr-desktop-wrap { display: none; }
  .sr-mobile-list { display: block; }
}
"""

_ROSTER_JS = """
const BOUND = new WeakSet();

const SHORT_BANK_MAP = {
  "카카오뱅크": "카카오",
  "토스뱅크": "토스",
  "케이뱅크": "케이",
  "신한은행": "신한",
  "우리은행": "우리",
  "하나은행": "하나",
  "IBK기업은행": "IBK기업",
  "새마을금고": "새마을",
  "대구은행(iM뱅크)": "iM뱅크",
  "SC제일은행": "SC제일",
  "부산은행": "부산",
  "광주은행": "광주",
  "전북은행": "전북",
  "경남은행": "경남",
  "수협은행": "수협",
};

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function shortBank(b) {
  const s = String(b || "").trim();
  return SHORT_BANK_MAP[s] || s;
}

function shortDate(d) {
  const s = String(d || "").trim();
  if (/^[0-9]{4}-[0-9]{2}-[0-9]{2}/.test(s)) {
    return s.slice(2, 10).replace(/-/g, ".");
  }
  return s;
}

function phoneDigits(p) {
  return String(p || "").replace(/[^0-9]/g, "");
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector("#sr-root");
  if (!root) return;

  const d = data || {};
  const kind = String(d.kind || "파트타임");
  const isReg = Boolean(d.is_reg);
  const showRetireCol = Boolean(d.show_retire);
  const rows = Array.isArray(d.rows) ? d.rows : [];

  const payHeader = isReg ? `<th class="r">실지급 (세전)</th>` : `<th class="r">시급</th>`;
  const headCols = `
    <th class="sticky-col">직원명</th>
    <th>연락처</th>
    ${payHeader}
    <th>입금계좌</th>
    <th>근로계약서</th>
    <th>보건증</th>
    <th>입사${showRetireCol ? "/퇴사" : ""} · 메모</th>
    <th class="c">관리</th>
  `;

  let bodyHtml = "";
  let mobileHtml = "";

  rows.forEach((r) => {
    const isRet = r.status === "퇴사";
    let rowCls = "";
    if (isRet) {
      rowCls = "retired";
    } else if (r.health_state === "exp") {
      rowCls = "hlth-exp";
    } else if (r.health_state === "warn") {
      rowCls = "hlth-warn";
    } else if (r.health_state === "miss") {
      rowCls = "hlth-miss";
    }
    const actBadge = r.actual ? `<span class="sr-sub-tag">실근무:${esc(r.actual)}</span>` : "";
    const retBadge = isRet ? `<span class="sr-sub-tag sr-ret-tag">퇴사</span>` : "";

    const pDigits = phoneDigits(r.phone);
    const phHtml = r.phone
      ? `<a class="sr-phone-link" href="tel:${esc(pDigits)}" data-ext-link="1" title="클릭/터치 시 전화 연결">${esc(r.phone)}</a>`
      : `<span class="sr-muted">미등록</span>`;

    let payCells = "";
    if (isReg) {
      const regTip = `계약 ${r.cpay_fmt} / 제세금 ${r.tax_fmt} / 실지급 ${r.net_fmt}`;
      const grossShort = r.cpay_short ? `<span class="sr-pay-sub">(${esc(r.cpay_short)})</span>` : "";
      payCells = `<td class="r" title="${esc(regTip)}"><span class="sr-pay-net">${esc(r.net_fmt)}</span>${grossShort}</td>`;
    } else {
      payCells = `<td class="r sr-pay">${esc(r.wage_fmt)}</td>`;
    }

    const acctFull = [r.bank, r.account].filter(Boolean).join(" ").trim();
    const sBank = shortBank(r.bank);
    const acctDisp = [sBank, r.account].filter(Boolean).join(" ").trim();
    const acctHtml = acctFull
      ? `<span class="sr-acct-wrap" title="${esc(acctFull)}"><span>${esc(acctDisp)}</span><button type="button" class="sr-copy-btn" data-copy="${esc(acctFull)}" data-default-lbl="복사" title="계좌 복사">복사</button></span>`
      : `<span class="sr-muted">-</span>`;

    const conPdfBtn = r.con_pdf
      ? `<a class="sr-pdf-link" href="${esc(r.con_pdf)}" target="_blank" rel="noopener noreferrer" data-ext-link="1" title="계약서 PDF 새 창 열기">PDF ↗</a>`
      : "";
    let conInner = `<span class="sr-muted">-</span>`;
    let mConInner = "";
    if (r.con_state === "done" || r.con_state === "paper_pdf") {
      const mConShort = r.con_state === "paper_pdf" ? "✓서면" : "✓계약";
      conInner = `<span class="sr-con-pill sr-con-done">${esc(r.con_label)}</span>${conPdfBtn}`;
      mConInner = `<span class="sr-con-pill sr-con-done">${mConShort}</span>${conPdfBtn}`;
    } else if (r.con_state === "legacy") {
      conInner = `<span class="sr-con-pill sr-con-legacy" title="기존(종이) 근로계약 체결 확인됨">${esc(r.con_label)}</span>${conPdfBtn}`;
      mConInner = `<span class="sr-con-pill sr-con-legacy">✓기존계약</span>`;
    } else if (r.con_state === "wait") {
      conInner = isRet
        ? `<span class="sr-con-pill sr-con-wait-static">📤 ${esc(r.con_label)}</span>`
        : `<button type="button" class="sr-act-pill sr-con-wait-btn" data-cell-act="resend_contract" title="클릭하여 근로계약서 서명 링크 카톡 재발송">📤 ${esc(r.con_label)}</button>`;
      mConInner = isRet
        ? `<span class="sr-con-pill sr-con-wait-static">📤서명대기</span>`
        : `<button type="button" class="sr-act-pill sr-con-wait-btn" data-cell-act="resend_contract">📤서명대기</button>`;
    } else if (!isRet) {
      conInner = `<button type="button" class="sr-act-pill sr-con-miss-btn" data-cell-act="issue_contract" title="클릭하여 전자 근로계약서 바로 발급·발송">⚠️ 미계약</button>`;
      mConInner = `<button type="button" class="sr-act-pill sr-con-miss-btn" data-cell-act="issue_contract">⚠️미계약</button>`;
    }
    const conHtml = `<span class="sr-cell-inline">${conInner}</span>`;

    const hlthPdfBtn = r.health_pdf
      ? `<a class="sr-pdf-link" href="${esc(r.health_pdf)}" target="_blank" rel="noopener noreferrer" data-ext-link="1" title="보건증 원본 새 창 열기">원본 ↗</a>`
      : "";
    let hlthInner = `<span class="sr-hlth-miss-ret">-</span>`;
    let mHlthInner = "";
    const shortHDate = shortDate(r.health_label);
    const dMatch = String(r.health_label || "").match(/[(]D-[0-9]+[)]/);
    const warnShort = dMatch ? `보건증 ${dMatch[0].slice(1, -1)}` : `보건증 ${shortHDate}`;

    if (isRet) {
      if (r.health_state !== "miss") {
        hlthInner = `<span class="sr-hlth sr-hlth-ok">${esc(r.health_label)}</span>${hlthPdfBtn}`;
        mHlthInner = `<span class="sr-hlth sr-hlth-ok">보건증 ${esc(shortHDate)}</span>${hlthPdfBtn}`;
      }
    } else if (r.health_req_pending) {
      hlthInner = `<button type="button" class="sr-act-pill sr-hlth-req-btn" data-cell-act="open_docs" title="${esc(r.health_req_title || "클릭하여 서류함 열기")}">📤 ${esc(r.health_req_label)}</button>${hlthPdfBtn}`;
      mHlthInner = `<button type="button" class="sr-act-pill sr-hlth-req-btn" data-cell-act="open_docs">📤보건증대기</button>${hlthPdfBtn}`;
    } else if (r.health_state === "exp") {
      hlthInner = `<button type="button" class="sr-act-pill sr-hlth-exp-btn" data-cell-act="open_docs" title="클릭하여 보건증 갱신 링크 발송 또는 직접 등록">🚨 ${esc(r.health_label)}</button>${hlthPdfBtn}`;
      mHlthInner = `<button type="button" class="sr-act-pill sr-hlth-exp-btn" data-cell-act="open_docs">🚨보건증만료</button>${hlthPdfBtn}`;
    } else if (r.health_state === "warn") {
      hlthInner = `<button type="button" class="sr-act-pill sr-hlth-warn-btn" data-cell-act="open_docs" title="클릭하여 보건증 갱신 링크 발송 또는 직접 등록">⚠️ ${esc(r.health_label)}</button>${hlthPdfBtn}`;
      mHlthInner = `<button type="button" class="sr-act-pill sr-hlth-warn-btn" data-cell-act="open_docs">⚠️${esc(warnShort)}</button>${hlthPdfBtn}`;
    } else if (r.health_state === "miss") {
      hlthInner = `<button type="button" class="sr-act-pill sr-hlth-miss-btn" data-cell-act="open_docs" title="클릭하여 보건증 제출 링크 발송 또는 직접 등록">⚠️ 미등록</button>`;
      mHlthInner = `<button type="button" class="sr-act-pill sr-hlth-miss-btn" data-cell-act="open_docs">⚠️보건증미등록</button>`;
    } else {
      hlthInner = `<span class="sr-hlth sr-hlth-ok">${esc(r.health_label)}</span>${hlthPdfBtn}`;
      mHlthInner = `<span class="sr-hlth sr-hlth-ok">보건증 ${esc(shortHDate)}</span>${hlthPdfBtn}`;
    }
    const hlthHtml = `<span class="sr-cell-inline">${hlthInner}</span>`;

    const sJoin = shortDate(r.join_date);
    const sRet = shortDate(r.retire_date);
    const dateSpan = showRetireCol && r.retire_date
      ? `${sJoin}→${sRet}`
      : (sJoin || "-");
    const metaParts = [dateSpan];
    if (r.memo) metaParts.push(r.memo);
    const metaTxt = metaParts.join(" · ");
    const metaTip = [r.join_date ? `입사: ${r.join_date}` : "", r.retire_date ? `퇴사: ${r.retire_date}` : "", r.memo || ""].filter(Boolean).join(" / ");

    bodyHtml += `
      <tr class="${rowCls}" data-row-item="1" data-sheet-row="${r.sheet_row}" data-kind="${esc(kind)}">
        <td class="sticky-col">
          <div class="sr-name-cell">
            <span class="sr-nm">${esc(r.name)}</span>
            ${actBadge}${retBadge}
          </div>
        </td>
        <td>${phHtml}</td>
        ${payCells}
        <td>${acctHtml}</td>
        <td>${conHtml}</td>
        <td>${hlthHtml}</td>
        <td class="sr-meta-cell" title="${esc(metaTip)}">${esc(metaTxt)}</td>
        <td class="c">
          <button type="button" class="sr-manage-btn" data-manage-row="${r.sheet_row}">관리</button>
        </td>
      </tr>
    `;

    /* ---- 모바일 2줄 컴팩트 카드 ---- */
    const mTelHtml = r.phone
      ? `<a class="sr-m-tel" href="tel:${esc(pDigits)}" data-ext-link="1">📞 ${esc(r.phone)}</a>`
      : `<span class="sr-muted">연락처 미등록</span>`;
    const mAcctLbl = sBank ? `🏦 ${sBank} 계좌복사` : "🏦 계좌복사";
    const mAcctHtml = acctFull
      ? `<button type="button" class="sr-copy-btn sr-m-acct-btn" data-copy="${esc(acctFull)}" data-default-lbl="${esc(mAcctLbl)}" title="${esc(acctFull)}">${esc(mAcctLbl)}</button>`
      : `<span class="sr-muted">계좌 미등록</span>`;
    const mPayHtml = isReg
      ? `<span class="sr-pay-net">${esc(r.net_fmt)}</span>`
      : `<span class="sr-pay">${esc(r.wage_fmt)}</span>`;

    const mExtraParts = [];
    if (showRetireCol && r.retire_date) {
      mExtraParts.push(`${sJoin}→${sRet}`);
    }
    if (r.memo) {
      mExtraParts.push(r.memo);
    }
    const mMemoHtml = mExtraParts.length > 0
      ? `<div class="sr-m-memo">${esc(mExtraParts.join(" · "))}</div>`
      : "";

    mobileHtml += `
      <div class="sr-m-card ${rowCls}" data-row-item="1" data-sheet-row="${r.sheet_row}" data-kind="${esc(kind)}">
        <div class="sr-m-row1">
          <div class="sr-m-who">
            <span class="sr-nm">${esc(r.name)}</span>
            ${actBadge}${retBadge}
            <span class="sr-m-dot">·</span>
            ${mPayHtml}
          </div>
          <div class="sr-m-badges">
            ${mConInner}
            ${mHlthInner}
          </div>
        </div>
        <div class="sr-m-row2">
          <div class="sr-m-sub">
            ${mTelHtml}
            ${mAcctHtml}
          </div>
          <span class="sr-m-chev">관리 ›</span>
        </div>
        ${mMemoHtml}
      </div>
    `;
  });

  root.innerHTML = `
    <div class="sr-desktop-wrap">
      <table class="sr-tbl">
        <thead><tr>${headCols}</tr></thead>
        <tbody>${bodyHtml}</tbody>
      </table>
    </div>
    <div class="sr-mobile-list">
      ${mobileHtml}
    </div>
  `;

  if (!BOUND.has(root)) {
    BOUND.add(root);
    const copyText = (txt) => {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        return navigator.clipboard.writeText(txt);
      }
      return new Promise((resolve, reject) => {
        try {
          const ta = document.createElement("textarea");
          ta.value = txt;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          document.body.removeChild(ta);
          resolve();
        } catch (err) {
          reject(err);
        }
      });
    };

    root.addEventListener("click", (e) => {
      const extLink = e.target.closest("[data-ext-link]");
      if (extLink) {
        e.stopPropagation();
        return;
      }

      const copyBtn = e.target.closest("[data-copy]");
      if (copyBtn) {
        e.preventDefault();
        e.stopPropagation();
        const txt = copyBtn.getAttribute("data-copy") || "";
        const defLbl = copyBtn.getAttribute("data-default-lbl") || "복사";
        if (txt) {
          copyText(txt).then(() => {
            copyBtn.textContent = "✓ 복사됨";
            copyBtn.classList.add("copied");
            setTimeout(() => {
              copyBtn.textContent = defLbl;
              copyBtn.classList.remove("copied");
            }, 1300);
          }).catch(() => {});
        }
        return;
      }

      const cellActBtn = e.target.closest("[data-cell-act]");
      if (cellActBtn) {
        e.preventDefault();
        e.stopPropagation();
        const rowActEl = cellActBtn.closest("[data-row-item]");
        if (!rowActEl) return;
        const sheetRowAct = parseInt(rowActEl.getAttribute("data-sheet-row") || "0", 10);
        const rowKindAct = rowActEl.getAttribute("data-kind") || "";
        const actType = cellActBtn.getAttribute("data-cell-act") || "manage";
        if (sheetRowAct > 0) {
          setTriggerValue("clicked", {
            kind: rowKindAct,
            sheet_row: sheetRowAct,
            action: actType,
            ts: Date.now(),
          });
        }
        return;
      }

      const rowEl = e.target.closest("[data-row-item]");
      if (!rowEl) return;
      const sheetRow = parseInt(rowEl.getAttribute("data-sheet-row") || "0", 10);
      const rowKind = rowEl.getAttribute("data-kind") || "";
      if (sheetRow > 0) {
        setTriggerValue("clicked", {
          kind: rowKind,
          sheet_row: sheetRow,
          action: "manage",
          ts: Date.now(),
        });
      }
    });
  }
}
"""


def _get_roster_component():
    return st.components.v2.component(
        "bdgrill_staff_roster_table_v4",
        html=_ROSTER_HTML,
        css=_ROSTER_CSS,
        js=_ROSTER_JS,
    )


def mount_staff_roster_table(
    *,
    kind: str,
    rows: list[dict],
    is_reg: bool,
    show_retire: bool,
    key: str,
):
    comp = _get_roster_component()
    return comp(
        key=key,
        data={
            "kind": kind,
            "is_reg": is_reg,
            "show_retire": show_retire,
            "rows": rows,
        },
        width="stretch",
        on_clicked_change=lambda: None,
    )


# ==============================================================================
# 유틸리티 & 단일 행 안전 CRUD 백엔드
# ==============================================================================
def clean_int(val) -> int:
    if pd.isna(val) or val is None or str(val).strip() == "":
        return 0
    digits = re.sub(r"[^\d.-]", "", str(val))
    try:
        return int(round(float(digits)))
    except ValueError:
        return 0


def normalize_bank_name(bank_str: str) -> str:
    b = str(bank_str or "").strip()
    if not b:
        return ""
    return BANK_ALIAS_MAP.get(b, b)


def format_ssn(ssn_str) -> str:
    digits = re.sub(r"\D", "", str(ssn_str or "").strip())
    if len(digits) == 13:
        return f"{digits[:6]}-{digits[6:]}"
    return str(ssn_str or "").strip()


def _ssn_digits(ssn_str) -> str:
    d = re.sub(r"\D", "", str(ssn_str or "").strip())
    return d if len(d) == 13 else ""


def _norm_date_text(s: str) -> str:
    t = str(s or "").strip()
    digits = re.sub(r"\D", "", t)
    if len(digits) == 8:
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return t


def _parse_iso_date_safe(s: str, fallback: datetime.date | None = None) -> datetime.date:
    norm = _norm_date_text(s)
    if norm:
        try:
            return datetime.date.fromisoformat(norm[:10])
        except Exception:
            pass
    return fallback or kst_today()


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


def _parse_staff_tab_rows(rows: list, expected_cols: list, is_reg: bool = False) -> pd.DataFrame:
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


@st.cache_data(ttl=120, show_spinner=False)
def load_staff_page_bundle(db_id: str, cache_ver: int = 0):
    """
    파트타임 · 정규직 · 근로계약서 · 직원서류 4개 탭을 단 1회 values_batch_get으로 통합 로드합니다.
    (기존 5회 개별 HTTP 호출 ~2.0초 → 1회 HTTP 호출 ~0.35초)
    """
    _ = cache_ver
    db_ss = get_cached_spreadsheet(db_id)
    part_rows: list = []
    reg_rows: list = []
    con_rows: list = []
    doc_rows: list = []

    try:
        res = db_ss.values_batch_get([
            "'파트타임'!A:Z",
            "'정규직'!A:Z",
            "'근로계약서'!A:AI",
            f"'{STAFF_DOCS_TAB}'!A:K",
        ])
        vrs = res.get("valueRanges", [])
        part_rows = vrs[0].get("values", []) if len(vrs) >= 1 else []
        reg_rows = vrs[1].get("values", []) if len(vrs) >= 2 else []
        con_rows = vrs[2].get("values", []) if len(vrs) >= 3 else []
        doc_rows = vrs[3].get("values", []) if len(vrs) >= 4 else []
    except Exception:
        # 신규 매장에 '직원서류' 또는 '근로계약서' 탭이 아직 생성되기 전인 경우 폴백
        try:
            res3 = db_ss.values_batch_get(["'파트타임'!A:Z", "'정규직'!A:Z", "'근로계약서'!A:AI"])
            vrs3 = res3.get("valueRanges", [])
            part_rows = vrs3[0].get("values", []) if len(vrs3) >= 1 else []
            reg_rows = vrs3[1].get("values", []) if len(vrs3) >= 2 else []
            con_rows = vrs3[2].get("values", []) if len(vrs3) >= 3 else []
        except Exception:
            titles = {s.title.strip() for s in db_ss.worksheets()}
            if "파트타임" in titles:
                part_rows = db_ss.values_get("'파트타임'!A:Z").get("values", [])
            if "정규직" in titles:
                reg_rows = db_ss.values_get("'정규직'!A:Z").get("values", [])
            if "근로계약서" in titles:
                con_rows = db_ss.values_get("'근로계약서'!A:AI").get("values", [])
            if STAFF_DOCS_TAB in titles:
                doc_rows = db_ss.values_get(f"'{STAFF_DOCS_TAB}'!A:K").get("values", [])

    df_part_out = _parse_staff_tab_rows(part_rows, PART_COLS, is_reg=False)
    df_reg_out = _parse_staff_tab_rows(reg_rows, REG_COLS, is_reg=True)

    # 근로계약서 목록 & 2순위 연락처 파싱
    contracts_out = []
    phone_map_out: dict[str, str] = {}
    if len(con_rows) >= 2:
        ch = [str(c).strip() for c in con_rows[0]]
        c_nm_i = ch.index("직원명") if "직원명" in ch else -1
        c_ph_i = ch.index("연락처") if "연락처" in ch else -1
        for idx, r in enumerate(con_rows[1:], start=2):
            padded = r + [""] * max(0, len(ch) - len(r))
            item = dict(zip(ch, padded))
            item["_row_idx"] = idx
            contracts_out.append(item)
            if c_nm_i >= 0 and c_ph_i >= 0:
                nm = r[c_nm_i].strip() if len(r) > c_nm_i else ""
                ph = r[c_ph_i].strip() if len(r) > c_ph_i else ""
                if nm and is_valid_staff_phone(ph):
                    _, fmt = normalize_staff_phone(ph)
                    phone_map_out[nm] = fmt

    # 1순위 명부 연락처 덮어쓰기
    for rows_src in (part_rows, reg_rows):
        if len(rows_src) < 2:
            continue
        hdr = [str(c).strip() for c in rows_src[0]]
        nm_i = hdr.index("이름") if "이름" in hdr else -1
        act_i = hdr.index("실근무자") if "실근무자" in hdr else -1
        ph_i = hdr.index("연락처") if "연락처" in hdr else -1
        if nm_i < 0 or ph_i < 0:
            continue
        for r in rows_src[1:]:
            ph = r[ph_i].strip() if len(r) > ph_i else ""
            if not is_valid_staff_phone(ph):
                continue
            _, fmt = normalize_staff_phone(ph)
            nm = r[nm_i].strip() if len(r) > nm_i else ""
            act = r[act_i].strip() if (act_i >= 0 and len(r) > act_i) else ""
            if nm:
                phone_map_out[nm] = fmt
            if act:
                phone_map_out[act] = fmt

    docs_map_out = parse_staff_docs_rows(doc_rows)
    return df_part_out, df_reg_out, phone_map_out, docs_map_out, contracts_out


@st.cache_data(ttl=120, show_spinner=False)
def load_staff_sheets(db_id: str, cache_ver: int = 0):
    df_p, df_r, _, _, _ = load_staff_page_bundle(db_id, cache_ver=cache_ver)
    return df_p, df_r


@st.cache_data(ttl=120, show_spinner=False)
def load_contracts_cached(db_id: str, cache_ver: int = 0):
    _, _, _, _, cons = load_staff_page_bundle(db_id, cache_ver=cache_ver)
    return cons


def check_staff_work_history(db_id: str, emp_name: str, actual_name: str = "") -> dict[str, int]:
    """물리 행 삭제 전 출퇴근기록('통합근태DB') · '정규직근태변동' · '근로계약서' 연동 건수를 조회합니다."""
    targets = {str(x).strip() for x in (emp_name, actual_name) if str(x or "").strip()}
    counts = {"attendance": 0, "reg_change": 0, "contracts": 0}
    if not db_id or not targets:
        return counts
    try:
        ss = get_cached_spreadsheet(db_id)
        titles = {ws.title.strip() for ws in ss.worksheets()}
        queries = []
        q_keys = []
        if "통합근태DB" in titles:
            queries.append("'통합근태DB'!A:C")
            q_keys.append("attendance")
        reg_tab = "정규직근태변동" if "정규직근태변동" in titles else ("정직원근태변동" if "정직원근태변동" in titles else "")
        if reg_tab:
            queries.append(f"'{reg_tab}'!A:C")
            q_keys.append("reg_change")
        if "근로계약서" in titles:
            queries.append("'근로계약서'!A:D")
            q_keys.append("contracts")
        if not queries:
            return counts

        res = ss.values_batch_get(queries)
        for key_nm, vr in zip(q_keys, res.get("valueRanges", [])):
            rows = vr.get("values", [])
            if len(rows) < 2:
                continue
            hdr = [str(c).strip() for c in rows[0]]
            col_nm = "직원명" if key_nm == "contracts" else "이름"
            nm_i = hdr.index(col_nm) if col_nm in hdr else (2 if key_nm == "contracts" else 1)
            counts[key_nm] = sum(
                1 for r in rows[1:] if len(r) > nm_i and str(r[nm_i]).strip() in targets
            )
    except Exception:
        pass
    return counts


def _ensure_tab_headers(ws, expected_cols: list, first_row: list | None = None) -> list:
    raw_first = first_row if first_row is not None else ws.row_values(1)
    headers = [str(c).strip() for c in raw_first]
    if not headers or not any(headers):
        headers = list(expected_cols)
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
        return headers
    missing = [c for c in expected_cols if c not in headers]
    if missing:
        headers = headers + missing
        if ws.col_count < len(headers):
            ws.add_cols(len(headers) - ws.col_count)
        ws.update(range_name="A1", values=[headers], value_input_option="RAW")
    return headers


def _locate_verified_staff_row(
    all_rows: list[list[str]],
    headers: list[str],
    sheet_row: int,
    expected_name: str = "",
    expected_join_date: str = "",
    expected_status: str = "",
) -> tuple[int, list[str]]:
    """행 밀림 및 동명이인 덮어쓰기 방지를 위해 정확한 대상 시트 행 번호(1-indexed)와 원본 행을 검증·반환합니다."""
    name_idx = headers.index("이름") if "이름" in headers else None
    join_idx = headers.index("입사일자") if "입사일자" in headers else None
    status_idx = headers.index("상태") if "상태" in headers else None

    target_row = int(sheet_row)
    cur_vals = all_rows[target_row - 1] if 2 <= target_row <= len(all_rows) else []
    if expected_name and name_idx is not None:
        cur_nm = cur_vals[name_idx].strip() if len(cur_vals) > name_idx else ""
        cur_join = cur_vals[join_idx].strip() if (join_idx is not None and len(cur_vals) > join_idx) else ""
        cur_stat = cur_vals[status_idx].strip() if (status_idx is not None and len(cur_vals) > status_idx) else "재직"
        direct_match = (
            cur_nm == expected_name.strip()
            and (not expected_join_date or cur_join == expected_join_date.strip())
            and (not expected_status or cur_stat == expected_status.strip())
        )
        if not direct_match:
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
                    f"'{expected_name}' 직원의 시트 위치가 변경되었거나 동명이인이 존재합니다. 새로고침 후 다시 시도해 주세요."
                )
            target_row, cur_vals = matches[0]
    return target_row, cur_vals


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
    db_ss = get_cached_spreadsheet(db_id)
    ws = db_ss.worksheet(tab_name)
    all_rows = ws.get_all_values()
    headers = _ensure_tab_headers(ws, expected_cols, first_row=(all_rows[0] if all_rows else []))
    target_row, cur_vals = _locate_verified_staff_row(
        all_rows,
        headers,
        sheet_row=sheet_row,
        expected_name=expected_name,
        expected_join_date=expected_join_date,
        expected_status=expected_status,
    )
    row_out = []
    for idx, h in enumerate(headers):
        if h in updated_dict:
            row_out.append(str(updated_dict[h]))
        else:
            row_out.append(cur_vals[idx] if idx < len(cur_vals) else "")
    ws.update(range_name=f"A{target_row}", values=[row_out], value_input_option="RAW")
    bump_db_cache_version(db_id)


def append_single_staff_row(db_id: str, tab_name: str, expected_cols: list, new_dict: dict):
    db_ss = get_cached_spreadsheet(db_id)
    ws = db_ss.worksheet(tab_name)
    headers = _ensure_tab_headers(ws, expected_cols)
    row_out = [str(new_dict.get(h, "")) for h in headers]
    ws.append_row(row_out, value_input_option="RAW")
    bump_db_cache_version(db_id)


def delete_single_staff_row(
    db_id: str,
    tab_name: str,
    expected_cols: list,
    sheet_row: int,
    expected_name: str,
    expected_join_date: str = "",
    expected_status: str = "",
):
    db_ss = get_cached_spreadsheet(db_id)
    ws = db_ss.worksheet(tab_name)
    all_rows = ws.get_all_values()
    headers = _ensure_tab_headers(ws, expected_cols, first_row=(all_rows[0] if all_rows else []))
    target_row, _ = _locate_verified_staff_row(
        all_rows,
        headers,
        sheet_row=sheet_row,
        expected_name=expected_name,
        expected_join_date=expected_join_date,
        expected_status=expected_status,
    )
    ws.delete_rows(target_row)
    bump_db_cache_version(db_id)


def notify_new_part_staff(emp_name: str, join_date_str: str, wage: int, memo: str, app_cfg: dict, store_key: str, real_name: str = ""):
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


def notify_single_part_wage_change(emp_name: str, old_w: int, new_w: int, app_cfg: dict, store_key: str):
    if not emp_name or new_w <= 0 or new_w == old_w:
        return
    diff = new_w - old_w
    store_title = app_cfg.get("store_title", store_key).strip() or store_key
    msg = f"💵 [{store_title} 파트타임 시급 변경 알림]\n• {emp_name}: {old_w:,}원 ➔ {new_w:,}원 ({diff:+,}원)"
    dispatch_telegram_alert(app_cfg, "tg_target_wage_change", msg, default_target="대표")


def _clear_all_staff_caches():
    load_staff_page_bundle.clear()
    load_staff_sheets.clear()
    load_staff_phone_map.clear()
    load_contracts_cached.clear()
    load_staff_docs_map.clear()
    load_staff_payroll_insights.clear()


# ==============================================================================
# 페이지 헤더 & 인증 게이트
# ==============================================================================
def _refresh_staff_store():
    cur_s = st.session_state.get("staff_store_sel")
    if cur_s in STORES:
        bump_db_cache_version(STORES[cur_s]["db_id"], clear_settings=True)
    else:
        for _cfg in STORES.values():
            bump_db_cache_version(_cfg["db_id"], clear_settings=True)
    _clear_all_staff_caches()


selected_store = render_page_header(
    "직원관리",
    list(STORES.keys()),
    store_key="staff_store_sel",
    refresh_key="staff_refresh_btn",
    header_key="page_top_hdr_staff",
    on_refresh=_refresh_staff_store,
)

store_cfg = STORES[selected_store]
db_id = store_cfg["db_id"]
app_cfg = load_store_settings(db_id, selected_store)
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

df_part, df_reg, staff_phone_map, staff_docs_map, all_contracts = load_staff_page_bundle(
    db_id, cache_ver=get_db_cache_version(db_id)
)

contracts_by_name: dict[str, list[dict]] = {}
for _c in reversed(all_contracts):
    _cnm = str(_c.get("직원명", "")).strip()
    if _cnm:
        contracts_by_name.setdefault(_cnm, []).append(_c)

legacy_con_map = extract_legacy_contract_map(staff_docs_map)
today_dt = kst_today()
try:
    alert_threshold_days = max(1, int(float(app_cfg.get("health_alert_days", "30") or 30)))
except Exception:
    alert_threshold_days = 30


def _format_health_badge_info(raw_exp: str) -> tuple[str, str]:
    s = str(raw_exp or "").strip()
    if not s:
        return "miss", "미등록"
    try:
        exp_dt = datetime.date.fromisoformat(s[:10])
        d_left = (exp_dt - today_dt).days
        if d_left < 0:
            return "exp", f"{s[:10]} (만료)"
        if d_left <= alert_threshold_days:
            return "warn", f"{s[:10]} (D-{d_left})"
        return "ok", s[:10]
    except Exception:
        return "warn", s


def _resolve_emp_contract_info(emp_name: str, actual_name: str = "") -> dict:
    """전자 근로계약서 + 서면계약 스캔본 + 기존계약 확인 이력을 통합해 단일 상태를 반환합니다."""
    emp_contracts: list[dict] = []
    seen_cids: set[str] = set()
    for nm_k in (actual_name, emp_name):
        clean_k = str(nm_k or "").strip()
        if clean_k and clean_k in contracts_by_name:
            for ci in contracts_by_name[clean_k]:
                cid_k = str(ci.get("계약ID", ""))
                if cid_k not in seen_cids:
                    seen_cids.add(cid_k)
                    emp_contracts.append(ci)
    emp_contracts.sort(key=lambda x: (str(x.get("생성일시", "")), str(x.get("계약ID", ""))), reverse=True)
    latest_con = emp_contracts[0] if emp_contracts else None
    latest_signed_con = next((c for c in emp_contracts if c.get("상태") == "서명완료"), None)
    latest_wait_con = next((c for c in emp_contracts if c.get("상태") != "서명완료"), None)

    legacy_con = None
    for nm_k in (actual_name, emp_name):
        clean_k = str(nm_k or "").strip()
        if clean_k and clean_k in legacy_con_map:
            cand = legacy_con_map[clean_k]
            if legacy_con is None or (cand.get("state") == "pdf" and legacy_con.get("state") != "pdf"):
                legacy_con = cand

    if latest_con and latest_con.get("상태") != "서명완료":
        sent_md = str(latest_con.get("생성일시", ""))[5:10].replace("-", "/")
        state = "wait"
        label = f"서명대기 ({sent_md})" if sent_md else "서명대기"
        pdf_url = str(latest_signed_con.get("드라이브PDF링크", "")).strip() if latest_signed_con else ""
    elif latest_signed_con:
        state = "done"
        label = "✓ 체결완료"
        pdf_url = str(latest_signed_con.get("드라이브PDF링크", "")).strip()
    elif legacy_con and legacy_con.get("state") == "pdf":
        state = "paper_pdf"
        label = "✓ 서면계약"
        pdf_url = str(legacy_con.get("drive_url", "")).strip()
    elif legacy_con and legacy_con.get("state") == "legacy":
        state = "legacy"
        label = "✓ 기존계약"
        pdf_url = ""
    else:
        state = "miss"
        label = "미계약"
        pdf_url = ""

    return {
        "state": state,
        "label": label,
        "pdf_url": pdf_url,
        "emp_contracts": emp_contracts,
        "latest_con": latest_con,
        "latest_signed_con": latest_signed_con,
        "latest_wait_con": latest_wait_con,
        "legacy_con": legacy_con,
    }


def _resolve_emp_health_info(emp_name: str, actual_name: str = "", raw_hexp: str = "") -> dict:
    """명부 보건증 만료일 + '직원서류' 탭의 보건증 카톡요청/원본업로드 상태를 하나로 합쳐 반환합니다."""
    h_state, h_lbl = _format_health_badge_info(raw_hexp)
    hlth_events: list[dict] = []
    for nm_k in {str(emp_name or "").strip(), str(actual_name or "").strip()}:
        if nm_k and nm_k in staff_docs_map:
            hlth_events.extend(
                ev for ev in staff_docs_map[nm_k] if str(ev.get("서류종류", "")).strip() == "보건증"
            )
    hlth_events.sort(key=lambda x: x.get("제출일시", ""), reverse=True)

    latest_up = next((ev for ev in hlth_events if str(ev.get("드라이브링크", "")).strip()), None)
    latest_req = next((ev for ev in hlth_events if str(ev.get("제출경로", "")).strip() == "카톡요청"), None)
    pdf_url = str(latest_up.get("드라이브링크", "")).strip() if latest_up else ""

    up_ts = str(latest_up.get("제출일시", "")) if latest_up else ""
    rq_ts = str(latest_req.get("제출일시", "")) if latest_req else ""
    req_pending = bool(latest_req and (not up_ts or rq_ts > up_ts) and h_state != "ok")
    req_label = ""
    req_title = ""
    if req_pending:
        req_md = rq_ts[5:10].replace("-", "/") if len(rq_ts) >= 10 else ""
        req_word = "갱신대기" if (h_state in ("warn", "exp") and str(raw_hexp or "").strip()) else "제출대기"
        req_label = f"{req_word} ({req_md})" if req_md else req_word
        cur_note = f" · 현재 만료일 {h_lbl}" if h_state in ("warn", "exp") else ""
        req_title = f"{rq_ts[:16]} 카톡 제출링크 발송됨{cur_note} (클릭하여 서류함 열기)"

    return {
        "state": h_state,
        "label": h_lbl,
        "pdf_url": pdf_url,
        "req_pending": req_pending,
        "req_label": req_label,
        "req_title": req_title,
        "latest_up": latest_up,
        "latest_req": latest_req,
    }

roster_known_names: set[str] = set()
for _df_ref in (df_part, df_reg):
    if not _df_ref.empty:
        _resolved_phs = []
        for _, _rr in _df_ref.iterrows():
            _nm = str(_rr.get("이름", "")).strip()
            _act = str(_rr.get("실근무자", "")).strip()
            if _nm:
                roster_known_names.add(_nm)
            if _act:
                roster_known_names.add(_act)
            _cur_p = str(_rr.get("연락처", "")).strip()
            _ph = resolve_staff_phone(_act or _nm, _cur_p, staff_phone_map) or resolve_staff_phone(_nm, "", staff_phone_map)
            _resolved_phs.append(_ph)
        _df_ref["연락처"] = _resolved_phs

# 명부 등록 전 '+ 직접 입력'으로 계약서 카톡만 먼저 발송한 예비 입사자(서명 대기 중) 추출
unregistered_pending_contracts: list[dict] = [
    _c
    for _c in reversed(all_contracts)
    if _c.get("상태") != "서명완료"
    and str(_c.get("직원명", "")).strip()
    and str(_c.get("직원명", "")).strip() not in roster_known_names
]


# ==============================================================================
# 모달 팝업 A: 보건증 미등록 · 만료임박 직원 온라인 제출 링크 카톡 발송
# ==============================================================================
@st.dialog("보건증 온라인 제출 링크 카톡 발송")
def _open_health_notify_dialog(targets: list[dict]):
    st.caption("선택한 직원 휴대폰으로 로그인 없이 보건증 사진을 바로 촬영·제출할 수 있는 전용 링크(bdgrill.kr/docs) 알림톡(문자 자동대체)을 발송합니다.")
    phone_inputs: dict[int, str] = {}
    checked_map: dict[int, bool] = {}
    for idx, t in enumerate(targets):
        if t["days_left"] is None:
            d_lbl = "미등록 · 신규제출"
        elif t["days_left"] < 0:
            d_lbl = f"만료 {t['expiry']} · {abs(t['days_left'])}일 경과"
        else:
            d_lbl = f"만료 {t['expiry']} · D-{t['days_left']}"
        c_chk, c_ph = st.columns([1.55, 1.2], vertical_alignment="center")
        with c_chk:
            checked_map[idx] = st.checkbox(
                f"[{t['gubun']}] {t['name']} ({d_lbl})",
                value=bool(t["phone"]),
                key=f"dlg_hlth_chk_{idx}",
            )
        with c_ph:
            phone_inputs[idx] = st.text_input(
                "휴대폰 번호",
                value=t["phone"],
                placeholder="숫자만 입력 (예: 01012345678)",
                label_visibility="collapsed",
                key=f"dlg_hlth_ph_{idx}",
            )
    b1, b2 = st.columns(2)
    with b1:
        if st.button("선택 직원 제출링크 발송", type="primary", width="stretch", key="dlg_hlth_send"):
            batch_targets, fail_notes = [], []
            for idx, t in enumerate(targets):
                if not checked_map.get(idx):
                    continue
                ph_val = phone_inputs.get(idx, "").strip()
                if not is_valid_staff_phone(ph_val):
                    fail_notes.append(f"{t['name']}(번호미입력)")
                    continue
                batch_targets.append({
                    "emp_name": t["name"],
                    "to_phone": ph_val,
                    "expiry_date": t["expiry"],
                    "days_left": t["days_left"],
                    "gubun": t["gubun"],
                })
            ok_names, batch_fails = enqueue_health_cert_notify_batch(
                db_id=db_id,
                store_name=selected_store,
                targets=batch_targets,
                app_cfg=app_cfg,
            )
            fail_notes.extend(batch_fails)
            _clear_all_staff_caches()
            note_tail = f" / 미발송: {', '.join(fail_notes)}" if fail_notes else ""
            st.session_state["staff_saved_banner"] = f"🏥 보건증 모바일 제출 링크 {len(ok_names)}명 일괄 발송 요청 완료!{note_tail}"
            st.rerun()
    with b2:
        if st.button("닫기", width="stretch", key="dlg_hlth_close"):
            st.rerun()


# ==============================================================================
# 모달 팝업 A2: 미계약 재직 직원 확인 · 기존(종이) 계약 일괄 정리
# ==============================================================================
@st.dialog("미계약 재직 직원 확인 · 기존계약 정리", width="large")
def _open_uncontracted_staff_dialog(targets: list[dict]):
    st.caption(
        "전자계약 도입 전 **이미 종이(서면) 계약서를 작성한 기존 직원**은 체크 후 아래 **[기존(종이) 계약 완료 처리]**를 누르면 "
        "`✓ 기존계약`으로 정리되어 미계약 경고가 해제됩니다. 새로 전자계약을 체결할 직원은 우측 **[💬 전자계약 발송]**을 눌러 바로 카톡을 보낼 수 있습니다."
    )

    def _toggle_all_legacy_chk():
        val = bool(st.session_state.get("dlg_lcon_all", False))
        for i in range(len(targets)):
            st.session_state[f"dlg_lcon_chk_{i}"] = val

    st.checkbox(
        f"전체 선택 ({len(targets)}명)",
        value=False,
        key="dlg_lcon_all",
        on_change=_toggle_all_legacy_chk,
    )

    checked_map: dict[int, bool] = {}
    for idx, t in enumerate(targets):
        c_chk, c_btn = st.columns([2.7, 1.0], vertical_alignment="center")
        act_note = f" (실근무: {t['actual']})" if t.get("actual") else ""
        join_note = f"입사 {t['join_date']}" if t.get("join_date") else "입사일 미기재"
        with c_chk:
            checked_map[idx] = st.checkbox(
                f"[{t['gubun']}] {t['name']}{act_note} · {join_note} · {t['pay_summary']}",
                key=f"dlg_lcon_chk_{idx}",
            )
        with c_btn:
            if st.button("💬 전자계약 발송", width="stretch", key=f"dlg_lcon_send_{idx}"):
                st.session_state["_pending_open_contract"] = {"kind": t["gubun"], "row": t["row_dict"]}
                st.rerun()

    b1, b2 = st.columns([2.2, 1.0])
    with b1:
        if st.button("✓ 선택 직원 '기존(종이) 계약 완료' 일괄 처리", type="primary", width="stretch", key="dlg_lcon_apply"):
            selected_entries = [
                {"emp_name": t["name"], "gubun": t["gubun"], "note": "기존(서면) 근로계약 체결 일괄 확인"}
                for idx, t in enumerate(targets)
                if checked_map.get(idx)
            ]
            if not selected_entries:
                st.error("기존(종이) 계약을 완료한 직원을 1명 이상 체크해 주세요.")
            else:
                saved_cnt = record_legacy_contract_confirmations(
                    db_id=db_id,
                    entries=selected_entries,
                    confirmed=True,
                )
                _clear_all_staff_caches()
                st.session_state["staff_saved_banner"] = f"✅ 기존 직원 **{saved_cnt}명**을 `✓ 기존계약` 완료 상태로 정리했습니다!"
                st.rerun()
    with b2:
        if st.button("닫기", width="stretch", key="dlg_lcon_close"):
            st.rerun()


# ==============================================================================
# 모달 팝업 B: 신규 직원 등록
# ==============================================================================
@st.dialog("신규 직원 등록", width="large")
def _open_create_staff_dialog(default_kind: str = "파트타임"):
    emp_kind = (
        st.segmented_control(
            "직원 구분 선택",
            options=["파트타임 (시급제)", "정규직 (월급제)"],
            default="정규직 (월급제)" if default_kind == "정규직" else "파트타임 (시급제)",
            width="stretch",
            key=f"dlg_new_kind_{selected_store}",
        )
        or "파트타임 (시급제)"
    )
    is_reg_new = emp_kind.startswith("정규직")

    with st.form("dlg_new_staff_form", border=False):
        fc1, fc2, fc3, fc4 = st.columns([1.0, 1.1, 1.0, 1.0])
        new_join_date = fc1.date_input("입사일자", value=kst_today())
        new_name = fc2.text_input("이름 (계좌 예금주명)*", placeholder="예: 홍길동")
        new_actual = fc3.text_input("실근무자 (선택)", placeholder="본인 근무 시 빈칸")
        if is_reg_new:
            new_wage = fc4.number_input("계약 월급여 (세전, 원)", min_value=0, value=3500000, step=50000)
        else:
            new_wage = fc4.number_input("시급 (원)", min_value=0, value=12000, step=100)

        fc5, fc6, fc7, fc8 = st.columns([1.05, 0.95, 1.25, 1.15])
        new_phone = fc5.text_input("연락처 (휴대폰 · 카톡용)", placeholder="숫자만 입력 (예: 01012345678)")
        new_bank = fc6.selectbox("은행명", options=BANK_OPTIONS, index=0)
        new_acct = fc7.text_input("계좌번호", placeholder="하이픈(-) 없이 숫자만 입력")
        new_ssn = fc8.text_input("주민등록번호", placeholder="숫자 13자리만 입력")

        if is_reg_new:
            mc1, mc2, mc3, mc4 = st.columns([1.0, 1.0, 1.1, 1.3])
            new_tax = mc1.number_input("월 제세금 (공제액, 원)", min_value=0, value=242320, step=1000)
            new_health_exp = mc2.text_input("보건증 만료일", placeholder="숫자 8자리 (예: 20271118)")
            new_email = mc3.text_input("이메일 (선택)", placeholder="example@gmail.com")
            new_memo = mc4.text_input("메모 / 직책", placeholder="예: 주방 실장")
        else:
            new_tax = 0
            mc1, mc2, mc3 = st.columns([1.0, 1.1, 1.5])
            new_health_exp = mc1.text_input("보건증 만료일 (선택)", placeholder="숫자 8자리 (예: 20271118)")
            new_email = mc2.text_input("이메일 (선택)", placeholder="example@gmail.com")
            new_memo = mc3.text_input("메모 / 선호시간", placeholder="예: 주말 마감 선호")

        auto_rehire_merge = st.checkbox(
            "퇴사 명단에 동일인(주민번호·이름 일치)이 있으면 중복 행 추가 없이 기존 행을 재입사(재직)로 자동 복귀",
            value=True,
        )

        sb1, sb2 = st.columns([2.2, 1.0])
        submitted = sb1.form_submit_button("등록 저장", type="primary", width="stretch")
        cancelled = sb2.form_submit_button("취소", width="stretch")

    if cancelled:
        st.rerun()

    if submitted:
        clean_nm = new_name.strip()
        clean_act = new_actual.strip()
        in_rrn_d = _ssn_digits(new_ssn)
        if not clean_nm:
            st.error("직원 이름을 입력해 주세요.")
            return

        target_df = df_reg if is_reg_new else df_part
        target_tab_lbl = "정규직" if is_reg_new else "파트타임"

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
                        f"명부에서 해당 직원 줄을 클릭해 수정해 주세요."
                    )
                    break
            if dup_block_msg:
                break

        if not dup_block_msg and not target_df.empty:
            check_names = {clean_nm} | ({clean_act} if clean_act else set())
            for _, er in target_df.iterrows():
                er_nm = str(er.get("이름", "")).strip()
                er_act = str(er.get("실근무자", "")).strip()
                er_st = str(er.get("상태", "재직")).strip()
                er_rrn_d = _ssn_digits(er.get("주민번호", ""))
                row_names = {x for x in (er_nm, er_act) if x}

                if er_st != "퇴사" and (check_names & row_names):
                    dup_block_msg = (
                        f"**[{target_tab_lbl}]** 명부에 이미 재직 중인 **'{er_nm}'** 님이 있습니다. "
                        f"실제 동명이인(다른 사람)이라면 구분자(예: `{clean_nm}B`)를 붙여 등록해 주세요."
                    )
                    break
                if er_st == "퇴사" and in_rrn_d and er_rrn_d and in_rrn_d == er_rrn_d:
                    rehire_row = er
                    break
                if er_st == "퇴사" and (check_names & row_names):
                    if in_rrn_d and er_rrn_d and in_rrn_d != er_rrn_d:
                        dup_block_msg = (
                            f"퇴사 명단에 동명이인 **'{er_nm}'** 님이 있으나 주민등록번호가 다릅니다. "
                            f"구분자(예: `{clean_nm}B`)를 붙여 등록해 주세요."
                        )
                        break
                    if auto_rehire_merge:
                        rehire_row = er
                    else:
                        dup_block_msg = f"퇴사 명단에 **'{er_nm}'** 님 기록이 있습니다. 동일인 재입사라면 자동 복귀 옵션을 켜 주세요."
                    break

        if dup_block_msg:
            st.error(dup_block_msg)
            return

        join_str = new_join_date.strftime("%Y-%m-%d")
        clean_health = _norm_date_text(new_health_exp)

        if rehire_row is not None:
            r_sheet_idx = int(rehire_row["_sheet_row"])
            old_nm_val = str(rehire_row.get("이름", clean_nm)).strip()
            old_join_val = str(rehire_row.get("입사일자", "")).strip()
            old_ret_val = str(rehire_row.get("퇴사일자", "")).strip()
            merged_memo = _compose_rehire_memo(old_join_val, old_ret_val, rehire_row.get("메모", ""), new_memo.strip())
            keep_ssn = format_kr_rrn(new_ssn) if new_ssn.strip() else str(rehire_row.get("주민번호", "")).strip()
            keep_acct = clean_account_digits(new_acct) if new_acct.strip() else clean_account_digits(rehire_row.get("계좌번호", ""))
            keep_bank = new_bank if new_acct.strip() else (normalize_bank_name(rehire_row.get("은행명", "")) or new_bank)
            keep_email = new_email.strip() if new_email.strip() else str(rehire_row.get("이메일", "")).strip()
            keep_tg = str(rehire_row.get("텔레그램ID", "")).strip()
            keep_phone = (
                normalize_staff_phone(new_phone)[1]
                if new_phone.strip()
                else resolve_staff_phone(old_nm_val, str(rehire_row.get("연락처", "")), staff_phone_map)
            )
            keep_act = clean_act if clean_act else str(rehire_row.get("실근무자", "")).strip()
            keep_health = clean_health or str(rehire_row.get("보건증만료일", "")).strip()

            if is_reg_new:
                calc_pay = max(0, int(new_wage) - int(new_tax))
                upd_rehire = {
                    "입사일자": join_str, "퇴사일자": "", "이름": clean_nm, "실근무자": keep_act,
                    "주민번호": keep_ssn, "은행명": keep_bank, "계좌번호": keep_acct,
                    "계약급여": str(int(new_wage)), "제세금": str(int(new_tax)), "계산급여": str(calc_pay),
                    "상태": "재직", "메모": merged_memo, "이메일": keep_email,
                    "텔레그램ID": keep_tg, "보건증만료일": keep_health, "연락처": keep_phone,
                }
                update_single_staff_row(db_id, "정규직", REG_COLS, r_sheet_idx, upd_rehire, expected_name=old_nm_val, expected_join_date=old_join_val, expected_status="퇴사")
            else:
                upd_rehire = {
                    "입사일자": join_str, "퇴사일자": "", "이름": clean_nm, "실근무자": keep_act,
                    "주민번호": keep_ssn, "은행명": keep_bank, "계좌번호": keep_acct,
                    "시급": str(int(new_wage)), "상태": "재직", "메모": merged_memo,
                    "이메일": keep_email, "텔레그램ID": keep_tg, "보건증만료일": keep_health, "연락처": keep_phone,
                }
                update_single_staff_row(db_id, "파트타임", PART_COLS, r_sheet_idx, upd_rehire, expected_name=old_nm_val, expected_join_date=old_join_val, expected_status="퇴사")
                notify_new_part_staff(clean_nm, join_str, int(new_wage), f"[재입사 복귀] {merged_memo}".strip(), app_cfg, selected_store, real_name=keep_act)

            st.session_state["staff_saved_banner"] = f"🔄 [{clean_nm}] 님의 기존 퇴사 기록을 찾아 중복 행 없이 **재입사(재직)**로 복귀 처리했습니다!"
            _clear_all_staff_caches()
            st.rerun()

        fmt_new_phone = normalize_staff_phone(new_phone)[1] if new_phone.strip() else ""
        clean_new_acct = clean_account_digits(new_acct)
        if is_reg_new:
            calc_pay = max(0, int(new_wage) - int(new_tax))
            new_dict = {
                "입사일자": join_str, "퇴사일자": "", "이름": clean_nm, "실근무자": clean_act,
                "주민번호": format_kr_rrn(new_ssn), "은행명": new_bank, "계좌번호": clean_new_acct,
                "계약급여": str(int(new_wage)), "제세금": str(int(new_tax)), "계산급여": str(calc_pay),
                "상태": "재직", "메모": new_memo.strip(), "이메일": new_email.strip(),
                "텔레그램ID": "", "보건증만료일": clean_health, "연락처": fmt_new_phone,
            }
            append_single_staff_row(db_id, "정규직", REG_COLS, new_dict)
        else:
            new_dict = {
                "입사일자": join_str, "퇴사일자": "", "이름": clean_nm, "실근무자": clean_act,
                "주민번호": format_kr_rrn(new_ssn), "은행명": new_bank, "계좌번호": clean_new_acct,
                "시급": str(int(new_wage)), "상태": "재직", "메모": new_memo.strip(),
                "이메일": new_email.strip(), "텔레그램ID": "", "보건증만료일": clean_health, "연락처": fmt_new_phone,
            }
            append_single_staff_row(db_id, "파트타임", PART_COLS, new_dict)
            notify_new_part_staff(clean_nm, join_str, int(new_wage), new_memo.strip(), app_cfg, selected_store, real_name=clean_act)

        st.session_state["staff_saved_banner"] = f"✅ [{target_tab_lbl}] **{clean_nm}** 님이 신규 등록되었습니다!"
        _clear_all_staff_caches()
        st.rerun()


# ==============================================================================
# 모달 팝업 C: 1클릭 직원 통합 관리 팝업 (정보 수정 + 계약서 발송 + 퇴사/복귀 + 안전 삭제)
# ==============================================================================
def _set_staff_dlg_submode(sub_key: str, mode: str) -> None:
    st.session_state[sub_key] = mode


@st.dialog("직원 상세 · 관리", width="large")
def _open_manage_staff_dialog(kind: str, row_data: dict):
    is_reg_edit = kind == "정규직"
    cols_spec = REG_COLS if is_reg_edit else PART_COLS
    sheet_r = int(row_data["_sheet_row"])
    old_name = str(row_data.get("이름", "")).strip()
    act_name = str(row_data.get("실근무자", "")).strip()
    cur_status = str(row_data.get("상태", "재직")).strip()
    old_join = str(row_data.get("입사일자", "")).strip()
    old_ret = str(row_data.get("퇴사일자", "")).strip()
    old_memo = str(row_data.get("메모", "")).strip()

    sub_key = f"_staff_dlg_submode_{selected_store}_{kind}_{sheet_r}"
    sub_mode = st.session_state.get(sub_key, "edit")
    doc_preload_key = f"_staff_dlg_doc_tp_{selected_store}_{kind}_{sheet_r}"

    con_info = _resolve_emp_contract_info(old_name, act_name)
    emp_contracts = con_info["emp_contracts"]
    latest_con = con_info["latest_con"]
    latest_signed_con = con_info["latest_signed_con"]
    latest_wait_con = con_info["latest_wait_con"]
    con_st = con_info["state"]

    hlth_info = _resolve_emp_health_info(old_name, act_name, str(row_data.get("보건증만료일", "")))
    doc_prog = summarize_doc_progress_for_staff(
        staff_docs_map,
        old_name,
        act_name,
        str(row_data.get("보건증만료일", "")),
    )
    aux_items = [x for x in doc_prog["items"] if x["doc_type"] != "보건증"]
    aux_done_cnt = sum(1 for x in aux_items if x["state"] == "done")
    aux_req_cnt = sum(1 for x in aux_items if x["state"] == "requested")
    aux_summary = f"{aux_done_cnt}/{len(aux_items)} 보관" + (f" · 요청 {aux_req_cnt}" if aux_req_cnt else "")

    con_hdr_map = {
        "done": "✓ 전자계약 완료",
        "paper_pdf": "✓ 서면계약 스캔 보관됨",
        "legacy": "✓ 기존계약 확인됨",
        "wait": "⏳ 계약서 서명대기",
        "miss": "⚠️ 근로계약 미체결",
    }
    st.markdown(
        f"**[{kind}] {old_name}**"
        + (f" *(실근무: {act_name})*" if act_name and act_name != old_name else "")
        + f" &nbsp;·&nbsp; 상태: **{cur_status}** &nbsp;·&nbsp; {con_hdr_map.get(con_st, '미계약')}"
        + f" &nbsp;·&nbsp; 보조서류(통장·신분증): **{aux_summary}**"
    )

    # ---- 📋 법적 필수 2대 항목(1. 근로계약서 · 2. 보건증) 집중 상태판 & 원클릭 액션 ----
    mc_con, mc_hlth = st.columns(2)
    with mc_con:
        if con_st == "wait" and latest_con:
            c_pay_s = f"{latest_con.get('임금구분', '시급')} {clean_int(latest_con.get('금액', 0)):,}원"
            c_dt_s = str(latest_con.get("생성일시", ""))[5:16] or str(latest_con.get("근로개시일", ""))
            con_bg, con_bd, con_tx, con_badge = "#FFFBEB", "#F59E0B", "#92400E", "⏳ 서명대기"
            con_sub = f"{c_pay_s} · {c_dt_s} 카톡 발송됨"
        elif con_st == "done" and latest_signed_con:
            s_dt_s = str(latest_signed_con.get("서명일시", ""))[:10] or str(latest_signed_con.get("근로개시일", ""))
            c_pay_s = f"{latest_signed_con.get('임금구분', '시급')} {clean_int(latest_signed_con.get('금액', 0)):,}원"
            extra_tags = []
            if str(latest_signed_con.get("비밀유지서약", "")).upper() == "Y":
                extra_tags.append("비밀유지")
            if str(latest_signed_con.get("연소근로자여부", "")).upper() == "Y":
                extra_tags.append("친권자동의")
            tag_tail = f" ({'·'.join(extra_tags)})" if extra_tags else ""
            con_bg, con_bd, con_tx, con_badge = "#ECFDF5", "#6EE7B7", "#065F46", f"✅ 체결완료 ({s_dt_s})"
            con_sub = f"{c_pay_s}{tag_tail}"
        elif con_st == "paper_pdf":
            p_dt_s = str((con_info["legacy_con"] or {}).get("ts", ""))[:10]
            con_bg, con_bd, con_tx, con_badge = "#ECFDF5", "#6EE7B7", "#065F46", f"✅ 서면계약 보관 ({p_dt_s or '스캔본'})"
            con_sub = "종이 근로계약서 스캔본이 구글 드라이브에 보관됨"
        elif con_st == "legacy":
            con_bg, con_bd, con_tx, con_badge = "#F0FDF4", "#BBF7D0", "#15803D", "✓ 기존(서면) 계약 확인됨"
            con_sub = "종이 계약서 사진을 찍어 스캔본으로 추가 보관할 수 있습니다"
        else:
            con_bg = "#F8FAFC" if cur_status == "퇴사" else "#FFF1F2"
            con_bd = "#CBD5E1" if cur_status == "퇴사" else "#FDA4AF"
            con_tx = "#64748B" if cur_status == "퇴사" else "#BE123C"
            con_badge = "미등록" if cur_status == "퇴사" else "⚠️ 미계약"
            con_sub = "전자계약 카톡 발송 또는 기존(종이) 계약 완료 처리가 필요합니다"

        st.markdown(
            f'<div style="background:{con_bg}; border:1px solid {con_bd}; border-radius:9px; padding:0.52rem 0.72rem; margin-bottom:6px;">'
            f'<div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">'
            f'<span style="font-size:0.83rem; font-weight:800; color:#0F172A;">1. 근로계약서 (근로기준법 필수)</span>'
            f'<span style="font-size:0.74rem; font-weight:800; color:{con_tx};">{html.escape(con_badge)}</span>'
            f'</div>'
            f'<div style="font-size:0.72rem; color:#475569; margin-top:3px;">{html.escape(con_sub)}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

        if sub_mode == "edit":
            if con_st == "wait" and latest_wait_con:
                w_cid = str(latest_wait_con.get("계약ID", "")).strip()
                ca1, ca2 = st.columns([1.4, 0.9])
                with ca1:
                    if st.button("💬 서명링크 카톡 재발송", width="stretch", key=f"m_wcon_res_{kind}_{sheet_r}_{w_cid}"):
                        st.session_state.pop(sub_key, None)
                        st.session_state["_pending_resend_contract"] = latest_wait_con
                        st.rerun()
                with ca2:
                    if st.button("대기 취소", width="stretch", key=f"m_wcon_del_{kind}_{sheet_r}_{w_cid}"):
                        if delete_contract_by_id(st.secrets, w_cid, db_id=db_id):
                            _clear_all_staff_caches()
                            st.session_state["staff_saved_banner"] = f"🗑️ [{old_name}] 님의 서명대기 계약서를 취소했습니다."
                            st.rerun()
            elif con_st == "done" and latest_signed_con:
                ca1, ca2 = st.columns(2)
                with ca1:
                    if con_info["pdf_url"]:
                        st.link_button("📄 계약서 PDF 열기", con_info["pdf_url"], width="stretch")
                    else:
                        st.button("📄 PDF 없음", disabled=True, width="stretch", key=f"m_nopdf_{kind}_{sheet_r}")
                with ca2:
                    if st.button("💬 계약서 사본 카톡", width="stretch", key=f"m_scon_copy_{kind}_{sheet_r}"):
                        st.session_state.pop(sub_key, None)
                        st.session_state["_pending_resend_contract"] = latest_signed_con
                        st.rerun()
            elif con_st == "paper_pdf":
                ca1, ca2 = st.columns(2)
                with ca1:
                    st.link_button("📄 서면계약 PDF 열기", con_info["pdf_url"], width="stretch")
                with ca2:
                    if st.button("💬 전자계약 새로 발급", disabled=(cur_status == "퇴사"), width="stretch", key=f"m_pcon_new_{kind}_{sheet_r}"):
                        st.session_state.pop(sub_key, None)
                        st.session_state["_pending_open_contract"] = {"kind": kind, "row": row_data}
                        st.rerun()
            elif con_st == "legacy":
                ca1, ca2 = st.columns([1.3, 1.0])
                with ca1:
                    if st.button("📎 서면계약 스캔 등록", width="stretch", key=f"m_lcon_up_{kind}_{sheet_r}"):
                        st.session_state[doc_preload_key] = "근로계약서"
                        st.session_state[sub_key] = "docs"
                        st.rerun()
                with ca2:
                    if st.button("미계약으로 해제", width="stretch", key=f"m_lcon_un_{kind}_{sheet_r}"):
                        record_legacy_contract_confirmations(
                            db_id=db_id,
                            entries=[{"emp_name": old_name, "gubun": kind}],
                            confirmed=False,
                        )
                        _clear_all_staff_caches()
                        st.session_state["staff_saved_banner"] = f"↩️ [{old_name}] 님의 기존계약 확인 표시를 해제했습니다."
                        st.rerun()
            elif cur_status != "퇴사":
                ca1, ca2 = st.columns([1.25, 1.15])
                with ca1:
                    if st.button("💬 전자계약 발급·카톡", width="stretch", key=f"m_mcon_iss_{kind}_{sheet_r}"):
                        st.session_state.pop(sub_key, None)
                        st.session_state["_pending_open_contract"] = {"kind": kind, "row": row_data}
                        st.rerun()
                with ca2:
                    if st.button("✓ 기존(종이)계약 완료", width="stretch", key=f"m_mcon_leg_{kind}_{sheet_r}"):
                        record_legacy_contract_confirmations(
                            db_id=db_id,
                            entries=[{"emp_name": old_name, "gubun": kind}],
                            confirmed=True,
                        )
                        _clear_all_staff_caches()
                        st.session_state["staff_saved_banner"] = f"✅ [{old_name}] 님을 `✓ 기존계약` 완료 상태로 표시했습니다!"
                        st.rerun()

    with mc_hlth:
        h_st = hlth_info["state"]
        if hlth_info["req_pending"]:
            h_bg, h_bd, h_tx = "#FFFBEB", "#F59E0B", "#92400E"
            h_badge = f"📤 {hlth_info['req_label']}"
            h_sub = hlth_info["req_title"]
        elif h_st == "exp":
            h_bg, h_bd, h_tx = "#FFF1F2", "#EF4444", "#991B1B"
            h_badge = f"🚨 {hlth_info['label']}"
            h_sub = "유효기간이 경과했습니다 · 즉시 갱신 제출 링크를 발송해 주세요"
        elif h_st == "warn":
            h_bg, h_bd, h_tx = "#FFF7ED", "#FB923C", "#9A3412"
            h_badge = f"⚠️ {hlth_info['label']}"
            h_sub = "만료 30일 이내입니다 · 미리 갱신 제출 링크를 발송해 주세요"
        elif h_st == "miss":
            h_bg = "#F8FAFC" if cur_status == "퇴사" else "#FEFCE8"
            h_bd = "#CBD5E1" if cur_status == "퇴사" else "#F59E0B"
            h_tx = "#64748B" if cur_status == "퇴사" else "#92400E"
            h_badge = "미등록" if cur_status == "퇴사" else "⚠️ 보건증 미등록"
            h_sub = "카톡 링크로 사진을 제출받으면 만료일(검진일+1년)이 자동 입력됩니다"
        else:
            h_bg, h_bd, h_tx = "#ECFDF5", "#6EE7B7", "#065F46"
            h_badge = f"✅ 유효 ({hlth_info['label']})"
            h_sub = "구글 드라이브에 보건증 원본 보관됨" if hlth_info["pdf_url"] else "명부에 만료일 등록됨 (원본 사진은 서류함에서 추가 가능)"

        st.markdown(
            f'<div style="background:{h_bg}; border:1px solid {h_bd}; border-radius:9px; padding:0.52rem 0.72rem; margin-bottom:6px;">'
            f'<div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">'
            f'<span style="font-size:0.83rem; font-weight:800; color:#0F172A;">2. 보건증 (식품위생법 필수)</span>'
            f'<span style="font-size:0.74rem; font-weight:800; color:{h_tx};">{html.escape(h_badge)}</span>'
            f'</div>'
            f'<div style="font-size:0.72rem; color:#475569; margin-top:3px;">{html.escape(h_sub)}</div>'
            f'</div>',
            unsafe_allow_html=True,
        )

        if sub_mode == "edit":
            emp_ph_now = str(row_data.get("연락처", "")).strip()
            worker_nm_now = act_name or old_name
            if hlth_info["pdf_url"]:
                ha1, ha2 = st.columns([1.05, 1.35])
                with ha1:
                    st.link_button("📄 보건증 원본 열기", hlth_info["pdf_url"], width="stretch")
                with ha2:
                    st.button(
                        f"📎 서류함 · 통장/신분증 ({aux_done_cnt}/{len(aux_items)})",
                        width="stretch",
                        key=f"m_top_docs1_{kind}_{sheet_r}",
                        on_click=_set_staff_dlg_submode,
                        args=(sub_key, "docs"),
                    )
            elif cur_status != "퇴사" and h_st != "ok" and is_valid_staff_phone(emp_ph_now):
                ha1, ha2 = st.columns([1.25, 1.15])
                with ha1:
                    if st.button("🏥 보건증 제출링크 카톡", width="stretch", key=f"m_quick_hlth_{kind}_{sheet_r}"):
                        exp_s = str(row_data.get("보건증만료일", "")).strip()
                        d_left_v = None
                        if exp_s:
                            try:
                                d_left_v = (datetime.date.fromisoformat(exp_s[:10]) - kst_today()).days
                            except Exception:
                                d_left_v = None
                        ok_h, msg_h = enqueue_health_cert_notify(
                            db_id=db_id,
                            store_name=selected_store,
                            emp_name=worker_nm_now,
                            to_phone=emp_ph_now,
                            expiry_date=exp_s,
                            days_left=d_left_v,
                            app_cfg=app_cfg,
                        )
                        if ok_h:
                            _clear_all_staff_caches()
                            st.session_state["staff_saved_banner"] = f"🏥 [{worker_nm_now}] 님에게 보건증 모바일 제출 링크를 카톡 발송했습니다! ({msg_h})"
                            st.rerun()
                        else:
                            st.error(f"발송 실패: {msg_h}")
                with ha2:
                    st.button(
                        f"📎 서류함 · 직접등록 ({aux_done_cnt}/{len(aux_items)})",
                        width="stretch",
                        key=f"m_top_docs2_{kind}_{sheet_r}",
                        on_click=_set_staff_dlg_submode,
                        args=(sub_key, "docs"),
                    )
            else:
                st.button(
                    f"📎 서류 보관함 · 보건증/통장/신분증 요청·등록 ({aux_done_cnt}/{len(aux_items)})",
                    disabled=(cur_status == "퇴사" and not hlth_info["pdf_url"] and aux_done_cnt == 0),
                    width="stretch",
                    key=f"m_top_docs3_{kind}_{sheet_r}",
                    on_click=_set_staff_dlg_submode,
                    args=(sub_key, "docs"),
                )

    # ---- [4순위 연동 · 지연 로딩] 토글 클릭 시에만 급여히스토리 시트 조회 (팝업 오픈 속도 0.08초 유지) ----
    if st.toggle(
        "📊 누적 정산 · 최근 3개월 급여 및 진행월 출근 이력 보기",
        value=False,
        key=f"m_pay_ins_tgl_{selected_store}_{kind}_{sheet_r}",
    ):
        try:
            _pay_day_cfg = int(float(app_cfg.get("payroll_start_day", "5") or 5))
        except Exception:
            _pay_day_cfg = 5
        pay_insights = load_staff_payroll_insights(
            db_id=db_id,
            hist_id=str(store_cfg.get("hist_id", "") or ""),
            payroll_start_day=_pay_day_cfg,
            cache_ver=get_db_cache_version(db_id),
        )
        emp_pay_stat = pay_insights.get(old_name) or (pay_insights.get(act_name) if act_name else None)
        emp_att_stat = pay_insights.get(act_name) if (act_name and act_name in pay_insights) else pay_insights.get(old_name)
        stat_parts = []
        if emp_pay_stat and emp_pay_stat.get("months_cnt", 0) > 0:
            stat_parts.append(f"누적 정산 **{emp_pay_stat['months_cnt']}개월** (총 실지급 **{emp_pay_stat['total_net']:,}원**)")
            r3_txts = [
                f"`{x['ym']}` {x['hhmm'] + ' · ' if x.get('hhmm') else ''}{x['net']:,}원"
                for x in emp_pay_stat.get("recent_3", [])
            ]
            if r3_txts:
                stat_parts.append("최근 정산: " + " / ".join(r3_txts))
        if emp_att_stat and emp_att_stat.get("ongoing_shifts", 0) > 0:
            stat_parts.append(
                f"진행월({emp_att_stat.get('ongoing_period', '')}) 출근 **{emp_att_stat['ongoing_shifts']}회** (**{emp_att_stat.get('ongoing_hhmm', '00:00')}**)"
            )
        if stat_parts:
            st.caption("📊 " + " &nbsp;|&nbsp; ".join(stat_parts))
        else:
            st.caption("📊 아직 집계된 급여 정산 · 진행월 출근 이력이 없습니다.")

    # ---- 서브모드 4: 보건증 · 인사서류 보관함 (통장사본·신분증·서면계약서) 온라인 제출 요청 및 직접 등록 ----
    if sub_mode == "docs":
        st.divider()
        worker_target_nm = act_name or old_name
        personal_docs_url = build_brand_docs_url(
            db_id=db_id,
            store_name=selected_store,
            emp_name=worker_target_nm,
        )
        st.markdown("#### 📎 서류 보관함 · 온라인 제출 요청 / 직접 등록")

        # 보관 중인 전체 서류(보건증 + 통장사본 + 신분증사본 + 가족관계증명서) 상태 카드 표시
        doc_cards_html = []
        uploaded_doc_links: list[tuple[str, str]] = []
        if con_st == "paper_pdf" and con_info["pdf_url"]:
            uploaded_doc_links.append(("서면 근로계약서", con_info["pdf_url"]))
        for p_item in doc_prog["items"]:
            p_st = p_item["state"]
            if p_st == "done":
                bg_c, bd_c, tx_c = "#ECFDF5", "#6EE7B7", "#065F46"
            elif p_st == "requested":
                bg_c, bd_c, tx_c = "#FFFBEB", "#F59E0B", "#92400E"
            elif p_st == "date_only":
                bg_c, bd_c, tx_c = "#F0FDF4", "#BBF7D0", "#166534"
            else:
                bg_c, bd_c, tx_c = "#F8FAFC", "#CBD5E1", "#64748B"
            doc_cards_html.append(
                f'<div style="flex:1 1 155px; background:{bg_c}; border:1px solid {bd_c}; border-radius:9px; padding:0.46rem 0.66rem;">'
                f'<div style="display:flex; justify-content:space-between; align-items:center; gap:4px;">'
                f'<span style="font-size:0.79rem; font-weight:800; color:#0F172A;">{html.escape(p_item["doc_type"])}</span>'
                f'<span style="font-size:0.72rem; font-weight:800; color:{tx_c};">{html.escape(p_item["badge"])}</span>'
                f'</div>'
                f'<div style="font-size:0.7rem; color:#475569; margin-top:2px;">{html.escape(p_item["detail"])}</div>'
                f'</div>'
            )
            if p_item.get("drive_url"):
                uploaded_doc_links.append((p_item["doc_type"], p_item["drive_url"]))

        st.markdown(
            f'<div style="display:flex; flex-wrap:wrap; gap:7px; margin:2px 0 8px 0;">{"".join(doc_cards_html)}</div>',
            unsafe_allow_html=True,
        )
        if uploaded_doc_links:
            dl_cols = st.columns(min(4, len(uploaded_doc_links)))
            for dl_i, (dl_tp, dl_url) in enumerate(uploaded_doc_links):
                with dl_cols[dl_i % len(dl_cols)]:
                    st.link_button(f"📄 {dl_tp} 원본 열기", dl_url, width="stretch")

        st.caption("직원 휴대폰으로 전용 링크(로그인 불필요 · 카메라 촬영 제출)를 카톡 발송하거나, 매장에서 받은 사진/PDF를 아래에서 직접 업로드할 수 있습니다.")
        st.code(personal_docs_url, language="text")

        req_c1, req_c2 = st.columns([1.4, 1.1])
        with req_c1:
            default_req = ["보건증"] if not str(row_data.get("보건증만료일", "")).strip() else ["보건증", "통장사본", "신분증사본"]
            req_types = st.multiselect(
                "요청할 서류 선택",
                options=["보건증", "통장사본", "신분증사본", "가족관계증명서"],
                default=default_req,
                key=f"m_doc_req_tps_{kind}_{sheet_r}",
            )
        with req_c2:
            req_ph = st.text_input(
                "수신 휴대폰 번호",
                value=str(row_data.get("연락처", "")),
                placeholder="숫자만 입력 (예: 01012345678)",
                key=f"m_doc_req_ph_{kind}_{sheet_r}",
            )

        if st.button("💬 선택한 서류 제출 링크 카톡(문자) 발송", type="primary", width="stretch", key=f"m_doc_send_btn_{kind}_{sheet_r}"):
            if not is_valid_staff_phone(req_ph):
                st.error("유효한 휴대폰 번호(010-XXXX-XXXX)를 입력해 주세요.")
            elif not req_types:
                st.error("요청할 서류를 최소 1개 이상 선택해 주세요.")
            else:
                if req_types == ["보건증"]:
                    exp_s = str(row_data.get("보건증만료일", "")).strip()
                    d_left_v = None
                    if exp_s:
                        try:
                            d_left_v = (datetime.date.fromisoformat(exp_s[:10]) - kst_today()).days
                        except Exception:
                            d_left_v = None
                    ok_d, msg_d = enqueue_health_cert_notify(
                        db_id=db_id, store_name=selected_store, emp_name=worker_target_nm,
                        to_phone=req_ph, expiry_date=exp_s, days_left=d_left_v, app_cfg=app_cfg,
                    )
                else:
                    ok_d, msg_d = enqueue_docs_request_notify(
                        db_id=db_id, store_name=selected_store, emp_name=worker_target_nm,
                        to_phone=req_ph, needed_docs=req_types, app_cfg=app_cfg,
                    )
                if ok_d:
                    _clear_all_staff_caches()
                    st.session_state.pop(sub_key, None)
                    st.session_state["staff_saved_banner"] = f"💬 [{worker_target_nm}] 님에게 {', '.join(req_types)} 모바일 제출 링크를 발송 요청하고 진행상태('📤 요청중')에 기록했습니다! ({msg_d})"
                    st.rerun()
                else:
                    st.error(f"발송 실패: {msg_d}")

        emp_doc_events = []
        for _k_ev in {old_name, act_name}:
            if _k_ev and _k_ev in staff_docs_map:
                emp_doc_events.extend(staff_docs_map[_k_ev])
        for _c_ev in emp_contracts:
            _c_done = _c_ev.get("상태") == "서명완료"
            emp_doc_events.append({
                "제출일시": str(_c_ev.get("서명일시") if _c_done else _c_ev.get("생성일시") or ""),
                "서류종류": "전자 근로계약서",
                "드라이브링크": str(_c_ev.get("드라이브PDF링크", "")).strip() if _c_done else "",
                "제출경로": "전자서명 완료" if _c_done else "서명요청 발송",
                "메모": f"{_c_ev.get('임금구분', '')} {clean_int(_c_ev.get('금액', 0)):,}원",
            })
        emp_doc_events.sort(key=lambda x: x.get("제출일시", ""), reverse=True)
        if emp_doc_events:
            with st.expander(f"🕒 최근 계약 · 서류 요청 및 제출 이력 ({len(emp_doc_events)}건)", expanded=False):
                for ev in emp_doc_events[:15]:
                    is_up = bool(str(ev.get("드라이브링크", "")).strip())
                    st_tag = "✅ 완료" if is_up else "📤 요청/대기"
                    ts_s = str(ev.get("제출일시", ""))[:16]
                    dt_s = str(ev.get("서류종류", ""))
                    src_s = str(ev.get("제출경로", ""))
                    memo_s = f" · {ev['메모']}" if ev.get("메모") else ""
                    link_md = f" · [원본 열기]({ev['드라이브링크']})" if is_up else ""
                    st.markdown(f"- `{ts_s}` **{st_tag}** — **{dt_s}** ({src_s}{memo_s}){link_md}")

        preload_doc_tp = st.session_state.pop(doc_preload_key, "")
        upload_type_opts = ["보건증", "근로계약서", "통장사본", "신분증사본", "가족관계증명서", "기타서류"]
        upload_type_labels = {
            "보건증": "보건증 (검진일+1년 만료일 명부 자동 반영)",
            "근로계약서": "근로계약서 (서면·종이 계약서 사진·스캔본)",
            "통장사본": "통장사본",
            "신분증사본": "신분증사본",
            "가족관계증명서": "가족관계증명서 (연소근로자)",
            "기타서류": "기타 인사서류",
        }
        default_up_idx = upload_type_opts.index(preload_doc_tp) if preload_doc_tp in upload_type_opts else 0
        with st.expander("매장 PC/태블릿에서 사진 · 스캔 파일 직접 업로드하기", expanded=bool(preload_doc_tp)):
            up_c1, up_c2 = st.columns(2)
            adm_dtype = up_c1.selectbox(
                "서류 종류",
                upload_type_opts,
                index=default_up_idx,
                format_func=lambda x: upload_type_labels.get(x, x),
                key=f"m_adm_dtp_{kind}_{sheet_r}",
            )
            adm_exam = up_c2.date_input("검진일 (보건증인 경우)", value=kst_today(), max_value=kst_today(), disabled=(adm_dtype != "보건증"), key=f"m_adm_ex_{kind}_{sheet_r}")
            adm_file = st.file_uploader("사진(JPG/PNG) 또는 PDF 선택", type=["jpg", "jpeg", "png", "webp", "pdf"], key=f"m_adm_f_{kind}_{sheet_r}")
            if st.button("드라이브 저장 및 명부 반영", width="stretch", key=f"m_adm_up_go_{kind}_{sheet_r}"):
                if adm_file is None:
                    st.error("업로드할 파일을 선택해 주세요.")
                else:
                    ex_s = adm_exam.strftime("%Y-%m-%d") if adm_dtype == "보건증" else ""
                    exp_s = calc_health_expiry_from_exam(adm_exam) if adm_dtype == "보건증" else ""
                    res_up = save_and_upload_staff_document(
                        db_id=db_id,
                        store_name=selected_store,
                        folder_id=str(store_cfg.get("folder_id") or ""),
                        emp_name=old_name,
                        gubun=kind,
                        doc_type=adm_dtype,
                        raw_bytes=adm_file.getvalue(),
                        orig_filename=adm_file.name,
                        exam_date=ex_s,
                        expiry_date=exp_s,
                        source_label="관리자직접등록",
                        send_telegram=False,
                    )
                    st.session_state.pop(sub_key, None)
                    st.session_state["staff_saved_banner"] = (
                        f"📎 [{old_name}] 님의 **{adm_dtype}** 서류를 구글 드라이브에 보관했습니다!"
                        + (f" (보건증 만료일 `{res_up['expiry_date']}` 자동 반영)" if res_up.get("expiry_date") else "")
                    )
                    _clear_all_staff_caches()
                    st.rerun()

        st.button(
            "← 정보 수정으로 돌아가기",
            width="stretch",
            key=f"m_doc_back_{kind}_{sheet_r}",
            on_click=_set_staff_dlg_submode,
            args=(sub_key, "edit"),
        )
        return

    # ---- 서브모드 2: 퇴사 처리 / 재입사 복귀 ----
    if sub_mode == "retire":
        st.divider()
        if cur_status != "퇴사":
            st.markdown("#### 🚪 퇴사 처리")
            st.caption("과거 급여·근무 기록은 그대로 보존되며, 출퇴근기록부와 주간스케줄 명단에서만 즉시 제외됩니다.")
            ret_date = st.date_input("퇴사일자", value=_parse_iso_date_safe(old_ret), key=f"m_ret_dt_{kind}_{sheet_r}")
            ret_note = st.text_input("퇴사 메모 추가 (선택)", placeholder="예: 학업 사유 자진퇴사", key=f"m_ret_nt_{kind}_{sheet_r}")
            rc1, rc2 = st.columns(2)
            with rc1:
                if st.button("퇴사 처리 확정", type="primary", width="stretch", key=f"m_ret_ok_{kind}_{sheet_r}"):
                    merged_m = f"{old_memo} {ret_note.strip()}".strip() if ret_note.strip() else old_memo
                    update_single_staff_row(
                        db_id, kind, cols_spec, sheet_r,
                        {"상태": "퇴사", "퇴사일자": ret_date.strftime("%Y-%m-%d"), "메모": merged_m},
                        expected_name=old_name, expected_join_date=old_join, expected_status=cur_status,
                    )
                    st.session_state.pop(sub_key, None)
                    st.session_state["staff_saved_banner"] = f"🚪 [{kind}] **{old_name}** 님이 퇴사 처리되었습니다. (퇴사일: {ret_date.strftime('%Y-%m-%d')})"
                    _clear_all_staff_caches()
                    st.rerun()
            with rc2:
                st.button(
                    "← 정보 수정으로 돌아가기",
                    width="stretch",
                    key=f"m_ret_back_{kind}_{sheet_r}",
                    on_click=_set_staff_dlg_submode,
                    args=(sub_key, "edit"),
                )
        else:
            st.markdown("#### 🔄 재입사(재직) 복귀")
            st.caption(f"이전 근무 이력(`{old_join}~{old_ret}`)은 메모에 자동 보존되며, 기존 계좌·연락처가 유지됩니다.")
            re_join_dt = st.date_input("재입사 일자", value=kst_today(), key=f"m_reh_dt_{kind}_{sheet_r}")
            if is_reg_edit:
                c1, c2 = st.columns(2)
                re_cpay = c1.number_input("계약 월급여 (세전, 원)", min_value=0, value=clean_int(row_data.get("계약급여", 3500000)) or 3500000, step=50000)
                re_tax = c2.number_input("월 제세금 (원)", min_value=0, value=clean_int(row_data.get("제세금", 242320)), step=1000)
                re_wage = 0
            else:
                re_wage = st.number_input("적용 시급 (원)", min_value=0, value=clean_int(row_data.get("시급", 12000)) or 12000, step=100)
                re_cpay, re_tax = 0, 0
            re_memo = st.text_input("추가 메모 (선택)", placeholder="예: 방학 시즌 재근무", key=f"m_reh_nt_{kind}_{sheet_r}")
            rc1, rc2 = st.columns(2)
            with rc1:
                if st.button("재입사 복귀 확정", type="primary", width="stretch", key=f"m_reh_ok_{kind}_{sheet_r}"):
                    new_m = _compose_rehire_memo(old_join, old_ret, old_memo, re_memo.strip())
                    upd_d = {"입사일자": re_join_dt.strftime("%Y-%m-%d"), "퇴사일자": "", "상태": "재직", "메모": new_m}
                    if is_reg_edit:
                        upd_d["계약급여"] = str(int(re_cpay))
                        upd_d["제세금"] = str(int(re_tax))
                        upd_d["계산급여"] = str(max(0, int(re_cpay) - int(re_tax)))
                    else:
                        upd_d["시급"] = str(int(re_wage))
                    update_single_staff_row(
                        db_id, kind, cols_spec, sheet_r, upd_d,
                        expected_name=old_name, expected_join_date=old_join, expected_status="퇴사",
                    )
                    if not is_reg_edit:
                        notify_new_part_staff(old_name, re_join_dt.strftime("%Y-%m-%d"), int(re_wage), f"[재입사 복귀] {new_m}", app_cfg, selected_store)
                    st.session_state.pop(sub_key, None)
                    st.session_state["staff_saved_banner"] = f"🔄 [{kind}] **{old_name}** 님이 재입사(재직)로 복귀되었습니다!"
                    _clear_all_staff_caches()
                    st.rerun()
            with rc2:
                st.button(
                    "← 정보 수정으로 돌아가기",
                    width="stretch",
                    key=f"m_reh_back_{kind}_{sheet_r}",
                    on_click=_set_staff_dlg_submode,
                    args=(sub_key, "edit"),
                )
        return

    # ---- 서브모드 3: 안전 행 삭제 ----
    if sub_mode == "delete":
        st.divider()
        st.markdown("#### 🗑️ 시트 행 영구 삭제")
        hist = check_staff_work_history(db_id, old_name, act_name)
        total_refs = hist["attendance"] + hist["reg_change"] + hist["contracts"]

        if total_refs > 0:
            st.warning(
                f"⚠️ **{old_name}** 님은 시스템에 연결된 근무·계약 기록이 있습니다.\n\n"
                f"- 출퇴근 기록: **{hist['attendance']}건**\n"
                f"- 정규직 근태변동: **{hist['reg_change']}건**\n"
                f"- 전자 근로계약서: **{hist['contracts']}건**\n\n"
                f"실제 근무했던 직원은 행을 삭제하면 과거 급여 대조 및 재입사 중복 방지가 풀리므로 **[퇴사 처리]**를 권장합니다."
            )
            if cur_status != "퇴사":
                st.button(
                    "🚪 삭제 대신 안전하게 퇴사 처리로 이동 (권장)",
                    type="primary",
                    width="stretch",
                    key=f"m_del_toret_{kind}_{sheet_r}",
                    on_click=_set_staff_dlg_submode,
                    args=(sub_key, "retire"),
                )
            force_ok = st.checkbox(
                "오입력·중복 행임을 확인했으며 시트에서 영구 삭제하는 것에 동의합니다.",
                value=False,
                key=f"m_del_force_{kind}_{sheet_r}",
            )
        else:
            st.caption("연결된 출퇴근 기록 및 전자 근로계약서가 없는 행입니다. 삭제 후에는 되돌릴 수 없습니다.")
            force_ok = True

        dc1, dc2 = st.columns(2)
        with dc1:
            if st.button("시트에서 영구 삭제", type="primary" if total_refs == 0 else "secondary", disabled=not force_ok, width="stretch", key=f"m_del_yes_{kind}_{sheet_r}"):
                delete_single_staff_row(
                    db_id, kind, cols_spec, sheet_r,
                    expected_name=old_name, expected_join_date=old_join, expected_status=cur_status,
                )
                st.session_state.pop(sub_key, None)
                st.session_state["staff_saved_banner"] = f"🗑️ [{kind}] **{old_name}** 님의 행을 삭제했습니다."
                _clear_all_staff_caches()
                st.rerun()
        with dc2:
            st.button(
                "← 정보 수정으로 돌아가기",
                width="stretch",
                key=f"m_del_back_{kind}_{sheet_r}",
                on_click=_set_staff_dlg_submode,
                args=(sub_key, "edit"),
            )
        return

    # ---- 기본 서브모드 1: 인사·계좌·연락처 수정 + 하단 원스톱 보조 액션 ----
    status_idx = 1 if cur_status == "퇴사" else 0
    cur_bank = normalize_bank_name(row_data.get("은행명", ""))
    bank_opts = BANK_OPTIONS if (not cur_bank or cur_bank in BANK_OPTIONS) else [cur_bank] + BANK_OPTIONS
    bank_idx = bank_opts.index(cur_bank) if cur_bank in bank_opts else 0

    with st.form(f"dlg_edit_staff_form_{kind}_{sheet_r}", border=False):
        if is_reg_edit:
            old_cpay = clean_int(row_data.get("계약급여", 0))
            old_tax = clean_int(row_data.get("제세금", 0))
            old_wage = 0
            er1, er2, er3, er4, er5 = st.columns([1.0, 1.0, 1.1, 1.0, 0.85])
            e_join = er1.text_input("입사일자", value=old_join, placeholder="숫자 8자리 (예: 20260126)")
            e_retire = er2.text_input("퇴사일자", value=old_ret, placeholder="숫자 8자리 (예: 20261120)")
            e_name = er3.text_input("이름 (계좌 예금주명)*", value=old_name)
            e_actual = er4.text_input("실근무자 (선택)", value=act_name)
            e_status = er5.selectbox("상태", options=["재직", "퇴사"], index=status_idx)

            ep1, ep2, ep3, ep4 = st.columns([1.1, 1.0, 1.0, 1.3])
            e_cpay = ep1.number_input("계약급여 (세전, 원)", min_value=0, value=old_cpay, step=50000)
            e_tax = ep2.number_input("월 제세금 (공제액)", min_value=0, value=old_tax, step=1000)
            e_bank = ep3.selectbox("은행명", options=bank_opts, index=bank_idx)
            e_acct = ep4.text_input("계좌번호", value=clean_account_digits(row_data.get("계좌번호", "")), placeholder="하이픈(-) 없이 숫자만 입력")
            e_wage = 0
        else:
            old_wage = clean_int(row_data.get("시급", 0))
            e_cpay, e_tax = 0, 0
            ep1, ep2, ep3, ep4, ep5 = st.columns([1.0, 1.0, 1.1, 1.0, 0.85])
            e_join = ep1.text_input("입사일자", value=old_join, placeholder="숫자 8자리 (예: 20260126)")
            e_retire = ep2.text_input("퇴사일자", value=old_ret, placeholder="숫자 8자리 (예: 20261120)")
            e_name = ep3.text_input("이름 (계좌 예금주명)*", value=old_name)
            e_actual = ep4.text_input("실근무자 (선택)", value=act_name)
            e_status = ep5.selectbox("상태", options=["재직", "퇴사"], index=status_idx)

            er1, er2, er3 = st.columns([1.0, 1.0, 1.5])
            e_wage = er1.number_input("시급 (원)", min_value=0, value=old_wage, step=100)
            e_bank = er2.selectbox("은행명", options=bank_opts, index=bank_idx)
            e_acct = er3.text_input("계좌번호", value=clean_account_digits(row_data.get("계좌번호", "")), placeholder="하이픈(-) 없이 숫자만 입력")

        ec1, ec2, ec3, ec4 = st.columns([1.15, 1.1, 1.0, 1.25])
        e_ssn = ec1.text_input("주민등록번호", value=str(row_data.get("주민번호", "")), placeholder="숫자 13자리만 입력")
        e_phone = ec2.text_input("연락처 (카톡용)", value=str(row_data.get("연락처", "")), placeholder="숫자만 입력 (예: 01012345678)")
        e_health = ec3.text_input("보건증 만료일", value=str(row_data.get("보건증만료일", "")), placeholder="숫자 8자리 (예: 20271118)")
        e_email = ec4.text_input("이메일 (선택)", value=str(row_data.get("이메일", "")))
        e_memo = st.text_input("메모 (직책 / 선호시간 / 특이사항)", value=old_memo)

        fb1, fb2 = st.columns([2.4, 1.0])
        save_clicked = fb1.form_submit_button("변경사항 저장", type="primary", width="stretch")
        close_clicked = fb2.form_submit_button("닫기", width="stretch")

    if close_clicked:
        st.session_state.pop(sub_key, None)
        st.rerun()

    if save_clicked:
        if not e_name.strip():
            st.error("직원 이름은 비워둘 수 없습니다.")
            return
        fmt_ph = normalize_staff_phone(e_phone)[1] if e_phone.strip() else ""
        clean_e_acct = clean_account_digits(e_acct)
        preserved_tg = str(row_data.get("텔레그램ID", "")).strip()
        if is_reg_edit:
            calc_v = max(0, int(e_cpay) - int(e_tax))
            upd_dict = {
                "입사일자": format_iso_date8(e_join), "퇴사일자": format_iso_date8(e_retire),
                "이름": e_name.strip(), "실근무자": e_actual.strip(),
                "주민번호": format_kr_rrn(e_ssn), "은행명": normalize_bank_name(e_bank), "계좌번호": clean_e_acct,
                "계약급여": str(int(e_cpay)) if int(e_cpay) > 0 else "",
                "제세금": str(int(e_tax)), "계산급여": str(calc_v) if calc_v > 0 else "",
                "상태": e_status, "메모": e_memo.strip(), "이메일": e_email.strip(),
                "텔레그램ID": preserved_tg, "보건증만료일": format_iso_date8(e_health), "연락처": fmt_ph,
            }
            update_single_staff_row(db_id, "정규직", REG_COLS, sheet_r, upd_dict, expected_name=old_name, expected_join_date=old_join, expected_status=cur_status)
            st.session_state["staff_saved_banner"] = f"✅ [정규직] **{e_name.strip()}** 님 정보가 저장되었습니다. (계산급여: {calc_v:,}원)"
        else:
            upd_dict = {
                "입사일자": format_iso_date8(e_join), "퇴사일자": format_iso_date8(e_retire),
                "이름": e_name.strip(), "실근무자": e_actual.strip(),
                "주민번호": format_kr_rrn(e_ssn), "은행명": normalize_bank_name(e_bank), "계좌번호": clean_e_acct,
                "시급": str(int(e_wage)) if int(e_wage) > 0 else "",
                "상태": e_status, "메모": e_memo.strip(), "이메일": e_email.strip(),
                "텔레그램ID": preserved_tg, "보건증만료일": format_iso_date8(e_health), "연락처": fmt_ph,
            }
            update_single_staff_row(db_id, "파트타임", PART_COLS, sheet_r, upd_dict, expected_name=old_name, expected_join_date=old_join, expected_status=cur_status)
            notify_single_part_wage_change(e_name.strip(), old_wage, int(e_wage), app_cfg, selected_store)
            st.session_state["staff_saved_banner"] = f"✅ [파트타임] **{e_name.strip()}** 님 정보가 저장되었습니다."

        st.session_state.pop(sub_key, None)
        _clear_all_staff_caches()
        st.rerun()

    # 하단 인사 보조 액션 (평소 메인 화면에는 노출되지 않고 해당 직원 팝업 내부에서만 안전하게 접근)
    st.divider()
    sa1, sa2, sa3, sa4 = st.columns([1.25, 1.2, 1.05, 0.85])
    with sa1:
        con_btn_lbl = "💬 새 계약서 재발급" if con_st in ("done", "paper_pdf", "legacy") else "💬 계약서 발급·발송"
        if st.button(con_btn_lbl, disabled=(cur_status == "퇴사"), width="stretch", key=f"m_go_con_{kind}_{sheet_r}"):
            st.session_state.pop(sub_key, None)
            st.session_state["_pending_open_contract"] = {"kind": kind, "row": row_data}
            st.rerun()
    with sa2:
        st.button(
            "📎 보건증·서류 요청/등록",
            disabled=(cur_status == "퇴사"),
            width="stretch",
            key=f"m_go_docs_{kind}_{sheet_r}",
            on_click=_set_staff_dlg_submode,
            args=(sub_key, "docs"),
        )
    with sa3:
        ret_btn_lbl = "🔄 재입사 복귀..." if cur_status == "퇴사" else "🚪 퇴사 처리..."
        st.button(
            ret_btn_lbl,
            width="stretch",
            key=f"m_go_ret_{kind}_{sheet_r}",
            on_click=_set_staff_dlg_submode,
            args=(sub_key, "retire"),
        )
    with sa4:
        st.button(
            "🗑️ 행 삭제...",
            width="stretch",
            key=f"m_go_del_{kind}_{sheet_r}",
            on_click=_set_staff_dlg_submode,
            args=(sub_key, "delete"),
        )


# ==============================================================================
# 모달 팝업 D: 전자 근로계약서 발급 및 카톡 발송
# ==============================================================================
def build_contract_sign_url(contract_id: str, store_name: str) -> str:
    return build_brand_contract_url(contract_id, store_name)


@st.dialog("전자 근로계약서 발급 및 카톡 발송", width="large")
def _open_issue_contract_dialog(preselected_kind: str = "", preselected_row: dict | None = None):
    DIRECT_OPT = "+ 직접 입력 (명부 등록 전 신규 입사자에게 바로 카톡 발송)"
    staff_lookup: dict[str, dict] = {}
    staff_options: list[str] = [DIRECT_OPT]
    preselect_idx = 0

    for g_lbl, df_src, pay_col, pay_kind_lbl, def_amt in [
        ("파트타임", df_part, "시급", "시급", 12000),
        ("정규직", df_reg, "계약급여", "월급", 3000000),
    ]:
        if df_src.empty:
            continue
        for _, r in df_src.iterrows():
            nm = str(r.get("이름", "")).strip()
            act_nm = str(r.get("실근무자", "")).strip()
            st_val = str(r.get("상태", "재직")).strip()
            if not nm or st_val == "퇴사":
                continue
            disp_act = f" / 실근무: {act_nm}" if act_nm and act_nm != nm else ""
            amt_v = clean_int(r.get(pay_col, def_amt)) or def_amt
            lbl = f"[{g_lbl}] {nm}{disp_act} ({pay_kind_lbl} {amt_v:,}원)"
            staff_options.append(lbl)
            staff_lookup[lbl] = {
                "구분": g_lbl,
                "직원명": nm,
                "근로개시일": str(r.get("입사일자", "")).strip(),
                "임금구분": pay_kind_lbl,
                "금액": amt_v,
                "주민번호": str(r.get("주민번호", "")).strip(),
                "은행명": normalize_bank_name(r.get("은행명", "")),
                "계좌번호": str(r.get("계좌번호", "")).strip(),
                "이메일": str(r.get("이메일", "")).strip(),
                "연락처": str(r.get("연락처", "")).strip(),
            }
            if (
                preselected_row is not None
                and preselected_kind == g_lbl
                and int(r["_sheet_row"]) == int(preselected_row["_sheet_row"])
            ):
                preselect_idx = len(staff_options) - 1

    sel_lbl = st.selectbox(
        "대상 직원 선택 (신규 입사자는 '+ 직접 입력' 상태로 바로 작성)",
        options=staff_options,
        index=preselect_idx,
        key=f"dlg_c_sel_{selected_store}_{preselected_kind}_{preselect_idx}",
    )
    prefill = staff_lookup.get(sel_lbl, {})
    default_name = prefill.get("직원명", "")
    default_pay_type = prefill.get("임금구분", "시급")
    default_pay_amt = prefill.get("금액", 12000 if default_pay_type == "시급" else 3000000)
    default_start_date = _parse_iso_date_safe(prefill.get("근로개시일", ""))

    if not prefill:
        st.caption("💡 이름·휴대폰·시급만 입력해 카톡으로 보내면, 직원이 서명할 때 주민번호·계좌·주소를 직접 입력하고 명부에도 자동 등록됩니다.")

    k_sfx = f"dlg_c_{selected_store}_{sel_lbl}"
    c_col1, c_col2, c_col3 = st.columns(3)
    with c_col1:
        c_type = st.selectbox("계약 유형", ["기간의 정함이 없는 경우", "기간의 정함이 있는 경우"], key=f"t_{k_sfx}")
        c_emp_name = st.text_input("직원 성명*", value=default_name, disabled=bool(default_name), placeholder="예: 홍길동", key=f"nm_{k_sfx}")
        c_emp_phone = st.text_input("직원 휴대폰 번호 (카톡 발송용)*", value=prefill.get("연락처", ""), placeholder="숫자만 입력 (예: 01012345678)", key=f"ph_{k_sfx}")
        c_start_date = st.date_input("근로개시일", value=default_start_date, key=f"sd_{k_sfx}")
        c_end_date = None
        if c_type == "기간의 정함이 있는 경우":
            c_end_date = st.date_input("근로종료일", value=default_start_date + datetime.timedelta(days=365), key=f"ed_{k_sfx}")

    with c_col2:
        pay_type_idx = 0 if default_pay_type == "시급" else 1
        c_pay_type = st.selectbox("임금 구분", ["시급", "월급"], index=pay_type_idx, key=f"pt_{k_sfx}")
        c_pay_amt = st.number_input(
            "임금 금액 (원)",
            min_value=0,
            value=int(default_pay_amt) if c_pay_type == default_pay_type else (12000 if c_pay_type == "시급" else 3000000),
            step=100 if c_pay_type == "시급" else 50000,
            key=f"pa_{k_sfx}",
        )
        c_bonus = st.text_input("상여금", value="없음", key=f"bn_{k_sfx}")
        c_other_pay = st.text_input("기타급여(제수당 등)", value="없음", key=f"op_{k_sfx}")

    with c_col3:
        c_w_start = st.text_input("소정근로 시작시간", value=app_cfg.get("default_work_start", "17:00"), placeholder="숫자 4자리 (예: 1700)", key=f"ws_{k_sfx}")
        c_w_end = st.text_input("소정근로 종료시간", value=app_cfg.get("default_work_end", "22:00"), placeholder="숫자 4자리 (예: 2200)", key=f"we_{k_sfx}")
        try:
            _def_brk = min(180, max(0, int(float(app_cfg.get("default_break_min", "30") or 30))))
        except Exception:
            _def_brk = 30
        c_break = st.number_input("휴게시간 (분)", min_value=0, max_value=180, value=_def_brk, step=10, key=f"bk_{k_sfx}")
        c_days = st.number_input("주 근무일수 (일)", min_value=1, max_value=7, value=5, key=f"dy_{k_sfx}")
        c_rest = st.selectbox("주휴요일", ["월", "화", "수", "목", "금", "토", "일"], index=0, key=f"rs_{k_sfx}")

    c_job = st.text_input("업무의 내용", value=app_cfg.get("default_job_desc", "홀 서빙 및 주방 보조 등 매장 운영 전반"), key=f"jb_{k_sfx}")
    default_ins = ["고용보험", "산재보험"] if c_pay_type == "시급" else ["고용보험", "산재보험", "국민연금", "건강보험"]
    c_ins = st.multiselect("사회보험 적용여부", ["고용보험", "산재보험", "국민연금", "건강보험"], default=default_ins, key=f"in_{k_sfx}")

    c_include_nda = st.checkbox("🔒 비밀유지 및 경업금지 서약서 함께 받기", value=(prefill.get("구분") == "정규직"), key=f"nda_{k_sfx}")
    _, raw_age = extract_birth_and_age_from_rrn(prefill.get("주민번호", ""))
    try:
        detected_age = int(raw_age) if raw_age is not None and str(raw_age).strip() != "" else None
    except (ValueError, TypeError):
        detected_age = None
    auto_is_minor = detected_age is not None and detected_age < 18
    c_is_minor = st.checkbox(
        "👨‍👩‍👧 연소근로자(만 18세 미만) 계약서 및 친권자 동의서 함께 받기"
        + (f" — [자동감지: 만 {detected_age}세]" if auto_is_minor else ""),
        value=auto_is_minor,
        key=f"mn_{k_sfx}",
    )
    c_auto_kakao = st.checkbox("💬 발급 즉시 직원 휴대폰으로 카카오 알림톡(문자 자동대체) 발송", value=True, key=f"kk_{k_sfx}")

    b1, b2 = st.columns([2.2, 1.0])
    with b1:
        if st.button("💬 계약서 발급 및 카톡 발송", type="primary", width="stretch", key=f"go_{k_sfx}"):
            final_emp_name = default_name if default_name else c_emp_name.strip()
            _, fmt_c_phone = normalize_staff_phone(c_emp_phone)
            if not final_emp_name:
                st.error("직원 성명을 입력해 주세요.")
                return
            if c_auto_kakao and not is_valid_staff_phone(c_emp_phone):
                st.error("카톡(문자) 발송을 위해 직원 휴대폰 번호(010-XXXX-XXXX)를 입력해 주세요.")
                return

            if not prefill:
                for _lbl_k, _df_k in [("파트타임", df_part), ("정규직", df_reg)]:
                    if _df_k.empty:
                        continue
                    for _, _er in _df_k.iterrows():
                        _enm = str(_er.get("이름", "")).strip()
                        _eact = str(_er.get("실근무자", "")).strip()
                        _est = str(_er.get("상태", "재직")).strip()
                        if final_emp_name in (_enm, _eact) and _est != "퇴사":
                            st.error(
                                f"이미 **[{_lbl_k}] {_enm}** 님이 재직 명부에 있습니다. 위 드롭다운에서 해당 직원을 선택해 발급해 주세요."
                            )
                            return

            payload = {
                "계약유형": c_type,
                "직원명": final_emp_name,
                "근로개시일": c_start_date.strftime("%Y-%m-%d"),
                "근로종료일": c_end_date.strftime("%Y-%m-%d") if c_end_date else "",
                "업무내용": c_job.strip(),
                "근무시작": format_hhmm4(c_w_start),
                "근무종료": format_hhmm4(c_w_end),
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
            new_cid = create_new_contract(st.secrets, payload, db_id=db_id)
            bump_db_cache_version(db_id)
            _clear_all_staff_caches()

            if c_auto_kakao and is_valid_staff_phone(c_emp_phone):
                k_ok, k_msg = enqueue_contract_request_notify(
                    db_id=db_id,
                    store_name=selected_store,
                    emp_name=final_emp_name,
                    to_phone=fmt_c_phone,
                    contract_id=new_cid,
                    pay_type=c_pay_type,
                    pay_amt=int(c_pay_amt),
                    start_date=c_start_date.strftime("%Y-%m-%d"),
                    app_cfg=app_cfg,
                )
                st.session_state["staff_saved_banner"] = (
                    f"💬 **{final_emp_name}** 님(`{fmt_c_phone}`)에게 전자 근로계약서 서명 링크를 발송 요청했습니다! ({k_msg})"
                    if k_ok
                    else f"⚠️ 계약서는 발급되었으나 발송 중 오류가 발생했습니다 ({k_msg}). 하단 목록에서 재발송해 주세요."
                )
            else:
                st.session_state["staff_saved_banner"] = f"✅ **{final_emp_name}** 님의 전자 근로계약서가 발급되었습니다."
            st.rerun()
    with b2:
        if st.button("닫기", width="stretch", key=f"cl_{k_sfx}"):
            st.rerun()


@st.dialog("근로계약서 카카오 알림톡 재발송")
def _open_contract_resend_dialog(contract_item: dict):
    cid_v = str(contract_item.get("계약ID", "")).strip()
    emp_v = str(contract_item.get("직원명", "")).strip()
    is_done_v = contract_item.get("상태") == "서명완료"
    def_ph = resolve_staff_phone(emp_v, str(contract_item.get("연락처", "")), staff_phone_map)
    mode_txt = "체결 완료된 근로계약서 확인 링크(사본)" if is_done_v else "전자 근로계약서 작성·서명 요청 링크"
    st.markdown(f"**{emp_v}** 님에게 **{mode_txt}**를 발송합니다.")
    in_ph = st.text_input("수신 휴대폰 번호", value=def_ph, placeholder="숫자만 입력 (예: 01012345678)", key=f"dlg_cres_ph_{cid_v}")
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
                        db_id=db_id, store_name=selected_store, emp_name=emp_v, to_phone=in_ph,
                        contract_id=cid_v, pay_type=pay_type_v, pay_amt=pay_amt_v, start_date=start_v,
                        signed_at=str(contract_item.get("서명일시", "")),
                        drive_link=str(contract_item.get("드라이브PDF링크", "")),
                        app_cfg=app_cfg,
                    )
                else:
                    ok, msg = enqueue_contract_request_notify(
                        db_id=db_id, store_name=selected_store, emp_name=emp_v, to_phone=in_ph,
                        contract_id=cid_v, pay_type=pay_type_v, pay_amt=pay_amt_v, start_date=start_v,
                        app_cfg=app_cfg,
                    )
                if ok:
                    st.session_state["staff_saved_banner"] = f"💬 [{emp_v}] 님에게 {mode_txt}를 발송 요청했습니다! ({msg})"
                    st.rerun()
                else:
                    st.error(f"발송 실패: {msg}")
    with d2:
        if st.button("닫기", width="stretch", key=f"dlg_cres_no_{cid_v}"):
            st.rerun()


# 한 번의 스크립트 실행에서 오직 하나의 @st.dialog만 열리도록 보장하는 플래그
_dialog_opened = False

# 직원 상세 팝업에서 '[💬 계약서 발급·발송]' 또는 '[💬 사본/서명링크 재발송]' 클릭 시 모달 전환 처리
_pending_con = st.session_state.pop("_pending_open_contract", None)
if isinstance(_pending_con, dict) and not _dialog_opened:
    _dialog_opened = True
    _open_issue_contract_dialog(
        preselected_kind=str(_pending_con.get("kind") or ""),
        preselected_row=_pending_con.get("row"),
    )

_pending_res_con = st.session_state.pop("_pending_resend_contract", None)
if isinstance(_pending_res_con, dict) and not _dialog_opened:
    _dialog_opened = True
    _open_contract_resend_dialog(_pending_res_con)


# ==============================================================================
# 법적 필수 항목(근로계약 미체결 · 보건증 미등록/만료임박) 대상자 집계
# ==============================================================================
health_alert_targets: list[dict] = []
missing_contract_targets: list[dict] = []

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
        real_worker_nm = act_nm or nm
        emp_ph = str(r.get("연락처", "")).strip()

        c_resolved = _resolve_emp_contract_info(nm, act_nm)
        if c_resolved["state"] == "miss":
            pay_sum = (
                f"월급 {clean_int(r.get('계약급여', 0)):,}원"
                if gubun_label == "정규직"
                else f"시급 {clean_int(r.get('시급', 0)):,}원"
            )
            missing_contract_targets.append({
                "gubun": gubun_label,
                "name": nm,
                "actual": act_nm if (act_nm and act_nm != nm) else "",
                "join_date": str(r.get("입사일자", "")).strip(),
                "pay_summary": pay_sum,
                "phone": emp_ph,
                "row_dict": r.to_dict(),
            })

        if not exp_str:
            health_alert_targets.append({
                "gubun": gubun_label,
                "name": real_worker_nm,
                "expiry": "",
                "days_left": None,
                "phone": emp_ph,
            })
            continue
        try:
            exp_dt = datetime.date.fromisoformat(exp_str[:10])
            d_left = (exp_dt - today_dt).days
            if d_left <= alert_threshold_days:
                health_alert_targets.append({
                    "gubun": gubun_label,
                    "name": real_worker_nm,
                    "expiry": exp_str[:10],
                    "days_left": d_left,
                    "phone": emp_ph,
                })
        except Exception:
            health_alert_targets.append({
                "gubun": gubun_label,
                "name": real_worker_nm,
                "expiry": exp_str,
                "days_left": None,
                "phone": emp_ph,
            })

if st.session_state.get("staff_saved_banner"):
    st.success(st.session_state.pop("staff_saved_banner"))


# ==============================================================================
# 상단 심플 컨트롤 바 (전 해상도 잘림 방지 · 모바일 2열 버튼 그리드 자동 압축)
# ==============================================================================
st.markdown(
    """
    <style>
    .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] {
        gap: 0.45rem !important;
        flex-wrap: wrap !important;
    }
    .st-key-staff_top_toolbar div[data-testid="stButtonGroup"] {
        width: 100% !important;
        display: flex !important;
        flex-wrap: nowrap !important;
        overflow: visible !important;
    }
    .st-key-staff_top_toolbar div[data-testid="stButtonGroup"] button {
        flex: 1 1 0 !important;
        min-width: 0 !important;
        padding-left: 0.45rem !important;
        padding-right: 0.45rem !important;
        justify-content: center !important;
        white-space: nowrap !important;
    }
    @media (min-width: 769px) {
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(1) {
            min-width: 210px !important;
        }
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
            min-width: 184px !important;
        }
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(n+3) {
            min-width: 124px !important;
        }
    }
    @media (max-width: 768px) {
        .st-key-page_top_hdr_staff div[data-testid="stHorizontalBlock"] {
            flex-wrap: nowrap !important;
            gap: 0.35rem !important;
        }
        .st-key-page_top_hdr_staff div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(1) {
            flex: 1 1 auto !important;
            min-width: 0 !important;
            width: auto !important;
        }
        .st-key-page_top_hdr_staff div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
            flex: 0 1 112px !important;
            min-width: 96px !important;
            width: auto !important;
        }
        .st-key-page_top_hdr_staff div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(3) {
            flex: 0 0 auto !important;
            min-width: 88px !important;
            width: auto !important;
        }
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] {
            flex-wrap: wrap !important;
            gap: 0.4rem !important;
        }
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(1),
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(2) {
            min-width: 100% !important;
            flex: 1 1 100% !important;
            width: 100% !important;
        }
        .st-key-staff_top_toolbar div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:nth-child(n+3) {
            min-width: calc(50% - 0.25rem) !important;
            flex: 1 1 calc(50% - 0.25rem) !important;
            width: calc(50% - 0.25rem) !important;
        }
        .sec-banner-sub {
            display: none !important;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.container(border=True, key="staff_top_toolbar"):
    has_mcon = bool(missing_contract_targets)
    has_hlth = bool(health_alert_targets)
    if has_mcon and has_hlth:
        tb_cols = st.columns([1.50, 1.22, 0.76, 0.84, 0.76, 0.78], vertical_alignment="center")
        tb1, tb2, tb3, tb4, tb_mcon, tb_hlth = tb_cols
    elif has_mcon:
        tb_cols = st.columns([1.65, 1.22, 0.84, 0.92, 0.84], vertical_alignment="center")
        tb1, tb2, tb3, tb4, tb_mcon = tb_cols
        tb_hlth = None
    elif has_hlth:
        tb_cols = st.columns([1.65, 1.22, 0.84, 0.92, 0.86], vertical_alignment="center")
        tb1, tb2, tb3, tb4, tb_hlth = tb_cols
        tb_mcon = None
    else:
        tb_cols = st.columns([1.85, 1.25, 0.90, 1.00], vertical_alignment="center")
        tb1, tb2, tb3, tb4 = tb_cols
        tb_mcon, tb_hlth = None, None

    with tb1:
        search_kw = st.text_input(
            "직원 검색",
            placeholder="🔍 이름 · 실근무자 · 연락처 · 계좌 · 메모 검색",
            label_visibility="collapsed",
            key=f"staff_search_kw_{selected_store}",
        ).strip()
    with tb2:
        status_filter = (
            st.segmented_control(
                "재직 상태 필터",
                options=["재직자", "퇴사자", "전체"],
                default="재직자",
                label_visibility="collapsed",
                width="stretch",
                key=f"staff_status_flt_{selected_store}",
            )
            or "재직자"
        )
    with tb3:
        if st.button("➕ 직원 등록", type="primary", width="stretch", key=f"btn_top_new_staff_{selected_store}") and not _dialog_opened:
            _dialog_opened = True
            _open_create_staff_dialog("파트타임")
    with tb4:
        if st.button("💬 계약서 발송", width="stretch", key=f"btn_top_new_con_{selected_store}") and not _dialog_opened:
            _dialog_opened = True
            _open_issue_contract_dialog()
    if tb_mcon is not None:
        with tb_mcon:
            if st.button(f"📝 미계약 ({len(missing_contract_targets)})", width="stretch", key=f"btn_mcon_clean_{selected_store}") and not _dialog_opened:
                _dialog_opened = True
                _open_uncontracted_staff_dialog(missing_contract_targets)
    if tb_hlth is not None:
        with tb_hlth:
            if st.button(f"🏥 보건증 ({len(health_alert_targets)})", width="stretch", key=f"btn_hlth_kakao_{selected_store}") and not _dialog_opened:
                _dialog_opened = True
                _open_health_notify_dialog(health_alert_targets)

# 명부 등록 전 '+ 직접 입력'으로 계약서 카톡만 먼저 발송한 예비 입사자가 있을 때만 1줄 대기 바 노출 (평소 0명일 때는 완전 숨김)
if unregistered_pending_contracts:
    with st.container(border=True):
        st.caption(f"⏳ **서명 대기 중인 신규 입사자 ({len(unregistered_pending_contracts)}명)** — 직원이 카톡 링크에서 서명을 완료하면 아래 명부에 자동 등록됩니다.")
        for _upc in unregistered_pending_contracts:
            _ucid = str(_upc.get("계약ID", "")).strip()
            _unm = str(_upc.get("직원명", "")).strip()
            _uph = resolve_staff_phone(_unm, str(_upc.get("연락처", "")), staff_phone_map)
            _uurl = build_contract_sign_url(_ucid, selected_store)
            uc1, uc2, uc3, uc4 = st.columns([2.2, 2.0, 0.95, 0.75], vertical_alignment="center")
            with uc1:
                st.markdown(
                    f"**{_unm}** · {_upc.get('임금구분')} {clean_int(_upc.get('금액', 0)):,}원 · 개시일 {_upc.get('근로개시일')}"
                    + (f" · 📞 `{_uph}`" if _uph else "")
                )
            with uc2:
                st.code(_uurl, language="text")
            with uc3:
                if st.button("💬 카톡 재발송", type="primary", width="stretch", key=f"upc_res_{selected_store}_{_ucid}") and not _dialog_opened:
                    _dialog_opened = True
                    _open_contract_resend_dialog(_upc)
            with uc4:
                if st.button("대기 취소", width="stretch", key=f"upc_del_{selected_store}_{_ucid}"):
                    if delete_contract_by_id(st.secrets, _ucid, db_id=db_id):
                        _clear_all_staff_caches()
                        st.toast(f"[{_unm}] 님의 서명대기 계약서를 취소했습니다.")
                        st.rerun()


def _filter_staff_df(df_in: pd.DataFrame) -> pd.DataFrame:
    if df_in.empty:
        return df_in.copy()
    out = df_in.copy()
    if status_filter == "재직자":
        out = out[out["상태"] != "퇴사"]
    elif status_filter == "퇴사자":
        out = out[out["상태"] == "퇴사"]
    if search_kw:
        kw_low = search_kw.lower()
        search_cols = [c for c in ["이름", "실근무자", "연락처", "계좌번호", "은행명", "메모", "이메일"] if c in out.columns]
        mask = pd.Series(False, index=out.index)
        for c in search_cols:
            mask = mask | out[c].astype(str).str.lower().str.contains(kw_low, na=False, regex=False)
        out = out[mask]
    return out.reset_index(drop=True)


def _serialize_roster_rows(df_view: pd.DataFrame, is_reg: bool) -> list[dict]:
    items = []
    for _, r in df_view.iterrows():
        nm = str(r.get("이름", "")).strip()
        act = str(r.get("실근무자", "")).strip()
        raw_hexp = str(r.get("보건증만료일", ""))
        con_info = _resolve_emp_contract_info(nm, act)
        hlth_info = _resolve_emp_health_info(nm, act, raw_hexp)
        rec = {
            "sheet_row": int(r["_sheet_row"]),
            "name": nm,
            "actual": act if (act and act != nm) else "",
            "status": str(r.get("상태", "재직")).strip(),
            "phone": str(r.get("연락처", "")).strip(),
            "bank": str(r.get("은행명", "")).strip(),
            "account": str(r.get("계좌번호", "")).strip(),
            "con_state": con_info["state"],
            "con_label": con_info["label"],
            "con_pdf": con_info["pdf_url"],
            "health_state": hlth_info["state"],
            "health_label": hlth_info["label"],
            "health_pdf": hlth_info["pdf_url"],
            "health_req_pending": hlth_info["req_pending"],
            "health_req_label": hlth_info["req_label"],
            "health_req_title": hlth_info["req_title"],
            "join_date": str(r.get("입사일자", "")).strip(),
            "retire_date": str(r.get("퇴사일자", "")).strip(),
            "memo": str(r.get("메모", "")).strip(),
        }
        if is_reg:
            cpay_val = clean_int(r.get("계약급여", 0))
            rec["cpay_fmt"] = f"{cpay_val:,}원"
            rec["cpay_short"] = (
                f"세전 {cpay_val // 10000:,}만"
                if (cpay_val >= 10000 and cpay_val % 10000 == 0)
                else (f"세전 {cpay_val:,}원" if cpay_val > 0 else "")
            )
            rec["tax_fmt"] = f"-{clean_int(r.get('제세금', 0)):,}원"
            rec["net_fmt"] = f"{clean_int(r.get('계산급여', 0)):,}원"
        else:
            rec["wage_fmt"] = f"{clean_int(r.get('시급', 0)):,}원"
        items.append(rec)
    return items


def _handle_roster_table_click(default_kind: str, df_src: pd.DataFrame, clicked_payload) -> None:
    global _dialog_opened
    if _dialog_opened or not isinstance(clicked_payload, dict) or not clicked_payload.get("sheet_row"):
        return
    target_sr = int(clicked_payload["sheet_row"])
    matched = df_src[df_src["_sheet_row"] == target_sr]
    if matched.empty:
        return
    row_dict = matched.iloc[0].to_dict()
    act_type = str(clicked_payload.get("action") or "manage").strip()
    sub_k = f"_staff_dlg_submode_{selected_store}_{default_kind}_{target_sr}"

    if act_type == "issue_contract":
        _dialog_opened = True
        _open_issue_contract_dialog(preselected_kind=default_kind, preselected_row=row_dict)
        return

    if act_type == "resend_contract":
        c_info = _resolve_emp_contract_info(
            str(row_dict.get("이름", "")).strip(),
            str(row_dict.get("실근무자", "")).strip(),
        )
        if c_info["latest_wait_con"] is not None:
            _dialog_opened = True
            _open_contract_resend_dialog(c_info["latest_wait_con"])
            return

    if act_type == "open_docs":
        _dialog_opened = True
        st.session_state[sub_k] = "docs"
        _open_manage_staff_dialog(default_kind, row_dict)
        return

    _dialog_opened = True
    st.session_state.pop(sub_k, None)
    _open_manage_staff_dialog(default_kind, row_dict)


# ==============================================================================
# 1. 파트타임 직원 명부 (1클릭 배지 액션 · 행 선택 → 통합 관리 팝업)
# ==============================================================================
df_part_view = _filter_staff_df(df_part)
active_part_total = int((df_part["상태"] != "퇴사").sum()) if not df_part.empty else 0

render_section_banner(
    "1. 파트타임 직원 명부",
    badge=f"재직 {active_part_total}명 · 표시 {len(df_part_view)}명",
    subtitle="미계약 · 보건증 배지 클릭 시 바로 발송·등록 · [PDF ↗]/[원본 ↗] 클릭 시 새 창 열람 · 줄 클릭 시 상세 관리",
    accent="blue",
)

if df_part_view.empty:
    st.info("조건에 해당하는 파트타임 직원이 없습니다.")
else:
    part_res = mount_staff_roster_table(
        kind="파트타임",
        rows=_serialize_roster_rows(df_part_view, is_reg=False),
        is_reg=False,
        show_retire=(status_filter != "재직자"),
        key=f"roster_part_{selected_store}",
    )
    _handle_roster_table_click("파트타임", df_part, getattr(part_res, "clicked", None))


# ==============================================================================
# 2. 정규직 직원 명부 (1클릭 배지 액션 · 행 선택 → 통합 관리 팝업)
# ==============================================================================
df_reg_view = _filter_staff_df(df_reg)
active_reg_total = int((df_reg["상태"] != "퇴사").sum()) if not df_reg.empty else 0

render_section_banner(
    "2. 정규직 직원 명부",
    badge=f"재직 {active_reg_total}명 · 표시 {len(df_reg_view)}명",
    subtitle="미계약 · 보건증 배지 클릭 시 바로 발송·등록 · [PDF ↗]/[원본 ↗] 클릭 시 새 창 열람 · 줄 클릭 시 상세 관리",
    accent="indigo",
)

if df_reg_view.empty:
    st.info("조건에 해당하는 정규직 직원이 없습니다.")
else:
    reg_res = mount_staff_roster_table(
        kind="정규직",
        rows=_serialize_roster_rows(df_reg_view, is_reg=True),
        is_reg=True,
        show_retire=(status_filter != "재직자"),
        key=f"roster_reg_{selected_store}",
    )
    _handle_roster_table_click("정규직", df_reg, getattr(reg_res, "clicked", None))
