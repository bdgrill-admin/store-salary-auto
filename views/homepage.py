"""
================================================================================
[파일명] views/homepage.py
[역할] 공식 AEO/GEO 홈페이지 차림표(메뉴) · 메뉴 사진 일괄 관리 · 영업정보 편집 및
       GitHub Pages 원클릭 5개 파일 배포 + 7대 플랫폼 일괄 동기화 페이지
================================================================================
"""

import importlib
import streamlit as st
import streamlit.components.v1 as components

from store_registry import (
    bump_db_cache_version,
    load_all_stores,
    load_store_settings,
    save_store_settings,
    get_secret,
)
from ui_styles import apply_base_theme, format_kr_phone, render_section_banner, render_page_header, render_auth_gate
import homepage_utils

_REQUIRED_ATTRS = (
    "build_menu_board_jpg",
    "build_platform_sync_texts",
    "match_filename_to_menu",
    "optimize_menu_photo_bytes",
    "list_github_menu_photo_slugs",
    "build_menu_photos_zip",
    "delete_file_from_github",
)
if not all(hasattr(homepage_utils, a) for a in _REQUIRED_ATTRS):
    importlib.reload(homepage_utils)

from homepage_utils import (
    MENU_PHOTO_REL_DIR,
    get_default_menu_df,
    load_homepage_menu,
    save_homepage_menu,
    menu_photo_slug,
    match_filename_to_menu,
    optimize_menu_photo_bytes,
    list_github_menu_photo_slugs,
    load_menu_photo_bytes,
    build_menu_photos_zip,
    render_homepage_files,
    build_menu_board_jpg,
    build_platform_sync_texts,
    push_files_to_github,
    delete_file_from_github,
)

STORES = load_all_stores()
apply_base_theme(max_width=1360)

# =========================================================================
# 1. 상단 헤더 & 관리자 인증
# =========================================================================
def _clear_homepage_caches(target_db_id: str) -> None:
    load_homepage_menu.clear()
    load_store_settings.clear()
    bump_db_cache_version(target_db_id, clear_settings=True)


selected_store = render_page_header(
    "홈페이지 · 차림표 관리",
    list(STORES.keys()),
    store_key="hp_store_sel",
    refresh_key="hp_refresh_btn",
    header_key="page_top_hdr_hp",
    on_refresh=lambda: (
        load_homepage_menu.clear(),
        load_store_settings.clear(),
    ),
)

store_cfg = STORES[selected_store]
app_cfg = load_store_settings(store_cfg["db_id"], selected_store)
admin_pw = str(app_cfg.get("admin_password", "0524")).strip()
store_title = str(app_cfg.get("store_title") or selected_store).strip()

auth_key = f"hp_auth_{selected_store}"
if not render_auth_gate(
    store_title=store_title,
    description="공식 홈페이지 차림표 및 매장 정보 수정을 위해 관리자 비밀번호를 입력하세요.",
    admin_password=admin_pw,
    form_key=f"hp_login_form_{selected_store}",
    extra_auth_keys=(auth_key,),
):
    st.stop()

st.caption("메뉴·가격·메뉴 사진 변경 시 통합관리시스템에서 수정하고 공식 홈페이지 및 7대 플랫폼에 일괄 반영합니다.")


# =========================================================================
# 2. 데이터 로드 & 등록된 메뉴 사진 목록 동기화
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

photo_cache_key = f"hp_photo_bytes_{selected_store}"
photo_slugs_key = f"hp_photo_slugs_{selected_store}"
if photo_cache_key not in st.session_state:
    st.session_state[photo_cache_key] = {}
if photo_slugs_key not in st.session_state:
    st.session_state[photo_slugs_key] = list_github_menu_photo_slugs(saved_token, repo_def, branch_def)

available_slugs: set[str] = set(st.session_state[photo_slugs_key]) | set(st.session_state[photo_cache_key].keys())

