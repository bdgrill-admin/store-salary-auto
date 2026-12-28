"""
================================================================================
[파일명] bot_hub_utils.py
[역할] 매장 통합관리 시스템 ↔ 미니 PC 자동화 봇 번들(전용 Private Git 저장소) 간
       구글 스프레드시트 기반 양방향 관제 허브 공용 모듈
[구글 시트 탭 구조 (각 매장 통합근태DB 내)]
  1. 봇_관제상태 (A:N) : 미니 PC 에이전트 및 등록 봇별 설정(ON/OFF·스케줄) + 실시간 상태(하트비트·버전)
  2. 봇_명령큐   (A:J) : 웹앱 → 미니 PC 원격 명령 큐 (코드 업데이트·재시작·즉시 실행·설정 동기화·점검)
  3. 봇_실행로그 (A:G) : 최근 실행·업데이트·오류 이력 로그
[동시성 보호 원칙]
  - 웹앱의 ON/OFF 토글은 해당 행의 F열(사용여부) 단일 셀만 갱신하여,
    미니 PC 에이전트가 기록하는 G:M열(실행상태·하트비트·버전)과 절대 충돌하지 않는다.
  - 웹앱의 봇 목록 일괄 저장 시에도 시트의 최신 런타임 상태(G:M열)를 병합 보존한다.
  - 봇 명령은 append-only 큐(봇_명령큐)로 전달하며, 미니 PC는 HTTPS 아웃바운드만으로 수신한다.
================================================================================
"""

from __future__ import annotations

import datetime
import uuid
import pandas as pd
import streamlit as st

from store_registry import get_cached_spreadsheet, col_index_to_letter

KST = datetime.timezone(datetime.timedelta(hours=9))

# =========================================================================
# 1. 시트 탭명 · 헤더 · 상수 정의
# =========================================================================
TAB_BOT_REGISTRY = "봇_관제상태"
TAB_BOT_COMMANDS = "봇_명령큐"
TAB_BOT_LOGS = "봇_실행로그"

AGENT_BOT_ID = "mini_pc_agent"

BOT_REGISTRY_HEADERS = [
    "봇ID",
    "봇이름",
    "구분",
    "스크립트경로",
    "실행스케줄",
    "사용여부",
    "실행상태",
    "마지막실행",
    "마지막결과",
    "최근메시지",
    "텔레그램토픽",
    "현재버전",
    "PID_호스트",
    "메모",
]

BOT_COMMAND_HEADERS = [
    "명령ID",
    "요청시각",
    "대상봇ID",
    "명령종류",
    "파라미터",
    "요청자",
    "상태",
    "처리시각",
    "결과메시지",
    "실행버전",
]

BOT_LOG_HEADERS = [
    "발생시각",
    "봇ID",
    "봇이름",
    "레벨",
    "이벤트",
    "소요초",
    "상세내용",
]

BOT_KINDS = ["에이전트", "상시데몬", "예약작업"]

COMMAND_LABELS = {
    "GIT_PULL_RESTART": "최신 코드 업데이트 · 상시봇 재시작",
    "GIT_PULL_ONLY": "최신 코드만 동기화 (재시작 없음)",
    "RUN_NOW": "즉시 1회 실행",
    "START_BOT": "상시 봇 시작",
    "STOP_BOT": "상시 봇 중지",
    "RESTART_BOT": "상시 봇 재시작",
    "RESTART_ALL": "전체 상시 봇 재시작",
    "SYNC_CONFIG": "봇 설정(ON/OFF) 즉시 반영",
    "PING": "미니 PC 생존 · 버전 점검",
    "SEND_VENDOR_SMS": "거래처 입금확인 · 거래원장 요청 문자 발송",
    "SEND_WAITING_SMS": "웨이팅 접수 · 입장 호출 문자 발송",
    "SEND_STAFF_NOTIFY": "직원 인사 · 노무 카카오 알림톡 발송",
    "CHECK_LEDGER_EMAIL": "거래원장 이메일 즉시 수집 · 대조",
}

