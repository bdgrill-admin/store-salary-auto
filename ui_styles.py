"""
================================================================================
[파일명] ui_styles.py
[역할] 전 페이지 공용 반응형 CSS 및 기능별 컬러 구분 UI 컴포넌트 모듈
[주요 기능]
  1. 모바일·태블릿·반화면·와이드 PC 대응 반응형 레이아웃 (컬럼 찌그러짐·세로 줄바꿈 방지)
  2. 기능별 컬러 코딩 섹션 헤더 (emerald / blue / amber / indigo / rose / slate)
  3. 시인성 높은 알약형(Pill) 탭, 카드형 컨테이너, 한글 단어 단위 줄바꿈(keep-all) 적용
================================================================================
"""

import re
import textwrap
import streamlit as st


# ==============================================================================
# 전 페이지 공용 숫자 전용 입력 자동 포맷터 (백엔드 보정 + 프론트 실시간 타이핑 변환)
# ==============================================================================
def format_kr_phone(raw: str) -> str:
    """
    숫자만 입력해도 휴대폰(010), 지역번호(02·031 등), 대표번호(1544 등), 안심번호(050x),
    뒷 8자리 축약입력(49339079 -> 010-4933-9079)을 표준 하이픈(-) 형식으로 변환합니다.
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    d = re.sub(r"\D", "", s)
    if not d:
        return ""
    if d.startswith("02"):
        d = d[:10]
        if len(d) <= 2:
            return d
        if len(d) <= 5:
            return f"{d[:2]}-{d[2:]}"
        if len(d) <= 9:
            return f"{d[:2]}-{d[2:5]}-{d[5:]}"
        return f"{d[:2]}-{d[2:6]}-{d[6:10]}"
    if re.match(r"^1[568]\d{2}", d) and len(d) <= 8:
        return d if len(d) <= 4 else f"{d[:4]}-{d[4:8]}"
    if d.startswith("050"):
        d = d[:12]
        if len(d) <= 4:
            return d
        if len(d) <= 8:
            return f"{d[:4]}-{d[4:]}"
        return f"{d[:4]}-{d[4:8]}-{d[8:12]}"
    if len(d) == 8 and not d.startswith("0"):
        return f"010-{d[:4]}-{d[4:]}"
    if d.startswith("010"):
        d = d[:11]
        if len(d) <= 3:
            return d
        if len(d) <= 7:
            return f"{d[:3]}-{d[3:]}"
        return f"{d[:3]}-{d[3:7]}-{d[7:11]}"
    if d.startswith("0"):
        d = d[:11]
        if len(d) <= 3:
            return d
        if len(d) <= 6:
            return f"{d[:3]}-{d[3:]}"
        if len(d) <= 10:
            return f"{d[:3]}-{d[3:6]}-{d[6:10]}"
        return f"{d[:3]}-{d[3:7]}-{d[7:11]}"
    return s


def format_kr_rrn(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    d = re.sub(r"\D", "", s)[:13]
    if not d:
        return ""
    return d if len(d) <= 6 else f"{d[:6]}-{d[6:13]}"


def format_iso_date8(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    d = re.sub(r"\D", "", s)
    if len(d) == 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return s


def format_hhmm4(raw: str) -> str:
    """'1700' -> '17:00', '1630~2130' -> '16:30~21:30' 자동 변환 (빈칸·한글 키워드는 보존)."""
    s = str(raw or "").strip()
    if not s:
        return ""
    if "~" in s:
        parts = [p.strip() for p in s.split("~", 1)]
        return f"{format_hhmm4(parts[0])}~{format_hhmm4(parts[1])}"
    if re.fullmatch(r"\d{3,4}", s):
        s_pad = s.zfill(4)
        return f"{s_pad[:2]}:{s_pad[2:4]}"
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if m:
        return f"{int(m.group(1)):02d}:{m.group(2)}"
    return s


def clean_account_digits(raw: str) -> str:
    """계좌번호는 은행별 하이픈 위치 오인을 막고 대량이체 호환을 위해 숫자만 남깁니다."""
    s = str(raw or "").strip()
    if not s:
        return ""
    d = re.sub(r"\D", "", s)
    return d if d else s


_AUTO_FMT_JS = """
const EXCLUDE_RE = /(검색|이메일|주소|메모|사유|공지|안내 문구|텔레그램|토픽|시트 ID|폴더 ID|템플릿|pfId|보안키|URL|성명|이름|실근무자|담당자|업체명|표시명|브랜치|저장소|PIN|비밀번호)/i;

