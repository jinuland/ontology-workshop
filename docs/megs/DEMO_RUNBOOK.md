# MEGS Studio 온톨로지 데모 진행 가이드 (시연 대본)

> 고객에게 **"DB가 있다 → 커넥터가 하베스트 → 온톨로지화 → 자연어를 openCypher로 해석 →
> 시맨틱 레이어로 SQL 생성 → 실행"** 흐름을 순서대로 보여준다.
> 브라우저: **http://localhost:8000** (왼쪽 진행 피드 · 가운데 온톨로지 그래프 · 오른쪽 스키마)

핵심 메시지: **온톨로지(openCypher)가 해석 계층이고, 물리 소스는 여러 개(RDB·Snowflake·
Lakehouse)여도 하나의 그래프로 질의한다. 조인이 되는지/안 되는지도 온톨로지가 판정한다.**

---

## 준비 (한 번)

서버가 떠 있는지 확인하고, 아래를 순서대로 눌러(또는 curl) 파이프라인을 태운다.

```
POST /megs/db/seed            # ① 소스 DB 시드 (고객 DW 재현)
POST /megs/meta/generate      # ② 커넥터 하베스트: 스키마·컬럼·역할 수집
POST /megs/ontology/infer     # ③ 온톨로지 추론 (엔티티·관계 + 근거)
POST /megs/ontology/promote   # ④ 시맨틱 레이어 승격 (T-Box + 소스 매핑)
```

승격 후 가운데 그래프에 **소스별 색**의 엔티티가 그려진다:
- 🔵 하늘 = **Game DW (RDB/PostgreSQL)** : User · Character · Device
- 🟣 보라 = **Sales (Snowflake)** : PaymentTransaction · PaymentUserSummary
- 🔴 분홍 = **Item Lakehouse (S3/Glue)** : Item · GoodsChangeLog

관계 엣지: **실선**=동일 소스(pushdown), **노란 점선**=교차 소스(병합), **빨간 점선**=이종 차단.

---

## STEP 1 — "고객에게 데이터가 있다" 보여주기

`🗄 소스DB` 버튼 → 테이블 목록·행수·샘플. 3개 DW 레이어, 7개 테이블, 2,240행.
> 멘트: *"이게 고객 DW입니다. 매출DW·표준DW·커스텀DW로 나뉘고, 실제로는 RDB·Snowflake·
> 데이터레이크처럼 서로 다른 시스템에 흩어져 있다고 가정합니다."*

## STEP 2 — 커넥터 하베스트 → 온톨로지화

`⚙ 파이프라인` → meta/infer/promote 진행. 왼쪽 피드에 카드가 쌓인다.
> 멘트: *"커넥터가 각 소스 스키마를 읽어(harvest) 엔티티·관계를 추론하고, 어느 개념이
> 어느 소스·테이블·컬럼에 있는지 매핑합니다. 데이터는 복사하지 않습니다 — 매핑(시맨틱
> 레이어)만 만듭니다."*

## STEP 3 — 자연어 질의 (아래 순서대로 시연)

각 질문을 던지면 피드 카드에 **① 질문 → ② openCypher → ③ 생성 SQL(소스별) → ④ 결과**가
모두 표시된다. 쉬운 것(단일 소스)부터 어려운 것(이종 차단)으로 올라간다.

---

### 🟢 A. 단일 소스 Pushdown — "온톨로지로 SQL이 생성된다"

**A-1. "유저 유형 분포"** (game_dw)
```cypher
MATCH (u:User)
RETURN u.user_type AS 유저유형, count(u) AS 유저수
ORDER BY 유저수 DESC
```
→ 단일 소스 pushdown, game_dw 에서 GROUP BY 실행. (4행)

**A-2. "게임별 매출 순위"** (sales_snowflake)
```cypher
MATCH (p:PaymentTransaction)
RETURN p.game_id AS 게임, sum(p.amount) AS 총매출, count(p) AS 결제건수
ORDER BY 총매출 DESC
```
→ Snowflake 단일 소스. 로드나인아시아 3.5M(1위). (4행)

**A-3. "유저별 캐릭터 수 상위"** (game_dw, 동일 소스 JOIN)
```cypher
MATCH (u:User)-[:OWNS]->(c:Character)
RETURN u.guid AS 유저, u.user_type AS 유형, count(c) AS 캐릭터수
ORDER BY 캐릭터수 DESC LIMIT 5
```
→ User⨝Character가 **같은 소스**라 하나의 SQL로 JOIN pushdown. (5행)
> 멘트: *"관계가 같은 소스 안이면 조인을 소스 엔진에 그대로 밀어넣습니다(pushdown)."*

### 🟡 B. 교차 소스 클라이언트 병합 — "이종이라도 병합한다"

**B-1. "유저 유형별 평균 결제액"** (game_dw ⨝ sales_snowflake)
```cypher
MATCH (u:User)-[:PAID]->(p:PaymentTransaction)
RETURN u.user_type AS 유저유형, avg(p.amount) AS 평균결제액
ORDER BY 평균결제액 DESC
```
→ User(RDB) + Payment(Snowflake). **서로 다른 소스**라 pushdown 불가 →
각 소스에서 개별 SQL 실행 후 **GUID로 클라이언트 병합**. 카드에 SQL 2개가 뜬다. (4행)
> 멘트: *"이 조인은 두 시스템에 걸쳐 있습니다. 각 소스를 따로 쿼리한 뒤 조인키로 병합했습니다.
> 카드에 소스별 SQL이 각각 보이죠."*

### 🔴 C. 이종 소스 차단 — "안 되는 건 정직하게 말한다"