DEFAULT_BOT_ROWS = [
    [
        AGENT_BOT_ID,
        "미니 PC 관제 에이전트",
        "에이전트",
        "mini_pc_agent.py",
        "상시 (30초 폴링)",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#12 긴급·오류",
        "",
        "",
        "Git 자동 pull · 명령큐 처리 · 생존 하트비트 보고",
    ],
    [
        "okpos_booking_sync",
        "OK포스 예약 실시간 연동",
        "상시데몬",
        "okpos_booking_sync.py",
        "상시 (20초 루프)",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#6 예약·현장운영",
        "",
        "",
        "네이버 예약 → OK포스 24시간 실시간 동기화",
    ],
    [
        "sns_bot",
        "인스타 · 스레드 자동발행 봇",
        "상시데몬",
        "sns-bot/bot_runner.py",
        "상시 (텔레그램·큐)",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#15 인스타·스레드",
        "",
        "",
        "@bdgrill_sns_bot · queue_photos 자동 발행 및 텔레그램 컨펌",
    ],
    [
        "naver_review_auto",
        "네이버 리뷰 AI 답글",
        "예약작업",
        "naver_review_auto.py",
        "매일 14:30",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#9 리뷰·체험단",
        "",
        "",
        "3.5점 이하 부정 리뷰는 #12 긴급 토픽으로 보류 알림",
    ],
    [
        "google_review_auto",
        "구글 리뷰 AI 답글",
        "예약작업",
        "google_review_auto.py",
        "매일 14:40",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#9 리뷰·체험단",
        "",
        "",
        "3.5점 이하 부정 리뷰는 #12 긴급 토픽으로 보류 알림",
    ],
    [
        "naver_booking_alert",
        "네이버 예약 브리핑",
        "예약작업",
        "naver_booking_alert.py",
        "매일 12:00 · 16:00",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#6 예약·현장운영",
        "",
        "",
        "당일 예약 현황 텔레그램 브리핑 발송",
    ],
    [
        "reviewnote_auto",
        "리뷰노트 체험단 관리",
        "예약작업",
        "reviewnote_auto.py",
        "매일 10:15 · 23:30",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#9 리뷰·체험단",
        "",
        "",
        "180일 이내 중복 방문자 자동 제외",
    ],
    [
        "okpos_sales_sync",
        "OK포스 매출 · 현금시재 정산",
        "예약작업",
        "okpos_sales_sync.py",
        "매일 23:45",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#3 매출·입금·시재",
        "",
        "",
        "월매출·현금시재·입금확인로그 교차검증 및 영수증 용지 누적",
    ],
    [
        "okpos_cash_settlement",
        "OK포스 당일 현금시재 대조",
        "예약작업",
        "okpos_cash_settlement.py",
        "매일 23:45 · 수동 /시재",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "#3 매출·입금·시재",
        "",
        "",
        "POS정산내역 현금·상품권 ↔ 입금확인로그 1원 단위 대조",
    ],
    [
        "haedamsun_order_bot",
        "해담썬 식자재 자동 발주",
        "예약작업",
        "haedamsun_order_bot.py",
        "일~금 21:15 · 21:50 / 00:05",
        "TRUE",
        "미연결",
        "",
        "대기",
        "2단계 미니 PC 에이전트 연결 대기 중",
        "식자재 발주 토픽",
        "",
        "",
        "화이트보드 Vision 판독 · 누락 체크 · 솔라피 MMS 발송",
    ],
    [
        "okpos_menu_sales_sync",
        "OK포스 상품별 판매량 수집",
        "예약작업",
        "okpos_menu_sales_sync.py",
        "매월 말 · 원격 수동",
        "TRUE",
        "미연결",
        "",
        "대기",
        "원가·로스분석 탭에서 원클릭 자동 수집",
        "#3 매출·입금·시재",
        "",
        "",
        "월별 메뉴 판매수량·실매출 수집 → 월별_메뉴판매량 시트 자동 저장",
    ],
    [
        "vendor_ledger_sync",
        "거래처 거래원장 이메일 자동수집",
        "예약작업",
        "vendor_ledger_sync.py",
        "상시 (5분 메일감시 · 수동요청)",
        "TRUE",
        "미연결",
        "",
        "대기",
        "bdgrill0524@gmail.com 원장 PDF·엑셀 자동수집",
        "#3 매출·입금·시재",
        "",
        "",
        "다매장·다거래처 원장 파싱(해담썬 정밀 + 범용 AI) · 입금액 대조 · 단가 감시",
    ],
]


# =========================================================================
# 2. 시간 · 정규화 유틸리티
# =========================================================================
def now_kst() -> datetime.datetime:
    return datetime.datetime.now(KST)


