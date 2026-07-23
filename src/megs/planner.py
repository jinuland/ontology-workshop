"""연합 질의 플래너: QuerySpec → 소스분할 → 전략판정 → dialect SQL → 실행·병합.

이것이 시스템의 '뇌'다. 자연어를 QuerySpec(논리 질의, 소스 무관)으로 해석한 뒤:
  ① 관련 엔티티가 어느 소스에 있는지 해석 (시맨틱 레이어 매핑 사용)
  ② 조인 경로의 소스 교차 여부로 전략 판정 (pushdown / client_side / blocked)
  ③ 전략별 실행:
     - pushdown    : 단일 소스에 JOIN 포함 SQL 하나
     - client_side : 소스별 SQL 개별 실행 → 조인키로 메모리 병합 → 집계
     - blocked     : 실행하지 않고 정직하게 불가 선언 + 대안 제시
  ④ 트레이스(어느 소스·어떤 전략·왜) 반환

하드코딩 SQL 없음 — SQL 은 매핑에서 생성한다.
설계: docs/megs/FEDERATED_SEMANTIC_LAYER.md  (§4 플래너)
"""
from __future__ import annotations
from collections import defaultdict
from typing import Any

from . import sources as S
from .connectors import SourceConnector, ConnectorError


# ======================================================================
#  QuerySpec — 논리 질의 표현 (소스에 독립)
# ======================================================================
# {
#   "select":   [{"entity","field"}],              # 그룹/표시 차원
#   "measures": [{"agg","entity","field","as"}],   # 집계 (agg: sum/avg/count/count_distinct)
#   "filters":  [{"entity","field","op","value"}], # op: = / > / < / >= / <= / !=
#   "group_by": [{"entity","field"}],
#   "order_by": [{"key","dir"}],                    # key=별칭/필드, dir=desc/asc
#   "limit":    int,
#   "joins":    [{"rel"}]                           # 사용할 관계(플래너가 경로 확정)
# }


def _entity_map(semantic_layer: dict) -> dict:
    return (semantic_layer or {}).get("entities", {})


def _relation_list(semantic_layer: dict) -> list:
    return (semantic_layer or {}).get("relations", [])


def _col(entmap: dict, entity: str, field: str) -> str:
    """엔티티.필드(별칭) → 원본 컬럼명. 별칭이 없으면 field 를 대문자 컬럼으로 가정."""
    m = entmap.get(entity, {})
    cols = m.get("columns", {})          # {alias: SOURCE_COL}
    if field in cols:
        return cols[field]
    if field == "pk" or field == m.get("pk", "").lower():
        return m.get("pk", field)
    # 별칭 미정의 → field 를 그대로(대문자) 컬럼으로
    return field.upper()


def _table(entmap: dict, entity: str) -> str:
    return entmap.get(entity, {}).get("table", entity)


def _src(entmap: dict, entity: str) -> str:
    # 매핑에 박제된 source 를 우선 신뢰 (ETL 로 소스가 바뀌면 여기 반영됨).
    # 매핑에 없을 때만 레지스트리 기본값으로 폴백.
    m = entmap.get(entity, {})
    if m.get("source"):
        return m["source"]
    return S.source_of_entity(entity, m.get("table"))


# ======================================================================
#  전략 판정
# ======================================================================
def plan_strategy(spec: dict, semantic_layer: dict) -> dict:
    """QuerySpec 에 등장하는 엔티티들의 소스를 모으고, 조인 교차로 전략을 판정한다."""
    entmap = _entity_map(semantic_layer)
    entities = list(_spec_entities(spec))
    # 조인에 등장하는 엔티티도 포함 (RETURN 에 안 나와도 병합엔 필요)
    for j in spec.get("joins", []):
        rel = _find_relation(semantic_layer, j.get("rel"))
        if rel:
            for e in (rel["from"], rel["to"]):
                if e not in entities:
                    entities.append(e)
    ent_src = {e: _src(entmap, e) for e in entities}
    used_sources = sorted(set(ent_src.values()))

    # 관계별 소스쌍 → 전략
    join_plans = []
    overall = "pushdown"
    for j in spec.get("joins", []):
        rel = _find_relation(semantic_layer, j.get("rel"))
        if not rel:
            continue
        sa, sb = _src(entmap, rel["from"]), _src(entmap, rel["to"])
        strat = S.join_strategy(sa, sb)
        join_plans.append({
            "rel": rel["rel"], "from": rel["from"], "to": rel["to"],
            "from_source": sa, "to_source": sb, "strategy": strat,
            "reason": S.strategy_reason(strat, sa, sb),
            "join": rel.get("join"),
        })
        overall = _escalate(overall, strat)

    # 조인이 없어도 여러 소스가 섞여 있으면(멀티 엔티티) 최소 client_side
    if not join_plans and len(used_sources) > 1:
        overall = "client_side"

    return {"entity_source": ent_src, "used_sources": used_sources,
            "joins": join_plans, "strategy": overall}


