"""
================================================================================
[파일명] sns-bot/server_ctl.py
[역할] 서버 PC 무창(Background) 상시 구동 워치독 · 부팅 자동실행 등록 · 상태확인 · 안전 정지
       (같은 서버 PC에서 돌아가는 naver_review_auto_bundle 등 다른 파이썬 프로세스는 절대 건드리지 않음)
================================================================================
"""

import os
import sys
import json
import time
import signal
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BOT_SCRIPT = BASE_DIR / "bot_runner.py"
LOG_FILE = BASE_DIR / "sns_bot.log"
STATE_FILE = BASE_DIR / "state.json"
QUEUE_DIR = BASE_DIR / "queue_photos"

BOT_PID_FILE = BASE_DIR / ".bot.pid"
WD_PID_FILE = BASE_DIR / ".watchdog.pid"
WD_LOCK_FILE = BASE_DIR / ".watchdog.lock"
STOP_FLAG = BASE_DIR / ".stop_watchdog"
_WD_LOCK_HANDLE = None

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

for _sn in ("stdout", "stderr"):
    _st = getattr(sys, _sn, None)
    if _st is not None and hasattr(_st, "reconfigure"):
        try:
            _st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def startup_vbs_path() -> Path:
    appdata = os.environ.get("APPDATA", "")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "bdgrill_sns_bot_autostart.vbs"


def is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
                creationflags=CREATE_NO_WINDOW,
                stderr=subprocess.DEVNULL,
            ).decode("cp949", errors="ignore")
            return f'"{pid}"' in out
        except Exception:
            return False
    else:
        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False


def read_pid(p: Path) -> int:
    if not p.exists():
        return 0
    try:
        return int(p.read_text(encoding="utf-8").strip())
    except Exception:
        return 0


def kill_pid_safely(pid: int):
    if not is_pid_running(pid):
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass


def acquire_watchdog_lock() -> bool:
    global _WD_LOCK_HANDLE
    try:
        fh = open(WD_LOCK_FILE, "a+b")
        fh.seek(0)
        if os.name == "nt":
            import msvcrt
            fh.write(b"1")
            fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        _WD_LOCK_HANDLE = fh
        WD_PID_FILE.write_text(str(os.getpid()), encoding="utf-8")
        return True
    except Exception:
        return False


