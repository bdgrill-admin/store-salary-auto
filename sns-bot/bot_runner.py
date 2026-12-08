"""
================================================================================
[파일명] sns-bot/bot_runner.py
[역할] 분당그릴 스레드(Threads) · 인스타그램 독립형 하이브리드 자동 발행 메인 엔진
[지원 모드]
  1. 상시 실행 (텔레그램 실시간 수신 + 폴더 큐 간헐적 자동 발행 동시 작동):
     `python bot_runner.py`
  2. 스케줄러 1회 체크 실행 (작업 스케줄러 / Cron 연동용):
     `python bot_runner.py --once`
  3. 토큰 없이 원고·사진 보정 미리보기 테스트:
     `python bot_runner.py --dry-run [사진경로(선택)] [한줄메모(선택)]`
================================================================================
"""

import os
import re
import sys
import json
import time
import uuid
import shutil
import random
import datetime
from pathlib import Path
import requests

from config import BotConfig, BASE_DIR, QUEUE_DIR, ARCHIVE_DIR, STATE_FILE
from copywriter import generate_sns_dual_copy
from image_hoster import normalize_image_for_meta, host_image_public_url
from publishers import publish_to_threads, publish_to_instagram, refresh_threads_token

KST = datetime.timezone(datetime.timedelta(hours=9))
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

DRAFTS_CACHE_DIR = BASE_DIR / ".drafts_tmp"
DRAFTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = BASE_DIR / "sns_bot.log"
LOCK_FILE = BASE_DIR / ".bot.lock"
PID_FILE = BASE_DIR / ".bot.pid"
_LOCK_HANDLE = None

# Windows 콘솔(CP949) 및 백그라운드(pythonw.exe) UTF-8 출력 안전 보장
for _stream_name in ("stdout", "stderr"):
    _st = getattr(sys, _stream_name, None)
    if _st is not None and hasattr(_st, "reconfigure"):
        try:
            _st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def log_info(msg: str):
    ts = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except Exception:
            pass
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_500_000:
            tail = LOG_FILE.read_bytes()[-500_000:]
            LOG_FILE.write_bytes(tail)
        with open(LOG_FILE, "a", encoding="utf-8") as lf:
            lf.write(line + "\n")
    except Exception:
        pass


def acquire_single_instance_lock() -> bool:
    """OS 커널 파일 잠금으로 동일 서버 PC 내 중복 실행을 원천 차단합니다."""
    global _LOCK_HANDLE
    try:
        fh = open(LOCK_FILE, "a+b")
        fh.seek(0)
        if os.name == "nt":
            import msvcrt
            fh.write(b"1")
            fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        _LOCK_HANDLE = fh
        PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except Exception:
        return False


def kst_now() -> datetime.datetime:
    return datetime.datetime.now(KST)


def load_state() -> dict:
    cur_bot_id = BotConfig.TELEGRAM_BOT_TOKEN.split(":")[0].strip() if ":" in BotConfig.TELEGRAM_BOT_TOKEN else ""
    data = {
        "bot_id": cur_bot_id,
        "tg_offset": 0,
        "last_published_at": "",
        "next_auto_publish_at": "",
        "drafts": {},
        "scheduled_drafts": [],
    }
    if STATE_FILE.exists():
        try:
            loaded = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    if cur_bot_id and data.get("bot_id") != cur_bot_id:
        data["bot_id"] = cur_bot_id
        data["tg_offset"] = 0
        save_state(data)
    return data


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def list_queue_photos() -> list:
    files = [
        p for p in QUEUE_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    ]
    files.sort(key=lambda p: p.stat().st_mtime)
    return files


def compute_next_intermittent_datetime(from_dt: datetime.datetime = None) -> datetime.datetime:
    """MIN_INTERVAL_DAYS ~ MAX_INTERVAL_DAYS 사이 랜덤 일수 + 퇴근 골든타임(예: 16:30~17:40) 랜덤 시각 산출"""
    base = from_dt or kst_now()
    lo_d = max(1, min(BotConfig.MIN_INTERVAL_DAYS, BotConfig.MAX_INTERVAL_DAYS))
    hi_d = max(lo_d, BotConfig.MAX_INTERVAL_DAYS)
    target_date = (base + datetime.timedelta(days=random.randint(lo_d, hi_d))).date()

    def _parse_hm(s: str, def_h: int, def_m: int):
        m = re.match(r"^(\d{1,2}):(\d{2})$", str(s).strip())
        return (int(m.group(1)), int(m.group(2))) if m else (def_h, def_m)

    sh, sm = _parse_hm(BotConfig.PUBLISH_WINDOW_START_HHMM, 16, 30)
    eh, em = _parse_hm(BotConfig.PUBLISH_WINDOW_END_HHMM, 17, 40)
    s_min = sh * 60 + sm
    e_min = max(s_min, eh * 60 + em)
    chosen_min = random.randint(s_min, e_min)

    return datetime.datetime(
        target_date.year,
        target_date.month,
        target_date.day,
        chosen_min // 60,
        chosen_min % 60,
        random.randint(5, 55),
        tzinfo=KST,
    )


