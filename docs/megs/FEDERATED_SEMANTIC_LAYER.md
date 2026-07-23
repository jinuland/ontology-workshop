# 연합 질의 시맨틱 레이어 (Federated Semantic Layer) — 설계

> **목표**: 고객의 데이터 소스가 여러 곳(RDB, Snowflake, S3 Table/Glue, Databricks…)에 흩어져 있어도,
> 그것을 하나의 **온톨로지(시맨틱 레이어)** 로 묶어 **자연어 질문 → "어느 소스에서 · 어떤 SQL로 ·
> 조인이 되는지 안 되는지"를 판정해 실행**한다.
>
> 데이터는 **그래프에 복사하지 않는다.** 온톨로지에는 개념·매핑·조인 가능성만 담고,
> 실행 시점에만 **커넥터(MCP)** 로 각 소스를 쿼리한다.

---

## 0. 왜 T-Box 하나로는 부족한가

기존 데모의 온톨로지는 `엔티티→테이블 · 속성→컬럼 · 관계→조인키`만 담았다(단일 소스 가정).
하지만 고객 환경은 **이종(異種) 다중 소스**다. 그래서 자연어 질문에 답하려면 온톨로지가
아래 세 가지를 **모두** 알아야 한다:

1. **개념** — "매출", "과금 유저", "전설 아이템"이 무엇인가 (소스 독립적)
2. **물리 바인딩** — 그 개념이 *어느 소스의 · 어느 테이블 · 어느 컬럼*에 있는가
3. **조인 가능성** — 두 개념을 잇는 조인이 *같은 소스라 pushdown 되는지 · 이종이라 클라이언트
   병합해야 하는지 · 아예 불가한지*

→ 그래서 온톨로지를 **3층**으로 나눈다.

---

## 1. 3층 시맨틱 레이어

```
┌─ ① 개념층 (Conceptual / T-Box) ─────────────── 소스 독립
│    엔티티(User, Payment, Item…), 속성 정의, 동의어(한/영), 측정값(measure) 정의
│    LLM이 자연어를 여기에 매칭한다.
│
├─ ② 물리 바인딩층 (Physical Binding) ────────── "어디서 가져오나"
│    User.lifetime_spend →
│      source = game_dw, table = GAME_COMN_USER_MST, column = ACM_PAYMT_AMT
│    Payment.amount →
│      source = sales_snowflake, table = COMN_SALES_TXN, column = PAYMT_AMT
│
└─ ③ 소스 레지스트리 (Source Registry) ────────── "어떻게 가져오나"
     game_dw          : {kind: postgres,  connector: mcp-postgres,  dialect: postgres}
     sales_snowflake  : {kind: snowflake, connector: mcp-snowflake, dialect: snowflake}
     item_lakehouse   : {kind: s3_table,  connector: mcp-athena,    dialect: trino}
```

**데이터는 여전히 미적재.** 그래프(브라우저)에는 ①②③ **메타만** 그린다.

---

## 2. 소스 토폴로지 (데모 구성)

실제로는 이종 시스템이지만, 데모에서는 **하나의 SQLite**를 쓰되 테이블을 **논리 소스로 갈라**
커넥터가 "자기 소스 테이블만" 보도록 **격리(isolation)** 를 강제한다. → 크로스소스 조인의
성립/불성립이 *진짜로* 재현된다 (목이지만 동작은 진짜).

| 논리 소스 | 가정 시스템 | dialect | 소속 테이블 | 성격 |
|---|---|---|---|---|
| **`game_dw`** | 사내 RDB (PostgreSQL) | `postgres` | `GAME_COMN_USER_MST`, `GAME_COMN_CHARACTER_MST`, `GAME_COMN_DEVICE_MST` | 운영 표준 DW |
| **`sales_snowflake`** | Snowflake | `snowflake` | `COMN_SALES_TXN`, `COMN_SALES_USER_MST` | 매출 분석 웨어하우스 |
| **`item_lakehouse`** | S3 Table / Glue Catalog | `trino` | `GOODS_CHANGE_TXN`, `ITEM_DIM` | 인게임 경제 데이터레이크 |

