"""OntoForge 워크샵 서버.
- REST: 엔티티/관계/인스턴스 추가, 쿼리 검증, 익스포트
- WebSocket: 그래프가 바뀔 때마다 시각화에 실시간 push
대화 구조화(에이전트)는 클라이언트/스킬에서 수행하고, 그 결과를 이 API로 반영한다."""
from __future__ import annotations
import asyncio
import datetime as _dt
import io
import json
import os
import zipfile
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.encoders import jsonable_encoder
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .graph import OntologyGraph, EntityType, RelationType
from .docgen import render_markdown, render_query_evidence
from . import neptune_export as nx
from . import skills as sk
from . import report_export as rx
from . import snapshot_export as sx

DB_PATH = os.environ.get("ONTOFORGE_DB", "./workshop.kuzu")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "static")
REPORT_DIR = "./exports/report"

g: OntologyGraph
clients: set[WebSocket] = set()
verified_queries: list[dict] = []
narrations: list[dict] = []   # Claude Code가 푸시하는 사람용 진행 로그(서머리·Q&A·대화)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global g
    g = OntologyGraph(DB_PATH, fresh=os.environ.get("ONTOFORGE_FRESH") == "1")
    os.makedirs(REPORT_DIR, exist_ok=True)
    yield


app = FastAPI(title="OntoForge", lifespan=lifespan)


def _json(content: dict, status_code: int = 200) -> JSONResponse:
    """Kùzu DATE/TIMESTAMP 등 비표준 타입을 안전하게 직렬화."""
    return JSONResponse(jsonable_encoder(content), status_code=status_code)


def _tbox_with_sources() -> dict:
    """T-Box 에 시맨틱 레이어의 소스/전략 정보를 병합해 반환(UI 소스별 색·크로스엣지용)."""
    tb = g.tbox()
    sl = _semantic_layer or {}
    sl_ents = sl.get("entities", {})
    for name, node in tb.get("entities", {}).items():
        m = sl_ents.get(name)
        if m:
            node["source"] = m.get("source")
            node["source_label"] = m.get("source_label")
            node["table"] = m.get("table")
            node["dialect"] = m.get("dialect")
    sl_rels = {r["rel"]: r for r in sl.get("relations", [])}
    for name, rnode in tb.get("relations", {}).items():
        m = sl_rels.get(name)
        if m:
            rnode["cross_source"] = m.get("cross_source", False)
            rnode["strategy"] = m.get("strategy")
            rnode["from_source"] = m.get("from_source")
            rnode["to_source"] = m.get("to_source")
    try:
        from megs import sources as _S
        tb["source_registry"] = _S.registry_view()
    except Exception:  # noqa: BLE001
        pass
    return tb


def _graph_payload() -> dict:
    return {"type": "graph", "tbox": _tbox_with_sources(), "snapshot": g.snapshot()}


def _init_payload() -> dict:
    return {"type": "init", "tbox": _tbox_with_sources(), "snapshot": g.snapshot(),
            "narrations": narrations}


async def _send_all(payload: dict):
    data = json.dumps(payload, ensure_ascii=False, default=str)
    dead = []
    for ws in clients:
        try:
            await ws.send_text(data)
        except Exception:  # noqa: BLE001
            dead.append(ws)
    for ws in dead:
        clients.discard(ws)


async def broadcast():
    """그래프 변경분만 브로드캐스트(증분)."""
    await _send_all(_graph_payload())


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


class NarrateIn(BaseModel):
    """Claude Code → 브라우저 진행 로그 푸시.
    kind: chat(대화) | reflect(반영 서머리) | qa(쿼리 Q&A) | note(메모) | system."""
    kind: str = "note"
    title: str = ""
    text: str = ""
    role: str = "agent"   # operator | customer | agent | system
    meta: dict = {}


@app.post("/narrate")
async def narrate(n: NarrateIn):
    item = {
        "kind": n.kind, "title": n.title, "text": n.text,
        "role": n.role, "meta": n.meta,
        "ts": _dt.datetime.now().strftime("%H:%M:%S"),
    }
    narrations.append(item)
    await _send_all({"type": "narration", "item": item})
    return {"ok": True, "count": len(narrations)}


class FocusIn(BaseModel):
    """그래프에 쿼리 답을 투영(초점). ids = 시각화 노드 id 목록("{etype}:{pk}").
    mode: isolate(나머지 숨김) | clear(해제)."""
    ids: list[str] = []
    label: str = ""
    mode: str = "isolate"


@app.post("/focus")
async def focus(f: FocusIn):
    await _send_all({"type": "focus", "ids": f.ids, "label": f.label, "mode": f.mode})
    return {"ok": True, "n": len(f.ids)}


@app.post("/skill")
async def run_skill(s: SkillIn):
    """대화 텍스트 → 스킬 실행 → (옵션)그래프 반영 → 브로드캐스트."""
    ctx = {
        "entities": list(g.entity_types.keys()),
        "relations": list(g.relation_types.keys()),
    }
    out = sk.run_skill(s.skill, s.text, ctx)
    if not out.get("ok"):
        return _json(out, status_code=400)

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
        return _json(out)

    if s.apply:
        out["applied"] = sk.apply_to_graph(g, s.skill, result)
        await broadcast()
    return _json(out)


