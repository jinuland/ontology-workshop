"""자연어 → openCypher 카탈로그.

이 데모의 해석 계층은 openCypher(온톨로지 그래프 언어)다. 자연어를 먼저 Cypher 로
해석하고, cypher.parse() 가 QuerySpec 으로 만든 뒤, planner 가 시맨틱 레이어로 SQL 로
컴파일한다.  자연어 → openCypher → QuerySpec → dialect SQL → 실행.

데모 안정성을 위해 대표 질의의 Cypher 를 키워드로 고른다. 실제 확장은 이 매칭을 LLM
호출로 교체하면 된다 — 시맨틱 레이어(엔티티·속성·관계·소스)를 프롬프트에 넣어 임의 질문
→ openCypher 생성. 그 뒤 단계(파싱·소스분할·SQL)는 그대로 재사용된다.
"""
from __future__ import annotations

# 각 항목: keys(매칭 키워드) · desc(설명) · cypher(openCypher 문자열)
CATALOG: list[dict] = [
    # ── 단일 소스 pushdown (game_dw) ──────────────────────────────
    {"keys": ["유저", "유형", "분포"],
     "desc": "유저 유형 분포",
     "cypher": "MATCH (u:User)\n"
               "RETURN u.user_type AS 유저유형, count(u) AS 유저수\n"
               "ORDER BY 유저수 DESC"},
    {"keys": ["유저별", "캐릭터", "상위", "보유"],
     "desc": "유저별 보유 캐릭터 수 상위",
     "cypher": "MATCH (u:User)-[:OWNS]->(c:Character)\n"
               "RETURN u.guid AS 유저, u.user_type AS 유형, count(c) AS 캐릭터수\n"
               "ORDER BY 캐릭터수 DESC LIMIT 5"},

    # ── 단일 소스 pushdown (sales_snowflake) ──────────────────────
    {"keys": ["게임별", "매출", "순위", "게임", "매출액"],
     "desc": "게임별 매출 순위",
     "cypher": "MATCH (p:PaymentTransaction)\n"
               "RETURN p.game_id AS 게임, sum(p.amount) AS 총매출, count(p) AS 결제건수\n"
               "ORDER BY 총매출 DESC"},
    {"keys": ["국가", "국가별", "결제"],
     "desc": "국가별 결제",
     "cypher": "MATCH (p:PaymentTransaction)\n"
               "RETURN p.country AS 국가, sum(p.amount) AS 매출, count(p) AS 결제건수\n"
               "ORDER BY 매출 DESC"},

    # ── 교차 소스 client_side (game_dw ⨝ sales_snowflake) ─────────
    {"keys": ["유형별", "평균", "결제", "유저유형별", "과금", "pu"],
     "desc": "유저 유형별 평균 결제액 (교차 소스)",
     "cypher": "MATCH (u:User)-[:PAID]->(p:PaymentTransaction)\n"
               "RETURN u.user_type AS 유저유형, avg(p.amount) AS 평균결제액\n"
               "ORDER BY 평균결제액 DESC"},

    # ── 교차 소스 BLOCKED (sales_snowflake ⨝ item_lakehouse) ──────
    {"keys": ["아이템", "매출", "랭킹", "베스트", "잘팔린", "전설", "등급"],
     "desc": "아이템 등급별 매출 랭킹 (이종 소스)",
     "cypher": "MATCH (p:PaymentTransaction)-[:PURCHASED]->(i:Item)\n"
               "RETURN i.grade AS 등급, sum(p.amount) AS 매출\n"
               "ORDER BY 매출 DESC"},
]


def match(question: str) -> dict | None:
    """자연어 → 카탈로그 항목(openCypher 포함). 키워드 겹침 최다(임시 라우터)."""
    q = question.lower()
    best, score = None, 0
    for item in CATALOG:
        s = sum(1 for k in item["keys"] if k.lower() in q)
        if s > score:
            best, score = item, s
    return best if score > 0 else None


def hints() -> list[str]:
    return [c["desc"] for c in CATALOG]
