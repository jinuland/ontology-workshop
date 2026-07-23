"""openCypher 파서: 온톨로지 그래프 질의(Cypher) → QuerySpec(논리 질의).

이 데모의 해석 계층은 **openCypher**다. 자연어를 먼저 Cypher(소스 독립적 온톨로지 언어)로
해석하고, 그 Cypher 를 파싱해 QuerySpec 으로 만든 뒤, planner 가 시맨틱 레이어로 SQL 로
컴파일한다. 즉:  자연어 → openCypher → (파싱) → QuerySpec → dialect SQL → 실행.

지원 문법 (데모 범위, 실제로 파싱한다 — 하드코딩 아님):
  MATCH (a:User)-[:PAID]->(b:PaymentTransaction)
  WHERE a.game_id = 'STOVE_CHAOSZERO' AND b.amount > 1000
  RETURN a.user_type AS 유저유형, avg(b.amount) AS 평균결제액
  ORDER BY 평균결제액 DESC
  LIMIT 10

- 노드: (변수:엔티티)  · 관계: -[:REL]->  또는 <-[:REL]-  (방향 무시, 온톨로지 관계로 해석)
- RETURN: 프로퍼티(a.field) / 집계(avg|sum|count|count_distinct(a.field)) / count(a)
- 별칭(AS), WHERE(AND, =/>/</>=/<=/!=), ORDER BY(ASC/DESC), LIMIT
"""
from __future__ import annotations
import re


class CypherError(ValueError):
    pass


# (변수:라벨)  — 라벨 필수
_NODE = re.compile(r"\(\s*([A-Za-z_]\w*)\s*:\s*([A-Za-z_]\w*)\s*\)")
# 관계 세그먼트:  -[:REL]->  /  <-[:REL]-  /  -[:REL]-
_REL = re.compile(r"(<)?-\[\s*:?\s*([A-Za-z_]\w*)\s*\]-(>)?")
_AGG = re.compile(r"^(avg|sum|count|count_distinct|min|max)\s*\(\s*(.*?)\s*\)$", re.I)
_PROP = re.compile(r"^([A-Za-z_]\w*)\.([A-Za-z_]\w*)$")


def parse(cypher: str) -> dict:
    """openCypher 문자열 → QuerySpec dict. 파싱 실패 시 CypherError."""
    text = " ".join(cypher.strip().split())          # 개행/다중공백 정규화
    clauses = _split_clauses(text)
    if "MATCH" not in clauses:
        raise CypherError("MATCH 절이 필요합니다.")

    var2ent, joins = _parse_match(clauses["MATCH"])
    filters = _parse_where(clauses.get("WHERE", ""), var2ent)
    select, measures, aliases = _parse_return(clauses["RETURN"], var2ent)
    group_by = _derive_group_by(select)
    order_by = _parse_order(clauses.get("ORDER BY", ""), aliases)
    limit = _parse_limit(clauses.get("LIMIT", ""))

    spec = {}
    if select:
        spec["select"] = select
    if measures:
        spec["measures"] = measures
    if filters:
        spec["filters"] = filters
    if group_by:
        spec["group_by"] = group_by
    if joins:
        spec["joins"] = joins
    if order_by:
        spec["order_by"] = order_by
    if limit is not None:
        spec["limit"] = limit
    return spec


# ---- 절 분리 -----------------------------------------------------------
_CLAUSE_KW = ["MATCH", "WHERE", "RETURN", "ORDER BY", "LIMIT"]


def _string_spans(text: str) -> list[tuple[int, int]]:
    """따옴표('...' 또는 "...")로 감싼 문자열 리터럴 구간 [start,end) 목록."""
    spans = []
    for m in re.finditer(r"'[^']*'|\"[^\"]*\"", text):
        spans.append((m.start(), m.end()))
    return spans


def _split_clauses(text: str) -> dict:
    # 키워드 위치를 대소문자 무시로 찾아 절 경계를 만든다.
    # 단, 문자열 리터럴('RETURN' 같은 값) 안의 키워드는 절 경계로 쓰지 않는다.
    spans = _string_spans(text)

    def in_string(pos):
        return any(a <= pos < b for a, b in spans)

    marks = []
    for kw in _CLAUSE_KW:
        for m in re.finditer(r"\b" + kw.replace(" ", r"\s+") + r"\b", text, re.I):
            if in_string(m.start()):
                continue  # 값 안의 키워드 무시 (예: WHERE x = 'RETURN')
            marks.append((m.start(), m.end(), kw))
    marks.sort()
    clauses = {}
    for i, (s, e, kw) in enumerate(marks):
        nxt = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        clauses[kw] = text[e:nxt].strip()
    return clauses


