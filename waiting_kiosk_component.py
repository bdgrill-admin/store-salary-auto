"""
================================================================================
[파일명] waiting_kiosk_component.py
[역할] 매장 입구 10.1인치 가로모드 태블릿(아이뮤즈 G10 등) 전용 CCv2 터치 키오스크 컴포넌트
[특징]
  - Streamlit Custom Components v2 (st.components.v2.component) 순수 인라인 구현
  - 모듈 임포트 시 단 1회만 등록되어 리런 시 재등록 충돌이 없습니다.
  - 안드로이드 가상 키보드가 전혀 뜨지 않는 대형 3x4 숫자 키패드 (클라이언트 즉시 반응 0ms)
  - 15초 백그라운드 대기팀수 갱신 중에도 손님이 입력 중인 번호가 절대 날아가지 않도록 WeakMap 상태 보존
  - 접수 완료 시 대형 번호표 모달 표시 -> 4.5초 카운트다운 후 자동 초기화 (개인정보 노출 0%)
  - 입력 중 35초 이상 방치 시에도 자동으로 입력값 초기화
================================================================================
"""

from __future__ import annotations

import streamlit as st

KIOSK_HTML = """
<div id="kiosk-root" class="bk-wrap"></div>
"""

KIOSK_CSS = """
:host, * {
  box-sizing: border-box;
  user-select: none;
  -webkit-user-select: none;
  -webkit-tap-highlight-color: transparent;
  font-family: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
}
.bk-wrap {
  width: 100%;
  min-height: 540px;
  height: calc(100vh - 20px);
  max-height: 760px;
  display: grid;
  grid-template-columns: 37% 63%;
  border-radius: 20px;
  overflow: hidden;
  border: 1.5px solid #CBD5E1;
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.12);
  background: #FFFFFF;
  position: relative;
}

/* 좌측 브랜드 · 대기현황 · QR 패널 */
.bk-left {
  background: linear-gradient(160deg, #0F172A 0%, #1E293B 100%);
  color: #FFFFFF;
  padding: 22px 22px 18px 22px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  border-right: 4px solid #D97706;
}
.bk-brand-sub {
  font-size: 0.82rem;
  font-weight: 700;
  color: #FCD34D;
  letter-spacing: 0.1em;
  margin-bottom: 4px;
}
.bk-brand-title {
  font-size: 2.05rem;
  font-weight: 900;
  letter-spacing: -0.02em;
  margin: 0;
  line-height: 1.15;
}
.bk-status-box {
  background: rgba(255, 255, 255, 0.07);
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 16px;
  padding: 16px 16px;
  margin: 12px 0;
}
.bk-live-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 0.8rem;
  font-weight: 800;
  color: #A7F3D0;
  background: rgba(16, 185, 129, 0.2);
  border: 1px solid rgba(52, 211, 153, 0.4);
  padding: 3px 10px;
  border-radius: 999px;
  margin-bottom: 10px;
}
.bk-dot {
  width: 8px;
  height: 8px;
  border-radius: 999px;
  background: #34D399;
}
.bk-stats-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.bk-stat-lbl {
  font-size: 0.78rem;
  color: #CBD5E1;
  font-weight: 700;
}
.bk-stat-val {
  font-size: 1.75rem;
  font-weight: 900;
  color: #FFFFFF;
  margin-top: 2px;
  letter-spacing: -0.02em;
}
.bk-stat-val span {
  font-size: 1rem;
  color: #FCD34D;
  margin-left: 2px;
}

.bk-qr-card {
  background: rgba(255, 255, 255, 0.96);
  color: #0F172A;
  border-radius: 14px;
  padding: 11px 13px;
  display: flex;
  align-items: center;
  gap: 12px;
}
.bk-qr-img {
  width: 78px;
  height: 78px;
  border-radius: 8px;
  flex-shrink: 0;
  display: block;
}
.bk-qr-txt-title {
  font-size: 0.88rem;
  font-weight: 900;
  color: #0F172A;
  margin-bottom: 3px;
}
.bk-qr-txt-sub {
  font-size: 0.74rem;
  color: #475569;
  line-height: 1.38;
  font-weight: 600;
}
.bk-qr-url {
  font-size: 0.72rem;
  font-weight: 800;
  color: #B45309;
  margin-top: 3px;
}

/* 우측 터치 입력 패널 */
.bk-right {
  padding: 18px 24px 16px 24px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background: #F8FAFC;
}
.bk-sec-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.bk-sec-lbl {
  font-size: 0.86rem;
  font-weight: 800;
  color: #334155;
}
.bk-party-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  margin-top: 6px;
}
.bk-p-btn {
  flex: 1;
  height: 46px;
  border-radius: 11px;
  border: 1.5px solid #CBD5E1;
  background: #FFFFFF;
  color: #1E293B;
  font-size: 1rem;
  font-weight: 800;
  cursor: pointer;
  transition: transform 0.05s ease, background 0.1s ease;
}
.bk-p-btn:active { transform: scale(0.96); }
.bk-p-btn.active {
  background: #0F172A;
  color: #FFFFFF;
  border-color: #0F172A;
}
.bk-baby-btn {
  height: 46px;
  padding: 0 13px;
  border-radius: 11px;
  border: 1.5px solid #CBD5E1;
  background: #FFFFFF;
  color: #475569;
  font-size: 0.9rem;
  font-weight: 800;
  cursor: pointer;
  white-space: nowrap;
}
.bk-baby-btn.active {
  background: #FEF3C7;
  border-color: #D97706;
  color: #92400E;
}
.bk-stepper {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: #FFFFFF;
  border: 1.5px solid #0F172A;
  border-radius: 11px;
  padding: 0 6px;
  height: 46px;
}
.bk-step-b {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  border: none;
  background: #F1F5F9;
  font-size: 1.15rem;
  font-weight: 900;
  cursor: pointer;
}
.bk-step-v {
  min-width: 44px;
  text-align: center;
  font-weight: 900;
  font-size: 1rem;
  color: #0F172A;
}

/* 휴대폰 번호 디스플레이 */
.bk-phone-box {
  background: #FFFFFF;
  border: 2px solid #0F172A;
  border-radius: 14px;
  height: 60px;
  padding: 0 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  margin: 8px 0 6px 0;
  box-shadow: inset 0 2px 4px rgba(15, 23, 42, 0.04);
}
.bk-phone-prefix {
  font-size: 1.85rem;
  font-weight: 900;
  color: #0F172A;
}
.bk-phone-dash {
  font-size: 1.5rem;
  font-weight: 700;
  color: #94A3B8;
}
.bk-phone-seg {
  font-size: 1.95rem;
  font-weight: 900;
  letter-spacing: 0.08em;
  color: #0F172A;
  min-width: 96px;
  text-align: center;
}
.bk-phone-seg.empty {
  color: #CBD5E1;
}
.bk-err-msg {
  min-height: 18px;
  font-size: 0.8rem;
  font-weight: 800;
  color: #DC2626;
  text-align: center;
}

/* 3x4 대형 키패드 */
.bk-pad {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  flex: 1;
  max-height: 270px;
  margin: 2px 0 8px 0;
}
.bk-key {
  border-radius: 13px;
  border: 1.5px solid #CBD5E1;
  background: #FFFFFF;
  color: #0F172A;
  font-size: 1.6rem;
  font-weight: 900;
  cursor: pointer;
  box-shadow: 0 2px 4px rgba(15, 23, 42, 0.04);
  transition: transform 0.04s ease, background 0.08s ease;
}
.bk-key:active {
  transform: scale(0.96);
  background: #E2E8F0;
}
.bk-key-sub {
  font-size: 0.98rem;
  font-weight: 800;
  background: #F1F5F9;
  color: #475569;
}

/* 하단 동의 + 제출 버튼 */
.bk-bottom {
  display: flex;
  flex-direction: column;
  gap: 7px;
}
.bk-consent {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 11px;
  border-radius: 10px;
  background: #FFFFFF;
  border: 1px solid #E2E8F0;
  cursor: pointer;
  font-size: 0.8rem;
  font-weight: 700;
  color: #334155;
}
.bk-chk {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  border: 2px solid #94A3B8;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 0.82rem;
  font-weight: 900;
  color: #FFFFFF;
  flex-shrink: 0;
}
.bk-chk.on {
  background: #059669;
  border-color: #059669;
}
.bk-submit {
  height: 54px;
  border-radius: 13px;
  border: none;
  background: #EA580C;
  color: #FFFFFF;
  font-size: 1.22rem;
  font-weight: 900;
  cursor: pointer;
  letter-spacing: -0.01em;
  box-shadow: 0 4px 14px rgba(234, 88, 12, 0.28);
}
.bk-submit:disabled {
  background: #CBD5E1;
  color: #64748B;
  box-shadow: none;
  cursor: not-allowed;
}

/* 오버레이 모달 (동의 원터치 확인 / 접수 완료 / 마감) */
.bk-overlay {
  position: absolute;
  inset: 0;
  background: rgba(15, 23, 42, 0.82);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  z-index: 30;
}
.bk-modal {
  background: #FFFFFF;
  border-radius: 22px;
  max-width: 500px;
  width: 100%;
  padding: 28px 26px 24px 26px;
  text-align: center;
  box-shadow: 0 20px 44px rgba(0, 0, 0, 0.3);
}
.bk-modal-badge {
  display: inline-block;
  padding: 5px 14px;
  border-radius: 999px;
  background: #ECFDF5;
  color: #047857;
  font-size: 0.92rem;
  font-weight: 900;
}
.bk-modal-num {
  font-size: 3.5rem;
  font-weight: 900;
  color: #0F172A;
  margin: 10px 0 6px 0;
  letter-spacing: -0.03em;
}
.bk-modal-info {
  font-size: 1.12rem;
  font-weight: 800;
  color: #1E293B;
  margin-bottom: 8px;
}
.bk-modal-sub {
  font-size: 0.88rem;
  color: #64748B;
  line-height: 1.5;
  margin-bottom: 18px;
}
.bk-bar-track {
  width: 100%;
  height: 7px;
  background: #E2E8F0;
  border-radius: 999px;
  overflow: hidden;
  margin-bottom: 14px;
}
.bk-bar-fill {
  height: 100%;
  background: #059669;
  width: 100%;
  transition: width 4.3s linear;
}
.bk-modal-btns {
  display: flex;
  gap: 10px;
}
.bk-m-btn {
  flex: 1;
  height: 50px;
  border-radius: 12px;
  border: none;
  font-size: 1.05rem;
  font-weight: 900;
  cursor: pointer;
}
.bk-m-primary { background: #059669; color: #FFFFFF; }
.bk-m-cancel { background: #F1F5F9; color: #334155; }
"""

