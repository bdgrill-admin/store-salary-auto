"""
================================================================================
[파일명] views/homepage.py
[역할] 공식 AEO/GEO 홈페이지 차림표(메뉴) · 영업정보 편집 및 GitHub Pages 원클릭 배포 페이지
[주요 기능]
  1. 차림표(구이/더하기) 메뉴명·중량·가격·설명·사장님추천·표시여부 편집 및 구글 시트('홈페이지_메뉴') 저장
  2. 영업시간·브레이크타임·상단 공지 배너 관리
  3. 정적 HTML(JSON-LD 포함) · llms.txt · sitemap.xml 자동 생성 및 GitHub Pages 원클릭 즉시 배포
================================================================================
"""

import importlib
import streamlit as st
import streamlit.components.v1 as components

from store_registry import (
    load_all_stores,
    load_store_settings,
    save_store_settings,
    get_secret,
)
from ui_styles import apply_base_theme, render_section_banner
import homepage_utils

if not hasattr(homepage_utils, "build_menu_board_jpg") or not hasattr(homepage_utils, "build_platform_sync_texts"):
    importlib.reload(homepage_utils)

from homepage_utils import (
    get_default_menu_df,
    load_homepage_menu,
    save_homepage_menu,
    render_homepage_files,
    build_menu_board_jpg,
    build_platform_sync_texts,
    push_files_to_github,
)

STORES = load_all_stores()
apply_base_theme(max_width=1360)

