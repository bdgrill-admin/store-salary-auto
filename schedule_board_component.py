"""
================================================================================
[파일명] schedule_board_component.py
[역할] 키보드 타이핑 ZERO '시간 도장(스탬프) 터치 · 모바일 요일 탭 · T/O 부족 신호등 ·
       정규직 휴무 연동 · 관리자 전용 인건비/15h 가드레일 · 2터치 대타 교체' CCv2 컴포넌트
================================================================================
"""

from __future__ import annotations

import streamlit as st

_BOARD_HTML = r"""
<div id="sb-root" class="sb-shell"></div>
"""

_BOARD_CSS = r"""
:host {
  display: block;
  width: 100%;
  font-family: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
  color: #0F172A;
}
:host, * {
  box-sizing: border-box;
  -webkit-tap-highlight-color: transparent;
}
.sb-shell {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

/* ---- 1) 관리자 전용 실시간 인건비 · 주 15시간 가드레일 바 ---- */
.sb-cost-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 14px;
  background: linear-gradient(90deg, #0F172A 0%, #1E293B 100%);
  color: #F8FAFC;
  border-radius: 10px;
  padding: 9px 14px;
  font-size: 0.82rem;
}
.sb-cost-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
}
.sb-cost-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-variant-numeric: tabular-nums;
}
.sb-cost-lbl {
  color: #94A3B8;
  font-weight: 600;
  font-size: 0.77rem;
}
.sb-cost-val {
  color: #FFFFFF;
  font-weight: 800;
  font-size: 0.94rem;
}
.sb-cost-diff-up {
  color: #FCD34D;
  font-weight: 700;
  font-size: 0.76rem;
}
.sb-cost-diff-dn {
  color: #6EE7B7;
  font-weight: 700;
  font-size: 0.76rem;
}
.sb-15h-ok {
  background: rgba(16, 185, 129, 0.18);
  border: 1px solid rgba(110, 231, 183, 0.4);
  color: #A7F3D0;
  font-size: 0.76rem;
  font-weight: 700;
  padding: 2px 9px;
  border-radius: 999px;
}
.sb-15h-warn {
  background: rgba(245, 158, 11, 0.22);
  border: 1px solid rgba(252, 211, 77, 0.55);
  color: #FDE68A;
  font-size: 0.76rem;
  font-weight: 800;
  padding: 2px 9px;
  border-radius: 999px;
}

/* ---- 2) 시간 도장(스탬프) 팔레트 + 모바일/7일 뷰 전환 바 ---- */
.sb-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 7px;
  background: #FFFFFF;
  border: 1px solid #CBD5E1;
  border-radius: 10px;
  padding: 8px 10px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.03);
}
.sb-stamps {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}
.sb-stamp-title {
  font-size: 0.76rem;
  font-weight: 800;
  color: #475569;
  margin-right: 2px;
  white-space: nowrap;
}
.sb-stamp-btn {
  border: 1px solid #CBD5E1;
  background: #F8FAFC;
  color: #1E293B;
  border-radius: 7px;
  padding: 5px 10px;
  font-size: 0.8rem;
  font-weight: 700;
  font-family: inherit;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  white-space: nowrap;
  transition: all 0.1s ease;
}
.sb-stamp-btn:hover {
  background: #EFF6FF;
  border-color: #93C5FD;
}
.sb-stamp-btn.on {
  background: #0F172A;
  border-color: #0F172A;
  color: #FFFFFF;
  box-shadow: 0 2px 5px rgba(15, 23, 42, 0.18);
}
.sb-stamp-btn.lunch.on {
  background: #B45309;
  border-color: #B45309;
  color: #FFFFFF;
}
.sb-stamp-btn.erase.on {
  background: #BE123C;
  border-color: #BE123C;
  color: #FFFFFF;
}
.sb-stamp-btn.swap.on {
  background: #4338CA;
  border-color: #4338CA;
  color: #FFFFFF;
}
.sb-view-toggle {
  display: inline-flex;
  border: 1px solid #CBD5E1;
  border-radius: 7px;
  overflow: hidden;
  background: #F8FAFC;
  flex-shrink: 0;
}
.sb-v-btn {
  border: none;
  background: transparent;
  color: #475569;
  padding: 5px 10px;
  font-size: 0.77rem;
  font-weight: 800;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
}
.sb-v-btn.on {
  background: #1E293B;
  color: #FFFFFF;
}

/* ---- 3) 요일별 목표 T/O 구멍 신호등 + 정규직 휴무일 카드 바 ---- */
.sb-days-strip {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 6px;
}
.sb-day-card {
  border-radius: 9px;
  padding: 7px 6px;
  text-align: center;
  border: 1.5px solid #CBD5E1;
  background: #FFFFFF;
  cursor: pointer;
  transition: transform 0.08s ease, box-shadow 0.1s ease;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: space-between;
  gap: 3px;
}
.sb-day-card:hover {
  transform: translateY(-1px);
}
.sb-day-card.sel {
  outline: 2.5px solid #0F172A;
  outline-offset: 1px;
}
.sb-day-card.short {
  background: #FFF1F2;
  border-color: #FDA4AF;
}
.sb-day-card.ok {
  background: #F0FDF4;
  border-color: #86EFAC;
}
.sb-day-card.over {
  background: #FFFBEB;
  border-color: #FCD34D;
}
.sb-d-top {
  font-size: 0.8rem;
  font-weight: 800;
  color: #1E293B;
  white-space: nowrap;
}
.sb-d-top .dt {
  font-size: 0.72rem;
  font-weight: 600;
  color: #64748B;
}
.sb-d-top.sat { color: #1D4ED8; }
.sb-d-top.sun { color: #DC2626; }
.sb-d-cnt {
  font-size: 0.92rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  line-height: 1.15;
}
.sb-day-card.short .sb-d-cnt { color: #BE123C; }
.sb-day-card.ok .sb-d-cnt { color: #15803D; }
.sb-day-card.over .sb-d-cnt { color: #B45309; }
.sb-d-st {
  font-size: 0.69rem;
  font-weight: 800;
  white-space: nowrap;
}
.sb-day-card.short .sb-d-st { color: #BE123C; }
.sb-day-card.ok .sb-d-st { color: #166534; }
.sb-day-card.over .sb-d-st { color: #92400E; }
.sb-reg-off {
  font-size: 0.67rem;
  font-weight: 800;
  color: #4338CA;
  background: #EEF2FF;
  border: 1px solid #C7D2FE;
  border-radius: 4px;
  padding: 1px 5px;
  max-width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* ---- 4) 7일 전체 터치 격자 뷰 (PC 기본 · 좌측 이름 Sticky 고정) ---- */
.sb-grid-wrap {
  width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  background: #FFFFFF;
  border: 1px solid #CBD5E1;
  border-radius: 10px;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
}
table.sb-tbl {
  width: 100%;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.82rem;
}
table.sb-tbl thead th {
  background: #F8FAFC;
  color: #475569;
  font-size: 0.76rem;
  font-weight: 800;
  padding: 8px 6px;
  border-bottom: 1.5px solid #E2E8F0;
  text-align: center;
  white-space: nowrap;
}
table.sb-tbl thead th.sticky-nm {
  position: sticky;
  left: 0;
  z-index: 4;
  text-align: left;
  padding-left: 11px;
  background: #F8FAFC;
  border-right: 1.5px solid #E2E8F0;
  min-width: 126px;
}
table.sb-tbl thead th.sat { color: #1D4ED8; background: #F0F7FF; }
table.sb-tbl thead th.sun { color: #DC2626; background: #FEF2F2; }

table.sb-tbl tbody td {
  border-bottom: 1px solid #EEF2F6;
  border-right: 1px solid #F1F5F9;
  padding: 5px 5px;
  vertical-align: middle;
  background: #FFFFFF;
}
table.sb-tbl tbody tr:last-child td {
  border-bottom: none;
}
table.sb-tbl tbody td.sticky-nm {
  position: sticky;
  left: 0;
  z-index: 3;
  background: #FFFFFF;
  border-right: 1.5px solid #E2E8F0;
  padding: 6px 10px;
}
table.sb-tbl tbody tr:hover td {
  background: #FAFBFD;
}
table.sb-tbl tbody tr:hover td.sticky-nm {
  background: #F8FAFC;
}

.sb-emp-top {
  display: flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}
.sb-emp-nm {
  font-weight: 800;
  font-size: 0.88rem;
  color: #0F172A;
}
.sb-gubun-tag {
  font-size: 0.68rem;
  font-weight: 800;
  padding: 1px 6px;
  border-radius: 999px;
  border: 1px solid #CBD5E1;
  background: #F1F5F9;
  color: #475569;
}
.sb-gubun-tag.fix {
  background: #EFF6FF;
  border-color: #BFDBFE;
  color: #1D4ED8;
}
.sb-gubun-tag.clickable {
  cursor: pointer;
}
.sb-emp-cost {
  margin-top: 2px;
  font-size: 0.7rem;
  font-weight: 700;
  color: #64748B;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sb-emp-cost.warn {
  color: #BE123C;
  font-weight: 800;
}
.sb-emp-req-note {
  margin-top: 2px;
  font-size: 0.69rem;
  color: #0369A1;
  max-width: 150px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 스케줄 터치 셀 */
.sb-cell {
  min-width: 86px;
  min-height: 44px;
  border-radius: 7px;
  border: 1px dashed #E2E8F0;
  background: #FCFDFE;
  padding: 4px 6px;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  position: relative;
  user-select: none;
  -webkit-user-select: none;
  transition: all 0.08s ease;
}
.sb-cell:hover {
  border-color: #94A3B8;
  background: #F1F5F9;
}
.sb-cell.on-dinner {
  border: 1.5px solid #60A5FA;
  background: #EFF6FF;
}
.sb-cell.on-lunch {
  border: 1.5px solid #F59E0B;
  background: #FEF3C7;
}
.sb-cell.on-double {
  border: 1.5px solid #818CF8;
  background: #EEF2FF;
}
.sb-cell.req-conflict {
  border: 1.5px solid #F43F5E;
  background: #FFF1F2;
}
.sb-c-time {
  font-size: 0.83rem;
  font-weight: 800;
  color: #1E3A8A;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sb-cell.on-lunch .sb-c-time { color: #92400E; }
.sb-cell.on-double .sb-c-time { color: #3730A3; font-size: 0.76rem; }
.sb-c-empty {
  font-size: 0.76rem;
  color: #CBD5E1;
  font-weight: 600;
}
.sb-req-chip {
  font-size: 0.67rem;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 4px;
  white-space: nowrap;
  line-height: 1.25;
}
.sb-req-hope {
  background: #E0F2FE;
  color: #0369A1;
  border: 1px solid #7DD3FC;
}
.sb-req-off {
  background: #FFE4E6;
  color: #BE123C;
  border: 1px solid #FDA4AF;
}
.sb-req-off-ok {
  background: #F1F5F9;
  color: #64748B;
}
.sb-swap-mini {
  position: absolute;
  top: 2px;
  right: 2px;
  border: none;
  background: rgba(255, 255, 255, 0.88);
  color: #4338CA;
  border-radius: 4px;
  font-size: 0.67rem;
  font-weight: 800;
  padding: 1px 4px;
  cursor: pointer;
  opacity: 0.75;
}
.sb-swap-mini:hover {
  opacity: 1;
  background: #EEF2FF;
}
.sb-memo-in {
  width: 100%;
  min-width: 105px;
  border: 1px solid #E2E8F0;
  border-radius: 6px;
  padding: 5px 7px;
  font-size: 0.77rem;
  font-family: inherit;
  color: #334155;
  background: #F8FAFC;
}
.sb-memo-in:focus {
  outline: none;
  border-color: #3B82F6;
  background: #FFFFFF;
}

/* ---- 5) 모바일 요일 집중 뷰 (가로 스크롤 0% · 엄지 원터치) ---- */
.sb-day-focus {
  background: #FFFFFF;
  border: 1px solid #CBD5E1;
  border-radius: 10px;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
}
.sb-df-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 10px 12px;
  background: #F8FAFC;
  border-bottom: 1.5px solid #E2E8F0;
}
.sb-df-title {
  font-size: 0.95rem;
  font-weight: 800;
  color: #0F172A;
}
.sb-df-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
}
.sb-df-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 12px;
  border-bottom: 1px solid #EEF2F6;
}
.sb-df-row:last-child {
  border-bottom: none;
}
.sb-df-row.working {
  background: #F8FAFF;
}
.sb-df-left {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.sb-df-right {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.sb-df-assign-btn {
  min-width: 102px;
  height: 40px;
  border-radius: 8px;
  font-family: inherit;
  font-size: 0.88rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  padding: 0 12px;
  border: 1.5px dashed #CBD5E1;
  background: #FFFFFF;
  color: #94A3B8;
}
.sb-df-assign-btn.on-dinner {
  border-style: solid;
  border-color: #3B82F6;
  background: #EFF6FF;
  color: #1E3A8A;
}
.sb-df-assign-btn.on-lunch {
  border-style: solid;
  border-color: #F59E0B;
  background: #FEF3C7;
  color: #92400E;
}
.sb-df-assign-btn.on-double {
  border-style: solid;
  border-color: #6366F1;
  background: #EEF2FF;
  color: #3730A3;
  font-size: 0.8rem;
}
.sb-df-swap-btn {
  height: 40px;
  border-radius: 8px;
  border: 1px solid #C7D2FE;
  background: #EEF2FF;
  color: #4338CA;
  font-family: inherit;
  font-size: 0.77rem;
  font-weight: 800;
  padding: 0 9px;
  cursor: pointer;
  white-space: nowrap;
}

/* ---- 6) 하단 확정 저장 · 카톡 공유 바 ---- */
.sb-bottom-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  background: #FFFFFF;
  border: 1px solid #CBD5E1;
  border-radius: 10px;
  padding: 9px 12px;
}
.sb-dirty-wrap {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.sb-st-badge {
  font-size: 0.78rem;
  font-weight: 800;
  padding: 3px 10px;
  border-radius: 999px;
}
.sb-st-dirty {
  background: #FFFBEB;
  border: 1px solid #F59E0B;
  color: #B45309;
}
.sb-st-conf {
  background: #ECFDF5;
  border: 1px solid #6EE7B7;
  color: #047857;
}
.sb-st-draft {
  background: #EFF6FF;
  border: 1px solid #BFDBFE;
  color: #1D4ED8;
}
.sb-mini-btn {
  border: 1px solid #CBD5E1;
  background: #F8FAFC;
  color: #334155;
  border-radius: 6px;
  padding: 4px 9px;
  font-size: 0.76rem;
  font-weight: 700;
  font-family: inherit;
  cursor: pointer;
}
.sb-save-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  margin-left: auto;
}
.sb-btn-primary {
  border: none;
  background: #A32920;
  color: #FFFFFF;
  border-radius: 8px;
  padding: 10px 16px;
  font-size: 0.88rem;
  font-weight: 800;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
}
.sb-btn-primary:hover {
  background: #882018;
}
.sb-btn-kakao {
  border: 1.5px solid #0F172A;
  background: #0F172A;
  color: #FFFFFF;
  border-radius: 8px;
  padding: 9px 14px;
  font-size: 0.85rem;
  font-weight: 800;
  font-family: inherit;
  cursor: pointer;
  white-space: nowrap;
}
.sb-btn-kakao:hover {
  background: #1E293B;
}

/* ---- 직접 시간 입력 미니 모달 ---- */
.sb-modal-bg {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  z-index: 90;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}
.sb-modal-card {
  width: 100%;
  max-width: 340px;
  background: #FFFFFF;
  border-radius: 12px;
  border: 1px solid #CBD5E1;
  padding: 16px;
  box-shadow: 0 14px 32px rgba(15, 23, 42, 0.22);
}
.sb-modal-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin: 10px 0;
}
.sb-modal-in {
  width: 100%;
  border: 1.5px solid #CBD5E1;
  border-radius: 7px;
  padding: 8px 10px;
  font-size: 0.92rem;
  font-weight: 700;
  font-family: inherit;
}

@media (max-width: 768px) {
  .sb-days-strip {
    grid-template-columns: repeat(7, minmax(64px, 1fr));
    overflow-x: auto;
    padding-bottom: 2px;
  }
  .sb-day-card {
    padding: 6px 4px;
  }
  .sb-d-cnt {
    font-size: 0.82rem;
  }
  .sb-save-actions {
    width: 100%;
  }
  .sb-btn-primary, .sb-btn-kakao {
    flex: 1 1 calc(50% - 4px);
    text-align: center;
    padding: 10px 8px;
    font-size: 0.82rem;
  }
}
"""

