"""Offline synthetic report recipe; never an authorization or runtime entrypoint."""

# ruff: noqa: E402 -- locate the existing project, not a second renderer.
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[4] / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))

from app.application.reporting.report_render_service import ReportRenderService
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot import ReportNarrativeSnapshotV1, ReportSnapshot
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer
from scripts.report_skill_visual_audit import _with_updates, build_audit_scenarios

SKILL_ID = "report.generate-governed@1.0.0"
DEMO_KIND = "synthetic_report_demo"
DEMO_NOTICE = "演示数据 · 非真实经营结果"


def build_demo_snapshot() -> ReportSnapshot:
    """An authored analytical example; all figures/claims are synthetic inputs."""
    base = build_audit_scenarios()["01-complete"]
    monthly = [
        ["2026-06", "100", "100", "1000", "200", "20.0"],
        ["2026-07", "120", "108", "1200", "216", "18.0"],
    ]
    products = [
        ["产品 A", "300", "520", "220", "30", "52", "22"],
        ["产品 B", "450", "410", "-40", "135", "123", "-12"],
        ["产品 C", "250", "270", "20", "35", "41", "6"],
    ]
    citations = [
        {"citation_id": "CIT-DEMO-01", "evidence_id": "demo-financials"},
        {"citation_id": "CIT-DEMO-02", "evidence_id": "demo-products"},
        {"citation_id": "CIT-DEMO-03", "evidence_id": "demo-gross-profit-bridge"},
    ]
    prose = [
        (
            "executive",
            "收入增长20%，毛利额仅增长8%",
            "7 月收入达到 1,200 万元，较 6 月增加 200 万元；毛利额从 200 万元增至 216 万元。规模在扩大，但新增收入没有按原有毛利率转化为毛利。关注点应从收入是否增长，转向增长的质量。",
            (0,),
            (),
        ),
        (
            "executive",
            "产品B回落，是本期最值得核查的负向变化",
            "产品 A 和 C 合计新增毛利 28 万元，产品 B 减少 12 万元，最终净增 16 万元。建议优先核查产品 B 的收入回落，同时检查产品 A 的低毛利率增量是否符合经营目标。",
            (1,),
            (),
        ),
        (
            "performance",
            "毛利率回落，抵消了24万元规模增益",
            "以 6 月 20% 的毛利率作为固定比较基准，7 月 1,200 万元收入对应 240 万元毛利；实际只有 216 万元。24 万元差额量化了毛利率回落的影响，但不能据此认定是降价或成本上涨。",
            (0, 2),
            ("trend",),
        ),
        (
            "performance",
            "40 − 24 = 16：毛利增量的算术拆解",
            "规模项：（1,200 − 1,000）× 20% = +40 万元。毛利率项：1,200 ×（18% − 20%）= −24 万元。两项合计 +16 万元，与实际毛利增量一致。该拆解是会计恒等式，不是业务因果识别。",
            (2,),
            ("trend",),
        ),
        (
            "dimension",
            "产品B毛利减少12万元，是主要负向贡献",
            "产品 A 毛利增加 22 万元，产品 C 增加 6 万元，产品 B 减少 12 万元。B 的两期毛利率均为 30%，本例中的毛利减少对应收入从 450 万元降至 410 万元，而不是该产品毛利率下降。",
            (1,),
            ("product",),
        ),
        (
            "dimension",
            "产品A承担主要收入增量，但毛利率仍为10%",
            "A 的收入增加 220 万元，超过公司净增收入 200 万元；B 减少 40 万元、C 增加 20 万元形成抵消。A 两期毛利率均为 10%，低于整体水平；因此只看收入增长，容易忽略不同产品的毛利贡献。",
            (1,),
            ("product",),
        ),
        (
            "governance",
            "优先核查：产品B的收入为什么回落",
            "建议在已授权范围内核对产品 B 的订单减少、取消或延期及确认时点，区分真实需求变化与统计时点差异。复核结果应与收入减少 40 万元、毛利减少 12 万元逐项对齐，再决定是否采取客户或销售动作。",
            (1,),
            (),
        ),
        (
            "governance",
            "持续跟踪：产品A增量是否符合盈利目标",
            "建议在下次经营复盘同时列示 A 的收入、毛利额及毛利率。本例 A 新增收入 220 万元对应毛利增加 22 万元；是否接受该增长结构，需要另行确认预算和经营目标，不能仅凭本表给出调价建议。",
            (1,),
            (),
        ),
    ]
    narratives = []
    for i, (placement, title, body, refs, view_ids) in enumerate(prose, start=1):
        claim_id = f"demo-claim-{i}"
        narratives.append(
            ReportNarrativeSnapshotV1(
                narrative_id=f"demo-narrative-{i}",
                placement=placement,
                title=title,
                body=body,
                claim_text_hash=canonical_sha256({"claim_id": claim_id, "text": body}),
                claim_ids=(claim_id,),
                data_view_ids=view_ids,
                citation_ids=tuple(citations[n]["citation_id"] for n in refs),
                evidence_ids=tuple(citations[n]["evidence_id"] for n in refs),
            )
        )
    return _with_updates(
        base,
        report_id="offline-analytical-report-demo",
        period_start=date(2026, 6, 1),
        metrics_snapshot=[
            {
                "section_id": "summary",
                "items": [
                    {
                        "metric_id": "revenue",
                        "label": "7 月收入",
                        "value": "1200",
                        "display_value": "1,200",
                        "unit": "万元",
                        "comparison_value": "1000",
                        "comparison_rate": "20.0",
                    },
                    {
                        "metric_id": "gross_profit",
                        "label": "7 月毛利额",
                        "value": "216",
                        "display_value": "216",
                        "unit": "万元",
                        "comparison_value": "200",
                        "comparison_rate": "8.0",
                    },
                    {
                        "metric_id": "gross_margin_rate",
                        "label": "7 月毛利率",
                        "value": "18",
                        "display_value": "18.0",
                        "unit": "%",
                        "comparison_value": "20.0",
                    },
                ],
            }
        ],
        narrative="本期收入增长20%，毛利额只增长8%。毛利率由20%降至18%，使新增规模的毛利增益被部分抵消。产品B的毛利减少与产品A的低毛利率增长，是下一步应优先复核的两项变化。",
        charts_snapshot=[
            {
                "section_id": "trend",
                "items": [
                    {
                        "title": "收入与毛利的增长分化（指数：6月=100）",
                        "chart_type": "line",
                        "unit": "指数（6月=100）",
                        "labels": [row[0] for row in monthly],
                        "series": [
                            {"name": "收入指数", "values": [row[1] for row in monthly]},
                            {"name": "毛利指数", "values": [row[2] for row in monthly]},
                        ],
                    }
                ],
            },
            {
                "section_id": "product",
                "items": [
                    {
                        "title": "产品毛利对比：B减少，A与C增加",
                        "chart_type": "bar",
                        "unit": "万元",
                        "labels": [row[0] for row in products],
                        "series": [
                            {
                                "name": "6 月毛利（万元）",
                                "values": [row[4] for row in products],
                            },
                            {
                                "name": "7 月毛利（万元）",
                                "values": [row[5] for row in products],
                            },
                        ],
                    }
                ],
            },
        ],
        tables_snapshot=[
            {
                "section_id": "trend",
                "items": [
                    {
                        "title": "两期对照：指数统一以6月为100；金额单位为万元",
                        "columns": [
                            "月份",
                            "收入指数",
                            "毛利指数",
                            "收入",
                            "毛利额",
                            "毛利率（%）",
                        ],
                        "rows": monthly,
                    }
                ],
            },
            {
                "section_id": "product",
                "items": [
                    {
                        "title": "产品收入与毛利变动明细（单位：万元）",
                        "columns": [
                            "产品",
                            "6月收入",
                            "7月收入",
                            "收入变化",
                            "6月毛利",
                            "7月毛利",
                            "毛利变化",
                        ],
                        "rows": products,
                    }
                ],
            },
        ],
        narratives_snapshot=narratives,
        source_query_ids=[item["evidence_id"] for item in citations],
        source_snapshot={
            "fixture_kind": DEMO_KIND,
            "source_name": DEMO_NOTICE,
            "source_version": "synthetic-analysis-demo-2",
            "limitations": [
                "全部数据与引用为合成演示；毛利额不等同于净利润。",
                "未提供价格、销量及成本明细；算术分解不代表业务因果。",
                "未提供预算与经营目标，不能判断达标或直接制定价格。",
            ],
            "citations": citations,
        },
        metric_versions={
            "revenue": "demo.revenue.v1",
            "gross_profit": "demo.gross-profit.v1",
            "gross_margin_rate": "demo.gross-margin.v1",
        },
    )


