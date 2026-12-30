"""
================================================================================
[파일명] views/waiting_public.py
[역할] 손님이 보는 모든 모바일 화면 통합:
       1) 매장 입구 QR 접수 화면 (?waiting=분당그릴)
       2) 손님 문자(SMS) 링크 실시간 대기표 화면 (?waiting=분당그릴&ticket=W...)
[디자인 원칙]
  - bdgrill.kr 공식 브랜드 톤(한지 아이보리 #FAF8F4 · 먹색 #1C1A17 · 낙관 주홍 #A32920 · Noto Serif KR)
    및 공식 로고(logo-full.png / logo-seal.png) 100% 일치
  - 이모지·예상 대기시간 완전 배제, 따뜻하고 수긍되는 대기 안내 문구 적용
  - 방문 인원 2인 이상부터 선택 가능
================================================================================
"""

from __future__ import annotations

import html
from urllib.parse import unquote

import pandas as pd
import streamlit as st

from store_registry import (
    MASTER_DB_ID,
    get_default_store_settings,
    load_all_stores,
    load_store_settings,
)
from ui_styles import apply_base_theme
from waiting_utils import (
    ACTIVE_STATUSES,
    DEFAULT_WAIT_TIME_NOTICE,
    STATUS_CALLED,
    STATUS_CANCELLED,
    STATUS_NOSHOW,
    STATUS_SEATED,
    STATUS_WAITING,
    compute_recent_seating_signal,
    compute_ticket_position,
    elapsed_minutes_since,
    encode_ticket_url_token,
    enqueue_waiting_sms,
    extract_spreadsheet_id,
    format_perk_promise_notice,
    get_waiting_ticket_url,
    is_valid_mobile_digits,
    kst_now,
    kst_today_str,
    load_seal_logo_b64,
    load_waiting_public_bundle_fast,
    load_waiting_today,
    normalize_phone,
    parse_waiting_memo,
    register_waiting_entry,
    resolve_waiting_perk,
    update_waiting_status,
)

_LITE_POST_JS = """
const BOUND = new WeakSet();

function postToHost(msg) {
  if (!msg) return;
  try {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(msg, "*");
    }
    if (window.top && window.top !== window && window.top !== window.parent) {
      window.top.postMessage(msg, "*");
    }
  } catch (_) {}
}

export default function (component) {
  const { data, parentElement, setTriggerValue } = component;
  if (parentElement && !BOUND.has(parentElement)) {
    BOUND.add(parentElement);
    window.addEventListener("message", (ev) => {
      const d = ev && ev.data ? ev.data : null;
      if (d && d.type === "BDGRILL_DO_CANCEL" && d.wait_id) {
        setTriggerValue("cancel_req", {
          wait_id: String(d.wait_id),
          ts: Date.now(),
        });
      }
    });
    postToHost({ type: "BDGRILL_BRIDGE_READY", ts: Date.now() });
  }
  const payload = data ? data.payload : null;
  if (payload) {
    postToHost(payload);
  }
}
"""

def _get_lite_post_component():
    return st.components.v2.component(
        "bdgrill_lite_ticket_post_v2",
        html="<div></div>",
        css=":host { display:none; width:0; height:0; }",
        js=_LITE_POST_JS,
    )


def _resolve_store_fast() -> tuple[str, dict]:
    raw_param = str(st.query_params.get("waiting", "") or st.query_params.get("store", "")).strip()
    decoded = unquote(raw_param).strip() if raw_param else ""
    if not decoded or decoded in ("1", "true", "default", "분당그릴"):
        return "분당그릴", {"db_id": MASTER_DB_ID}
    all_stores_map = load_all_stores(include_inactive=True)
    for cand in (raw_param, decoded):
        if cand in all_stores_map:
            return cand, all_stores_map[cand]
    for s_nm, s_inf in all_stores_map.items():
        if s_inf.get("db_id") == MASTER_DB_ID:
            return s_nm, s_inf
    if all_stores_map:
        first_nm = next(iter(all_stores_map))
        return first_nm, all_stores_map[first_nm]
    return "분당그릴", {"db_id": MASTER_DB_ID}


# ==============================================================================
# [초경량 백그라운드 JSON 브릿지 모드]
# bdgrill.kr/waiting?ticket=... 단독 HTML 대기표 페이지의 백그라운드 데이터 동기화·취소 전용
# (로고·폰트·CSS·메뉴DB 렌더링을 전부 건너뛰고 순수 JSON postMessage만 전송)
# ==============================================================================
_is_lite_sync = str(st.query_params.get("lite_sync", "")).strip() == "1"
_is_lite_cancel = str(st.query_params.get("lite_cancel", "")).strip() == "1"
_is_lite_bridge = str(st.query_params.get("lite_bridge", "")).strip() == "1"

