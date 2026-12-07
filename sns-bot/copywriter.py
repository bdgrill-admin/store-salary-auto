"""
================================================================================
[파일명] sns-bot/copywriter.py
[역할] 사진 + 한 줄 메모를 받아 '스레드 전용(자영업 사장님 썰 톤)'과
       '인스타그램 피드 전용(정갈한 매장 감성 + 해시태그)' 2종 원고로 각각 작성
================================================================================
"""

import json
import base64
import random
import datetime
import requests
from config import BotConfig

KST = datetime.timezone(datetime.timedelta(hours=9))

STORE_SYSTEM_PROMPT = """당신은 경기도 성남시 분당구 미금역 먹자골목에서 2018년부터 8년째 숙성 한돈 참숯구이 전문점 '분당그릴'을 직접 운영하고 있는 사장입니다.

[매장 핵심 팩트 — 거짓 정보 절대 금지]
- 상호: 분당그릴 (미금역 먹자골목, 미금일로 74번길 13-3 1층)
- 특징: 한돈자조금 공식 한돈인증점, 백탄 참숯 화로, 직원이 첫 점부터 끝까지 직접 다 구워주는 풀그릴링 서비스
- 대표 메뉴: 두툼한 특숙성목살, 특숙성삼겹살, 특수부위(가브리·갈매기·꼬들살), 마무리 1순위 제주젓갈볶음밥, 묵은지 등뼈김치찌개, 파김치·동치미 밑반찬
- 공간/편의: 최대 50명 단체회식 가능, 아기의자 보유, 성남사랑상품권(chak)·아동수당카드 가능
- 영업시간: 평일 16:00~22:00(브레이크타임 없음), 주말 12:00~22:00(브레이크 15:00~17:00)

[절대 지켜야 할 글쓰기 원칙]
1. 스레드(threads_text):
   - 절대 광고 대행사나 챗GPT 말투("안녕하세요 분당그릴입니다!", "프리미엄 미식의 향연", "지금 바로 방문하세요!", 이모지 도배)를 쓰지 마세요.
   - 장사 준비하거나 숯불 피우다 스마트폰으로 툭 적은 듯한 '진짜 동네 고깃집 사장님의 솔직하고 담백한 독백/일상 톤'으로 3~5문장(110~260자 이내)만 쓰세요.
   - 사진 속 디테일(고기 단면 두께, 마블링, 숯불 화력, 보글거리는 찌개, 볶음밥, 조용히 오픈 준비 끝낸 홀 풍경 등)을 자연스럽게 언급하세요.
   - 해시태그는 아예 안 쓰거나 맨 끝에 딱 1개(#분당그릴 또는 #미금역)만 붙이세요.
2. 인스타그램(instagram_caption):
   - 방문 전 매장을 검색해 보는 손님에게 신뢰와 군침을 주는 정갈하고 따뜻한 톤(220~420자)으로 작성하세요.
   - 본문 하단에 위치/영업시간 한 줄 안내와 로컬 핵심 해시태그 8~11개를 깔끔하게 배치하세요.

반드시 아래 JSON 형식으로만 응답하세요:
{
  "threads_text": "스레드 본문 문자열",
  "instagram_caption": "인스타그램 본문 + 해시태그 문자열"
}
"""

FALLBACK_THREADS_POOL = [
    (
        "오픈 전에 오늘 들어온 한돈 목살 손질하다가 단면이 너무 좋아서 한 장 찍었습니다.\n"
        "8년째 매일 고기를 만지는데도 이렇게 마블링 촘촘한 원육 들어오는 날은 괜히 숯불 피울 때부터 기분이 좋네요.\n"
        "오늘도 4시부터 천천히 불 올려두겠습니다."
    ),
    (
        "가끔 손님들이 왜 직원들이 처음부터 끝까지 고기를 다 구워주냐고 물어보십니다.\n"
        "솔직히 두툼하게 숙성한 한돈은 백탄 참숯에서 뒤집는 타이밍 10초 차이로 육즙이 확 달라지거든요.\n"
        "기껏 좋은 원육 들여놨는데 타버리면 제가 제일 아까워서 그렇습니다 ㅎㅎ 편하게 대화만 나누다 가세요."
    ),
    (
        "비 오거나 바람 찬 날엔 이상하게 고기 드시고 제주젓갈볶음밥 찾으시는 테이블이 훨씬 많습니다.\n"
        "무쇠 불판 열기 남아있을 때 젓갈 양념 살짝 눌려서 긁어 드리면 술 안 드시던 분들도 숟가락을 못 놓으시네요.\n"
        "오늘 저녁 미금역 골목도 슬슬 숯 향기 올라옵니다."
    ),
    (
        "오후 3시 반, 홀 환기구 닦아놓고 원목 테이블 간격 맞추고 나면 하루 중 제일 고요한 시간입니다.\n"
        "단체 회식 오시는 팀들은 막내분들이 고기 굽느라 밥도 제대로 못 먹는 경우가 많아서, 저희는 그냥 집게 내려놓으시라고 말씀드려요.\n"
        "오늘도 든든한 저녁 한 끼 준비해 두겠습니다."
    ),
    (
        "파김치랑 묵은지 상태가 딱 맛있게 익었습니다.\n"
        "참숯에 구운 삼겹살 첫 점은 소금만 살짝 찍어 드시고, 두 번째 점에 파김치 올려 드시면 느끼할 틈이 없어요.\n"
        "퇴근길에 고기 생각나시면 미금역 골목으로 편하게 들러주세요."
    ),
]