def now_kst_str() -> str:
    return now_kst().strftime("%Y-%m-%d %H:%M:%S")


def parse_kst_dt(raw: str) -> datetime.datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.datetime.strptime(s, fmt).replace(tzinfo=KST)
        except ValueError:
            continue
    return None


def format_elapsed_kor(dt: datetime.datetime | None) -> tuple[int | None, str]:
    if dt is None:
        return None, "기록 없음"
    diff_sec = max(0, int((now_kst() - dt).total_seconds()))
    if diff_sec < 60:
        return diff_sec, f"{diff_sec}초 전"
    mins = diff_sec // 60
    if mins < 60:
        return diff_sec, f"{mins}분 전"
    hours = mins // 60
    rem_mins = mins % 60
    if hours < 24:
        return diff_sec, f"{hours}시간 {rem_mins}분 전" if rem_mins else f"{hours}시간 전"
    days = hours // 24
    return diff_sec, f"{days}일 전"


def _clean_str(val) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    return str(val).strip()


def _to_bool(val) -> bool:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return True
    if isinstance(val, bool):
        return val
    return str(val).strip().upper() not in ("FALSE", "0", "NO", "OFF", "꺼짐")


def _rows_to_df(values: list[list[str]], headers: list[str]) -> pd.DataFrame:
    if not values or len(values) <= 1:
        return pd.DataFrame(columns=headers)
    raw_hdr = [str(c).strip() for c in values[0]]
    col_idx_map = {name: i for i, name in enumerate(raw_hdr)}
    records = []
    for row in values[1:]:
        if not any(str(x).strip() for x in row):
            continue
        rec = {}
        for h in headers:
            idx = col_idx_map.get(h)
            rec[h] = str(row[idx]).strip() if (idx is not None and idx < len(row)) else ""
        records.append(rec)
    if not records:
        return pd.DataFrame(columns=headers)
    return pd.DataFrame(records, columns=headers)


def _normalize_bots_df(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=BOT_REGISTRY_HEADERS)
    out = df.copy()
    for col in BOT_REGISTRY_HEADERS:
        if col not in out.columns:
            out[col] = ""
    out = out[BOT_REGISTRY_HEADERS]
    out["봇ID"] = out["봇ID"].astype(str).str.strip()
    out = out[out["봇ID"] != ""].drop_duplicates(subset=["봇ID"], keep="first").reset_index(drop=True)
    out["구분"] = out["구분"].apply(lambda x: x if x in BOT_KINDS else "예약작업")
    out["사용여부"] = out["사용여부"].apply(_to_bool)
    return out


def _ensure_tabs_exist(ss, existing_titles: set[str]):
    """봇 관제 3개 탭이 없는 경우에만 최초 생성합니다."""
    specs = [
        (TAB_BOT_REGISTRY, BOT_REGISTRY_HEADERS, 60),
        (TAB_BOT_COMMANDS, BOT_COMMAND_HEADERS, 300),
        (TAB_BOT_LOGS, BOT_LOG_HEADERS, 500),
    ]
    created = set()
    for tab_name, headers, row_count in specs:
        if tab_name not in existing_titles:
            ws = ss.add_worksheet(title=tab_name, rows=row_count, cols=max(len(headers) + 2, 16))
            ws.update(range_name="A1", values=[headers], value_input_option="RAW")
            existing_titles.add(tab_name)
            created.add(tab_name)
    return created


def get_default_bots_df() -> pd.DataFrame:
    df = pd.DataFrame(DEFAULT_BOT_ROWS, columns=BOT_REGISTRY_HEADERS)
    return _normalize_bots_df(df)


# =========================================================================
# 3. 구글 시트 일괄 로더 (API 1회 batch_get + 20초 캐시)
# =========================================================================
def _safe_write_bot_ws(ws, rows: list[list]) -> None:
    """ws.clear() 없이 새 데이터를 A1부터 덮어쓴 뒤 잔여 행만 비웁니다."""
    old_row_cnt = len(ws.get_all_values())
    max_cols = max((len(r) for r in rows), default=1)
    ws.update(range_name="A1", values=rows, value_input_option="RAW")
    new_row_cnt = len(rows)
    if old_row_cnt > new_row_cnt:
        end_col = col_index_to_letter(max(max_cols, ws.col_count))
        ws.batch_clear([f"A{new_row_cnt + 1}:{end_col}{old_row_cnt}"])