_RANK = {"pushdown": 0, "client_side": 1, "blocked": 2}


def _escalate(a: str, b: str) -> str:
    """전략 심각도 상향: blocked > client_side > pushdown."""
    return a if _RANK[a] >= _RANK[b] else b


def _spec_entities(spec: dict) -> list[str]:
    seen = []
    for part in ("select", "measures", "filters", "group_by"):
        for it in spec.get(part, []):
            e = it.get("entity")
            if e and e not in seen:
                seen.append(e)
    for j in spec.get("joins", []):
        pass
    return seen


def _find_relation(semantic_layer: dict, rel_name: str) -> dict | None:
    for r in _relation_list(semantic_layer):
        if r.get("rel") == rel_name:
            return r
    return None


# ======================================================================
#  SQL 생성 (dialect 인지) — 매핑에서 생성, 하드코딩 없음
# ======================================================================
def _agg_expr(agg: str, colref: str) -> str:
    a = agg.lower()
    if a == "count":
        return "COUNT(*)"
    if a == "count_distinct":
        return f"COUNT(DISTINCT {colref})"
    return f"{a.upper()}({colref})"


def _quote_val(v: Any) -> str:
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def build_single_source_sql(spec: dict, semantic_layer: dict,
                            only_entities: list[str] | None = None,
                            dialect: str = "sqlite") -> str:
    """단일 소스용 SELECT 생성. only_entities 지정 시 그 엔티티들만(같은 테이블/조인).

    pushdown: 같은 소스의 여러 엔티티를 관계 조인키로 JOIN.
    client_side 분할 실행: 소스별로 필요한 컬럼만 뽑는 부분 쿼리.
    """
    entmap = _entity_map(semantic_layer)
    ents = only_entities if only_entities is not None else _spec_entities(spec)
    # 기준 엔티티 = 첫 엔티티. FROM 은 그 테이블.
    base = ents[0]
    base_tbl = _table(entmap, base)
    alias_of = {e: chr(ord('a') + i) for i, e in enumerate(ents)}

    sel_parts, group_parts = [], []
    for it in spec.get("select", []):
        if it["entity"] in ents:
            ta = alias_of[it["entity"]]
            c = _col(entmap, it["entity"], it["field"])
            sel_parts.append(f'{ta}."{c}" AS {it.get("as", it["field"])}')
            group_parts.append(f'{ta}."{c}"')
    for m in spec.get("measures", []):
        if m["entity"] in ents:
            ta = alias_of[m["entity"]]
            c = _col(entmap, m["entity"], m["field"])
            colref = ta + '."' + c + '"'
            sel_parts.append(f'{_agg_expr(m["agg"], colref)} AS {m.get("as","val")}')
    if not sel_parts:
        # 부분 쿼리(병합용): pk + 필요한 원본 컬럼 전부
        ta = alias_of[base]
        pk = entmap.get(base, {}).get("pk", "")
        sel_parts.append(f'{ta}.*')

    frm = f'"{base_tbl}" {alias_of[base]}'
    # 같은 소스 내 조인 (pushdown 경로)
    joined = {base}
    for j in spec.get("joins", []):
        rel = _find_relation(semantic_layer, j.get("rel"))
        if not rel:
            continue
        f_e, t_e = rel["from"], rel["to"]
        if f_e in ents and t_e in ents and (f_e in joined) ^ (t_e in joined):
            new_e = t_e if f_e in joined else f_e
            known_e = f_e if f_e in joined else t_e
            jk_from, jk_to = rel["join"]         # (from_col_or_alias, to_col_or_alias)
            fc = _col(entmap, f_e, jk_from) if not jk_from.isupper() else jk_from
            tc = _col(entmap, t_e, jk_to) if not jk_to.isupper() else jk_to
            frm += (f' JOIN "{_table(entmap,new_e)}" {alias_of[new_e]} ON '
                    f'{alias_of[f_e]}."{fc}" = {alias_of[t_e]}."{tc}"')
            joined.add(new_e)

    where = []
    for f in spec.get("filters", []):
        if f["entity"] in ents:
            ta = alias_of[f["entity"]]
            c = _col(entmap, f["entity"], f["field"])
            where.append(f'{ta}."{c}" {f.get("op","=")} {_quote_val(f["value"])}')

    sql = f'SELECT {", ".join(sel_parts)}\nFROM {frm}'
    if where:
        sql += "\nWHERE " + " AND ".join(where)
    if group_parts and spec.get("measures"):
        sql += "\nGROUP BY " + ", ".join(group_parts)
    for o in spec.get("order_by", []):
        sql += f'\nORDER BY {o["key"]} {o.get("dir","DESC").upper()}'
    if spec.get("limit"):
        sql += f'\nLIMIT {int(spec["limit"])}'
    return sql