# ---- MATCH: 노드·관계 경로 --------------------------------------------
def _parse_match(match_txt: str):
    """(a:User)-[:PAID]->(b:Payment) → var2ent={a:User,b:Payment}, joins=[{rel:PAID}]."""
    var2ent = {}
    for m in _NODE.finditer(match_txt):
        var2ent[m.group(1)] = m.group(2)
    if not var2ent:
        raise CypherError("MATCH 에서 노드((변수:엔티티))를 찾지 못했습니다.")
    joins = []
    for m in _REL.finditer(match_txt):
        joins.append({"rel": m.group(2)})
    return var2ent, joins


# ---- WHERE -------------------------------------------------------------
_COND = re.compile(r"([A-Za-z_]\w*)\.([A-Za-z_]\w*)\s*(=|!=|<>|>=|<=|>|<)\s*(.+)")


def _parse_where(where_txt: str, var2ent: dict) -> list:
    if not where_txt:
        return []
    out = []
    for part in re.split(r"\s+AND\s+", where_txt, flags=re.I):
        part = part.strip()
        if not part:
            continue
        m = _COND.match(part)
        if not m:
            raise CypherError(f"WHERE 조건을 해석할 수 없습니다: {part!r}")
        var, field, op, val = m.groups()
        ent = var2ent.get(var)
        if not ent:
            raise CypherError(f"WHERE 의 변수 {var} 가 MATCH 에 없습니다.")
        op = "!=" if op == "<>" else op
        out.append({"entity": ent, "field": field, "op": op,
                    "value": _lit(val.strip())})
    return out


def _lit(v: str):
    if (v[:1] == "'" and v[-1:] == "'") or (v[:1] == '"' and v[-1:] == '"'):
        return v[1:-1]
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


# ---- RETURN ------------------------------------------------------------
def _parse_return(ret_txt: str, var2ent: dict):
    if not ret_txt:
        raise CypherError("RETURN 절이 필요합니다.")
    select, measures, aliases = [], [], []
    for item in _split_commas(ret_txt):
        expr, alias = _split_alias(item)
        agg = _AGG.match(expr)
        if agg:
            fn, arg = agg.group(1).lower(), agg.group(2).strip()
            fn = "count_distinct" if fn == "count_distinct" else fn
            if arg == "*" or _PROP.match(arg) is None:
                # count(a) / count(*) / count_distinct(a) → 엔티티 개수. 첫 변수 기준.
                # fn 보존: count_distinct(c) 는 고유 엔티티 수(PK distinct)로 처리.
                ent = _resolve_entity_only(arg, var2ent)
                measures.append({"agg": fn, "entity": ent, "field": "pk",
                                 "as": alias or fn})
            else:
                pm = _PROP.match(arg)
                var, field = pm.group(1), pm.group(2)
                ent = _need(var2ent, var)
                measures.append({"agg": fn, "entity": ent, "field": field,
                                 "as": alias or fn})
            aliases.append(alias or fn)
        else:
            pm = _PROP.match(expr)
            if not pm:
                raise CypherError(f"RETURN 항목을 해석할 수 없습니다: {item!r}")
            var, field = pm.group(1), pm.group(2)
            ent = _need(var2ent, var)
            al = alias or field
            select.append({"entity": ent, "field": field, "as": al})
            aliases.append(al)
    return select, measures, aliases


def _resolve_entity_only(arg: str, var2ent: dict) -> str:
    arg = arg.strip()
    if arg in var2ent:
        return var2ent[arg]
    # count(*) → 첫 엔티티
    return next(iter(var2ent.values()))


def _need(var2ent: dict, var: str) -> str:
    if var not in var2ent:
        raise CypherError(f"변수 {var} 가 MATCH 에 정의되지 않았습니다.")
    return var2ent[var]


def _derive_group_by(select: list) -> list:
    # RETURN 의 비집계 프로퍼티는 자동으로 group_by 가 된다(Cypher 집계 의미론).
    return [{"entity": s["entity"], "field": s["field"], "as": s.get("as", s["field"])}
            for s in select]


def _parse_order(order_txt: str, aliases: list) -> list:
    if not order_txt:
        return []
    out = []
    for item in _split_commas(order_txt):
        toks = item.split()
        key = toks[0]
        # a.field 형태면 별칭만 취함(마지막 조각)
        if "." in key:
            key = key.split(".")[-1]
        direction = "desc"
        if len(toks) > 1 and toks[1].lower() in ("asc", "desc"):
            direction = toks[1].lower()
        out.append({"key": key, "dir": direction})
    return out


def _parse_limit(limit_txt: str):
    if not limit_txt:
        return None
    m = re.search(r"\d+", limit_txt)
    return int(m.group()) if m else None


# ---- 유틸 --------------------------------------------------------------
def _split_commas(s: str) -> list:
    return [p.strip() for p in s.split(",") if p.strip()]


def _split_alias(item: str):
    m = re.split(r"\s+AS\s+", item, flags=re.I)
    if len(m) == 2:
        return m[0].strip(), m[1].strip()
    return item.strip(), None