KIOSK_JS = """
const INSTANCES = new WeakMap();

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  const root = parentElement.querySelector("#kiosk-root");
  if (!root) return;

  let st = INSTANCES.get(parentElement);
  if (!st) {
    st = {
      digits: "",
      party: 2,
      customPartyMode: false,
      baby: false,
      agreed: false,
      errMsg: "",
      submitting: false,
      askConsentModal: false,
      receiptModal: null,
      lastReceiptNonce: "",
      idleTimer: null,
      receiptTimer: null,
      data: data || {},
    };
    INSTANCES.set(parentElement, st);
  }
  st.data = data || {};

  function resetForm() {
    st.digits = "";
    st.party = 2;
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
    if (st.digits.length > 0 || st.party !== 2 || st.baby) {
      st.idleTimer = setTimeout(() => {
        resetForm();
        render();
      }, 35000);
    }
  }

  // Python에서 새 접수 완료 영수증(receipt)이 내려오면 4.5초 모달 오픈 + 입력폼 초기화
  const incomingReceipt = st.data.receipt;
  if (incomingReceipt && incomingReceipt.nonce && incomingReceipt.nonce !== st.lastReceiptNonce) {
    st.lastReceiptNonce = incomingReceipt.nonce;
    resetForm();
    st.receiptModal = incomingReceipt;
    if (st.receiptTimer) clearTimeout(st.receiptTimer);
    st.receiptTimer = setTimeout(() => {
      st.receiptModal = null;
      render();
    }, 4500);
  }

  function doSubmit() {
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
      party_size: st.party,
      baby_chair: st.baby,
      ts: Date.now(),
    });
  }

  function render() {
    const d = st.data;
    const storeTitle = d.store_title || "분당그릴";
    const storeSub = d.store_sub || "숙성 한돈 참숯구이 전문점";
    const activeCnt = Number(d.active_cnt || 0);
    const estMin = Number(d.est_min || 12);
    const isOpen = d.waiting_open !== false;
    const closeMsg = d.close_msg || "현재 현장 웨이팅 접수가 마감되었습니다. 매장 직원에게 문의해 주세요.";
    const qrB64 = d.qr_b64 || "";
    const qrUrl = d.qr_url || "https://bdgrill.kr/waiting";

    const seg1 = st.digits.slice(0, 4);
    const seg2 = st.digits.slice(4, 8);
    const disp1 = seg1 ? seg1.padEnd(4, "·") : "____";
    const disp2 = seg2 ? seg2.padEnd(4, "·") : "____";

    const qrImgHtml = qrB64
      ? `<img class="bk-qr-img" src="data:image/png;base64,${qrB64}" alt="QR" />`
      : "";

    let partyHtml = "";
    [1, 2, 3, 4, 5].forEach((n) => {
      const cls = (!st.customPartyMode && st.party === n) ? "bk-p-btn active" : "bk-p-btn";
      partyHtml += `<button type="button" class="${cls}" data-party="${n}">${n}명</button>`;
    });
    if (!st.customPartyMode) {
      partyHtml += `<button type="button" class="bk-p-btn" data-party="custom">6명+</button>`;
    } else {
      partyHtml += `
        <div class="bk-stepper">
          <button type="button" class="bk-step-b" data-step="-1">−</button>
          <span class="bk-step-v">${st.party}명</span>
          <button type="button" class="bk-step-b" data-step="1">+</button>
        </div>
      `;
    }
    const babyCls = st.baby ? "bk-baby-btn active" : "bk-baby-btn";
    partyHtml += `<button type="button" class="${babyCls}" data-action="toggle-baby">👶 아기의자</button>`;

    let overlayHtml = "";
    if (!isOpen) {
      overlayHtml = `
        <div class="bk-overlay">
          <div class="bk-modal">
            <span class="bk-modal-badge" style="background:#FEF2F2;color:#B91C1C;">🔴 웨이팅 접수 마감</span>
            <div style="font-size:1.55rem;font-weight:900;color:#0F172A;margin:16px 0 10px 0;">현재 현장 웨이팅이 마감되었습니다</div>
            <div class="bk-modal-sub" style="margin-bottom:0;">${closeMsg}</div>
          </div>
        </div>
      `;
    } else if (st.receiptModal) {
      const r = st.receiptModal;
      const numStr = String(r.wait_num || 1).padStart(2, "0");
      const badgeTxt = r.is_existing ? "이미 접수된 번호입니다" : "✅ 웨이팅 접수 완료";
      const aheadTxt = Number(r.teams_ahead || 0) === 0 ? "바로 다음 순서" : `내 앞 대기 ${r.teams_ahead}팀`;
      overlayHtml = `
        <div class="bk-overlay">
          <div class="bk-modal">
            <span class="bk-modal-badge">${badgeTxt}</span>
            <div class="bk-modal-num">${numStr}번</div>
            <div class="bk-modal-info">${r.name || ""} (${r.party_size || 2}명) · ${aheadTxt}</div>
            <div class="bk-modal-sub">
              휴대폰으로 실시간 대기표 문자를 보내드렸습니다.<br/>
              입장 차례가 되면 문자로 즉시 호출해 드립니다!
            </div>
            <div class="bk-bar-track"><div class="bk-bar-fill" id="bk-progress"></div></div>
            <div class="bk-modal-btns">
              <button type="button" class="bk-m-btn bk-m-primary" data-action="close-receipt">확인 (처음으로)</button>
            </div>
          </div>
        </div>
      `;
    } else if (st.askConsentModal) {
      overlayHtml = `
        <div class="bk-overlay">
          <div class="bk-modal">
            <span class="bk-modal-badge">개인정보 수집 · 이용 동의</span>
            <div style="font-size:1.35rem;font-weight:900;color:#0F172A;margin:14px 0 8px 0;">
              입장 호출 문자 발송에 동의하시겠습니까?
            </div>
            <div class="bk-modal-sub">
              입력하신 휴대폰 번호(<b>010-${seg1}-${seg2}</b>)는 웨이팅 호출 안내 목적으로만 사용되며,
              <b>당일 영업 종료 후 자동 파기</b>됩니다.
            </div>
            <div class="bk-modal-btns">
              <button type="button" class="bk-m-btn bk-m-cancel" data-action="cancel-consent">취소</button>
              <button type="button" class="bk-m-btn bk-m-primary" data-action="confirm-consent">동의하고 바로 접수</button>
            </div>
          </div>
        </div>
      `;
    }

    root.innerHTML = `
      <div class="bk-left">
        <div>
          <div class="bk-brand-sub">${storeSub}</div>
          <h1 class="bk-brand-title">${storeTitle}</h1>
          <div class="bk-status-box">
            <div class="bk-live-pill"><span class="bk-dot"></span>실시간 현장 웨이팅</div>
            <div class="bk-stats-grid">
              <div>
                <div class="bk-stat-lbl">현재 대기 팀</div>
                <div class="bk-stat-val">${activeCnt}<span>팀</span></div>
              </div>
              <div>
                <div class="bk-stat-lbl">예상 대기시간</div>
                <div class="bk-stat-val">${activeCnt === 0 ? "곧 안내" : `약 ${estMin}`}<span>${activeCnt === 0 ? "" : "분"}</span></div>
              </div>
            </div>
          </div>
        </div>
        <div class="bk-qr-card">
          ${qrImgHtml}
          <div>
            <div class="bk-qr-txt-title">📱 내 폰으로 QR 줄서기</div>
            <div class="bk-qr-txt-sub">뒤에 계신 손님은 카메라로 스캔해<br/>기다리지 않고 바로 접수하세요</div>
            <div class="bk-qr-url">${qrUrl.replace(/^https?:\\/\\//, "")}</div>
          </div>
        </div>
      </div>

      <div class="bk-right">
        <div>
          <div class="bk-sec-row">
            <span class="bk-sec-lbl">1. 방문 인원을 선택해 주세요</span>
            <span style="font-size:0.76rem;color:#64748B;font-weight:700;">기본 2명 · 6명 이상은 [6명+] 터치</span>
          </div>
          <div class="bk-party-bar">${partyHtml}</div>
        </div>

        <div>
          <div class="bk-sec-row" style="margin-top:6px;">
            <span class="bk-sec-lbl">2. 휴대폰 번호를 눌러주세요 (입장 호출 문자 발송)</span>
            <span style="font-size:0.76rem;color:#64748B;font-weight:700;">이름 입력 불필요 (뒷번호 호칭)</span>
          </div>
          <div class="bk-phone-box">
            <span class="bk-phone-prefix">010</span>
            <span class="bk-phone-dash">-</span>
            <span class="bk-phone-seg ${seg1 ? "" : "empty"}">${disp1}</span>
            <span class="bk-phone-dash">-</span>
            <span class="bk-phone-seg ${seg2 ? "" : "empty"}">${disp2}</span>
          </div>
          <div class="bk-err-msg">${st.errMsg}</div>
        </div>

        <div class="bk-pad">
          <button type="button" class="bk-key" data-digit="1">1</button>
          <button type="button" class="bk-key" data-digit="2">2</button>
          <button type="button" class="bk-key" data-digit="3">3</button>
          <button type="button" class="bk-key" data-digit="4">4</button>
          <button type="button" class="bk-key" data-digit="5">5</button>
          <button type="button" class="bk-key" data-digit="6">6</button>
          <button type="button" class="bk-key" data-digit="7">7</button>
          <button type="button" class="bk-key" data-digit="8">8</button>
          <button type="button" class="bk-key" data-digit="9">9</button>
          <button type="button" class="bk-key bk-key-sub" data-action="clear">초기화</button>
          <button type="button" class="bk-key" data-digit="0">0</button>
          <button type="button" class="bk-key bk-key-sub" data-action="back">⌫ 지움</button>
        </div>

        <div class="bk-bottom">
          <div class="bk-consent" data-action="toggle-agree">
            <span class="bk-chk ${st.agreed ? "on" : ""}">${st.agreed ? "✓" : ""}</span>
            <span>[필수] 호출 문자 발송을 위한 연락처 수집 동의 (당일 영업 종료 후 자동 파기)</span>
          </div>
          <button type="button" class="bk-submit" data-action="submit" ${st.submitting || st.digits.length < 8 ? "disabled" : ""}>
            ${st.submitting ? "웨이팅 접수 중..." : `${st.party}명 웨이팅 접수하기`}
          </button>
        </div>
      </div>
      ${overlayHtml}
    `;

    if (st.receiptModal) {
      requestAnimationFrame(() => {
        const bar = root.querySelector("#bk-progress");
        if (bar) bar.style.width = "0%";
      });
    }
  }

  if (!st.boundClick) {
    st.boundClick = (e) => {
      const btn = e.target.closest("[data-digit], [data-party], [data-step], [data-action]");
      if (!btn) return;
      if (st.submitting) return;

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
        if (partyAttr === "custom") {
          st.customPartyMode = true;
          if (st.party < 6) st.party = 6;
        } else {
          st.customPartyMode = false;
          st.party = Number(partyAttr);
        }
        bumpIdleTimer();
        render();
        return;
      }
      if (stepAttr !== null) {
        const nextP = Math.max(1, Math.min(25, st.party + Number(stepAttr)));
        st.party = nextP;
        if (nextP >= 1 && nextP <= 5) st.customPartyMode = false;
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

  render();

  return () => {
    if (st.idleTimer) clearTimeout(st.idleTimer);
    if (st.receiptTimer) clearTimeout(st.receiptTimer);
  };
}
"""

_KIOSK_COMPONENT = st.components.v2.component(
    "bdgrill_waiting_kiosk",
    html=KIOSK_HTML,
    css=KIOSK_CSS,
    js=KIOSK_JS,
)


def mount_waiting_kiosk(
    *,
    store_title: str,
    store_sub: str,
    active_cnt: int,
    est_min: int,
    waiting_open: bool,
    close_msg: str,
    qr_b64: str,
    qr_url: str,
    receipt: dict | None = None,
    key: str = "waiting_kiosk_main",
):
    """가로모드 입구 터치 키오스크 CCv2 컴포넌트를 마운트하고 결과 객체를 반환합니다."""
    return _KIOSK_COMPONENT(
        key=key,
        data={
            "store_title": store_title,
            "store_sub": store_sub,
            "active_cnt": active_cnt,
            "est_min": est_min,
            "waiting_open": waiting_open,
            "close_msg": close_msg,
            "qr_b64": qr_b64,
            "qr_url": qr_url,
            "receipt": receipt,
        },
        width="stretch",
        on_submitted_change=lambda: None,
    )