# ======================================================================
#  실행
# ======================================================================
def execute(spec: dict, semantic_layer: dict,
            connectors: dict[str, SourceConnector]) -> dict:
    """QuerySpec 실행. 전략에 따라 pushdown / client_side / blocked 처리."""
    plan = plan_strategy(spec, semantic_layer)
    strat = plan["strategy"]
    entmap = _entity_map(semantic_layer)

    if strat == "blocked":
        blocked = [j for j in plan["joins"] if j["strategy"] == "blocked"]
        alt = _blocked_alternative(spec, semantic_layer, connectors, blocked)
        return {"ok": False, "strategy": "blocked", "plan": plan,
                "error": "이종 소스 간 직접 조인이 정책상 차단되어 실행하지 않습니다.",
                "blocked_joins": blocked, "alternative": alt}

    if strat == "pushdown":
        src = plan["used_sources"][0]
        conn = connectors[src]
        sql = build_single_source_sql(spec, semantic_layer, dialect=conn.dialect)
        try:
            res = conn.run_query(sql)
        except ConnectorError as e:
            return {"ok": False, "strategy": "pushdown", "plan": plan,
                    "error": str(e), "sqls": [{"source": src, "sql": sql}]}
        return {"ok": True, "strategy": "pushdown", "plan": plan,
                "sqls": [{"source": src, "dialect": conn.dialect, "sql": sql}],
                "columns": res["columns"], "rows": res["rows"], "count": res["count"]}

    # client_side: 소스별 부분 쿼리 → 병합 → 집계
    return _execute_client_side(spec, semantic_layer, connectors, plan)


def _execute_client_side(spec, semantic_layer, connectors, plan) -> dict:
    """교차 소스: 각 소스에서 부분 데이터를 뽑아 조인키로 메모리 병합 후 집계."""
    entmap = _entity_map(semantic_layer)
    ent_src = plan["entity_source"]
    entities = list(ent_src.keys())

    # 소스별로 그 소스 엔티티들의 부분 쿼리(필요 컬럼 전체) 실행
    by_source: dict[str, list[str]] = defaultdict(list)
    for e in entities:
        by_source[ent_src[e]].append(e)

    sqls, frames = [], {}          # frames[entity] = {"cols":[], "rows":[]}
    for src, ents in by_source.items():
        conn = connectors[src]
        for e in ents:
            partial = _partial_spec(spec, e)
            sql = build_single_source_sql(partial, semantic_layer,
                                          only_entities=[e], dialect=conn.dialect)
            try:
                res = conn.run_query(sql)
            except ConnectorError as ex:
                return {"ok": False, "strategy": "client_side", "plan": plan,
                        "error": str(ex), "sqls": sqls + [{"source": src, "sql": sql}]}
            sqls.append({"source": src, "dialect": conn.dialect, "sql": sql})
            frames[e] = {"cols": res["columns"], "rows": res["rows"]}

    merged = _merge_frames(spec, semantic_layer, plan, frames)
    if merged.get("error"):
        return {"ok": False, "strategy": "client_side", "plan": plan,
                "error": merged["error"], "sqls": sqls}
    return {"ok": True, "strategy": "client_side", "plan": plan, "sqls": sqls,
            "columns": merged["columns"], "rows": merged["rows"],
            "count": len(merged["rows"]),
            "merge_note": merged.get("note", "")}