def _build_fallback_copy(memo: str = "", weekday_kr: str = "오늘") -> dict:
    memo_clean = str(memo or "").strip()
    if memo_clean:
        threads_txt = (
            f"{memo_clean}\n\n"
            f"{weekday_kr} 오픈 준비하면서 한 컷 남겼습니다. "
            f"좋은 한돈 원육에 백탄 참숯 화력 제대로 올려두었으니 퇴근길에 집게 내려놓고 편하게 식사하러 들러주세요."
        )
        ig_intro = memo_clean
    else:
        threads_txt = random.choice(FALLBACK_THREADS_POOL)
        ig_intro = threads_txt.splitlines()[0]

    ig_caption = (
        f"{ig_intro}\n\n"
        f"두툼하게 숙성한 공식 한돈인증점 원육을 백탄 참숯 위에서 숙련된 직원이 처음부터 끝까지 맛있게 구워드립니다.\n"
        f"소중한 모임과 가족 외식 자리, 굽는 번거로움 없이 편안한 식사 시간을 즐겨보세요.\n\n"
        f"📍 분당그릴 — 성남시 분당구 미금일로 74번길 13-3 1층 (미금역 먹자골목)\n"
        f"🕒 평일 16:00–22:00 / 주말 12:00–22:00 (BT 15:00–17:00)\n"
        f"📞 네이버 예약 · 단체회식(최대 50석) 문의: 031-713-0342\n\n"
        f"#분당그릴 #미금역맛집 #미금역고기집 #미금역삼겹살 #미금역목살 #미금역회식 #분당고기집 #구미동맛집 #분당가족외식 #한돈인증점"
    )
    return {
        "threads_text": threads_txt[:490],
        "instagram_caption": ig_caption[:2100],
        "engine": "template_fallback",
    }


def generate_sns_dual_copy(image_bytes: bytes = None, mime_type: str = "image/jpeg", owner_memo: str = "") -> dict:
    """
    사진 바이트(선택)와 사장님 한 줄 메모(선택)를 받아
    Threads용 원고와 Instagram 피드용 원고를 동시에 생성합니다.
    """
    now_kst = datetime.datetime.now(KST)
    weekdays = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
    w_kr = weekdays[now_kst.weekday()]
    time_context = f"현재 시각: {now_kst.strftime('%Y-%m-%d')} {w_kr} {now_kst.strftime('%H:%M')}"

    api_key = BotConfig.GEMINI_API_KEY
    if not api_key:
        return _build_fallback_copy(owner_memo, w_kr)

    user_prompt = (
        f"[{time_context}]\n"
        f"사장님 현장 한 줄 메모: \"{owner_memo.strip() or '(별도 메모 없음 — 첨부된 사진의 먹음직스러운 포인트나 매장 분위기를 보고 자연스럽게 작성)'}\"\n\n"
        "위 시점과 사진, 메모를 바탕으로 스레드(threads_text)와 인스타그램(instagram_caption) 원고를 JSON으로 작성하세요."
    )

    parts = [{"text": user_prompt}]
    if image_bytes:
        parts.insert(
            0,
            {
                "inline_data": {
                    "mime_type": mime_type or "image/jpeg",
                    "data": base64.b64encode(image_bytes).decode("ascii"),
                }
            },
        )

    payload = {
        "system_instruction": {"parts": [{"text": STORE_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.85,
            "responseMimeType": "application/json",
        },
    }

    candidate_models = list(dict.fromkeys([
        BotConfig.GEMINI_MODEL,
        "gemini-flash-latest",
        "gemini-3-flash-preview",
        "gemini-3.1-flash-lite-preview",
    ]))
    for model_name in candidate_models:
        if not model_name:
            continue
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=25)
            if resp.status_code == 200:
                candidates = resp.json().get("candidates", [])
                if candidates:
                    raw_txt = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                    parsed = json.loads(raw_txt)
                    t_txt = str(parsed.get("threads_text", "")).strip()
                    i_txt = str(parsed.get("instagram_caption", "")).strip()
                    if t_txt and i_txt:
                        return {
                            "threads_text": t_txt[:490],
                            "instagram_caption": i_txt[:2100],
                            "engine": model_name,
                        }
        except Exception:
            continue

    return _build_fallback_copy(owner_memo, w_kr)
