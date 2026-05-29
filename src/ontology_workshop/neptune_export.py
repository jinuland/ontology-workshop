"""합의된 온톨로지를 Neptune으로 승격하기 위한 익스포트.
①openCypher CREATE 스크립트  ②Neptune Bulk Loader CSV (노드/엣지)
주의: 로컬 openCypher가 Neptune에서 100% 동작을 보장하지는 않는다(PRD §6.4)."""
from __future__ import annotations
import csv
import os
from .graph import OntologyGraph


def export_opencypher(g: OntologyGraph, path: str) -> str:
    snap = g.snapshot()
    lines = []
    for n in snap["nodes"]:
        d = n["data"]
        props = {"_etype": d["etype"], **d["props"]}
        kv = ", ".join(f"{k}: {_lit(v)}" for k, v in props.items())
        lines.append(f"CREATE (`{d['id']}`:{d['etype']} {{{kv}}})")
    for e in snap["edges"]:
        d = e["data"]
        kv = ", ".join(f"{k}: {_lit(v)}" for k, v in d["props"].items())
        propblock = f" {{{kv}}}" if kv else ""
        lines.append(
            f"MATCH (a {{`~id`: '{d['source']}'}}), (b {{`~id`: '{d['target']}'}}) "
            f"CREATE (a)-[:{d['label']}{propblock}]->(b)"
        )
    text = ";\n".join(lines) + ";\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def export_bulk_csv(g: OntologyGraph, outdir: str) -> dict:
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
            w.writerow([d["id"], d["etype"], d["label"], str(d["props"])])

    with open(edges_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["~id", "~from", "~to", "~label", "props:String"])
        for e in snap["edges"]:
            d = e["data"]
            w.writerow([d["id"], d["source"], d["target"], d["label"], str(d["props"])])

    return {"nodes": nodes_path, "edges": edges_path}


def _lit(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    return "'" + str(v).replace("'", "\\'") + "'"
