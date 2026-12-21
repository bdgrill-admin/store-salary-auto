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

import textwrap
import streamlit as st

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
