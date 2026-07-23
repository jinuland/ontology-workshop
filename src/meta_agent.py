"""Meta Generate Agent + 온톨로지 자동 생성 파이프라인.

MEGS Studio 시스템 구성도의 핵심 두 단계를 재현한다:

1) Meta Generation — 내부 소스 DB(SQLite)의 스키마·컬럼·FK 의존성을 자동 수집하여
   메타데이터(JSON)를 생성한다. (= MEGS Studio "Meta Generate Agent")

2) Ontology Promotion — 생성된 메타데이터를 엔티티/관계 온톨로지로 승격한다.
   테이블 → 엔티티, PK → 식별자, FK/공유키 → 관계로 추론한다.
   (= MEGS Studio가 아직 안 한 "온톨로지 기반 데이터 모델링" 단계)

실제 MEGS Studio 시스템은 LangChain/LangGraph + LLM(Gemini→Claude)로 이 추론을 하지만,
데모에서는 결정적(deterministic) 규칙 기반 추론기로 안정적으로 재현한다.
(원하면 LLM 훅으로 교체 가능 — extract는 그대로, infer만 LLM로.)
"""
from __future__ import annotations
import sqlite3
import re
from typing import Any


# ---- 1) Meta Generation: DB 스키마 자동 수집 ----------------------------
def extract_metadata(db_path: str) -> dict:
    """SQLite 소스 DB에서 테이블/컬럼/샘플/통계 메타데이터를 추출한다.

    MEGS Studio Meta Repository의 JSON 메타(Table Schema / Column Meta /
    Logical Dictionary / Pipeline Meta)에 대응하는 산출물을 만든다.
    """
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    tables = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]

    meta_tables = []
    for t in tables:
        info = cur.execute(f'PRAGMA table_info("{t}")').fetchall()
        row_cnt = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        cols = []
        for c in info:
            cname = c["name"]
            ctype = c["type"]
            is_pk = bool(c["pk"])
            # 샘플값 + 카디널리티
            try:
                distinct = cur.execute(
                    f'SELECT COUNT(DISTINCT "{cname}") FROM "{t}"').fetchone()[0]
                sample = cur.execute(
                    f'SELECT "{cname}" FROM "{t}" WHERE "{cname}" IS NOT NULL LIMIT 3'
                ).fetchall()
                sample = [s[0] for s in sample]
            except Exception:  # noqa: BLE001
                distinct, sample = 0, []
            cols.append({
                "name": cname, "type": ctype, "pk": is_pk,
                "distinct": distinct, "sample": sample,
                "role": _classify_column(cname, is_pk, distinct, row_cnt),
            })
        meta_tables.append({
            "table": t, "row_count": row_cnt, "columns": cols,
            "primary_keys": [c["name"] for c in cols if c["pk"]],
        })
    con.close()
    return {"source": db_path, "table_count": len(tables), "tables": meta_tables}


_ID_SUFFIX = ("_ID", "ID", "_CD", "_NO", "GUID", "CUID", "AUID", "UID")


def _classify_column(name: str, is_pk: bool, distinct: int, rows: int) -> str:
    """컬럼 역할 추론: identifier / foreign_key / dimension / measure / temporal / flag."""
    u = name.upper()
    if is_pk:
        return "identifier"
    if u.endswith(("_DT", "_DTM")) or u in ("BASE_DT", "WORK_DTM"):
        return "temporal"
    if u.endswith(("_YN", "_FLAG")):
        return "flag"
    if any(u.endswith(s) or u == s for s in _ID_SUFFIX):
        return "foreign_key"
    if u.endswith(("_AMT", "_CNT", "_CNT", "LEVEL", "EXP", "_VAL_D", "_TIME",
                   "_DCNT", "PRICE", "POWER")) or re.search(r"(AMT|CNT|QTY|SUM|AVG)$", u):
        return "measure"
    return "dimension"