def compute_today_or_tomorrow_golden_time() -> datetime.datetime:
    now = kst_now()
    m = re.match(r"^(\d{1,2}):(\d{2})$", BotConfig.PUBLISH_WINDOW_START_HHMM)
    gh, gm = (int(m.group(1)), int(m.group(2))) if m else (17, 0)
    cand = now.replace(hour=gh, minute=gm, second=0, microsecond=0) + datetime.timedelta(minutes=random.randint(0, 25))
    if cand <= now + datetime.timedelta(minutes=2):
        cand += datetime.timedelta(days=1)
    return cand


# ==============================================================================
# Telegram Bot Helpers
# ==============================================================================
def tg_api(method: str, payload: dict = None, files: dict = None):
    if not BotConfig.TELEGRAM_BOT_TOKEN:
        return None
    url = f"https://api.telegram.org/bot{BotConfig.TELEGRAM_BOT_TOKEN}/{method}"
    try:
        if files:
            r = requests.post(url, data=payload or {}, files=files, timeout=25)
        else:
            r = requests.post(url, json=payload or {}, timeout=35)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


def get_default_sns_target() -> tuple:
    """자동 발행·예약 완료 알림을 보낼 기본 (chat_id, thread_id) 반환 (관제실 토픽 우선, 미설정 시 1:1 DM)."""
    sns_cid = str(BotConfig.TELEGRAM_SNS_CHAT_ID).strip()
    sns_tid = int(BotConfig.TELEGRAM_SNS_THREAD_ID or 0) or None
    if sns_cid:
        return sns_cid, sns_tid
    return str(BotConfig.TELEGRAM_OWNER_CHAT_ID).strip(), None


def is_allowed_sns_context(chat_id: str, thread_id, from_id: str = "") -> bool:
    """
    허용된 방/토픽에서 대표님이 보낸 요청인지 엄격히 검증합니다.
    - 1:1 DM(owner_cid): 허용
    - 관제실 그룹(TELEGRAM_SNS_CHAT_ID): 대표님 본인(from_id == owner_cid)이면서
      지정된 SNS 토픽(TELEGRAM_SNS_THREAD_ID)일 때만 허용 -> 다른 토픽(매출·예약 등) 대화 오작동 원천 차단!
    """
    owner_cid = str(BotConfig.TELEGRAM_OWNER_CHAT_ID).strip()
    sns_cid = str(BotConfig.TELEGRAM_SNS_CHAT_ID).strip()
    sns_tid = int(BotConfig.TELEGRAM_SNS_THREAD_ID or 0) or None

    if owner_cid and chat_id == owner_cid:
        return True

    if sns_cid and chat_id == sns_cid:
        if owner_cid and from_id and from_id != owner_cid:
            return False
        if sns_tid is not None:
            try:
                msg_tid = int(thread_id) if thread_id is not None else None
            except (TypeError, ValueError):
                msg_tid = None
            return msg_tid == sns_tid
        return True

    return not owner_cid and not sns_cid


def tg_send_text(chat_id: str, text: str, reply_markup: dict = None, thread_id: int = None):
    body = {"chat_id": str(chat_id), "text": text[:4000]}
    if thread_id:
        body["message_thread_id"] = int(thread_id)
    if reply_markup:
        body["reply_markup"] = reply_markup
    return tg_api("sendMessage", body)


def tg_download_file_bytes(file_id: str) -> bytes:
    info = tg_api("getFile", {"file_id": file_id})
    if not info or not info.get("ok"):
        return b""
    file_path = info["result"]["file_path"]
    dl_url = f"https://api.telegram.org/file/bot{BotConfig.TELEGRAM_BOT_TOKEN}/{file_path}"
    r = requests.get(dl_url, timeout=25)
    return r.content if r.status_code == 200 else b""


