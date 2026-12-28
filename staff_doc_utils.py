"""
================================================================================
[파일명] staff_doc_utils.py
[역할] 직원 채용·위생 필수서류(보건증 · 통장사본 · 신분증사본 · 가족관계증명서) 온라인 수집,
       스마트폰 사진 자동 회전보정·PDF 변환, 구글 드라이브 자동 정리 및 명부 만료일 동기화 모듈
[핵심 원칙]
  1. 로그인 불필요: HMAC 서명 토큰(tok) 또는 본인 휴대폰 뒤 4자리 검증만으로 15초 내 모바일 제출
  2. 무중단 구글 드라이브 보관:
     - Apps Script 신규 'upload_doc'(직원별 하위폴더 자동 분류) 우선 호출
     - 기존 배포된 Apps Script('upload_pdf')와도 100% 하위 호환되도록 이미지→A4 스탬프 PDF 자동 변환 지원
  3. 비파괴 DB 연동:
     - 기존 '파트타임'·'정규직' 컬럼 구조를 전혀 변경하지 않고 '직원서류' 전용 시트에 이력·링크 영구 기록
     - 보건증 제출 시 '검진일 + 1년' 만료일을 해당 직원 명부 '보건증만료일' 셀에 즉시 자동 반영
================================================================================
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import io
import json
import os
import re
from urllib.parse import urlencode

import gspread
import requests
import streamlit as st
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from store_registry import (
    DEFAULT_CONTRACT_FOLDER_ID,
    MASTER_DB_ID,
    bump_db_cache_version,
    col_index_to_letter,
    dispatch_telegram_alert,
    get_cached_spreadsheet,
    get_secret,
    kst_now,
    kst_today,
    load_store_settings,
)

BRAND_DOCS_URL = "https://bdgrill.kr/docs"
STAFF_DOCS_TAB = "직원서류"

STAFF_DOCS_HEADERS = [
    "서류ID",
    "제출일시",
    "구분",
    "직원명",
    "서류종류",
    "검진일",
    "만료일",
    "드라이브링크",
    "파일명",
    "제출경로",
    "메모",
]

DOC_TYPE_LABELS: dict[str, str] = {
    "보건증": "보건증 (건강진단결과서)",
    "근로계약서": "근로계약서 (서면·종이 계약서 스캔본)",
    "통장사본": "통장사본 (입금계좌 확인용)",
    "신분증사본": "신분증 사본 (세무신고 본인확인용)",
    "가족관계증명서": "가족관계증명서 (연소근로자 필수)",
    "기타서류": "기타 인사서류",
}


def _register_pdf_fonts() -> tuple[str, str]:
    reg_candidates = [
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
        "C:/Windows/Fonts/malgun.ttf",
    ]
    bold_candidates = [
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf",
        "C:/Windows/Fonts/malgunbd.ttf",
    ]
    reg_f, bold_f = "Helvetica", "Helvetica-Bold"
    for p in reg_candidates:
        if os.path.exists(p):
            try:
                pdfmetrics.registerFont(TTFont("DocKorFont", p))
                reg_f = "DocKorFont"
                break
            except Exception:
                pass
    for p in bold_candidates:
        if os.path.exists(p):
            try:
                pdfmetrics.registerFont(TTFont("DocKorFontBold", p))
                bold_f = "DocKorFontBold"
                break
            except Exception:
                pass
    if reg_f == "DocKorFont" and bold_f == "Helvetica-Bold":
        bold_f = "DocKorFont"
    return reg_f, bold_f


def _doc_token_secret(db_id: str) -> bytes:
    clean_db = str(db_id or MASTER_DB_ID).strip() or MASTER_DB_ID
    webhook_sec = ""
    try:
        cfg = load_store_settings(clean_db)
        webhook_sec = str(cfg.get("payment_webhook_secret", "") or "").strip()
    except Exception:
        webhook_sec = ""
    seed = webhook_sec or get_secret("PAYMENT_WEBHOOK_SECRET", "") or MASTER_DB_ID
    return f"bdgrill-doc-v1:{seed}:{clean_db}".encode("utf-8")


def make_staff_doc_token(db_id: str, emp_name: str) -> str:
    """직원별 서류 제출 링크 위변조 방지를 위한 12자리 HMAC 토큰을 생성합니다."""
    clean_nm = str(emp_name or "").strip()
    if not clean_nm:
        return ""
    digest = hmac.new(
        _doc_token_secret(str(db_id or MASTER_DB_ID).strip()),
        clean_nm.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:12]


def verify_staff_doc_token(db_id: str, emp_name: str, token: str) -> bool:
    clean_nm = str(emp_name or "").strip()
    clean_tok = str(token or "").strip().lower()
    if not clean_nm or not clean_tok:
        return False
    expected = make_staff_doc_token(db_id, clean_nm).lower()
    return hmac.compare_digest(expected, clean_tok)


def build_brand_docs_query(
    *,
    db_id: str = MASTER_DB_ID,
    store_name: str = "분당그릴",
    emp_name: str = "",
    doc_focus: str = "",
) -> str:
    params: dict[str, str] = {}
    sname = str(store_name or "분당그릴").strip()
    if sname and sname != "분당그릴":
        params["store"] = sname
    clean_nm = str(emp_name or "").strip()
    if clean_nm:
        params["emp"] = clean_nm
        params["tok"] = make_staff_doc_token(db_id, clean_nm)
    if str(doc_focus or "").strip():
        params["type"] = str(doc_focus).strip()
    return urlencode(params)


def build_brand_docs_url(
    *,
    db_id: str = MASTER_DB_ID,
    store_name: str = "분당그릴",
    emp_name: str = "",
    doc_focus: str = "",
) -> str:
    q = build_brand_docs_query(
        db_id=db_id,
        store_name=store_name,
        emp_name=emp_name,
        doc_focus=doc_focus,
    )
    return f"{BRAND_DOCS_URL}?{q}" if q else BRAND_DOCS_URL


def calc_health_expiry_from_exam(exam_date: datetime.date | str) -> str:
    """식품위생법 건강진단결과서 유효기간(판정·검진일로부터 1년)을 YYYY-MM-DD로 계산합니다."""
    if isinstance(exam_date, str):
        s = exam_date.strip()[:10]
        if not s:
            return ""
        exam_dt = datetime.date.fromisoformat(s)
    else:
        exam_dt = exam_date
    try:
        exp_dt = exam_dt.replace(year=exam_dt.year + 1)
    except ValueError:
        # 윤년 2월 29일 검진 시 익년 2월 28일
        exp_dt = exam_dt + datetime.timedelta(days=365)
    return exp_dt.strftime("%Y-%m-%d")


def convert_upload_to_stamped_pdf(
    raw_bytes: bytes,
    orig_filename: str,
    *,
    store_title: str,
    emp_name: str,
    doc_type: str,
    meta_note: str = "",
) -> bytes:
    """
    업로드된 원본이 PDF이면 그대로 검증 후 반환하고,
    스마트폰 촬영 이미지(JPG/PNG/WEBP 등)이면 EXIF 회전을 자동 보정한 뒤
    상단에 직원명·서류명·제출일시 헤더가 찍힌 깔끔한 A4 PDF로 변환합니다.
    """
    fname_low = str(orig_filename or "").strip().lower()
    if fname_low.endswith(".pdf") or raw_bytes[:5] == b"%PDF-":
        return raw_bytes

    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[3])
        img = bg
    else:
        img = img.convert("RGB")

    max_dim = 1800
    if max(img.size) > max_dim:
        ratio = max_dim / float(max(img.size))
        new_sz = (max(1, int(img.width * ratio)), max(1, int(img.height * ratio)))
        img = img.resize(new_sz, Image.Resampling.LANCZOS)

    img_buf = io.BytesIO()
    img.save(img_buf, format="JPEG", quality=86, optimize=True)
    img_buf.seek(0)

    reg_f, bold_f = _register_pdf_fonts()
    pdf_buf = io.BytesIO()
    page_w, page_h = A4
    c = canvas.Canvas(pdf_buf, pagesize=A4)

    now_str = kst_now().strftime("%Y-%m-%d %H:%M")
    c.setFillColorRGB(0.97, 0.98, 0.99)
    c.rect(28, page_h - 76, page_w - 56, 48, stroke=0, fill=1)
    c.setStrokeColorRGB(0.80, 0.84, 0.88)
    c.rect(28, page_h - 76, page_w - 56, 48, stroke=1, fill=0)

    c.setFillColorRGB(0.06, 0.09, 0.16)
    c.setFont(bold_f, 11)
    c.drawString(38, page_h - 48, f"[{store_title}] 직원 인사·위생 증빙서류 — {emp_name} ({doc_type})")
    c.setFillColorRGB(0.28, 0.33, 0.41)
    c.setFont(reg_f, 9)
    sub_line = f"제출일시: {now_str}" + (f"  |  {meta_note}" if meta_note else "")
    c.drawString(38, page_h - 65, sub_line)

    avail_w = page_w - 64
    avail_h = page_h - 118
    scale = min(avail_w / float(img.width), avail_h / float(img.height))
    draw_w = img.width * scale
    draw_h = img.height * scale
    draw_x = (page_w - draw_w) / 2.0
    draw_y = 28 + (avail_h - draw_h) / 2.0

    c.drawImage(ImageReader(img_buf), draw_x, draw_y, width=draw_w, height=draw_h)
    c.save()
    return pdf_buf.getvalue()


def _upload_bytes_to_drive(
    *,
    pdf_bytes: bytes,
    filename: str,
    emp_name: str,
    doc_type: str,
    app_cfg: dict,
    folder_id: str,
) -> str:
    webapp_url = str(app_cfg.get("drive_webapp_url", "") or "").strip()
    if not webapp_url:
        raise RuntimeError("환경설정에 구글 드라이브 연동 웹앱 URL(drive_webapp_url)이 설정되어 있지 않습니다.")

    target_folder_id = str(folder_id or DEFAULT_CONTRACT_FOLDER_ID).strip() or DEFAULT_CONTRACT_FOLDER_ID
    secret_key = str(app_cfg.get("payment_webhook_secret", "") or "").strip()
    b64_str = base64.b64encode(pdf_bytes).decode("utf-8")

    # 1차: 직원별 하위폴더('직원서류함/{직원명}')로 자동 정리하는 신규 upload_doc 액션 시도
    doc_payload = {
        "action": "upload_doc",
        "secretKey": secret_key,
        "folderId": target_folder_id,
        "subFolderName": f"직원서류함_{emp_name}",
        "docType": doc_type,
        "filename": filename,
        "mimeType": "application/pdf",
        "base64Data": b64_str,
    }
    res = requests.post(
        webapp_url,
        data=json.dumps(doc_payload),
        headers={"Content-Type": "text/plain; charset=utf-8"},
        allow_redirects=True,
        timeout=35,
    )
    try:
        res_json = res.json()
    except Exception:
        raise RuntimeError(f"구글 드라이브 웹앱 응답 오류 (HTTP {res.status_code})")

    if res_json.get("ok") and res_json.get("url"):
        return str(res_json["url"])

    # 2차 폴백: 기존 배포된 Apps Script('upload_pdf'만 지원하는 버전)와 무중단 하위 호환
    err_txt = str(res_json.get("error") or "")
    if "지원하지 않는 action" in err_txt or not res_json.get("ok"):
        fallback_payload = {
            "action": "upload_pdf",
            "secretKey": secret_key,
            "folderId": target_folder_id,
            "filename": filename,
            "base64Data": b64_str,
        }
        res2 = requests.post(
            webapp_url,
            data=json.dumps(fallback_payload),
            headers={"Content-Type": "text/plain; charset=utf-8"},
            allow_redirects=True,
            timeout=35,
        )
        res2_json = res2.json()
        if res2_json.get("ok") and res2_json.get("url"):
            return str(res2_json["url"])
        raise RuntimeError(f"구글 드라이브 업로드 실패: {res2_json.get('error') or err_txt}")

    raise RuntimeError(f"구글 드라이브 업로드 실패: {err_txt}")


@st.cache_resource
def _staff_docs_ws_cache() -> dict:
    """db_id별 검증된 '직원서류' 워크시트와 헤더를 캐시해 매 요청마다 row_values(1) 호출을 생략합니다."""
    return {}


def _ensure_staff_docs_worksheet(ss) -> tuple[object, list[str]]:
    db_key = str(getattr(ss, "id", "") or "")
    ws_cache = _staff_docs_ws_cache()
    if db_key and db_key in ws_cache:
        return ws_cache[db_key]

    try:
        ws = ss.worksheet(STAFF_DOCS_TAB)
        hdr = [str(c).strip() for c in ws.row_values(1)]
        if not hdr:
            hdr = list(STAFF_DOCS_HEADERS)
            ws.update(range_name="A1", values=[hdr], value_input_option="RAW")
        elif len(hdr) < len(STAFF_DOCS_HEADERS):
            missing = [c for c in STAFF_DOCS_HEADERS if c not in hdr]
            if missing:
                hdr = hdr + missing
                if ws.col_count < len(hdr):
                    ws.add_cols(len(hdr) - ws.col_count)
                ws.update(range_name="A1", values=[hdr], value_input_option="RAW")
    except gspread.WorksheetNotFound:
        ws = ss.add_worksheet(title=STAFF_DOCS_TAB, rows=500, cols=len(STAFF_DOCS_HEADERS))
        hdr = list(STAFF_DOCS_HEADERS)
        ws.update(range_name="A1", values=[hdr], value_input_option="RAW")

    if db_key:
        ws_cache[db_key] = (ws, hdr)
    return ws, hdr


def _sync_health_expiry_to_roster(ss, emp_name: str, expiry_iso: str) -> str:
    """파트타임·정규직 명부에서 직원(이름 또는 실근무자, 재직 우선)을 찾아 보건증만료일을 즉시 갱신합니다."""
    clean_nm = str(emp_name or "").strip()
    clean_exp = str(expiry_iso or "").strip()[:10]
    if not clean_nm or not clean_exp:
        return ""

    titles = {w.title.strip() for w in ss.worksheets()}
    for tab in ("파트타임", "정규직"):
        if tab not in titles:
            continue
        ws = ss.worksheet(tab)
        rows = ws.get_all_values()
        if len(rows) < 2:
            continue
        hdr = [str(c).strip() for c in rows[0]]
        if "이름" not in hdr:
            continue
        if "보건증만료일" not in hdr:
            hdr.append("보건증만료일")
            if ws.col_count < len(hdr):
                ws.add_cols(len(hdr) - ws.col_count)
            ws.update(range_name=f"{col_index_to_letter(len(hdr))}1", values=[["보건증만료일"]], value_input_option="RAW")

        nm_i = hdr.index("이름")
        act_i = hdr.index("실근무자") if "실근무자" in hdr else -1
        st_i = hdr.index("상태") if "상태" in hdr else -1
        exp_i = hdr.index("보건증만료일")

        active_row = None
        fallback_row = None
        for idx, r in enumerate(rows[1:], start=2):
            r_nm = r[nm_i].strip() if len(r) > nm_i else ""
            r_act = r[act_i].strip() if (act_i >= 0 and len(r) > act_i) else ""
            r_st = r[st_i].strip() if (st_i >= 0 and len(r) > st_i) else "재직"
            if clean_nm in (r_nm, r_act):
                if r_st != "퇴사":
                    active_row = idx
                    break
                if fallback_row is None:
                    fallback_row = idx

        target_r = active_row or fallback_row
        if target_r:
            col_let = col_index_to_letter(exp_i + 1)
            ws.update(range_name=f"{col_let}{target_r}", values=[[clean_exp]], value_input_option="RAW")
            return tab
    return ""


def save_and_upload_staff_document(
    *,
    db_id: str,
    store_name: str,
    folder_id: str = "",
    emp_name: str,
    gubun: str = "",
    doc_type: str,
    raw_bytes: bytes,
    orig_filename: str,
    exam_date: str = "",
    expiry_date: str = "",
    source_label: str = "모바일제출",
    memo: str = "",
    send_telegram: bool = True,
) -> dict[str, str]:
    """
    직원 서류 1건을 PDF 스탬프 변환 → 구글 드라이브 업로드 → '직원서류' 시트 기록 →
    (보건증인 경우) 직원 명부 '보건증만료일' 자동 동기화까지 원스톱 수행합니다.
    """
    clean_db = str(db_id or MASTER_DB_ID).strip() or MASTER_DB_ID
    clean_nm = str(emp_name or "").strip()
    clean_type = str(doc_type or "기타서류").strip()
    if not clean_nm:
        raise ValueError("직원 성명이 비어 있습니다.")
    if not raw_bytes:
        raise ValueError("업로드할 파일 데이터가 없습니다.")

    app_cfg = load_store_settings(clean_db, store_name)
    store_title = str(app_cfg.get("store_title") or store_name or "분당그릴").strip()

    clean_exam = str(exam_date or "").strip()[:10]
    clean_exp = str(expiry_date or "").strip()[:10]
    if clean_type == "보건증" and clean_exam and not clean_exp:
        clean_exp = calc_health_expiry_from_exam(clean_exam)

    meta_parts = []
    if clean_exam:
        meta_parts.append(f"검진일: {clean_exam}")
    if clean_exp:
        meta_parts.append(f"만료일: {clean_exp}")
    if source_label:
        meta_parts.append(f"경로: {source_label}")
    meta_note = " / ".join(meta_parts)

    pdf_bytes = convert_upload_to_stamped_pdf(
        raw_bytes,
        orig_filename,
        store_title=store_title,
        emp_name=clean_nm,
        doc_type=clean_type,
        meta_note=meta_note,
    )

    now_dt = kst_now()
    date_tag = now_dt.strftime("%Y%m%d")
    safe_nm = re.sub(r"[^\w가-힣-]", "", clean_nm) or "직원"
    safe_tp = re.sub(r"[^\w가-힣-]", "", clean_type) or "서류"
    exp_suffix = f"_만료{clean_exp}" if (clean_type == "보건증" and clean_exp) else ""
    drive_filename = f"{date_tag}_{safe_nm}_{safe_tp}{exp_suffix}.pdf"

    drive_url = _upload_bytes_to_drive(
        pdf_bytes=pdf_bytes,
        filename=drive_filename,
        emp_name=clean_nm,
        doc_type=clean_type,
        app_cfg=app_cfg,
        folder_id=folder_id or DEFAULT_CONTRACT_FOLDER_ID,
    )

    ss = get_cached_spreadsheet(clean_db)
    ws, hdr = _ensure_staff_docs_worksheet(ss)
    doc_id = f"DOC-{now_dt.strftime('%Y%m%d%H%M%S')}-{hashlib.md5((clean_nm + clean_type).encode('utf-8')).hexdigest()[:4].upper()}"
    now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    synced_tab = ""
    if clean_type == "보건증" and clean_exp:
        synced_tab = _sync_health_expiry_to_roster(ss, clean_nm, clean_exp)

    final_gubun = str(gubun or synced_tab or "").strip()
    row_dict = {
        "서류ID": doc_id,
        "제출일시": now_iso,
        "구분": final_gubun,
        "직원명": clean_nm,
        "서류종류": clean_type,
        "검진일": clean_exam,
        "만료일": clean_exp,
        "드라이브링크": drive_url,
        "파일명": drive_filename,
        "제출경로": source_label,
        "메모": str(memo or "").strip(),
    }
    ws.append_row([str(row_dict.get(h, "")) for h in (hdr or STAFF_DOCS_HEADERS)], value_input_option="RAW")

    bump_db_cache_version(clean_db)
    load_staff_docs_map.clear()

    if send_telegram:
        exp_line = f"\n• 검진/만료일: {clean_exam or '-'} ➔ {clean_exp} (명부 자동반영 완료)" if (clean_type == "보건증" and clean_exp) else ""
        tg_msg = (
            f"📎 [{store_title} 직원 서류 온라인 제출 완료]\n"
            f"• 직원명: {clean_nm}" + (f" ({final_gubun})" if final_gubun else "") + "\n"
            f"• 서류종류: {clean_type} ({source_label}){exp_line}\n"
            f"• 드라이브 원본: {drive_url}"
        )
        dispatch_telegram_alert(app_cfg, "tg_target_health" if clean_type == "보건증" else "tg_target_contract", tg_msg, default_target="대표")

    return {
        "doc_id": doc_id,
        "drive_url": drive_url,
        "filename": drive_filename,
        "expiry_date": clean_exp,
        "synced_tab": synced_tab,
    }


def parse_staff_docs_rows(rows: list[list[str]]) -> dict[str, list[dict[str, str]]]:
    """'직원서류' 시트 원시 행 배열에서 직원별 서류(제출완료 + 카톡요청 + 기존계약확인 이력 포함) 맵을 최신순으로 파싱합니다."""
    out: dict[str, list[dict[str, str]]] = {}
    if len(rows) < 2:
        return out
    hdr = [str(c).strip() for c in rows[0]]
    records = []
    for idx, r in enumerate(rows[1:], start=2):
        rec = {hdr[i]: (str(r[i]).strip() if i < len(r) else "") for i in range(len(hdr)) if hdr[i]}
        nm = rec.get("직원명", "").strip()
        has_file = bool(rec.get("드라이브링크", "").strip())
        src_lbl = rec.get("제출경로", "").strip()
        is_tracked_event = src_lbl in ("카톡요청", "기존계약확인", "기존계약해제")
        if nm and (has_file or is_tracked_event):
            rec["_row"] = str(idx)
            records.append(rec)
    records.sort(key=lambda x: (x.get("제출일시", ""), int(x.get("_row", "0"))), reverse=True)
    for rec in records:
        out.setdefault(rec["직원명"], []).append(rec)
    return out


def record_legacy_contract_confirmations(
    *,
    db_id: str,
    entries: list[dict],
    confirmed: bool = True,
) -> int:
    """
    전자계약 도입 전 종이/기존 계약서를 이미 작성한 직원을 '기존계약확인'으로 일괄(또는 단건) 기록하거나 해제합니다.
    entries 원소: {"emp_name": str, "gubun": str, "note": str}
    """
    clean_db = str(db_id or MASTER_DB_ID).strip() or MASTER_DB_ID
    if not entries:
        return 0
    ss = get_cached_spreadsheet(clean_db)
    ws, hdr = _ensure_staff_docs_worksheet(ss)
    use_hdr = hdr or STAFF_DOCS_HEADERS
    now_dt = kst_now()
    now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
    ts_tag = now_dt.strftime("%Y%m%d%H%M%S")
    src_val = "기존계약확인" if confirmed else "기존계약해제"
    default_note = "기존(서면) 근로계약 체결 확인" if confirmed else "기존계약 확인 표시 해제"

    rows_to_add = []
    for idx, ent in enumerate(entries, start=1):
        clean_nm = str(ent.get("emp_name") or "").strip()
        if not clean_nm:
            continue
        r_map = {
            "서류ID": f"LCON-{ts_tag}-{idx}",
            "제출일시": now_iso,
            "구분": str(ent.get("gubun") or "").strip(),
            "직원명": clean_nm,
            "서류종류": "근로계약서",
            "검진일": "",
            "만료일": "",
            "드라이브링크": "",
            "파일명": "",
            "제출경로": src_val,
            "메모": str(ent.get("note") or default_note).strip(),
        }
        rows_to_add.append([str(r_map.get(h, "")) for h in use_hdr])

    if rows_to_add:
        ws.append_rows(rows_to_add, value_input_option="RAW")
        bump_db_cache_version(clean_db)
        load_staff_docs_map.clear()
    return len(rows_to_add)


def extract_legacy_contract_map(docs_map: dict[str, list[dict[str, str]]]) -> dict[str, dict[str, str]]:
    """
    '직원서류' 맵에서 서류종류='근로계약서'인 최신 상태를 추출합니다.
    반환: {직원명: {"state": "pdf" | "legacy", "drive_url": str, "ts": str}}
    """
    res: dict[str, dict[str, str]] = {}
    for emp_nm, ev_list in (docs_map or {}).items():
        for ev in ev_list:
            if str(ev.get("서류종류", "")).strip() != "근로계약서":
                continue
            d_url = str(ev.get("드라이브링크", "")).strip()
            src = str(ev.get("제출경로", "")).strip()
            if d_url:
                res[emp_nm] = {"state": "pdf", "drive_url": d_url, "ts": str(ev.get("제출일시", ""))}
                break
            if src == "기존계약확인":
                res[emp_nm] = {"state": "legacy", "drive_url": "", "ts": str(ev.get("제출일시", ""))}
                break
            if src == "기존계약해제":
                break
    return res


def record_staff_doc_requests_batch(
    *,
    db_id: str,
    entries: list[dict],
) -> None:
    """
    다수 직원에게 서류 제출 링크 카톡을 일괄 발송했을 때 단 1회 append_rows로 '카톡요청' 진행상태를 기록합니다.
    entries 원소: {"emp_name": str, "doc_types": list[str], "gubun": str, "note": str}
    """
    clean_db = str(db_id or MASTER_DB_ID).strip() or MASTER_DB_ID
    if not entries:
        return
    try:
        ss = get_cached_spreadsheet(clean_db)
        ws, hdr = _ensure_staff_docs_worksheet(ss)
        use_hdr = hdr or STAFF_DOCS_HEADERS
        now_dt = kst_now()
        now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")
        ts_tag = now_dt.strftime("%Y%m%d%H%M%S")
        rows_to_add = []
        seq = 0
        for ent in entries:
            clean_nm = str(ent.get("emp_name") or "").strip()
            clean_types = [str(t).strip() for t in (ent.get("doc_types") or []) if str(t).strip()]
            if not clean_nm or not clean_types:
                continue
            gubun_s = str(ent.get("gubun") or "").strip()
            note_s = str(ent.get("note") or "카톡 링크 발송").strip()
            for dt in clean_types:
                seq += 1
                r_map = {
                    "서류ID": f"REQ-{ts_tag}-{seq}",
                    "제출일시": now_iso,
                    "구분": gubun_s,
                    "직원명": clean_nm,
                    "서류종류": dt,
                    "검진일": "",
                    "만료일": "",
                    "드라이브링크": "",
                    "파일명": "",
                    "제출경로": "카톡요청",
                    "메모": note_s,
                }
                rows_to_add.append([str(r_map.get(h, "")) for h in use_hdr])
        if rows_to_add:
            ws.append_rows(rows_to_add, value_input_option="RAW")
            bump_db_cache_version(clean_db)
            load_staff_docs_map.clear()
    except Exception:
        pass


def record_staff_doc_requests(
    *,
    db_id: str,
    emp_name: str,
    doc_types: list[str],
    gubun: str = "",
    note: str = "카톡 링크 발송",
) -> None:
    """직원에게 서류 제출 링크 카톡(문자)을 발송했을 때 '직원서류' 시트에 '카톡요청' 진행상태를 기록합니다."""
    record_staff_doc_requests_batch(
        db_id=db_id,
        entries=[{
            "emp_name": emp_name,
            "doc_types": doc_types,
            "gubun": gubun,
            "note": note,
        }],
    )


@st.cache_data(ttl=90, show_spinner=False)
def load_staff_docs_map(db_id: str, cache_ver: int = 0) -> dict[str, list[dict[str, str]]]:
    """
    '직원서류' 시트에서 직원별 서류(제출완료 + 요청중 이력) 목록을 최신순으로 묶어 반환합니다.
    """
    _ = cache_ver
    if not db_id:
        return {}
    try:
        ss = get_cached_spreadsheet(db_id)
        rows = ss.values_get(f"'{STAFF_DOCS_TAB}'!A:K").get("values", [])
        return parse_staff_docs_rows(rows)
    except Exception:
        return {}


def summarize_latest_docs_for_staff(
    docs_map: dict[str, list[dict[str, str]]],
    emp_name: str,
    actual_name: str = "",
) -> dict[str, dict[str, str]]:
    """해당 직원(예금주명 + 실근무자명 통합)의 실제 업로드된(드라이브링크 보유) 서류종류별 최신본 1개씩을 반환합니다."""
    merged_list: list[dict[str, str]] = []
    for key in {str(emp_name or "").strip(), str(actual_name or "").strip()}:
        if key and key in docs_map:
            merged_list.extend(x for x in docs_map[key] if str(x.get("드라이브링크", "")).strip())
    merged_list.sort(key=lambda x: x.get("제출일시", ""), reverse=True)
    latest_by_type: dict[str, dict[str, str]] = {}
    for item in merged_list:
        dtype = str(item.get("서류종류", "")).strip()
        if dtype and dtype not in latest_by_type:
            latest_by_type[dtype] = item
    return latest_by_type


def summarize_doc_progress_for_staff(
    docs_map: dict[str, list[dict[str, str]]],
    emp_name: str,
    actual_name: str = "",
    health_expiry: str = "",
) -> dict:
    """
    직원별 서류 진행상태(미요청/미제출 ➔ 📤 요청중 ➔ ✅ 제출완료)를 서류종류별로 집계해
    1) 명부 테이블용 알약 배지 리스트(roster_pills)와
    2) 직원 상세 팝업용 상태 카드 목록(items)을 반환합니다.
    """
    short_lbl = {
        "보건증": "보건증",
        "통장사본": "통장",
        "신분증사본": "신분증",
        "가족관계증명서": "가족",
        "기타서류": "기타",
    }
    all_events: list[dict[str, str]] = []
    for key in {str(emp_name or "").strip(), str(actual_name or "").strip()}:
        if key and key in docs_map:
            all_events.extend(docs_map[key])
    all_events.sort(key=lambda x: x.get("제출일시", ""), reverse=True)

    latest_upload: dict[str, dict[str, str]] = {}
    latest_req: dict[str, dict[str, str]] = {}
    for ev in all_events:
        dt = str(ev.get("서류종류", "")).strip()
        if not dt:
            continue
        if str(ev.get("드라이브링크", "")).strip():
            if dt not in latest_upload:
                latest_upload[dt] = ev
        elif str(ev.get("제출경로", "")).strip() == "카톡요청":
            if dt not in latest_req:
                latest_req[dt] = ev

    base_types = ["보건증", "통장사본", "신분증사본"]
    for extra_t in ("가족관계증명서", "기타서류"):
        if extra_t in latest_upload or extra_t in latest_req:
            base_types.append(extra_t)

    items = []
    roster_pills = []
    clean_hexp = str(health_expiry or "").strip()[:10]

    for dt in base_types:
        up = latest_upload.get(dt)
        rq = latest_req.get(dt)
        up_ts = up.get("제출일시", "") if up else ""
        rq_ts = rq.get("제출일시", "") if rq else ""
        s_lbl = short_lbl.get(dt, dt)

        # 업로드 후 재요청(예: 1년 뒤 보건증 갱신 카톡 재발송)된 경우 '갱신요청중'도 표시
        if rq and (not up or rq_ts > up_ts):
            md_hm = rq_ts[5:16] if len(rq_ts) >= 16 else rq_ts
            items.append({
                "doc_type": dt,
                "short": s_lbl,
                "state": "requested",
                "badge": f"📤 요청중 ({rq_ts[5:10] if len(rq_ts) >= 10 else '발송됨'})",
                "detail": f"{md_hm} 카톡 제출링크 발송됨 · 직원 업로드 대기 중",
                "drive_url": up.get("드라이브링크", "") if up else "",
            })
            roster_pills.append({
                "label": f"📤{s_lbl}요청",
                "state": "req",
                "title": f"{dt}: {md_hm} 카톡 요청됨 (제출 대기 중)",
            })
        elif up:
            md_d = up_ts[:10]
            exp_note = f" · 만료 {up['만료일']}" if (dt == "보건증" and up.get("만료일")) else ""
            items.append({
                "doc_type": dt,
                "short": s_lbl,
                "state": "done",
                "badge": f"✅ 제출완료 ({md_d})",
                "detail": f"{up_ts[:16]} 온라인 접수{exp_note}",
                "drive_url": up.get("드라이브링크", ""),
            })
            roster_pills.append({
                "label": f"✓{s_lbl}",
                "state": "done",
                "title": f"{dt}: {md_d} 제출 완료 (드라이브 보관됨)",
            })
        elif dt == "보건증" and clean_hexp:
            items.append({
                "doc_type": dt,
                "short": s_lbl,
                "state": "date_only",
                "badge": f"✓ 만료일 등록 ({clean_hexp})",
                "detail": "명부에 만료일은 등록됨 (사본 파일은 미첨부)",
                "drive_url": "",
            })
        else:
            items.append({
                "doc_type": dt,
                "short": s_lbl,
                "state": "missing",
                "badge": "⚪ 미요청 · 미제출",
                "detail": "아직 온라인 요청 및 제출 내역이 없습니다",
                "drive_url": "",
            })

    done_cnt = sum(1 for x in items if x["state"] in ("done", "date_only"))
    req_cnt = sum(1 for x in items if x["state"] == "requested")
    return {
        "items": items,
        "roster_pills": roster_pills,
        "done_cnt": done_cnt,
        "req_cnt": req_cnt,
        "total_cnt": len(items),
    }


def validate_korean_rrn(raw_rrn: str) -> tuple[bool, str]:
    """
    주민등록번호/외국인등록번호 13자리 실무 검증 (2020년 10월 이후 임의일련번호 체계 완벽 호환):
      1. 숫자 13자리 여부
      2. 앞 6자리(YYMMDD) 실제 달력 날짜 존재 여부 및 연령(만 13세 ~ 95세) 적정성
      3. 7번째 성별·세기 코드(1~8) 유효성 및 2000년대생이 '1·2'를 오입력한 세기 불일치 감지
    """
    s = str(raw_rrn or "").strip()
    if not s:
        return False, "주민번호 미입력"
    digits = re.sub(r"\D", "", s)
    if len(digits) != 13:
        return False, f"주민번호 자릿수 오류({len(digits)}자리)"

    yy = int(digits[:2])
    mm = int(digits[2:4])
    dd = int(digits[4:6])
    g = digits[6]
    if g not in ("1", "2", "3", "4", "5", "6", "7", "8"):
        return False, f"뒷자리 첫 숫자 오류({g})"

    year = (2000 + yy) if g in ("3", "4", "7", "8") else (1900 + yy)
    try:
        b_dt = datetime.date(year, mm, dd)
    except ValueError:
        return False, f"생년월일 날짜 오류({digits[:6]})"

    today = kst_today()
    age = today.year - b_dt.year - ((today.month, today.day) < (b_dt.month, b_dt.day))
    if b_dt > today:
        return False, "미래 생년월일 오류"
    if age < 13:
        return False, f"연령 확인 필요(만 {age}세)"
    if age >= 100 and yy <= (today.year % 100):
        # 예: 2008년생(08xxxx)이 뒷자리를 3/4 대신 1/2로 잘못 적은 흔한 오타(1908년생=만 118세로 계산됨)
        return False, f"뒷자리 성별코드 확인 필요(2000년대생은 3·4·7·8)"
    return True, "정상"


def _clean_money_int(val) -> int:
    s = re.sub(r"[^\d.+-]", "", str(val or "").strip())
    if s in ("", "+", "-", "."):
        return 0
    try:
        return int(round(float(s)))
    except Exception:
        return 0


def _hhmm_to_mins(val) -> int:
    s = str(val or "").strip()
    if not s or s == "0":
        return 0
    if ":" in s:
        parts = s.split(":")
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except Exception:
            return 0
    m = re.search(r"(?:(\d+)\s*시간)?\s*(?:(\d+)\s*분)?", s)
    if m and (m.group(1) or m.group(2)):
        return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
    return 0


def _mins_to_hhmm(mins: int) -> str:
    m = max(0, int(round(mins)))
    return f"{m // 60:02d}:{m % 60:02d}"


def _calc_ongoing_period(ref_date: datetime.date, start_day: int = 5) -> tuple[datetime.date, datetime.date]:
    sd = min(28, max(1, int(start_day or 5)))
    if ref_date.day >= sd:
        m_start = ref_date.replace(day=sd)
        next_m = (
            ref_date.replace(year=ref_date.year + 1, month=1, day=sd)
            if ref_date.month == 12
            else ref_date.replace(month=ref_date.month + 1, day=sd)
        )
        return m_start, next_m - datetime.timedelta(days=1)
    prev_m = (
        ref_date.replace(year=ref_date.year - 1, month=12, day=sd)
        if ref_date.month == 1
        else ref_date.replace(month=ref_date.month - 1, day=sd)
    )
    return prev_m, ref_date.replace(day=sd) - datetime.timedelta(days=1)


@st.cache_data(ttl=240, show_spinner=False)
def load_staff_payroll_insights(
    db_id: str,
    hist_id: str,
    payroll_start_day: int = 5,
    cache_ver: int = 0,
) -> dict[str, dict]:
    """
    직원관리 상세 팝업(4순위 양방향 연동)용으로
    1) 급여히스토리 시트의 직원별 누적 정산개월·누적 실수령액·최근 3개월 정산 내역과
    2) 통합근태DB의 현재 진행월 실시간 출근 횟수·시간을 한 번에 집계해 캐시 반환합니다.
    """
    _ = cache_ver
    summary_by_name: dict[str, dict] = {}

    # 1) 급여히스토리 시트 (YY.MM 탭들)
    if hist_id:
        try:
            h_ss = get_cached_spreadsheet(hist_id)
            month_tabs = []
            for ws in h_ss.worksheets():
                raw_t = ws.title
                m = re.match(r"^(?:20)?(\d{2})[-./년\s]+(\d{1,2})월?$", raw_t.strip())
                sname = f"{m.group(1)}.{int(m.group(2)):02d}" if m else raw_t.strip()
                if re.match(r"^\d{2}\.\d{2}$", sname):
                    month_tabs.append((raw_t, sname))

            if month_tabs:
                res = h_ss.values_batch_get([f"'{rt}'!A:P" for rt, _ in month_tabs])
                skip_names = {"소계", "소계(A)", "소계(B)", "합계", "총계", "총계(A+B)", "실지급총계", "실지급액총계"}
                per_emp_months: dict[str, dict[str, dict]] = {}

                for (_, sname), vr in zip(month_tabs, res.get("valueRanges", [])):
                    rows = vr.get("values", [])
                    mode = None
                    col_map: dict[str, int] = {}
                    tab_records: dict[str, dict] = {}
                    for r in rows:
                        vals = [str(v).strip() if v is not None else "" for v in r]
                        if "이름" in vals and "계약급여" in vals:
                            mode = "정규직"
                            col_map = {v: i for i, v in enumerate(vals) if v}
                            continue
                        if "이름" in vals and "시급" in vals:
                            mode = "파트타임"
                            col_map = {v: i for i, v in enumerate(vals) if v}
                            continue
                        if "파출" in vals and "지급액" in vals:
                            mode = None
                            col_map = {}
                            continue
                        if not mode or "이름" not in col_map:
                            continue
                        nm = vals[col_map["이름"]] if col_map["이름"] < len(vals) else ""
                        if not nm or nm in skip_names or "프롬프트" in nm:
                            continue
                        net_v = 0
                        for k in ("추가최종", "입금급여", "최종급여", "실지급액"):
                            if k in col_map and col_map[k] < len(vals):
                                net_v = _clean_money_int(vals[col_map[k]])
                                if net_v > 0:
                                    break
                        if net_v <= 0:
                            continue
                        mins_v = (
                            _hhmm_to_mins(vals[col_map["총시간"]])
                            if (mode == "파트타임" and "총시간" in col_map and col_map["총시간"] < len(vals))
                            else 0
                        )
                        tab_records[nm] = {"ym": sname, "mode": mode, "net": net_v, "mins": mins_v}

                    for nm, rec in tab_records.items():
                        per_emp_months.setdefault(nm, {})[sname] = rec

                for nm, ym_dict in per_emp_months.items():
                    sorted_recs = [ym_dict[k] for k in sorted(ym_dict.keys(), reverse=True)]
                    summary_by_name[nm] = {
                        "months_cnt": len(sorted_recs),
                        "total_net": sum(x["net"] for x in sorted_recs),
                        "recent_3": sorted_recs[:3],
                        "ongoing_shifts": 0,
                        "ongoing_mins": 0,
                        "ongoing_period": "",
                    }
        except Exception:
            pass

    # 2) 통합근태DB 현재 진행 정산월 출근 집계
    if db_id:
        try:
            today = kst_today()
            on_s, on_e = _calc_ongoing_period(today, start_day=payroll_start_day)
            period_lbl = f"{on_s.strftime('%m/%d')}~{on_e.strftime('%m/%d')}"
            d_ss = get_cached_spreadsheet(db_id)
            att_rows = d_ss.values_get("'통합근태DB'!A:H").get("values", [])
            if len(att_rows) >= 2:
                hdr = [str(c).strip() for c in att_rows[0]]
                d_i = hdr.index("날짜") if "날짜" in hdr else 0
                n_i = hdr.index("이름") if "이름" in hdr else 1
                hm_i = hdr.index("총시간(h:m)") if "총시간(h:m)" in hdr else 5
                for r in att_rows[1:]:
                    if len(r) <= max(d_i, n_i, hm_i):
                        continue
                    raw_d = str(r[d_i]).strip()[:10]
                    emp_n = str(r[n_i]).strip()
                    if not raw_d or not emp_n:
                        continue
                    try:
                        d_obj = datetime.date.fromisoformat(raw_d)
                    except Exception:
                        continue
                    if on_s <= d_obj <= on_e:
                        mins = _hhmm_to_mins(r[hm_i])
                        if mins > 0:
                            ent = summary_by_name.setdefault(
                                emp_n,
                                {
                                    "months_cnt": 0,
                                    "total_net": 0,
                                    "recent_3": [],
                                    "ongoing_shifts": 0,
                                    "ongoing_mins": 0,
                                    "ongoing_period": period_lbl,
                                },
                            )
                            ent["ongoing_shifts"] += 1
                            ent["ongoing_mins"] += mins
                            ent["ongoing_period"] = period_lbl
        except Exception:
            pass

    for ent in summary_by_name.values():
        ent["ongoing_hhmm"] = _mins_to_hhmm(ent.get("ongoing_mins", 0))
        for r3 in ent.get("recent_3", []):
            r3["hhmm"] = _mins_to_hhmm(r3.get("mins", 0)) if r3.get("mins", 0) > 0 else ""

    return summary_by_name