function detectRule(el) {
  if (!el || el.tagName !== "INPUT") return "";
  const t = (el.getAttribute("type") || "text").toLowerCase();
  if (t !== "text" && t !== "tel") return "";
  if (el.readOnly || el.disabled) return "";
  if (!el.closest('[data-testid="stTextInput"]')) return "";

  const wrap = el.closest('[data-testid="stTextInput"]');
  const lblEl = wrap ? wrap.querySelector('[data-testid="stWidgetLabel"]') : null;
  const aria = (el.getAttribute("aria-label") || "").trim();
  const lbl = ((lblEl ? lblEl.textContent : "") || "").trim();
  const meta = `${aria} ${lbl}`.trim();
  if (!meta) return "";

  if (meta.includes("뒤 4자리")) return "LAST4";
  if (meta.includes("주민등록번호")) return "RRN";
  if (meta.includes("계좌번호") && !meta.includes("검색")) return "ACCT";

  if (EXCLUDE_RE.test(meta)) return "";

  if (/(전화번호|휴대폰|연락처|수신번호|발신번호)/.test(meta)) return "PHONE";
  if (/(보건증 만료일|입사일자|퇴사일자|친권자 생년월일)/.test(meta)) return "DATE8";
  if (/(소정근로 시작시간|소정근로 종료시간|영업 시작|영업 종료|브레이크 시작|브레이크 종료|요일 직접입력)/.test(meta)) {
    return "TIME4";
  }
  return "";
}

function fmtPhoneDigits(d) {
  if (!d) return "";
  if (d.startsWith("02")) {
    const s = d.slice(0, 10);
    if (s.length <= 2) return s;
    if (s.length <= 5) return `${s.slice(0, 2)}-${s.slice(2)}`;
    if (s.length <= 9) return `${s.slice(0, 2)}-${s.slice(2, 5)}-${s.slice(5)}`;
    return `${s.slice(0, 2)}-${s.slice(2, 6)}-${s.slice(6, 10)}`;
  }
  if (/^1[568]/.test(d)) {
    const s = d.slice(0, 8);
    return s.length <= 4 ? s : `${s.slice(0, 4)}-${s.slice(4, 8)}`;
  }
  if (d.startsWith("050")) {
    const s = d.slice(0, 12);
    if (s.length <= 4) return s;
    if (s.length <= 8) return `${s.slice(0, 4)}-${s.slice(4)}`;
    return `${s.slice(0, 4)}-${s.slice(4, 8)}-${s.slice(8, 12)}`;
  }
  if (d.startsWith("010")) {
    const s = d.slice(0, 11);
    if (s.length <= 3) return s;
    if (s.length <= 7) return `${s.slice(0, 3)}-${s.slice(3)}`;
    return `${s.slice(0, 3)}-${s.slice(3, 7)}-${s.slice(7, 11)}`;
  }
  if (d.startsWith("0")) {
    const s = d.slice(0, 11);
    if (s.length <= 3) return s;
    if (s.length <= 6) return `${s.slice(0, 3)}-${s.slice(3)}`;
    if (s.length <= 10) return `${s.slice(0, 3)}-${s.slice(3, 6)}-${s.slice(6, 10)}`;
    return `${s.slice(0, 3)}-${s.slice(3, 7)}-${s.slice(7, 11)}`;
  }
  const s = d.slice(0, 8);
  return s.length <= 4 ? s : `${s.slice(0, 4)}-${s.slice(4, 8)}`;
}

function fmtSingleTime(seg) {
  const d = seg.replace(/\\D/g, "").slice(0, 4);
  if (d.length <= 2) return d;
  return `${d.slice(0, 2)}:${d.slice(2)}`;
}