def build_draft_preview_message(draft: dict) -> tuple:
    has_img = bool(draft.get("image_path"))
    memo_line = f"• 입력 메모: {draft.get('memo')}\n" if draft.get("memo") else ""
    store = BotConfig.STORE_NAME or "분당그릴"
    msg = (
        f"📝 [{store} SNS 원고 초안 완성]\n"
        f"{memo_line}"
        f"• 사진 첨부: {'있음 (비율 자동보정 완료)' if has_img else '없음 (스레드 텍스트 전용)'}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🧵 [스레드(Threads) 원고 — 사장님 썰 톤]\n"
        f"{draft['threads_text']}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📸 [인스타그램 피드 원고]\n"
        f"{draft['instagram_caption']}"
    )
    did = draft["id"]
    row1 = [{"text": "🧵 스레드만 발행", "callback_data": f"pub_th:{did}"}]
    if has_img:
        row1.insert(0, {"text": "🚀 지금 둘 다 발행", "callback_data": f"pub_both:{did}"})
        row1.append({"text": "📸 인스타만 발행", "callback_data": f"pub_ig:{did}"})

    keyboard = {
        "inline_keyboard": [
            row1,
            [
                {"text": "🕔 퇴근 골든타임 예약", "callback_data": f"sched_gold:{did}"},
                {"text": "🔄 글 다시 쓰기", "callback_data": f"regen:{did}"},
                {"text": "❌ 취소", "callback_data": f"cancel:{did}"},
            ],
        ]
    }
    return msg, keyboard


# ==============================================================================
# Core Publishing Execution
# ==============================================================================
def execute_publish_draft(draft: dict, mode: str = "both") -> str:
    """
    draft를 지정된 채널('both', 'threads', 'instagram')에 실제 업로드하고 결과 요약을 반환합니다.
    """
    img_path_str = draft.get("image_path", "")
    img_url = ""
    logs = []

    if img_path_str and Path(img_path_str).exists():
        raw_b = Path(img_path_str).read_bytes()
        norm_jpg = normalize_image_for_meta(raw_b)
        ok_host, url_or_err = host_image_public_url(norm_jpg, stem_hint=Path(img_path_str).stem)
        if ok_host:
            img_url = url_or_err
        else:
            logs.append(f"⚠️ 이미지 호스팅 실패: {url_or_err}")
            if mode == "instagram":
                return "\n".join(logs)

    if mode in ("both", "threads"):
        if BotConfig.THREADS_USER_ID and BotConfig.THREADS_ACCESS_TOKEN:
            ok_th, msg_th = publish_to_threads(draft["threads_text"], image_url=img_url)
            logs.append(f"{'✅' if ok_th else '❌'} {msg_th}")
        else:
            logs.append("⏭️ Threads 토큰 미설정 (건너뜀)")

    if mode in ("both", "instagram"):
        if not img_url:
            logs.append("⏭️ 사진이 없어 Instagram 피드는 건너뛰었습니다.")
        elif BotConfig.IG_USER_ID and BotConfig.IG_ACCESS_TOKEN:
            ok_ig, msg_ig = publish_to_instagram(draft["instagram_caption"], image_url=img_url)
            logs.append(f"{'✅' if ok_ig else '❌'} {msg_ig}")
        else:
            logs.append("⏭️ Instagram 토큰 미설정 (건너뜀)")

    # 원본이 queue_photos 폴더 파일이었다면 published_archive로 이동
    orig_q = draft.get("source_queue_file", "")
    if orig_q and Path(orig_q).exists():
        dest = ARCHIVE_DIR / f"{kst_now().strftime('%Y%m%d_%H%M%S')}_{Path(orig_q).name}"
        shutil.move(orig_q, dest)
        logs.append(f"📁 큐 사진 보관함 이동 완료 ({dest.name})")

    # 임시 캐시 파일 정리
    if img_path_str and str(DRAFTS_CACHE_DIR) in img_path_str and Path(img_path_str).exists():
        try:
            Path(img_path_str).unlink()
        except Exception:
            pass

    return "\n".join(logs)