def run_watchdog():
    """검은 창 없이 백그라운드에서 bot_runner.py를 감시·자동 재시작합니다."""
    if not acquire_watchdog_lock():
        return

    py_exe = sys.executable
    while not STOP_FLAG.exists():
        proc = subprocess.Popen(
            [py_exe, str(BOT_SCRIPT)],
            cwd=str(BASE_DIR),
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        while proc.poll() is None:
            if STOP_FLAG.exists():
                kill_pid_safely(proc.pid)
                return
            time.sleep(2)
        if STOP_FLAG.exists():
            return
        time.sleep(10)


def resolve_pythonw() -> str:
    py_path = Path(sys.executable).resolve()
    pyw = py_path.with_name("pythonw.exe")
    return str(pyw) if pyw.exists() else str(py_path)


def cmd_install():
    if STOP_FLAG.exists():
        try:
            STOP_FLAG.unlink()
        except Exception:
            pass

    pyw_exe = resolve_pythonw()
    ctl_path = str((BASE_DIR / "server_ctl.py").resolve())
    work_dir = str(BASE_DIR.resolve())

    # 한글 경로(예: 바탕 화면)에서도 100% 작동하도록 UTF-16LE(BOM) VBS 생성
    vbs_code = (
        'Set WshShell = CreateObject("WScript.Shell")\r\n'
        f'WshShell.CurrentDirectory = "{work_dir}"\r\n'
        f'WshShell.Run """{pyw_exe}"" ""{ctl_path}"" watchdog", 0, False\r\n'
    )
    vbs_file = startup_vbs_path()
    vbs_file.parent.mkdir(parents=True, exist_ok=True)
    vbs_file.write_text(vbs_code, encoding="utf-16")
    print(f"✅ 윈도우 부팅 자동실행 등록 완료:\n   {vbs_file}")

    wd_pid = read_pid(WD_PID_FILE)
    bot_pid = read_pid(BOT_PID_FILE)
    if is_pid_running(wd_pid) or is_pid_running(bot_pid):
        print(f"ℹ️ 이미 백그라운드에서 SNS 봇이 정상 실행 중입니다. (Bot PID={bot_pid})")
    else:
        subprocess.Popen(
            [pyw_exe, ctl_path, "watchdog"],
            cwd=work_dir,
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(2.5)
        new_pid = read_pid(BOT_PID_FILE)
        print(f"🚀 백그라운드 무창 가동 시작 완료! (Bot PID={new_pid})")
        try:
            from config import BotConfig
            from bot_runner import tg_send_text, list_queue_photos
            if BotConfig.TELEGRAM_BOT_TOKEN and BotConfig.TELEGRAM_OWNER_CHAT_ID:
                tg_send_text(
                    BotConfig.TELEGRAM_OWNER_CHAT_ID,
                    (
                        "✅ [분당그릴 SNS 봇 — 서버 PC 상시 가동 시작]\n"
                        f"• 백그라운드 자동실행 등록 완료 (PID={new_pid})\n"
                        f"• queue_photos 대기 사진: {len(list_queue_photos())}장\n"
                        "• 이제 여기에 현장 사진(+한 줄 메모)을 보내시면 즉시 초안을 작성해 드립니다!"
                    ),
                )
                print("📱 대표님 텔레그램(@bdgrill_sns_bot)으로 가동 시작 알림을 전송했습니다.")
        except Exception:
            pass


def cmd_status():
    wd_pid = read_pid(WD_PID_FILE)
    bot_pid = read_pid(BOT_PID_FILE)
    wd_alive = is_pid_running(wd_pid)
    bot_alive = is_pid_running(bot_pid)
    autostart_on = startup_vbs_path().exists()

    q_cnt = len([p for p in QUEUE_DIR.iterdir() if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}]) if QUEUE_DIR.exists() else 0
    nxt = "미정"
    if STATE_FILE.exists():
        try:
            st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            nxt = st.get("next_auto_publish_at", "미정")[:16].replace("T", " ")
        except Exception:
            pass

    print("============================================================")
    print(" 📊 [분당그릴 SNS 자동 발행 봇 — 서버 실행 상태]")
    print("============================================================")
    print(f" • 봇 프로세스 상태      : {'🟢 실행 중 (PID=' + str(bot_pid) + ')' if bot_alive else '🔴 정지됨'}")
    print(f" • 자동복구 워치독 상태  : {'🟢 감시 중 (PID=' + str(wd_pid) + ')' if wd_alive else '⚪ 꺼짐'}")
    print(f" • 윈도우 부팅 자동실행  : {'🟢 등록됨' if autostart_on else '⚪ 미등록'}")
    print(f" • queue_photos 대기 사진: {q_cnt}장")
    print(f" • 다음 간헐적 발행 예정 : {nxt}")
    print("------------------------------------------------------------")
    if LOG_FILE.exists():
        lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()[-20:]
        print(" [최근 로그 20줄]")
        for ln in lines:
            print("  " + ln)
    else:
        print(" (아직 생성된 sns_bot.log 파일이 없습니다.)")
    print("============================================================")


def cmd_stop(remove_autostart: bool = False):
    STOP_FLAG.write_text("stop", encoding="utf-8")
    wd_pid = read_pid(WD_PID_FILE)
    bot_pid = read_pid(BOT_PID_FILE)
    kill_pid_safely(wd_pid)
    kill_pid_safely(bot_pid)
    time.sleep(0.5)
    print("🛑 분당그릴 SNS 봇만 안전하게 정지했습니다. (리뷰 답글 프로그램에는 영향 없음)")

    if remove_autostart:
        vbs = startup_vbs_path()
        if vbs.exists():
            vbs.unlink()
            print("🗑️ 윈도우 부팅 자동실행 등록도 해제했습니다.")


if __name__ == "__main__":
    action = sys.argv[1].lower() if len(sys.argv) > 1 else "status"
    if action == "watchdog":
        run_watchdog()
    elif action == "install":
        cmd_install()
    elif action == "stop":
        cmd_stop(remove_autostart=False)
    elif action == "uninstall":
        cmd_stop(remove_autostart=True)
    else:
        cmd_status()