def load_demo_snapshot(path: Path) -> ReportSnapshot:
    if path.stat().st_size > 2_000_000:
        raise ValueError("演示快照超过 2 MB，请缩小样例")
    snapshot = ReportSnapshot.model_validate_json(path.read_bytes())
    require_demo(snapshot)
    return snapshot


def require_demo(snapshot: ReportSnapshot) -> None:
    if snapshot.source_snapshot.get("fixture_kind") != DEMO_KIND:
        raise ValueError("此脚本只接受合成演示快照；真实数据请使用受控报告接口")
    if snapshot.source_snapshot.get("source_name") != DEMO_NOTICE:
        raise ValueError("演示来源标记缺失")


def render_demo_html(snapshot: ReportSnapshot):
    require_demo(snapshot)
    model = ReportRenderService().build(
        snapshot
    )  # validates content hash; never reseals input
    html = (
        HtmlReportRenderer()
        .render_export(
            model,
            max_detail_rows=100,
            include_technical_lineage=False,
        )
        .decode("utf-8")
    )
    # Presentation-only audit label. Chromium repeats fixed elements on each PDF page.
    marker = (
        f'<div role="note" style="position:fixed;top:2mm;right:15mm;'
        f'z-index:999;color:#734323;font:10px Microsoft YaHei,sans-serif">{DEMO_NOTICE}</div>'
    )
    return model, html.replace("<body>", "<body>" + marker, 1).encode("utf-8")


