"""
================================================================================
[파일명] waiting_kiosk_component.py
[역할] 분당그릴 공식 브랜드 아이덴티티(bdgrill.kr 한지 아이보리 · 먹색 · 낙관 인장)를 반영한
       10.1인치 가로모드 입구 터치 키오스크 CCv2 컴포넌트
[원칙]
  - 방문 인원 최소 2명부터 선택 가능 (2명 · 3명 · 4명 · 5명 · 6명 이상 스테퍼)
  - 이모지·과장된 그라데이션·유리효과 등 AI 생성 티를 모두 배제하고,
    분당그릴 공식 로고(logo-full.png / logo-seal.png)와 에디토리얼 헤어라인 격자로 설계
================================================================================
"""

from __future__ import annotations

import streamlit as st

KIOSK_HTML = """
<div id="kiosk-root" class="bgk-shell"></div>
"""

KIOSK_CSS = """
:host {
  --bg: #FAF8F4;
  --bg-warm: #F2EEE6;
  --surface: #FFFFFF;
  --ink: #1C1A17;
  --ink-soft: #4A453E;
  --muted: #7A7369;
  --placeholder: #C8C0B4;
  --line: #E4DDD2;
  --line-strong: #CFC5B6;
  --seal: #A32920;
  --seal-dark: #882018;
  --serif: 'Noto Serif KR', Georgia, serif;
  --sans: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
  display: block;
  width: 100%;
}
:host, * {
  box-sizing: border-box;
  user-select: none;
  -webkit-user-select: none;
  -webkit-tap-highlight-color: transparent;
  font-family: var(--sans);
}

@keyframes bgkPixelShift {
  0%   { transform: translate(0px, 0px); }
  12%  { transform: translate(2px, 0px); }
  25%  { transform: translate(2px, 2px); }
  37%  { transform: translate(0px, 3px); }
  50%  { transform: translate(-2px, 2px); }
  62%  { transform: translate(-3px, 0px); }
  75%  { transform: translate(-2px, -2px); }
  87%  { transform: translate(0px, -2px); }
  100% { transform: translate(0px, 0px); }
}

.bgk-shell {
  --shell-offset: 10px;
  width: 100%;
  height: calc(100vh - var(--shell-offset));
  height: calc(100dvh - var(--shell-offset));
  min-height: 445px;
  max-height: 860px;
  display: grid;
  grid-template-columns: 38.5% 61.5%;
  grid-template-rows: minmax(0, 1fr);
  background: var(--bg);
  color: var(--ink);
  border: 1px solid var(--line-strong);
  position: relative;
  overflow: hidden;
  animation: bgkPixelShift 180s ease-in-out infinite;
  will-change: transform;
}

/* ===== 좌측 브랜드+QR 헤더 · 실시간 대기 현황 카드 ===== */
.bgk-aside {
  background: #EFEAE0;
  border-right: 1px solid var(--line-strong);
  padding: 10px 14px 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-height: 0;
}

.bgk-brand-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 2px;
  flex-shrink: 0;
}
.bgk-logo-full {
  height: 54px;
  width: auto;
  object-fit: contain;
  display: block;
  flex-shrink: 0;
}
.bgk-logo-fallback {
  font-family: var(--serif);
  font-size: 1.65rem;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: -0.02em;
}
.bgk-top-qr {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  background: #FFFFFF;
  border: 1px solid var(--line-strong);
  border-left: 3.5px solid var(--seal);
  padding: 4px 5px 4px 11px;
  box-shadow: 0 2px 6px rgba(28, 26, 23, 0.05);
}
.bgk-qr-label-wrap {
  display: flex;
  align-items: center;
  gap: 5px;
}
.bgk-qr-only-label {
  font-size: 0.98rem;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: -0.02em;
  white-space: nowrap;
}
.bgk-qr-img {
  width: 54px;
  height: 54px;
  display: block;
  flex-shrink: 0;
  background: #FFFFFF;
  padding: 1px;
}

/* 대기 현황 메인 카드 (고시인성 화이트 카드) */
.bgk-status-card {
  flex: 1;
  min-height: 0;
  background: var(--surface);
  border: 1px solid #C8BEB0;
  border-top: 3px solid var(--ink);
  padding: 9px 12px 8px 12px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  box-shadow: 0 4px 14px rgba(28, 26, 23, 0.05);
}
.bgk-ledger-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-bottom: 5px;
  border-bottom: 1px solid var(--line);
  flex-shrink: 0;
}
.bgk-ledger-k {
  font-size: 0.9rem;
  font-weight: 800;
  letter-spacing: -0.01em;
  color: var(--ink);
  white-space: nowrap;
}
.bgk-status-dot-wrap {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--seal);
  background: #FDF3F2;
  border: 1px solid #E8C5C1;
  padding: 2px 8px;
  border-radius: 999px;
  white-space: nowrap;
  flex-shrink: 0;
}
.bgk-status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--seal);
  flex-shrink: 0;
}
.bgk-count-hero {
  background: #FAF7F2;
  border: 1px solid #E2D9CB;
  padding: 6px 11px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
  flex-shrink: 0;
}
.bgk-count-main {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.bgk-cell-label {
  font-size: 0.9rem;
  font-weight: 800;
  color: var(--ink);
  white-space: nowrap;
}
.bgk-cell-sub {
  font-size: 0.72rem;
  font-weight: 600;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.bgk-cell-val {
  font-family: var(--serif);
  font-size: 2.05rem;
  font-weight: 700;
  color: var(--seal);
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.bgk-cell-val.zero {
  color: var(--ink);
}
.bgk-cell-unit {
  font-family: var(--sans);
  font-size: 1rem;
  font-weight: 800;
  color: var(--ink);
  margin-left: 3px;
}

/* 실시간 대기자 명단 (마스킹 · 넓은 표시 영역) */
.bgk-queue-box {
  flex: 1 1 auto;
  min-height: 132px;
  border: 1px solid var(--line);
  background: #FFFFFF;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.bgk-queue-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 5px 10px;
  background: #F4EFE7;
  border-bottom: 1px solid var(--line);
  font-size: 0.74rem;
  font-weight: 800;
  color: var(--ink-soft);
  white-space: nowrap;
  flex-shrink: 0;
}
.bgk-queue-list {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  overflow: hidden;
}
.bgk-q-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 5px 10px;
  border-bottom: 1px solid #EFEAE2;
  font-size: 0.82rem;
}
.bgk-q-row:last-child {
  border-bottom: none;
}
.bgk-q-row.called {
  background: #FDF5F4;
}
.bgk-q-left {
  display: flex;
  align-items: center;
  gap: 8px;
}
.bgk-q-num {
  font-family: var(--serif);
  font-size: 0.84rem;
  font-weight: 700;
  color: var(--ink);
  background: #EFEAE0;
  padding: 1px 7px;
  border-radius: 2px;
  font-variant-numeric: tabular-nums;
}
.bgk-q-row.called .bgk-q-num {
  background: var(--seal);
  color: #FFFFFF;
}
.bgk-q-name {
  font-weight: 800;
  color: var(--ink);
}
.bgk-q-party {
  font-size: 0.79rem;
  font-weight: 700;
  color: var(--ink-soft);
}
.bgk-q-st {
  font-size: 0.74rem;
  font-weight: 700;
  color: var(--muted);
}
.bgk-q-st.called {
  color: var(--seal);
  font-weight: 800;
}
.bgk-q-more {
  padding: 4px 10px;
  text-align: center;
  font-size: 0.72rem;
  font-weight: 700;
  color: var(--ink-soft);
  background: #FAF8F4;
  border-top: 1px dashed var(--line-strong);
  flex-shrink: 0;
}
.bgk-q-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 10px;
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--muted);
  text-align: center;
}

.bgk-wait-notice-box {
  background: #FAF8F4;
  border: 1px solid #E4DDD2;
  border-left: 3.5px solid var(--seal);
  padding: 6px 9px;
  flex-shrink: 0;
}
.bgk-perk-bar {
  background: #FDF7EC;
  border: 1px solid #E2CCA5;
  border-left: 3.5px solid #9A6414;
  padding: 5px 9px;
  font-size: 0.74rem;
  font-weight: 700;
  color: #5C3B09;
  line-height: 1.36;
  flex-shrink: 0;
}
.bgk-perk-bar b {
  color: #8A4F08;
  font-weight: 800;
}
.bgk-slip-perk {
  background: #FDF7EC;
  border: 1px solid #E2CCA5;
  padding: 7px 12px;
  font-size: 0.81rem;
  font-weight: 700;
  color: #5C3B09;
  line-height: 1.42;
  margin-bottom: 12px;
}
.bgk-wait-notice {
  font-size: 0.74rem;
  color: var(--ink);
  line-height: 1.4;
  font-weight: 500;
}
.bgk-wait-notice strong {
  font-weight: 800;
  color: var(--ink);
  background: linear-gradient(transparent 62%, #F3DFDC 62%);
}
.bgk-card-foot {
  padding-top: 4px;
  border-top: 1px dashed var(--line-strong);
  font-size: 0.71rem;
  font-weight: 600;
  color: var(--muted);
  text-align: center;
  letter-spacing: -0.015em;
  white-space: nowrap;
  flex-shrink: 0;
}

/* ===== 우측 입력 · 키패드 컬럼 ===== */
.bgk-main {
  background: var(--bg);
  padding: 14px 22px 14px 22px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 0;
}
.bgk-brand-tagline-right {
  font-size: 0.79rem;
  font-weight: 700;
  color: var(--ink-soft);
  letter-spacing: 0.02em;
  text-align: right;
  white-space: nowrap;
}

.bgk-field-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.bgk-field-title-group {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex-shrink: 0;
}
.bgk-field-title {
  font-size: 0.95rem;
  font-weight: 800;
  color: var(--ink);
  letter-spacing: -0.01em;
  white-space: nowrap;
  flex-shrink: 0;
}
.bgk-party-req {
  font-size: 0.72rem;
  font-weight: 800;
  color: var(--seal);
  background: #FDF3F2;
  border: 1px solid #E8C5C1;
  padding: 1px 7px;
  border-radius: 999px;
  white-space: nowrap;
}
.bgk-party-ok {
  font-size: 0.72rem;
  font-weight: 800;
  color: var(--ink);
  background: var(--bg-warm);
  border: 1px solid var(--line-strong);
  padding: 1px 7px;
  border-radius: 999px;
  white-space: nowrap;
}
.bgk-field-hint {
  font-size: 0.82rem;
  color: var(--ink-soft);
  font-weight: 600;
  text-align: right;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.bgk-field-hint b {
  color: var(--seal);
  font-weight: 800;
}

/* 인원 선택 바 (초기 미선택 · 2명부터) */
.bgk-party-row {
  display: flex;
  align-items: center;
  gap: 6px;
}
.bgk-party-row.err .bgk-p-btn {
  border-color: var(--seal);
  border-width: 1.5px;
  background: #FFF8F7;
  color: var(--seal);
}
.bgk-p-btn {
  flex: 1;
  height: 46px;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: 3px;
  color: var(--ink-soft);
  font-size: 0.96rem;
  font-weight: 600;
  white-space: nowrap;
  padding: 0 4px;
  cursor: pointer;
  transition: background 0.1s ease, color 0.1s ease, border-color 0.1s ease;
}
.bgk-p-btn[data-party="custom"] {
  flex: 1.24;
}
.bgk-p-btn:active {
  background: var(--bg-warm);
}
.bgk-p-btn.on {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--bg);
  font-weight: 700;
}
.bgk-stepper {
  flex: 1.25;
  height: 46px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: var(--surface);
  border: 1.5px solid var(--ink);
  border-radius: 3px;
  padding: 0 4px;
}
.bgk-step-btn {
  width: 36px;
  height: 36px;
  border: none;
  background: var(--bg-warm);
  color: var(--ink);
  font-size: 1.15rem;
  font-weight: 600;
  border-radius: 2px;
  cursor: pointer;
}
.bgk-step-btn:active {
  background: var(--line-strong);
}
.bgk-step-val {
  font-size: 0.96rem;
  font-weight: 700;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.bgk-chair-btn {
  height: 46px;
  padding: 0 14px;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: 3px;
  color: var(--ink-soft);
  font-size: 0.86rem;
  font-weight: 600;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
}
.bgk-chair-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  border: 1.5px solid var(--muted);
}
.bgk-chair-btn.on {
  border-color: var(--seal);
  color: var(--seal);
  background: #FDF7F6;
  font-weight: 700;
}
.bgk-chair-btn.on .bgk-chair-dot {
  background: var(--seal);
  border-color: var(--seal);
}

/* 전화번호 표시창 */
.bgk-phone-wrap {
  margin-top: 10px;
}
.bgk-phone-display {
  height: 58px;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-bottom: 2px solid var(--ink);
  border-radius: 3px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
  font-variant-numeric: tabular-nums;
}
.bgk-ph-pre {
  font-size: 1.75rem;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.04em;
}
.bgk-ph-sep {
  width: 12px;
  height: 1.5px;
  background: var(--line-strong);
  display: inline-block;
}
.bgk-ph-seg {
  font-size: 1.85rem;
  font-weight: 700;
  color: var(--ink);
  letter-spacing: 0.1em;
  min-width: 92px;
  text-align: center;
}
.bgk-ph-seg.empty {
  color: var(--placeholder);
  font-weight: 500;
}
.bgk-err-line {
  min-height: 17px;
  margin-top: 3px;
  font-size: 0.78rem;
  font-weight: 600;
  color: var(--seal);
  text-align: right;
}

/* 3x4 헤어라인 격자 숫자 키패드 */
.bgk-keypad {
  flex: 1;
  min-height: 168px;
  max-height: 270px;
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  grid-template-rows: repeat(4, 1fr);
  background: var(--line);
  gap: 1px;
  border: 1px solid var(--line-strong);
  border-radius: 3px;
  overflow: hidden;
  margin: 2px 0 10px 0;
}
.bgk-key {
  background: var(--surface);
  border: none;
  color: var(--ink);
  font-size: 1.52rem;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: background 0.06s ease;
}
.bgk-key:active {
  background: var(--bg-warm);
}
.bgk-key-util {
  background: #F6F3EC;
  font-size: 0.9rem;
  font-weight: 600;
  color: var(--ink-soft);
}
.bgk-key-util svg {
  width: 22px;
  height: 22px;
  stroke: var(--ink-soft);
}

/* 하단 개인정보 동의 + 등록 버튼 */
.bgk-footer {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.bgk-consent-bar {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 8px;
  cursor: pointer;
  padding: 3px 2px;
  min-width: 0;
}
.bgk-box {
  width: 19px;
  height: 19px;
  border: 1.5px solid var(--ink);
  border-radius: 2px;
  background: var(--surface);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.bgk-box.on {
  background: var(--ink);
  border-color: var(--ink);
}
.bgk-box svg {
  width: 13px;
  height: 13px;
  stroke: var(--bg);
}
.bgk-consent-txt {
  font-size: 0.8rem;
  color: var(--ink);
  font-weight: 600;
  letter-spacing: -0.015em;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.bgk-consent-txt b {
  color: var(--seal);
  font-weight: 800;
}

.bgk-submit-btn {
  height: 54px;
  width: 100%;
  border: none;
  border-radius: 3px;
  background: var(--seal);
  color: #FFFFFF;
  font-size: 1.08rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  cursor: pointer;
  transition: background 0.12s ease;
}
.bgk-submit-btn:active {
  background: var(--seal-dark);
}
.bgk-submit-btn:disabled {
  background: var(--line);
  color: var(--muted);
  cursor: not-allowed;
}

/* ===== 모달 오버레이 (번호표 영수증 / 동의 확인 / 접수 마감) ===== */
.bgk-modal-backdrop {
  position: absolute;
  inset: 0;
  background: rgba(28, 26, 23, 0.72);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  z-index: 40;
}
.bgk-slip {
  background: var(--bg);
  border: 1px solid var(--line-strong);
  width: 100%;
  max-width: 460px;
  padding: 30px 32px 26px 32px;
  text-align: center;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.28);
}
.bgk-slip-seal {
  width: 40px;
  height: 40px;
  object-fit: contain;
  margin: 0 auto 10px auto;
  display: block;
}
.bgk-slip-kicker {
  font-size: 0.74rem;
  font-weight: 700;
  letter-spacing: 0.16em;
  color: var(--seal);
  text-transform: uppercase;
}
.bgk-slip-rule {
  border: none;
  border-top: 1.5px solid var(--ink);
  margin: 14px 0;
}
.bgk-slip-hero {
  font-family: var(--serif);
  font-size: 2.25rem;
  font-weight: 700;
  color: var(--seal);
  line-height: 1.2;
  margin: 6px 0 10px 0;
  letter-spacing: -0.02em;
}
.bgk-slip-call-badge {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  background: #F4EFE7;
  border: 1px solid var(--line-strong);
  padding: 6px 14px;
  font-size: 0.96rem;
  font-weight: 700;
  color: var(--ink);
  margin-bottom: 12px;
}
.bgk-slip-call-badge b {
  font-family: var(--serif);
  font-size: 1.08rem;
  color: var(--ink);
}
.bgk-slip-desc {
  font-size: 0.85rem;
  color: var(--ink-soft);
  line-height: 1.58;
  margin-bottom: 18px;
}
.bgk-timer-track {
  width: 100%;
  height: 3px;
  background: var(--line);
  overflow: hidden;
  margin-bottom: 16px;
}
.bgk-timer-bar {
  height: 100%;
  width: 100%;
  background: var(--seal);
  transition: width 4.3s linear;
}
.bgk-slip-actions {
  display: flex;
  gap: 8px;
}
.bgk-slip-btn {
  flex: 1;
  height: 46px;
  border-radius: 3px;
  font-size: 0.96rem;
  font-weight: 700;
  cursor: pointer;
}
.bgk-slip-btn-ink {
  background: var(--ink);
  color: var(--bg);
  border: 1px solid var(--ink);
}
.bgk-slip-btn-seal {
  background: var(--seal);
  color: #FFFFFF;
  border: 1px solid var(--seal);
}
.bgk-slip-btn-ghost {
  background: var(--surface);
  color: var(--ink-soft);
  border: 1px solid var(--line-strong);
}

/* ===== 번인 · 잔상 방지 무터치 절전 보호막 (5분 미사용) & 마감 야간 화면 ===== */
@keyframes bgkFloatSlow {
  0%   { transform: translate(-8vw, -5vh); }
  25%  { transform: translate(9vw, -4vh); }
  50%  { transform: translate(7vw, 6vh); }
  75%  { transform: translate(-9vw, 5vh); }
  100% { transform: translate(-8vw, -5vh); }
}
.bgk-saver-backdrop {
  position: absolute;
  inset: 0;
  background: #12100E;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  z-index: 60;
  cursor: pointer;
}
.bgk-saver-card {
  text-align: center;
  color: #D8D1C7;
  padding: 28px 34px;
  border: 1px solid #352F29;
  background: rgba(28, 25, 22, 0.85);
  max-width: 420px;
  width: 100%;
  animation: bgkFloatSlow 48s ease-in-out infinite;
  will-change: transform;
}
.bgk-saver-seal {
  width: 48px;
  height: 48px;
  object-fit: contain;
  margin: 0 auto 12px auto;
  display: block;
  opacity: 0.86;
}
.bgk-saver-title {
  font-family: var(--serif);
  font-size: 1.55rem;
  font-weight: 700;
  color: #EDE7DD;
  letter-spacing: 0.04em;
}
.bgk-saver-count {
  margin-top: 12px;
  font-size: 1.08rem;
  font-weight: 700;
  color: #E0A49D;
}
.bgk-saver-desc {
  margin-top: 8px;
  font-size: 0.85rem;
  color: #9C9388;
  line-height: 1.55;
}
.bgk-saver-hint {
  margin-top: 18px;
  display: inline-block;
  padding: 6px 14px;
  border: 1px solid #4A423A;
  font-size: 0.8rem;
  font-weight: 600;
  color: #C8BFB3;
}

/* ===== 태블릿 세로 거치 모드 (Portrait · 좁은 화면) 전용 레이아웃 ===== */
@media (orientation: portrait), (max-width: 820px) {
  .bgk-shell {
    max-height: none;
    min-height: 640px;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr);
  }
  .bgk-aside {
    border-right: none;
    border-bottom: 1.5px solid var(--line-strong);
    padding: 10px 16px 10px 16px;
    gap: 8px;
  }
  .bgk-logo-full {
    height: 48px;
  }
  .bgk-qr-img {
    width: 50px;
    height: 50px;
  }
  .bgk-status-card {
    flex: none;
    display: grid;
    grid-template-columns: 45% minmax(0, 1fr);
    column-gap: 10px;
    row-gap: 6px;
    align-items: stretch;
    padding: 9px 12px 8px 12px;
  }
  .bgk-ledger-head {
    grid-column: 1 / -1;
    grid-row: 1;
  }
  .bgk-count-hero {
    grid-column: 1;
    grid-row: 2;
    padding: 7px 11px;
  }
  .bgk-wait-notice-box {
    grid-column: 1;
    grid-row: 3;
    display: flex;
    align-items: center;
    padding: 6px 9px;
  }
  .bgk-wait-notice {
    font-size: 0.72rem;
    line-height: 1.38;
  }
  .bgk-queue-box {
    grid-column: 2;
    grid-row: 2 / span 2;
    min-height: 136px;
    height: 100%;
  }
  .bgk-q-row {
    padding: 4px 9px;
    font-size: 0.8rem;
  }
  .bgk-perk-bar {
    grid-column: 1 / -1;
  }
  .bgk-card-foot {
    grid-column: 1 / -1;
    padding-top: 4px;
    font-size: 0.74rem;
  }

  .bgk-main {
    padding: 12px 18px 14px 18px;
    gap: 6px;
  }
  .bgk-p-btn,
  .bgk-stepper,
  .bgk-chair-btn {
    height: 50px;
  }
  .bgk-p-btn {
    font-size: 1rem;
  }
  .bgk-phone-wrap {
    margin-top: 10px;
  }
  .bgk-phone-display {
    height: 62px;
    gap: 16px;
  }
  .bgk-ph-pre {
    font-size: 1.85rem;
  }
  .bgk-ph-seg {
    font-size: 1.95rem;
    min-width: 98px;
  }
  .bgk-keypad {
    flex: 1 1 0px;
    min-height: 184px;
    max-height: 390px;
    margin: 4px 0 10px 0;
  }
  .bgk-key {
    font-size: 1.65rem;
  }
  .bgk-key-util {
    font-size: 0.96rem;
  }
  .bgk-consent-txt {
    font-size: 0.83rem;
  }
  .bgk-submit-btn {
    height: 56px;
    font-size: 1.12rem;
  }
}

/* 고해상도 대형 세로 태블릿 (예: 800x1280 CSS px 이상) 여백·터치감 확장 */
@media (orientation: portrait) and (min-height: 1080px) {
  .bgk-aside {
    padding: 14px 22px 14px 22px;
    gap: 10px;
  }
  .bgk-logo-full {
    height: 56px;
  }
  .bgk-qr-img {
    width: 58px;
    height: 58px;
  }
  .bgk-status-card {
    padding: 12px 16px 10px 16px;
    column-gap: 14px;
    row-gap: 8px;
  }
  .bgk-queue-box {
    min-height: 190px;
  }
  .bgk-wait-notice {
    font-size: 0.79rem;
    line-height: 1.45;
  }
  .bgk-main {
    padding: 18px 24px 20px 24px;
  }
  .bgk-p-btn,
  .bgk-stepper,
  .bgk-chair-btn {
    height: 58px;
    font-size: 1.06rem;
  }
  .bgk-phone-display {
    height: 72px;
  }
  .bgk-keypad {
    max-height: 470px;
  }
  .bgk-key {
    font-size: 1.85rem;
  }
  .bgk-submit-btn {
    height: 64px;
    font-size: 1.2rem;
  }
}

/* 초소형 세로 뷰포트(일반 스마트폰 등 520px 이하) 안전 폴백 */
@media (max-width: 520px) {
  .bgk-status-card {
    grid-template-columns: minmax(0, 1fr);
  }
  .bgk-count-hero,
  .bgk-wait-notice-box,
  .bgk-queue-box {
    grid-column: 1 / -1;
    grid-row: auto;
  }
  .bgk-queue-box {
    min-height: 96px;
  }
  .bgk-brand-tagline-right {
    display: none;
  }
  .bgk-phone-display {
    gap: 8px;
  }
  .bgk-ph-pre {
    font-size: 1.45rem;
  }
  .bgk-ph-seg {
    font-size: 1.55rem;
    min-width: 74px;
  }
}
"""

