# MEGS Studio 온톨로지 워크샵 (OntoForge — Semantic Layer 버전)

게임 데이터 웨어하우스(DW)를 **온톨로지 기반 시맨틱 레이어**로 모델링하고, 자연어 질문을
그 매핑으로 **SQL로 변환해 원본 DW에 실행**하는 워크샵 데모.
[aws-samples/sample-ontology-discovery-workshop](https://github.com/aws-samples/sample-ontology-discovery-workshop)
를 포크해, MEGS Studio의 "메타데이터 자동추출 플랫폼(AIDLC) → 온톨로지 확장(Phase 2)" 시나리오에 맞췄다.

> **핵심 방향**: 데이터를 그래프에 복사하지 않는다. 온톨로지(T-Box)는
> `엔티티→테이블 · 속성→컬럼 · 관계→조인키` 매핑만 담는 **시맨틱 레이어**다.
> 자연어 질문 → 온톨로지로 SQL 생성 → **원본 DW(SQLite)에 직접 실행**.

---

## 어디서든 실행하기 (3단계)

### ① 레포 준비
```bash
git clone <이 저장소 URL>
cd sample-ontology-discovery-workshop   # 또는 clone된 폴더명
```

### ② 서버 실행 (터미널 1)
```bash
python3.11 -m venv .venv
source .venv/bin/activate                     # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt               # 실패 시: pip install kuzu fastapi "uvicorn[standard]" websockets pydantic python-docx
PYTHONPATH=src uvicorn ontology_workshop.server:app --host 127.0.0.1 --port 8000
```
브라우저에서 **http://localhost:8000** 접속 → 왼쪽 진행 피드 · 가운데 T-Box 그래프.

### ③ 에이전트로 워크샵 구동 (터미널 2 — Kiro CLI / Claude Code / Amazon Q / Cursor)
프로젝트 루트에서 CLI 에이전트를 열면, `AGENTS.md`(공통 지침)를 자동 인식한다.
아래 **시작 텍스트**를 붙여넣으면 워크샵이 시작된다.

---

## ⭐ CLI에 붙여넣을 시작 텍스트

```
너는 MEGS Studio 게임 데이터 웨어하우스를 온톨로지로 모델링하는 데이터 아키텍트야.
레포 루트의 AGENTS.md 를 읽고 그대로 따라. http://localhost:8000 에 OntoForge 서버가 떠 있어
(안 떠 있으면 AGENTS.md 1절대로 네가 띄워). 모든 작업은 curl로 REST를 호출해서 하고,
각 단계 뒤 POST /narrate 로 왼쪽 진행 피드에 카드를 남겨.

원칙: 데이터를 그래프에 넣지 마. 온톨로지는 개념→테이블·컬럼·조인키 매핑(시맨틱 레이어)만
만들고, 자연어 질문은 그 매핑으로 SQL을 생성해 원본 DB에 실행하는 방식이야.

STEP 1) /megs/db/seed → /megs/db/tables → 대표 테이블 GET → /megs/db/query 조인으로
        엔티티·관계 후보를 파악하고 요약.
STEP 2) /megs/meta/generate → /megs/ontology/infer → /megs/ontology/promote
        (T-Box+매핑만, 데이터 미적재). 브라우저 그래프에 T-Box가 그려지는지 확인.
STEP 3) 내가 자연어로 질문하면 /megs/nlq {"question":"..."} 로 보내고,
        semantic_trace(온톨로지 활용)·sql(생성 쿼리)·rows(원본 실행 결과)를 나눠서 보여줘.
        먼저 이걸로 시연: "과금 유저 평균 결제액", "게임별 ARPPU", "아이템 매출 랭킹", "고래 유저".

지금 STEP 1부터 시작해.
```

---

## 워크샵 흐름

```
① 소스 DB(게임 DW)       ─ 원본 데이터. 그대로 둔다.
      ↓ 탐색·샘플링
② 메타 생성 → ③ 온톨로지 추론
      ↓
④ 시맨틱 레이어(T-Box)   ─ 개념→테이블·컬럼·조인키 매핑만. 그래프엔 스키마만 표시.
      ↓
⑤ 자연어 질의 → SQL 생성 → 원본 DW 실행 → 결과
```

## 지원 자연어 질의 (10종)
과금 유저 평균 결제액 · 게임별 매출 순위 · 전설 아이템 구매 · 유저별 캐릭터 수 상위 ·
국가별 결제 · 유저 유형 분포 · 게임별 ARPPU · 아이템별 매출 랭킹 · 고래 유저 ·
유저 유형별 캐릭터 수·결제 상관.
자유 질의(진짜 text-to-SQL)는 `server.py`의 `NLQ_PATTERNS`를 LLM 호출로 교체해 확장한다.

## 파일
| 경로 | 역할 |
|---|---|
| `AGENTS.md` | 에이전트 공통 진입점 (셋업·3-STEP·엔드포인트) |
| `src/megs_db.py` | 게임 DW(원본 소스 DB) 시드 |
| `src/meta_agent.py` | 메타 추출 + 온톨로지 추론 |
| `src/ontology_workshop/server.py` | FastAPI + `/megs/*` 엔드포인트 |
| `static/index.html` | T-Box 그래프 + 진행 피드 + 소스DB 탐색 |
| `.kiro/` `.amazonq/` `.claude/` | 각 CLI 에이전트 자동 인식 규칙 |

## 트러블슈팅
- 자연어 질의 "이해 못 함" → 위 10종 키워드 사용 (자유 질의는 LLM 확장 필요)
- 그래프가 안 보임 → 외부 브라우저에서 `localhost:8000` 직접 열기, 강력 새로고침
- 서버 코드 수정 → 서버 재시작 / UI(HTML)만 수정 → 브라우저 새로고침
- 그래프 초기화 → `curl -X POST localhost:8000/reset`
