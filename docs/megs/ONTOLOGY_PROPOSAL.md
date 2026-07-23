# 온톨로지 기반 데이터 질의 — MEGS Studio 메타데이터 시스템 보강 제안

> **한 줄 요약**: MEGS Studio가 구축 중인 *메타데이터 생성 시스템(Phase 1)* 위에,
> **온톨로지(시맨틱 레이어)** 를 얹어 *"자연어 → 신뢰할 수 있는 SQL 생성·실행"(Phase 2)* 을
> 선제적으로 구현했습니다. 흩어진 여러 소스를 하나의 지식 그래프로 질의하고,
> **조인이 되는지/안 되는지까지 온톨로지가 판정**합니다.

문서 구성: ① 왜 온톨로지인가 → ② MEGS Studio 현황과 보강 지점 → ③ 제안 아키텍처 →
④ 데모 런북(시연 대본).

---

# 1부. 왜 온톨로지인가 — 설명 가능하고 신뢰할 수 있는 AI

## 1.1 LLM만으로는 부족하다

생성형 LLM은 말을 유창하게 만들지만 두 가지 약점이 있습니다.

- **환각(Hallucination)** — 확률 기반이라 그럴듯한 거짓을 만들어냄
- **설명 불가** — 왜 그 답을 냈는지 근거를 추적하기 어려움

데이터 질의(text-to-SQL)에 이 약점이 그대로 나오면, "이 SQL이 맞는지" 아무도 보증할 수 없습니다.

## 1.2 온톨로지(심볼릭 AI)가 채우는 것

> 온톨로지 = *특정 도메인의 지식을 개념(Entity)·속성(Property)·관계(Relationship)로
> 정형화한 "지식의 지도"*. 컴퓨터·AI가 데이터의 의미와 맥락을 이해하게 하는 지식 그래프.

온톨로지는 사람이 정한 **명확한 개념·규칙**을 따르므로:

| | LLM 단독 | 온톨로지 결합 |
|---|---|---|
| 정확성 | 환각 가능 | 정의된 지식 그래프를 출처로 → **정확** |
| 설명가능성 | 근거 추적 어려움 | 어떤 개념·관계를 썼는지 **추적 가능** |
| 변경 대응 | 프롬프트 재작성 | 온톨로지만 고치면 질의는 **격리** |

## 1.3 핵심 패턴 — "LLM이 그래프 질의를 만들고, 지식 그래프가 답한다"

```
    질문 ──▶  LLM  ──▶  그래프 질의(Cypher/SPARQL)  ──▶  지식 그래프(KG)  ──▶  답
             (유창함)        (정형·검증 가능)              (정확·추적 가능)
```

LLM은 "질문을 그래프 언어로 번역"만 맡고, **실제 답은 정형화된 지식 그래프**에서 나옵니다.
→ 유창함(System 1)과 엄밀한 추론(System 2)의 결합.

> 이 관점은 산업용 에이전트에서 **시맨틱 레이어**(예: Amazon Neptune / AWS Glue)를 데이터
> 계층에 두는 프로덕션 아키텍처와 정확히 일치합니다. 흩어진 데이터를 하나로 통합하고,
> 환각 없는 정확한 답과 설명가능성을 제공하는 층입니다.
>
> *(참고: AWS Partner Summit T3S5 "설명가능하고 신뢰할 수 있는 산업용 에이전트 구축" —
> 심볼릭 AI·온톨로지·시맨틱 레이어 파트)*

---

# 2부. MEGS Studio 현황과 보강 지점

## 2.1 현재 프로젝트 (착수보고서 기준)

**"에이전트를 활용한 DB 메타데이터 생성 시스템"** — 데이터플랫폼팀.

- **문제의식**: 비개발 부서(사업·마케팅)의 SQL 난이도 → 데이터팀에 반복 조회 요청 폭증,
  테이블 구조·데이터 흐름 지식이 일부 담당자에게 집중.