tab_edit, tab_photos, tab_sync, tab_deploy = st.tabs(
    [
        "1. 차림표 · 매장정보 편집",
        f"2. 메뉴 사진 일괄 관리 ({len(available_slugs)}장)",
        "3. 7대 플랫폼 일괄 동기화 · 메뉴판 JPG",
        "4. 홈페이지 미리보기 · 배포 설정",
    ],
    on_change="rerun",
)

with tab_edit:
    render_section_banner(
        "A. 공식 홈페이지 차림표 편집",
        badge=f"표시 중 {int(df_menu['표시'].sum())}개 / 전체 {len(df_menu)}개",
        subtitle="네이버 플레이스 최신 메뉴판에 맞춰 메뉴명·중량·가격을 수정하거나, 품절 메뉴는 [표시] 체크를 해제하세요.",
        accent="amber",
    )
    b_sync1, b_sync2 = st.columns(2)
    with b_sync1:
        if st.button("✨ 최신 추천 한 줄 설명 일괄 불러오기 (구글 시트 동기화)", use_container_width=True, key="hp_sync_default_desc"):
            def_map = dict(zip(get_default_menu_df()["메뉴명"], get_default_menu_df()["설명"]))
            updated_df = df_menu.copy()
            for idx, r in updated_df.iterrows():
                nm = str(r["메뉴명"]).strip()
                if nm in def_map:
                    updated_df.at[idx, "설명"] = def_map[nm]
                elif "특수모듬" in nm:
                    updated_df.at[idx, "설명"] = def_map.get("특수모듬세트(가브리+갈매기+늑간살)", r["설명"])
            save_homepage_menu(store_cfg["db_id"], updated_df)
            _clear_homepage_caches(store_cfg["db_id"])
            st.success("구글 시트('홈페이지_메뉴')에 최신 추천 한 줄 설명이 반영되었습니다!")
            st.rerun()
    with b_sync2:
        if st.button("📋 네이버 표준 14개 차림표로 구글 시트 일괄 맞추기", use_container_width=True, key="hp_reset_std_menu"):
            save_homepage_menu(store_cfg["db_id"], get_default_menu_df())
            _clear_homepage_caches(store_cfg["db_id"])
            st.success("구글 시트('홈페이지_메뉴')가 네이버 표준 14개 차림표로 일괄 동기화되었습니다!")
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
            placeholder="숫자만 입력 (예: 0317130342)",
            key="hp_in_phone",
        )
        in_notice = st.text_input(
            "상단 한 줄 공지 (비워두면 표시되지 않음)",
            value=notice_def,
            placeholder="예: 2027년 1월 신년회·단체 회식 예약 접수 중입니다 (031-713-0342)",
            key="hp_in_notice",
        )

    info_payload = {
        "site_url": site_url_def,
        "store_name": app_cfg.get("store_title", selected_store),
        "address": in_addr,
        "phone": format_kr_phone(in_phone),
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
            _clear_homepage_caches(store_cfg["db_id"])
            st.success("구글 시트에 저장 완료! 홈페이지에 반영하려면 오른쪽 [일괄 배포] 버튼을 누르세요.")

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

                gen = render_homepage_files(ed_menu, info_payload, available_photo_slugs=available_slugs)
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
            _clear_homepage_caches(store_cfg["db_id"])
            if ok:
                st.success(f"✅ {msg}")
                st.markdown(
                    f"👉 [공식 홈페이지 ({site_url_def})]({site_url_def}) · "
                    f"[단체 회식 안내]({site_url_def}group-dining.html) · "
                    f"[가족 외식 안내]({site_url_def}family-dining.html)"
                )
            else:
                st.warning(f"구글 시트 저장은 완료되었으나 GitHub 자동 배포를 실행하지 못했습니다: {msg}")
                st.info("4번 탭 [홈페이지 미리보기 · 배포 설정]에서 GitHub 토큰을 한 번만 등록하면 앞으로 버튼 한 번으로 자동 배포됩니다.")


def _render_hp_photos_tab():
    menu_names_all = [str(x).strip() for x in ed_menu["메뉴명"].tolist() if str(x).strip()]

    render_section_banner(
        "A. 메뉴 사진 여러 장 일괄 업로드 (파일명 = 메뉴명 자동 매칭)",
        badge="자동 리사이즈 · 800px 경량화",
        subtitle="예: 특숙성삼겹세트.jpg, 특수모듬세트.png, 제주젓갈볶음밥.jpg 등을 한 번에 끌어다 놓으면 자동으로 메뉴에 매칭됩니다.",
        accent="amber",
    )

    uploaded_photos = st.file_uploader(
        "메뉴 사진 파일 선택 (여러 장 동시 선택 가능 · JPG/PNG/WEBP)",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        key=f"hp_menu_photo_uploader_{selected_store}",
    )

    if uploaded_photos:
        st.markdown("##### 자동 매칭 확인 (필요 시 드롭다운에서 메뉴를 직접 변경할 수 있습니다)")
        select_options = ["(건너뛰기 — 업로드 안 함)"] + menu_names_all
        matched_assignments: list[tuple[str, object]] = []

        cols_per_row = 3
        for start in range(0, len(uploaded_photos), cols_per_row):
            row_files = uploaded_photos[start:start + cols_per_row]
            row_cols = st.columns(cols_per_row)
            for col, uf in zip(row_cols, row_files):
                with col:
                    with st.container(border=True):
                        raw_bytes = uf.getvalue()
                        st.image(raw_bytes, use_container_width=True)
                        auto_match = match_filename_to_menu(uf.name, menu_names_all)
                        default_idx = select_options.index(auto_match) if auto_match in select_options else 0
                        if auto_match:
                            st.caption(f"📄 `{uf.name}` → ✅ **자동 매칭**")
                        else:
                            st.caption(f"📄 `{uf.name}` → ⚠️ **메뉴 직접 선택**")
                        chosen = st.selectbox(
                            "적용할 메뉴",
                            options=select_options,
                            index=default_idx,
                            key=f"hp_match_{selected_store}_{uf.name}_{uf.size}",
                            label_visibility="collapsed",
                        )
                        if chosen != select_options[0]:
                            matched_assignments.append((chosen, uf))

        st.divider()
        ready_cnt = len(matched_assignments)
        if st.button(
            f"🚀 매칭된 메뉴 사진 {ready_cnt}장 일괄 업로드 및 홈페이지 즉시 반영",
            type="primary",
            disabled=(ready_cnt == 0),
            use_container_width=True,
            key="hp_btn_upload_menu_photos",
        ):
            with st.spinner(f"메뉴 사진 {ready_cnt}장 최적화 압축 및 GitHub 홈페이지 일괄 배포 중..."):
                files_to_push: dict[str, str | bytes] = {}
                new_slugs = set(available_slugs)
                for menu_nm, uf in matched_assignments:
                    slug = menu_photo_slug(menu_nm)
                    opt_bytes = optimize_menu_photo_bytes(uf.getvalue(), max_size=800, quality=86)
                    files_to_push[f"{MENU_PHOTO_REL_DIR}/{slug}.jpg"] = opt_bytes
                    st.session_state[photo_cache_key][slug] = opt_bytes
                    new_slugs.add(slug)

                gen = render_homepage_files(ed_menu, info_payload, available_photo_slugs=new_slugs)
                files_to_push.update({
                    "docs/index.html": gen["index.html"],
                    "docs/group-dining.html": gen["group-dining.html"],
                    "docs/family-dining.html": gen["family-dining.html"],
                    "docs/llms.txt": gen["llms.txt"],
                    "docs/sitemap.xml": gen["sitemap.xml"],
                })
                ok, msg = push_files_to_github(
                    token=saved_token,
                    repo=repo_def,
                    branch=branch_def,
                    files_map=files_to_push,
                    commit_message=f"feat(menu-photos): 메뉴 사진 {ready_cnt}장 일괄 반영 및 홈페이지 업데이트",
                )
            if ok:
                st.session_state[photo_slugs_key] = new_slugs
                st.success(f"✅ 메뉴 사진 {ready_cnt}장 업로드 및 공식 홈페이지 반영 완료! ({msg})")
                st.markdown(f"👉 1~2분 뒤 [공식 홈페이지 ({site_url_def}#menu)]({site_url_def}#menu)에서 썸네일·확대 보기를 확인하세요.")
            else:
                st.error(f"업로드 실패: {msg}")

    st.divider()
    h_p1, h_p2 = st.columns([3.0, 1.0], vertical_alignment="center")
    with h_p1:
        render_section_banner(
            "B. 현재 등록된 메뉴 사진 현황 & 7대 플랫폼용 ZIP 다운로드",
            badge=f"등록 {sum(1 for nm in menu_names_all if menu_photo_slug(nm) in available_slugs)} / {len(menu_names_all)}개",
            subtitle="등록된 사진은 홈페이지 차림표 썸네일, JSON-LD, 최신 메뉴판 JPG에 자동 반영됩니다.",
            accent="emerald",
        )
    with h_p2:
        if st.button("🔄 GitHub 사진 목록 새로고침", use_container_width=True, key="hp_refresh_photo_list"):
            st.session_state[photo_slugs_key] = list_github_menu_photo_slugs(saved_token, repo_def, branch_def)
            st.rerun()

    registered_cnt = sum(1 for nm in menu_names_all if menu_photo_slug(nm) in available_slugs)
    if registered_cnt > 0:
        zip_bytes = build_menu_photos_zip(
            ed_menu,
            available_slugs,
            site_url=site_url_def,
            session_cache=st.session_state[photo_cache_key],
        )
        st.download_button(
            f"📦 등록된 메뉴 사진 {registered_cnt}장 ZIP 일괄 다운로드 (메뉴명.jpg — 네이버·식신·카카오 업로드용)",
            data=zip_bytes,
            file_name=f"{info_payload['store_name']}_메뉴사진_일괄.zip",
            mime="application/zip",
            use_container_width=True,
            key="hp_dl_menu_photos_zip",
        )

    grid_cols = 4
    for start in range(0, len(menu_names_all), grid_cols):
        chunk = menu_names_all[start:start + grid_cols]
        cols = st.columns(grid_cols)
        for col, nm in zip(cols, chunk):
            slug = menu_photo_slug(nm)
            has_p = slug in available_slugs
            with col:
                with st.container(border=True):
                    if has_p:
                        p_bytes = load_menu_photo_bytes(
                            slug,
                            site_url=site_url_def,
                            session_cache=st.session_state[photo_cache_key],
                        )
                        if p_bytes:
                            st.image(p_bytes, use_container_width=True)
                        st.markdown(f"**✅ {nm}**")
                        st.caption(f"`{slug}.jpg`")
                        if st.button("🗑️ 삭제", key=f"hp_del_photo_{slug}", use_container_width=True):
                            with st.spinner(f"'{nm}' 사진 삭제 및 홈페이지 재반영 중..."):
                                ok_d, msg_d = delete_file_from_github(
                                    token=saved_token,
                                    repo=repo_def,
                                    branch=branch_def,
                                    rel_path=f"{MENU_PHOTO_REL_DIR}/{slug}.jpg",
                                    commit_message=f"chore(menu-photos): {nm} 사진 삭제",
                                )
                                if ok_d:
                                    st.session_state[photo_cache_key].pop(slug, None)
                                    upd_slugs = set(available_slugs) - {slug}
                                    st.session_state[photo_slugs_key] = upd_slugs
                                    gen = render_homepage_files(ed_menu, info_payload, available_photo_slugs=upd_slugs)
                                    push_files_to_github(
                                        token=saved_token,
                                        repo=repo_def,
                                        branch=branch_def,
                                        files_map={"docs/index.html": gen["index.html"]},
                                        commit_message=f"chore(menu-photos): {nm} 삭제 후 차림표 동기화",
                                    )
                            if ok_d:
                                st.success(f"'{nm}' 사진이 삭제되었습니다.")
                                st.rerun()
                            else:
                                st.error(msg_d)
                    else:
                        st.markdown(f"**⬜ {nm}**")
                        st.caption(f"미등록 · 파일명 `{nm.split('(')[0].strip()}.jpg`")


def _render_hp_sync_tab():
    sync_texts = build_platform_sync_texts(ed_menu, info_payload)

    render_section_banner(
        "A. 최신 차림표 메뉴판 이미지 자동 생성 (JPG)",
        badge="1080 × 1920 세로형",
        subtitle="1번 탭의 최신 메뉴·가격과 2번 탭의 메뉴 사진이 자동 반영됩니다. 티맵·당근·네이버·식신 메뉴판 사진으로 바로 올리세요.",
        accent="amber",
    )
    in_show_photos = st.checkbox(
        "🖼️ 메뉴판 이미지에 등록된 메뉴 사진 썸네일 포함하기",
        value=(len(available_slugs) > 0),
        key="hp_menu_jpg_show_photos",
    )
    photo_bytes_for_jpg: dict[str, bytes] = {}
    if in_show_photos and available_slugs:
        for _, r in ed_menu.iterrows():
            nm = str(r.get("메뉴명", "")).strip()
            if not nm:
                continue
            sl = menu_photo_slug(nm)
            if sl in available_slugs:
                b = load_menu_photo_bytes(sl, site_url=site_url_def, session_cache=st.session_state[photo_cache_key])
                if b:
                    photo_bytes_for_jpg[sl] = b

    mc1, mc2 = st.columns([1.0, 1.3], vertical_alignment="top")
    menu_jpg_bytes = build_menu_board_jpg(
        ed_menu,
        info_payload,
        show_photos=in_show_photos,
        photo_bytes_map=photo_bytes_for_jpg,
    )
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
            "- **자동 반영 (4곳)**: 1·2번 탭에서 배포하면 `bdgrill.kr`(메인·단체·가족·llms + 메뉴별 사진 썸네일) + 구글·Bing·ChatGPT 검색이 자동 동기화됩니다.\n"
            "- **구글·Bing·ChatGPT 꿀팁**: 구글 비즈니스 프로필의 `메뉴 URL`에 `https://bdgrill.kr/#menu`를 걸고 Bing을 구글 연동해 두면 메뉴 바꿀 때 다시 들어갈 필요가 없습니다.\n"
            "- **사진 1장 교체 (티맵·당근)**: 왼쪽 최신 메뉴판 JPG 1장만 교체하면 끝!\n"
            "- **메뉴 리스트·사진 교체 (네이버·카카오·식신)**: 아래 AI 대행 요청 문구를 복사해 Antigravity에 붙여넣으시면 한 번에 동기화할 수 있습니다."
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


def _render_hp_deploy_tab():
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
            _clear_homepage_caches(store_cfg["db_id"])
            st.success("GitHub 배포 설정이 저장되었습니다. 이제 1·2번 탭에서 원클릭 배포를 사용하실 수 있습니다!")
            st.rerun()

    st.divider()
    render_section_banner(
        "2. 생성된 파일 다운로드 및 미리보기",
        badge="HTML · JSON-LD · llms.txt",
        subtitle="현재 편집된 차림표로 생성된 실제 홈페이지 파일입니다.",
        accent="emerald",
    )
    gen_preview = render_homepage_files(ed_menu, info_payload, available_photo_slugs=available_slugs)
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


if tab_photos.open:
    with tab_photos:
        _render_hp_photos_tab()
if tab_sync.open:
    with tab_sync:
        _render_hp_sync_tab()
if tab_deploy.open:
    with tab_deploy:
        _render_hp_deploy_tab()
