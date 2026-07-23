# 에이전트 주도 온톨로지 생성 런북

> **컨셉**: 사람이 온톨로지를 손으로 그리는 대신, **AI 에이전트(Claude Code 등)에게 "이 DB를 샘플링해서 온톨로지로 만들어줘"라고 말하면** 에이전트가 소스 DB를 직접 쿼리·샘플링하며 온톨로지를 생성하고, 이어서 자연어 질문까지 검증하는 워크플로우.
> 이 문서는 데모 현장에서 에이전트에게 그대로 붙여넣어 쓰는 **대화 대본(프롬프트)** 이다.

---

## 사전 조건

- OntoForge 서버 실행 중 (`http://localhost:8000`)
- 소스 DB 시드 완료 (`POST /megs/db/seed` 또는 🗄 소스DB → ⛁ 시드)
- 에이전트가 `curl`로 localhost:8000 REST를 호출할 수 있어야 함

---

## STEP 1 — 에이전트에게 이렇게 말한다 (DB 탐색·샘플링 지시)

```
너는 지금 MEGS Studio 게임 데이터 웨어하우스(SQLite)를 온톨로지로 모델링하는
데이터 아키텍트야. http://localhost:8000 에 OntoForge 서버가 떠 있어.

먼저 소스 DB를 탐색·샘플링해줘:
1. GET /megs/db/tables 로 테이블 목록을 본다
2. 각 테이블마다 GET /megs/db/table/{table}?limit=20 으로 스키마와 샘플 데이터를 본다
3. POST /megs/db/query 로 실제 SELECT·조인을 날려 데이터 분포를 파악한다
   (예: 유저-캐릭터 조인, 결제-아이템 조인, 유저유형 분포)

샘플링 결과를 바탕으로 "어떤 엔티티와 관계가 있는지" 너의 추론을 말해줘.

```

에이전트가 실행할 대표 탐색 쿼리 (POST /megs/db/query, body: `{"sql": "..."}`):

```sql
-- 유저-캐릭터 관계 확인 (1:N 여부)
SELECT u.GUID, COUNT(c.CUID) AS 캐릭터수
FROM GAME_COMN_USER_MST u JOIN GAME_COMN_CHARACTER_MST c ON u.GUID=c.GUID
GROUP BY u.GUID LIMIT 10;

-- 결제-아이템 조인키 확인 (product_id = ITEM_CD)
SELECT s.PRODUCT_ID, i.ITEM_NM, COUNT(*) FROM COMN_SALES_TXN s
JOIN ITEM_DIM i ON s.PRODUCT_ID=i.ITEM_CD GROUP BY s.PRODUCT_ID LIMIT 10;

```

---

## STEP 2 — 에이전트에게 온톨로지를 "생성"시킨다

```
이제 샘플링으로 파악한 구조를 온톨로지로 만들어줘:
1. POST /megs/meta/generate 로 메타데이터를 생성한다
2. POST /megs/ontology/infer 로 엔티티·관계를 추론한다 (근거 확인)
3. POST /megs/ontology/promote 로 실제 Kùzu 그래프에 적재한다
   → 브라우저 그래프 화면에 실시간으로 노드·엣지가 그려지는지 확인해줘

적재가 끝나면 어떤 엔티티(노드)와 관계(엣지)가 생겼는지 요약해줘.

```

기대 결과: 엔티티 5종(User·Character·Device·Item·PaymentTransaction), 관계 4종(OWNS·USES·PAID·PURCHASED), 노드 ~1,169 · 엣지 ~1,656.

---

## STEP 3 — 에이전트에게 자연어 질문을 검증시킨다

```
이제 온톨로지 그래프 위에서 아래 자연어 질문들을 openCypher로 바꿔 실행해줘.
POST /megs/nlq 에 {"question": "..."} 로 보내면 매핑된 Cypher와 결과가 온다.
각 질문의 Cypher와 답을 표로 정리해줘:

- 과금 유저(PU)의 평균 누적 결제액은?
- 게임별 ARPPU(과금자 1인당 평균 결제액)는?
- 아이템별 매출 랭킹은?
- 고래(고액 결제) 유저는 누구야?
- 유저 유형별 캐릭터 수와 결제 상관은?
- 전설(LEGEND) 등급 아이템을 구매한 결제 건수는?

```

이 질문들은 **STEP 1에서 SQL 조인으로 확인했던 것과 동일한 질문**이다. 핵심 메시지: "SQL로는 개발자가 조인해서 뽑던 걸, 온톨로지 위에서는 비개발자가 자연어로 묻는다."

---

## 데모 현장 축약 버전 (에이전트에 한 번에 붙여넣기)

```
http://localhost:8000 의 OntoForge 서버를 써서 MEGS Studio 게임 DW를 온톨로지로 만들어줘.
① GET /megs/db/tables 와 POST /megs/db/query 로 DB를 샘플링하며 구조를 파악하고
② POST /megs/meta/generate → /megs/ontology/infer → /megs/ontology/promote 로
   온톨로지를 생성해 그래프에 적재한 뒤
③ POST /megs/nlq 로 "과금 유저 평균 결제액", "게임별 ARPPU", "아이템 매출 랭킹",
   "고래 유저" 질문을 실행해서 Cypher와 답을 표로 정리해줘.
각 단계 결과를 사람이 보기 쉽게 요약하면서 진행해.

```

---

## 참고 — 엔드포인트 요약

| 목적 | 메서드 · 경로 | 비고 |
| --- | --- | --- |
| 소스 DB 시드 | POST /megs/db/seed | 게임 DW 재생성 |
| 테이블 목록 | GET /megs/db/tables | 한글명·행수 |
| 테이블 상세 | GET /megs/db/table/{table}?limit=N | 스키마+샘플 |
| SQL 실행 | POST /megs/db/query `{"sql"}` | SELECT/WITH만 |
| 메타 생성 | POST /megs/meta/generate | 역할 분류 |
| 온톨로지 추론 | POST /megs/ontology/infer | 엔티티·관계 |
| 그래프 승격 | POST /megs/ontology/promote | Kùzu 적재+시각화 |
| 자연어 질의 | POST /megs/nlq `{"question"}` | NL→Cypher |