- **2단계 구성**:
  - **Phase 1 (Meta Generation)** — ✅ *이번에 구축*. 스키마·컬럼·의존성 자동 수집·적재.
  - **Phase 2 (Meta Utilization)** — ⏳ *향후*. 생성된 메타데이터를 **활용**한 시스템.
- **스택**: LangChain/LangGraph + LLM(Gemini 2.5 Pro → **Claude 전환 예정**),
  Meta Repository(Git/JSON), Meta Catalog(**FastAPI + MCP**).

시스템 구성도상 Phase 2에는 이미 이렇게 적혀 있습니다:
> *Analysis Client: 자연어/API로 메타 기반 분석 요청 · Database(ODS/DW/DM): **메타 기반으로
> 생성된 SQL을 실행**하는 원천 DB.*

## 2.2 우리가 채우는 지점 — Phase 2를 온톨로지로

Phase 1이 만든 메타데이터는 **테이블·컬럼의 목록**입니다. 하지만 자연어를 신뢰할 수 있는
SQL로 바꾸려면 그 이상이 필요합니다:

| Phase 1 메타데이터 | 온톨로지 시맨틱 레이어(보강) |
|---|---|
| 테이블·컬럼 스키마 | + 개념(엔티티)과 **의미** |
| 컬럼 역할(FK/측정값 등) | + 개념 간 **관계**(조인 경로) |
| (소스 내부) | + **어느 소스**에 있고 조인이 **가능한지** |
| 목록 제공 | + 자연어 → **openCypher → SQL 생성·실행** |

즉 **Phase 1(Meta Generation)의 산출물을 그대로 입력받아, Phase 2(Meta Utilization)를
온톨로지 방식으로 구현**한 것이 이 제안·데모입니다. Claude 전환·MCP·FastAPI 방향과도 정합.

---

# 3부. 제안 아키텍처 — 연합 질의 시맨틱 레이어

## 3.1 데이터는 복사하지 않는다 (가상 시맨틱 레이어)

온톨로지에는 **매핑만** 담고, 데이터는 원본 소스에 그대로 둡니다. 질의 시점에만 커넥터로
각 소스를 쿼리합니다. (그래프에 데이터를 복제하지 않음)

## 3.2 3층 구조

```
① 개념층 (T-Box)        엔티티·속성·관계 — 소스 독립. LLM이 자연어를 여기에 매칭.
② 물리 바인딩층          User.lifetime_spend → sales_snowflake.COMN_SALES_TXN.PAYMT_AMT
③ 소스 레지스트리         game_dw(RDB) · sales_snowflake(Snowflake) · item_lakehouse(S3/Glue)
                         각 소스의 dialect·커넥터(MCP)·조인 정책
```

## 3.3 질의 파이프라인 — Cypher가 해석 계층

```
자연어 질문
  │  ① LLM: 자연어 → openCypher (온톨로지 그래프 언어)
  ▼
openCypher   MATCH (u:User)-[:PAID]->(p:PaymentTransaction) RETURN u.user_type, avg(p.amount)
  │  ② 파서: Cypher → 논리 질의(QuerySpec)
  │  ③ 플래너: 온톨로지 매핑으로 소스 분할 + 조인 전략 판정
  │  ④ dialect별 SQL 생성 (개념명 u.user_type → 실제 컬럼 USER_TYPE_ITG_CD)
  ▼
결과 (원본 소스에서 실행) + 트레이스(어느 소스·어떤 전략·왜)
```

> **중요**: SQL은 사람이 미리 짜두지 않습니다. **온톨로지 매핑에서 기계적으로 생성**됩니다.
> (개념명 ↔ 실제 컬럼명 사전 역할을 온톨로지가 함)

## 3.4 조인 전략 — "되는지/안 되는지"를 온톨로지가 판정

관계마다 양 끝 엔티티가 **어느 소스에 있는지**로 실행 전략이 갈립니다.