def create_draft_from_photo_or_memo(
    state: dict,
    image_bytes: bytes = None,
    memo: str = "",
    source_queue_file: str = "",
) -> dict:
    did = uuid.uuid4().hex[:8]
    saved_img_path = ""
    if image_bytes:
        norm_jpg = normalize_image_for_meta(image_bytes)
        tmp_p = DRAFTS_CACHE_DIR / f"draft_{did}.jpg"
        tmp_p.write_bytes(norm_jpg)
        saved_img_path = str(tmp_p)

    copy_res = generate_sns_dual_copy(
        image_bytes=image_bytes,
        mime_type="image/jpeg",
        owner_memo=memo,
    )
    draft = {
        "id": did,
        "created_at": kst_now().isoformat(),
        "memo": memo,
        "image_path": saved_img_path,
        "source_queue_file": source_queue_file,
        "threads_text": copy_res["threads_text"],
        "instagram_caption": copy_res["instagram_caption"],
    }
    state.setdefault("drafts", {})[did] = draft
    save_state(state)
    return draft


# ==============================================================================
# Telegram Event Loop & Folder Queue Scheduler
# ==============================================================================
def handle_telegram_update(upd: dict, state: dict):
    store = BotConfig.STORE_NAME or "분당그릴"

    # 1) 인라인 버튼 클릭 처리
    if "callback_query" in upd:
        cb = upd["callback_query"]
        cb_id = cb["id"]
        cb_msg = cb.get("message") or {}
        chat_id = str((cb_msg.get("chat") or {}).get("id", ""))
        thread_id = cb_msg.get("message_thread_id")
        from_id = str((cb.get("from") or {}).get("id", ""))
        if not is_allowed_sns_context(chat_id, thread_id, from_id=from_id):
            return

        data = str(cb.get("data", ""))
        tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
        if ":" not in data:
            return
        action, did = data.split(":", 1)
        draft = state.get("drafts", {}).get(did)
        if not draft:
            tg_send_text(chat_id, "⚠️ 이미 처리되었거나 만료된 초안입니다.", thread_id=thread_id)
            return

        if action in ("pub_both", "pub_th", "pub_ig"):
            mode_map = {"pub_both": "both", "pub_th": "threads", "pub_ig": "instagram"}
            tg_send_text(chat_id, "⏳ 공식 API로 업로드를 시작합니다 (약 10~20초 소요)...", thread_id=thread_id)
            result_txt = execute_publish_draft(draft, mode=mode_map[action])
            state["last_published_at"] = kst_now().isoformat()
            state["next_auto_publish_at"] = compute_next_intermittent_datetime().isoformat()
            state["drafts"].pop(did, None)
            save_state(state)
            tg_send_text(
                chat_id,
                f"🎉 [{store} 발행 처리 결과]\n{result_txt}\n\n• 다음 자동 큐 예정: {state['next_auto_publish_at'][:16].replace('T', ' ')}",
                thread_id=thread_id,
            )

        elif action == "sched_gold":
            gold_dt = compute_today_or_tomorrow_golden_time()
            state.setdefault("scheduled_drafts", []).append({
                "draft_id": did,
                "publish_at": gold_dt.isoformat(),
                "chat_id": chat_id,
                "thread_id": thread_id,
            })
            save_state(state)
            tg_send_text(
                chat_id,
                f"🕔 퇴근 골든타임({gold_dt.strftime('%m/%d %H:%M')})에 스레드+인스타 동시 발행으로 예약되었습니다!",
                thread_id=thread_id,
            )

        elif action == "regen":
            img_b = Path(draft["image_path"]).read_bytes() if (draft.get("image_path") and Path(draft["image_path"]).exists()) else None
            new_copy = generate_sns_dual_copy(image_bytes=img_b, owner_memo=draft.get("memo", ""))
            draft["threads_text"] = new_copy["threads_text"]
            draft["instagram_caption"] = new_copy["instagram_caption"]
            save_state(state)
            msg, kb = build_draft_preview_message(draft)
            tg_send_text(chat_id, "🔄 새로운 어조로 다시 작성했습니다!\n\n" + msg, reply_markup=kb, thread_id=thread_id)

        elif action == "cancel":
            if draft.get("image_path") and Path(draft["image_path"]).exists():
                try:
                    Path(draft["image_path"]).unlink()
                except Exception:
                    pass
            state["drafts"].pop(did, None)
            save_state(state)
            tg_send_text(chat_id, "❌ 해당 초안을 취소했습니다.", thread_id=thread_id)
        return

    # 2) 일반 메시지 / 현장 사진 수신 처리
    msg_obj = upd.get("message")
    if not msg_obj:
        return
    chat_id = str((msg_obj.get("chat") or {}).get("id", ""))
    thread_id = msg_obj.get("message_thread_id")
    from_id = str((msg_obj.get("from") or {}).get("id", ""))
    if not is_allowed_sns_context(chat_id, thread_id, from_id=from_id):
        return

    raw_text_in = str(msg_obj.get("text") or msg_obj.get("caption") or "").strip()
    text_in = re.sub(r"^(/\S+?)@\S+", r"\1", raw_text_in).strip()

    if text_in.startswith("/start") or text_in.startswith("/help"):
        q_cnt = len(list_queue_photos())
        tg_send_text(
            chat_id,
            (
                f"🥩 [{store} 스레드·인스타 자동 발행 봇]\n"
                f"• 사진(+한줄 캡션)을 여기에 보내시면 AI가 스레드/인스타 원고를 작성해 확인 버튼을 띄워드려요.\n"
                f"• 텍스트만 보내시면 스레드 단독 글 초안을 만들어 드립니다.\n"
                f"• /status : 대기 폴더 사진({q_cnt}장) 및 다음 자동 발행 시각 확인\n"
                f"• /queue_now : 대기 폴더(queue_photos)에서 지금 1장 꺼내 초안 만들기"
            ),
            thread_id=thread_id,
        )
        return

    if text_in.startswith("/status"):
        q_files = list_queue_photos()
        nxt = state.get("next_auto_publish_at", "미정")[:16].replace("T", " ")
        lst = state.get("last_published_at", "없음")[:16].replace("T", " ")
        sched_cnt = len(state.get("scheduled_drafts", []))
        def_cid, def_tid = get_default_sns_target()
        route_desc = f"{def_cid} (토픽 #{def_tid})" if def_tid else (def_cid or "미설정")
        tg_send_text(
            chat_id,
            (
                f"📊 [{store} SNS 자동화 상태]\n"
                f"• 알림 수신 토픽/방: {route_desc}\n"
                f"• queue_photos 대기 사진: {len(q_files)}장\n"
                f"• 골든타임 예약 대기: {sched_cnt}건\n"
                f"• 최근 발행 일시: {lst}\n"
                f"• 다음 간헐적 자동 발행: {nxt}\n"
                f"• Threads 연동: {'ON' if BotConfig.THREADS_ACCESS_TOKEN else '미설정'}\n"
                f"• Instagram 연동: {'ON' if BotConfig.IG_ACCESS_TOKEN else '미설정'}"
            ),
            thread_id=thread_id,
        )
        return

    if text_in.startswith("/queue_now"):
        q_files = list_queue_photos()
        if not q_files:
            tg_send_text(chat_id, "📂 `sns-bot/queue_photos` 폴더에 대기 중인 사진이 없습니다.", thread_id=thread_id)
            return
        target_p = q_files[0]
        hint = re.sub(r"[_\-]+", " ", target_p.stem).strip()
        memo_hint = "" if re.match(r"^(IMG|DSC|KakaoTalk|photo|\d+)", hint, re.I) else hint
        tg_send_text(chat_id, f"📸 대기 사진 `{target_p.name}`으로 원고를 작성 중입니다...", thread_id=thread_id)
        draft = create_draft_from_photo_or_memo(
            state,
            image_bytes=target_p.read_bytes(),
            memo=memo_hint,
            source_queue_file=str(target_p),
        )
        preview_txt, kb = build_draft_preview_message(draft)
        tg_send_text(chat_id, preview_txt, reply_markup=kb, thread_id=thread_id)
        return

    # 사진 메시지 수신
    if "photo" in msg_obj and msg_obj["photo"]:
        best_photo = msg_obj["photo"][-1]
        tg_send_text(chat_id, "✍️ 사진 확인! 사장님 말투로 스레드 & 인스타 원고를 각각 작성 중입니다...", thread_id=thread_id)
        img_bytes = tg_download_file_bytes(best_photo["file_id"])
        draft = create_draft_from_photo_or_memo(state, image_bytes=img_bytes, memo=text_in)
        preview_txt, kb = build_draft_preview_message(draft)
        tg_send_text(chat_id, preview_txt, reply_markup=kb, thread_id=thread_id)
        return

    # 텍스트 단독 메시지 수신 (스레드 썰 글감)
    if text_in and not text_in.startswith("/"):
        tg_send_text(chat_id, "✍️ 보내주신 한 줄 메모로 스레드 글 초안을 다듬는 중입니다...", thread_id=thread_id)
        draft = create_draft_from_photo_or_memo(state, image_bytes=None, memo=text_in)
        preview_txt, kb = build_draft_preview_message(draft)
        tg_send_text(chat_id, preview_txt, reply_markup=kb, thread_id=thread_id)