@st.cache_data(ttl=20, show_spinner=False)
def load_bot_hub_bundle(db_id: str, auto_seed: bool = True) -> dict:
    """봇_관제상태 · 봇_명령큐 · 봇_실행로그 3개 탭을 단일 batch_get으로 로드합니다."""
    if not db_id:
        return {
            "bots": get_default_bots_df(),
            "commands": pd.DataFrame(columns=BOT_COMMAND_HEADERS),
            "logs": pd.DataFrame(columns=BOT_LOG_HEADERS),
            "loaded_at": now_kst_str(),
            "seeded": False,
        }

    ss = get_cached_spreadsheet(db_id)
    existing_titles = {ws.title.strip() for ws in ss.worksheets()}
    _ensure_tabs_exist(ss, existing_titles)

    ranges = [
        f"'{TAB_BOT_REGISTRY}'!A:N",
        f"'{TAB_BOT_COMMANDS}'!A:J",
        f"'{TAB_BOT_LOGS}'!A:G",
    ]
    resp = ss.values_batch_get(ranges)
    value_ranges = resp.get("valueRanges", [])

    def _vals(i: int) -> list[list[str]]:
        if i < len(value_ranges):
            return value_ranges[i].get("values", [])
        return []

    df_bots = _normalize_bots_df(_rows_to_df(_vals(0), BOT_REGISTRY_HEADERS))
    seeded = False
    if df_bots.empty and auto_seed:
        ws_reg = ss.worksheet(TAB_BOT_REGISTRY)
        ws_reg.update(
            range_name="A1",
            values=[BOT_REGISTRY_HEADERS] + DEFAULT_BOT_ROWS,
            value_input_option="RAW",
        )
        df_bots = get_default_bots_df()
        seeded = True

    df_cmds = _rows_to_df(_vals(1), BOT_COMMAND_HEADERS)
    if not df_cmds.empty:
        df_cmds = df_cmds.iloc[::-1].reset_index(drop=True)

    df_logs = _rows_to_df(_vals(2), BOT_LOG_HEADERS)
    if not df_logs.empty:
        df_logs = df_logs.iloc[::-1].reset_index(drop=True)

    return {
        "bots": df_bots,
        "commands": df_cmds,
        "logs": df_logs,
        "loaded_at": now_kst_str(),
        "seeded": seeded,
    }


# =========================================================================
# 4. 미니 PC 생존 상태 판정
# =========================================================================
def evaluate_agent_health(df_bots: pd.DataFrame, offline_alert_min: int = 10) -> dict:
    """미니 PC 관제 에이전트의 하트비트와 현재 버전을 판정합니다."""
    agent_row = None
    if not df_bots.empty:
        matched = df_bots[df_bots["봇ID"] == AGENT_BOT_ID]
        if not matched.empty:
            agent_row = matched.iloc[0]

    if agent_row is None:
        return {
            "state": "unlinked",
            "label": "연결 대기",
            "color": "gray",
            "elapsed_sec": None,
            "elapsed_label": "미연결",
            "last_seen": "",
            "commit": "미확인",
            "host_pid": "미연결",
            "message": "2단계 미니 PC 에이전트 설치 후 자동으로 온라인 전환됩니다.",
        }

    last_seen = str(agent_row.get("마지막실행", "")).strip()
    raw_status = str(agent_row.get("실행상태", "")).strip()
    commit = str(agent_row.get("현재버전", "")).strip() or "미확인"
    host_pid = str(agent_row.get("PID_호스트", "")).strip() or "미연결"
    msg = str(agent_row.get("최근메시지", "")).strip()

    dt = parse_kst_dt(last_seen)
    elapsed_sec, elapsed_label = format_elapsed_kor(dt)

    if dt is None or raw_status == "미연결":
        return {
            "state": "unlinked",
            "label": "미연결 (대기)",
            "color": "gray",
            "elapsed_sec": None,
            "elapsed_label": "최초 연결 전",
            "last_seen": last_seen,
            "commit": commit,
            "host_pid": host_pid,
            "message": msg or "미니 PC에서 mini_pc_agent.py를 실행하면 자동으로 연결됩니다.",
        }

    warn_sec = max(120, int(offline_alert_min * 60 * 0.5))
    offline_sec = max(180, int(offline_alert_min * 60))

    if raw_status == "오류":
        return {
            "state": "error",
            "label": "오류 발생",
            "color": "red",
            "elapsed_sec": elapsed_sec,
            "elapsed_label": elapsed_label,
            "last_seen": last_seen,
            "commit": commit,
            "host_pid": host_pid,
            "message": msg or "에이전트 오류 로그를 확인하세요.",
        }

    if elapsed_sec is not None and elapsed_sec <= warn_sec:
        return {
            "state": "online",
            "label": "온라인",
            "color": "green",
            "elapsed_sec": elapsed_sec,
            "elapsed_label": elapsed_label,
            "last_seen": last_seen,
            "commit": commit,
            "host_pid": host_pid,
            "message": msg or "정상 가동 중",
        }

    if elapsed_sec is not None and elapsed_sec <= offline_sec:
        return {
            "state": "warn",
            "label": "응답 지연",
            "color": "orange",
            "elapsed_sec": elapsed_sec,
            "elapsed_label": elapsed_label,
            "last_seen": last_seen,
            "commit": commit,
            "host_pid": host_pid,
            "message": msg or f"최근 하트비트가 {elapsed_label}입니다.",
        }

    return {
        "state": "offline",
        "label": "오프라인",
        "color": "red",
        "elapsed_sec": elapsed_sec,
        "elapsed_label": elapsed_label,
        "last_seen": last_seen,
        "commit": commit,
        "host_pid": host_pid,
        "message": msg or f"{offline_alert_min}분 이상 미니 PC 응답이 없습니다.",
    }


