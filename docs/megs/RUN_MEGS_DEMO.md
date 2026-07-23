# MEGS Studio 온톨로지 데모 — 실행 & 시연 가이드

내일(화) MEGS Studio 미팅용 풀 데모. **소스 DB → 메타 생성 → 온톨로지 자동 승격 → 자연어 질의**
전 과정을 MEGS Studio 시스템 구성도 그대로 재현한다.

---

## 1. 실행 (1분)

```bash
cd /Users/jinwoop/Deveploment/megs-ontology-demo
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 서버 실행 (소스 DB는 최초 접근 시 자동 시드됨)
PYTHONPATH=src ONTOFORGE_FRESH=1 .venv/bin/uvicorn ontology_workshop.server:app \
  --host 127.0.0.1 --port 8000
```

브라우저 → **http://localhost:8000**

> 이미 `.venv`가 있으면 `source .venv/bin/activate` 후 마지막 uvicorn 줄만 실행.

---

## 2. 데모 시나리오 (미팅 10~15분)

헤더 우측에 데모용 버튼 3개가 추가됨: **🗄 소스DB · ⚙ 파이프라인 · 🎭 페르소나**

### 스텝 0 — "MEGS Studio는 이미 여기까지 하셨죠" (소스 DB 보여주기)
1. **🗄 소스DB** 클릭 → **⛁ 소스 DB 시드** 클릭
2. 왼쪽 테이블 목록에서 `COMN_SALES_TXN`(공통매출내역), `GAME_COMN_USER_MST`(공통유저마스터) 등 클릭
   - → 실제 게임 DW 스키마(컬럼·타입·PK)와 데이터가 그대로 보임
   - **토크**: "MEGS Studio가 AIDLC로 만든 메타 추출 대상이 이런 게임 DW입니다. 지금은 이 테이블/컬럼 메타가 JSON으로 나오죠."
3. 하단 SQL 콘솔에 질의 시연 (예):
   ```sql
   SELECT GAME_ID, SUM(PAYMT_AMT) FROM COMN_SALES_TXN GROUP BY GAME_ID
   ```
   - **토크**: "SQL을 아는 사람은 이렇게 뽑지만, 비개발자는 여기서 막힙니다. 관계가 안 보이니까요."

### 스텝 1~4 — "그 다음 조각을 우리가 채웁니다" (파이프라인)
1. **⚙ 파이프라인** 클릭 → 4단계 스텝퍼가 순서대로 열림
2. **① 소스 DB 시드** → **② 메타 생성** → **③ 온톨로지 추론** → **④ 그래프 승격** 순서대로 클릭
   - ② 메타 생성: 테이블·컬럼을 자동 수집하고 **컬럼 역할(식별자/FK/차원/측정값/시점/플래그)** 을 자동 분류
   - ③ 온톨로지 추론: PK·공유키를 근거로 **엔티티 5종 + 관계 4종** 을 자동 도출 (각 추론에 근거 표시)
   - ④ 그래프 승격: 실제 데이터가 **Kùzu 그래프로 적재** → 뒤쪽 그래프 화면에 실시간 시각화
   - **토크**: "MEGS Studio가 아직 안 하신 '온톨로지 기반 모델링'이 이 단계입니다. JSON 메타를 엔티티·관계 그래프로 승격하는 거죠."

### 스텝 5 — "이제 비개발자도 자연어로 묻습니다" (자연어 질의)
파이프라인 모달 하단 **자연어 질의** 영역에서 예시 칩 클릭 또는 직접 입력:
- "과금 유저(PU)의 평균 누적 결제액은?"
- "가장 매출이 높은 게임 TOP은?"
- "전설(LEGEND) 등급 아이템을 구매한 결제 건수는?"
- "유저별 보유 캐릭터 수 상위 5명은?"

→ 자연어가 **openCypher로 변환·실행**되고 그래프에서 답이 나옴 (Cypher + 결과 표 표시)
- **토크**: "JSON 파일로는 이 관계형 질문이 안 풀립니다. 온톨로지 위에서는 자연어→그래프 쿼리로 바로 답이 나오죠. 이게 MEGS Studio Phase 2입니다."

### 마무리 — AWS 아키텍처
- **📄 보고서** 버튼 → 온톨로지 문서 + **Neptune 익스포트** + 기술 인계서 생성
- **토크**: "이 로컬 Kùzu 그래프를 그대로 Amazon Neptune으로 승격하고, Bedrock AgentCore에 연결하면 운영 시스템이 됩니다."

---

## 3. 데모 흐름 = MEGS Studio 시스템 구성도 매핑

| MEGS Studio 구성도 | 이 데모 | 화면 |
|---|---|---|
| DB Info Source / Database(ODS,DW,DM) | 내부 SQLite 게임 DW | 🗄 소스DB |
| Meta Generate Agent (Meta Generation) | 메타 추출 + 역할 분류 | 파이프라인 ②|
| **(미구현) 온톨로지 모델링** | 온톨로지 추론 + 그래프 승격 | 파이프라인 ③④ |
| Analysis Client (Meta Utilization) | 자연어 질의 → Cypher | 파이프라인 ⑤ |
| — | Neptune 승격 | 📄 보고서 / ⤓ Neptune |

---

## 4. 새로 추가된 파일 (원본 OntoForge 대비)
- `src/megs_db.py` — 게임 DW 재현 SQLite 시드 (매출/유저/캐릭터/디바이스/아이템/재화 7테이블)
- `src/meta_agent.py` — 메타 추출 + 온톨로지 자동 추론 파이프라인
- `src/ontology_workshop/server.py` — `/megs/*` 엔드포인트 추가 (DB 탐색·메타·온톨로지·NLQ)
- `static/index.html` — 소스DB 탐색 모달, 파이프라인 스텝퍼, 자연어 질의 UI

## 5. 트러블슈팅
- 그래프가 안 그려지면: 파이프라인 ④ 승격을 다시 클릭 (그래프 화면 자동 반영)
- 자연어 질의가 "이해 못 함": 예시 칩을 사용 (데모는 대표 질문 6종 매핑). 실 시스템은 LLM이 NL→Cypher 생성.
- 소스 DB 초기화: 서버 재시작 또는 파이프라인 ① 재실행 (덮어씀)