# ---- 2) Ontology Promotion: 메타 → 엔티티/관계 온톨로지 ------------------
# 테이블 → 엔티티 매핑 규칙 (도메인 지식: 게임 DW)
# 각 규칙: 테이블 패턴 → (엔티티명, 식별키, 표시필드, 속성 화이트리스트)
ENTITY_RULES: list[dict] = [
    # ==== 스마일게이트(카제나) SG_ prefix 규칙 — 반드시 먼저(첫 매칭 break) ====
    #  기존 규칙이 COMN_USER_MST$ 등 끝매칭이라, SG_ 테이블이 그쪽에 걸리지 않도록
    #  ^SG_ 앵커로 스마일게이트 규칙을 리스트 앞에 배치한다.
    {"match": r"^SG_CZN_COMN_USER_MST$", "entity": "SgUser", "pk": "GUID",
     "display": "GUID",
     "props": {"USER_TYPE_ITG_CD": "user_type", "FIRST_CONN_COUNTRY_CD": "country",
               "LAST_CONN_OS_ITG_CD": "os", "MAX_LEVEL": "max_level",
               "AU_FLAG": "is_active", "PU_FLAG": "is_paying",
               "ACM_PAYMT_AMT": "lifetime_spend", "ACM_CONN_DCNT": "connect_days",
               "EXPT_USER_YN": "excluded", "GAME_ID": "game_id"}},
    {"match": r"^SG_CZN_COMN_CHARACTER_MST$", "entity": "SgCharacter", "pk": "CUID",
     "display": "CUID",
     "props": {"SERVER_CD": "server", "LEVEL": "level", "CLASS_CD": "class",
               "USER_TYPE_ITG_CD": "user_type", "AU_FLAG": "is_active",
               "EXPT_USER_YN": "excluded", "GUID": "guid"}},
    {"match": r"^SG_COMN_SALES_TXN$", "entity": "SgSales", "pk": "PAYMT_TRANSAC_ID",
     "display": "PAYMT_TRANSAC_ID",
     "props": {"GAME_ID": "game_id", "GUID": "guid", "PAYMT_AMT": "amount",
               "PRODUCT_ID": "product_id", "COUNTRY_CD": "country",
               "PAYMT_MARKET_ITG_CD": "market", "EXPT_USER_YN": "excluded",
               "PAYMT_DTM": "paid_at"}},
    {"match": r"^SG_CZN_CUSTOM_GACHA_TXN$", "entity": "SgGacha", "pk": "GUID",
     "display": "GACHA_ID",
     "props": {"GUID": "guid", "CUID": "cuid", "GACHA_ID": "gacha_id",
               "GACHA_GRADE_CD": "grade", "GACHA_CNT": "gacha_count",
               "USE_GOODS_CD": "use_goods", "GACHA_DTM": "gacha_at"}},
    {"match": r"^SG_CZN_CUSTOM_BIZ_USER_TXN$", "entity": "SgBizUser", "pk": "GUID",
     "display": "GUID",
     "props": {"GUID": "guid", "BIZ_AU_FLAG": "biz_active", "BIZ_PU_FLAG": "biz_paying",
               "EXPT_USER_YN": "excluded"}},

    {"match": r"COMN_USER_MST$", "entity": "User", "pk": "GUID",
     "display": "GUID",
     "props": {"USER_TYPE_ITG_CD": "user_type", "FIRST_CONN_COUNTRY_CD": "country",
               "FIRST_CONN_OS_ITG_CD": "os", "MAX_LEVEL": "max_level",
               "PU_FLAG": "is_paying", "ACM_PAYMT_AMT": "lifetime_spend",
               "ACM_CONN_DCNT": "connect_days", "GAME_ID": "game_id"}},
    {"match": r"CHARACTER_MST$", "entity": "Character", "pk": "CUID",
     "display": "CHARACTER_NM",
     "props": {"SERVER_CD": "server", "LEVEL": "level", "EXP": "exp",
               "REP_POWER_VAL_D": "power", "GUID": "guid"}},
    {"match": r"DEVICE_MST$", "entity": "Device", "pk": "DEVICE_ID",
     "display": "DEVICE_ID",
     "props": {"FIRST_CONN_OS_ITG_CD": "os", "ABNORMAL_SUSP_IP_YN": "suspicious",
               "GUID": "guid"}},
    {"match": r"ITEM_DIM$", "entity": "Item", "pk": "ITEM_CD",
     "display": "ITEM_NM",
     "props": {"ITEM_CATEGORY_CD": "category", "GRADE_CD": "grade", "PRICE": "price"}},
    {"match": r"COMN_SALES_TXN$", "entity": "PaymentTransaction", "pk": "PAYMT_TRANSAC_ID",
     "display": "PAYMT_TRANSAC_ID",
     "props": {"GAME_ID": "game_id", "GUID": "guid", "PAYMT_AMT": "amount",
               "PRODUCT_ID": "product_id", "COUNTRY_CD": "country",
               "PAYMT_MARKET_CD": "market", "PAYMT_DTM": "paid_at"}},
    # 매출유저 집계 마스터 (Snowflake 소스) — 기존 T-Box에서 누락됐던 엔티티
    {"match": r"COMN_SALES_USER_MST$", "entity": "PaymentUserSummary", "pk": "GUID",
     "display": "GUID",
     "props": {"GAME_ID": "game_id", "GUID": "guid",
               "ACM_PAYMT_AMT": "lifetime_spend", "ACM_PAYMT_CNT": "pay_count",
               "ACM_REFUND_AMT": "refund_amt", "D30_ACM_PAYMT_AMT": "d30_spend",
               "FIRST_PAYMT_DT": "first_pay_dt", "LAST_PAYMT_DT": "last_pay_dt"}},
    # 재화 변동 로그 (Lakehouse 소스) — 인게임 경제. 기존 T-Box에서 통째로 누락됐던 엔티티
    {"match": r"GOODS_CHANGE_TXN$", "entity": "GoodsChangeLog", "pk": "CUID",
     "display": "CUID",
     "props": {"GAME_ID": "game_id", "CUID": "cuid", "ITEM_CD": "item_cd",
               "CHANGE_DIV_CD": "change_div", "CHANGE_REASON_CD": "reason",
               "ITEM_CNT": "qty", "CHANGE_DTM": "changed_at"}},
]