| 전략 | 조건 | 동작 |
|---|---|---|
| 🟢 **Pushdown** | 같은 소스 | 단일 SQL(JOIN 포함)을 소스에 그대로 실행 |
| 🟡 **Client-side 병합** | 서로 다른 소스, 병합 허용 | 각 소스 개별 쿼리 → 조인키로 메모리 병합 |
| 🔴 **Blocked** | 이종 소스, 정책상 차단 | 실행하지 않고 **"불가" 선언 + 대안 제시** |

→ **되는 것만 하는 게 아니라, 안 되는 것을 정확히 아는 것**이 신뢰성의 핵심입니다.
(억지로 틀린 SQL을 만들어 잘못된 답을 주지 않음)

## 3.5 커넥터 = MCP, 온톨로지 = 뇌

- **하베스트**: 각 소스 MCP의 `list_tables/describe/sample`로 ②③층 메타 자동 수집
- **실행**: 계획된 dialect SQL을 해당 소스 MCP의 `run_query`로 실행
- 소스 종류가 바뀌어도(Snowflake·Athena/Glue·RDB) **플래너·파서·UI는 그대로**. 커넥터만 교체.

> 데모에서는 하나의 SQLite를 논리적으로 3개 소스로 갈라, 커넥터가 "자기 소스 테이블만"
> 보도록 격리 → 이종 조인 불가가 **실제로** 재현됩니다.

---

# 4부. 데모 런북 (시연 대본)

> 브라우저: **http://localhost:8000** — 왼쪽 진행 피드 · 가운데 온톨로지 그래프 · 오른쪽 스키마.
> 각 자연어 질문 카드에 **① 질문 → ② openCypher → ③ 생성 SQL(소스별) → ④ 결과**가 표시됩니다.

## 준비 (파이프라인 1회 실행)

```
POST /megs/db/seed            # ① 소스 DB 시드 (고객 DW 재현)
POST /megs/meta/generate      # ② 커넥터 하베스트: 스키마·컬럼·역할 수집
POST /megs/ontology/infer     # ③ 온톨로지 추론 (엔티티·관계 + 근거)
POST /megs/ontology/promote   # ④ 시맨틱 레이어 승격 (T-Box + 소스 매핑)
```

승격 후 그래프에 **소스별 색**의 엔티티가 그려집니다:
- 🔵 **Game DW (RDB)**: User · Character · Device
- 🟣 **Sales (Snowflake)**: PaymentTransaction · PaymentUserSummary
- 🔴 **Item Lakehouse (S3/Glue)**: Item · GoodsChangeLog

엣지: **실선**=동일 소스(pushdown) · **노란 점선**=교차 소스(병합) · **빨간 점선**=이종 차단.

## STEP 1 — "고객에게 데이터가 있다"

`🗄 소스DB` → 테이블·행수·샘플. 3개 DW 레이어, 7개 테이블, 2,240행.
> *"고객 DW입니다. 실제로는 RDB·Snowflake·데이터레이크처럼 서로 다른 시스템에 흩어져 있다고
> 가정합니다."*

## STEP 2 — 커넥터 하베스트 → 온톨로지화

`⚙ 파이프라인` → meta/infer/promote. 피드에 진행 카드가 쌓입니다.
> *"커넥터가 각 소스 스키마를 읽어 엔티티·관계를 추론하고, 어느 개념이 어느 소스·테이블·컬럼에
> 있는지 매핑합니다. 데이터는 복사하지 않고 매핑만 만듭니다."*

## STEP 3 — 자연어 질의 (쉬운 것 → 어려운 것)

### 🟢 A. 단일 소스 Pushdown — "온톨로지로 SQL이 생성된다"

**A-1. "유저 유형 분포"**
```cypher
MATCH (u:User)
RETURN u.user_type AS 유저유형, count(u) AS 유저수 ORDER BY 유저수 DESC
```