# =========================================================================
# 5. 동시성 안전 쓰기 함수 (토글 · 명령큐 · 로그 · 카탈로그 저장)
# =========================================================================
@st.cache_resource
def _bot_ws_handle_cache() -> dict:
    """(db_id, tab_name)별 검증된 gspread Worksheet 핸들을 캐시해 매 발송 시 ss.worksheets() 호출을 생략합니다."""
    return {}


def _get_bot_ws_fast(
    db_id: str,
    tab_name: str,
    headers: list[str],
    row_count: int = 300,
    _ss=None,
):
    clean_db = str(db_id or "").strip()
    cache_key = f"{clean_db}:{tab_name}"
    ws_cache = _bot_ws_handle_cache()
    if _ss is None and clean_db and cache_key in ws_cache:
        return ws_cache[cache_key], get_cached_spreadsheet(clean_db)

    ss = _ss if _ss is not None else get_cached_spreadsheet(clean_db)
    try:
        ws = ss.worksheet(tab_name)
    except Exception:
        existing_titles = {w.title.strip() for w in ss.worksheets()}
        _ensure_tabs_exist(ss, existing_titles)
        ws = ss.worksheet(tab_name)

    if clean_db:
        ws_cache[cache_key] = ws
    return ws, ss


def append_bot_log(
    db_id: str,
    bot_id: str,
    bot_name: str,
    level: str,
    event: str,
    detail: str,
    duration_sec: str = "",
    _ss=None,
):
    """봇_실행로그 탭에 감사/이벤트 로그 1행을 추가합니다."""
    if not db_id and _ss is None:
        return
    try:
        ws, _ = _get_bot_ws_fast(db_id, TAB_BOT_LOGS, BOT_LOG_HEADERS, row_count=500, _ss=_ss)
        ws.append_row(
            [
                now_kst_str(),
                str(bot_id).strip(),
                str(bot_name).strip(),
                str(level).strip().upper() or "INFO",
                str(event).strip(),
                str(duration_sec).strip(),
                str(detail).strip()[:500],
            ],
            value_input_option="RAW",
        )
    except Exception:
        pass


