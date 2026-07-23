"""소스 레지스트리 + 엔티티→소스 매핑 + 조인 정책 매트릭스.

고객 데이터가 여러 이종 소스(RDB / Snowflake / S3 Table·Glue …)에 흩어져 있다는 전제.
데모에서는 하나의 SQLite를 쓰되, 테이블을 논리 소스로 갈라 커넥터가 "자기 소스 테이블만"
보도록 격리한다. → 크로스소스 조인의 성립/불성립이 실제로 재현된다.

설계: docs/megs/FEDERATED_SEMANTIC_LAYER.md  (§2 소스 토폴로지, §3 조인 정책)
"""
from __future__ import annotations
from typing import Literal

Strategy = Literal["pushdown", "client_side", "blocked"]


# ---- ③ 소스 레지스트리 --------------------------------------------------
#  각 논리 소스: 가정 시스템 · dialect · 커넥터 종류 · 표시색.
#  실제로는 SQLite 하나지만, connectors.py 가 소스별 테이블만 노출해 격리한다.
SOURCES: dict[str, dict] = {
    "game_dw": {
        "label": "Game DW",
        "system": "사내 RDB (PostgreSQL)",
        "dialect": "postgres",
        "connector": "mock",          # 실제: mcp-postgres
        "color": "#7dd3fc",           # 하늘색
        "note": "운영 표준 DW — 유저·캐릭터·디바이스 마스터",
    },
    "sales_snowflake": {
        "label": "Sales (Snowflake)",
        "system": "Snowflake",
        "dialect": "snowflake",
        "connector": "mock",          # 실제: mcp-snowflake
        "color": "#c4b5fd",           # 보라
        "note": "매출 분석 웨어하우스 — 결제 트랜잭션·유저 결제 집계",
    },
    "item_lakehouse": {
        "label": "Item Lakehouse",
        "system": "S3 Table / Glue Catalog",
        "dialect": "trino",
        "connector": "mock",          # 실제: mcp-athena
        "color": "#fca5a5",           # 분홍
        "note": "인게임 경제 데이터레이크 — 재화 변동 로그·아이템 차원",
    },
    # ==== 스마일게이트(카제나/CZN) — SG_ prefix 로 논리 분리된 별도 고객 ====
    "sg_game_dw": {
        "label": "SG Game DW",
        "system": "사내 RDB (PostgreSQL)",
        "dialect": "postgres",
        "connector": "mock",
        "color": "#86efac",           # 연두 (스마일게이트 = 초록 계열)
        "note": "[스마일게이트] 카제나 유저·캐릭터 마스터 (표준 DW)",
    },
    "sg_sales_snowflake": {
        "label": "SG Sales (Snowflake)",
        "system": "Snowflake",
        "dialect": "snowflake",
        "connector": "mock",
        "color": "#5eead4",           # 청록
        "note": "[스마일게이트] 게임 통합 매출 트랜잭션 (GAME_ID 조건)",
    },
    "sg_custom_lakehouse": {
        "label": "SG Custom (S3/Glue)",
        "system": "S3 Table / Glue Catalog",
        "dialect": "trino",
        "connector": "mock",
        "color": "#fcd34d",           # 노랑
        "note": "[스마일게이트] 커스텀 지표 — 가챠·사업유저 내역",
    },
}

# ---- ②→③ 물리 테이블이 어느 소스에 속하는가 ----------------------------
TABLE_SOURCE: dict[str, str] = {
    "GAME_COMN_USER_MST": "game_dw",
    "GAME_COMN_CHARACTER_MST": "game_dw",
    "GAME_COMN_DEVICE_MST": "game_dw",
    "COMN_SALES_TXN": "sales_snowflake",
    "COMN_SALES_USER_MST": "sales_snowflake",
    "GOODS_CHANGE_TXN": "item_lakehouse",
    "ITEM_DIM": "item_lakehouse",
    # 스마일게이트(카제나) — SG_ prefix
    "SG_CZN_COMN_USER_MST": "sg_game_dw",
    "SG_CZN_COMN_CHARACTER_MST": "sg_game_dw",
    "SG_COMN_SALES_TXN": "sg_sales_snowflake",
    "SG_CZN_CUSTOM_GACHA_TXN": "sg_custom_lakehouse",
    "SG_CZN_CUSTOM_BIZ_USER_TXN": "sg_custom_lakehouse",
}