def auto_renew_threads_token_if_needed(state: dict):
    """30일마다 Threads 60일 장기 토큰을 자동 연장하여 .env에 반영합니다."""
    if not BotConfig.THREADS_ACCESS_TOKEN:
        return
    now = kst_now()
    last_ref = state.get("last_threads_token_refresh", "")
    if last_ref:
        try:
            days_passed = (now - datetime.datetime.fromisoformat(last_ref)).days
            if days_passed < 25:
                return
        except Exception:
            pass
    ok, new_tok = refresh_threads_token(BotConfig.THREADS_ACCESS_TOKEN)
    if ok and new_tok:
        env_p = BASE_DIR / ".env"
        if env_p.exists():
            updated_lines = [
                f"THREADS_ACCESS_TOKEN={new_tok}" if ln.startswith("THREADS_ACCESS_TOKEN=") else ln
                for ln in env_p.read_text(encoding="utf-8").splitlines()
            ]
            env_p.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
        BotConfig.THREADS_ACCESS_TOKEN = new_tok
        state["last_threads_token_refresh"] = now.isoformat()
        save_state(state)
        log_info("[TOKEN] Threads 장기 토큰 60일 자동 연장 완료")


def check_scheduled_and_folder_queue(state: dict, force_once: bool = False):
    auto_renew_threads_token_if_needed(state)
    now = kst_now()
    default_cid, default_tid = get_default_sns_target()
    store = BotConfig.STORE_NAME or "분당그릴"

    # 1) 텔레그램에서 [골든타임 예약] 걸어둔 항목 처리
    remaining_sched = []
    for item in state.get("scheduled_drafts", []):
        pub_dt = datetime.datetime.fromisoformat(item["publish_at"])
        if now >= pub_dt:
            did = item["draft_id"]
            draft = state.get("drafts", {}).get(did)
            if draft:
                mode = "both" if draft.get("image_path") else "threads"
                res_txt = execute_publish_draft(draft, mode=mode)
                state["last_published_at"] = now.isoformat()
                state["next_auto_publish_at"] = compute_next_intermittent_datetime(now).isoformat()
                state["drafts"].pop(did, None)
                t_cid = item.get("chat_id") or default_cid
                t_tid = item.get("thread_id") if item.get("chat_id") else default_tid
                if t_cid:
                    tg_send_text(t_cid, f"⏰ [{store} 골든타임 예약 발행 완료]\n{res_txt}", thread_id=t_tid)
        else:
            remaining_sched.append(item)
    if len(remaining_sched) != len(state.get("scheduled_drafts", [])):
        state["scheduled_drafts"] = remaining_sched
        save_state(state)

    # 2) queue_photos 폴더 간헐적 자동 발행 체크
    if not BotConfig.AUTO_QUEUE_ENABLED and not force_once:
        return

    q_files = list_queue_photos()
    if not q_files:
        return

    if not state.get("next_auto_publish_at"):
        state["next_auto_publish_at"] = compute_today_or_tomorrow_golden_time().isoformat()
        save_state(state)

    next_dt = datetime.datetime.fromisoformat(state["next_auto_publish_at"])
    if now < next_dt and not force_once:
        return

    target_p = q_files[0]
    hint = re.sub(r"[_\-]+", " ", target_p.stem).strip()
    memo_hint = "" if re.match(r"^(IMG|DSC|KakaoTalk|photo|image|\d+)", hint, re.I) else hint

    draft = create_draft_from_photo_or_memo(
        state,
        image_bytes=target_p.read_bytes(),
        memo=memo_hint,
        source_queue_file=str(target_p),
    )

    if BotConfig.AUTO_REQUIRE_APPROVAL and default_cid:
        preview_txt, kb = build_draft_preview_message(draft)
        tg_send_text(
            default_cid,
            f"📂 [{store} 자동 큐 도래 — 승인 대기 ({target_p.name})]\n\n" + preview_txt,
            reply_markup=kb,
            thread_id=default_tid,
        )
        state["next_auto_publish_at"] = compute_next_intermittent_datetime(now).isoformat()
        save_state(state)
    else:
        res_txt = execute_publish_draft(draft, mode="both")
        state["last_published_at"] = now.isoformat()
        state["next_auto_publish_at"] = compute_next_intermittent_datetime(now).isoformat()
        state["drafts"].pop(draft["id"], None)
        save_state(state)
        log_info(f"자동 큐 발행 완료: {target_p.name} | {res_txt}")
        if default_cid:
            tg_send_text(
                default_cid,
                (
                    f"🤖 [{store} 폴더 큐 간헐적 자동 발행 완료]\n"
                    f"• 파일: {target_p.name}\n"
                    f"{res_txt}\n\n"
                    f"• 남은 큐 사진: {len(list_queue_photos())}장\n"
                    f"• 다음 예정 시각: {state['next_auto_publish_at'][:16].replace('T', ' ')}"
                ),
                thread_id=default_tid,
            )