엔티티 → 소스 매핑:

```
User, Character, Device        → game_dw
Payment, PaymentUserSummary    → sales_snowflake
Item, GoodsChangeLog           → item_lakehouse
```

---

## 3. 조인 정책 매트릭스 (핵심)

관계(엣지)마다 **양 끝 엔티티가 어느 소스에 있는지**로 조인 전략이 결정된다.

| 관계 | From → To | From 소스 | To 소스 | 교차? | 전략 |
|---|---|---|---|---|---|
| `OWNS` | User → Character | game_dw | game_dw | 동일 | **pushdown** ✅ |
| `USES` | User → Device | game_dw | game_dw | 동일 | **pushdown** ✅ |
| `PAID` | User → Payment | game_dw | sales_snowflake | 교차 | **client-side 병합** ⚠️ |
| `SUMMARIZED_AS` | User → PaymentUserSummary | game_dw | sales_snowflake | 교차 | **client-side 병합** ⚠️ |
| `PURCHASED` | Payment → Item | sales_snowflake | item_lakehouse | 교차 | **blocked** ⛔ (정책상 이종 차단) |
| `CHANGED` | GoodsChangeLog → Item | item_lakehouse | item_lakehouse | 동일 | **pushdown** ✅ |
| `PLAYED_BY` | GoodsChangeLog → Character | item_lakehouse | game_dw | 교차 | **client-side 병합** ⚠️ |

### 세 가지 전략

- **`pushdown`** — 두 엔티티가 같은 소스. 하나의 SQL(JOIN 포함)을 그 소스에 그대로 밀어넣는다.
  가장 빠르고 정확. 소스 엔진이 조인을 수행.

- **`client_side`** — 교차 소스지만 **조인키의 카디널리티가 작아** 안전하게 병합 가능. 각 소스에서
  개별 쿼리 → 에이전트(플래너)가 메모리에서 조인키로 병합. 대량 데이터엔 위험 → 행수 상한/경고.

- **`blocked`** — 정책·기술상 이 조인은 실행하지 않는다. 에이전트는 **정직하게 "불가"를 선언**하고,
  가능한 **대안**(예: "각 소스 집계 후 수동 대조", "연합 엔진(Trino) 필요")을 제시한다.
  > 데모에서 `sales_snowflake ↔ item_lakehouse`를 blocked로 둬서 "이종이라 못 한다"를 보여준다.

전략 결정 함수(개념):
```
strategy(edge) =
    pushdown       if source(from) == source(to)
    blocked        if (source(from), source(to)) ∈ BLOCKED_PAIRS
    client_side    otherwise   # 교차지만 병합 허용
```

---

## 4. 질의 플래너 (자연어 → 실행 계획 → 결과)

```
자연어  "카제나 유저 유형별 평균 결제액"
  │
  ├─ ① 개념 해석 (LLM/규칙)
  │     엔티티: User, Payment  ·  그룹: User.user_type  ·  집계: AVG(Payment.amount)
  │     필터: User.game_id = STOVE_CHAOSZERO
  │        → QuerySpec (논리 질의, 소스 무관)
  │
  ├─ ② 조인 경로 탐색
  │     온톨로지 그래프에서 User —PAID→ Payment 경로 발견
  │
  ├─ ③ 소스 분할 + 전략 판정
  │     User=game_dw, Payment=sales_snowflake → 교차 → client_side
  │
  ├─ ④ dialect별 SQL 생성 (소스마다 다른 방언)
  │     game_dw(postgres):     SELECT GUID, USER_TYPE_ITG_CD FROM ... WHERE GAME_ID=...
  │     sales_snowflake(sf):   SELECT GUID, PAYMT_AMT FROM ...
  │
  ├─ ⑤ 커넥터 실행 (MCP) + 병합
  │     각 소스 커넥터로 실행 → GUID 기준 client-side 병합 → 그룹 집계
  │
  └─ ⑥ 트레이스 반환
        "User는 game_dw(pushdown), Payment는 snowflake. 두 소스라 GUID로
         클라이언트 병합했습니다. (pushdown 불가 — 이종 소스)"
```