# ---- ① 엔티티가 어느 소스에 있는가 (source_table 기준 자동 도출도 가능) --
ENTITY_SOURCE: dict[str, str] = {
    "User": "game_dw",
    "Character": "game_dw",
    "Device": "game_dw",
    "PaymentTransaction": "sales_snowflake",
    "PaymentUserSummary": "sales_snowflake",
    "Item": "item_lakehouse",
    "GoodsChangeLog": "item_lakehouse",
    # 스마일게이트(카제나) 엔티티
    "SgUser": "sg_game_dw",
    "SgCharacter": "sg_game_dw",
    "SgSales": "sg_sales_snowflake",
    "SgGacha": "sg_custom_lakehouse",
    "SgBizUser": "sg_custom_lakehouse",
}

# ---- §3 조인 정책: 정책상 직접 조인을 차단할 소스쌍 --------------------
#  (양방향). 이 쌍은 이종 시스템 간 직접 조인을 허용하지 않는다(거버넌스/기술 제약).
#  → 플래너는 blocked 로 판정하고 정직하게 "불가"를 선언한다.
BLOCKED_PAIRS: set[frozenset] = {
    frozenset({"sales_snowflake", "item_lakehouse"}),
    # 스마일게이트: 매출(Snowflake) ↔ 커스텀 가챠/사업(Lakehouse) 직접 조인 차단
    frozenset({"sg_sales_snowflake", "sg_custom_lakehouse"}),
}


def source_of_table(table: str) -> str:
    """물리 테이블 → 논리 소스 id. 미등록 테이블은 game_dw로 간주(보수적 기본값)."""
    return TABLE_SOURCE.get(table, "game_dw")


def source_of_entity(entity: str, source_table: str | None = None) -> str:
    """엔티티 → 논리 소스 id. 명시 매핑 우선, 없으면 source_table로 도출."""
    if entity in ENTITY_SOURCE:
        return ENTITY_SOURCE[entity]
    if source_table:
        return source_of_table(source_table)
    return "game_dw"


def join_strategy(src_a: str, src_b: str) -> Strategy:
    """두 소스 사이의 조인 전략 판정.

    - 같은 소스        → pushdown  (소스 엔진이 JOIN 수행)
    - 차단 소스쌍       → blocked   (정책·기술상 직접 조인 불가)
    - 그 외 교차        → client_side (개별 쿼리 후 조인키로 메모리 병합)
    """
    if src_a == src_b:
        return "pushdown"
    if frozenset({src_a, src_b}) in BLOCKED_PAIRS:
        return "blocked"
    return "client_side"


def relocate_table(table: str, to_source: str) -> None:
    """ETL 복제 시뮬레이션: 물리 테이블을 다른 소스로 재배치한다.

    TABLE_SOURCE 를 갱신하면, 이후 생성되는 커넥터의 own_tables(격리 목록)가
    새 소유를 반영한다. → 복제된 테이블을 목적지 소스에서 쿼리할 수 있게 된다.
    """
    TABLE_SOURCE[table] = to_source


def strategy_reason(strategy: Strategy, src_a: str, src_b: str) -> str:
    """전략 판정 사유를 사람이 읽을 문장으로."""
    la = SOURCES.get(src_a, {}).get("label", src_a)
    lb = SOURCES.get(src_b, {}).get("label", src_b)
    if strategy == "pushdown":
        return f"두 엔티티가 같은 소스({la})에 있어 단일 SQL로 pushdown 합니다."
    if strategy == "blocked":
        return (f"{la} ↔ {lb} 는 이종 소스이며 정책상 직접 조인이 차단되어 있습니다. "
                f"각 소스에서 개별 집계 후 대조하거나, 연합 엔진(Trino/Athena Federation)이 필요합니다.")
    return (f"{la} 와 {lb} 는 서로 다른 소스라 pushdown 이 불가합니다. "
            f"각 소스를 개별 쿼리한 뒤 조인키로 클라이언트 병합합니다.")


def registry_view() -> dict:
    """UI/스냅샷용 소스 레지스트리 요약 (소스별 소속 테이블 포함)."""
    tables_by_source: dict[str, list[str]] = {sid: [] for sid in SOURCES}
    for tbl, sid in TABLE_SOURCE.items():
        tables_by_source.setdefault(sid, []).append(tbl)
    out = []
    for sid, meta in SOURCES.items():
        out.append({"id": sid, **meta, "tables": sorted(tables_by_source.get(sid, []))})
    return {"sources": out,
            "blocked_pairs": [sorted(p) for p in BLOCKED_PAIRS]}