# =========================================================================
# 1. 상단 헤더 & 관리자 인증
# =========================================================================
h1, h2 = st.columns([3.2, 1.0], vertical_alignment="center")
with h1:
    st.markdown(
        """
        <div style="padding:0.1rem 0 0.4rem 0;">
            <div class="app-title">▪&nbsp;&nbsp;홈페이지 · 차림표 관리</div>
            <div class="app-subtitle">메뉴·가격 변경 시 통합관리시스템에서 수정하고 공식 홈페이지(AEO/GEO)에 즉시 반영</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with h2:
    selected_store = st.selectbox("관리 매장", list(STORES.keys()), index=0, key="hp_store_sel")

store_cfg = STORES[selected_store]
app_cfg = load_store_settings(store_cfg["db_id"], selected_store)
admin_pw = str(app_cfg.get("admin_password", "0524")).strip()

auth_key = f"hp_auth_{selected_store}"
if not (st.session_state.get(auth_key, False) or st.session_state.get("authenticated", False)):
    with st.container(border=True):
        st.markdown(f"#### 🔒 [{selected_store}] 홈페이지 관리자 인증")
        st.caption("공식 홈페이지 차림표 및 매장 정보 수정을 위해 관리자 비밀번호를 입력하세요.")
        with st.form("hp_login_form", clear_on_submit=True):
            pw_in = st.text_input("관리자 비밀번호", type="password")
            if st.form_submit_button("인증하기", type="primary", use_container_width=True):
                if pw_in.strip() == admin_pw:
                    st.session_state[auth_key] = True
                    st.rerun()
                else:
                    st.error("비밀번호가 일치하지 않습니다.")
    st.stop()


# =========================================================================
# 2. 데이터 로드
# =========================================================================
df_menu = load_homepage_menu(store_cfg["db_id"])

site_url_def = app_cfg.get("hp_site_url", "https://bdgrill.kr/")
repo_def = app_cfg.get("hp_github_repo", "bdgrill-admin/store-salary-auto")
branch_def = app_cfg.get("hp_github_branch", "main")
wk_def = app_cfg.get("hp_weekday_hours", "16:00 – 22:00")
wknd_def = app_cfg.get("hp_weekend_hours", "12:00 – 22:00")
bt_def = app_cfg.get("hp_break_time", "15:00 – 17:00")
notice_def = app_cfg.get("hp_notice", "")
saved_token = app_cfg.get("hp_github_token", "") or get_secret("GITHUB_TOKEN", "")

tab_edit, tab_sync, tab_deploy = st.tabs([
    "1. 차림표 · 매장정보 편집",
    "2. 7대 플랫폼 일괄 동기화 · 메뉴판 JPG",
    "3. 홈페이지 미리보기 · 배포 설정",
])

with tab_edit:
    render_section_banner(
        "A. 공식 홈페이지 차림표 편집",
        badge=f"표시 중 {int(df_menu['표시'].sum())}개 / 전체 {len(df_menu)}개",
        subtitle="네이버 플레이스 최신 메뉴판에 맞춰 메뉴명·중량·가격을 수정하거나, 품절 메뉴는 [표시] 체크를 해제하세요.",
        accent="amber",
    )
    if st.button("✨ 최신 추천 한 줄 설명 일괄 불러오기 (구글 시트 동기화)", key="hp_sync_default_desc"):
        def_map = dict(zip(get_default_menu_df()["메뉴명"], get_default_menu_df()["설명"]))
        updated_df = df_menu.copy()
        for idx, r in updated_df.iterrows():
            nm = str(r["메뉴명"]).strip()
            if nm in def_map:
                updated_df.at[idx, "설명"] = def_map[nm]
            elif "특수모듬" in nm:
                updated_df.at[idx, "설명"] = def_map.get("특수모듬세트(가브리+갈매기+늑간살)", r["설명"])
        save_homepage_menu(store_cfg["db_id"], updated_df)
        st.cache_data.clear()
        st.success("구글 시트('홈페이지_메뉴')에 최신 추천 한 줄 설명이 반영되었습니다!")
        st.rerun()
    ed_menu = st.data_editor(
        df_menu,
        use_container_width=True,
        num_rows="dynamic",
        hide_index=True,
        column_config={
            "분류": st.column_config.SelectboxColumn("분류", options=["구이", "더하기"], width="small"),
            "메뉴명": st.column_config.TextColumn("메뉴명", width="medium"),
            "중량": st.column_config.TextColumn("중량 (예: 180g)", width="small"),
            "가격": st.column_config.NumberColumn("가격", format="%,d원", step=500, min_value=0),
            "설명": st.column_config.TextColumn("한 줄 설명", width="large"),
            "추천": st.column_config.CheckboxColumn("사장님추천", width="small"),
            "표시": st.column_config.CheckboxColumn("표시", width="small"),
            "정렬순서": st.column_config.NumberColumn("순서", format="%d", step=10, width="small"),
        },
        key=f"hp_menu_editor_{selected_store}",
    )

    render_section_banner(
        "B. 매장 기본 정보 & 상단 공지 배너",
        badge="영업시간 · 휴무 공지",
        subtitle="명절 휴무·임시 영업시간 변경 등 알릴 내용이 있을 때 [상단 공지]에 입력하면 홈페이지 맨 위에 표시됩니다.",
        accent="slate",
    )
    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        in_wk = c1.text_input("평일 영업시간", value=wk_def, key="hp_in_wk")
        in_wknd = c2.text_input("주말 영업시간", value=wknd_def, key="hp_in_wknd")
        in_bt = c3.text_input("주말 브레이크타임", value=bt_def, key="hp_in_bt")

        c4, c5 = st.columns([1.4, 1.0])
        in_addr = c4.text_input(
            "매장 주소",
            value=app_cfg.get("store_address", "경기도 성남시 분당구 미금일로 74번길 13-3, 1층"),
            key="hp_in_addr",
        )
        in_phone = c5.text_input(
            "전화번호",
            value=app_cfg.get("store_phone", "031-713-0342"),
            key="hp_in_phone",
        )
        in_notice = st.text_input(
            "상단 한 줄 공지 (비워두면 표시되지 않음)",
            value=notice_def,
            placeholder="예: 12월 연말 단체 회식 예약 접수 중입니다 (031-713-0342)",
            key="hp_in_notice",
        )

    info_payload = {
        "site_url": site_url_def,
        "store_name": app_cfg.get("store_title", selected_store),
        "address": in_addr,
        "phone": in_phone,
        "weekday_hours": in_wk,
        "weekend_hours": in_wknd,
        "break_time": in_bt,
        "notice": in_notice,
    }

    st.divider()
    b1, b2 = st.columns(2)
    with b1:
        if st.button("💾 구글 시트에만 저장 (임시 저장)", use_container_width=True, key="hp_btn_save_sheet"):
            with st.spinner("구글 시트에 차림표 및 매장 정보를 저장 중..."):
                save_homepage_menu(store_cfg["db_id"], ed_menu)
                new_cfg = dict(app_cfg)
                new_cfg.update({
                    "hp_weekday_hours": in_wk.strip(),
                    "hp_weekend_hours": in_wknd.strip(),
                    "hp_break_time": in_bt.strip(),
                    "hp_notice": in_notice.strip(),
                    "store_address": in_addr.strip(),
                    "store_phone": in_phone.strip(),
                })
                save_store_settings(store_cfg["db_id"], new_cfg)
            st.cache_data.clear()
            st.success("구글 시트에 저장 완료! 홈페이지에 반영하려면 오른쪽 [즉시 반영] 버튼을 누르세요.")

    with b2:
        if st.button("🚀 저장 및 공식 홈페이지 5개 파일 일괄 배포 (GitHub 자동)", type="primary", use_container_width=True, key="hp_btn_deploy"):
            with st.spinner("구글 시트 저장 및 공식 홈페이지 5개 파일(메인·단체·가족·llms·sitemap) 일괄 배포 중..."):
                save_homepage_menu(store_cfg["db_id"], ed_menu)
                new_cfg = dict(app_cfg)
                new_cfg.update({
                    "hp_weekday_hours": in_wk.strip(),
                    "hp_weekend_hours": in_wknd.strip(),
                    "hp_break_time": in_bt.strip(),
                    "hp_notice": in_notice.strip(),
                    "store_address": in_addr.strip(),
                    "store_phone": in_phone.strip(),
                })
                save_store_settings(store_cfg["db_id"], new_cfg)

                gen = render_homepage_files(ed_menu, info_payload)
                ok, msg = push_files_to_github(
                    token=saved_token,
                    repo=repo_def,
                    branch=branch_def,
                    files_map={
                        "docs/index.html": gen["index.html"],
                        "docs/group-dining.html": gen["group-dining.html"],
                        "docs/family-dining.html": gen["family-dining.html"],
                        "docs/llms.txt": gen["llms.txt"],
                        "docs/sitemap.xml": gen["sitemap.xml"],
                    },
                )
            st.cache_data.clear()
            if ok:
                st.success(f"✅ {msg}")
                st.markdown(
                    f"👉 [공식 홈페이지 ({site_url_def})]({site_url_def}) · "
                    f"[단체 회식 안내]({site_url_def}group-dining.html) · "
                    f"[가족 외식 안내]({site_url_def}family-dining.html)"
                )
            else:
                st.warning(f"구글 시트 저장은 완료되었으나 GitHub 자동 배포를 실행하지 못했습니다: {msg}")
                st.info("3번 탭 [홈페이지 미리보기 · 배포 설정]에서 GitHub 토큰을 한 번만 등록하면 앞으로 버튼 한 번으로 자동 배포됩니다.")


with tab_sync:
    sync_texts = build_platform_sync_texts(ed_menu, info_payload)

    render_section_banner(
        "A. 최신 차림표 메뉴판 이미지 자동 생성 (JPG)",
        badge="1080 × 1920 세로형",
        subtitle="1번 탭에서 수정한 최신 메뉴·가격·추천 배지가 자동 반영됩니다. 티맵·당근·네이버·식신 메뉴판 사진으로 바로 올리세요.",
        accent="amber",
    )
    mc1, mc2 = st.columns([1.0, 1.3], vertical_alignment="top")
    menu_jpg_bytes = build_menu_board_jpg(ed_menu, info_payload)
    with mc1:
        st.image(menu_jpg_bytes, caption="실시간 자동 생성 최신 메뉴판 미리보기", use_container_width=True)
    with mc2:
        st.download_button(
            "📥 최신 메뉴판 이미지 다운로드 (분당그릴_메뉴판_최신.jpg)",
            data=menu_jpg_bytes,
            file_name=f"{info_payload['store_name']}_메뉴판_최신.jpg",
            mime="image/jpeg",
            type="primary",
            use_container_width=True,
            key="hp_dl_menu_jpg",
        )
        st.info(
            "**💡 9개 채널 초간단 일괄 관리 요령**\n"
            "- **자동 반영 (4곳)**: 1번 탭에서 배포하면 `bdgrill.kr`(메인·단체·가족·llms) + 구글·Bing·ChatGPT 검색이 자동 동기화됩니다.\n"
            "- **구글·Bing·ChatGPT 꿀팁**: 구글 비즈니스 프로필의 `메뉴 URL`에 `https://bdgrill.kr/#menu`를 걸고 Bing을 구글 연동해 두면 메뉴 바꿀 때 다시 들어갈 필요가 없습니다.\n"
            "- **사진 1장 교체 (티맵·당근)**: 왼쪽 최신 메뉴판 JPG 1장만 교체하면 끝!\n"
            "- **메뉴 리스트 교체 (네이버·카카오·식신)**: 아래 AI 대행 요청 문구를 복사해 Antigravity에 붙여넣으시면 한 번에 동기화할 수 있습니다."
        )
        st.markdown("##### 🤖 AI 에이전트 일괄 대행 요청 문구 (복사 버튼 클릭)")
        st.code(sync_texts["ai_sync_prompt"], language=None)

    st.divider()
    render_section_banner(
        "B. 등록된 7대 플랫폼 + ChatGPT 관리자 바로가기",
        badge="네이버 · 구글 · 당근 · 카카오 · Bing · 티맵 · 식신",
        subtitle="필요 시 각 플랫폼 관리자 페이지로 바로 이동해 최신 차림표나 메뉴판 사진을 반영하세요.",
        accent="indigo",
    )
    p_row1 = st.columns(4)
    p_row1[0].link_button("🟢 네이버 스마트플레이스", "https://new.smartplace.naver.com/", use_container_width=True)
    p_row1[1].link_button("🟡 카카오맵 매장관리", "https://store.kakao.com/", use_container_width=True)
    p_row1[2].link_button("🟠 식신 사장님 관리자", "https://owner.siksinhot.com/place", use_container_width=True)
    p_row1[3].link_button("🥕 당근 비즈프로필", "https://business.daangn.com/", use_container_width=True)

    p_row2 = st.columns(4)
    p_row2[0].link_button("🔵 구글 비즈니스 프로필", "https://business.google.com/", use_container_width=True)
    p_row2[1].link_button("🔷 Bing Places", "https://www.bingplaces.com/", use_container_width=True)
    p_row2[2].link_button("🔴 TMAP 사장님", "https://biz.tmap.co.kr/", use_container_width=True)
    p_row2[3].link_button("⚫ ChatGPT 비즈니스 허브", "https://chatgpt.com/business-hub", use_container_width=True)

    st.divider()
    render_section_banner(
        "C. 플랫폼별 복붙용 최신 차림표 & 매장 소개 문구",
        badge="실시간 자동 반영",
        subtitle="오른쪽 위 복사 아이콘을 누르면 그대로 붙여넣기 할 수 있습니다.",
        accent="emerald",
    )
    t1, t2 = st.columns(2)
    with t1:
        st.markdown("**1) 최신 차림표 전체 텍스트** *(네이버·카카오·당근·식신 참고용)*")
        st.code(sync_texts["menu_text"], language=None)
        st.markdown("**2) 20자 한줄소개** *(식신·프로필용)*")
        st.code(sync_texts["short_20"], language=None)
    with t2:
        st.markdown("**3) 240자 요약 소개** *(ChatGPT 비즈니스 허브용)*")
        st.code(sync_texts["desc_240"], language=None)
        st.markdown("**4) 400자 상세 소개** *(식신·당근·카카오·플레이스용)*")
        st.code(sync_texts["desc_400"], language=None)


with tab_deploy:
    render_section_banner(
        "1. GitHub Pages 원클릭 배포 설정 (최초 1회)",
        badge="연결됨" if saved_token else "토큰 미등록",
        subtitle="GitHub Fine-grained Personal Access Token (권한: 해당 저장소 Contents Read & Write)을 1회 등록해 두면 자동 배포됩니다.",
        accent="indigo",
    )
    with st.container(border=True):
        g1, g2, g3 = st.columns([1.4, 0.8, 1.4])
        in_repo = g1.text_input("GitHub 저장소 (owner/repo)", value=repo_def, key="hp_gh_repo")
        in_branch = g2.text_input("브랜치", value=branch_def, key="hp_gh_branch")
        in_url = g3.text_input("공식 홈페이지 URL", value=site_url_def, key="hp_gh_url")
        in_token = st.text_input(
            "GitHub 토큰 (PAT)",
            value=saved_token,
            type="password",
            placeholder="github_pat_... 또는 ghp_...",
            help="GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens에서 store-salary-auto 저장소의 Contents(Read and write) 권한만 체크해 발급하세요.",
            key="hp_gh_token",
        )
        if st.button("배포 설정 저장", type="primary", key="hp_save_gh_cfg"):
            new_cfg = dict(app_cfg)
            new_cfg.update({
                "hp_github_repo": in_repo.strip(),
                "hp_github_branch": in_branch.strip(),
                "hp_site_url": in_url.strip(),
                "hp_github_token": in_token.strip(),
            })
            save_store_settings(store_cfg["db_id"], new_cfg)
            st.cache_data.clear()
            st.success("GitHub 배포 설정이 저장되었습니다. 이제 1번 탭에서 원클릭 배포를 사용하실 수 있습니다!")
            st.rerun()

    st.divider()
    render_section_banner(
        "2. 생성된 파일 다운로드 및 미리보기",
        badge="HTML · JSON-LD · llms.txt",
        subtitle="현재 편집된 차림표로 생성된 실제 홈페이지 파일입니다.",
        accent="emerald",
    )
    gen_preview = render_homepage_files(ed_menu, info_payload)
    d1, d2, d3, d4 = st.columns(4)
    d1.download_button(
        "📥 index.html",
        data=gen_preview["index.html"].encode("utf-8"),
        file_name="index.html",
        mime="text/html",
        use_container_width=True,
    )
    d2.download_button(
        "📥 group-dining.html",
        data=gen_preview["group-dining.html"].encode("utf-8"),
        file_name="group-dining.html",
        mime="text/html",
        use_container_width=True,
    )
    d3.download_button(
        "📥 family-dining.html",
        data=gen_preview["family-dining.html"].encode("utf-8"),
        file_name="family-dining.html",
        mime="text/html",
        use_container_width=True,
    )
    d4.download_button(
        "📥 llms.txt",
        data=gen_preview["llms.txt"].encode("utf-8"),
        file_name="llms.txt",
        mime="text/plain",
        use_container_width=True,
    )
    with st.expander("차림표 미리보기 (HTML 렌더링)", expanded=False):
        components.html(gen_preview["index.html"], height=760, scrolling=True)
