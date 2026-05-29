"""M2 — 워크샵 산출물을 파일로 내보내기.
Markdown / HTML 항상 가능. PDF는 weasyprint, docx는 python-docx(둘 다 선택적).
고객 노트북에 라이브러리가 없으면 친절히 대체 안내."""
from __future__ import annotations

import os

from .graph import OntologyGraph
from . import report as rp


def export_all(g: OntologyGraph, outdir: str = "./exports/report",
               title: str = "온톨로지 워크샵 결과",
               verified_queries: list[dict] | None = None,
               open_issues: list[str] | None = None) -> dict:
    os.makedirs(outdir, exist_ok=True)
    md = rp.render_report_md(g, title, verified_queries, True, open_issues)
    html = rp.render_report_html(g, title, verified_queries, True, open_issues)

    md_path = os.path.join(outdir, "workshop_report.md")
    html_path = os.path.join(outdir, "workshop_report.html")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)

    result = {"markdown": md_path, "html": html_path}

    pdf_path = os.path.join(outdir, "workshop_report.pdf")
    try:
        from weasyprint import HTML  # noqa: PLC0415
        HTML(string=html).write_pdf(pdf_path)
        result["pdf"] = pdf_path
    except Exception as e:  # noqa: BLE001
        result["pdf_error"] = (
            f"PDF 생성 불가({e}). HTML을 브라우저에서 인쇄→PDF로 저장하세요.")

    docx_path = os.path.join(outdir, "workshop_report.docx")
    try:
        _export_docx(g, docx_path, title, verified_queries, open_issues)
        result["docx"] = docx_path
    except Exception as e:  # noqa: BLE001
        result["docx_error"] = f"docx 생성 불가({e}). 'pip install python-docx' 필요."

    # 인계서가 참조하는 적재용 익스포트도 함께 생성
    try:
        from . import neptune_export as nx  # noqa: PLC0415
        result["neptune_cypher"] = nx.export_opencypher(
            g, os.path.join(outdir, "neptune.cypher"))
        result["neptune_bulk"] = nx.export_bulk_csv(
            g, os.path.join(outdir, "bulk"))
    except Exception as e:  # noqa: BLE001
        result["neptune_error"] = str(e)

    return result


def _export_docx(g: OntologyGraph, path: str, title: str,
                 verified_queries: list[dict] | None,
                 open_issues: list[str] | None = None) -> None:
    from docx import Document  # noqa: PLC0415
    from docx.shared import Pt, RGBColor  # noqa: PLC0415

    md = rp.render_report_md(g, title, verified_queries, True, open_issues)
    doc = Document()
    # 기본 폰트(한글 대응)
    style = doc.styles["Normal"]
    style.font.name = "Malgun Gothic"
    style.font.size = Pt(10.5)

    for raw in md.split("\n"):
        line = raw.rstrip()
        if line.startswith("# "):
            doc.add_heading(_plain(line[2:]), level=0)
        elif line.startswith("## "):
            doc.add_heading(_plain(line[3:]), level=1)
        elif line.startswith("### "):
            doc.add_heading(_plain(line[4:]), level=2)
        elif line.startswith("```"):
            continue
        elif line.startswith("- ") or line.startswith("  - "):
            doc.add_paragraph(_plain(line.lstrip(" -")), style="List Bullet")
        elif line.startswith("> "):
            p = doc.add_paragraph(_plain(line[2:]))
            p.runs[0].italic = True
        elif line.strip():
            doc.add_paragraph(_plain(line))
    doc.save(path)


def _plain(s: str) -> str:
    """docx 본문용: 마크다운 강조/코드 기호 제거."""
    return s.replace("**", "").replace("`", "")