_BOARD_JS = r"""
const INSTANCES = new WeakMap();
const DAYS = ["월", "화", "수", "목", "금", "토", "일"];
const OFF_REQ = "❌휴무요청";

function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function cloneRows(rows) {
  return (Array.isArray(rows) ? rows : []).map((r) => ({
    name: String(r.name || "").trim(),
    gubun: r.gubun === "고정" ? "고정" : "유동",
    days: Object.assign({ 월: "", 화: "", 수: "", 목: "", 금: "", 토: "", 일: "" }, r.days || {}),
    memo: String(r.memo || ""),
    has_req: Boolean(r.has_req),
    req_days: Object.assign({}, r.req_days || {}),
    req_memo: String(r.req_memo || ""),
    wage: Number(r.wage || 0),
  }));
}

function hhmmToHours(s, fallback) {
  const m = String(s || "").trim().match(/^([0-9]{1,2})\s*:\s*([0-9]{2})/);
  if (!m) return fallback;
  return parseInt(m[1], 10) + parseInt(m[2], 10) / 60;
}

function formatCustomTime(raw) {
  const t = String(raw || "").trim();
  if (!t || t === "-" || t === "휴무") return "";
  if (/^[0-9]{4}$/.test(t)) {
    return t.slice(0, 2) + ":" + t.slice(2, 4);
  }
  return t;
}

function isLunchToken(tok) {
  const m = String(tok || "").match(/([0-9]{1,2})\s*:/);
  return m ? parseInt(m[1], 10) < 15 : false;
}

function classifyCell(val) {
  const s = String(val || "").trim();
  if (!s) return "";
  const toks = s.split(/[\/,]+/).map((x) => x.trim()).filter(Boolean);
  if (toks.length >= 2) return "on-double";
  return isLunchToken(toks[0]) ? "on-lunch" : "on-dinner";
}

function estimateShiftHours(val, closeHhmm, lunchEndHhmm) {
  const s = String(val || "").trim();
  if (!s || s === "휴무" || s === OFF_REQ) return 0;
  let closeH = hhmmToHours(closeHhmm, 22.0);
  if (closeH <= 6) closeH += 24;
  const lunchEndH = hhmmToHours(lunchEndHhmm, 15.0);

  let total = 0;
  const toks = s.split(/[\/,]+/).map((x) => x.trim()).filter(Boolean);
  toks.forEach((tok) => {
    const mr = tok.match(/^([0-9]{1,2}):([0-9]{2})\s*[~-]\s*([0-9]{1,2}):([0-9]{2})$/);
    if (mr) {
      const sh = parseInt(mr[1], 10) + parseInt(mr[2], 10) / 60;
      let eh = parseInt(mr[3], 10) + parseInt(mr[4], 10) / 60;
      if (eh <= sh) eh += 24;
      total += Math.min(14, Math.max(0.5, eh - sh));
      return;
    }
    const ms = tok.match(/^([0-9]{1,2}):([0-9]{2})/);
    if (ms) {
      const sh = parseInt(ms[1], 10) + parseInt(ms[2], 10) / 60;
      if (sh < 15) {
        const dur = lunchEndH > sh ? lunchEndH - sh : 3.0;
        total += Math.min(10, Math.max(2.0, dur));
      } else {
        const dur = closeH > sh ? closeH - sh : 4.5;
        total += Math.min(12, Math.max(2.0, dur));
      }
    }
  });
  return Math.round(total * 100) / 100;
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector("#sb-root");
  if (!root) return;

  const d = data || {};
  const boardMode = String(d.board_mode || "weekly");
  const isWeekly = boardMode === "weekly";
  const seedNonce = String(d.seed_nonce || "init");

  let st = INSTANCES.get(parentElement);
  if (!st) {
    const narrowNow = typeof window !== "undefined" && window.innerWidth <= 768;
    st = {
      seedNonce: "",
      origRows: [],
      rows: [],
      dirty: false,
      activeStamp: "17:00",
      viewMode: narrowNow ? "day" : "grid",
      activeDayIdx: 4, // 기본 금요일(피크타임) 또는 첫 부족 요일
      customModal: null, // { empIdx, day }
      addEmpModal: false,
      data: d,
    };
    INSTANCES.set(parentElement, st);
  }
  st.data = d;

  if (st.seedNonce !== seedNonce) {
    st.seedNonce = seedNonce;
    st.origRows = cloneRows(d.rows);
    st.rows = cloneRows(d.rows);
    st.dirty = false;
    st.customModal = null;
    st.addEmpModal = false;
  } else {
    // show_cost_guardrail 토글 변경 시 wage 값만 안전 동기화
    const incoming = Array.isArray(d.rows) ? d.rows : [];
    const wageLookup = {};
    incoming.forEach((ir) => {
      wageLookup[String(ir.name || "").trim()] = Number(ir.wage || 0);
    });
    st.rows.forEach((r) => {
      r.wage = wageLookup[r.name] || 0;
    });
  }

  function exportRows() {
    return st.rows.map((r) => ({
      이름: r.name,
      구분: r.gubun,
      월: r.days["월"] || "",
      화: r.days["화"] || "",
      수: r.days["수"] || "",
      목: r.days["목"] || "",
      금: r.days["금"] || "",
      토: r.days["토"] || "",
      일: r.days["일"] || "",
      메모: r.memo || "",
    }));
  }

  function computeDayStats() {
    const hdrs = Array.isArray(st.data.day_headers) ? st.data.day_headers : [];
    return DAYS.map((dayKey, idx) => {
      const h = hdrs[idx] || { day: dayKey, date: "", is_weekend: idx >= 5, target_lunch: 0, target_dinner: 3, reg_offs: [] };
      let total = 0;
      let lunch = 0;
      let dinner = 0;
      st.rows.forEach((r) => {
        const v = String(r.days[dayKey] || "").trim();
        if (!v) return;
        total += 1;
        const toks = v.split(/[\/,]+/).map((x) => x.trim()).filter(Boolean);
        if (toks.length >= 2) {
          lunch += 1;
          dinner += 1;
        } else if (isLunchToken(toks[0])) {
          lunch += 1;
        } else {
          dinner += 1;
        }
      });
      const tL = Number(h.target_lunch || 0);
      const tD = Number(h.target_dinner || 0);
      let status = "ok";
      let cntTxt = "";
      let stTxt = "✅ 적정";

      if (h.is_weekend && tL > 0) {
        cntTxt = `점심${lunch}/${tL} · 저녁${dinner}/${tD}`;
        const shortL = Math.max(0, tL - lunch);
        const shortD = Math.max(0, tD - dinner);
        if (shortL > 0 || shortD > 0) {
          status = "short";
          stTxt = `🚨 ${shortL + shortD}명 부족`;
        } else if (lunch > tL || dinner > tD) {
          status = "over";
          stTxt = `⚠️ ${Math.max(0, lunch - tL) + Math.max(0, dinner - tD)}명 초과`;
        }
      } else {
        cntTxt = `${total}/${tD}명`;
        if (total < tD) {
          status = "short";
          stTxt = `🚨 ${tD - total}명 부족`;
        } else if (total > tD) {
          status = "over";
          stTxt = `⚠️ ${total - tD}명 초과`;
        }
      }
      return {
        day: dayKey,
        date: h.date || "",
        is_weekend: Boolean(h.is_weekend),
        reg_offs: Array.isArray(h.reg_offs) ? h.reg_offs : [],
        total,
        lunch,
        dinner,
        tL,
        tD,
        status,
        cntTxt,
        stTxt,
      };
    });
  }

  function computeCostStats() {
    const closeHhmm = st.data.close_hhmm || "22:00";
    const lunchEnd = st.data.lunch_end_hhmm || "15:00";
    let totalHours = 0;
    let totalPay = 0;
    let totalShifts = 0;
    const overList = [];
    const perEmp = {};

    st.rows.forEach((r) => {
      let eh = 0;
      let sc = 0;
      DAYS.forEach((dk) => {
        const v = String(r.days[dk] || "").trim();
        if (!v) return;
        const h = estimateShiftHours(v, closeHhmm, lunchEnd);
        if (h > 0) {
          sc += 1;
          eh += h;
        }
      });
      eh = Math.round(eh * 10) / 10;
      const pay = Math.round(eh * (r.wage || 0));
      const over15 = eh >= 15.0;
      if (over15) overList.push(`${r.name}(${eh}h)`);
      perEmp[r.name] = { shifts: sc, hours: eh, pay, over15 };
      totalShifts += sc;
      totalHours += eh;
      totalPay += pay;
    });

    return {
      perEmp,
      totalShifts,
      totalHours: Math.round(totalHours * 10) / 10,
      totalPay,
      overList,
    };
  }

  function render() {
    const showCost = Boolean(st.data.show_cost_guardrail) && isWeekly;
    const costStats = showCost ? computeCostStats() : null;
    const dayStats = isWeekly ? computeDayStats() : [];

    /* 1) 관리자 전용 인건비 가드레일 바 */
    let costBarHtml = "";
    if (showCost && costStats) {
      const prevPay = Number(st.data.prev_week_pay || 0);
      let diffHtml = "";
      if (prevPay > 0) {
        const diff = costStats.totalPay - prevPay;
        if (diff > 0) {
          diffHtml = `<span class="sb-cost-diff-up">(지난주 대비 +${diff.toLocaleString()}원)</span>`;
        } else if (diff < 0) {
          diffHtml = `<span class="sb-cost-diff-dn">(지난주 대비 ${diff.toLocaleString()}원)</span>`;
        } else {
          diffHtml = `<span class="sb-cost-diff-dn">(지난주와 동일)</span>`;
        }
      }
      const overHtml = costStats.overList.length > 0
        ? `<span class="sb-15h-warn">⚠️ 주 15h 이상(주휴 기준) ${costStats.overList.length}명: ${esc(costStats.overList.join(", "))}</span>`
        : `<span class="sb-15h-ok">✓ 전원 주 15시간 미만</span>`;

      costBarHtml = `
        <div class="sb-cost-bar">
          <div class="sb-cost-group">
            <span class="sb-cost-pill">
              <span class="sb-cost-lbl">🔒 예상 주간 파트 인건비</span>
              <span class="sb-cost-val">약 ${costStats.totalPay.toLocaleString()}원</span>
              ${diffHtml}
            </span>
            <span class="sb-cost-pill">
              <span class="sb-cost-lbl">총 예상시간</span>
              <span class="sb-cost-val">${costStats.totalHours}h (${costStats.totalShifts}타임)</span>
            </span>
          </div>
          ${overHtml}
        </div>
      `;
    }

    /* 2) 도장 팔레트 바 */
    const stamps = [
      { key: "17:00", lbl: "17:00", cls: "" },
      { key: "17:30", lbl: "17:30", cls: "" },
      { key: "18:00", lbl: "18:00", cls: "" },
      { key: "16:00", lbl: "16:00", cls: "" },
      { key: "12:00", lbl: "점심 12:00", cls: "lunch" },
      { key: "11:30", lbl: "점심 11:30", cls: "lunch" },
      { key: "12:00/17:00", lbl: "풀 12/17", cls: "lunch" },
      { key: "__ERASE__", lbl: "🧹 휴무", cls: "erase" },
      { key: "__CUSTOM__", lbl: "⌨️ 직접입력", cls: "" },
    ];
    if (isWeekly) {
      stamps.push({ key: "__SWAP__", lbl: "🔄 대타교체", cls: "swap" });
    }
    const stampsHtml = stamps
      .map((s) => {
        const onCls = st.activeStamp === s.key ? "on" : "";
        return `<button type="button" class="sb-stamp-btn ${s.cls} ${onCls}" data-stamp="${esc(s.key)}">${esc(s.lbl)}</button>`;
      })
      .join("");

    const toolbarHtml = `
      <div class="sb-toolbar">
        <div class="sb-stamps">
          <span class="sb-stamp-title">시간 도장:</span>
          ${stampsHtml}
        </div>
        <div class="sb-view-toggle">
          <button type="button" class="sb-v-btn ${st.viewMode === "day" ? "on" : ""}" data-view="day">📱 요일별</button>
          <button type="button" class="sb-v-btn ${st.viewMode === "grid" ? "on" : ""}" data-view="grid">🗓️ 7일표</button>
        </div>
      </div>
    `;

    /* 3) 7일 T/O 신호등 + 정규직 휴무일 카드 */
    let daysStripHtml = "";
    if (isWeekly) {
      const dCards = dayStats
        .map((ds, idx) => {
          const dayColorCls = idx === 5 ? "sat" : idx === 6 ? "sun" : "";
          const selCls = st.viewMode === "day" && st.activeDayIdx === idx ? "sel" : "";
          const regHtml = ds.reg_offs.length > 0
            ? `<div class="sb-reg-off" title="정규직 휴무: ${esc(ds.reg_offs.join(", "))}">정규휴무: ${esc(ds.reg_offs.join("·"))}</div>`
            : "";
          return `
            <div class="sb-day-card ${ds.status} ${selCls}" data-day-tab="${idx}">
              <div class="sb-d-top ${dayColorCls}">${ds.day} <span class="dt">${esc(ds.date)}</span></div>
              <div class="sb-d-cnt">${esc(ds.cntTxt)}</div>
              <div class="sb-d-st">${esc(ds.stTxt)}</div>
              ${regHtml}
            </div>
          `;
        })
        .join("");
      daysStripHtml = `<div class="sb-days-strip">${dCards}</div>`;
    } else {
      const tplTabs = DAYS.map((dk, idx) => {
        const selCls = st.viewMode === "day" && st.activeDayIdx === idx ? "sel" : "";
        const cnt = st.rows.filter((r) => String(r.days[dk] || "").trim() !== "").length;
        return `
          <div class="sb-day-card ok ${selCls}" data-day-tab="${idx}">
            <div class="sb-d-top">${dk}요일</div>
            <div class="sb-d-cnt">${cnt}명</div>
          </div>
        `;
      }).join("");
      daysStripHtml = `<div class="sb-days-strip">${tplTabs}</div>`;
    }

    /* 요청 배지 헬퍼 */
    function buildReqBadge(r, dayKey, curVal) {
      if (!isWeekly || !r.has_req) return { badge: "", conflict: false };
      const rq = String(r.req_days[dayKey] || "").trim();
      if (rq === OFF_REQ || (r.gubun === "고정" && rq === "")) {
        if (curVal) {
          return {
            badge: `<span class="sb-req-chip sb-req-off" data-apply-req="" title="터치하면 휴무요청을 승인(비움)합니다">🏖️휴무요청</span>`,
            conflict: true,
          };
        }
        return { badge: `<span class="sb-req-chip sb-req-off-ok">🏖️휴무반영</span>`, conflict: false };
      }
      if (rq && rq !== curVal) {
        return {
          badge: `<span class="sb-req-chip sb-req-hope" data-apply-req="${esc(rq)}" title="터치하면 희망시간(${esc(rq)})으로 바로 채웁니다">🙋${esc(rq)} 희망</span>`,
          conflict: false,
        };
      }
      if (rq && rq === curVal) {
        return { badge: `<span class="sb-req-chip sb-req-off-ok">✓희망일치</span>`, conflict: false };
      }
      return { badge: "", conflict: false };
    }

    /* 4) 본문 (요일 집중 뷰 vs 7일 격자 뷰) */
    let mainViewHtml = "";
    if (st.viewMode === "day") {
      const dIdx = st.activeDayIdx;
      const dayKey = DAYS[dIdx];
      const ds = isWeekly ? dayStats[dIdx] : null;
      const titleTxt = isWeekly ? `${dayKey}요일 (${ds.date}) 배정 현황` : `${dayKey}요일 기본 템플릿`;
      const headRight = isWeekly
        ? `<div class="sb-df-badges">
             <span class="sb-gubun-tag">${esc(ds.cntTxt)} · ${esc(ds.stTxt)}</span>
             ${ds.reg_offs.length > 0 ? `<span class="sb-reg-off">정규직 휴무: ${esc(ds.reg_offs.join(", "))}</span>` : ""}
           </div>`
        : "";

      const rowsHtml = st.rows
        .map((r, rIdx) => {
          const curVal = String(r.days[dayKey] || "").trim();
          const cCls = classifyCell(curVal);
          const reqInfo = buildReqBadge(r, dayKey, curVal);
          const gCls = r.gubun === "고정" ? "fix" : "";
          const gClick = !isWeekly ? `clickable" data-toggle-gubun="${rIdx}` : "";
          let costSub = "";
          if (showCost && costStats && costStats.perEmp[r.name]) {
            const es = costStats.perEmp[r.name];
            costSub = `<div class="sb-emp-cost ${es.over15 ? "warn" : ""}">주 ${es.shifts}회 · ${es.hours}h${es.over15 ? " (⚠️15h↑)" : ""} · 약 ${(es.pay / 10000).toFixed(1)}만</div>`;
          }
          const reqNoteHtml = isWeekly && r.req_memo
            ? `<div class="sb-emp-req-note" title="${esc(r.req_memo)}">💬 ${esc(r.req_memo)}</div>`
            : "";
          const btnTxt = curVal ? curVal : "+ 터치 배정";
          const swapBtn = isWeekly && curVal
            ? `<button type="button" class="sb-df-swap-btn" data-swap-emp="${rIdx}" data-swap-day="${dayKey}">🔄대타</button>`
            : "";

          return `
            <div class="sb-df-row ${curVal ? "working" : ""}">
              <div class="sb-df-left">
                <div class="sb-emp-top">
                  <span class="sb-emp-nm">${esc(r.name)}</span>
                  <span class="sb-gubun-tag ${gCls} ${gClick}">${esc(r.gubun)}</span>
                  ${reqInfo.badge}
                </div>
                ${costSub}
                ${reqNoteHtml}
              </div>
              <div class="sb-df-right">
                <button type="button" class="sb-df-assign-btn ${cCls}" data-cell-emp="${rIdx}" data-cell-day="${dayKey}">${esc(btnTxt)}</button>
                ${swapBtn}
              </div>
            </div>
          `;
        })
        .join("");

      mainViewHtml = `
        <div class="sb-day-focus">
          <div class="sb-df-head">
            <span class="sb-df-title">${esc(titleTxt)}</span>
            ${headRight}
          </div>
          ${rowsHtml}
        </div>
      `;
    } else {
      const thDays = DAYS.map((dk, idx) => {
        const cls = idx === 5 ? "sat" : idx === 6 ? "sun" : "";
        const dtSub = isWeekly && dayStats[idx] && dayStats[idx].date ? `<br/><span style="font-weight:600;font-size:0.69rem;color:#64748B;">${esc(dayStats[idx].date)}</span>` : "";
        return `<th class="${cls}">${dk}${dtSub}</th>`;
      }).join("");

      const trs = st.rows
        .map((r, rIdx) => {
          const gCls = r.gubun === "고정" ? "fix" : "";
          const gAttr = !isWeekly ? `data-toggle-gubun="${rIdx}" title="클릭하여 고정/유동 전환"` : "";
          let costSub = "";
          if (showCost && costStats && costStats.perEmp[r.name]) {
            const es = costStats.perEmp[r.name];
            costSub = `<div class="sb-emp-cost ${es.over15 ? "warn" : ""}">${es.hours}h${es.over15 ? " ⚠️15h↑" : ""} · ${Math.round(es.pay / 1000).toLocaleString()}천원</div>`;
          }
          const reqMemoSub = isWeekly && r.req_memo
            ? `<div class="sb-emp-req-note" title="직원메모: ${esc(r.req_memo)}">💬 ${esc(r.req_memo)}</div>`
            : "";

          const dayTds = DAYS.map((dk) => {
            const curVal = String(r.days[dk] || "").trim();
            const cCls = classifyCell(curVal);
            const reqInfo = buildReqBadge(r, dk, curVal);
            const confCls = reqInfo.conflict ? "req-conflict" : "";
            const valHtml = curVal
              ? `<span class="sb-c-time">${esc(curVal)}</span>`
              : `<span class="sb-c-empty">-</span>`;
            const swapIcon = isWeekly && curVal
              ? `<button type="button" class="sb-swap-mini" data-swap-emp="${rIdx}" data-swap-day="${dk}" title="대타·근무 교체">⇄</button>`
              : "";
            return `
              <td>
                <div class="sb-cell ${cCls} ${confCls}" data-cell-emp="${rIdx}" data-cell-day="${dk}">
                  ${swapIcon}
                  ${valHtml}
                  ${reqInfo.badge}
                </div>
              </td>
            `;
          }).join("");

          return `
            <tr>
              <td class="sticky-nm">
                <div class="sb-emp-top">
                  <span class="sb-emp-nm">${esc(r.name)}</span>
                  <span class="sb-gubun-tag ${gCls} ${!isWeekly ? "clickable" : ""}" ${gAttr}>${esc(r.gubun)}</span>
                </div>
                ${costSub}
                ${reqMemoSub}
              </td>
              ${dayTds}
              <td>
                <input type="text" class="sb-memo-in" data-memo-emp="${rIdx}" value="${esc(r.memo)}" placeholder="메모" />
              </td>
            </tr>
          `;
        })
        .join("");

      mainViewHtml = `
        <div class="sb-grid-wrap">
          <table class="sb-tbl">
            <thead>
              <tr>
                <th class="sticky-nm">직원명${!isWeekly ? " (유형 터치)" : ""}</th>
                ${thDays}
                <th>메모</th>
              </tr>
            </thead>
            <tbody>${trs}</tbody>
          </table>
        </div>
      `;
    }

    /* 5) 하단 확정 저장 / 카톡 발송 바 */
    let statusBadge = "";
    if (st.dirty) {
      statusBadge = `
        <span class="sb-st-badge sb-st-dirty">● 변경사항 있음 (저장 전)</span>
        <button type="button" class="sb-mini-btn" data-act="reset">↩️ 되돌리기</button>
      `;
    } else if (isWeekly) {
      statusBadge = st.data.is_confirmed
        ? `<span class="sb-st-badge sb-st-conf">✓ 확정본 저장됨</span>`
        : `<span class="sb-st-badge sb-st-draft">초안 작성중</span>`;
    } else {
      statusBadge = `<span class="sb-st-badge sb-st-conf">고정 직원은 '고정' 태그를 눌러 설정하세요</span>`;
    }

    const addRowBtn = isWeekly
      ? `<button type="button" class="sb-mini-btn" data-act="open_add_emp">➕ 임시 인원 추가</button>`
      : "";

    const saveBtns = isWeekly
      ? `
        <button type="button" class="sb-btn-primary" data-act="save_confirm">💾 주간 스케줄 확정 저장</button>
        <button type="button" class="sb-btn-kakao" data-act="save_and_kakao">💬 확정 저장 + 개별 근무표 카톡</button>
      `
      : `<button type="button" class="sb-btn-primary" data-act="save_template">💾 고정 · 유동 템플릿 저장하기</button>`;

    const bottomHtml = `
      <div class="sb-bottom-bar">
        <div class="sb-dirty-wrap">
          ${statusBadge}
          ${addRowBtn}
        </div>
        <div class="sb-save-actions">
          ${saveBtns}
        </div>
      </div>
    `;

    /* 6) 직접 시간 입력 / 임시 인원 추가 미니 모달 */
    let modalHtml = "";
    if (st.customModal) {
      const targetRow = st.rows[st.customModal.empIdx];
      const curV = targetRow ? (targetRow.days[st.customModal.day] || "") : "";
      const quickPresets = ["11:00", "11:30", "12:00", "13:00", "16:00", "16:30", "17:00", "17:30", "18:00", "18:30", "19:00", "12:00/17:00"];
      const chipBtns = quickPresets
        .map((p) => `<button type="button" class="sb-stamp-btn" data-pick-custom="${esc(p)}">${esc(p)}</button>`)
        .join("");
      modalHtml = `
        <div class="sb-modal-bg" data-act="close_modal">
          <div class="sb-modal-card" data-stop="1">
            <div style="font-weight:800;font-size:0.95rem;">${esc(targetRow ? targetRow.name : "")} · ${esc(st.customModal.day)}요일 출근시간</div>
            <div class="sb-modal-chips">${chipBtns}</div>
            <input type="text" id="sb-custom-in" class="sb-modal-in" value="${esc(curV)}" placeholder="예: 16:30 또는 17:00~21:30 (4자리 1630 가능)" />
            <div style="display:flex;gap:6px;margin-top:10px;">
              <button type="button" class="sb-btn-primary" style="flex:1;padding:8px;" data-act="apply_custom">적용</button>
              <button type="button" class="sb-mini-btn" style="padding:8px 12px;" data-act="clear_custom">휴무</button>
              <button type="button" class="sb-mini-btn" style="padding:8px 12px;" data-act="close_modal">취소</button>
            </div>
          </div>
        </div>
      `;
    } else if (st.addEmpModal) {
      modalHtml = `
        <div class="sb-modal-bg" data-act="close_modal">
          <div class="sb-modal-card" data-stop="1">
            <div style="font-weight:800;font-size:0.95rem;margin-bottom:8px;">➕ 임시/파출 인원 행 추가</div>
            <input type="text" id="sb-add-emp-in" class="sb-modal-in" placeholder="이름 입력 (예: 홍길동)" />
            <div style="display:flex;gap:6px;margin-top:10px;">
              <button type="button" class="sb-btn-primary" style="flex:1;padding:8px;" data-act="confirm_add_emp">추가</button>
              <button type="button" class="sb-mini-btn" style="padding:8px 12px;" data-act="close_modal">취소</button>
            </div>
          </div>
        </div>
      `;
    }

    root.innerHTML = costBarHtml + toolbarHtml + daysStripHtml + mainViewHtml + bottomHtml + modalHtml;

    const focusInput = root.querySelector("#sb-custom-in") || root.querySelector("#sb-add-emp-in");
    if (focusInput) {
      setTimeout(() => {
        try { focusInput.focus(); } catch (_) {}
      }, 20);
    }
  }

  if (!st.bound) {
    st.bound = true;

    root.addEventListener("input", (e) => {
      const memoIn = e.target.closest("[data-memo-emp]");
      if (memoIn) {
        const idx = parseInt(memoIn.getAttribute("data-memo-emp") || "-1", 10);
        if (st.rows[idx]) {
          st.rows[idx].memo = memoIn.value;
          st.dirty = true;
        }
      }
    });

    root.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        if (e.target && e.target.id === "sb-custom-in" && st.customModal) {
          e.preventDefault();
          const val = formatCustomTime(e.target.value);
          if (st.rows[st.customModal.empIdx]) {
            st.rows[st.customModal.empIdx].days[st.customModal.day] = val;
            st.dirty = true;
          }
          st.customModal = null;
          render();
        } else if (e.target && e.target.id === "sb-add-emp-in" && st.addEmpModal) {
          e.preventDefault();
          const nm = String(e.target.value || "").trim();
          if (nm && !st.rows.some((r) => r.name === nm)) {
            st.rows.push({
              name: nm,
              gubun: "유동",
              days: { 월: "", 화: "", 수: "", 목: "", 금: "", 토: "", 일: "" },
              memo: "",
              has_req: false,
              req_days: {},
              req_memo: "",
              wage: 0,
            });
            st.dirty = true;
          }
          st.addEmpModal = false;
          render();
        }
      }
    });

    root.addEventListener("click", (e) => {
      const stampBtn = e.target.closest("[data-stamp]");
      if (stampBtn) {
        st.activeStamp = stampBtn.getAttribute("data-stamp") || "17:00";
        render();
        return;
      }

      const viewBtn = e.target.closest("[data-view]");
      if (viewBtn) {
        st.viewMode = viewBtn.getAttribute("data-view") === "day" ? "day" : "grid";
        render();
        return;
      }

      const dayTab = e.target.closest("[data-day-tab]");
      if (dayTab) {
        st.activeDayIdx = parseInt(dayTab.getAttribute("data-day-tab") || "0", 10);
        if (typeof window !== "undefined" && window.innerWidth <= 768) {
          st.viewMode = "day";
        }
        render();
        return;
      }

      const gubunBtn = e.target.closest("[data-toggle-gubun]");
      if (gubunBtn) {
        const gIdx = parseInt(gubunBtn.getAttribute("data-toggle-gubun") || "-1", 10);
        if (st.rows[gIdx]) {
          st.rows[gIdx].gubun = st.rows[gIdx].gubun === "고정" ? "유동" : "고정";
          st.dirty = true;
          render();
        }
        return;
      }

      const swapBtn = e.target.closest("[data-swap-emp]");
      if (swapBtn) {
        e.preventDefault();
        e.stopPropagation();
        const eIdx = parseInt(swapBtn.getAttribute("data-swap-emp") || "-1", 10);
        const sDay = swapBtn.getAttribute("data-swap-day") || "";
        const row = st.rows[eIdx];
        if (row && sDay && row.days[sDay]) {
          setTriggerValue("action", {
            type: "open_swap",
            day: sDay,
            from_emp: row.name,
            shift_time: row.days[sDay],
            rows: exportRows(),
            ts: Date.now(),
          });
        }
        return;
      }

      const applyReqChip = e.target.closest("[data-apply-req]");
      if (applyReqChip) {
        e.preventDefault();
        e.stopPropagation();
        const reqVal = applyReqChip.getAttribute("data-apply-req") || "";
        const hostCell = applyReqChip.closest("[data-cell-emp]") || applyReqChip.closest(".sb-df-row")?.querySelector("[data-cell-emp]");
        if (hostCell) {
          const eIdx = parseInt(hostCell.getAttribute("data-cell-emp") || "-1", 10);
          const cDay = hostCell.getAttribute("data-cell-day") || "";
          if (st.rows[eIdx] && cDay) {
            st.rows[eIdx].days[cDay] = reqVal;
            st.dirty = true;
            render();
          }
        }
        return;
      }

      const pickCustomBtn = e.target.closest("[data-pick-custom]");
      if (pickCustomBtn && st.customModal) {
        const picked = pickCustomBtn.getAttribute("data-pick-custom") || "";
        if (st.rows[st.customModal.empIdx]) {
          st.rows[st.customModal.empIdx].days[st.customModal.day] = picked;
          st.dirty = true;
        }
        st.customModal = null;
        render();
        return;
      }

      const actEl = e.target.closest("[data-act]");
      if (actEl) {
        const act = actEl.getAttribute("data-act");
        if (act === "close_modal") {
          if (e.target.closest("[data-stop]") && actEl.classList.contains("sb-modal-bg")) return;
          st.customModal = null;
          st.addEmpModal = false;
          render();
          return;
        }
        if (act === "apply_custom" && st.customModal) {
          const inp = root.querySelector("#sb-custom-in");
          const val = formatCustomTime(inp ? inp.value : "");
          if (st.rows[st.customModal.empIdx]) {
            st.rows[st.customModal.empIdx].days[st.customModal.day] = val;
            st.dirty = true;
          }
          st.customModal = null;
          render();
          return;
        }
        if (act === "clear_custom" && st.customModal) {
          if (st.rows[st.customModal.empIdx]) {
            st.rows[st.customModal.empIdx].days[st.customModal.day] = "";
            st.dirty = true;
          }
          st.customModal = null;
          render();
          return;
        }
        if (act === "open_add_emp") {
          st.addEmpModal = true;
          render();
          return;
        }
        if (act === "confirm_add_emp") {
          const inp = root.querySelector("#sb-add-emp-in");
          const nm = String(inp ? inp.value : "").trim();
          if (nm && !st.rows.some((r) => r.name === nm)) {
            st.rows.push({
              name: nm,
              gubun: "유동",
              days: { 월: "", 화: "", 수: "", 목: "", 금: "", 토: "", 일: "" },
              memo: "",
              has_req: false,
              req_days: {},
              req_memo: "",
              wage: 0,
            });
            st.dirty = true;
          }
          st.addEmpModal = false;
          render();
          return;
        }
        if (act === "reset") {
          st.rows = cloneRows(st.origRows);
          st.dirty = false;
          render();
          return;
        }
        if (act === "save_confirm" || act === "save_and_kakao" || act === "save_template") {
          setTriggerValue("action", {
            type: act,
            rows: exportRows(),
            dirty: st.dirty,
            ts: Date.now(),
          });
          return;
        }
      }

      if (e.target.closest("[data-stop]")) return;

      const cellEl = e.target.closest("[data-cell-emp]");
      if (cellEl) {
        const eIdx = parseInt(cellEl.getAttribute("data-cell-emp") || "-1", 10);
        const cDay = cellEl.getAttribute("data-cell-day") || "";
        const row = st.rows[eIdx];
        if (!row || !cDay) return;
        const curVal = String(row.days[cDay] || "").trim();

        if (st.activeStamp === "__SWAP__") {
          if (curVal) {
            setTriggerValue("action", {
              type: "open_swap",
              day: cDay,
              from_emp: row.name,
              shift_time: curVal,
              rows: exportRows(),
              ts: Date.now(),
            });
          }
          return;
        }
        if (st.activeStamp === "__CUSTOM__") {
          st.customModal = { empIdx: eIdx, day: cDay };
          render();
          return;
        }
        if (st.activeStamp === "__ERASE__") {
          if (curVal !== "") {
            row.days[cDay] = "";
            st.dirty = true;
            render();
          }
          return;
        }
        row.days[cDay] = curVal === st.activeStamp ? "" : st.activeStamp;
        st.dirty = true;
        render();
      }
    });
  }

  render();
}
"""


def _get_schedule_board_component():
    return st.components.v2.component(
        "bdgrill_touch_schedule_v1",
        html=_BOARD_HTML,
        css=_BOARD_CSS,
        js=_BOARD_JS,
    )


def mount_touch_schedule_board(
    *,
    board_mode: str = "weekly",
    seed_nonce: str = "0",
    day_headers: list[dict] | None = None,
    rows: list[dict],
    show_cost_guardrail: bool = False,
    close_hhmm: str = "22:00",
    lunch_end_hhmm: str = "15:00",
    prev_week_pay: int = 0,
    is_confirmed: bool = False,
    key: str = "touch_sched_board",
):
    comp = _get_schedule_board_component()
    return comp(
        key=key,
        data={
            "board_mode": board_mode,
            "seed_nonce": seed_nonce,
            "day_headers": day_headers or [],
            "rows": rows,
            "show_cost_guardrail": bool(show_cost_guardrail),
            "close_hhmm": close_hhmm,
            "lunch_end_hhmm": lunch_end_hhmm,
            "prev_week_pay": int(prev_week_pay or 0),
            "is_confirmed": bool(is_confirmed),
        },
        width="stretch",
        on_action_change=lambda: None,
    )
