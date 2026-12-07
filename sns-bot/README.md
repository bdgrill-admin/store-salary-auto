# 분당그릴 독립형 스레드(Threads) · 인스타그램 자동 발행 봇 (`sns-bot`)

기존 매장 근태·급여 웹앱(`app.py`)과 **100% 분리된 독립 프로그램**입니다.  
Meta 공식 API(**Threads API** + **Instagram Graph API**)만 사용하므로 계정 제재 위험이 전혀 없으며, 같은 사진 1장으로 **스레드(솔직한 동네 고깃집 사장님 3~4줄 일상 톤)**와 **인스타그램(정갈한 매장 감성 + 로컬 해시태그)** 원고를 각각 다르게 작성해 올립니다.

---

## 1. 두 가지 작동 방식 (동시 지원)

1. **현장 텔레그램 10초 발행 (우선 모드)**
   - 매장에서 고기 손질하거나 숯불 피울 때 전용 텔레그램 봇에 **폰 사진 1장 + 한 줄 메모**(예: *"오늘 들어온 한돈 목살 마블링 미쳤다"*)를 전송합니다. (텍스트만 보내면 스레드 단독 글 생성)
   - 5초 뒤 AI가 답장으로 스레드·인스타 원고 초안을 보여주고 아래 버튼을 띄웁니다.
     - `[🚀 지금 둘 다 발행]` / `[🧵 스레드만 발행]` / `[📸 인스타만 발행]` / `[🕔 퇴근 골든타임 예약]` / `[🔄 글 다시 쓰기]`
2. **폴더 큐(`queue_photos/`) 간헐적 무인 발행**
   - `sns-bot/queue_photos/` 폴더에 미리 찍어둔 매장·고기·식사 사진 10~30장을 넣어둡니다.
   -*(팁: 파일명을 `특숙성목살_육즙.jpg`, `제주젓갈볶음밥.jpg`처럼 적어두면 AI가 파일명 힌트까지 반영합니다.)*
   - 설정된 **`2~4일` 랜덤 간격**마다 직장인 퇴근 골든타임(**`16:30 ~ 17:40`**)에 맞춰 사진 비율(`4:5` 세로 규격)을 자동 보정한 뒤 스레드와 인스타에 올리고 `published_archive/` 폴더로 자동 이동합니다.

---

## 2. 초기 세팅 순서 (최초 1회 · 약 10분)

### ① `.env` 파일 만들기
`sns-bot/.env.example` 파일을 복사해 `sns-bot/.env`로 이름을 바꾼 뒤 아래 키를 채웁니다.

### ② 필요한 키 발급처
1. **`GEMINI_API_KEY` (무료)**: [Google AI Studio](https://aistudio.google.com/apikey) → `Create API key`
2. **`TELEGRAM_BOT_TOKEN` (무료)**: 텔레그램 `@BotFather` 검색 → `/newbot` 입력 → 새 SNS 전용 봇 토큰 발급 후 봇에게 `/start` 한 번 전송 (`TELEGRAM_OWNER_CHAT_ID`는 대표님 ID `8402872291` 기본 입력됨)
3. **`IMGBB_API_KEY` 또는 `GITHUB_TOKEN` (택 1 · 무료)**:
   - 가장 간편한 방법: [api.imgbb.com](https://api.imgbb.com/) 로그인 후 `Get API Key` 클릭(10초 발급) → `IMGBB_API_KEY`에 입력 (또는 기존 홈페이지 배포용 `GITHUB_TOKEN` 입력)
4. **Meta 공식 `THREADS` & `INSTAGRAM` 토큰 (무료)**:
   - `@bdgrill0524` 인스타 계정이 **프로페셔널(비즈니스 또는 크리에이터)** 계정인지 확인
   - [Meta for Developers](https://developers.facebook.com/apps/) → **앱 만들기**
     - **스레드 연동**: 사용 사례에서 **`Threads API에 액세스`** 추가 → `threads_basic`, `threads_content_publish` 권한 체크 → `테스터 추가`에 본인 스레드 계정 수락 → **사용자 토큰 생성기**에서 60일 장기 토큰(`THREADS_ACCESS_TOKEN`) 및 `THREADS_USER_ID` 복사
     - **인스타 연동**: 제품 추가에서 **`Instagram`** (`Instagram Login을 사용한 API 설정`) → `instagram_business_basic`, `instagram_business_content_publish` 활성화 → 토큰 생성기에서 `IG_ACCESS_TOKEN` 및 `IG_USER_ID` 복사

---

## 3. 24시간 서버 PC 이전 및 원클릭 자동실행 방법 (추천)

기존 리뷰 답글 자동화가 돌아가는 상시 가동 서버 PC로 옮길 때는 코드 수정 없이 아래 **2단계**만 진행하면 됩니다.

1. 현재 PC의 **`sns-bot` 폴더 통째로** (안의 `.env` 파일 포함) USB 또는 원격으로 서버 PC 원하는 위치(예: 바탕화면)에 복사합니다.
2. 서버 PC의 `sns-bot` 폴더 안에서 **`1_서버PC_설치_및_자동실행등록.bat`** 을 **더블클릭 1번** 합니다.
   - 필수 패키지 자동 설치 → 윈도우 부팅 시 무창(검은 창 없음) 백그라운드 자동실행 등록 → 즉시 가동 시작 → 대표님 텔레그램(`@bdgrill_sns_bot`)으로 가동 완료 알림 발송까지 한 번에 끝납니다.
   - 서버 PC가 재부팅되거나 일시 네트워크 오류로 멈춰도 10초 뒤 자동으로 살아납니다.
   - 상태/로그 확인: **`2_상태확인_및_로그보기.bat`** 더블클릭
   - 일시 정지 또는 자동실행 해제: **`3_봇_정지_및_자동실행해제.bat`** 더블클릭 *(PID만 정밀 종료하므로 서버 PC의 리뷰 답글 파이썬 프로그램에는 전혀 영향을 주지 않습니다.)*

---

## 4. 수동 콘솔 실행 및 테스트 명령어

```powershell
# 1) API 키 연결 전 원고 품질 & 사진 4:5 보정 미리보기 테스트
cd c:\Users\User\Desktop\store-salary-auto\sns-bot
python bot_runner.py --dry-run "오늘 들어온 특숙성목살 단면 두께가 기가 막힙니다"

# 2) 콘솔 창을 띄워 수동 실행 (`start_sns_bot.bat` 더블클릭과 동일)
python bot_runner.py
```