**C-1. "아이템 매출 랭킹"** (sales_snowflake ⨝ item_lakehouse)
```cypher
MATCH (p:PaymentTransaction)-[:PURCHASED]->(i:Item)
RETURN i.grade AS 등급, sum(p.amount) AS 매출
ORDER BY 매출 DESC
```
→ Payment(Snowflake) ⨝ Item(Lakehouse)는 정책상 **직접 조인 차단**. SQL을 만들지 않고
**"불가"를 선언 + 대안 3가지** 제시(수동 대조 / Trino·Athena 연합 / ETL 복제). (실행 안 함)
> 멘트: *"이건 이종 소스 간 직접 조인이라 막혀 있습니다. 억지로 돌리지 않고, 온톨로지가
> '불가'를 알고 대안을 제시합니다. — 이게 이 시스템의 핵심 가치입니다. 되는 것만 하는 게
> 아니라, 안 되는 것을 정확히 아는 것."*

---

## 자유 질의 — 워크샵 방식 (임의 질문 즉석 시연) ⭐

**이게 이 데모의 하이라이트입니다.** 카탈로그에 미리 넣어둔 6개 질문이 아니라, 청중이 던지는
**임의의 자연어 질문**을 그 자리에서 처리합니다.

### 역할 분담 (누가 무엇을)

```
청중/고객          "카제나 유저 유형별 평균 결제액 알려줘"  (자연어)
   │
에이전트(Claude)    자연어 → openCypher 로 번역          ★ 여기가 LLM의 역할
   │                (온톨로지 스키마를 알고 있으므로 올바른 엔티티·관계·속성으로 작성)
   ▼
서버(결정적)        Cypher 파싱 → 소스분할·전략판정 → dialect SQL 생성 → 실행
   │                (LLM 아님. 매핑 기반 기계적 컴파일)
   ▼
브라우저            질문 → Cypher → SQL → 결과 4단계 카드
```

### 진행 방법

1. 청중이 자연어로 질문한다.
2. 운영자(에이전트)가 그 질문을 **openCypher로 번역**한다. 온톨로지 스키마(엔티티·속성·관계)를
   알고 있으므로 유효한 Cypher를 만든다.
3. 아래를 호출한다 — `question`(자연어 원문)과 `cypher`(번역 결과)를 함께 보낸다:
   ```
   POST /megs/cypher
   { "question": "카제나 유저 유형별 평균 결제액",
     "cypher": "MATCH (u:User)-[:PAID]->(p:PaymentTransaction)
                WHERE u.game_id = 'STOVE_CHAOSZERO'
                RETURN u.user_type AS 유형, avg(p.amount) AS 평균결제
                ORDER BY 평균결제 DESC" }
   ```
4. 피드 카드에 **자연어 질문 → Cypher → 생성 SQL(소스별) → 결과**가 4단계로 뜬다.

> 멘트: *"방금 질문은 미리 준비한 게 아닙니다. 제가 자연어를 온톨로지 그래프 언어(Cypher)로
> 번역했고, 그 아래(SQL 생성·실행)는 서버가 매핑을 보고 기계적으로 처리합니다. LLM이 하는 건
> '번역'뿐, 답은 정형화된 온톨로지에서 나옵니다 — 그래서 환각 없이 설명 가능합니다."*

### 즉석 시연에 좋은 질문 예시 (카탈로그 밖)

| 자연어 | 에이전트가 만들 openCypher (요지) | 전략 |
|---|---|---|
| "국가별 결제 건수랑 평균 결제액" | `(p:PaymentTransaction) RETURN p.country, count(p), avg(p.amount)` | 🟢 pushdown |
| "유저 유형별 캐릭터 수" | `(u:User)-[:OWNS]->(c:Character) RETURN u.user_type, count(c)` | 🟢 pushdown JOIN |
| "캐릭터들이 게임별로 재화를 몇 번 변동시켰어?" | `(c:Character)-[:LOGGED]->(g:GoodsChangeLog) RETURN g.game_id, count(g)` | 🟡 client 병합 (game_dw⨝lakehouse) |
| "카제나만 유저 유형별 평균 결제" | `(u:User)-[:PAID]->(p) WHERE u.game_id='STOVE_CHAOSZERO' ...` | 🟡 client 병합 |

> 프로덕션에서는 이 "자연어→Cypher" 번역을 Bedrock의 Claude가 자동 수행한다(에이전트 인더루프
> 대신 API 호출). 온톨로지 스키마를 프롬프트에 넣으면 되고, 그 아래 파이프라인은 동일하게 재사용.

---

## 시연 요약 (한 장)

| 질문 | 관계 | 소스 | 전략 | 카드에 보이는 것 |
|---|---|---|---|---|
| 유저 유형 분포 | — | game_dw | 🟢 pushdown | Cypher→SQL(1)→결과 |
| 게임별 매출 | — | snowflake | 🟢 pushdown | Cypher→SQL(1)→결과 |
| 유저별 캐릭터 수 | OWNS | game_dw | 🟢 pushdown JOIN | Cypher→SQL(1)→결과 |
| 유저유형별 평균결제 | PAID | game_dw⨝snowflake | 🟡 client 병합 | Cypher→**SQL(2)**→병합→결과 |
| 아이템 매출 랭킹 | PURCHASED | snowflake⨝lakehouse | 🔴 blocked | Cypher→**차단 사유+대안** |

## 실제 고객 소스로 확장

`src/megs/connectors.py`의 `SnowflakeConnector`/`AthenaGlueConnector` 스텁을 MCP 호출로
채우고, `src/megs/sources.py`의 `connector: "mock"`을 `"snowflake"`/`"athena"`로 바꾸면
**플래너·파서·UI는 그대로** 실제 소스에 붙는다. (설계: `FEDERATED_SEMANTIC_LAYER.md`)
