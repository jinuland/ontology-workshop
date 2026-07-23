# MEGS Studio 온톨로지 워크샵 — CLI(Kiro / Claude Code) 실행 가이드

> **철학**: 에이전트(Kiro/Claude)가 source of truth. 대화로 워크샵을 구동한다.
> 브라우저는 **T-Box 그래프 + 왼쪽 진행 피드**만 보여주는 "그림판"이다.
> 버튼 클릭·모달 왔다갔다 없이, CLI에서 자연어로 지시하면 에이전트가 REST를 호출하고
> 진행 상황을 `/narrate`로 왼쪽 피드에 카드로 쏜다.
>
> **핵심 방향 (시맨틱 레이어)**: 데이터를 그래프에 넣지 않는다. 온톨로지(T-Box)는
> `엔티티→테이블·속성→컬럼·관계→조인키` 매핑만 담는다. 자연어 질문이 오면 이 매핑으로
> **SQL을 생성해 원본 DW(SQLite)에 직접 실행**한다.

---

## 0. 파일 위치

| 파일 | 역할 |
|---|---|
| `/Users/jinwoop/Deveploment/megs-ontology-demo/` | 프로젝트 루트 |
| `src/ontology_workshop/server.py` | FastAPI 서버 + `/megs/*` 엔드포인트 |
| `src/megs_db.py` | 게임 DW(원본 소스 DB, SQLite) 시드 |
| `src/meta_agent.py` | 메타 추출 + 온톨로지 추론 |
| `static/index.html` | 브라우저 UI (T-Box 그래프 + 진행 피드 + 소스DB 탐색) |
| `megs_source.db` | 시드된 원본 게임 DW (최초 접근 시 자동 생성) |
| `KIRO_START.md` | (이 파일) CLI 실행 가이드 |

---

## 1. 서버 실행 (터미널 1)

```bash
cd /Users/jinwoop/Deveploment/megs-ontology-demo
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt   # 최초 1회. weasyprint 실패 시: pip install kuzu fastapi "uvicorn[standard]" websockets pydantic python-docx

# 서버 실행 (FRESH 없이 — 그래프/시맨틱레이어 유지)
PYTHONPATH=src uvicorn ontology_workshop.server:app --host 127.0.0.1 --port 8000
```

브라우저에서 **http://localhost:8000** 접속 → 왼쪽 진행 피드, 가운데 T-Box 그래프 확인.

---

## 2. CLI 실행 (터미널 2 — Kiro / Claude Code)

프로젝트 루트에서 Kiro CLI 또는 Claude Code를 열고, **아래 3절의 텍스트를 붙여넣으면** 워크샵이 시작된다.

에이전트는 `curl`로 `http://localhost:8000`의 REST를 호출한다. 각 단계 뒤에 `/narrate`를 호출해
왼쪽 피드에 진행 카드를 남긴다.

---

## 3. ⭐ CLI에 붙여넣을 워크샵 시작 텍스트

아래 블록 전체를 복사해서 Kiro CLI / Claude Code에 붙여넣으세요:

```
너는 MEGS Studio 게임 데이터 웨어하우스를 온톨로지로 모델링하는 데이터 아키텍트야.
http://localhost:8000 에 OntoForge 서버가 떠 있어. 모든 작업은 curl로 REST를 호출해서 해.
중요 원칙: 데이터를 그래프에 넣지 마. 온톨로지는 "개념→테이블·컬럼·조인키" 매핑(시맨틱 레이어)만
만들고, 자연어 질문은 그 매핑으로 SQL을 생성해서 원본 DB에 실행하는 방식이야.
각 단계가 끝날 때마다 POST /narrate 로 왼쪽 진행 피드에 카드를 남기면서 진행해.

[STEP 1] 소스 DB 탐색·샘플링
- curl -s -X POST localhost:8000/megs/db/seed
- curl -s localhost:8000/megs/db/tables 로 테이블 목록 확인
- 대표 테이블 2~3개를 GET /megs/db/table/{table}?limit=10 으로 스키마·샘플 확인
- POST /megs/db/query 로 조인 쿼리를 몇 개 날려 관계를 실측
  (예: 유저-캐릭터 GUID 조인, 결제-아이템 PRODUCT_ID=ITEM_CD 조인)
- 파악한 엔티티·관계 후보를 나에게 요약하고 /narrate 로 피드에 남겨.

[STEP 2] 메타 생성 → 온톨로지 추론 → 시맨틱 레이어 구축
- curl -s -X POST localhost:8000/megs/meta/generate
- curl -s -X POST localhost:8000/megs/ontology/infer
- curl -s -X POST localhost:8000/megs/ontology/promote
  (promote는 T-Box 스키마 + 매핑만 만든다. 데이터는 원본 DW에 그대로.)
- 브라우저 그래프에 T-Box(엔티티 노드+관계 엣지)가 그려졌는지 확인하고, 엔티티→테이블 매핑을
  요약해서 /narrate 로 피드에 남겨.

[STEP 3] 자연어 질의 → SQL 생성 → 원본 DB 실행
- 내가 자연어로 질문하면 POST /megs/nlq {"question":"..."} 로 보내.
- 응답의 semantic_trace(어떤 엔티티·조인을 썼는지), sql(생성된 쿼리), rows(원본 실행 결과)를
  세 부분으로 나눠서 나에게 보여주고 /narrate 로도 피드에 남겨.
- 먼저 이 질문들로 시연해줘:
  "과금 유저(PU)의 평균 누적 결제액은?"
  "게임별 ARPPU는?"
  "아이템별 매출 랭킹은?"
  "고래 유저는 누구야?"

지금 STEP 1부터 시작해.
```