# ---- 게임 유저 페르소나 시뮬레이션 --------------------------------------
def _rows(cypher: str, params: dict | None = None) -> list:
    r = g.query(cypher, params or {})
    return r.get("rows", []) if r.get("ok") else []


def _persona_context(name: str) -> dict | None:
    """그래프에서 한 페르소나의 프로필 + 집계된 행동 근거를 모은다.
    Persona/Gamer/Game/CashItem/CommunityActivity 스키마(게이밍 시드)를 전제로 한다."""
    prof = _rows("MATCH (p:Persona {name:$n}) RETURN p", {"n": name})
    if not prof:
        return None
    persona = _clean_node(prof[0][0])

    stat = _rows(
        "MATCH (p:Persona {name:$n})<-[:BELONGS_TO_PERSONA]-(gm:Gamer) "
        "RETURN count(gm), avg(gm.lifetime_spend)", {"n": name})
    gamers = stat[0][0] if stat else 0
    avg_spend = round(stat[0][1]) if stat and stat[0][1] is not None else 0

    genres = [{"genre": r[0], "count": r[1]} for r in _rows(
        "MATCH (p:Persona {name:$n})<-[:BELONGS_TO_PERSONA]-(:Gamer)-[:PLAYS]->(game:Game) "
        "RETURN game.genre, count(*) AS c ORDER BY c DESC", {"n": name})]

    purchases = [{"type": r[0], "count": r[1], "avg_price": round(r[2] or 0)}
                 for r in _rows(
        "MATCH (p:Persona {name:$n})<-[:BELONGS_TO_PERSONA]-(:Gamer)-[pu:PURCHASED]->(ci:CashItem) "
        "RETURN ci.type, count(*) AS c, avg(pu.price) AS ap ORDER BY c DESC", {"n": name})]

    sentiment = {r[0]: r[1] for r in _rows(
        "MATCH (p:Persona {name:$n})<-[:BELONGS_TO_PERSONA]-(:Gamer)-[:POSTED]->(a:CommunityActivity) "
        "RETURN a.sentiment, count(*) AS c", {"n": name})}

    topics = [r[0] for r in _rows(
        "MATCH (p:Persona {name:$n})<-[:BELONGS_TO_PERSONA]-(:Gamer)-[:POSTED]->(a:CommunityActivity) "
        "RETURN a.topic LIMIT 6", {"n": name})]

    avg_pp = [p["avg_price"] for p in purchases]
    return {
        "persona": persona,
        "behavior": {
            "gamers": gamers,
            "lifetime_spend_avg": avg_spend,
            "top_genres": [x["genre"] for x in genres],
            "purchase_types": [x["type"] for x in purchases],
            "avg_purchase_price": round(sum(avg_pp) / len(avg_pp)) if avg_pp else 0,
            "community_sentiment": sentiment,
            "recent_topics": topics,
        },
        "_detail": {"genres": genres, "purchases": purchases},
    }


def _clean_node(n: dict) -> dict:
    return {k: v for k, v in n.items() if not k.startswith("_")}


def _context_text(ctx: dict, event: str) -> str:
    p, b = ctx["persona"], ctx["behavior"]
    lines = [
        f"[이벤트] {event}",
        "",
        f"[페르소나] {p.get('name')} — {p.get('summary','')}",
        f"- 데모: {p.get('gender_skew','?')} / {p.get('age_band','?')} / 과금성향 {p.get('spend_tier','?')}",
        f"- 핵심동기: {p.get('motivation','?')} · 가격민감도: {p.get('price_sensitivity','?')}",
        "",
        "[그래프 집계 행동 근거]",
        f"- 대표 게이머 {b['gamers']}명, 평균 누적결제 {b['lifetime_spend_avg']:,}원",
        f"- 주로 즐기는 장르: {', '.join(b['top_genres']) or '없음'}",
        f"- 과거 구매 유형: {', '.join(b['purchase_types']) or '구매 이력 없음'}"
        + (f" (평균 {b['avg_purchase_price']:,}원)" if b['avg_purchase_price'] else ""),
        f"- 커뮤니티 감성: {b['community_sentiment'] or '없음'}",
        f"- 최근 커뮤니티 토픽: {', '.join(b['recent_topics']) or '없음'}",
    ]
    return "\n".join(lines)


@app.post("/persona/seed")
async def persona_seed():
    """게임 유저 페르소나 데모 그래프를 적재(백지화 후 시드)."""
    import seed_gaming
    g.reset()
    verified_queries.clear()
    narrations.clear()
    seed_gaming.seed_gaming(g)
    await _send_all(_init_payload())
    snap = g.snapshot()
    return {"ok": True, "nodes": len(snap["nodes"]), "edges": len(snap["edges"])}


@app.get("/persona/list")
async def persona_list():
    """현재 그래프의 페르소나 목록 + 요약 행동 근거."""
    out = []
    for r in _rows("MATCH (p:Persona) RETURN p.name ORDER BY p.name"):
        ctx = _persona_context(r[0])
        if ctx:
            out.append({"name": r[0], "persona": ctx["persona"],
                        "behavior": ctx["behavior"]})
    return _json({"ok": True, "personas": out})


class PersonaFeedbackIn(BaseModel):
    """이벤트(신규 서비스/마케팅/캐시아이템) → 페르소나별 예상 답변.
    personas 비우면 전체 페르소나에 대해 시뮬레이션."""
    event: str
    personas: list[str] = []
    narrate: bool = True


