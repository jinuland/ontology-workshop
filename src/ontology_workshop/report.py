"""M2 — 워크샵 산출물 3종 생성기.
  1) 워크샵 서머리   2) AWS 구축 아키텍처 제안   3) 데이터 준비 상태
Markdown / HTML 두 포맷으로 렌더. PDF·docx는 report_export.py에서 변환.
"""
from __future__ import annotations

import datetime as _dt
import html as _html

from .graph import OntologyGraph
from . import skills as sk


def _now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------------------
# 1) 워크샵 서머리
# ---------------------------------------------------------------------------
def summary_section(g: OntologyGraph, verified_queries: list[dict] | None = None) -> str:
    tb = g.tbox()
    snap = g.snapshot()
    ents = tb["entities"]
    rels = tb["relations"]
    lines = [
        "## 1. 워크샵 서머리",
        "",
        f"- 생성 시각: {_now()}",
        f"- 정의된 엔티티(T-Box): **{len(ents)}종**",
        f"- 정의된 관계(T-Box): **{len(rels)}종**",
        f"- 적재된 인스턴스(A-Box): 노드 {len(snap['nodes'])} · 엣지 {len(snap['edges'])}",
        "",
        "### 엔티티",
        "",
    ]
    for name, et in ents.items():
        props = ", ".join(et["properties"].keys()) or "—"
        lines.append(f"- **{name}** (키: `{et['primary_key']}`) · 속성: {props}")
    lines += ["", "### 관계", ""]
    for name, rt in rels.items():
        lines.append(f"- **{rt['src']}** —`{name}`({rt.get('cardinality','N:M')})→ **{rt['dst']}**")

    lines += ["", "### 검증된 질의 (설득 증거)", ""]
    if verified_queries:
        for vq in verified_queries:
            lines.append(f"- Q: {vq['question']}")
            lines.append(f"  - `{vq['cypher']}`")
            lines.append(f"  - 결과 {vq.get('count', 0)}건")
    else:
        lines.append("- (워크샵 중 검증한 질의가 여기에 기록됩니다)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 2) AWS 구축 아키텍처 제안
# ---------------------------------------------------------------------------
def aws_architecture_section(g: OntologyGraph) -> str:
    tb = g.tbox()
    n_ent = len(tb["entities"])
    n_rel = len(tb["relations"])
    # 규모 추정으로 Neptune 옵션 가이드
    if n_ent <= 8:
        neptune = ("Amazon Neptune Database (db.r6g.large 1개 + 읽기 복제 1개) — "
                   "PoC·중소 규모에 충분")
    else:
        neptune = ("Amazon Neptune Database (db.r6g.xlarge 이상, Multi-AZ) "
                   "또는 분석 위주라면 Neptune Analytics 병행 검토")
    return "\n".join([
        "## 2. AWS 구축 아키텍처 제안",
        "",
        "워크샵에서 검증한 property graph 온톨로지를 그대로 운영 환경으로 승격하는 구성.",
        "로컬에서 작성한 openCypher가 Neptune에서 동작하도록 설계됨.",
        "",
        "### 핵심 구성요소",
        "",
        f"- **그래프 DB:** {neptune}",
        "  - 로컬 Kùzu에서 익스포트한 openCypher / Bulk Loader CSV로 초기 적재",
        "  - 쿼리 인터페이스: openCypher (워크샵 쿼리 호환)",
        "- **데이터 적재:** S3(원천 CSV/Parquet) → Neptune Bulk Loader, "
        "증분은 AWS Glue 또는 Lambda 기반 ETL",
        "- **API 계층:** API Gateway + Lambda(또는 ECS/Fargate)로 그래프 질의 노출",
        "- **에이전트/추론(선택):** Amazon Bedrock AgentCore — "
        "자연어 질문 → openCypher 변환 → Neptune 질의 → 응답",
        "- **시각화/BI:** 운영 대시보드는 본 워크샵 뷰어를 확장하거나 "
        "Amazon QuickSight·Graph Explorer 연계",
        "",
        "### 데이터 흐름",
        "```",
        "원천 데이터(S3) ──► Glue/Lambda ETL ──► Neptune (openCypher)",
        "                                          │",
        "    사용자/에이전트 ◄── API GW + Lambda ◄──┤",
        "                  ◄── Bedrock AgentCore ◄──┘ (NL→Cypher)",
        "```",
        "",
        "### 한국 고객 컴플라이언스",
        "- 개인정보·생체정보 포함 시 **PIPA / ISMS-P** 준수 트랙 필요",
        "- 리전: ap-northeast-2(서울) 우선, 데이터 거주성 요건 확인",
        "- 민감정보는 적재 전 비식별화/암호화(KMS) 적용 검토",
        "",
        f"> 현재 온톨로지 규모(엔티티 {n_ent}, 관계 {n_rel}) 기준 초기 제안이며, "
        "실데이터 볼륨·동시성·SLA에 따라 인스턴스 사이징은 기술 미팅에서 확정.",
    ])


# ---------------------------------------------------------------------------
# 3) 데이터 준비 상태
# ---------------------------------------------------------------------------
def data_readiness_section(g: OntologyGraph) -> str:
    ents = list(g.entity_types.keys())
    # map_data_sources 스킬(오프라인 mock 경로)로 보유/미보유 분류
    res = sk._mock_sources("", {"entities": ents})
    avail = res["available"]
    tbs = res["to_be_sourced"]
    total = len(ents) or 1
    ready_pct = round(len(avail) / total * 100)
    lines = [
        "## 3. 데이터 준비 상태",
        "",
        f"- 준비도(추정): **{ready_pct}%** ({len(avail)}/{total} 엔티티가 기존 시스템에 존재 추정)",
        "",
        "### 보유 추정 (스키마 매핑 대상)",
        "",
    ]
    if avail:
        for a in avail:
            lines.append(f"- **{a['entity']}** ← {a['source']} · 예상 스키마: `{a['schema']}`")
    else:
        lines.append("- (해당 없음)")
    lines += ["", "### 신규 마련 필요", ""]
    if tbs:
        for t in tbs:
            lines.append(f"- **{t['entity']}** — {t['note']}")
    else:
        lines.append("- (없음 — 모든 엔티티가 기존 데이터로 커버 추정)")
    lines += [
        "",
        "### 다음 액션",
        "- 보유 데이터: 실제 테이블 스키마와 키 매핑 확인(기술 미팅)",
        "- 미보유 데이터: 수집 주체·주기·포맷 정의, 신규 파이프라인 범위 산정",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 통합 렌더
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 4) 기술 미팅 인계서 (M3)
# ---------------------------------------------------------------------------
def handover_section(g: OntologyGraph, open_issues: list[str] | None = None) -> str:
    tb = g.tbox()
    ents, rels = tb["entities"], tb["relations"]
    lines = [
        "## 4. 기술 미팅 인계서",
        "",
        "워크샵 합의 내용을 기술팀이 바로 이어받을 수 있도록 정리한 항목.",
        "",
        "### 4.1 확정 스키마 (T-Box)",
        "",
        "**엔티티**",
        "",
    ]
    for name, et in ents.items():
        props = ", ".join(f"{k}:{v}" for k, v in et["properties"].items()) or "—"
        lines.append(f"- `{name}` (PK: {et['primary_key']}) — {props}")
    lines += ["", "**관계**", ""]
    for name, rt in rels.items():
        rprops = ", ".join(rt["properties"].keys())
        suffix = f" · 속성: {rprops}" if rprops else ""
        lines.append(f"- `{name}`: ({rt['src']})→({rt['dst']}) "
                     f"[{rt.get('cardinality','N:M')}]{suffix}")

    lines += [
        "",
        "### 4.2 익스포트 산출물 (적재용)",
        "- `exports/neptune.cypher` — openCypher CREATE 스크립트 (소규모 직접 적재용)",
        "- `exports/bulk/nodes.csv`, `exports/bulk/edges.csv` — Neptune Bulk Loader 포맷",
        "- 적재 절차: S3 업로드 → Neptune Bulk Loader 또는 openCypher 실행",
        "",
        "### 4.3 데이터 매핑 액션 아이템",
        "- 보유 데이터: 운영 DB 실제 테이블·키 ↔ 엔티티 PK 매핑 확정",
        "- 미보유 데이터: 수집 주체/주기/포맷 정의, 신규 파이프라인 범위 산정",
        "- 키 정합성: 엔티티 간 조인 키(예: 외래키 ↔ 관계 src/dst) 검증",
        "",
        "### 4.4 검증 포인트 (기술팀 확인)",
        "- 로컬 openCypher → Neptune 호환성 확인 (함수·인덱스·일부 절 차이 가능)",
        "- 쿼리 성능: 워크샵 검증 질의를 실데이터 볼륨에서 재측정",
        "- 동시성·SLA에 따른 Neptune 인스턴스 사이징 확정",
        "",
        "### 4.5 오픈 이슈",
        "",
    ]
    issues = list(open_issues or [])
    # 자동 감지 이슈
    if any("note" in rt["properties"] or "text" in str(rt["properties"]).lower()
           for rt in rels.values()):
        pass
    if not issues:
        issues = [
            "OWL 추론 요건 여부 — 필요 시 트리플스토어 병행 검토(현재 범위 밖)",
            "민감/개인정보 비식별화 정책 — 적재 전 마스킹 범위 합의 필요",
            "리모트(Neptune) 라이브 쿼리 연결 시점",
        ]
    for it in issues:
        lines.append(f"- {it}")
    return "\n".join(lines)


def render_report_md(g: OntologyGraph, title: str = "온톨로지 워크샵 결과",
                     verified_queries: list[dict] | None = None,
                     include_handover: bool = True,
                     open_issues: list[str] | None = None) -> str:
    parts = [
        f"# {title}",
        f"_생성: {_now()} · OntoForge_",
        summary_section(g, verified_queries),
        aws_architecture_section(g),
        data_readiness_section(g),
    ]
    if include_handover:
        parts.append(handover_section(g, open_issues))
    return "\n\n".join(parts)


def render_report_html(g: OntologyGraph, title: str = "온톨로지 워크샵 결과",
                       verified_queries: list[dict] | None = None,
                       include_handover: bool = True,
                       open_issues: list[str] | None = None) -> str:
    md = render_report_md(g, title, verified_queries, include_handover, open_issues)
    body = _md_to_html(md)
    return _HTML_TMPL.replace("{{TITLE}}", _html.escape(title)).replace("{{BODY}}", body)


def _md_to_html(md: str) -> str:
    """경량 Markdown→HTML (헤더/리스트/코드/볼드)."""
    out, in_ul, in_code = [], False, False
    for raw in md.split("\n"):
        line = raw.rstrip()
        if line.strip() == "```":
            if in_code:
                out.append("</pre>"); in_code = False
            else:
                if in_ul: out.append("</ul>"); in_ul = False
                out.append("<pre>"); in_code = True
            continue
        if in_code:
            out.append(_html.escape(line)); continue
        line = _inline(line)
        if line.startswith("# "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<h1>{line[2:]}</h1>")
        elif line.startswith("## "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<h2>{line[3:]}</h2>")
        elif line.startswith("### "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<h3>{line[4:]}</h3>")
        elif line.startswith("- ") or line.startswith("  - "):
            if not in_ul: out.append("<ul>"); in_ul = True
            out.append(f"<li>{line.lstrip(' -')}</li>")
        elif line.startswith("> "):
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<blockquote>{line[2:]}</blockquote>")
        elif not line:
            if in_ul: out.append("</ul>"); in_ul = False
        else:
            if in_ul: out.append("</ul>"); in_ul = False
            out.append(f"<p>{line}</p>")
    if in_ul: out.append("</ul>")
    if in_code: out.append("</pre>")
    return "\n".join(out)


def _inline(s: str) -> str:
    import re
    s = _html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


_HTML_TMPL = """<!DOCTYPE html><html lang="ko"><head><meta charset="UTF-8">
<title>{{TITLE}}</title><style>
body{font-family:-apple-system,'Segoe UI','Malgun Gothic',sans-serif;max-width:820px;
margin:40px auto;padding:0 20px;color:#1a2230;line-height:1.65}
h1{border-bottom:3px solid #34d3a6;padding-bottom:8px}
h2{margin-top:34px;color:#0e7a5f;border-left:4px solid #34d3a6;padding-left:10px}
h3{margin-top:22px;color:#2b3a4f}
code{background:#eef3f1;padding:2px 6px;border-radius:4px;font-size:.9em}
pre{background:#0d1117;color:#e8eef6;padding:14px;border-radius:8px;overflow:auto;font-size:.85em}
blockquote{border-left:4px solid #c7d2da;margin:14px 0;padding:6px 14px;color:#56657a;background:#f6f8fa}
ul{padding-left:22px}li{margin:3px 0}
</style></head><body>{{BODY}}</body></html>"""