KIOSK_JS = """
const INSTANCES = new WeakMap();

const BACKSPACE_SVG = `
<svg viewBox="0 0 24 24" fill="none" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
  <path d="M21 4H8l-7 8 7 8h13a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2z"></path>
  <line x1="18" y1="9" x2="12" y2="15"></line>
  <line x1="12" y1="9" x2="18" y2="15"></line>
</svg>`;

const CHECK_SVG = `
<svg viewBox="0 0 24 24" fill="none" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">
  <polyline points="20 6 9 17 4 12"></polyline>
</svg>`;

const SAVER_IDLE_MS = 5 * 60 * 1000; // 5분 무터치 시 번인 방지 보호막 작동

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector("#kiosk-root");
  if (!root) return;

  let st = INSTANCES.get(parentElement);
  if (!st) {
    try {
      const isEmbeddedWrapper =
        window.self !== window.top ||
        String(window.location.search || "").includes("embed=true");
      if (isEmbeddedWrapper) {
        root.style.setProperty("--shell-offset", "50px");
      }
      const docs = [window.parent && window.parent.document, window.top && window.top.document];
      docs.forEach((doc) => {
        if (!doc || !doc.querySelectorAll) return;
        doc.querySelectorAll('[class*="viewerBadge"], [class*="profileContainer"], [class*="embeddedAppMetaInfoBar"], a[href*="streamlit.io/cloud"]').forEach((el) => {
          el.style.setProperty("display", "none", "important");
        });
      });
    } catch (_) {}
    st = {
      digits: "",
      party: null,
      partyErr: false,
      customPartyMode: false,
      baby: false,
      agreed: false,
      errMsg: "",
      submitting: false,
      askConsentModal: false,
      receiptModal: null,
      lastReceiptNonce: "",
      saverActive: false,
      saverTimer: null,
      idleTimer: null,
      receiptTimer: null,
      data: data || {},
    };
    INSTANCES.set(parentElement, st);
  }
  st.data = data || {};
  if (st.party !== null && st.party < 2) st.party = 2;

  function bumpSaverTimer() {
    if (st.saverTimer) clearTimeout(st.saverTimer);
    st.saverTimer = setTimeout(() => {
      if (!root.isConnected) return;
      const openNow = st.data.waiting_open !== false;
      if (!openNow || st.receiptModal || st.askConsentModal || st.submitting) {
        bumpSaverTimer();
        return;
      }
      if (!st.saverActive) {
        resetForm();
        st.saverActive = true;
        render();
      }
    }, SAVER_IDLE_MS);
  }

  function resetForm() {
    st.digits = "";
    st.party = null;
    st.partyErr = false;
    st.customPartyMode = false;
    st.baby = false;
    st.agreed = false;
    st.errMsg = "";
    st.submitting = false;
    st.askConsentModal = false;
    if (st.idleTimer) {
      clearTimeout(st.idleTimer);
      st.idleTimer = null;
    }
  }

  function bumpIdleTimer() {
    if (st.idleTimer) clearTimeout(st.idleTimer);
    if (st.digits.length > 0 || st.party !== null || st.baby || st.agreed) {
      st.idleTimer = setTimeout(() => {
        resetForm();
        render();
      }, 35000);
    }
  }

  const incomingReceipt = st.data.receipt;
  if (incomingReceipt && incomingReceipt.nonce && incomingReceipt.nonce !== st.lastReceiptNonce) {
    st.lastReceiptNonce = incomingReceipt.nonce;
    resetForm();
    st.saverActive = false;
    bumpSaverTimer();
    st.receiptModal = incomingReceipt;
    if (st.receiptTimer) clearTimeout(st.receiptTimer);
    st.receiptTimer = setTimeout(() => {
      st.receiptModal = null;
      render();
    }, 4500);
  }

  function doSubmit() {
    if (st.party === null || st.party < 2) {
      st.partyErr = true;
      st.errMsg = "상단에서 방문 인원을 먼저 선택해 주세요.";
      render();
      return;
    }
    if (st.digits.length !== 8) {
      st.errMsg = "휴대폰 번호 뒷 8자리를 모두 입력해 주세요.";
      render();
      return;
    }
    if (!st.agreed) {
      st.askConsentModal = true;
      render();
      return;
    }
    st.submitting = true;
    st.errMsg = "";
    render();
    setTriggerValue("submitted", {
      phone: "010" + st.digits,
      tail4: st.digits.slice(4),
      party_size: Math.max(2, st.party),
      baby_chair: st.baby,
      ts: Date.now(),
    });
  }

  function escapeHtml(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatWaitNoticeHtml(raw) {
    let h = escapeHtml(raw);
    [
      "예상 대기시간 안내가 어렵습니다.",
      "정확한 예상 대기시간은 안내드리지 못하고 있습니다.",
      "가장 먼저 카카오톡(문자)으로 모시겠습니다.",
      "가장 먼저 문자로 모시겠습니다.",
    ].forEach((ph) => {
      if (h.includes(ph)) {
        h = h.replace(ph, `<strong>${ph}</strong>`);
      }
    });
    h = h.replace("</strong> 자리가", "</strong><br/>자리가");
    return h;
  }

  function render() {
    const d = st.data;
    const storeTitle = d.store_title || "분당그릴";
    const activeCnt = Number(d.active_cnt || 0);
    const waitNotice = d.wait_notice || "식사 중인 손님을 재촉하지 않고 정성껏 상을 준비해 드려 예상 대기시간 안내가 어렵습니다. 자리가 마련되는 대로 가장 먼저 카카오톡(문자)으로 모시겠습니다.";
    const waitNoticeHtml = formatWaitNoticeHtml(waitNotice);
    const perkShort = String(d.perk_short || "").trim();
    const perkNotice = String(d.perk_notice || "").trim();
    const perkBarHtml = perkNotice
      ? `<div class="bgk-perk-bar"><b>웨이팅 감사 안내</b> · ${escapeHtml(perkNotice)}</div>`
      : "";
    const countSubTxt = activeCnt === 0 ? "지금 등록하시면 첫 번째 순서입니다" : "순서대로 입장 알림톡·문자를 보내드립니다";
    const isOpen = d.waiting_open !== false;
    const closeMsg = d.close_msg || "현재 현장 웨이팅 접수가 마감되었습니다. 입장 가능 여부는 매장 직원에게 문의해 주세요.";
    const qrB64 = d.qr_b64 || "";
    const qrUrl = (d.qr_url || "https://bdgrill.kr/waiting").replace(/^https?:\\/\\//, "");
    const logoFullB64 = d.logo_full_b64 || "";
    const logoSealB64 = d.logo_seal_b64 || "";

    const seg1 = st.digits.slice(0, 4);
    const seg2 = st.digits.slice(4, 8);
    const disp1 = seg1 ? seg1.padEnd(4, " ") : "0000";
    const disp2 = seg2 ? seg2.padEnd(4, " ") : "0000";

    const logoHtml = logoFullB64
      ? `<img class="bgk-logo-full" src="data:image/png;base64,${logoFullB64}" alt="${storeTitle}" />`
      : `<div class="bgk-logo-fallback">${storeTitle}</div>`;

    const sealHtml = logoSealB64
      ? `<img class="bgk-slip-seal" src="data:image/png;base64,${logoSealB64}" alt="${storeTitle}" />`
      : "";

    const qrImgHtml = qrB64
      ? `<img class="bgk-qr-img" src="data:image/png;base64,${qrB64}" alt="QR" />`
      : "";

    const qItems = Array.isArray(d.queue_items) ? d.queue_items : [];
    const extraCnt = Number(d.extra_cnt || 0);
    let queueHtml = "";
    if (qItems.length === 0) {
      queueHtml = `<div class="bgk-q-empty">현재 대기 중인 팀이 없습니다</div>`;
    } else {
      let rows = "";
      qItems.forEach((it) => {
        const isCalled = Boolean(it.called);
        const numTxt = "#" + String(it.num || 1).padStart(2, "0");
        const nmTxt = escapeHtml(it.name || "손님");
        const pTxt = Number(it.party || 2) + "명";
        const stTxt = isCalled ? "입장 호출 중" : "대기 중";
        rows += `
          <div class="bgk-q-row ${isCalled ? "called" : ""}">
            <div class="bgk-q-left">
              <span class="bgk-q-num">${numTxt}</span>
              <span class="bgk-q-name">${nmTxt}</span>
              <span class="bgk-q-party">${pTxt}</span>
            </div>
            <span class="bgk-q-st ${isCalled ? "called" : ""}">${stTxt}</span>
          </div>
        `;
      });
      const moreBar = extraCnt > 0 ? `<div class="bgk-q-more">외 ${extraCnt}팀 대기 중</div>` : "";
      queueHtml = `<div class="bgk-queue-list">${rows}</div>${moreBar}`;
    }

    let partyHtml = "";
    [2, 3, 4, 5].forEach((n) => {
      const cls = (!st.customPartyMode && st.party === n) ? "bgk-p-btn on" : "bgk-p-btn";
      partyHtml += `<button type="button" class="${cls}" data-party="${n}">${n}명</button>`;
    });
    if (!st.customPartyMode) {
      partyHtml += `<button type="button" class="bgk-p-btn" data-party="custom">6명 이상</button>`;
    } else {
      partyHtml += `
        <div class="bgk-stepper">
          <button type="button" class="bgk-step-btn" data-step="-1">−</button>
          <span class="bgk-step-val">${st.party}명</span>
          <button type="button" class="bgk-step-btn" data-step="1">+</button>
        </div>
      `;
    }
    const chairCls = st.baby ? "bgk-chair-btn on" : "bgk-chair-btn";
    partyHtml += `
      <button type="button" class="${chairCls}" data-action="toggle-baby">
        <span class="bgk-chair-dot"></span>아기의자
      </button>
    `;

    let modalHtml = "";
    if (!isOpen) {
      modalHtml = `
        <div class="bgk-saver-backdrop">
          <div class="bgk-saver-card">
            ${sealHtml ? `<img class="bgk-saver-seal" src="data:image/png;base64,${logoSealB64}" alt="${storeTitle}" />` : ""}
            <div class="bgk-saver-title">${storeTitle}</div>
            <div class="bgk-saver-count">현장 웨이팅 접수가 마감되었습니다</div>
            <div class="bgk-saver-desc">${closeMsg}</div>
          </div>
        </div>
      `;
    } else if (st.saverActive) {
      const saverCntTxt = activeCnt === 0 ? "바로 등록 가능 · 현재 대기 0팀" : `현재 대기 ${activeCnt}팀`;
      modalHtml = `
        <div class="bgk-saver-backdrop" data-action="wake-saver">
          <div class="bgk-saver-card">
            ${sealHtml ? `<img class="bgk-saver-seal" src="data:image/png;base64,${logoSealB64}" alt="${storeTitle}" />` : ""}
            <div class="bgk-saver-title">${storeTitle}</div>
            <div class="bgk-saver-count">${saverCntTxt}</div>
            <div class="bgk-saver-desc">화면 보호 모드입니다</div>
            <div class="bgk-saver-hint">화면을 터치해 웨이팅 등록하기</div>
          </div>
        </div>
      `;
    } else if (st.receiptModal) {
      const r = st.receiptModal;
      const numStr = String(r.wait_num || 101).padStart(2, "0");
      const kicker = r.is_existing ? "ALREADY REGISTERED · 기존 접수 확인" : "WAITING REGISTERED · 접수 완료";
      const aheadCnt = Number(r.teams_ahead || 0);
      const heroTxt = aheadCnt === 0 ? "바로 다음 순서입니다" : `내 앞 대기 ${aheadCnt}팀`;
      const receiptPerkHtml = r.perk_promise
        ? `<div class="bgk-slip-perk">${escapeHtml(r.perk_promise)}</div>`
        : "";
      modalHtml = `
        <div class="bgk-modal-backdrop">
          <div class="bgk-slip">
            ${sealHtml}
            <div class="bgk-slip-kicker">${kicker}</div>
            <hr class="bgk-slip-rule" />
            <div class="bgk-slip-hero">${heroTxt}</div>
            <div class="bgk-slip-call-badge">
              <span>호출번호 <b>${numStr}번</b></span>
              <span style="color:var(--line-strong);">|</span>
              <span>${escapeHtml(r.name || "")} (${r.party_size || 2}명)</span>
            </div>
            ${receiptPerkHtml}
            <div class="bgk-slip-desc">
              입력하신 번호로 접수 확인 알림톡(문자)을 발송했습니다.<br/>
              입장 순서가 되면 다시 안내해 드립니다.
            </div>
            <div class="bgk-timer-track"><div class="bgk-timer-bar" id="bgk-bar"></div></div>
            <div class="bgk-slip-actions">
              <button type="button" class="bgk-slip-btn bgk-slip-btn-ink" data-action="close-receipt">확인</button>
            </div>
          </div>
        </div>
      `;
    } else if (st.askConsentModal) {
      modalHtml = `
        <div class="bgk-modal-backdrop">
          <div class="bgk-slip">
            ${sealHtml}
            <div class="bgk-slip-kicker">PRIVACY CONSENT</div>
            <hr class="bgk-slip-rule" />
            <div style="font-family:var(--serif);font-size:1.32rem;font-weight:700;margin:8px 0 10px 0;">
              웨이팅 호출 알림 수신 동의
            </div>
            <div class="bgk-slip-desc">
              입력하신 연락처(<b>010-${seg1}-${seg2}</b>)는 입장 안내 알림톡·문자 발송에만 사용되며
              <b>당일 영업 종료 후 자동 파기</b>됩니다.
            </div>
            <div class="bgk-slip-actions">
              <button type="button" class="bgk-slip-btn bgk-slip-btn-ghost" data-action="cancel-consent">취소</button>
              <button type="button" class="bgk-slip-btn bgk-slip-btn-seal" data-action="confirm-consent">동의 후 등록하기</button>
            </div>
          </div>
        </div>
      `;
    }

    root.innerHTML = `
      <aside class="bgk-aside">
        <div class="bgk-brand-top">
          ${logoHtml}
          <div class="bgk-top-qr">
            <div class="bgk-qr-label-wrap">
              <span class="bgk-qr-only-label">QR 접수</span>
            </div>
            ${qrImgHtml}
          </div>
        </div>

        <div class="bgk-status-card">
          <div class="bgk-ledger-head">
            <span class="bgk-ledger-k">실시간 대기 현황</span>
            <span class="bgk-status-dot-wrap"><span class="bgk-status-dot"></span>현장 접수 중</span>
          </div>
          <div class="bgk-count-hero">
            <div class="bgk-count-main">
              <span class="bgk-cell-label">현재 대기 팀</span>
              <span class="bgk-cell-val ${activeCnt === 0 ? "zero" : ""}">${activeCnt}<span class="bgk-cell-unit">팀</span></span>
            </div>
            <div class="bgk-cell-sub">${countSubTxt}</div>
          </div>
          <div class="bgk-queue-box">
            <div class="bgk-queue-head">
              <span>실시간 대기 순서</span>
              <span>호출번호 순 입장</span>
            </div>
            ${queueHtml}
          </div>
          ${perkBarHtml}
          <div class="bgk-wait-notice-box">
            <div class="bgk-wait-notice">${waitNoticeHtml}</div>
          </div>
          <div class="bgk-card-foot">호출 알림 수신 후 5분 이내 카운터로 방문해 주세요</div>
        </div>
      </aside>

      <section class="bgk-main">
        <div>
          <div class="bgk-field-head">
            <span class="bgk-field-title-group">
              <span class="bgk-field-title">방문 인원</span>
              ${st.party === null
                ? '<span class="bgk-party-req">선택 필수</span>'
                : `<span class="bgk-party-ok">${st.party}명 선택됨</span>`}
            </span>
            <span class="bgk-brand-tagline-right">공식 한돈인증점 · 참숯 숙성구이 전문점</span>
          </div>
          <div class="bgk-party-row ${st.partyErr ? "err" : ""}">${partyHtml}</div>

          <div class="bgk-phone-wrap">
            <div class="bgk-field-head">
              <span class="bgk-field-title">휴대폰 번호</span>
              <span class="bgk-field-hint">입장 차례가 되면 카카오 알림톡·문자로 호출해 드립니다</span>
            </div>
            <div class="bgk-phone-display">
              <span class="bgk-ph-pre">010</span>
              <span class="bgk-ph-sep"></span>
              <span class="bgk-ph-seg ${seg1 ? "" : "empty"}">${disp1}</span>
              <span class="bgk-ph-sep"></span>
              <span class="bgk-ph-seg ${seg2 ? "" : "empty"}">${disp2}</span>
            </div>
            <div class="bgk-err-line">${st.errMsg}</div>
          </div>
        </div>

        <div class="bgk-keypad">
          <button type="button" class="bgk-key" data-digit="1">1</button>
          <button type="button" class="bgk-key" data-digit="2">2</button>
          <button type="button" class="bgk-key" data-digit="3">3</button>
          <button type="button" class="bgk-key" data-digit="4">4</button>
          <button type="button" class="bgk-key" data-digit="5">5</button>
          <button type="button" class="bgk-key" data-digit="6">6</button>
          <button type="button" class="bgk-key" data-digit="7">7</button>
          <button type="button" class="bgk-key" data-digit="8">8</button>
          <button type="button" class="bgk-key" data-digit="9">9</button>
          <button type="button" class="bgk-key bgk-key-util" data-action="clear">초기화</button>
          <button type="button" class="bgk-key" data-digit="0">0</button>
          <button type="button" class="bgk-key bgk-key-util" data-action="back" aria-label="지우기">${BACKSPACE_SVG}</button>
        </div>

        <div class="bgk-footer">
          <div class="bgk-consent-bar" data-action="toggle-agree">
            <span class="bgk-box ${st.agreed ? "on" : ""}">${st.agreed ? CHECK_SVG : ""}</span>
            <span class="bgk-consent-txt"><b>[필수]</b> 호출 알림 발송용 연락처 수집·이용 동의 (영업 종료 후 자동 파기)</span>
          </div>
          <button type="button" class="bgk-submit-btn" data-action="submit" ${st.submitting || st.digits.length < 8 ? "disabled" : ""}>
            ${st.submitting
              ? "웨이팅 등록 중..."
              : st.party === null
                ? (st.digits.length === 8 ? "위에서 방문 인원을 선택해 주세요" : "방문 인원을 먼저 선택해 주세요")
                : `웨이팅 등록하기 (${st.party}명)`}
          </button>
        </div>
      </section>

      ${modalHtml}
    `;

    if (st.receiptModal) {
      requestAnimationFrame(() => {
        const bar = root.querySelector("#bgk-bar");
        if (bar) bar.style.width = "0%";
      });
    }
  }

  if (!st.boundClick) {
    st.boundClick = (e) => {
      bumpSaverTimer();
      if (st.saverActive) {
        e.preventDefault();
        e.stopPropagation();
        st.saverActive = false;
        render();
        return;
      }

      const btn = e.target.closest("[data-digit], [data-party], [data-step], [data-action]");
      if (!btn || st.submitting) return;

      const digit = btn.getAttribute("data-digit");
      const partyAttr = btn.getAttribute("data-party");
      const stepAttr = btn.getAttribute("data-step");
      const action = btn.getAttribute("data-action");

      if (digit !== null) {
        if (st.digits.length < 8) {
          st.digits += digit;
          st.errMsg = "";
        }
        bumpIdleTimer();
        render();
        return;
      }
      if (partyAttr !== null) {
        st.partyErr = false;
        if (st.errMsg.includes("방문 인원")) st.errMsg = "";
        if (partyAttr === "custom") {
          st.customPartyMode = true;
          if (!st.party || st.party < 6) st.party = 6;
        } else {
          st.customPartyMode = false;
          st.party = Math.max(2, Number(partyAttr));
        }
        bumpIdleTimer();
        render();
        return;
      }
      if (stepAttr !== null) {
        const baseP = st.party || 6;
        const nextP = Math.max(2, Math.min(25, baseP + Number(stepAttr)));
        st.party = nextP;
        st.partyErr = false;
        if (st.errMsg.includes("방문 인원")) st.errMsg = "";
        if (nextP <= 5) st.customPartyMode = false;
        bumpIdleTimer();
        render();
        return;
      }
      if (action === "toggle-baby") {
        st.baby = !st.baby;
        bumpIdleTimer();
        render();
      } else if (action === "clear") {
        resetForm();
        render();
      } else if (action === "back") {
        st.digits = st.digits.slice(0, -1);
        st.errMsg = "";
        bumpIdleTimer();
        render();
      } else if (action === "toggle-agree") {
        st.agreed = !st.agreed;
        st.errMsg = "";
        bumpIdleTimer();
        render();
      } else if (action === "submit") {
        doSubmit();
      } else if (action === "cancel-consent") {
        st.askConsentModal = false;
        render();
      } else if (action === "confirm-consent") {
        st.agreed = true;
        st.askConsentModal = false;
        doSubmit();
      } else if (action === "close-receipt") {
        if (st.receiptTimer) clearTimeout(st.receiptTimer);
        st.receiptModal = null;
        render();
      }
    };
    root.addEventListener("click", st.boundClick);
  }

  if (!st.saverTimer) {
    bumpSaverTimer();
  }
  render();

  return () => {
    if (st.idleTimer) clearTimeout(st.idleTimer);
    if (st.receiptTimer) clearTimeout(st.receiptTimer);
  };
}
"""