@app.post("/persona/feedback")
async def persona_feedback(body: PersonaFeedbackIn):
    names = body.personas or [
        r[0] for r in _rows("MATCH (p:Persona) RETURN p.name ORDER BY p.name")]
    if not names:
        return _json({"ok": False,
                      "error": "페르소나가 없습니다. 먼저 /persona/seed로 그래프를 적재하세요."},
                     status_code=400)

    if body.narrate:
        await narrate(NarrateIn(kind="note", role="operator",
                                title="이벤트 시뮬레이션", text=body.event))

    results = []
    for name in names:
        ctx = _persona_context(name)
        if not ctx:
            continue
        payload = _context_text(ctx, body.event)
        out = sk.run_skill("simulate_persona", payload,
                           {"persona": ctx["persona"], "behavior": ctx["behavior"],
                            "event": body.event})
        pred = out.get("result", {})
        pred.setdefault("persona", name)
        results.append({"persona": name, "source": out.get("source"),
                        "prediction": pred, "context": ctx["behavior"]})
        if body.narrate:
            stance = pred.get("stance", "?")
            intent = pred.get("purchase_intent", "?")
            await narrate(NarrateIn(
                kind="chat", role="customer",
                title=f"{name} · {stance} (구매의향 {intent})",
                text=pred.get("answer", ""),
                meta={"reasoning": pred.get("reasoning", ""),
                      "key_signals": pred.get("key_signals", [])}))

    return _json({"ok": True, "event": body.event, "results": results})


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
        # question을 단 성공 질의는 보고서 §5(설득 증거)에 등록(중복 방지)
        if r.get("ok") and not any(
                v["question"] == q.question and v["cypher"] == q.cypher
                for v in verified_queries):
            verified_queries.append(
                {"question": q.question, "cypher": q.cypher,
                 "count": r.get("count", 0)})
    return _json(r)


@app.get("/markdown")
async def markdown(title: str = "온톨로지"):
    return {"markdown": render_markdown(g, title)}


@app.post("/export/neptune")
async def export_neptune():
    os.makedirs("./exports", exist_ok=True)
    sm = last_report.get("schema_map")
    oc = nx.export_opencypher(g, "./exports/neptune.cypher", sm)
    csvs = nx.export_bulk_csv(g, "./exports/bulk", sm)
    return {"opencypher": oc, "bulk": csvs}


@app.get("/snapshot")
async def snapshot():
    return {"tbox": _tbox_with_sources(), "snapshot": g.snapshot()}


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
    """백지 시작: 그래프 전체 + 진행 로그 초기화."""
    r = g.reset()
    verified_queries.clear()
    narrations.clear()
    await _send_all(_init_payload())   # 클라이언트 피드까지 비우도록 init 재전송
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
class ReportIn(BaseModel):
    """보고서 내보내기. descriptions로 비개발자용 한글 라벨·'왜' 설명을 주입.
    형식: {"domain": "...", "entities": {"Concept": {"label":"개념","why":"..."}},
           "relations": {"PRECEDES": {"label":"선행","why":"..."}}}"""
    title: str = "온톨로지 워크샵 결과"
    descriptions: dict | None = None
    open_issues: list[str] | None = None
    # 한글 식별자 → 영문 구현 스키마 매핑(개발자용 §9 인계서·Neptune 익스포트에만 적용)
    schema_map: dict | None = None
    # GATE 2 데이터 현황 분류 {"<요소>": {"kind","status","where","note"}}.
    # status: 보유|부분보유|미보유|파생|모름. '모름'은 보고서에서 고객 이메일 회신 액션이 됨.
    data_status: dict | None = None
    action_items: dict | None = None  # {"customer":[...],"us":[...]}
    # 보고서/스냅샷 UI 언어(ko|en|ja). 엔터티·데이터 라벨은 고객 도메인이라 번역하지 않음.
    lang: str | None = None


# 마지막으로 사용한 비개발자 설명/제목을 기억 → ZIP 재생성 시 풍부한 보고서 유지
last_report: dict = {"title": "온톨로지 워크샵 결과",
                     "descriptions": None, "open_issues": None,
                     "schema_map": None, "gate_data": None, "lang": None}


def _gate_data(body: "ReportIn") -> dict | None:
    if body.data_status or body.action_items:
        return {"data_status": body.data_status,
                "action_items": body.action_items}
    return None


@app.post("/export/report")
async def export_report(body: ReportIn | None = None):
    body = body or ReportIn()
    # 명시적으로 보낸 필드만 last_report에 덮어쓴다. 뷰어의 📄 버튼은 {lang}만 보내므로,
    # 운영자가 앞서 주입한 descriptions·data_status 등이 None으로 지워지지 않게 보존한다.
    sent = body.model_fields_set
    title = body.title if "title" in sent else (last_report.get("title")
                                                or "온톨로지 워크샵 결과")
    descriptions = (body.descriptions if "descriptions" in sent
                    else last_report.get("descriptions"))
    open_issues = (body.open_issues if "open_issues" in sent
                   else last_report.get("open_issues"))
    schema_map = (body.schema_map if "schema_map" in sent
                  else last_report.get("schema_map"))
    gate_data = (_gate_data(body) if {"data_status", "action_items"} & sent
                 else last_report.get("gate_data"))
    lang = body.lang if "lang" in sent else last_report.get("lang")

    last_report.update(title=title, descriptions=descriptions,
                       open_issues=open_issues, schema_map=schema_map,
                       gate_data=gate_data, lang=lang)
    res = rx.export_all(g, REPORT_DIR, title, verified_queries,
                        open_issues, descriptions, schema_map,
                        gate_data, lang)
    # 단독 실행 스냅샷 뷰어 + 복원용 JSON 함께 생성
    res["snapshot_viewer"] = sx.export_static_viewer(
        g, os.path.join(REPORT_DIR, "workshop_snapshot.html"),
        narrations, verified_queries, body.title)
    res["snapshot_json"] = sx.export_snapshot_json(
        g, os.path.join(REPORT_DIR, "workshop_snapshot.json"),
        narrations, verified_queries, body.title)
    return res


