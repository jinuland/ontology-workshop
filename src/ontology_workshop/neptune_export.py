"""합의된 온톨로지를 Neptune으로 승격하기 위한 익스포트.
①openCypher CREATE 스크립트  ②Neptune Bulk Loader CSV (노드/엣지)
주의: 로컬 openCypher가 Neptune에서 100% 동작을 보장하지는 않는다(PRD §6.4)."""
from __future__ import annotations
import csv
import os
from .graph import OntologyGraph


def _m(name, schema_map):
    """schema_map(한글 식별자→영문)이 있으면 변환, 없으면 원본. 개발자 적재용 산출물에 사용."""
    return schema_map.get(name, name) if schema_map else name


def export_opencypher(g: OntologyGraph, path: str,
                      schema_map: dict | None = None) -> str:
    snap = g.snapshot()
    lines = []
    for n in snap["nodes"]:
        d = n["data"]
        props = {"_etype": _m(d["etype"], schema_map),
                 **{_m(k, schema_map): v for k, v in d["props"].items()}}
        kv = ", ".join(f"{k}: {_lit(v)}" for k, v in props.items())
        lines.append(f"CREATE (`{d['id']}`:{_m(d['etype'], schema_map)} {{{kv}}})")
    for e in snap["edges"]:
        d = e["data"]
        eprops = {_m(k, schema_map): v for k, v in d["props"].items()}
        kv = ", ".join(f"{k}: {_lit(v)}" for k, v in eprops.items())
        propblock = f" {{{kv}}}" if kv else ""
        lines.append(
            f"MATCH (a {{`~id`: '{d['source']}'}}), (b {{`~id`: '{d['target']}'}}) "
            f"CREATE (a)-[:{_m(d['label'], schema_map)}{propblock}]->(b)"
        )
    text = ";\n".join(lines) + ";\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def export_bulk_csv(g: OntologyGraph, outdir: str,
                    schema_map: dict | None = None) -> dict:
    """Neptune Gremlin/openCypher bulk loader 포맷 CSV."""
    os.makedirs(outdir, exist_ok=True)
    snap = g.snapshot()
    nodes_path = os.path.join(outdir, "nodes.csv")
    edges_path = os.path.join(outdir, "edges.csv")

    with open(nodes_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["~id", "~label", "name:String", "props:String"])
        for n in snap["nodes"]:
            d = n["data"]
            props = {_m(k, schema_map): v for k, v in d["props"].items()}
            w.writerow([d["id"], _m(d["etype"], schema_map), d["label"], str(props)])

    with open(edges_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["~id", "~from", "~to", "~label", "props:String"])
        for e in snap["edges"]:
            d = e["data"]
            props = {_m(k, schema_map): v for k, v in d["props"].items()}
            w.writerow([d["id"], d["source"], d["target"],
                        _m(d["label"], schema_map), str(props)])

    return {"nodes": nodes_path, "edges": edges_path}


def _lit(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "\\'") + "'"
