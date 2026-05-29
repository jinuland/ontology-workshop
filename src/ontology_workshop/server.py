"""OntoForge 워크샵 서버.
- REST: 엔티티/관계/인스턴스 추가, 쿼리 검증, 익스포트
- WebSocket: 그래프가 바뀔 때마다 시각화에 실시간 push
대화 구조화(에이전트)는 클라이언트/스킬에서 수행하고, 그 결과를 이 API로 반영한다."""
from __future__ import annotations
import asyncio
import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .graph import OntologyGraph, EntityType, RelationType
from .docgen import render_markdown, render_query_evidence
from . import neptune_export as nx
from . import skills as sk
from . import report_export as rx

DB_PATH = os.environ.get("ONTOFORGE_DB", "./workshop.kuzu")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "static")

g: OntologyGraph
clients: set[WebSocket] = set()
verified_queries: list[dict] = []


@asynccontextmanager
async def lifespan(app: FastAPI):
    global g
    g = OntologyGraph(DB_PATH, fresh=os.environ.get("ONTOFORGE_FRESH") == "1")
    yield


app = FastAPI(title="OntoForge", lifespan=lifespan)


async def broadcast():
    payload = json.dumps({"tbox": g.tbox(), "snapshot": g.snapshot()},
                         ensure_ascii=False, default=str)
    dead = []
    for ws in clients:
        try:
            await ws.send_text(payload)
        except Exception:  # noqa: BLE001
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


# ---- 스키마 ---------------------------------------------------------
class EntityIn(BaseModel):
    name: str
    properties: dict[str, str] = {}
    primary_key: str = "name"


class RelationIn(BaseModel):
    name: str
    src: str
    dst: str
    cardinality: str = "N:M"
    properties: dict[str, str] = {}


class InstanceIn(BaseModel):
    etype: str
    props: dict


class EdgeIn(BaseModel):
    rtype: str
    src_key: str
    dst_key: str
    props: dict = {}


class QueryIn(BaseModel):
    cypher: str
    parameters: dict = {}
    question: str | None = None


class SkillIn(BaseModel):
    skill: str
    text: str
    apply: bool = True  # 결과를 그래프에 자동 반영할지


@app.post("/skill")
async def run_skill(s: SkillIn):
    """대화 텍스트 → 스킬 실행 → (옵션)그래프 반영 → 브로드캐스트."""
    ctx = {
        "entities": list(g.entity_types.keys()),
        "relations": list(g.relation_types.keys()),
    }
    out = sk.run_skill(s.skill, s.text, ctx)
    if not out.get("ok"):
        return JSONResponse(out, status_code=400)

    result = out["result"]
    # verify_query는 반영이 아니라 즉시 실행/검증
    if s.skill == "verify_query":
        cypher = result.get("cypher", "")
        qres = g.query(cypher)
        question = result.get("question", s.text)
        qres["evidence_md"] = render_query_evidence(question, cypher, qres)
        out["query_result"] = qres
        out["cypher"] = cypher
        # 성공한 질의는 서머리용으로 기록
        if qres.get("ok"):
            verified_queries.append(
                {"question": question, "cypher": cypher, "count": qres["count"]})
        return JSONResponse(out)

    if s.apply:
        out["applied"] = sk.apply_to_graph(g, s.skill, result)
        await broadcast()
    return JSONResponse(out)


@app.post("/entity")
async def add_entity(e: EntityIn):
    r = g.add_entity_type(EntityType(e.name, e.properties, e.primary_key))
    await broadcast()
    return r


@app.post("/relation")
async def add_relation(r: RelationIn):
    out = g.add_relation_type(
        RelationType(r.name, r.src, r.dst, r.cardinality, r.properties))
    await broadcast()
    return out


@app.post("/instance")
async def add_instance(i: InstanceIn):
    r = g.add_instance(i.etype, i.props)
    await broadcast()
    return r


@app.post("/edge")
async def add_edge(e: EdgeIn):
    r = g.add_edge(e.rtype, e.src_key, e.dst_key, e.props)
    await broadcast()
    return r


@app.post("/query")
async def run_query(q: QueryIn):
    r = g.query(q.cypher, q.parameters)
    if q.question:
        r["evidence_md"] = render_query_evidence(q.question, q.cypher, r)
    return JSONResponse(r)


@app.get("/markdown")
async def markdown(title: str = "온톨로지"):
    return {"markdown": render_markdown(g, title)}


@app.post("/export/neptune")
async def export_neptune():
    os.makedirs("./exports", exist_ok=True)
    oc = nx.export_opencypher(g, "./exports/neptune.cypher")
    csvs = nx.export_bulk_csv(g, "./exports/bulk")
    return {"opencypher": oc, "bulk": csvs}


@app.get("/snapshot")
async def snapshot():
    return {"tbox": g.tbox(), "snapshot": g.snapshot()}


# ---- M2: 변경 모드 / 백지 시작 -------------------------------------
class DropIn(BaseModel):
    kind: str          # "entity" | "relation"
    name: str


class DelInstanceIn(BaseModel):
    etype: str
    key: str


class DelEdgeIn(BaseModel):
    rtype: str
    src_key: str
    dst_key: str


@app.post("/reset")
async def reset():
    """백지 시작: 그래프 전체 초기화."""
    r = g.reset()
    verified_queries.clear()
    await broadcast()
    return r


@app.post("/drop")
async def drop(d: DropIn):
    r = g.drop_entity_type(d.name) if d.kind == "entity" \
        else g.drop_relation_type(d.name)
    await broadcast()
    return r


@app.post("/instance/delete")
async def del_instance(d: DelInstanceIn):
    r = g.delete_instance(d.etype, d.key)
    await broadcast()
    return r


@app.post("/edge/delete")
async def del_edge(d: DelEdgeIn):
    r = g.delete_edge(d.rtype, d.src_key, d.dst_key)
    await broadcast()
    return r


# ---- M2: 워크샵 산출물 3종 ----------------------------------------
@app.post("/export/report")
async def export_report(title: str = "온톨로지 워크샵 결과"):
    return rx.export_all(g, "./exports/report", title, verified_queries)


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    clients.add(websocket)
    await websocket.send_text(json.dumps(
        {"tbox": g.tbox(), "snapshot": g.snapshot()},
        ensure_ascii=False, default=str))
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        clients.discard(websocket)


@app.get("/", response_class=HTMLResponse)
async def index():
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        return f.read()


if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