if _is_lite_bridge:
    # 공개 캐시 시트(0.3초 조회) 사용 중 손님의 '웨이팅 취소' 클릭을 0.5초 내 즉시 처리하기 위한 무폴링 대기 브릿지
    # (마운트 시 구글 시트 API 호출 0회 · 취소 신호 수신 시에만 단일 업데이트 실행)
    _b_store, _b_info = _resolve_store_fast()
    _b_db_id = str(_b_info.get("db_id") or MASTER_DB_ID).strip()
    _b_ticket = str(st.query_params.get("ticket", "") or "").split("~")[0].strip()

    _bridge_out = st.session_state.pop("_bridge_last_payload", None)
    _bridge_res = _get_lite_post_component()(
        data={"payload": _bridge_out},
        key=f"lite_bridge_{_b_ticket or 'idle'}",
        on_cancel_req_change=lambda: None,
    )
    _creq = getattr(_bridge_res, "cancel_req", None)
    if isinstance(_creq, dict) and _creq.get("wait_id") and _creq.get("ts"):
        _cts = str(_creq["ts"])
        if _cts != st.session_state.get("_last_bridge_cancel_ts"):
            st.session_state["_last_bridge_cancel_ts"] = _cts
            _cwid = str(_creq["wait_id"]).split("~")[0].strip()
            _fast_cfg = get_default_store_settings(_b_store)
            _upd_tk = update_waiting_status(
                _b_db_id,
                _cwid,
                STATUS_CANCELLED,
                sms_note="손님 직접 취소",
                app_cfg=_fast_cfg,
            )
            st.session_state["_bridge_last_payload"] = {
                "type": "BDGRILL_CANCEL_DONE",
                "wait_id": _cwid,
                "found": bool(_upd_tk is not None),
                "status": STATUS_CANCELLED,
                "server_time": kst_now().strftime("%H:%M:%S"),
            }
            st.rerun()
    st.stop()

if _is_lite_sync or _is_lite_cancel:
    _l_store, _l_info = _resolve_store_fast()
    _l_db_id = str(_l_info.get("db_id") or MASTER_DB_ID).strip()
    _l_raw_ticket = str(st.query_params.get("ticket", "") or "").split("~")[0].strip()
    _l_cancel_ts = str(st.query_params.get("ts", "") or "")

    if _is_lite_cancel and _l_raw_ticket:
        _done_key = f"_lite_cancelled_{_l_raw_ticket}_{_l_cancel_ts}"
        if not st.session_state.get(_done_key):
            _fast_cfg = get_default_store_settings(_l_store)
            _upd_tk = update_waiting_status(
                _l_db_id,
                _l_raw_ticket,
                STATUS_CANCELLED,
                sms_note="손님 직접 취소",
                app_cfg=_fast_cfg,
            )
            st.session_state[_done_key] = True
            _cancel_msg = {
                "type": "BDGRILL_CANCEL_DONE",
                "wait_id": _l_raw_ticket,
                "found": bool(_upd_tk is not None),
                "status": STATUS_CANCELLED,
                "server_time": kst_now().strftime("%H:%M:%S"),
            }
            _get_lite_post_component()(
                data={"payload": _cancel_msg},
                key=f"lite_cancel_done_{_l_raw_ticket}",
                on_cancel_req_change=lambda: None,
            )
            st.stop()

    @st.fragment(run_every="15s")
    def _run_lite_sync_fragment():
        now_dt = kst_now()
        tdy = now_dt.strftime("%Y-%m-%d")
        try:
            _l_cfg, df_tdy = load_waiting_public_bundle_fast(_l_db_id, _l_store, tdy)
        except Exception:
            return
        tk, ahead, total_act = compute_ticket_position(df_tdy, _l_raw_ticket)
        tk_payload = None
        if tk is not None:
            p_short, _ = parse_waiting_memo(str(tk.get("비고", "") or ""))
            tk_payload = {
                "wait_num": int(tk.get("대기번호", 0) or 0),
                "name": str(tk.get("성함", "") or "").strip(),
                "party_size": int(tk.get("인원수", 2) or 2),
                "baby_chair": str(tk.get("유아의자", "N")).strip().upper() == "Y",
                "status": str(tk.get("상태", STATUS_WAITING)).strip(),
                "reg_time": str(tk.get("등록시각", ""))[:5],
                "call_time": str(tk.get("호출시각", ""))[:5],
                "waited_min": elapsed_minutes_since(tdy, str(tk.get("등록시각", "")), now_dt),
                "perk_short": p_short,
                "perk_promise": format_perk_promise_notice(p_short) if p_short else "",
            }
        sync_msg = {
            "type": "BDGRILL_TICKET_SYNC",
            "wait_id": _l_raw_ticket,
            "found": bool(tk is not None),
            "store_title": str(_l_cfg.get("store_title") or _l_store).strip(),
            "store_phone": str(_l_cfg.get("store_phone") or "031-713-0342").strip(),
            "wait_notice": str(_l_cfg.get("waiting_time_notice") or DEFAULT_WAIT_TIME_NOTICE).strip(),
            "mirror_id": extract_spreadsheet_id(_l_cfg.get("waiting_public_mirror_id", "")),
            "teams_ahead": int(ahead),
            "total_active": int(total_act),
            "flow_signal": compute_recent_seating_signal(df_tdy, tdy, now_dt),
            "server_time": now_dt.strftime("%H:%M:%S"),
            "ticket": tk_payload,
            "nonce": f"{now_dt.timestamp()}",
        }
        _get_lite_post_component()(data={"payload": sync_msg}, key=f"lite_post_{_l_raw_ticket}")

    _run_lite_sync_fragment()
    st.stop()