def run_dry_test(photo_arg: str = "", memo_arg: str = ""):
    print("=== [분당그릴 스레드·인스타 원고 생성 Dry-Run 테스트] ===")
    img_bytes = None
    if photo_arg and Path(photo_arg).exists():
        raw_b = Path(photo_arg).read_bytes()
        norm_b = normalize_image_for_meta(raw_b)
        print(f"• 사진 정규화 성공: 원본 {len(raw_b):,}B -> Meta 규격 JPEG {len(norm_b):,}B")
        img_bytes = norm_b

    res = generate_sns_dual_copy(image_bytes=img_bytes, owner_memo=memo_arg)
    print(f"• 사용 엔진: {res.get('engine')}")
    print("\n--- [1] 스레드(Threads) 원고 ---")
    print(res["threads_text"])
    print("\n--- [2] 인스타그램(Instagram) 원고 ---")
    print(res["instagram_caption"])


def run_daemon():
    if not acquire_single_instance_lock():
        log_info("[SKIP] 이미 분당그릴 SNS 봇이 백그라운드에서 실행 중입니다. 중복 실행을 방지합니다.")
        return

    state = load_state()
    if not state.get("next_auto_publish_at"):
        state["next_auto_publish_at"] = compute_today_or_tomorrow_golden_time().isoformat()
        save_state(state)

    log_info("============================================================")
    log_info(f"🥩 분당그릴 스레드 · 인스타그램 자동 발행 봇 가동 시작 (PID={os.getpid()})")
    log_info(f"• 대기 폴더(queue_photos): {len(list_queue_photos())}장")
    log_info(f"• 다음 자동 큐 예정 시각 : {state['next_auto_publish_at'][:16].replace('T', ' ')}")
    log_info(f"• 텔레그램 실시간 수신   : {'활성화' if BotConfig.TELEGRAM_BOT_TOKEN else '미설정 (폴더 큐만 작동)'}")
    log_info("============================================================")

    last_sched_check = 0.0
    while True:
        try:
            if BotConfig.TELEGRAM_BOT_TOKEN:
                res = tg_api(
                    "getUpdates",
                    {"offset": state.get("tg_offset", 0), "timeout": 20},
                )
                if res and res.get("ok"):
                    for upd in res.get("result", []):
                        state["tg_offset"] = upd["update_id"] + 1
                        handle_telegram_update(upd, state)
                    save_state(state)
            else:
                time.sleep(20)

            if time.time() - last_sched_check >= 45:
                check_scheduled_and_folder_queue(state, force_once=False)
                last_sched_check = time.time()
        except KeyboardInterrupt:
            log_info("봇을 안전하게 종료합니다.")
            break
        except Exception as err:
            log_info(f"[WARN] 루프 일시 오류 (5초 후 재시도): {err}")
            time.sleep(5)


if __name__ == "__main__":
    if "--dry-run" in sys.argv:
        idx = sys.argv.index("--dry-run")
        p_arg = sys.argv[idx + 1] if len(sys.argv) > idx + 1 and not sys.argv[idx + 1].startswith("-") else ""
        m_arg = sys.argv[idx + 2] if len(sys.argv) > idx + 2 else ""
        if p_arg and not Path(p_arg).exists() and not m_arg:
            m_arg, p_arg = p_arg, ""
        run_dry_test(p_arg, m_arg)
    elif "--once" in sys.argv:
        st_data = load_state()
        check_scheduled_and_folder_queue(st_data, force_once=False)
    else:
        run_daemon()