def validate_pdf(pdf: bytes, planned_pages: int) -> list[bytes]:
    import fitz

    with fitz.open(stream=pdf, filetype="pdf") as document:
        if document.page_count != planned_pages:
            raise ValueError(
                f"分页校验失败：计划 {planned_pages} 页，实际 {document.page_count} 页"
            )
        previews = []
        for index, page in enumerate(document):
            normalized = re.sub(r"\s+", "", page.get_text())
            if re.sub(r"\s+", "", DEMO_NOTICE) not in normalized:
                raise ValueError(f"第 {index + 1} 页缺少演示标记")
            if index > 0 and f"第{index + 1}/{planned_pages}页" not in normalized:
                raise ValueError(f"第 {index + 1} 页页码不一致")
            previews.append(
                page.get_pixmap(matrix=fitz.Matrix(1.4, 1.4), alpha=False).tobytes(
                    "png"
                )
            )
    return previews


def render_bundle(
    snapshot: ReportSnapshot, output_dir: Path, *, html_only: bool = False
) -> dict:
    model, html = render_demo_html(snapshot)
    counts = set(re.findall(r"第 \d+ / (\d+) 页", html.decode("utf-8")))
    if len(counts) != 1:
        raise ValueError("无法确定逻辑页数")
    planned_pages = int(counts.pop())
    # Never overwrite a prior sample, customer file, or source package.
    output_dir.mkdir(parents=True, exist_ok=False)
    manifest = {
        "skill": SKILL_ID,
        "synthetic": True,
        "online_skill_registered": False,
        "template": f"{model.template_id}@{model.template_version}",
        "planned_pages": planned_pages,
        "pdf_pages": None,
        "status": "rendering",
        "files": [],
    }
    try:
        files = {
            "report.html": html,
            "snapshot.json": snapshot.model_dump_json(indent=2).encode("utf-8"),
        }
        if not html_only:
            pdf = PdfReportRenderer(timeout_seconds=45).render(
                html, expected_text=[model.report.title]
            )
            try:
                previews = validate_pdf(pdf, planned_pages)
            except ValueError:
                # Keep a visibly failed draft for layout diagnosis, never as report.pdf.
                (output_dir / "pagination-failed.pdf").write_bytes(pdf)
                raise
            files["report.pdf"] = pdf
            files["report.xlsx"] = XlsxReportRenderer().render(model)
            files.update(
                {f"page-{i}.png": value for i, value in enumerate(previews, start=1)}
            )
            manifest["pdf_pages"] = len(previews)
        for name, content in files.items():
            with (output_dir / name).open("xb") as target:
                target.write(content)
            manifest["files"].append(
                {"name": name, "sha256": hashlib.sha256(content).hexdigest()}
            )
        manifest["status"] = "html_only" if html_only else "rendered_page_checks_passed"
        manifest["visual_review"] = "required"
    except Exception as exc:
        manifest.update(status="failed", error_type=type(exc).__name__)
        raise
    finally:
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true")
    source.add_argument("--input", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--html-only", action="store_true")
    args = parser.parse_args()
    try:
        snapshot = (
            build_demo_snapshot() if args.demo else load_demo_snapshot(args.input)
        )
        result = render_bundle(snapshot, args.output_dir, html_only=args.html_only)
    except Exception as exc:
        print(f"报告生成失败（{type(exc).__name__}）：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