apply_base_theme(max_width=480)
st.markdown(
    """
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link href="https://fonts.googleapis.com/css2?family=Noto+Serif+KR:wght@600;700&display=swap" rel="stylesheet" media="print" onload="this.media='all'" />
    <style>
        :root {
            --bg: #FAF8F4;
            --bg-warm: #F2EEE6;
            --surface: #FFFFFF;
            --ink: #1C1A17;
            --ink-soft: #4A453E;
            --muted: #7A7369;
            --line: #E4DDD2;
            --line-strong: #CFC5B6;
            --seal: #A32920;
            --serif: 'Noto Serif KR', Georgia, serif;
            --sans: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', sans-serif;
        }
        html, body, [data-testid="stAppViewContainer"], [data-testid="stApp"] {
            background-color: #FAF8F4 !important;
            color: #1C1A17 !important;
        }
        [data-testid="stSidebar"], [data-testid="collapsedControl"],
        header[data-testid="stHeader"], footer,
        [data-testid="stToolbar"], [data-testid="stDecoration"],
        [data-testid="stStatusWidget"], [data-testid="stBottom"],
        [class*="viewerBadge"], [class*="stAppDeployButton"],
        [class*="embeddedAppMetaInfoBar"] { display: none !important; }
        .block-container, div[data-testid="stMainBlockContainer"] {
            padding-top: 0.72rem !important;
            padding-bottom: 1.25rem !important;
            padding-left: 0.95rem !important;
            padding-right: 0.95rem !important;
            max-width: 460px !important;
        }

        /* 브랜드 헤더 (이중선 제거 · 한 화면 컴팩트 가로 배치) */
        .bg-pub-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            padding-bottom: 0.25rem;
            margin-bottom: 0.45rem;
        }
        .bg-pub-brand-bar {
            display: inline-flex;
            align-items: center;
            gap: 8px;
        }
        .bg-pub-seal {
            width: 32px;
            height: 32px;
            object-fit: contain;
            flex-shrink: 0;
        }
        .bg-pub-brand-nm {
            font-family: var(--serif);
            font-size: 1.26rem;
            font-weight: 700;
            color: #1C1A17;
            letter-spacing: 0.02em;
        }
        .bg-pub-sub {
            font-size: 0.72rem;
            color: #7A7369;
            letter-spacing: 0.02em;
            font-weight: 700;
            text-align: right;
        }

        /* 대기 현황 카드 (단일 상단 먹색 라인 · 슬림 구성) */
        .bg-pub-ledger {
            background: #FFFFFF;
            border: 1px solid #C8BEB0;
            border-top: 2.5px solid #1C1A17;
            padding: 0.72rem 0.85rem;
            margin-bottom: 0.65rem;
            box-shadow: 0 3px 10px rgba(28, 26, 23, 0.04);
        }
        .bg-pub-ledger-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: #FAF7F2;
            border: 1px solid #E2D9CB;
            padding: 0.48rem 0.75rem;
            margin-bottom: 0.48rem;
        }
        .bg-pub-k {
            font-size: 0.9rem;
            font-weight: 800;
            color: #1C1A17;
        }
        .bg-pub-cnt {
            font-family: var(--serif);
            font-size: 1.55rem;
            font-weight: 700;
            color: #A32920;
            line-height: 1;
        }
        .bg-pub-cnt.zero {
            color: #1C1A17;
        }
        .bg-pub-cnt span {
            font-family: var(--sans);
            font-size: 0.88rem;
            font-weight: 800;
            color: #1C1A17;
            margin-left: 3px;
        }
        .bg-pub-notice-box {
            background: #FAF8F4;
            border: 1px solid #E4DDD2;
            border-left: 3.5px solid #A32920;
            padding: 0.5rem 0.72rem;
            text-align: left;
        }
        .bg-pub-notice {
            font-size: 0.8rem;
            color: #1C1A17;
            line-height: 1.46;
            font-weight: 500;
        }
        .bg-pub-notice strong {
            font-weight: 800;
            color: #1C1A17;
            background: linear-gradient(transparent 62%, #F3DFDC 62%);
        }

        /* 대기표(SMS 링크 화면) 에디토리얼 슬립 */
        .bg-slip {
            background: #FFFFFF;
            border: 1px solid #CFC5B6;
            border-top: 2.5px solid #1C1A17;
            padding: 1.65rem 1.35rem 1.4rem 1.35rem;
            text-align: center;
            margin-bottom: 0.95rem;
        }
        .bg-slip-called {
            border-color: #A32920;
            border-top: 3px solid #A32920;
            background: #FFFDFC;
        }
        .bg-slip-kicker {
            font-size: 0.73rem;
            font-weight: 700;
            letter-spacing: 0.16em;
            color: #A32920;
            text-transform: uppercase;
        }
        .bg-slip-kicker-muted {
            color: #7A7369;
        }
        .bg-slip-num {
            font-family: var(--serif);
            font-size: 3.25rem;
            font-weight: 700;
            color: #1C1A17;
            line-height: 1.1;
            margin: 0.55rem 0 0.35rem 0;
            font-variant-numeric: tabular-nums;
        }
        .bg-slip-num small {
            font-size: 1.25rem;
            font-weight: 600;
            margin-left: 3px;
        }
        .bg-slip-guest {
            font-size: 0.96rem;
            font-weight: 700;
            color: #1C1A17;
            margin-bottom: 1rem;
        }
        .bg-slip-hero {
            font-family: var(--serif);
            font-size: 2.2rem;
            font-weight: 700;
            color: #A32920;
            line-height: 1.22;
            margin: 0.65rem 0 0.55rem 0;
            letter-spacing: -0.02em;
        }
        .bg-slip-call-pill {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            background: #F4EFE7;
            border: 1px solid #CFC5B6;
            padding: 0.36rem 0.85rem;
            font-size: 0.88rem;
            font-weight: 700;
            color: #1C1A17;
            margin-bottom: 0.85rem;
        }
        .bg-slip-call-pill b {
            font-family: var(--serif);
            font-size: 1rem;
            color: #1C1A17;
        }
        .bg-flow-bar {
            display: flex;
            align-items: center;
            gap: 7px;
            background: #F6F8F5;
            border: 1px solid #D3DEC9;
            padding: 0.46rem 0.72rem;
            margin-bottom: 0.55rem;
            text-align: left;
            font-size: 0.78rem;
            font-weight: 700;
            color: #2B4C25;
            line-height: 1.38;
        }
        .bg-flow-dot {
            width: 7px;
            height: 7px;
            border-radius: 50%;
            background: #2E7D32;
            flex-shrink: 0;
        }
        .bg-perk-banner {
            background: #FDF7EC;
            border: 1px solid #E2CCA5;
            border-left: 3.5px solid #9A6414;
            padding: 0.48rem 0.72rem;
            margin-bottom: 0.48rem;
            text-align: left;
            font-size: 0.79rem;
            font-weight: 700;
            color: #5C3B09;
            line-height: 1.42;
        }
        .bg-perk-banner b {
            color: #8A4F08;
            font-weight: 800;
        }
        .bg-menu-cat {
            font-family: var(--serif);
            font-size: 0.9rem;
            font-weight: 700;
            color: #A32920;
            border-bottom: 1px solid #E4DDD2;
            padding-bottom: 4px;
            margin: 0.65rem 0 0.35rem 0;
        }
        .bg-menu-cat:first-child {
            margin-top: 0.1rem;
        }
        .bg-menu-item {
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            gap: 8px;
            padding: 4px 0;
            border-bottom: 1px dotted #EAE3D7;
            font-size: 0.83rem;
        }
        .bg-menu-item:last-child {
            border-bottom: none;
        }
        .bg-menu-nm {
            font-weight: 700;
            color: #1C1A17;
        }
        .bg-menu-wt {
            font-size: 0.74rem;
            font-weight: 500;
            color: #7A7369;
            margin-left: 4px;
        }
        .bg-menu-pr {
            font-weight: 700;
            color: #1C1A17;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }
        .bg-menu-link {
            display: block;
            text-align: center;
            margin-top: 0.75rem;
            padding: 0.52rem 0.75rem;
            background: #FAF8F4;
            border: 1px solid #CFC5B6;
            color: #1C1A17 !important;
            text-decoration: none !important;
            font-size: 0.8rem;
            font-weight: 700;
        }
        .bg-call-box {
            background: #A32920;
            color: #FFFFFF;
            padding: 1.05rem 1rem;
            margin: 0.6rem 0 0.95rem 0;
            text-align: center;
        }
        .bg-call-title {
            font-family: var(--serif);
            font-size: 1.15rem;
            font-weight: 700;
            margin-bottom: 4px;
        }
        .bg-call-sub {
            font-size: 0.84rem;
            color: #FCE8E6;
            line-height: 1.45;
        }
        .bg-slip-foot {
            font-size: 0.8rem;
            color: #4A453E;
            line-height: 1.58;
            text-align: left;
        }
        .bg-slip-meta {
            font-size: 0.76rem;
            color: #7A7369;
            margin-top: 0.75rem;
            padding-top: 0.65rem;
            border-top: 1px dashed #E4DDD2;
        }
        .bg-quiet-note {
            font-size: 0.76rem;
            color: #7A7369;
            line-height: 1.55;
            text-align: center;
            margin-top: 0.75rem;
        }

        /* Streamlit 위젯 톤 정돈 (bdgrill.kr 스타일) */
        div[data-testid="stVerticalBlockBorderWrapper"] {
            border-radius: 3px !important;
            border-color: #CFC5B6 !important;
            background-color: #FFFFFF !important;
            box-shadow: none !important;
        }
        [data-testid="stWidgetLabel"] p {
            color: #1C1A17 !important;
            font-weight: 600 !important;
            font-size: 0.86rem !important;
        }
        div[data-baseweb="input"] > div {
            border-radius: 3px !important;
            border-color: #CFC5B6 !important;
            background-color: #FAF8F4 !important;
        }
        div[data-baseweb="input"] input {
            color: #1C1A17 !important;
        }
        .stButton > button,
        .stFormSubmitButton > button {
            border-radius: 3px !important;
            font-weight: 700 !important;
            min-height: 2.75rem !important;
        }
        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"] {
            background-color: #A32920 !important;
            border-color: #A32920 !important;
            color: #FFFFFF !important;
        }
        .stButton > button[kind="secondary"] {
            background-color: #FFFFFF !important;
            border-color: #CFC5B6 !important;
            color: #1C1A17 !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


store_name, store_info = _resolve_store_fast()
db_id = str(store_info.get("db_id") or MASTER_DB_ID).strip()
today_str = kst_today_str()
ticket_param = str(st.query_params.get("ticket", "") or "").split("~")[0].strip()

try:
    app_cfg, df_today_init = load_waiting_public_bundle_fast(db_id, store_name, today_str)
except Exception:
    app_cfg = load_store_settings(db_id, store_name)
    df_today_init = pd.DataFrame()

store_title = str(app_cfg.get("store_title") or store_name).strip()
store_phone = str(app_cfg.get("store_phone") or "031-713-0342").strip()
from_phone = str(app_cfg.get("solapi_sender_phone") or "").strip()
waiting_open = str(app_cfg.get("waiting_open", "TRUE")).strip().upper() != "FALSE"
waiting_sms_enabled = str(app_cfg.get("waiting_sms_enabled", "TRUE")).strip().upper() != "FALSE"
wait_notice = str(app_cfg.get("waiting_time_notice") or DEFAULT_WAIT_TIME_NOTICE).strip()
_, active_perk_short, active_perk_notice = resolve_waiting_perk(app_cfg)

logo_seal_b64 = load_seal_logo_b64()

_pending_standalone_tok = st.session_state.pop("_switch_standalone_tok", "")
if _pending_standalone_tok:
    _get_lite_post_component()(
        data={
            "payload": {
                "type": "BDGRILL_SWITCH_TO_STANDALONE",
                "ticket_token": _pending_standalone_tok,
            }
        },
        key="switch_standalone_post",
    )


def _format_wait_notice_html(raw: str) -> str:
    h = html.escape(str(raw or DEFAULT_WAIT_TIME_NOTICE).strip())
    for phrase in (
        "예상 대기시간 안내가 어렵습니다.",
        "정확한 예상 대기시간은 안내드리지 못하고 있습니다.",
        "가장 먼저 카카오톡(문자)으로 모시겠습니다.",
        "가장 먼저 문자로 모시겠습니다.",
    ):
        if phrase in h:
            h = h.replace(phrase, f"<strong>{phrase}</strong>")
    h = h.replace("</strong> 자리가", "</strong><br/>자리가")
    return h


def _md_html(raw_html: str) -> None:
    """빈 줄 + 4칸 들여쓰기로 인한 CommonMark 코드블록 오인 방지."""
    compact = "\n".join(line.strip() for line in raw_html.splitlines() if line.strip())
    st.markdown(compact, unsafe_allow_html=True)


def _render_compact_brand_header(use_full_logo: bool = False):
    s_esc = html.escape(store_title)
    seal_tag = (
        f'<img class="bg-pub-seal" src="data:image/png;base64,{logo_seal_b64}" alt="{s_esc}" />'
        if logo_seal_b64
        else ""
    )
    sub_txt = "공식 한돈인증점 · 참숯 숙성구이" if use_full_logo else "실시간 대기 안내"
    _md_html(
        f"""
        <div class="bg-pub-head">
            <div class="bg-pub-brand-bar">{seal_tag}<span class="bg-pub-brand-nm">{s_esc}</span></div>
            <div class="bg-pub-sub">{sub_txt}</div>
        </div>
        """
    )


@st.fragment(run_every="15s")
def render_live_ticket_view(wait_id: str):
    today_str = kst_today_str()
    _render_compact_brand_header(use_full_logo=False)

    try:
        df_today = load_waiting_today(db_id, today_str)
    except Exception as e:
        st.error(f"대기 정보를 불러오는 중 오류가 발생했습니다: {e}")
        return

    ticket, teams_ahead, total_active = compute_ticket_position(df_today, wait_id)
    now_hm = kst_now().strftime("%H:%M:%S")

    if ticket is None:
        _md_html(
            """
            <div class="bg-slip">
                <div class="bg-slip-kicker bg-slip-kicker-muted">TICKET EXPIRED</div>
                <div style="font-family:var(--serif);font-size:1.25rem;font-weight:700;margin:14px 0 8px 0;">
                    오늘 접수된 대기 내역을 찾을 수 없습니다
                </div>
                <div style="font-size:0.84rem;color:#7A7369;line-height:1.55;">
                    전일 대기표는 영업 종료 후 개인정보 보호를 위해 자동 파기됩니다.
                </div>
            </div>
            """
        )
        if st.button("새로 웨이팅 등록하기", type="primary", width="stretch"):
            st.query_params.pop("ticket", None)
            st.rerun()
        return

    status = str(ticket.get("상태", STATUS_WAITING)).strip()
    num = int(ticket.get("대기번호", 0) or 0)
    name = html.escape(str(ticket.get("성함", "")).strip())
    party = int(ticket.get("인원수", 2) or 2)
    baby = str(ticket.get("유아의자", "N")).strip().upper() == "Y"
    reg_t = html.escape(str(ticket.get("등록시각", ""))[:5])
    call_t = html.escape(str(ticket.get("호출시각", ""))[:5])
    waited_min = elapsed_minutes_since(today_str, str(ticket.get("등록시각", "")))
    baby_txt = " · 아기의자 요청" if baby else ""
    promised_short, _ = parse_waiting_memo(str(ticket.get("비고", "") or ""))
    promised_notice = format_perk_promise_notice(promised_short) if promised_short else ""
    perk_box_html = (
        f'<div class="bg-perk-banner"><b>웨이팅 감사 약속</b> · {html.escape(promised_notice)}</div>'
        if promised_notice
        else ""
    )

    if status == STATUS_CALLED:
        _md_html(
            f"""
            <div class="bg-slip bg-slip-called">
                <div class="bg-slip-kicker">NOW CALLING · 입장 안내</div>
                <div class="bg-slip-num">{num:02d}<small>번</small></div>
                <div class="bg-slip-guest">호출번호 {num:02d}번 · {name} ({party}명{baby_txt})</div>
                <div class="bg-call-box">
                    <div class="bg-call-title">지금 입장 순서가 되었습니다</div>
                    <div class="bg-call-sub">5분 이내에 매장 카운터로 와주시기 바랍니다.</div>
                </div>
                {perk_box_html}
                <div class="bg-slip-meta">
                    호출 시각 {call_t or now_hm[:5]} · 매장 문의 <a href="tel:{html.escape(store_phone)}" target="_top" style="color:#1C1A17;font-weight:700;">{html.escape(store_phone)}</a>
                </div>
            </div>
            """
        )
    elif status == STATUS_WAITING:
        hero_label = "바로 다음 순서입니다" if teams_ahead == 0 else f"내 앞 대기 {teams_ahead}팀"
        notice_rich = _format_wait_notice_html(wait_notice)
        flow_signal = html.escape(compute_recent_seating_signal(df_today, today_str, kst_now()))
        _md_html(
            f"""
            <div class="bg-slip">
                <div class="bg-slip-kicker">WAITING · 대기 접수됨</div>
                <div class="bg-slip-hero">{hero_label}</div>
                <div class="bg-slip-call-pill">
                    <span>호출번호 <b>{num:02d}번</b></span>
                    <span style="color:#CFC5B6;">|</span>
                    <span>{name} ({party}명{baby_txt})</span>
                </div>
                {perk_box_html}
                <div class="bg-flow-bar">
                    <span class="bg-flow-dot"></span>
                    <span>{flow_signal}</span>
                </div>
                <div class="bg-pub-notice-box">
                    <div class="bg-pub-notice">{notice_rich}</div>
                </div>
                <div class="bg-slip-meta">
                    접수 {reg_t} ({waited_min}분 경과) · 현재 전체 대기 {total_active}팀
                </div>
            </div>
            """
        )
    elif status == STATUS_SEATED:
        _md_html(
            f"""
            <div class="bg-slip">
                <div class="bg-slip-kicker bg-slip-kicker-muted">SEATED · 입장 완료</div>
                <div class="bg-slip-call-pill" style="margin-top:0.6rem;"><span>호출번호 <b>{num:02d}번</b> · {name} ({party}명)</span></div>
                <div style="font-size:0.88rem;color:#4A453E;line-height:1.6;">
                    입장이 완료되었습니다.<br/>분당그릴에서 따뜻하고 편안한 식사 시간 되시기 바랍니다.
                </div>
            </div>
            """
        )
    else:
        lbl = "미입장(노쇼)으로 대기가 종료되었습니다" if status == STATUS_NOSHOW else "웨이팅이 취소되었습니다"
        _md_html(
            f"""
            <div class="bg-slip">
                <div class="bg-slip-kicker bg-slip-kicker-muted">CLOSED · 대기 종료</div>
                <div class="bg-slip-call-pill" style="margin-top:0.6rem;"><span>호출번호 <b>{num:02d}번</b> · {name} ({party}명)</span></div>
                <div style="font-size:0.86rem;color:#7A7369;">{lbl}</div>
            </div>
            """
        )

    if status in ACTIVE_STATUSES:
        c1, c2 = st.columns(2)
        with c1:
            if st.button("현황 새로고침", width="stretch", key="pub_wait_refresh"):
                load_waiting_today.clear()
                st.rerun()
        with c2:
            if st.button("웨이팅 취소", width="stretch", key="pub_wait_cancel_ask"):
                st.session_state["_pub_confirm_cancel"] = True

        if st.session_state.get("_pub_confirm_cancel"):
            with st.container(border=True):
                st.markdown(
                    '<div style="font-size:0.88rem;font-weight:700;color:#1C1A17;margin-bottom:8px;">'
                    "웨이팅을 취소하시겠습니까? 취소 후에는 처음부터 다시 등록하셔야 합니다.</div>",
                    unsafe_allow_html=True,
                )
                cc1, cc2 = st.columns(2)
                with cc1:
                    if st.button("네, 취소합니다", type="primary", width="stretch", key="pub_wait_cancel_yes"):
                        update_waiting_status(
                            db_id,
                            wait_id,
                            STATUS_CANCELLED,
                            sms_note="손님 직접 취소",
                            app_cfg=app_cfg,
                        )
                        st.session_state.pop("_pub_confirm_cancel", None)
                        st.rerun()
                with cc2:
                    if st.button("대기 유지", width="stretch", key="pub_wait_cancel_no"):
                        st.session_state.pop("_pub_confirm_cancel", None)
                        st.rerun()
        st.markdown(
            f'<div class="bg-quiet-note">15초마다 자동으로 갱신됩니다 (최근 확인 {now_hm})<br/>'
            f"호출 알림 수신 후 5분 내 미입장 시 다음 순서로 넘어갈 수 있습니다.</div>",
            unsafe_allow_html=True,
        )
    else:
        if st.button("새로 웨이팅 등록하기", type="primary", width="stretch", key="pub_wait_rereg"):
            st.query_params.pop("ticket", None)
            st.rerun()


def render_inline_menu_preview():
    """대기표 하단(15초 자동갱신 영역 바깥)에 열림 상태가 유지되는 분당그릴 차림표 미리보기를 렌더링합니다."""
    from menu_utils import get_default_menu_history_df, load_menu_history

    with st.expander("기다리시는 동안 차림표 · 대표 메뉴 미리보기", expanded=False):
        try:
            df_m = load_menu_history(db_id)
            act_m = df_m[df_m["현재적용"] == True].copy() if not df_m.empty else pd.DataFrame()
        except Exception:
            act_m = pd.DataFrame()
        if act_m.empty:
            df_m = get_default_menu_history_df()
            act_m = df_m[df_m["현재적용"].astype(str).str.upper() == "TRUE"].copy()

        cat_groups = [
            ("세트", "대표 세트 (2~3인 추천)"),
            ("구이", "한돈 참숯 숙성구이"),
            ("더하기", "곁들임 식사 · 별미"),
        ]
        blocks = []
        for cat_key, cat_title in cat_groups:
            sub = act_m[act_m["카테고리"] == cat_key]
            if sub.empty:
                continue
            blocks.append(f'<div class="bg-menu-cat">{html.escape(cat_title)}</div>')
            for _, mr in sub.iterrows():
                m_nm = html.escape(str(mr.get("메뉴명", "")).strip())
                w_g = int(mr.get("중량g", 0) or 0)
                pr = int(mr.get("판매가", 0) or 0)
                if not m_nm or pr <= 0:
                    continue
                wt_html = f'<span class="bg-menu-wt">({w_g}g)</span>' if w_g > 0 else ""
                blocks.append(
                    f'<div class="bg-menu-item">'
                    f'<span><span class="bg-menu-nm">{m_nm}</span>{wt_html}</span>'
                    f'<span class="bg-menu-pr">{pr:,}원</span>'
                    f"</div>"
                )
        blocks.append(
            '<a class="bg-menu-link" href="https://bdgrill.kr/#menu" target="_blank" rel="noopener">'
            "공식 홈페이지 사진 · 숙성 이야기 보기 ↗</a>"
        )
        _md_html("".join(blocks))


# ==============================================================================
# 분기 1: 문자 링크(?ticket=...) 또는 접수 직후 -> 실시간 대기표 화면 + 차림표 미리보기
# ==============================================================================
if ticket_param:
    render_live_ticket_view(ticket_param)
    render_inline_menu_preview()
    st.stop()


# ==============================================================================
# 분기 2: 입구 QR 신규 웨이팅 접수 화면 (2인 이상)
# ==============================================================================
_get_lite_post_component()(data={"payload": {"type": "BDGRILL_QR_READY"}}, key="qr_ready_post")
_render_compact_brand_header(use_full_logo=True)

active_cnt = int(df_today_init["상태"].isin(ACTIVE_STATUSES).sum()) if not df_today_init.empty else 0

if not waiting_open:
    close_msg = html.escape(
        str(
            app_cfg.get("waiting_close_msg")
            or "현재 현장 웨이팅 접수가 마감되었습니다. 입장 가능 여부는 매장 직원에게 문의해 주세요."
        ).strip()
    )
    _md_html(
        f"""
        <div class="bg-slip">
            <div class="bg-slip-kicker">WAITING CLOSED</div>
            <div style="font-family:var(--serif);font-size:1.28rem;font-weight:700;margin:14px 0 8px 0;">
                현장 웨이팅 접수가 마감되었습니다
            </div>
            <div style="font-size:0.86rem;color:#4A453E;line-height:1.6;">{close_msg}</div>
            <div class="bg-slip-meta">매장 문의: <a href="tel:{html.escape(store_phone)}" target="_top" style="color:#1C1A17;font-weight:700;">{html.escape(store_phone)}</a></div>
        </div>
        """
    )
    st.stop()

active_perk_banner_html = (
    f'<div class="bg-perk-banner"><b>웨이팅 감사 안내</b> · {html.escape(active_perk_notice)}</div>'
    if active_perk_notice
    else ""
)

_md_html(
    f"""
    <div class="bg-pub-ledger">
        <div class="bg-pub-ledger-top">
            <span class="bg-pub-k">현재 대기 팀</span>
            <span class="bg-pub-cnt {'zero' if active_cnt == 0 else ''}">{active_cnt}<span>팀</span></span>
        </div>
        {active_perk_banner_html}
        <div class="bg-pub-notice-box">
            <div class="bg-pub-notice">{_format_wait_notice_html(wait_notice)}</div>
        </div>
    </div>
    """
)

with st.container(border=True):
    st.markdown(
        '<div style="font-family:var(--serif);font-size:1.02rem;font-weight:700;color:#1C1A17;margin-bottom:2px;">웨이팅 등록</div>',
        unsafe_allow_html=True,
    )
    party_choice = st.segmented_control(
        "방문 인원 (선택 필수)",
        options=["2명", "3명", "4명", "5명", "6명", "7명 이상"],
        default=None,
        key="pub_wait_party_seg",
        width="stretch",
    )
    party_num: int | None = None
    if party_choice == "7명 이상":
        party_num = int(
            st.number_input("방문 인원수 (7명 이상)", min_value=7, max_value=30, value=7, step=1, key="pub_wait_party_extra")
        )
    elif party_choice:
        party_num = max(2, int(party_choice.replace("명", "")))

    with st.form("pub_waiting_form", border=False):
        in_phone = st.text_input(
            "휴대폰 번호 (카카오 알림톡 · 문자 호출)",
            placeholder="숫자만 입력 (01012345678 또는 뒷 8자리)",
            max_chars=20,
        )
        in_baby = st.checkbox("아기의자가 필요합니다", value=False)
        in_agree = st.checkbox(
            "[필수] 호출 알림 발송용 연락처 수집·이용 동의 (영업 종료 후 자동 파기)",
            value=False,
        )
        btn_label = f"웨이팅 등록하기 ({party_num}명)" if party_num else "방문 인원을 먼저 선택해 주세요"
        submitted = st.form_submit_button(btn_label, type="primary", width="stretch")

    if submitted:
        digits, _ = normalize_phone(in_phone)
        if not party_num:
            st.error("상단에서 방문 인원을 먼저 선택해 주세요.")
        elif not is_valid_mobile_digits(digits):
            st.error("휴대폰 번호(010-XXXX-XXXX 또는 뒷 8자리)를 정확히 입력해 주세요.")
        elif not in_agree:
            st.error("개인정보 수집·이용 동의에 체크해 주세요.")
        else:
            guest_label = f"{digits[-4:]}님"
            with st.spinner("웨이팅을 등록하고 있습니다..."):
                ticket, is_existing, teams_ahead, total_active = register_waiting_entry(
                    db_id=db_id,
                    name=guest_label,
                    party_size=max(2, party_num),
                    phone=digits,
                    baby_chair=in_baby,
                    memo="",
                    source="QR",
                    app_cfg=app_cfg,
                )
                tok = encode_ticket_url_token(
                    ticket["대기ID"],
                    ticket=ticket,
                    teams_ahead=teams_ahead,
                    app_cfg=app_cfg,
                )
                if not is_existing and waiting_sms_enabled:
                    t_url = get_waiting_ticket_url(
                        store_name,
                        ticket["대기ID"],
                        app_cfg,
                        ticket=ticket,
                        teams_ahead=teams_ahead,
                    )
                    enqueue_waiting_sms(
                        db_id=db_id,
                        store_name=store_title,
                        event_type="registered",
                        ticket=ticket,
                        teams_ahead=teams_ahead,
                        total_active=total_active,
                        store_phone=store_phone,
                        from_phone=from_phone,
                        ticket_url=t_url,
                        notify_ops_room=True,
                        app_cfg=app_cfg,
                    )
            st.session_state["_switch_standalone_tok"] = tok
            st.query_params["ticket"] = ticket["대기ID"]
            st.rerun()

st.markdown(
    f'<div class="bg-quiet-note">'
    f"이미 등록하신 번호로 다시 입력하시면 기존 대기표로 바로 연결됩니다.<br/>"
    f"호출 알림 수신 후 5분 내 미입장 시 다음 순서로 넘어갈 수 있습니다. ({html.escape(store_phone)})"
    f"</div>",
    unsafe_allow_html=True,
)