class ImportIn(BaseModel):
    """스냅샷 산출물(workshop_snapshot.json 또는 .html 임베드 payload)로
    워크샵 전체(T-Box·A-Box·대화·검증질의)를 복원. 여분 키(title/generated)는 무시."""
    tbox: dict = {}
    snapshot: dict = {}
    narrations: list = []
    verified_queries: list = []


@app.post("/import")
async def import_snapshot(s: ImportIn):
    """스냅샷을 현재 서버에 올린다(백지화 후 재구성 → 라이브 뷰어로 즉시 표시)."""
    g.reset()
    verified_queries.clear()
    narrations.clear()

    ents = (s.tbox or {}).get("entities", {}) or {}
    for name, e in ents.items():
        g.add_entity_type(EntityType(
            name, e.get("properties", {}), e.get("primary_key", "name")))
    rels = (s.tbox or {}).get("relations", {}) or {}
    for name, r in rels.items():
        g.add_relation_type(RelationType(
            name, r.get("src"), r.get("dst"),
            r.get("cardinality", "N:M"), r.get("properties", {})))

    skipped = 0
    for nd in (s.snapshot or {}).get("nodes", []):
        d = nd.get("data", {})
        if d.get("etype"):
            g.add_instance(d["etype"], d.get("props", {}))
    for ed in (s.snapshot or {}).get("edges", []):
        d = ed.get("data", {})
        rtype = d.get("label") or d.get("rtype")
        src = (d.get("source") or "").split(":", 1)[-1]
        dst = (d.get("target") or "").split(":", 1)[-1]
        if rtype and src and dst:
            g.add_edge(rtype, src, dst, d.get("props", {}))
        else:
            skipped += 1

    narrations.extend(s.narrations or [])
    verified_queries.extend(s.verified_queries or [])

    snap = g.snapshot()
    await _send_all(_init_payload())
    return {"ok": True, "entities": len(ents), "relations": len(rels),
            "nodes": len(snap["nodes"]), "edges": len(snap["edges"]),
            "narrations": len(narrations), "verified": len(verified_queries),
            "skipped_edges": skipped}


@app.get("/export/snapshot.html", response_class=HTMLResponse)
async def export_snapshot():
    """대화·인스턴스·스키마·상태를 그대로 담은 단독 실행 HTML(브라우저에서 바로 열림)."""
    return sx.build_static_viewer(g, narrations, verified_queries,
                                  last_report.get("title") or "온톨로지 워크샵 스냅샷")


@app.get("/download/workshop.zip")
async def download_zip():
    """보고서(md/html/docx) + 단독 스냅샷 + Neptune 익스포트를 ZIP 한 방에."""
    # 최신 상태로 산출물 재생성(마지막 설명/제목 재사용)
    rx.export_all(g, REPORT_DIR, last_report.get("title") or "온톨로지 워크샵 결과",
                  verified_queries, last_report.get("open_issues"),
                  last_report.get("descriptions"), last_report.get("schema_map"),
                  last_report.get("gate_data"), last_report.get("lang"))
    title = last_report.get("title") or "온톨로지 워크샵 스냅샷"
    sx.export_static_viewer(
        g, os.path.join(REPORT_DIR, "workshop_snapshot.html"),
        narrations, verified_queries, title)
    # 스킬 재발동 복원용 JSON도 묶음에 포함
    sx.export_snapshot_json(
        g, os.path.join(REPORT_DIR, "workshop_snapshot.json"),
        narrations, verified_queries, title)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(REPORT_DIR):
            for fn in files:
                # 내부 임시·설명 json은 제외하되 복원용 스냅샷 json은 포함
                if fn.startswith("~$") or (
                        fn.endswith(".json") and fn != "workshop_snapshot.json"):
                    continue
                full = os.path.join(root, fn)
                arc = os.path.relpath(full, REPORT_DIR)
                z.write(full, arc)
    buf.seek(0)
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        content=buf.getvalue(), media_type="application/zip",
        headers={"Content-Disposition":
                 f'attachment; filename="ontoforge_workshop_{stamp}.zip"'})


# ======================================================================
#  MEGS Studio 데모: 내부 DB 탐색 + 메타 생성 + 온톨로지 자동 승격
#  (시스템 구성도 재현: DB Info Source → Meta Generate → Ontology → 질의)
# ======================================================================
import sqlite3 as _sqlite3