def toggle_bot_enabled(
    db_id: str,
    bot_id: str,
    bot_name: str,
    bot_kind: str,
    enabled: bool,
    requester: str = "대표님(웹앱)",
) -> tuple[bool, str]:
    """
    지정 봇의 사용여부(F열) 단일 셀만 안전하게 갱신하고,
    미니 PC 에이전트에 즉시 반영 명령을 큐에 등록합니다.
    """
    if not db_id or not bot_id:
        return False, "유효한 매장 DB 또는 봇 ID가 없습니다."

    ss = get_cached_spreadsheet(db_id)
    ws = ss.worksheet(TAB_BOT_REGISTRY)
    col_a = ws.col_values(1)

    target_row = None
    for idx, val in enumerate(col_a[1:], start=2):
        if str(val).strip() == bot_id:
            target_row = idx
            break

    if target_row is None:
        return False, f"'{bot_id}' 봇을 시트에서 찾지 못했습니다."

    ws.update_cell(target_row, 6, "TRUE" if enabled else "FALSE")

    # 상시데몬은 즉시 시작/중지 명령, 예약작업은 설정 동기화 명령 전달
    if bot_kind == "상시데몬":
        cmd_type = "START_BOT" if enabled else "STOP_BOT"
    else:
        cmd_type = "SYNC_CONFIG"

    state_kor = "ON (사용)" if enabled else "OFF (중지)"
    enqueue_bot_command(
        db_id=db_id,
        target_bot_id=bot_id,
        command_type=cmd_type,
        params=f"enabled={'TRUE' if enabled else 'FALSE'}",
        requester=requester,
        write_log=False,
        _ss=ss,
    )
    append_bot_log(
        db_id=db_id,
        bot_id=bot_id,
        bot_name=bot_name,
        level="INFO",
        event="상태변경",
        detail=f"{requester} → {state_kor} 변경 ({COMMAND_LABELS.get(cmd_type, cmd_type)} 요청)",
        _ss=ss,
    )
    load_bot_hub_bundle.clear()
    return True, f"[{bot_name}] {state_kor}으로 변경하고 미니 PC에 반영 명령을 등록했습니다."


def enqueue_bot_command(
    db_id: str,
    target_bot_id: str,
    command_type: str,
    params: str = "",
    requester: str = "대표님(웹앱)",
    write_log: bool = True,
    skip_dedup: bool = False,
    _ss=None,
) -> tuple[str, bool]:
    """
    봇_명령큐에 원격 실행 명령 1건을 추가합니다.
    - skip_dedup=True (또는 실시간 알림 발송 명령)인 경우 전체 큐 스캔 없이 단 1회 append_row로 초고속 등록합니다.
    - 일반 제어 명령은 동일 대상·동일 명령이 이미 '대기' 상태이면 중복 등록을 방지합니다.
    반환값: (명령ID, 중복차단여부)
    """
    ws, ss = _get_bot_ws_fast(db_id, TAB_BOT_COMMANDS, BOT_COMMAND_HEADERS, row_count=300, _ss=_ss)

    fast_msg_cmd = skip_dedup or str(command_type).strip().upper() in ("SEND_WAITING_SMS", "SEND_STAFF_NOTIFY")
    norm_params = str(params).strip()
    if not fast_msg_cmd:
        cur_vals = ws.get("A:G")
        for row in cur_vals[1:]:
            r_id = row[0].strip() if len(row) > 0 else ""
            r_target = row[2].strip() if len(row) > 2 else ""
            r_cmd = row[3].strip() if len(row) > 3 else ""
            r_params = row[4].strip() if len(row) > 4 else ""
            r_status = row[6].strip() if len(row) > 6 else ""
            if r_target == target_bot_id and r_cmd == command_type and r_status == "대기":
                if r_params != norm_params:
                    continue
                return r_id, True

    ts = now_kst()
    cmd_id = f"CMD-{ts.strftime('%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    ws.append_row(
        [
            cmd_id,
            ts.strftime("%Y-%m-%d %H:%M:%S"),
            str(target_bot_id).strip(),
            str(command_type).strip(),
            norm_params,
            str(requester).strip(),
            "대기",
            "",
            "",
            "",
        ],
        value_input_option="RAW",
    )

    if write_log:
        label = COMMAND_LABELS.get(command_type, command_type)
        append_bot_log(
            db_id=db_id,
            bot_id=target_bot_id,
            bot_name=target_bot_id,
            level="INFO",
            event="명령요청",
            detail=f"{requester} → {label} ({cmd_id})",
            _ss=ss,
        )

    load_bot_hub_bundle.clear()
    return cmd_id, False


