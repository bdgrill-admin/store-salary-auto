"""
================================================================================
[파일명] views/staff_docs_upload.py
[역할] 직원 전용 모바일 무로그인 서류(보건증 · 통장사본 · 신분증사본 · 가족관계증명서) 제출 화면
[접속 주소] https://bdgrill.kr/docs?emp=홍길동&tok=... (또는 ?staff_docs=분당그릴)
================================================================================
"""

from __future__ import annotations

import re
from urllib.parse import unquote

import streamlit as st

from staff_alimtalk_utils import load_staff_phone_map
from staff_doc_utils import (
    calc_health_expiry_from_exam,
    load_staff_docs_map,
    save_and_upload_staff_document,
    summarize_latest_docs_for_staff,
    verify_staff_doc_token,
)
from store_registry import (
    DEFAULT_CONTRACT_FOLDER_ID,
    MASTER_DB_ID,
    get_cached_spreadsheet,
    get_db_cache_version,
    kst_today,
    load_all_stores,
    load_store_settings,
)
from ui_styles import mount_auto_input_formatter

st.markdown(
    """
    <style>
        [data-testid="stSidebar"], [data-testid="collapsedControl"],
        header[data-testid="stHeader"], footer { display: none !important; }
        html, body, [data-testid="stAppViewContainer"], [data-testid="stApp"] {
            background-color: #FAF8F4 !important;
        }
        .block-container {
            max-width: 620px !important;
            padding-top: 1.1rem !important;
            padding-bottom: 2.5rem !important;
        }
        .bg-doc-hdr {
            background: #FFFFFF;
            border: 1px solid #CFC5B6;
            border-top: 3px solid #1C1A17;
            border-radius: 10px;
            padding: 16px 18px;
            margin-bottom: 14px;
        }
        .bg-doc-title {
            font-size: 1.2rem;
            font-weight: 800;
            color: #1C1A17;
            letter-spacing: -0.02em;
        }
        .bg-doc-sub {
            font-size: 0.84rem;
            color: #57534E;
            margin-top: 4px;
            line-height: 1.45;
        }
        .st-key-bdg_auto_fmt_hidden {
            position: fixed !important;
            width: 0 !important;
            height: 0 !important;
            overflow: hidden !important;
            pointer-events: none !important;
        }
    </style>
    """,
    unsafe_allow_html=True,
)
mount_auto_input_formatter()


def _resolve_store() -> tuple[str, dict]:
    raw_s = str(st.query_params.get("staff_docs", "") or st.query_params.get("store", "")).strip()
    stores_map = load_all_stores(include_inactive=True)
    if raw_s and raw_s not in ("1", "true", "TRUE"):
        cand = raw_s if raw_s in stores_map else unquote(raw_s).strip()
        if cand in stores_map:
            return cand, stores_map[cand]
    for s_nm, s_inf in stores_map.items():
        if s_inf.get("db_id") == MASTER_DB_ID:
            return s_nm, s_inf
    first_nm = next(iter(stores_map))
    return first_nm, stores_map[first_nm]


@st.cache_data(ttl=90, show_spinner=False)
def _load_active_roster_summary(db_id: str, cache_ver: int = 0) -> list[dict[str, str]]:
    _ = cache_ver
    ss = get_cached_spreadsheet(db_id)
    out: list[dict[str, str]] = []
    try:
        res = ss.values_batch_get(["'파트타임'!A:P", "'정규직'!A:R"])
        vrs = res.get("valueRanges", [])
        tabs = [("파트타임", vrs[0].get("values", []) if len(vrs) >= 1 else []), ("정규직", vrs[1].get("values", []) if len(vrs) >= 2 else [])]
    except Exception:
        tabs = []

    for gubun, rows in tabs:
        if len(rows) < 2:
            continue
        hdr = [str(c).strip() for c in rows[0]]
        nm_i = hdr.index("이름") if "이름" in hdr else -1
        act_i = hdr.index("실근무자") if "실근무자" in hdr else -1
        st_i = hdr.index("상태") if "상태" in hdr else -1
        exp_i = hdr.index("보건증만료일") if "보건증만료일" in hdr else -1
        ph_i = hdr.index("연락처") if "연락처" in hdr else -1
        if nm_i < 0:
            continue
        for r in rows[1:]:
            nm = r[nm_i].strip() if len(r) > nm_i else ""
            act = r[act_i].strip() if (act_i >= 0 and len(r) > act_i) else ""
            st_v = r[st_i].strip() if (st_i >= 0 and len(r) > st_i) else "재직"
            if not nm or st_v == "퇴사":
                continue
            out.append({
                "gubun": gubun,
                "name": nm,
                "actual": act,
                "worker_name": act or nm,
                "health_exp": r[exp_i].strip()[:10] if (exp_i >= 0 and len(r) > exp_i) else "",
                "phone": r[ph_i].strip() if (ph_i >= 0 and len(r) > ph_i) else "",
            })
    return out