**A-2. "게임별 매출 순위"**  → Snowflake 단일 소스, 로드나인아시아 1위
```cypher
MATCH (p:PaymentTransaction)
RETURN p.game_id AS 게임, sum(p.amount) AS 총매출, count(p) AS 결제건수 ORDER BY 총매출 DESC
```

**A-3. "유저별 캐릭터 수 상위"**  → 같은 소스 JOIN을 pushdown
```cypher
MATCH (u:User)-[:OWNS]->(c:Character)
RETURN u.guid AS 유저, u.user_type AS 유형, count(c) AS 캐릭터수 ORDER BY 캐릭터수 DESC LIMIT 5
```

### 🟡 B. 교차 소스 클라이언트 병합 — "이종이라도 병합한다"

**B-1. "유저 유형별 평균 결제액"**  → User(RDB) + Payment(Snowflake), GUID로 병합
```cypher
MATCH (u:User)-[:PAID]->(p:PaymentTransaction)
RETURN u.user_type AS 유저유형, avg(p.amount) AS 평균결제액 ORDER BY 평균결제액 DESC
```
> *"이 조인은 두 시스템에 걸쳐 있습니다. 각 소스를 따로 쿼리한 뒤 조인키로 병합했습니다.
> 카드에 소스별 SQL이 각각 보이죠."*

### 🔴 C. 이종 소스 차단 — "안 되는 건 정직하게 말한다"

**C-1. "아이템 매출 랭킹"**  → Payment(Snowflake) ⨝ Item(Lakehouse), 정책상 차단
```cypher
MATCH (p:PaymentTransaction)-[:PURCHASED]->(i:Item)
RETURN i.grade AS 등급, sum(p.amount) AS 매출 ORDER BY 매출 DESC
```
> *"이건 이종 소스 간 직접 조인이라 막혀 있습니다. 억지로 돌리지 않고, 온톨로지가 '불가'를 알고
> 대안(수동 대조 / Trino·Athena 연합 / ETL 복제)을 제시합니다. — 이게 신뢰성의 핵심입니다."*

## 자유 질의 (openCypher 직접)

`POST /megs/cypher {"cypher": "..."}` — 카탈로그에 없는 임의 Cypher도 파서가 해석해 SQL로
컴파일·실행합니다. 예) 카제나만 필터:
```cypher
MATCH (u:User)-[:PAID]->(p:PaymentTransaction)
WHERE u.game_id = 'STOVE_CHAOSZERO'
RETURN u.user_type AS 유형, avg(p.amount) AS 평균결제 ORDER BY 평균결제 DESC
```

## 시연 요약 (한 장)

| 질문 | 관계 | 소스 | 전략 | 카드에 보이는 것 |
|---|---|---|---|---|
| 유저 유형 분포 | — | game_dw | 🟢 pushdown | Cypher→SQL(1)→결과 |
| 게임별 매출 | — | snowflake | 🟢 pushdown | Cypher→SQL(1)→결과 |
| 유저별 캐릭터 수 | OWNS | game_dw | 🟢 pushdown JOIN | Cypher→SQL(1)→결과 |
| 유저유형별 평균결제 | PAID | game_dw⨝snowflake | 🟡 client 병합 | Cypher→**SQL(2)**→병합→결과 |
| 아이템 매출 랭킹 | PURCHASED | snowflake⨝lakehouse | 🔴 blocked | Cypher→**차단+대안** |

---

# 부록. 실제 고객 소스로 확장

`src/megs/connectors.py`의 `SnowflakeConnector`/`AthenaGlueConnector` 스텁을 MCP 호출로
채우고, `src/megs/sources.py`의 `connector: "mock"`을 `"snowflake"`/`"athena"`로 바꾸면
**플래너·파서·UI는 그대로** 실제 소스에 붙습니다.

관련 문서:
- 아키텍처 상세 — `docs/megs/FEDERATED_SEMANTIC_LAYER.md`
- 데모 런북 단독본 — `docs/megs/DEMO_RUNBOOK.md`
