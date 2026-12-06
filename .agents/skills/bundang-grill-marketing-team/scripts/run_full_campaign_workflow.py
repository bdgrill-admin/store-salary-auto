"""
분당그릴 6인 AI 마케팅 에이전트팀 풀퍼널 캠페인 생성 워크플로우 (run_workflow 전용)
사용법:
  run_workflow(
      ScriptPath="c:/Users/User/Desktop/store-salary-auto/.agents/skills/bundang-grill-marketing-team/scripts/run_full_campaign_workflow.py",
      Args={"goal": "연말 50인 직장인 단체회식 예약 선점 및 평일 초저녁 좌석 가동률 상승"},
      Description="분당그릴 6인 마케팅 에이전트팀 주간 캠페인 패키지 생성"
  )
"""

goal = (args or {}).get("goal", "이번 주 분당그릴 매출 5,500만 원 회복을 위한 회식·가족외식 통합 캠페인")
playbook_hint = (
    "매장명: 분당그릴(미금역 먹자골목, 한돈인증점, 백탄 참숯 풀그릴링, 최대 50명 회식, "
    "성남사랑상품권 chak·아동수당카드 가능, 주력: 특숙성목살 18,000원/원가율 16.5%, "
    "킬러 식사: 제주젓갈볶음밥 9,000원·등뼈김치찌개 9,000원). "
    "자세한 기준은 .agents/skills/bundang-grill-marketing-team/references/brand_and_playbooks.md 참고."
)

phase("1단계: CMO 전략 기획 & 손익 설계")
cmo_plan = await agent(
    f"[역할: 분당그릴 CMO 전략 에이전트]\n{playbook_hint}\n\n"
    f"목표: {goal}\n"
    "먼저 `.agents/skills/bundang-grill-marketing-team/references/brand_and_playbooks.md`를 읽고, "
    "이번 캠페인의 (1) 핵심 타겟 & 시간대, (2) 메인 푸시 구이 메뉴와 증정 미끼 사이드 메뉴 조합, "
    "(3) 테이블당 예상 객단가 및 증정 원가 대비 순마진 효과, (4) 핵심 슬로건 1줄을 수립하세요.",
    schema={
        "type": "object",
        "properties": {
            "campaign_title": {"type": "string"},
            "target_segment": {"type": "string"},
            "offer_hook": {"type": "string"},
            "margin_rationale": {"type": "string"},
            "key_slogan": {"type": "string"},
        },
        "required": ["campaign_title", "target_segment", "offer_hook", "margin_rationale", "key_slogan"],
    },
    role="1. CMO 전략 기획 에이전트",
)
log("CMO 기획 확정:", cmo_plan["campaign_title"])

phase("2단계: 채널별 전문 에이전트 3인 병렬 제작")
brief_context = (
    f"{playbook_hint}\n"
    f"- 캠페인명: {cmo_plan['campaign_title']}\n"
    f"- 핵심 타겟: {cmo_plan['target_segment']}\n"
    f"- 혜택 오퍼: {cmo_plan['offer_hook']}\n"
    f"- 슬로건: {cmo_plan['key_slogan']}\n"
)

tasks = [
    (
        "2. 플레이스·SEO 리서처",
        f"{brief_context}\n"
        "네이버 스마트플레이스 '새소식' 복붙용 원고(제목+본문+예약유도)와 네이버 예약 쿠폰 문구, "
        "그리고 홈페이지(bdgrill.kr) 상단 1줄 공지 배너 문구를 작성하세요.",
    ),
    (
        "3. 시즐 콘텐츠 스튜디오",
        f"{brief_context}\n"
        "(1) 인스타 릴스·네이버 클립·유튜브 쇼츠 겸용 15초 촬영 컷 편집 대본(0~3초/3~9초/9~15초) 및 캡션·해시태그, "
        "(2) 당근마켓 구미·금곡동 동네소식 원고(친근한 사장님 톤, 성남사랑상품권·아동수당카드 포함)를 작성하세요.",
    ),
    (
        "4. 리뷰·단체회식 매니저",
        f"{brief_context}\n"
        "(1) 미금·정자·판교 기업 총무/모임 간사에게 카톡·문자로 바로 보낼 수 있는 '최대 50인 단체회식 제안 안내문', "
        "(2) 이번 주 방문 고객 리뷰 답글 템플릿 2종(회식 고객용 / 가족외식 고객용)을 작성하세요.",
    ),
]

channel_outputs = await parallel(
    tasks,
    lambda item: agent(item[1], schema={"type": "string"}, role=item[0], model="flash"),
)

phase("3단계: 실행 오퍼레이터 & 성과 기준 패키징")
final_pack = await agent(
    f"[역할: 채널 실행 오퍼레이터 & 그로스 애널리스트]\n"
    f"CMO 기획: {cmo_plan}\n\n"
    f"[플레이스·SEO 산출물]\n{channel_outputs[0]}\n\n"
    f"[숏폼·당근 산출물]\n{channel_outputs[1]}\n\n"
    f"[회식·리뷰 산출물]\n{channel_outputs[2]}\n\n"
    "이용석 대표님과 매장 매니저가 이번 주 3분 만에 바로 복사·실행할 수 있도록 "
    "요일별 실행 체크리스트와 측정할 핵심 지표(목표 예약 팀 수, 손익분기 추가 테이블 수)를 하나의 완성된 실행 리포트로 통합하세요.",
    schema={"type": "string"},
    role="5&6. 실행 오퍼레이터 · 성과 애널리스트",
)

print(final_pack)