function formatByRule(rule, raw) {
  const str = String(raw || "");
  if (rule === "LAST4") return str.replace(/\\D/g, "").slice(0, 4);
  if (rule === "ACCT") return str.replace(/\\D/g, "").slice(0, 20);
  if (rule === "RRN") {
    const d = str.replace(/\\D/g, "").slice(0, 13);
    return d.length <= 6 ? d : `${d.slice(0, 6)}-${d.slice(6, 13)}`;
  }
  if (rule === "DATE8") {
    const d = str.replace(/\\D/g, "").slice(0, 8);
    if (d.length <= 4) return d;
    if (d.length <= 6) return `${d.slice(0, 4)}-${d.slice(4)}`;
    return `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}`;
  }
  if (rule === "TIME4") {
    if (/[가-힣a-zA-Z]/.test(str)) return str;
    if (str.includes("~")) {
      const [a, b] = str.split("~", 2);
      return `${fmtSingleTime(a)}~${fmtSingleTime(b || "")}`;
    }
    return fmtSingleTime(str);
  }
  if (rule === "PHONE") {
    return fmtPhoneDigits(str.replace(/\\D/g, ""));
  }
  return str;
}

function isTokenChar(rule, ch) {
  if (rule === "TIME4") return /[0-9~]/.test(ch);
  return /[0-9]/.test(ch);
}

function mapCursorByTokens(rule, formatted, tokenCount) {
  if (tokenCount <= 0) return 0;
  let seen = 0;
  for (let i = 0; i < formatted.length; i++) {
    if (isTokenChar(rule, formatted[i])) {
      seen++;
      if (seen === tokenCount) return i + 1;
    }
  }
  return formatted.length;
}

if (!window.__bdgrillAutoInputFormatterBound) {
  window.__bdgrillAutoInputFormatterBound = true;
  const nativeValueSetter = Object.getOwnPropertyDescriptor(
    window.HTMLInputElement.prototype,
    "value"
  )?.set;

  function ensureInputAttr(el) {
    const rule = detectRule(el);
    el.dataset.bdgFmtRule = rule;
    if (rule) {
      el.setAttribute("inputmode", "numeric");
    }
    return rule;
  }

  window.addEventListener(
    "focusin",
    (e) => {
      if (e.target && e.target.tagName === "INPUT") {
        ensureInputAttr(e.target);
      }
    },
    true
  );

  window.addEventListener(
    "input",
    (e) => {
      const el = e.target;
      if (!el || el.tagName !== "INPUT") return;
      if (e.isComposing) return;
      const rule = el.dataset.bdgFmtRule !== undefined ? el.dataset.bdgFmtRule : ensureInputAttr(el);
      if (!rule) return;

      const raw = el.value || "";
      const sel = typeof el.selectionStart === "number" ? el.selectionStart : raw.length;
      let tokensBefore = 0;
      for (let i = 0; i < Math.min(sel, raw.length); i++) {
        if (isTokenChar(rule, raw[i])) tokensBefore++;
      }

      const nextVal = formatByRule(rule, raw);
      if (nextVal !== raw && nativeValueSetter) {
        nativeValueSetter.call(el, nextVal);
        const nextCursor = mapCursorByTokens(rule, nextVal, tokensBefore);
        try {
          el.setSelectionRange(nextCursor, nextCursor);
        } catch (_) {}
      }
    },
    true
  );

  window.addEventListener(
    "focusout",
    (e) => {
      const el = e.target;
      if (!el || el.tagName !== "INPUT") return;
      const rule = el.dataset.bdgFmtRule || "";
      if (rule !== "PHONE" || !nativeValueSetter) return;
      const digits = (el.value || "").replace(/\\D/g, "");
      if (digits.length === 8 && /^[2-9]\\d{7}$/.test(digits)) {
        const expanded = `010-${digits.slice(0, 4)}-${digits.slice(4, 8)}`;
        if (expanded !== el.value) {
          nativeValueSetter.call(el, expanded);
          el.dispatchEvent(new Event("input", { bubbles: true }));
        }
      }
    },
    true
  );
}

