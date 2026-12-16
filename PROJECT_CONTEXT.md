# 분당그릴 통합 자동화 시스템 아키텍처 요약 (PROJECT_CONTEXT)

> 새 대화에서 분당그릴 전체 시스템(로컬 봇 · 통합관리 · SNS봇 · 관제실)을 빠르게 파악하기 위한 1장 요약입니다. (비밀번호·API 키·토큰 기재 금지)

## 1. 프로젝트 구성 (클라우드 웹앱 · 미니 PC 상시 봇 완전 분리)
1. **매장 통합관리 시스템 (Streamlit Cloud + Apps Script)**: `C:\Users\User\Desktop\store-salary-auto` (`github.com/bdgrill-admin/store-salary-auto`, 다매장 지원)
   - 출퇴근·주간스케줄·직원관리·급여정산·월말정산·식자재발주·메뉴관리·전자근로계약서·홈페이지(AEO/GEO `bdgrill.kr`)·**자동화 봇 관제(`views/bot_control.py`, `bot_hub_utils.py`)**
   - `봇_관제상태` / `봇_명령큐` / `봇_실행로그` 시트 허브로 미니 PC 자동화 봇(전용 Private Git 저장소)과 양방향 연동 (웹앱 무중단 분리)
   - `apps_script_webapp.gs`: 갤럭시 MacroDroid 우리은행 입금 / `chak` 지역화폐 결제 알림 수신 → 잔액·계좌 제거 → 구글 시트 `입금확인로그` 적재 → 텔레그램 발송 (`방ID:토픽ID` 형식 지원)
2. **미니 PC 로컬 자동화 봇 번들**: `C:\Users\User\Desktop\naver_review_auto_bundle`
   - 개발 PC 수정 후 원격으로 전용 미니 PC에 `.py`/`.txt` 복사 (`.env`, `browser_profile`, `*.json` 덮어쓰기 금지)
   - 네이버/구글 리뷰 AI 답글(`14:30`/`14:40`), 네이버 예약 브리핑(`16:00`/`12:00`), OK포스 예약 24시간 실시간 연동(20초), 리뷰노트 체험단(`10:15`/`23:30`, 180일 중복 제외), OK포스 월매출·현금시재 정산(`23:45`)
3. **인스타그램 · 스레드 자동 발행 봇 (미니 PC 상시 가동)**: `C:\Users\User\Desktop\naver_review_auto_bundle\sns-bot`
   - `bot_runner.py` + `server_ctl.py` + `publishers.py` (전용 봇 `@bdgrill_sns_bot`, Meta 공식 Threads API & Instagram Graph API, `queue_photos/` 간헐적 자동 발행 + 텔레그램 원터치 컨펌, 사진 호스팅은 `sns-media` 전용 브랜치만 사용하여 `main` 웹앱 재시작 방지)

## 2. 텔레그램 통합 관제실 (`분당그릴 본사 관제실`, 다매장 확장형)
- **그룹 ID (`chat_id`)**: `-1005848413300` (관리자 봇: `bdgrill0524`, `분당그릴SNS봇`)
- **토픽 ID (`message_thread_id`)**:
  - `#3` 💰 **매출·입금·시재** (`sales`): `okpos_sales_sync`, `okpos_cash_settlement`, MacroDroid Apps Script (`-1005848413300:3`)
  - `#6` 📅 **예약·현장운영** (`ops`): `okpos_booking_sync`, `naver_booking_alert`
  - `#9` 📣 **리뷰·체험단** (`marketing`, 무음 권장): `naver_review_auto`, `google_review_auto`, `reviewnote_auto`
  - `#12` ⚠️ **긴급·오류·부정리뷰** (`alert`, 알림 ON): 로그인 만료, 시스템 오류, 네이버/구글 3.5점 이하 부정 리뷰 보류 알림
  - `#15` 📱 **인스타·스레드**: `sns-bot` (`TELEGRAM_SNS_CHAT_ID=-1005848413300`, `TELEGRAM_SNS_THREAD_ID=15`, 타 토픽 오작동 격리)
  - `#23` 👥 **인사·근태·급여**: `store-salary-auto` 통합관리 웹앱 (`telegram_chat_id=-1005848413300:23` — 전자근로계약서 체결·보건증 만료·주간스케줄·정규직 특근/휴무·시급 변동·월별 급여정산 확정 보고)
- **원격 채널 변경**: 토픽 안에서 `/연결 매출|운영|리뷰|긴급`, `/방확인`, `/연결 현황` 입력 시 즉시 반영.

## 3. 매장 정산·회계 규칙 (분당그릴 OK포스 `[K93337]`)
- **실물 현금 + 지류 지역화폐 상품권** → OK포스 `단순현금(현금)` (= 돈통 시재 증가분)
- **계좌이체 + 지역화폐 QR(`chak`)** → OK포스 `상품권` (통합근태DB `1-PcmKzW2NCU2AQinTE6Hz8LwXuO-8-X3yux2_C7VKw8` `입금확인로그`와 1원 단위 교차검증)
- **블로그 체험단(5~6만 원 무료)** → `일반할인` / **선결제** → 회원 `포인트 조정` 후 `포인트 사용` 차감

## 4. 핵심 운영 원칙
- `store-salary-auto` 수정 시 검증 통과 후 즉시 `origin/main` 푸시 (Apps Script 변경 시 Google Apps Script 웹앱 새 버전 재배포 필요).
- 네이버 로그인(`nid.naver.com`) 자동 ID/PW 입력 코딩 금지.