def _partial_spec(spec: dict, entity: str) -> dict:
    """client_side 분할: 부분 쿼리는 raw 데이터를 통째로 가져온다.

    필터/집계는 병합 후 파이썬에서 일괄 적용한다(다단계 조인·필터 전파를 위해).
    단, 단일 소스에 안전히 pushdown 가능한 등식 필터는 부분 쿼리에 넣어 데이터량을 줄인다.
    """
    return {
        "filters": [f for f in spec.get("filters", []) if f.get("entity") == entity],
    }


def _merge_frames(spec, semantic_layer, plan, frames) -> dict:
    """N-프레임을 조인 체인으로 병합 → 필터 적용 → group_by/measures 집계.

    레코드(dict) 기반: 각 병합 행을 {entity: {alias: value}} 로 표현한다.
    2엔티티 단일 조인부터 3엔티티+ 다단계 조인까지 동일하게 처리한다.
    """
    entmap = _entity_map(semantic_layer)
    joins = plan["joins"]
    if not joins:
        return {"error": "병합할 조인 관계가 없습니다."}

    # 각 프레임을 엔티티별 레코드 리스트로: [{alias: value, ...}, ...]
    def frame_records(entity):
        fr = frames.get(entity)
        if not fr:
            return None
        m = entmap.get(entity, {})
        cols = fr["cols"]
        alias_by_col = {v: k for k, v in m.get("columns", {}).items()}  # SRC_COL -> alias
        pk_col = m.get("pk", "")
        recs = []
        for row in fr["rows"]:
            rec = {}
            for i, c in enumerate(cols):
                # alias 로도, 원본 컬럼명(소문자)로도 접근 가능하게 저장
                if c in alias_by_col:
                    rec[alias_by_col[c]] = row[i]
                rec["__" + c.lower()] = row[i]       # 원본 컬럼(조인키용)
            recs.append(rec)
        return recs

    # 조인 체인 순서대로 병합. 시작 = 첫 조인의 from 엔티티.
    joined_entities = set()
    merged = None  # list[{entity: rec}]

    def get_join_val(rec_for_entity, entity, key):
        """조인키 값 조회. key 가 대문자면 원본컬럼, 소문자면 alias."""
        r = rec_for_entity
        if key.isupper():
            v = r.get("__" + key.lower())
        else:
            v = r.get(key)
            if v is None:
                v = r.get("__" + key.lower())
        return v

    for j in joins:
        f_e, t_e = j["from"], j["to"]
        jk_from, jk_to = j["join"]
        f_recs = frame_records(f_e)
        t_recs = frame_records(t_e)
        if f_recs is None or t_recs is None:
            return {"error": f"병합 데이터 부족 ({f_e} 또는 {t_e})."}

        # to 엔티티를 조인키로 인덱싱
        t_idx: dict[Any, list] = defaultdict(list)
        for tr in t_recs:
            t_idx[get_join_val(tr, t_e, jk_to)].append(tr)

        if merged is None:
            # 첫 조인: from × to
            merged = []
            for fr in f_recs:
                for tr in t_idx.get(get_join_val(fr, f_e, jk_from), []):
                    merged.append({f_e: fr, t_e: tr})
            joined_entities = {f_e, t_e}
        else:
            # 이후 조인: 이미 병합된 행에 새 엔티티 붙이기
            known = f_e if f_e in joined_entities else t_e
            new = t_e if f_e in joined_entities else f_e
            # known 쪽 조인키 / new 쪽 조인키
            known_key = jk_from if known == f_e else jk_to
            new_key = jk_to if new == t_e else jk_from
            new_recs = frame_records(new)
            new_idx: dict[Any, list] = defaultdict(list)
            for nr in new_recs:
                new_idx[get_join_val(nr, new, new_key)].append(nr)
            nxt = []
            for row in merged:
                kv = get_join_val(row[known], known, known_key)
                for nr in new_idx.get(kv, []):
                    combined = dict(row)
                    combined[new] = nr
                    nxt.append(combined)
            merged = nxt
            joined_entities.add(new)

    if merged is None:
        return {"error": "조인 결과가 없습니다."}

    # ---- 필터 적용 (병합 후 일괄 — 어느 소스 필터든 여기서 전파됨) ----
    def rec_val(row, entity, field):
        r = row.get(entity, {})
        if field in r:
            return r[field]
        return r.get("__" + field.lower())

    def pass_filters(row):
        for f in spec.get("filters", []):
            e, fld, op, target = f["entity"], f["field"], f.get("op", "="), f["value"]
            v = rec_val(row, e, fld)
            if v is None:
                return False
            if not _cmp(v, op, target):
                return False
        return True

    merged = [r for r in merged if pass_filters(r)]

    # ---- group_by / measures 집계 ----
    gb = spec.get("group_by", [])
    ms = spec.get("measures", [])
    if not ms:
        return {"error": "client_side 병합은 집계(measure)가 필요합니다."}

    buckets: dict[tuple, list] = defaultdict(list)
    for row in merged:
        key = tuple(rec_val(row, g["entity"], g["field"]) for g in gb)
        buckets[key].append(row)

    out_cols = [g.get("as", g["field"]) for g in gb] + [m.get("as", "val") for m in ms]
    out_rows = []
    for key, rows in buckets.items():
        out = list(key)
        for m in ms:
            agg = m["agg"].lower()
            if agg == "count":
                out.append(len(rows))
            elif agg == "count_distinct":
                # 대상 엔티티의 PK 기준 distinct (없으면 field 기준)
                pkf = entmap.get(m["entity"], {}).get("pk", "")
                seen = {rec_val(r, m["entity"], pkf) if pkf else rec_val(r, m["entity"], m["field"])
                        for r in rows}
                out.append(len(seen))
            else:
                vals = [rec_val(r, m["entity"], m["field"]) for r in rows]
                vals = [v for v in vals if isinstance(v, (int, float))]
                if agg == "sum":
                    out.append(sum(vals))
                elif agg == "avg":
                    out.append(round(sum(vals) / len(vals)) if vals else None)
                else:
                    out.append(sum(vals))
        out_rows.append(out)

    for o in spec.get("order_by", []):
        if o["key"] in out_cols:
            ci = out_cols.index(o["key"])
            out_rows.sort(key=lambda r: (r[ci] is None, r[ci]),
                          reverse=o.get("dir", "desc").lower() == "desc")
    if spec.get("limit"):
        out_rows = out_rows[:int(spec["limit"])]

    # 병합 설명(체인 전체)
    src = plan.get("entity_source", {})
    seg = []
    for j in joins:
        la = S.SOURCES.get(src.get(j["from"]), {}).get("label", src.get(j["from"]))
        lb = S.SOURCES.get(src.get(j["to"]), {}).get("label", src.get(j["to"]))
        seg.append(f"{j['from']}({la})⨝{j['to']}({lb})")
    note = " → ".join(seg) + " 를 조인키로 클라이언트 병합했습니다 (pushdown 불가 — 이종 소스)."
    return {"columns": out_cols, "rows": out_rows, "note": note}