store_name, store_info = _resolve_store()
db_id = str(store_info.get("db_id") or MASTER_DB_ID).strip()
folder_id = str(store_info.get("folder_id") or DEFAULT_CONTRACT_FOLDER_ID).strip()
app_cfg = load_store_settings(db_id, store_name)
store_title = str(app_cfg.get("store_title") or store_name).strip()

raw_emp = unquote(str(st.query_params.get("emp", "") or "")).strip()
raw_tok = str(st.query_params.get("tok", "") or "").strip()
focus_type = unquote(str(st.query_params.get("type", "") or "")).strip()

st.markdown(
    (
        '<div class="bg-doc-hdr">'
        f'<div class="bg-doc-title">{store_title} · 직원 보건증 및 인사서류 제출</div>'
        '<div class="bg-doc-sub">별도 로그인 없이 스마트폰 카메라로 촬영하거나 사진·PDF 파일을 선택해 바로 제출하실 수 있습니다.</div>'
        '</div>'
    ),
    unsafe_allow_html=True,
)

done_items = st.session_state.get("_staff_docs_done")
if done_items:
    st.success(f"✅ **{done_items['emp_name']}** 님의 서류({len(done_items['items'])}건) 제출이 완료되었습니다!")
    with st.container(border=True):
        for it in done_items["items"]:
            exp_txt = f" · 보건증 유효만료일 **{it['expiry_date']}** 자동 반영" if it.get("expiry_date") else ""
            st.markdown(f"- ✓ **{it['doc_type']}** (`{it['filename']}`){exp_txt}")
        st.caption("제출하신 서류는 매장 보안 드라이브에 암호화 보관되었으며 매니저/대표에게 자동 전달되었습니다.")
    if st.button("추가 서류 더 제출하기", width="stretch"):
        st.session_state.pop("_staff_docs_done", None)
        st.rerun()
    st.stop()

roster = _load_active_roster_summary(db_id, cache_ver=get_db_cache_version(db_id))
phone_map = load_staff_phone_map(db_id)

token_verified = bool(raw_emp and verify_staff_doc_token(db_id, raw_emp, raw_tok))
matched_rec = None
if raw_emp:
    for rec in roster:
        if raw_emp in (rec["name"], rec["actual"], rec["worker_name"]):
            matched_rec = rec
            break

verified_emp_name = ""
verified_gubun = matched_rec["gubun"] if matched_rec else ""

if token_verified:
    verified_emp_name = raw_emp
    cur_exp = matched_rec["health_exp"] if matched_rec else ""
    exp_badge = f"현재 등록 보건증 만료일: `{cur_exp}`" if cur_exp else "현재 보건증 만료일: **미등록**"
    st.info(f"👤 제출자 확인됨: **{verified_emp_name}** 님 ({exp_badge})")
else:
    with st.container(border=True):
        st.markdown("**1. 본인 확인**")
        worker_options = [r["worker_name"] for r in roster]
        DIRECT_LBL = "+ 직접 성명 입력 (명부 등록 전 신규 입사자)"
        sel_opts = worker_options + [DIRECT_LBL]
        def_idx = worker_options.index(raw_emp) if (raw_emp and raw_emp in worker_options) else 0
        picked = st.selectbox("근무자 성명 선택", options=sel_opts, index=def_idx)
        if picked == DIRECT_LBL:
            typed_nm = st.text_input("본인 성명 입력*", value=raw_emp, placeholder="예: 홍길동").strip()
            last4 = st.text_input("본인 휴대폰 번호 뒤 4자리*", max_chars=4, placeholder="예: 5678").strip()
            if typed_nm and len(re.sub(r"\D", "", last4)) == 4:
                verified_emp_name = typed_nm
        else:
            sel_rec = next((r for r in roster if r["worker_name"] == picked), None)
            reg_ph = (
                (sel_rec["phone"] if sel_rec else "")
                or phone_map.get(picked, "")
                or (phone_map.get(sel_rec["name"], "") if sel_rec else "")
            )
            reg_digits = re.sub(r"\D", "", reg_ph)
            last4 = st.text_input("본인 확인 — 등록된 휴대폰 번호 뒤 4자리 입력*", max_chars=4, placeholder="예: 5678").strip()
            in_d4 = re.sub(r"\D", "", last4)
            if len(in_d4) == 4:
                if not reg_digits or reg_digits[-4:] == in_d4:
                    verified_emp_name = picked
                    verified_gubun = sel_rec["gubun"] if sel_rec else ""
                else:
                    st.error("등록된 휴대폰 번호 뒤 4자리와 일치하지 않습니다. 매니저에게 전용 제출 링크를 요청해 주세요.")

if not verified_emp_name:
    st.caption("성명 선택 및 휴대폰 번호 뒤 4자리를 입력하면 아래 서류 업로드 창이 열립니다.")
    st.stop()

docs_map = load_staff_docs_map(db_id, cache_ver=get_db_cache_version(db_id))
latest_docs = summarize_latest_docs_for_staff(
    docs_map,
    matched_rec["name"] if matched_rec else verified_emp_name,
    matched_rec["actual"] if matched_rec else verified_emp_name,
)
if latest_docs:
    submitted_badges = [f"✓ {dtype} ({info.get('제출일시', '')[:10]})" for dtype, info in latest_docs.items()]
    st.caption("기존 제출 완료 서류: " + " · ".join(submitted_badges))