@st.cache_resource
def _get_kiosk_component():
    return st.components.v2.component(
        "bdgrill_waiting_kiosk_v2",
        html=KIOSK_HTML,
        css=KIOSK_CSS,
        js=KIOSK_JS,
    )


def mount_waiting_kiosk(
    *,
    store_title: str,
    active_cnt: int,
    waiting_open: bool,
    close_msg: str,
    qr_b64: str,
    qr_url: str,
    queue_items: list[dict] | None = None,
    extra_cnt: int = 0,
    wait_notice: str = "",
    perk_short: str = "",
    perk_notice: str = "",
    logo_full_b64: str = "",
    logo_seal_b64: str = "",
    receipt: dict | None = None,
    key: str = "waiting_kiosk_main",
):
    """가로·세로 겸용 입구 터치 키오스크 CCv2 컴포넌트를 마운트하고 결과 객체를 반환합니다."""
    comp = _get_kiosk_component()
    return comp(
        key=key,
        data={
            "store_title": store_title,
            "active_cnt": active_cnt,
            "queue_items": queue_items or [],
            "extra_cnt": int(extra_cnt or 0),
            "wait_notice": wait_notice,
            "perk_short": perk_short,
            "perk_notice": perk_notice,
            "waiting_open": waiting_open,
            "close_msg": close_msg,
            "qr_b64": qr_b64,
            "qr_url": qr_url,
            "logo_full_b64": logo_full_b64,
            "logo_seal_b64": logo_seal_b64,
            "receipt": receipt,
        },
        width="stretch",
        on_submitted_change=lambda: None,
    )