# 관계 추론 규칙: (관계명, from엔티티, to엔티티, 조인키[from컬럼, to컬럼], 카디널리티)
RELATION_RULES: list[dict] = [
    {"rel": "OWNS", "from": "User", "to": "Character",
     "join": ("GUID", "guid"), "card": "1:N",
     "desc": "유저가 캐릭터를 보유"},
    {"rel": "USES", "from": "User", "to": "Device",
     "join": ("GUID", "guid"), "card": "1:N",
     "desc": "유저가 디바이스로 접속"},
    {"rel": "PAID", "from": "User", "to": "PaymentTransaction",
     "join": ("GUID", "guid"), "card": "1:N",
     "desc": "유저가 결제를 발생"},
    {"rel": "PURCHASED", "from": "PaymentTransaction", "to": "Item",
     "join": ("product_id", "ITEM_CD"), "card": "N:1",
     "desc": "결제가 특정 상품(아이템)을 구매"},
    {"rel": "SUMMARIZED_AS", "from": "User", "to": "PaymentUserSummary",
     "join": ("GUID", "guid"), "card": "1:1",
     "desc": "유저의 결제 집계 요약"},
    {"rel": "LOGGED", "from": "Character", "to": "GoodsChangeLog",
     "join": ("CUID", "cuid"), "card": "1:N",
     "desc": "캐릭터의 재화/아이템 획득·소비 로그"},
    {"rel": "OF_ITEM", "from": "GoodsChangeLog", "to": "Item",
     "join": ("item_cd", "ITEM_CD"), "card": "N:1",
     "desc": "재화 변동 로그가 특정 아이템에 대한 것"},

    # ==== 스마일게이트(카제나) 관계 — GUID/CUID 공유키 기반 ====
    {"rel": "SG_OWNS", "from": "SgUser", "to": "SgCharacter",
     "join": ("GUID", "guid"), "card": "1:N",
     "desc": "[SG] 유저가 캐릭터를 보유"},
    {"rel": "SG_PAID", "from": "SgUser", "to": "SgSales",
     "join": ("GUID", "guid"), "card": "1:N",
     "desc": "[SG] 유저가 결제를 발생"},
    {"rel": "SG_PULLED", "from": "SgUser", "to": "SgGacha",
     "join": ("GUID", "guid"), "card": "1:N",
     "desc": "[SG] 유저가 가챠를 뽑음"},
    {"rel": "SG_CHAR_PULLED", "from": "SgCharacter", "to": "SgGacha",
     "join": ("CUID", "cuid"), "card": "1:N",
     "desc": "[SG] 캐릭터가 가챠를 뽑음"},
    {"rel": "SG_BIZ", "from": "SgUser", "to": "SgBizUser",
     "join": ("GUID", "guid"), "card": "1:1",
     "desc": "[SG] 유저의 사업 지표 내역"},
]