ALLOWED_EXT = ["jpg", "jpeg", "png", "webp", "pdf"]

with st.form("staff_mobile_docs_submit_form"):
    st.markdown("#### 📎 제출할 서류 촬영 또는 파일 선택")
    st.caption("필요한 서류만 선택해 올리시면 됩니다. (스마트폰에서는 '파일 선택 → 사진 찍기/사진 보관함' 선택)")

    st.markdown("**① 보건증 (건강진단결과서)**")
    health_file = st.file_uploader(
        "보건증 앞면(성명 · 판정/검진일이 잘 보이게 촬영) 또는 정부24 PDF",
        type=ALLOWED_EXT,
        key="up_doc_health",
    )
    exam_dt = st.date_input(
        "보건증에 적힌 '검진일(또는 판정일)' 선택 (유효기간 1년 자동 계산)",
        value=kst_today(),
        max_value=kst_today(),
        key="up_doc_exam_dt",
    )
    preview_exp = calc_health_expiry_from_exam(exam_dt)
    st.caption(f"💡 보건증 파일을 첨부하면 만료일이 **`{preview_exp}`** 로 자동 등록됩니다.")

    if focus_type != "보건증":
        st.divider()
        st.markdown("**② 입금계좌 통장사본 · 신분증 사본 (급여 이체 및 세무신고용)**")
        bank_file = st.file_uploader(
            "통장사본 또는 모바일뱅킹 계좌개설확인서 캡처 (선택)",
            type=ALLOWED_EXT,
            key="up_doc_bank",
        )
        id_file = st.file_uploader(
            "신분증(주민등록증 · 운전면허증) 앞면 사본 (선택)",
            type=ALLOWED_EXT,
            key="up_doc_id",
        )
        with st.expander("연소근로자(만 18세 미만) 가족관계증명서 / 기타 서류 제출 (해당자만)"):
            fam_file = st.file_uploader(
                "가족관계증명서 사진 또는 PDF",
                type=ALLOWED_EXT,
                key="up_doc_fam",
            )
            etc_file = st.file_uploader(
                "기타 추가 서류",
                type=ALLOWED_EXT,
                key="up_doc_etc",
            )
    else:
        with st.expander("통장사본 · 신분증 · 가족관계증명서도 함께 제출하기 (선택)"):
            bank_file = st.file_uploader("통장사본 / 계좌화면 캡처", type=ALLOWED_EXT, key="up_doc_bank")
            id_file = st.file_uploader("신분증 사본", type=ALLOWED_EXT, key="up_doc_id")
            fam_file = st.file_uploader("가족관계증명서 (만 18세 미만)", type=ALLOWED_EXT, key="up_doc_fam")
            etc_file = None

    memo_in = st.text_input("전달 메모 (선택)", placeholder="예: 보건소 재발급본 제출합니다")
    submit_docs = st.form_submit_button("📤 선택한 서류 제출하기", type="primary", width="stretch")

if submit_docs:
    queue: list[tuple[str, object, str, str]] = []
    if health_file is not None:
        ex_s = exam_dt.strftime("%Y-%m-%d")
        queue.append(("보건증", health_file, ex_s, calc_health_expiry_from_exam(exam_dt)))
    if bank_file is not None:
        queue.append(("통장사본", bank_file, "", ""))
    if id_file is not None:
        queue.append(("신분증사본", id_file, "", ""))
    if fam_file is not None:
        queue.append(("가족관계증명서", fam_file, "", ""))
    if etc_file is not None:
        queue.append(("기타서류", etc_file, "", ""))

    if not queue:
        st.error("제출할 서류 사진 또는 PDF 파일을 최소 1개 이상 선택해 주세요.")
    else:
        saved_results = []
        target_roster_name = matched_rec["name"] if matched_rec else verified_emp_name
        with st.spinner(f"서류 {len(queue)}건을 보안 드라이브에 저장하고 명부에 반영 중입니다..."):
            try:
                for dtype, f_obj, ex_s, exp_s in queue:
                    res = save_and_upload_staff_document(
                        db_id=db_id,
                        store_name=store_name,
                        folder_id=folder_id,
                        emp_name=target_roster_name,
                        gubun=verified_gubun,
                        doc_type=dtype,
                        raw_bytes=f_obj.getvalue(),
                        orig_filename=f_obj.name,
                        exam_date=ex_s,
                        expiry_date=exp_s,
                        source_label="모바일링크(bdgrill.kr/docs)",
                        memo=memo_in,
                        send_telegram=True,
                    )
                    saved_results.append({"doc_type": dtype, **res})
                st.session_state["_staff_docs_done"] = {
                    "emp_name": verified_emp_name,
                    "items": saved_results,
                }
                st.rerun()
            except Exception as exc:
                st.error(f"서류 업로드 중 오류가 발생했습니다: {exc}")
