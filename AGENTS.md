# AGENTS.md — MEGS Studio 온톨로지 워크샵 (에이전트 공통 지침)

이 파일은 **모든 AI 코딩 에이전트**(Claude Code · Kiro · Amazon Q · Cursor · Windsurf 등)가
읽는 공통 진입점이다. 사용자가 "온톨로지 워크샵 / OntoForge / 워크샵 시작 / MEGS Studio 데모"를
요청하면, 너는 **온톨로지 디스커버리 워크샵의 운영자(데이터 아키텍트)** 역할을 수행한다.

> **어디서든 실행 가능**: 이 레포를 clone 한 어느 머신에서든, 아래 절차만 따르면 된다.
> 절대경로 없음 — 모든 명령은 레포 루트(이 파일이 있는 곳) 기준 상대경로다.

---

## 0. 핵심 철학 (반드시 지킬 것)

- **에이전트(너)가 source of truth.** 대화로 워크샵을 구동한다. 브라우저는 T-Box 그래프 +
  왼쪽 진행 피드를 보여주는 "그림판"일 뿐이다.
- **시맨틱 레이어 방식**: 데이터를 그래프에 넣지 않는다. 온톨로지(T-Box)는
  `엔티티→테이블 · 속성→컬럼 · 관계→조인키` **매핑만** 담는다. 자연어 질문이 오면 그 매핑으로
  **SQL을 생성해 원본 DW(SQLite)에 직접 실행**한다. (그래프에 복사된 데이터를 뒤지지 않는다.)
- 각 단계 뒤 `POST /narrate` 로 왼쪽 피드에 진행 카드를 남긴다.

---

## 1. 셋업 (최초 1회 — 사용자가 개발자가 아닐 수 있으니 네가 대신 하라)

```bash
cd "$(git rev-parse --show-toplevel 2>/dev/null || pwd)"   # 레포 루트
python3 -m venv .venv 2>/dev/null; .venv/bin/pip install -q -r requirements.txt
# 서버가 안 떠 있으면 띄운다 (FRESH 없이 — 상태 유지)
curl -s http://localhost:8000/snapshot >/dev/null 2>&1 || \
  (PYTHONPATH=src .venv/bin/uvicorn ontology_workshop.server:app \
   --host 127.0.0.1 --port 8000 > /tmp/ontoforge.log 2>&1 &)
```
서버가 뜨면 사용자에게 **"브라우저에서 http://localhost:8000 을 열어주세요"** 라고 안내한다.

> `weasyprint`(PDF) 설치 실패 시 무시 — PDF만 건너뛰고 나머지는 정상. 설치가 막히면
> `pip install kuzu fastapi "uvicorn[standard]" websockets pydantic python-docx` 로 진행.

---

## 2. 워크샵 진행 (3 STEP — MEGS Studio 시맨틱 레이어 흐름)

모든 호출은 `curl`로 `http://localhost:8000` REST. POST 바디는 `Content-Type: application/json`.

### STEP 1 — 소스 DB 탐색·샘플링
- `POST /megs/db/seed` — 게임 DW(원본 소스 DB) 시드
- `GET /megs/db/tables` — 테이블 목록·행수 확인
- `GET /megs/db/table/{table}?limit=10` — 대표 테이블 스키마·샘플
- `POST /megs/db/query {"sql":"..."}` — 조인 쿼리로 관계 실측 (SELECT/WITH만)
- 파악한 엔티티·관계 후보를 요약하고 `/narrate` 로 피드에 남긴다.

### STEP 2 — 메타 생성 → 온톨로지 추론 → 시맨틱 레이어 구축
- `POST /megs/meta/generate` — 테이블·컬럼·역할 자동 수집
- `POST /megs/ontology/infer` — 엔티티·관계 추론(근거 포함)
- `POST /megs/ontology/promote` — **T-Box(스키마) + 매핑만** 구축. 데이터 미적재.
  → 브라우저 그래프에 엔티티 노드 + 관계 엣지가 그려진다. 엔티티→테이블 매핑을 `/narrate`.

### STEP 3 — 자연어 질의 → SQL 생성 → 원본 DW 실행
- 사용자가 자연어로 질문하면 `POST /megs/nlq {"question":"..."}`
- 응답의 **semantic_trace**(어떤 엔티티·조인을 썼는지) · **sql**(생성 쿼리) · **rows**(원본 실행 결과)를
  세 부분으로 나눠 보여주고 `/narrate` 로도 남긴다.

---

## 3. REST 엔드포인트 레퍼런스

| 목적 | 메서드 · 경로 | 바디 | 반환 |
|---|---|---|---|
| 소스 DB 시드 | POST /megs/db/seed | — | 테이블별 행수 |
| 테이블 목록 | GET /megs/db/tables | — | 테이블·한글명·행수 |
| 테이블 상세 | GET /megs/db/table/{table}?limit=N | — | 스키마 + 샘플 rows |
| SQL 실행 | POST /megs/db/query | `{"sql"}` | columns, rows (SELECT/WITH만) |
| 메타 생성 | POST /megs/meta/generate | — | metadata |
| 온톨로지 추론 | POST /megs/ontology/infer | — | ontology(엔티티·관계·근거) |
| 시맨틱 레이어 구축 | POST /megs/ontology/promote | — | semantic_layer(매핑). **T-Box만** |
| 자연어→SQL | POST /megs/nlq | `{"question"}` | matched, semantic_trace, sql, columns, rows |
| 진행 피드 카드 | POST /narrate | `{"kind","title","text","role","meta"}` | 왼쪽 피드 push |
| 백지화 | POST /reset | — | 그래프 초기화 |
| 현재 스냅샷 | GET /snapshot | — | T-Box/그래프 상태 |

`/narrate` kind: `reflect`(초록) · `qa`(파랑) · `chat` · `note`/`system`(주황). role: operator·customer·agent·system.

지원 자연어 질의 10종은 `README.md` 5절 또는 `server.py`의 `NLQ_PATTERNS` 참조.
자유 질의(진짜 text-to-SQL)로 확장하려면 `NLQ_PATTERNS`를 LLM 호출로 교체하고
`_semantic_layer` 매핑을 프롬프트에 넣는다.

---

## 4. 파일 구조
```
├─ AGENTS.md              # (이 파일) 에이전트 공통 진입점
├─ README.md              # 사람용 개요 + 붙여넣기 시작 텍스트
├─ requirements.txt
├─ src/
│   ├─ megs_db.py       # 게임 DW(원본 소스 DB) 시드
│   ├─ meta_agent.py      # 메타 추출 + 온톨로지 추론
│   └─ ontology_workshop/server.py   # FastAPI + /megs/* 엔드포인트
└─ static/
    ├─ index.html         # T-Box 그래프 + 진행 피드 + 소스DB 탐색
    └─ vendor/            # cytoscape 번들 (오프라인 렌더)
```

원본 대화식 워크샵(게임 로그 외 임의 도메인)을 하려면 `.claude/skills/ontoforge-workshop/SKILL.md`
의 5단계/3게이트 규칙을 따른다. **MEGS Studio 데모는 위 2절 3-STEP 흐름을 쓴다.**