**QuerySpec** (논리 질의 표현, 소스에 독립):
```jsonc
{
  "select":  [{"entity":"User","field":"user_type"}],
  "measures":[{"agg":"avg","entity":"Payment","field":"amount","as":"avg_pay"}],
  "filters": [{"entity":"User","field":"game_id","op":"=","value":"STOVE_CHAOSZERO"}],
  "group_by":[{"entity":"User","field":"user_type"}],
  "joins":   [{"rel":"PAID"}]     // 플래너가 경로에서 자동 도출
}
```

---

## 5. MCP 커넥터 시임 (Connector Seam)

플래너는 소스의 **종류를 모른다.** 오직 `SourceConnector` 인터페이스만 안다.
지금은 목(SQLite 백엔드 + 소스별 테이블 격리), 나중에 진짜 MCP로 교체.

```
interface SourceConnector:
    list_tables()            -> [table]            # 이 소스가 가진 테이블만
    describe(table)          -> [{col, type, ...}]
    sample(table, n)         -> rows               # 온톨로지 수확(harvest)용
    run_query(sql, dialect)  -> {columns, rows}    # 실행

MockConnector(source_id)     : SQLite 백엔드, 자기 소스 테이블만 허용 → 격리 재현
SnowflakeConnector (stub)    : 실제 mcp-snowflake 호출 지점 (TODO)
AthenaGlueConnector (stub)   : 실제 mcp-athena 호출 지점 (TODO)
```

**온톨로지 수확(harvest)**: 각 소스 커넥터의 `list_tables/describe/sample`을 호출해 ②③층 메타를
자동 수집한다. 여기에 LLM 추론(엔티티·관계·동의어)을 얹고, 애매한 의미(코드값 enum, 조인 유효성)는
**워크샵에서 사람이 확인**한다. → OntoForge 대화형 워크샵의 존재 이유.

---

## 6. 하드코딩과의 차이

| | 기존 (`NLQ_PATTERNS`) | 새 설계 (플래너) |
|---|---|---|
| SQL | 사람이 미리 박은 10개 | QuerySpec에서 dialect별 생성 |
| 매칭 | 키워드 겹침 개수 | 온톨로지 개념 해석 |
| 소스 | SQLite 1개 | 다중 이종 소스 |
| 조인 | 항상 가능 가정 | pushdown / client_side / blocked 판정 |
| 이종 처리 | 개념 없음 | **"안 되는 것"을 정직하게 판정·설명** |
| 확장 | 테이블명 정규식 하드코딩 | 커넥터로 harvest + 사람 확인 |

---

## 7. 구현 산출물

| 파일 | 역할 |
|---|---|
| `src/megs/sources.py` | 소스 레지스트리 + 엔티티→소스 매핑 + 조인 정책 매트릭스 |
| `src/megs/connectors.py` | `SourceConnector` 인터페이스 + Mock/Snowflake/Glue 어댑터 |
| `src/megs/planner.py` | QuerySpec 컴파일 → 소스분할 → 전략판정 → dialect SQL → 실행·병합 |
| `src/ontology_workshop/server.py` | `/megs/sources`, 플래너 기반 `/megs/nlq` |
| `static/index.html` | 소스별 노드 색, 크로스소스 엣지, 전략 배지 |

---

## 8. 데모 시나리오 (3전략 증명)

1. **게임별 매출** — Payment 단독(snowflake) → **pushdown**. 단일 소스 SQL.
2. **유저 유형별 평균 결제** — User(game_dw) ⋈ Payment(snowflake) → **client_side 병합**.
   "이종 소스라 GUID로 클라이언트 병합" 트레이스.
3. **아이템(전설) 매출 랭킹** — Payment(snowflake) ⋈ Item(item_lakehouse) → **blocked**.
   "이종 소스 간 직접 조인 불가" + 대안 제시. → *온톨로지가 불가를 아는 것*이 핵심 가치.