export default function () {}
"""


@st.cache_resource
def _get_auto_input_formatter_component():
    return st.components.v2.component(
        "bdgrill_auto_input_formatter",
        html="<div></div>",
        css=":host { display:none !important; width:0 !important; height:0 !important; overflow:hidden !important; }",
        js=_AUTO_FMT_JS,
    )


def mount_auto_input_formatter(key: str = "_bdg_auto_fmt") -> None:
    """현재 페이지(모달 팝업 포함)의 전화번호·주민번호·날짜·시간·계좌 입력칸에 실시간 자동 포맷터를 활성화합니다."""
    try:
        if "waiting_kiosk" in st.query_params:
            return
        with st.container(key="bdg_auto_fmt_hidden"):
            _get_auto_input_formatter_component()(key=key, data={})
    except Exception:
        pass

ACCENT_PALETTE = {
    "emerald": {
        "bar": "#059669",
        "bg": "#ECFDF5",
        "border": "#A7F3D0",
        "text": "#065F46",
        "badge_bg": "#D1FAE5",
    },
    "blue": {
        "bar": "#2563EB",
        "bg": "#EFF6FF",
        "border": "#BFDBFE",
        "text": "#1E3A8A",
        "badge_bg": "#DBEAFE",
    },
    "amber": {
        "bar": "#D97706",
        "bg": "#FFFBEB",
        "border": "#FDE68A",
        "text": "#92400E",
        "badge_bg": "#FEF3C7",
    },
    "indigo": {
        "bar": "#4F46E5",
        "bg": "#EEF2FF",
        "border": "#C7D2FE",
        "text": "#3730A3",
        "badge_bg": "#E0E7FF",
    },
    "rose": {
        "bar": "#E11D48",
        "bg": "#FFF1F2",
        "border": "#FECDD3",
        "text": "#9F1239",
        "badge_bg": "#FFE4E6",
    },
    "slate": {
        "bar": "#334155",
        "bg": "#F8FAFC",
        "border": "#CBD5E1",
        "text": "#0F172A",
        "badge_bg": "#E2E8F0",
    },
}


def apply_base_theme(max_width: int = 1360):
    """전 페이지 공통 반응형 스타일 및 시인성 강화 테마를 주입합니다."""
    css_block = textwrap.dedent(
        f"""
        <style>
        @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css');

        html, body, [class*="css"] {{
            font-family: 'Pretendard Variable', 'Pretendard', -apple-system, BlinkMacSystemFont, 'Malgun Gothic', system-ui, sans-serif;
            word-break: keep-all;
            overflow-wrap: break-word;
        }}
        .st-key-bdg_auto_fmt_hidden {{
            position: fixed !important;
            top: 0 !important;
            left: 0 !important;
            width: 0 !important;
            height: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
            overflow: hidden !important;
            pointer-events: none !important;
        }}

        /* 메인 컨테이너 반응형 여백 (Streamlit 1.59+ stMainBlockContainer 동시 대응) */
        .block-container,
        div[data-testid="stMainBlockContainer"] {{
            padding-top: 2.3rem !important;
            padding-bottom: 3rem !important;
            padding-left: 1.5rem !important;
            padding-right: 1.5rem !important;
            max-width: {max_width}px !important;
        }}

        /* 페이지 상단 헤더 바 */
        .page-hero {{
            background: linear-gradient(135deg, #0F172A 0%, #1E293B 100%);
            color: #FFFFFF;
            border-radius: 14px;
            padding: 1rem 1.35rem;
            margin-bottom: 1rem;
            box-shadow: 0 2px 10px rgba(15, 23, 42, 0.08);
        }}
        .page-hero-title {{
            font-size: 1.42rem;
            font-weight: 800;
            color: #FFFFFF;
            margin: 0;
            line-height: 1.25;
            letter-spacing: -0.02em;
        }}
        .page-hero-sub {{
            font-size: 0.86rem;
            color: #CBD5E1;
            margin-top: 0.25rem;
            line-height: 1.4;
        }}

        .app-title {{
            font-size: 1.5rem;
            font-weight: 800;
            color: #0F172A;
            margin: 0;
            line-height: 1.25;
            letter-spacing: -0.02em;
        }}
        .app-subtitle {{
            font-size: 0.88rem;
            font-weight: 600;
            color: #475569;
            margin: 0.35rem 0 0.25rem 0;
        }}

        /* 기능별 뚜렷한 섹션 헤더 배너 */
        .sec-banner {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 0.45rem;
            padding: 0.62rem 0.9rem;
            margin: 1.05rem 0 0.55rem 0;
            border-radius: 10px;
            border: 1px solid #CBD5E1;
            border-left-width: 5px;
            background-color: #F8FAFC;
        }}
        .sec-banner-left {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 0.5rem;
        }}
        .sec-banner-title {{
            font-size: 1.02rem;
            font-weight: 800;
            letter-spacing: -0.015em;
            line-height: 1.3;
        }}
        .sec-banner-badge {{
            font-size: 0.74rem;
            font-weight: 700;
            padding: 0.16rem 0.55rem;
            border-radius: 999px;
            white-space: nowrap;
        }}
        .sec-banner-sub {{
            font-size: 0.8rem;
            color: #475569;
            line-height: 1.35;
        }}

        /* 기존 section-title 클래스 호환 (깔끔하게 업그레이드) */
        .section-title {{
            font-size: 1.03rem;
            font-weight: 800;
            color: #0F172A;
            background-color: #F1F5F9;
            border: 1px solid #E2E8F0;
            border-left: 5px solid #2563EB;
            border-radius: 9px;
            padding: 0.52rem 0.85rem;
            margin: 0.95rem 0 0.55rem 0;
            line-height: 1.3;
        }}
        .mgr-section-title {{
            font-size: 1.03rem;
            font-weight: 800;
            color: #92400E;
            background-color: #FFFBEB;
            border: 1px solid #FDE68A;
            border-left: 5px solid #D97706;
            border-radius: 9px;
            padding: 0.52rem 0.85rem;
            margin: 0.95rem 0 0.55rem 0;
            line-height: 1.3;
        }}

        /* 카드형 bordered container 시인성 강화 */
        div[data-testid="stVerticalBlockBorderWrapper"] {{
            border-radius: 12px !important;
            border-color: #CBD5E1 !important;
            background-color: #FFFFFF;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
        }}

        /* 매니저 전용 박스 강조 */
        div[data-testid="stVerticalBlock"]:has(> div.element-container > div.stMarkdown > div.mgr-box-marker) {{
            background-color: #FFFDF5;
            border: 1.5px solid #F59E0B;
            border-radius: 12px;
            padding: 0.9rem 1rem;
        }}

        /* 입금 확인 패널 강조 (에메랄드 톤) */
        div[data-testid="stExpander"] {{
            border-radius: 12px !important;
            border: 1.5px solid #CBD5E1 !important;
            background-color: #FFFFFF !important;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
            margin-bottom: 0.75rem;
        }}
        div[data-testid="stExpander"] summary {{
            font-weight: 700 !important;
            font-size: 0.96rem !important;
            padding: 0.65rem 0.9rem !important;
        }}
        .pay-panel-wrap div[data-testid="stExpander"] {{
            border: 1.5px solid #10B981 !important;
            background-color: #F0FDF4 !important;
        }}

        /* 탭(st.tabs) 전 페이지 및 팝업 공용 스타일 (Streamlit 1.59+ react-aria & BaseWeb 동시 대응) */
        [data-testid="stTabs"] [role="tablist"],
        div[data-baseweb="tab-list"] {{
            gap: 1.15rem !important;
            background-color: transparent !important;
            padding: 0 !important;
            border-radius: 0 !important;
            border-bottom: 1.5px solid #E2E8F0 !important;
            overflow-x: auto !important;
            flex-wrap: nowrap !important;
            scrollbar-width: thin;
        }}
        [data-testid="stTab"],
        [data-testid="stTabs"] [role="tab"],
        button[data-baseweb="tab"] {{
            color: #475569 !important;
            font-weight: 500 !important;
            background-color: transparent !important;
            white-space: nowrap !important;
            flex-shrink: 0 !important;
        }}
        [data-testid="stTab"] p,
        [data-testid="stTabs"] [role="tab"] p,
        button[data-baseweb="tab"] p {{
            color: inherit !important;
            font-weight: inherit !important;
        }}
        [data-testid="stTab"]:hover,
        [data-testid="stTabs"] [role="tab"]:hover,
        button[data-baseweb="tab"]:hover {{
            color: #0F172A !important;
        }}
        [data-testid="stTab"][aria-selected="true"],
        [data-testid="stTab"][data-selected="true"],
        [data-testid="stTabs"] [role="tab"][aria-selected="true"],
        [data-testid="stTabs"] [role="tab"][data-selected="true"],
        button[data-baseweb="tab"][aria-selected="true"] {{
            color: #DC2626 !important;
            font-weight: 800 !important;
            background-color: transparent !important;
            box-shadow: none !important;
        }}
        [data-testid="stTab"][aria-selected="true"] *,
        [data-testid="stTab"][data-selected="true"] *,
        [data-testid="stTabs"] [role="tab"][aria-selected="true"] *,
        [data-testid="stTabs"] [role="tab"][data-selected="true"] *,
        button[data-baseweb="tab"][aria-selected="true"] * {{
            color: #DC2626 !important;
            font-weight: 800 !important;
        }}
        div[data-baseweb="tab-highlight"] {{
            background-color: #DC2626 !important;
        }}

        /* Metric 카드 시인성 강화 */
        div[data-testid="stMetric"] {{
            background-color: #FFFFFF;
            border: 1px solid #CBD5E1;
            border-top: 4px solid #2563EB;
            border-radius: 11px;
            padding: 0.8rem 1rem;
            box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
        }}
        div[data-testid="stMetric"] label {{
            font-size: 0.82rem !important;
            font-weight: 700 !important;
            color: #475569 !important;
        }}
        div[data-testid="stMetricValue"] {{
            font-size: 1.28rem !important;
            font-weight: 800 !important;
            color: #0F172A !important;
        }}

        /* 버튼 텍스트 깨짐(세로 줄바꿈) 방지 */
        .stButton > button,
        .stFormSubmitButton > button,
        .stDownloadButton > button,
        .stLinkButton > a {{
            border-radius: 9px !important;
            font-weight: 700 !important;
            min-height: 2.55rem !important;
            word-break: keep-all !important;
            white-space: normal !important;
            line-height: 1.3 !important;
        }}

        /* 공통 1줄 상단 헤더 ([▪ 메뉴명] · [매장] · [새로고침] 수직 중앙 정렬 통일) */
        div[class*="st-key-page_top_hdr"] {{
            margin-bottom: 0.35rem !important;
        }}
        div[class*="st-key-page_top_hdr"] div[data-testid="stHorizontalBlock"] {{
            align-items: center !important;
            gap: 0.55rem !important;
        }}
        div[class*="st-key-page_top_hdr"] div[data-testid="column"],
        div[class*="st-key-page_top_hdr"] div[data-testid="stColumn"] {{
            display: flex !important;
            align-items: center !important;
        }}
        div[class*="st-key-page_top_hdr"] div[data-testid="column"] > div,
        div[class*="st-key-page_top_hdr"] div[data-testid="stColumn"] > div {{
            width: 100% !important;
        }}
        div[class*="st-key-page_top_hdr"] [data-testid="stMarkdownContainer"] {{
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }}
        div[class*="st-key-page_top_hdr"] [data-testid="stMarkdownContainer"] p {{
            margin: 0 !important;
            line-height: 1 !important;
        }}
        div[class*="st-key-page_top_hdr"] div[data-baseweb="select"] > div {{
            min-height: 38px !important;
            height: 38px !important;
        }}
        div[class*="st-key-page_top_hdr"] .stButton > button {{
            min-height: 38px !important;
            height: 38px !important;
            padding-top: 0 !important;
            padding-bottom: 0 !important;
            font-size: 0.88rem !important;
            white-space: nowrap !important;
        }}

        /* 공통 인증 잠금 카드 (전 페이지 크기·위치·여백·단일 테두리 100% 통일) */
        .st-key-auth_gate_card {{
            max-width: 440px !important;
            width: 100% !important;
            margin: 2.2rem auto 0 auto !important;
            padding: 1.5rem 1.45rem 1.35rem 1.45rem !important;
            border-radius: 14px !important;
            border: 1px solid #CBD5E1 !important;
            background-color: #FFFFFF !important;
            box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06) !important;
        }}
        .st-key-auth_gate_card [data-testid="stForm"] {{
            border: 0 !important;
            padding: 0 !important;
        }}
        .st-key-auth_gate_card [data-testid="stMarkdownContainer"] {{
            margin-top: 0 !important;
            margin-bottom: 0 !important;
        }}
        .st-key-auth_gate_card .stFormSubmitButton > button {{
            min-height: 2.55rem !important;
            margin-top: 0.25rem !important;
        }}
        .auth-gate-title {{
            font-size: 1.16rem;
            font-weight: 800;
            color: #0F172A;
            letter-spacing: -0.02em;
            line-height: 1.3;
            margin: 0 0 0.4rem 0;
        }}
        .auth-gate-desc {{
            font-size: 0.85rem;
            color: #64748B;
            line-height: 1.48;
            margin: 0 0 0.85rem 0;
        }}

        /* 컬럼 기본 간격 정리 */
        div[data-testid="stHorizontalBlock"] {{
            gap: 0.75rem !important;
        }}

        div[data-testid="stButtonGroup"] button {{
            white-space: nowrap !important;
        }}

        /* ===== 반응형 브레이크포인트 1: 반화면 / 태블릿 / 소형 POS (1100px 이하) ===== */
        @media (max-width: 1100px) {{
            .block-container,
            div[data-testid="stMainBlockContainer"] {{
                padding-left: 1rem !important;
                padding-right: 1rem !important;
                padding-top: 2rem !important;
            }}
            div[data-testid="stHorizontalBlock"] {{
                flex-wrap: wrap !important;
            }}
            div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"],
            div[data-testid="stHorizontalBlock"] > div[data-testid="column"],
            div[data-testid="stHorizontalBlock"] > div[data-testid="stLayoutWrapper"] {{
                min-width: min(100%, 200px) !important;
                flex: 1 1 200px !important;
            }}
            .page-hero-title, .app-title {{
                font-size: 1.32rem !important;
            }}
            div[data-testid="stMetricValue"] {{
                font-size: 1.15rem !important;
            }}
        }}

        /* ===== 반응형 브레이크포인트 2: 모바일 (640px 이하) ===== */
        @media (max-width: 640px) {{
            .block-container,
            div[data-testid="stMainBlockContainer"] {{
                padding-left: 0.65rem !important;
                padding-right: 0.65rem !important;
                padding-top: 1.6rem !important;
            }}
            div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"],
            div[data-testid="stHorizontalBlock"] > div[data-testid="column"],
            div[data-testid="stHorizontalBlock"] > div[data-testid="stLayoutWrapper"] {{
                min-width: 100% !important;
                flex: 1 1 100% !important;
                width: 100% !important;
            }}
            .page-hero {{
                padding: 0.85rem 1rem !important;
            }}
            .page-hero-title, .app-title {{
                font-size: 1.2rem !important;
            }}
            .sec-banner {{
                padding: 0.55rem 0.75rem !important;
            }}
            .sec-banner-title {{
                font-size: 0.95rem !important;
            }}
            [data-testid="stTab"],
            [data-testid="stTabs"] [role="tab"],
            button[data-baseweb="tab"] {{
                font-size: 0.86rem !important;
            }}
        }}
        </style>
        """
    )
    st.markdown(css_block, unsafe_allow_html=True)
    mount_auto_input_formatter()


def render_section_banner(title: str, badge: str = "", subtitle: str = "", accent: str = "blue"):
    """기능별 색상이 뚜렷하게 구분되는 섹션 헤더 배너를 출력합니다."""
    p = ACCENT_PALETTE.get(accent, ACCENT_PALETTE["blue"])
    badge_html = (
        f'<span class="sec-banner-badge" style="background:{p["badge_bg"]}; color:{p["text"]};">{badge}</span>'
        if badge
        else ""
    )
    sub_html = f'<div class="sec-banner-sub">{subtitle}</div>' if subtitle else ""
    st.markdown(
        f'<div class="sec-banner" style="background:{p["bg"]}; border-color:{p["border"]}; border-left-color:{p["bar"]};">'
        f'<div class="sec-banner-left">'
        f'<span class="sec-banner-title" style="color:{p["text"]};">{title}</span>'
        f'{badge_html}'
        f'</div>'
        f'{sub_html}'
        f'</div>',
        unsafe_allow_html=True,
    )


def render_page_header(
    title: str,
    store_names: list[str],
    store_key: str,
    refresh_key: str,
    on_refresh=None,
    header_key: str = "page_top_hdr",
) -> str:
    """전 페이지 통일 1줄 상단 헤더([▪ 메뉴명] · [매장 선택] · [↻ 새로고침])를 출력하고 선택된 매장명을 반환합니다."""
    if store_names:
        if store_key in st.session_state and st.session_state[store_key] not in store_names:
            st.session_state[store_key] = store_names[0]
        elif store_key not in st.session_state:
            st.session_state[store_key] = store_names[0]

    with st.container(key=header_key):
        h1, h2, h3 = st.columns([2.9, 0.95, 0.72], vertical_alignment="center")
        with h1:
            st.markdown(
                f'<div class="app-title" style="white-space:nowrap;">▪&nbsp;&nbsp;{title}</div>',
                unsafe_allow_html=True,
            )
        with h2:
            selected_store = st.selectbox(
                "매장 선택",
                options=store_names,
                label_visibility="collapsed",
                key=store_key,
            )
        with h3:
            if st.button("새로고침", icon=":material/refresh:", width="stretch", key=refresh_key):
                if callable(on_refresh):
                    on_refresh()
                else:
                    try:
                        from store_registry import bump_db_cache_version, load_all_stores

                        s_map = load_all_stores(include_inactive=True)
                        if selected_store in s_map:
                            bump_db_cache_version(s_map[selected_store]["db_id"], clear_settings=True)
                        else:
                            for _inf in s_map.values():
                                bump_db_cache_version(_inf["db_id"], clear_settings=True)
                    except Exception:
                        st.cache_data.clear()
                st.rerun()
    return selected_store


def render_auth_gate(
    store_title: str,
    description: str,
    admin_password: str,
    form_key: str,
    allow_manager: bool = False,
    manager_pin: str = "",
    extra_auth_keys: tuple[str, ...] = (),
    on_success=None,
) -> bool:
    """전 페이지 통일 잠금 인증 카드를 출력합니다. 인증 완료 상태면 True를 반환합니다."""
    admin_pw = str(admin_password or "0524").strip()
    mgr_pin = str(manager_pin or "").strip()

    is_authed = bool(
        st.session_state.get("authenticated", False)
        or (allow_manager and st.session_state.get("staff_mgr_unlocked", False))
        or any(st.session_state.get(k, False) for k in extra_auth_keys)
    )
    if is_authed:
        return True

    role_label = "매니저 / 관리자 전용" if allow_manager else "대표자 / 관리자 전용"
    placeholder_txt = "비밀번호 입력" if allow_manager else "관리자 비밀번호 입력"

    with st.container(key="auth_gate_card"):
        st.markdown(
            f'<div class="auth-gate-title">🔒 [{store_title}] {role_label}</div>'
            f'<div class="auth-gate-desc">{description}</div>',
            unsafe_allow_html=True,
        )
        with st.form(key=form_key, border=False):
            pwd_in = st.text_input(
                "비밀번호",
                type="password",
                placeholder=placeholder_txt,
                label_visibility="collapsed",
            )
            submitted = st.form_submit_button("잠금 해제", type="primary", width="stretch")

        if submitted:
            entered = pwd_in.strip()
            if entered and entered == admin_pw and (not allow_manager or admin_pw != mgr_pin):
                st.session_state["authenticated"] = True
                st.session_state["staff_mgr_unlocked"] = True
                for k in extra_auth_keys:
                    st.session_state[k] = True
                if callable(on_success):
                    on_success("admin")
                st.rerun()
            elif allow_manager and mgr_pin and entered == mgr_pin:
                st.session_state["staff_mgr_unlocked"] = True
                if callable(on_success):
                    on_success("manager")
                st.rerun()
            else:
                st.error("비밀번호가 일치하지 않습니다.")

    return False