MEGS_DB = os.environ.get("MEGS_DB", "./megs_source.db")
_last_meta: dict = {}      # 최근 추출한 메타데이터
_last_ontology: dict = {}  # 최근 추론한 온톨로지
_semantic_layer: dict = {}  # 온톨로지→원본DW 매핑(엔티티→테이블/컬럼, 관계→조인)


def _ensure_source_db() -> str:
    """내부 소스 DB가 없으면 시드로 생성 (MEGS + 스마일게이트 둘 다)."""
    if not os.path.exists(MEGS_DB):
        import megs_db
        import smilegate_db
        megs_db.build(MEGS_DB)
        smilegate_db.build(MEGS_DB, n_users=100)
    return MEGS_DB


@app.post("/megs/db/seed")
async def megs_db_seed(n_users: int = 120):
    """내부 게임 소스 DB(SQLite)를 시드한다.

    두 고객이 한 DB에 논리 분리로 공존:
    - MEGS Studio: 기존 7테이블 (megs_db)
    - 스마일게이트(카제나): SG_ prefix 5테이블 (smilegate_db) — 같은 DB에 추가
    """
    import megs_db
    import smilegate_db
    res = megs_db.build(MEGS_DB, n_users=n_users)
    sg = smilegate_db.build(MEGS_DB, n_users=100)   # 같은 DB에 SG_ 테이블 추가
    res["sg_counts"] = sg["counts"]
    total = sum(res["counts"].values()) + sum(sg["counts"].values())
    await narrate(NarrateIn(
        kind="system", role="system", title="소스 DB 생성 (2개 고객 논리 분리)",
        text=f"MEGS Studio {sum(res['counts'].values())}행 + 스마일게이트(SG_) "
             f"{sum(sg['counts'].values())}행 = 총 {total}행. 한 DB에 prefix로 분리 공존."))
    return _json(res)


@app.get("/megs/db/tables")
async def megs_db_tables():
    """소스 DB의 테이블 목록 + 행 수 + 한글명."""
    _ensure_source_db()
    import megs_db
    import smilegate_db
    all_schema = megs_db.SCHEMA + smilegate_db.SCHEMA   # 두 고객 스키마 합침
    korean = {t["table"]: t["korean"] for t in all_schema}
    layer = {t["table"]: t["layer"] for t in all_schema}
    comment = {t["table"]: t.get("comment", "") for t in all_schema}
    con = _sqlite3.connect(_ensure_source_db())
    cur = con.cursor()
    tables = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    out = []
    for t in tables:
        cnt = cur.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        ncols = len(cur.execute(f'PRAGMA table_info("{t}")').fetchall())
        out.append({"table": t, "korean": korean.get(t, ""),
                    "layer": layer.get(t, ""), "comment": comment.get(t, ""),
                    "rows": cnt, "columns": ncols})
    con.close()
    return _json({"ok": True, "tables": out})