---

## 4. 엔드포인트 레퍼런스 (에이전트가 호출)

`BASE=http://localhost:8000`, POST 바디는 `Content-Type: application/json`.

| 목적 | 메서드 · 경로 | 바디 | 반환 |
|---|---|---|---|
| 소스 DB 시드 | POST /megs/db/seed | — | 테이블별 행수 |
| 테이블 목록 | GET /megs/db/tables | — | 테이블·한글명·행수 |
| 테이블 상세 | GET /megs/db/table/{table}?limit=N | — | 스키마 + 샘플 rows |
| SQL 실행 | POST /megs/db/query | `{"sql":"SELECT ..."}` | columns, rows (SELECT/WITH만) |
| 메타 생성 | POST /megs/meta/generate | — | metadata(테이블·컬럼·역할) |
| 온톨로지 추론 | POST /megs/ontology/infer | — | ontology(엔티티·관계·근거) |
| **시맨틱 레이어 구축** | POST /megs/ontology/promote | — | semantic_layer(매핑), 엔티티/관계 수. **T-Box만, 데이터 미적재** |
| **자연어→SQL** | POST /megs/nlq | `{"question":"..."}` | matched, **semantic_trace**, **sql**, columns, rows |
| 진행 피드 카드 | POST /narrate | `{"kind","title","text","role","meta"}` | 왼쪽 피드에 카드 push |
| 백지화 | POST /reset | — | 그래프 초기화 |
| 현재 스냅샷 | GET /snapshot | — | 현재 T-Box/그래프 상태 |

**/narrate 의 kind**: `reflect`(반영 요약·초록 강조) · `qa`(질의 Q&A·파랑) · `chat`(대화) · `note`/`system`(주황).
**role**: `operator` · `customer` · `agent` · `system`.

호출 예시:
```bash
curl -s -X POST localhost:8000/megs/nlq \
  -H 'Content-Type: application/json' \
  -d '{"question":"과금 유저(PU)의 평균 누적 결제액은?"}'

curl -s -X POST localhost:8000/narrate \
  -H 'Content-Type: application/json' \
  -d '{"kind":"qa","role":"agent","title":"자연어→SQL · 과금 유저 평균 결제액","text":"41명 · 평균 519,456원","meta":{}}'
```

---

## 5. 자연어 질의 — 지원 질문 (현재 매핑된 10종)

각 질문은 온톨로지 매핑으로 SQL을 생성해 원본 DW에 실행한다. (실제 시스템은 LLM이 NL→SQL 생성)

1. 과금 유저(PU)의 평균 누적 결제액
2. 게임별 매출 순위
3. 전설(LEGEND) 등급 아이템 구매 결제
4. 유저별 보유 캐릭터 수 상위 5명
5. 국가별 결제
6. 유저 유형 분포
7. 게임별 ARPPU (과금자 1인당 평균 결제액)
8. 아이템별 매출 랭킹
9. 고래 유저 (PU 평균 초과 고액 결제자)
10. 유저 유형별 캐릭터 수와 결제 상관

> LLM 기반 자유 질의로 확장하려면 `server.py`의 `NLQ_PATTERNS`(키워드→SQL 매핑)를
> Bedrock Claude 호출로 교체하면 된다. `_semantic_layer`(매핑)를 프롬프트에 넣어 text-to-SQL.

---

## 6. 트러블슈팅
- **자연어 질의가 "이해 못 함"**: 5절의 질문 키워드를 사용. 자유 질의는 LLM 확장 필요.
- **그래프가 안 그려짐**: 브라우저를 외부 Chrome에서 `localhost:8000`로 직접 열기(세션 탭 iframe은 CDN 차단 가능). 강력 새로고침(Cmd+Shift+R).
- **서버 코드 수정 반영**: 서버 재시작. UI(HTML)만 수정 시 브라우저 새로고침으로 충분.
- **그래프 초기화**: `curl -X POST localhost:8000/reset` 또는 서버를 `ONTOFORGE_FRESH=1`로 재시작.