def infer_ontology(metadata: dict) -> dict:
    """메타데이터 → 엔티티/관계 온톨로지 T-Box 초안.

    테이블을 엔티티로 매핑하고, 공유키(GUID/CUID/ITEM_CD 등)를 근거로
    관계를 추론한다. 각 추론에 '근거(evidence)'를 붙여 설명 가능하게 한다.
    """
    tables_by_name = {t["table"]: t for t in metadata["tables"]}
    entities = []
    table_to_entity = {}

    for t in metadata["tables"]:
        for rule in ENTITY_RULES:
            if re.search(rule["match"], t["table"]):
                colnames = {c["name"] for c in t["columns"]}
                props = {dst: src for src, dst in rule["props"].items()
                         if src in colnames}
                entities.append({
                    "entity": rule["entity"],
                    "source_table": t["table"],
                    "pk": rule["pk"],
                    "display": rule["display"],
                    "props": props,
                    "row_count": t["row_count"],
                    "evidence": f"테이블 {t['table']} (PK={rule['pk']}, {t['row_count']}행) "
                                f"→ 엔티티 {rule['entity']}",
                })
                table_to_entity[t["table"]] = rule["entity"]
                break

    have = {e["entity"] for e in entities}
    relations = []
    for r in RELATION_RULES:
        if r["from"] in have and r["to"] in have:
            relations.append({
                "rel": r["rel"], "from": r["from"], "to": r["to"],
                "cardinality": r["card"],
                "join": r["join"],
                "evidence": f"{r['from']}.{r['join'][0]} = {r['to']}.{r['join'][1]} "
                            f"공유키 기반 → {r['rel']} ({r['card']}). {r['desc']}",
            })

    return {"entities": entities, "relations": relations,
            "table_to_entity": table_to_entity}


# ---- 3) 온톨로지 인스턴스 적재용 데이터 로드 ----------------------------
def load_instances(db_path: str, ontology: dict, limit_per: int = 200) -> dict:
    """온톨로지 정의에 따라 소스 DB에서 실제 인스턴스/엣지를 읽어온다.

    OntologyGraph(Kùzu)에 넣을 수 있는 형태로 정규화한다.
    """
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    nodes = {}   # entity -> list[props]
    for e in ontology["entities"]:
        tbl = e["source_table"]
        rows = cur.execute(f'SELECT * FROM "{tbl}" LIMIT {limit_per}').fetchall()
        recs = []
        for row in rows:
            rec = {}
            # pk
            rec[_norm(e["pk"])] = str(row[e["pk"]]) if e["pk"] in row.keys() else None
            # display
            if e["display"] in row.keys():
                rec["_display"] = str(row[e["display"]])
            # props: {별칭(alias): 원본컬럼(source_col)}
            for alias, source_col in e["props"].items():
                if source_col in row.keys():
                    rec[alias] = row[source_col]
            recs.append(rec)
        nodes[e["entity"]] = recs

    con.close()
    return {"nodes": nodes}


def _norm(col: str) -> str:
    return col.lower()


if __name__ == "__main__":
    import json
    import sys
    dbp = sys.argv[1] if len(sys.argv) > 1 else "./megs_source.db"
    md = extract_metadata(dbp)
    onto = infer_ontology(md)
    print(json.dumps({"meta_tables": md["table_count"],
                      "entities": [e["entity"] for e in onto["entities"]],
                      "relations": [r["rel"] for r in onto["relations"]]},
                     ensure_ascii=False, indent=2))