def enqueue_bot_commands_batch(
    db_id: str,
    commands: list[dict],
    write_log: bool = False,
) -> list[str]:
    """
    다건 원격 명령(예: 전 직원 급여명세서 · 주간스케줄 · 보건증 일괄 알림톡)을
    단 1회의 Google Sheets append_rows 호출(0.35초)로 초고속 일괄 큐잉합니다.
    commands 원소 형식: {"target_bot_id": ..., "command_type": ..., "params": ..., "requester": ...}
    """
    if not db_id or not commands:
        return []
    ws, ss = _get_bot_ws_fast(db_id, TAB_BOT_COMMANDS, BOT_COMMAND_HEADERS, row_count=400)
    ts = now_kst()
    ts_iso = ts.strftime("%Y-%m-%d %H:%M:%S")
    ts_tag = ts.strftime("%m%d-%H%M%S")

    rows_to_add = []
    cmd_ids = []
    for item in commands:
        cid = f"CMD-{ts_tag}-{uuid.uuid4().hex[:4].upper()}"
        cmd_ids.append(cid)
        rows_to_add.append([
            cid,
            ts_iso,
            str(item.get("target_bot_id") or AGENT_BOT_ID).strip(),
            str(item.get("command_type") or "").strip(),
            str(item.get("params") or "").strip(),
            str(item.get("requester") or "대표님(웹앱)").strip(),
            "대기",
            "",
            "",
            "",
        ])

    ws.append_rows(rows_to_add, value_input_option="RAW")
    if write_log and cmd_ids:
        first_cmd = str(commands[0].get("command_type") or "")
        label = COMMAND_LABELS.get(first_cmd, first_cmd)
        append_bot_log(
            db_id=db_id,
            bot_id=AGENT_BOT_ID,
            bot_name=AGENT_BOT_ID,
            level="INFO",
            event="일괄명령요청",
            detail=f"{label} {len(cmd_ids)}건 일괄 등록 ({cmd_ids[0]} 외)",
            _ss=ss,
        )
    load_bot_hub_bundle.clear()
    return cmd_ids


def cancel_pending_command(db_id: str, cmd_id: str, requester: str = "대표님(웹앱)") -> bool:
    """아직 미니 PC가 가져가지 않은 '대기' 명령을 취소합니다."""
    if not db_id or not cmd_id:
        return False
    ss = get_cached_spreadsheet(db_id)
    ws = ss.worksheet(TAB_BOT_COMMANDS)
    vals = ws.get("A:G")
    for idx, row in enumerate(vals[1:], start=2):
        r_id = row[0].strip() if len(row) > 0 else ""
        r_status = row[6].strip() if len(row) > 6 else ""
        if r_id == cmd_id:
            if r_status != "대기":
                return False
            ws.update(
                range_name=f"G{idx}:I{idx}",
                values=[["취소", now_kst_str(), f"{requester} 취소"]],
                value_input_option="RAW",
            )
            load_bot_hub_bundle.clear()
            return True
    return False


def prune_completed_commands(db_id: str, keep_recent: int = 30) -> int:
    """완료·실패·취소된 오래된 명령 이력을 정리하고 최근 항목과 진행 중 명령만 남깁니다."""
    if not db_id:
        return 0
    ss = get_cached_spreadsheet(db_id)
    ws = ss.worksheet(TAB_BOT_COMMANDS)
    vals = ws.get_all_values()
    if len(vals) <= 1:
        return 0

    data_rows = [
        r + [""] * (len(BOT_COMMAND_HEADERS) - len(r)) if len(r) < len(BOT_COMMAND_HEADERS) else r[: len(BOT_COMMAND_HEADERS)]
        for r in vals[1:]
        if any(str(x).strip() for x in r)
    ]
    active = [r for r in data_rows if str(r[6]).strip() in ("대기", "실행중")]
    finished = [r for r in data_rows if str(r[6]).strip() not in ("대기", "실행중")]

    if len(finished) <= keep_recent:
        return 0

    removed_cnt = len(finished) - keep_recent
    kept = finished[-keep_recent:] + active
    _safe_write_bot_ws(ws, [BOT_COMMAND_HEADERS] + kept)
    load_bot_hub_bundle.clear()
    return removed_cnt