def _cmp(v, op, target):
    """필터 비교. 숫자 비교 시 타입 정규화."""
    try:
        if isinstance(v, (int, float)) and not isinstance(target, (int, float)):
            target = type(v)(target)
    except (ValueError, TypeError):
        pass
    if op == "=":
        return str(v) == str(target)
    if op == "!=":
        return str(v) != str(target)
    try:
        if op == ">":
            return v > target
        if op == "<":
            return v < target
        if op == ">=":
            return v >= target
        if op == "<=":
            return v <= target
    except TypeError:
        return False
    return False


def _ci(cols: list[str], name: str) -> int:
    """대소문자 무시 컬럼 인덱스."""
    if name in cols:
        return cols.index(name)
    low = [c.lower() for c in cols]
    return low.index(name.lower()) if name.lower() in low else -1


def _blocked_alternative(spec, semantic_layer, connectors, blocked) -> dict:
    """blocked 일 때, 각 소스에서 개별 집계라도 보여줄 수 있으면 제시."""
    entmap = _entity_map(semantic_layer)
    tips = []
    for j in blocked:
        la = S.SOURCES[j["from_source"]]["label"]
        lb = S.SOURCES[j["to_source"]]["label"]
        tips.append(f"• {la} 와 {lb} 각각에서 개별 집계 후 공통키로 수동 대조")
    tips.append("• 연합 쿼리 엔진(Trino / Athena Federated Query)을 두 소스에 연결")
    tips.append("• 한 소스로 데이터를 사전 복제(ETL)한 뒤 동일 소스 pushdown")
    return {"suggestions": tips}