@app.get("/megs/db/table/{table}")
async def megs_db_table(table: str, limit: int = 50):
    """특정 테이블의 스키마 + 데이터 미리보기 (DB 탐색 창용)."""
    con = _sqlite3.connect(_ensure_source_db())
    con.row_factory = _sqlite3.Row
    cur = con.cursor()
    # 화이트리스트 체크 (SQL 인젝션 방지)
    valid = {r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if table not in valid:
        con.close()
        return _json({"ok": False, "error": f"unknown table {table}"}, 404)
    info = cur.execute(f'PRAGMA table_info("{table}")').fetchall()
    schema = [{"name": c["name"], "type": c["type"], "pk": bool(c["pk"])}
              for c in info]
    rows = cur.execute(f'SELECT * FROM "{table}" LIMIT {int(limit)}').fetchall()
    data = [dict(r) for r in rows]
    total = cur.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    con.close()
    return _json({"ok": True, "table": table, "schema": schema,
                  "rows": data, "shown": len(data), "total": total})


class SqlIn(BaseModel):
    sql: str


@app.post("/megs/db/query")
async def megs_db_query(body: SqlIn):
    """소스 DB에 임의 SELECT 실행 (DB 탐색 창의 SQL 콘솔). SELECT만 허용."""
    sql = body.sql.strip().rstrip(";")
    low = sql.lower()
    if not low.startswith(("select", "with")):
        return _json({"ok": False, "error": "SELECT 쿼리만 허용됩니다."}, 400)
    forbidden = ("insert", "update", "delete", "drop", "alter", "create",
                 "attach", "pragma")
    if any(f in low.split() for f in forbidden):
        return _json({"ok": False, "error": "쓰기/DDL은 허용되지 않습니다."}, 400)
    con = _sqlite3.connect(_ensure_source_db())
    con.row_factory = _sqlite3.Row
    try:
        # 사용자가 이미 LIMIT을 쓴 경우 중복 방지 — 서브쿼리로 감싸 상한만 적용
        low_has_limit = " limit " in (" " + low + " ")
        wrapped = sql if low_has_limit else f"SELECT * FROM ({sql}) LIMIT 500"
        cur = con.execute(wrapped)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        data = [dict(r) for r in rows]
        return _json({"ok": True, "columns": cols, "rows": data,
                      "count": len(data)})
    except Exception as e:  # noqa: BLE001
        return _json({"ok": False, "error": str(e)}, 400)
    finally:
        con.close()


@app.post("/megs/meta/generate")
async def megs_meta_generate():
    """Meta Generate Agent: 소스 DB 스키마·컬럼·역할을 자동 추출.
    (MEGS Studio 시스템 구성도의 'Meta Generation' 단계)"""
    global _last_meta
    import meta_agent
    _last_meta = meta_agent.extract_metadata(_ensure_source_db())
    n_cols = sum(len(t["columns"]) for t in _last_meta["tables"])
    await narrate(NarrateIn(
        kind="reflect", role="agent", title="메타데이터 생성 완료",
        text=f"소스 DB에서 {_last_meta['table_count']}개 테이블 · {n_cols}개 컬럼의 "
             f"스키마·역할(식별자/FK/차원/측정값/시점/플래그)을 자동 추출했습니다.",
        meta={"tables": [t["table"] for t in _last_meta["tables"]]}))
    return _json({"ok": True, "metadata": _last_meta})


@app.post("/megs/ontology/infer")
async def megs_ontology_infer():
    """추출된 메타 → 엔티티/관계 온톨로지 자동 추론 (미적용 초안).
    (MEGS Studio가 아직 안 한 '온톨로지 기반 데이터 모델링' 단계)"""
    global _last_ontology
    import meta_agent
    if not _last_meta:
        _last_meta.update(meta_agent.extract_metadata(_ensure_source_db()))
    _last_ontology = meta_agent.infer_ontology(_last_meta)
    ents = [e["entity"] for e in _last_ontology["entities"]]
    rels = [f"{r['from']}-[{r['rel']}]->{r['to']}"
            for r in _last_ontology["relations"]]
    await narrate(NarrateIn(
        kind="reflect", role="agent", title="온톨로지 추론 완료",
        text="메타데이터의 테이블·PK·공유키를 근거로 엔티티/관계를 추론했습니다.\n"
             f"엔티티 {len(ents)}종: {', '.join(ents)}\n"
             f"관계 {len(rels)}종: {', '.join(rels)}",
        meta={"entities": ents, "relations": rels}))
    return _json({"ok": True, "ontology": _last_ontology})


@app.post("/megs/ontology/promote")
async def megs_ontology_promote():
    """온톨로지를 '시맨틱 레이어(T-Box)'로 승격한다.

    ⚠️ 데이터를 그래프에 넣지 않는다. 온톨로지는 개념↔원본 DW 매핑
    (엔티티→테이블, 속성→컬럼, 관계→조인키)만 담는 시맨틱 레이어다.
    실제 데이터는 원본 DB(DW)에 그대로 있고, 자연어 질의 시 이 매핑으로
    SQL을 생성해 원본 DB에 실행한다.

    그래프에는 스키마(T-Box: 엔티티 노드 + 관계 엣지)만 표시한다.
    """
    global _last_ontology, _semantic_layer
    import meta_agent
    if not _last_ontology:
        if not _last_meta:
            _last_meta.update(meta_agent.extract_metadata(_ensure_source_db()))
        _last_ontology.update(meta_agent.infer_ontology(_last_meta))

    # 백지화 후 T-Box(스키마)만 구축 — 인스턴스는 적재하지 않는다
    g.reset()
    verified_queries.clear()

    # 시맨틱 레이어 매핑 테이블 구성 (엔티티→소스/테이블/컬럼, 관계→조인+전략)
    from megs import sources as _S
    mapping = {"entities": {}, "relations": []}
    for e in _last_ontology["entities"]:
        pk = e["pk"].lower()
        props = {}
        for alias in e["props"]:
            props[alias] = "STRING"
        for num in ("level", "exp", "power", "max_level", "lifetime_spend",
                    "connect_days", "amount", "price", "is_paying",
                    "pay_count", "refund_amt", "d30_spend", "qty",
                    # 스마일게이트 numeric 속성
                    "is_active", "gacha_count", "biz_active", "biz_paying"):
            if num in props:
                props[num] = "INT64"
        # T-Box 노드만 생성 (인스턴스 없음)
        g.add_entity_type(EntityType(e["entity"], props, primary_key=pk))
        src_id = _S.source_of_entity(e["entity"], e["source_table"])
        mapping["entities"][e["entity"]] = {
            "table": e["source_table"], "pk": e["pk"],
            "columns": e["props"],  # {alias: source_column}
            "row_count": e.get("row_count", 0),
            "source": src_id,
            "source_label": _S.SOURCES.get(src_id, {}).get("label", src_id),
            "dialect": _S.SOURCES.get(src_id, {}).get("dialect", ""),
        }

    for r in _last_ontology["relations"]:
        g.add_relation_type(RelationType(r["rel"], r["from"], r["to"],
                                         r["cardinality"]))
        sa = _S.source_of_entity(r["from"])
        sb = _S.source_of_entity(r["to"])
        strat = _S.join_strategy(sa, sb)
        mapping["relations"].append({
            "rel": r["rel"], "from": r["from"], "to": r["to"],
            "cardinality": r["cardinality"], "join": r["join"],
            "from_source": sa, "to_source": sb,
            "cross_source": sa != sb, "strategy": strat,
        })
    _semantic_layer = mapping
    await broadcast()   # 스키마(T-Box)만 브로드캐스트 → 그래프에 노드·엣지 표시

    n_ent = len(mapping["entities"])
    n_rel = len(mapping["relations"])
    await narrate(NarrateIn(
        kind="reflect", role="agent", title="시맨틱 레이어 구축 완료",
        text=f"온톨로지를 시맨틱 레이어로 승격했습니다 — 엔티티 {n_ent}종·관계 {n_rel}종.\n"
             f"※ 데이터는 원본 DW에 그대로 두고, 개념↔테이블·컬럼·조인 매핑만 만들었습니다.\n"
             f"이제 자연어 질문을 이 매핑으로 SQL로 변환해 원본 DB에 실행합니다.",
        meta={"entities": list(mapping["entities"].keys()),
              "relations": [x["rel"] for x in mapping["relations"]]}))
    return _json({"ok": True, "semantic_layer": mapping,
                  "entities": n_ent, "relations": n_rel})


class NlqIn(BaseModel):
    question: str


@app.get("/megs/sources")
async def megs_sources():
    """소스 레지스트리: 논리 소스 목록·dialect·소속 테이블·차단 소스쌍."""
    from megs import sources as _S
    return _json({"ok": True, **_S.registry_view()})


class EtlIn(BaseModel):
    entity: str            # 복제할 엔티티 (예: "Item")
    to_source: str         # 목적지 소스 id (예: "sales_snowflake")


@app.post("/megs/etl")
async def megs_etl(body: EtlIn):
    """ETL 복제 시뮬레이션: 한 엔티티를 다른 소스로 복제(재배치)한다.

    작은 차원 테이블(예: Item 10행)을 큰 트랜잭션 소스(Snowflake)로 복제하면,
    이종 조인이 동일 소스 내 pushdown 으로 바뀐다. 시맨틱 레이어의 해당 엔티티 source 를
    바꾸고, 모든 관계의 전략(pushdown/client_side/blocked)을 재계산한다.
    (데모: 물리 복제 대신 매핑의 source 만 재배치 — planner 는 매핑 source 를 신뢰한다.)
    """
    from megs import sources as _S
    global _semantic_layer
    if not _semantic_layer:
        return _json({"ok": False, "error": "시맨틱 레이어가 없습니다. 먼저 승격하세요."}, 400)
    ent = _semantic_layer.get("entities", {}).get(body.entity)
    if not ent:
        return _json({"ok": False, "error": f"엔티티 {body.entity} 없음"}, 404)
    if body.to_source not in _S.SOURCES:
        return _json({"ok": False, "error": f"소스 {body.to_source} 없음"}, 404)

    old_src = ent.get("source")
    ent["source"] = body.to_source
    ent["source_label"] = _S.SOURCES[body.to_source]["label"]
    ent["dialect"] = _S.SOURCES[body.to_source]["dialect"]
    # 물리 테이블도 목적지 소스로 재배치 (커넥터 격리 목록 갱신 → 복제된 테이블 쿼리 가능)
    if ent.get("table"):
        _S.relocate_table(ent["table"], body.to_source)
    # 관계 전략 재계산
    changed = []
    for r in _semantic_layer.get("relations", []):
        sa = _semantic_layer["entities"].get(r["from"], {}).get("source", r.get("from_source"))
        sb = _semantic_layer["entities"].get(r["to"], {}).get("source", r.get("to_source"))
        new_strat = _S.join_strategy(sa, sb)
        if new_strat != r.get("strategy"):
            changed.append({"rel": r["rel"], "from": r.get("strategy"), "to": new_strat})
        r["from_source"] = sa
        r["to_source"] = sb
        r["cross_source"] = (sa != sb)
        r["strategy"] = new_strat

    await broadcast()   # 그래프 엣지 색/전략 갱신
    await narrate(NarrateIn(
        kind="system", role="system", title=f"ETL 복제 · {body.entity} → {_S.SOURCES[body.to_source]['label']}",
        text=f"{body.entity} 을(를) {_S.SOURCES.get(old_src,{}).get('label',old_src)} 에서 "
             f"{_S.SOURCES[body.to_source]['label']} 로 복제했습니다.\n"
             f"영향받은 관계 전략 변경: "
             + (", ".join(f"{c['rel']}: {c['from']}→{c['to']}" for c in changed) or "없음"),
        meta={"changed": changed}))
    return _json({"ok": True, "entity": body.entity, "from": old_src,
                  "to": body.to_source, "strategy_changes": changed})


def _strategy_trace(result: dict) -> str:
    """플래너 결과 → 사람이 읽는 실행 트레이스 문장."""
    plan = result.get("plan", {})
    lines = []
    from megs import sources as _S
    for e, sid in plan.get("entity_source", {}).items():
        lines.append(f"• 엔티티 {e} → {_S.SOURCES.get(sid,{}).get('label',sid)}")
    for j in plan.get("joins", []):
        badge = {"pushdown": "✅ pushdown", "client_side": "⚠️ 클라이언트 병합",
                 "blocked": "⛔ 차단"}.get(j["strategy"], j["strategy"])
        lines.append(f"• 관계 {j['rel']} ({j['from']}⨝{j['to']}): {badge} — {j['reason']}")
    if result.get("merge_note"):
        lines.append(f"• 병합: {result['merge_note']}")
    return "\n".join(lines) if lines else "• (단일 테이블 조회)"


class CypherIn(BaseModel):
    cypher: str
    question: str | None = None   # 워크샵 방식: 에이전트가 만든 자연어 원문(선택)


def _run_cypher(cypher_text: str, question: str | None = None) -> dict:
    """openCypher → 파싱 → 소스분할·전략판정 → dialect SQL → 실행. 4단계 결과 반환.

    온톨로지 그래프 질의(Cypher)가 정식 해석 계층이다. 그 Cypher 를 시맨틱 레이어로
    SQL 로 컴파일해 원본 소스에 실행한다.
    """
    from megs import cypher as _cy, planner, connectors as _conn
    try:
        spec = _cy.parse(cypher_text)
    except _cy.CypherError as e:
        return {"ok": False, "stage": "parse", "cypher": cypher_text,
                "error": f"openCypher 파싱 실패: {e}"}
    conns = _conn.make_connectors(_ensure_source_db())
    result = planner.execute(spec, _semantic_layer, conns)
    result["cypher"] = cypher_text
    result["spec"] = spec
    result["question"] = question
    return result


async def _narrate_nlq(desc: str, question: str, result: dict):
    """NLQ 결과를 4단계(질문→Cypher→SQL→결과) 피드 카드로."""
    strat = result.get("strategy")
    trace = _strategy_trace(result)
    kind = "qa" if result.get("ok") else "note"
    strat_ko = {"pushdown": "단일 소스 Pushdown", "client_side": "교차 소스 클라이언트 병합",
                "blocked": "이종 소스 — 조인 차단"}.get(strat, strat or "해석")
    await narrate(NarrateIn(
        kind=kind, role="agent",
        title=f"{desc}  [{strat_ko}]" if strat else desc,
        text=question,
        meta={"cypher": result.get("cypher"), "sqls": result.get("sqls", []),
              "strategy": strat, "semantic": trace, "count": result.get("count"),
              "columns": result.get("columns"), "rows": (result.get("rows") or [])[:8],
              "error": result.get("error"), "alternative": result.get("alternative"),
              "merge_note": result.get("merge_note")}))
    if result.get("ok"):
        verified_queries.append({"question": question,
                                 "cypher": result.get("cypher", ""),
                                 "count": result.get("count", 0)})


def _nlq_response(result: dict, matched: str | None = None) -> dict:
    return {"ok": result.get("ok", False), "matched": matched,
            "question": result.get("question"),
            "cypher": result.get("cypher"),
            "strategy": result.get("strategy"),
            "semantic_trace": _strategy_trace(result),
            "plan": result.get("plan"), "sqls": result.get("sqls", []),
            "columns": result.get("columns", []), "rows": result.get("rows", []),
            "count": result.get("count", 0),
            "error": result.get("error"),
            "alternative": result.get("alternative"),
            "merge_note": result.get("merge_note")}


@app.post("/megs/nlq")
async def megs_nlq(body: NlqIn):
    """자연어 → openCypher → 파싱 → 연합 플래너(소스분할·전략판정·SQL생성) → 실행.

    해석 계층은 openCypher다. 하드코딩 SQL 이 아니라, Cypher 를 시맨틱 레이어로 SQL 로
    컴파일한다. 응답에 질문·cypher·생성 SQL·결과 4단계가 모두 담긴다.
    """
    from megs import nlq_catalog
    if not _semantic_layer:
        return _json({"ok": False,
                      "error": "시맨틱 레이어가 아직 없습니다. 먼저 온톨로지를 승격하세요."}, 400)
    item = nlq_catalog.match(body.question)
    if not item:
        return _json({"ok": False,
                      "error": "질문을 이해하지 못했습니다. 예시 질문을 눌러보세요.",
                      "hint": nlq_catalog.hints()}, 400)
    result = _run_cypher(item["cypher"], body.question)
    await _narrate_nlq(f"자연어→Cypher→SQL · {item['desc']}", body.question, result)
    return _json(_nlq_response(result, item["desc"]))


@app.post("/megs/cypher")
async def megs_cypher(body: CypherIn):
    """openCypher 를 직접 받아 시맨틱 레이어로 SQL 컴파일·실행.

    워크샵 방식: 자연어 질문을 에이전트(Claude)가 openCypher 로 번역해 이 엔드포인트로 보낸다.
    question 을 함께 주면 피드 카드가 '자연어 → Cypher → SQL → 결과' 4단계로 표시된다.
    (question 없이 cypher 만 주면 '그래프 질의 콘솔' 모드로 동작.)
    """
    if not _semantic_layer:
        return _json({"ok": False,
                      "error": "시맨틱 레이어가 아직 없습니다. 먼저 온톨로지를 승격하세요."}, 400)
    q = body.question
    result = _run_cypher(body.cypher, q)
    desc = (f"자연어→Cypher→SQL · {q}" if q else "openCypher 직접 질의")
    # question 이 있으면 카드 텍스트를 자연어로, 없으면 cypher 로
    await _narrate_nlq(desc, q if q else body.cypher, result)
    return _json(_nlq_response(result))


@app.websocket("/ws")
async def ws(websocket: WebSocket):
    await websocket.accept()
    clients.add(websocket)
    await websocket.send_text(json.dumps(
        _init_payload(), ensure_ascii=False, default=str))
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

# 생성된 산출물(보고서 HTML·스냅샷 등)을 브라우저에서 바로 열람
os.makedirs(REPORT_DIR, exist_ok=True)
app.mount("/files", StaticFiles(directory=REPORT_DIR, html=True), name="files")