def save_bot_catalog_config(db_id: str, edited_df: pd.DataFrame) -> int:
    """
    사용자가 편집한 봇 목록·스크립트·스케줄·토픽 설정을 저장합니다.
    저장 직전 시트의 최신 런타임 상태(실행상태·마지막실행·마지막결과·최근메시지·현재버전·PID_호스트)를
    다시 읽어 병합하므로, 미니 PC 에이전트의 상태 기록을 덮어쓰지 않습니다.
    """
    ss = get_cached_spreadsheet(db_id)
    existing_titles = {ws.title.strip() for ws in ss.worksheets()}
    _ensure_tabs_exist(ss, existing_titles)
    ws = ss.worksheet(TAB_BOT_REGISTRY)

    live_df = _normalize_bots_df(_rows_to_df(ws.get_all_values(), BOT_REGISTRY_HEADERS))
    live_runtime_map = {}
    for _, r in live_df.iterrows():
        live_runtime_map[str(r["봇ID"]).strip()] = {
            "실행상태": str(r.get("실행상태", "")).strip() or "미연결",
            "마지막실행": str(r.get("마지막실행", "")).strip(),
            "마지막결과": str(r.get("마지막결과", "")).strip() or "대기",
            "최근메시지": str(r.get("최근메시지", "")).strip(),
            "현재버전": str(r.get("현재버전", "")).strip(),
            "PID_호스트": str(r.get("PID_호스트", "")).strip(),
        }

    rows = [BOT_REGISTRY_HEADERS]
    seen_ids = set()

    # 에이전트 행은 항상 최상단에 보존
    edited_ids = {_clean_str(v) for v in edited_df["봇ID"].tolist()} if "봇ID" in edited_df.columns else set()
    if AGENT_BOT_ID not in edited_ids:
        default_agent = DEFAULT_BOT_ROWS[0][:]
        rt = live_runtime_map.get(AGENT_BOT_ID)
        if rt:
            default_agent[6] = rt["실행상태"]
            default_agent[7] = rt["마지막실행"]
            default_agent[8] = rt["마지막결과"]
            default_agent[9] = rt["최근메시지"]
            default_agent[11] = rt["현재버전"]
            default_agent[12] = rt["PID_호스트"]
        rows.append(default_agent)
        seen_ids.add(AGENT_BOT_ID)

    for _, r in edited_df.iterrows():
        bid = _clean_str(r.get("봇ID", ""))
        if not bid or bid in seen_ids:
            continue
        seen_ids.add(bid)

        rt = live_runtime_map.get(
            bid,
            {
                "실행상태": "미연결",
                "마지막실행": "",
                "마지막결과": "대기",
                "최근메시지": "신규 등록 · 미니 PC 동기화 대기",
                "현재버전": "",
                "PID_호스트": "",
            },
        )
        kind = _clean_str(r.get("구분", ""))
        if kind not in BOT_KINDS:
            kind = "에이전트" if bid == AGENT_BOT_ID else "예약작업"

        rows.append(
            [
                bid,
                _clean_str(r.get("봇이름", "")) or bid,
                kind,
                _clean_str(r.get("스크립트경로", "")),
                _clean_str(r.get("실행스케줄", "")),
                "TRUE" if _to_bool(r.get("사용여부", True)) else "FALSE",
                rt["실행상태"],
                rt["마지막실행"],
                rt["마지막결과"],
                rt["최근메시지"],
                _clean_str(r.get("텔레그램토픽", "")),
                rt["현재버전"],
                rt["PID_호스트"],
                _clean_str(r.get("메모", "")),
            ]
        )

    _safe_write_bot_ws(ws, rows)
    load_bot_hub_bundle.clear()
    return len(rows) - 1


# =========================================================================
# 6. 미니 PC 2단계 연동용 .env 스니펫 생성 (비밀값 하드코딩 금지)
# =========================================================================
def build_agent_env_snippet(store_name: str, db_id: str, app_cfg: dict) -> str:
    repo_url = str(app_cfg.get("bot_repo_url", "https://github.com/bdgrill-admin/bdgrill-mini-bots.git")).strip()
    repo_branch = str(app_cfg.get("bot_repo_branch", "main")).strip() or "main"
    auto_pull = str(app_cfg.get("bot_auto_pull", "TRUE")).strip().upper()
    poll_sec = str(app_cfg.get("bot_poll_interval_sec", "30")).strip() or "30"

    return "\n".join(
        [
            "# === 통합관리 시스템(store-salary-auto) 관제 허브 연동 설정 ===",
            f"BOT_STORE_NAME={store_name}",
            f"BOT_HUB_DB_ID={db_id}",
            f"BOT_REPO_URL={repo_url}",
            f"BOT_REPO_BRANCH={repo_branch}",
            f"BOT_AUTO_PULL={auto_pull}",
            f"BOT_POLL_INTERVAL_SEC={poll_sec}",
            "# GOOGLE_APPLICATION_CREDENTIALS=./credentials.json",
            "# GITHUB_PAT=<미니PC 전용 Read-Only Personal Access Token>",
        ]
    )
