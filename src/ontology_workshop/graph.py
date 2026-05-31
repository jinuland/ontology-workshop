"""
OntoForge — graph engine
Kùzu(임베디드 property graph)를 단일 진실원천으로 사용.
T-Box(스키마)와 A-Box(인스턴스)를 개념적으로 분리해 관리한다.
"""
from __future__ import annotations
import os
import shutil
from dataclasses import dataclass, field, asdict
from typing import Any

import kuzu


@dataclass
class EntityType:
    """T-Box: 노드 타입 정의"""
    name: str
    properties: dict[str, str] = field(default_factory=dict)  # propname -> kuzu type
    primary_key: str = "name"


@dataclass
class RelationType:
    """T-Box: 관계 타입 정의"""
    name: str
    src: str
    dst: str
    cardinality: str = "N:M"  # 문서용 메타
    properties: dict[str, str] = field(default_factory=dict)


class OntologyGraph:
    """워크샵 동안 점진적으로 진화하는 온톨로지 그래프."""

    KUZU_TYPES = {"STRING", "INT64", "DOUBLE", "BOOLEAN", "DATE", "TIMESTAMP"}

    def __init__(self, db_path: str = "./workshop.kuzu", fresh: bool = False):
        self.db_path = db_path
        if fresh:
            for p in (db_path, db_path + ".wal"):
                if os.path.isdir(p):
                    shutil.rmtree(p, ignore_errors=True)
                elif os.path.exists(p):
                    os.remove(p)
        self.db = kuzu.Database(db_path)
        self.conn = kuzu.Connection(self.db)
        # 메타: 도구가 알고 있는 T-Box (Kùzu 카탈로그 + 우리 메타데이터)
        self.entity_types: dict[str, EntityType] = {}
        self.relation_types: dict[str, RelationType] = {}
        if not fresh:
            self._rehydrate()

    def _rehydrate(self) -> None:
        """기존 Kùzu DB(재시작)에서 T-Box 레지스트리를 카탈로그로 복원.
        서버 재시작 후에도 스키마/인스턴스가 그대로 살아있도록 한다."""
        def _rows(q):
            try:
                r = self.conn.execute(q)
            except Exception:  # noqa: BLE001
                return []
            out = []
            while r.has_next():
                out.append(r.get_next())
            return out

        tables = _rows("CALL show_tables() RETURN *")  # [id, name, type, db, comment]
        for row in tables:
            name, ttype = row[1], row[2]
            if ttype == "NODE":
                cols = _rows(f"CALL table_info('{name}') RETURN *")
                props, pk = {}, "name"
                for c in cols:  # [property id, name, type, default, primary key]
                    cname, ctype, is_pk = c[1], c[2], c[4]
                    if is_pk:
                        pk = cname
                    else:
                        props[cname] = ctype
                self.entity_types[name] = EntityType(name=name, properties=props,
                                                     primary_key=pk)
        for row in tables:
            name, ttype = row[1], row[2]
            if ttype == "REL":
                conn_rows = _rows(f"CALL show_connection('{name}') RETURN *")
                if not conn_rows:
                    continue
                src, dst = conn_rows[0][0], conn_rows[0][1]
                cols = _rows(f"CALL table_info('{name}') RETURN *")
                props = {c[1]: c[2] for c in cols}
                self.relation_types[name] = RelationType(
                    name=name, src=src, dst=dst, properties=props)

    # ---- T-Box 조작 -------------------------------------------------
    def add_entity_type(self, et: EntityType) -> dict:
        if et.name in self.entity_types:
            return {"ok": True, "noop": True, "entity": et.name}
        props = dict(et.properties)
        if et.primary_key not in props:
            props[et.primary_key] = "STRING"
        cols = ", ".join(f"{k} {self._vt(v)}" for k, v in props.items())
        ddl = f"CREATE NODE TABLE {et.name}({cols}, PRIMARY KEY({et.primary_key}))"
        self.conn.execute(ddl)
        self.entity_types[et.name] = et
        return {"ok": True, "ddl": ddl, "entity": et.name}

    def add_relation_type(self, rt: RelationType) -> dict:
        if rt.name in self.relation_types:
            return {"ok": True, "noop": True, "relation": rt.name}
        extra = ""
        if rt.properties:
            extra = ", " + ", ".join(f"{k} {self._vt(v)}" for k, v in rt.properties.items())
        ddl = f"CREATE REL TABLE {rt.name}(FROM {rt.src} TO {rt.dst}{extra})"
        self.conn.execute(ddl)
        self.relation_types[rt.name] = rt
        return {"ok": True, "ddl": ddl, "relation": rt.name}

    # ---- A-Box 조작 -------------------------------------------------
    @staticmethod
    def _param_ref(key: str, kuzu_type: str) -> str:
        # Kùzu는 STRING 파라미터를 DATE/TIMESTAMP로 암시적 캐스트하지 않으므로 명시 캐스트
        if kuzu_type == "DATE":
            return f"date(${key})"
        if kuzu_type == "TIMESTAMP":
            return f"timestamp(${key})"
        return f"${key}"

    def add_instance(self, etype: str, props: dict[str, Any]) -> dict:
        if etype not in self.entity_types:
            return {"ok": False, "error": f"unknown entity type {etype}"}
        et = self.entity_types[etype]
        ptypes = dict(et.properties)
        ptypes.setdefault(et.primary_key, "STRING")
        keys = ", ".join(f"{k}: {self._param_ref(k, ptypes.get(k, 'STRING'))}" for k in props)
        self.conn.execute(f"MERGE (n:{etype} {{{keys}}})", parameters=props)
        return {"ok": True, "etype": etype, "props": props}

    def add_edge(self, rtype: str, src_key: str, dst_key: str,
                 props: dict[str, Any] | None = None) -> dict:
        rt = self.relation_types.get(rtype)
        if not rt:
            return {"ok": False, "error": f"unknown relation type {rtype}"}
        spk = self.entity_types[rt.src].primary_key
        dpk = self.entity_types[rt.dst].primary_key
        props = props or {}
        setclause = ""
        if props:
            ptypes = dict(rt.properties or {})
            setclause = " SET " + ", ".join(
                f"e.{k} = {self._param_ref(k, ptypes.get(k, 'STRING'))}" for k in props)
        cypher = (
            f"MATCH (a:{rt.src} {{{spk}: $src}}), (b:{rt.dst} {{{dpk}: $dst}}) "
            f"MERGE (a)-[e:{rtype}]->(b){setclause}"
        )
        params = {"src": src_key, "dst": dst_key, **props}
        self.conn.execute(cypher, parameters=params)
        return {"ok": True, "rtype": rtype, "src": src_key, "dst": dst_key}

    # ---- 변경/삭제 (M2: 변경 모드) ----------------------------------
    def delete_instance(self, etype: str, key: str) -> dict:
        if etype not in self.entity_types:
            return {"ok": False, "error": f"unknown entity type {etype}"}
        pk = self.entity_types[etype].primary_key
        self.conn.execute(
            f"MATCH (n:{etype} {{{pk}: $k}}) DETACH DELETE n",
            parameters={"k": key})
        return {"ok": True, "deleted": f"{etype}:{key}"}

    def delete_edge(self, rtype: str, src_key: str, dst_key: str) -> dict:
        rt = self.relation_types.get(rtype)
        if not rt:
            return {"ok": False, "error": f"unknown relation type {rtype}"}
        spk = self.entity_types[rt.src].primary_key
        dpk = self.entity_types[rt.dst].primary_key
        self.conn.execute(
            f"MATCH (a:{rt.src} {{{spk}: $s}})-[e:{rtype}]->(b:{rt.dst} {{{dpk}: $d}}) "
            f"DELETE e", parameters={"s": src_key, "d": dst_key})
        return {"ok": True, "deleted": f"{rtype}:{src_key}->{dst_key}"}

    def drop_relation_type(self, name: str) -> dict:
        if name not in self.relation_types:
            return {"ok": False, "error": f"unknown relation type {name}"}
        self.conn.execute(f"DROP TABLE {name}")
        self.relation_types.pop(name, None)
        return {"ok": True, "dropped": name}

    def drop_entity_type(self, name: str) -> dict:
        if name not in self.entity_types:
            return {"ok": False, "error": f"unknown entity type {name}"}
        # 의존 관계 테이블 먼저 제거
        deps = [r for r, rt in self.relation_types.items()
                if rt.src == name or rt.dst == name]
        for r in deps:
            self.drop_relation_type(r)
        self.conn.execute(f"DROP TABLE {name}")
        self.entity_types.pop(name, None)
        return {"ok": True, "dropped": name, "dropped_relations": deps}

    def reset(self) -> dict:
        """백지 시작: 모든 관계·엔티티 테이블 제거."""
        for r in list(self.relation_types):
            self.conn.execute(f"DROP TABLE {r}")
        for e in list(self.entity_types):
            self.conn.execute(f"DROP TABLE {e}")
        self.relation_types.clear()
        self.entity_types.clear()
        return {"ok": True, "reset": True}

    # ---- 질의 -------------------------------------------------------
    def query(self, cypher: str, parameters: dict | None = None) -> dict:
        try:
            res = self.conn.execute(cypher, parameters=parameters or {})
            cols = res.get_column_names()
            rows = []
            while res.has_next():
                rows.append(res.get_next())
            return {"ok": True, "columns": cols, "rows": rows, "count": len(rows)}
        except Exception as e:  # noqa: BLE001 - surface to UI
            return {"ok": False, "error": str(e), "cypher": cypher}

    # ---- 시각화용 스냅샷 -------------------------------------------
    def snapshot(self) -> dict:
        """현재 A-Box 전체를 Cytoscape elements 형태로 반환."""
        nodes, edges = [], []
        for etype, et in self.entity_types.items():
            r = self.query(f"MATCH (n:{etype}) RETURN n")
            for row in r.get("rows", []):
                n = row[0]
                pk = n.get(et.primary_key)
                nid = f"{etype}:{pk}"
                disp = n.get("title") or n.get("name") or pk
                nodes.append({"data": {"id": nid, "label": str(disp),
                                       "etype": etype, "props": _clean(n)}})
        for rtype, rt in self.relation_types.items():
            spk = self.entity_types[rt.src].primary_key
            dpk = self.entity_types[rt.dst].primary_key
            r = self.query(
                f"MATCH (a:{rt.src})-[e:{rtype}]->(b:{rt.dst}) "
                f"RETURN a.{spk}, b.{dpk}, e"
            )
            for row in r.get("rows", []):
                s, d, e = row[0], row[1], row[2]
                edges.append({"data": {
                    "id": f"{rtype}:{s}->{d}",
                    "source": f"{rt.src}:{s}", "target": f"{rt.dst}:{d}",
                    "label": rtype, "props": _clean(e or {}),
                }})
        return {"nodes": nodes, "edges": edges}

    def tbox(self) -> dict:
        """스키마(T-Box)를 시각화/문서용으로 반환."""
        return {
            "entities": {k: asdict(v) for k, v in self.entity_types.items()},
            "relations": {k: asdict(v) for k, v in self.relation_types.items()},
        }

    def _vt(self, t: str) -> str:
        t = t.upper()
        return t if t in self.KUZU_TYPES else "STRING"


def _clean(d: dict) -> dict:
    """Kùzu 내부 키(_id, _label 등) 제거."""
    return {k: v for k, v in d.items() if not k.startswith("_")}
