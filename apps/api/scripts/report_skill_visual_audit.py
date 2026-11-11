"""Generate offline visual-audit artifacts for the incubated report Skills.

The fixtures are synthetic and never access runtime services or customer data.
Every output is rendered from one immutable ``ReportSnapshot`` through the
existing production report rendering boundary.
"""

# ruff: noqa: E402 -- direct execution adds apps/api before app imports.

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from typing import Any

import fitz

API_ROOT = Path(__file__).resolve().parents[1]
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from app.application.reporting.report_render_service import ReportRenderService
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot import (
    ReportNarrativeSnapshotV1,
    ReportSnapshot,
    report_governance_snapshot,
    snapshot_content_hash,
)
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer
from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer
from app.infrastructure.reporting.xlsx_renderer import XlsxReportRenderer

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
FIXED_AT = datetime(2026, 8, 11, 15, 0, tzinfo=SHANGHAI)


def build_audit_scenarios() -> dict[str, ReportSnapshot]:
    """Return three governed, synthetic snapshots for visual acceptance."""

    complete = _complete_snapshot()
    limited = _with_updates(
        complete,
        report_id="report-skill-audit-limited",
        metrics_snapshot=[
            {
                "section_id": "summary",
                "items": [
                    item
                    for item in complete.metrics_snapshot[0]["items"]
                    if item["metric_id"] != "return_rate"
                ],
            }
        ],
        narrative=(
            "本报告使用合成审计快照。2026 年 7 月收入为 1,200 万元，毛利率为 18%。"
            "退货率快照不完整，因此未展示退货率事实、趋势或建议。"
        ),
        narratives_snapshot=[
            item for item in complete.narratives_snapshot if item.title != "退货率只展示当前状态"
        ],
        source_snapshot={
            **complete.source_snapshot,
            "limitations": [
                "退货率快照截至 2026-07-31 仍不完整，报告未补造该指标",
                "本页全部数值均为离线合成审计数据，不代表真实经营结果。",
            ],
        },
    )
    degraded = _with_updates(
        complete,
        report_id="report-skill-audit-chart-degraded",
        charts_snapshot=[],
        narrative=(
            "本报告使用合成审计快照。月度收入趋势本页采用数据表呈现，"
            "以保留各期数值并保障阅读准确性。"
        ),
        source_snapshot={
            **complete.source_snapshot,
            "limitations": [
                "月度收入趋势采用数据表呈现，以保留各期数值并保障阅读准确性",
                "本页全部数值均为离线合成审计数据，不代表真实经营结果。",
            ],
            "anomaly_observations": [
                {
                    "label": "图表降级",
                    "fact": "构成图无法忠实表达有序时间趋势，已保留冻结表格。",
                    "evidence": "evidence-audit-monthly-revenue",
                }
            ],
        },
    )
    return {
        "01-complete": complete,
        "02-limited": limited,
        "03-chart-degraded": degraded,
    }


def render_audit_bundle(
    output_dir: Path,
    *,
    include_pdf: bool = True,
    include_xlsx: bool = True,
) -> dict[str, Any]:
    """Render a self-contained audit bundle and return its manifest."""

    output_dir.mkdir(parents=True, exist_ok=True)
    service = ReportRenderService()
    html_renderer = HtmlReportRenderer()
    pdf_renderer = PdfReportRenderer(timeout_seconds=45)
    xlsx_renderer = XlsxReportRenderer()
    entries: list[dict[str, Any]] = []

    for slug, snapshot in build_audit_scenarios().items():
        model = service.build(snapshot)
        html = _normalize_html_bytes(html_renderer.render_export(model, max_detail_rows=100))
        html_path = output_dir / f"{slug}.html"
        html_path.write_bytes(html)
        files: dict[str, Any] = {
            "html": _file_record(html_path, html),
        }

        if include_pdf:
            pdf = pdf_renderer.render(html, expected_text=[model.report.title])
            pdf_path = output_dir / f"{slug}.pdf"
            pdf_path.write_bytes(pdf)
            with fitz.open(stream=pdf, filetype="pdf") as document:
                pdf_pages = document.page_count
                preview_records = []
                for page_index in range(min(5, pdf_pages)):
                    preview = (
                        document[page_index]
                        .get_pixmap(
                            matrix=fitz.Matrix(1.6, 1.6),
                            alpha=False,
                        )
                        .tobytes("png")
                    )
                    preview_path = output_dir / f"{slug}-page-{page_index + 1}.png"
                    preview_path.write_bytes(preview)
                    preview_records.append(_file_record(preview_path, preview))
            files["pdf"] = {**_file_record(pdf_path, pdf), "pages": pdf_pages}
            files["preview_pngs"] = preview_records

        if include_xlsx:
            xlsx = xlsx_renderer.render(model)
            xlsx_path = output_dir / f"{slug}.xlsx"
            xlsx_path.write_bytes(xlsx)
            files["xlsx"] = _file_record(xlsx_path, xlsx)

        entries.append(
            {
                "scenario": slug,
                "report_id": snapshot.report_id,
                "snapshot_content_hash": snapshot.content_hash,
                "render_input_hash": model.render_input_hash,
                "files": files,
            }
        )

    manifest = {
        "status": "PASS",
        "fixture_kind": "synthetic_governed_report_snapshot",
        "external_network": False,
        "runtime_integration": True,
        "scenarios": entries,
    }
    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "index.html").write_text(_index_html(entries), encoding="utf-8")
    return manifest


def _normalize_html_bytes(document: bytes) -> bytes:
    """Keep generated text artifacts stable and free of line-end whitespace."""

    text = document.decode("utf-8")
    return ("\n".join(line.rstrip() for line in text.splitlines()) + "\n").encode("utf-8")


def _complete_snapshot() -> ReportSnapshot:
    monthly_rows = [
        ["2026-02", "860", "19.2"],
        ["2026-03", "910", "19.0"],
        ["2026-04", "980", "18.7"],
        ["2026-05", "1040", "18.5"],
        ["2026-06", "1000", "20.0"],
        ["2026-07", "1200", "18.0"],
    ]
    product_rows = [
        ["产品 A", "520", "43.3"],
        ["产品 B", "410", "34.2"],
        ["产品 C", "270", "22.5"],
    ]
    metrics = [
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
                    "metric_id": "gross_margin_rate",
                    "label": "7 月毛利率",
                    "value": "18.0",
                    "display_value": "18.0",
                    "unit": "%",
                    "comparison_value": "20.0",
                    "comparison_rate": "-10.0",
                },
                {
                    "metric_id": "return_rate",
                    "label": "7 月退货率",
                    "value": "3.2",
                    "display_value": "3.2",
                    "unit": "%",
                },
            ],
        }
    ]
    charts = [
        {
            "section_id": "trend",
            "items": [
                {
                    "title": "近 6 个月收入趋势",
                    "chart_type": "line",
                    "labels": [row[0] for row in monthly_rows],
                    "series": [
                        {
                            "name": "收入",
                            "values": [row[1] for row in monthly_rows],
                        }
                    ],
                    "unit": "万元",
                }
            ],
        },
        {
            "section_id": "product",
            "items": [
                {
                    "title": "7 月产品收入结构",
                    "chart_type": "bar",
                    "series": [{"data": product_rows}],
                }
            ],
        },
    ]
    tables = [
        {
            "section_id": "trend",
            "items": [
                {
                    "title": "月度经营指标",
                    "columns": ["月份", "收入（万元）", "毛利率（%）"],
                    "rows": monthly_rows,
                }
            ],
        },
        {
            "section_id": "product",
            "items": [
                {
                    "title": "7 月产品收入结构",
                    "columns": ["产品", "收入（万元）", "收入占比（%）"],
                    "rows": product_rows,
                }
            ],
        },
    ]
    snapshot = ReportSnapshot(
        report_id="report-skill-audit-complete",
        report_type="analysis_result",
        period_type="custom",
        period_start=date(2026, 2, 1),
        period_end=date(2026, 7, 31),
        data_as_of=FIXED_AT,
        template_id="sales_summary",
        template_version="1.0",
        metrics_snapshot=metrics,
        charts_snapshot=charts,
        tables_snapshot=tables,
        narrative=(
            "本报告使用合成审计快照。2026 年 7 月收入为 1,200 万元，"
            "相对 6 月的已验证比较率为 20.0%；毛利率为 18.0%，退货率为 3.2%。"
            "报告不对变化原因作未经证据支持的解释。"
        ),
        source_query_ids=[
            "evidence-audit-monthly-revenue",
            "evidence-audit-margin",
            "evidence-audit-product-structure",
        ],
        source_snapshot={
            "source_name": "Synthetic governed audit fixture",
            "source_version": "audit-v1",
            "limitations": ["本页全部数值均为离线合成审计数据，不代表真实经营结果。"],
            "citations": [
                {
                    "citation_id": "CIT-AUDIT-001",
                    "evidence_id": "evidence-audit-monthly-revenue",
                },
                {
                    "citation_id": "CIT-AUDIT-002",
                    "evidence_id": "evidence-audit-margin",
                },
                {
                    "citation_id": "CIT-AUDIT-003",
                    "evidence_id": "evidence-audit-product-structure",
                },
            ],
            "report_narratives": [
                {
                    "placement": "executive",
                    "audience": "management",
                    "title": "从结果看：收入在 7 月恢复增长",
                    "body": (
                        "收入经历 2—5 月连续增长、6 月短暂回落后，在 7 月回升至阶段高点。"
                        "当前序列能够确认增长恢复，但不足以推断后续月份仍将延续同等增幅。"
                    ),
                    "evidence_refs": ["evidence-audit-monthly-revenue"],
                },
                {
                    "placement": "executive",
                    "audience": "management",
                    "title": "从质量看：规模与盈利需要分开评价",
                    "body": (
                        "7 月收入增长与毛利率低于比较期同时出现。评价本期结果时应同时关注"
                        "收入贡献和毛利贡献，避免单一规模指标掩盖盈利质量变化。"
                    ),
                    "evidence_refs": [
                        "evidence-audit-monthly-revenue",
                        "evidence-audit-margin",
                    ],
                },
                {
                    "placement": "performance",
                    "audience": "management",
                    "title": "增长节奏",
                    "body": (
                        "六个月序列整体向上但并非单向增长。6 月回落、7 月回升，因此本期更适合"
                        "描述为回升至阶段高点，而不是持续加速。"
                    ),
                    "evidence_refs": ["evidence-audit-monthly-revenue"],
                },
                {
                    "placement": "performance",
                    "audience": "management",
                    "title": "指标联读",
                    "body": (
                        "收入趋势与毛利率需要同步呈现；在缺少价格、折扣、成本和产品组合证据时，"
                        "不判断毛利率变化由哪一项造成。"
                    ),
                    "evidence_refs": ["evidence-audit-margin"],
                },
                {
                    "placement": "product",
                    "audience": "management",
                    "title": "产品收入保持多层分布",
                    "body": (
                        "产品 A、B、C 分别贡献本期收入的 43.3%、34.2% 和 22.5%。"
                        "当前数据可以描述收入结构，但不评价产品结构是否改善。"
                    ),
                    "evidence_refs": ["evidence-audit-product-structure"],
                },
                {
                    "placement": "product",
                    "audience": "management",
                    "title": "前两类产品贡献占比较高",
                    "body": (
                        "产品 A 与产品 B 合计贡献本期收入的 77.5%。该结果说明当前收入主要集中在"
                        "前两类产品，但缺少比较期和毛利贡献数据，不判断集中度变化及盈利影响。"
                    ),
                    "evidence_refs": ["evidence-audit-product-structure"],
                },
                {
                    "placement": "governance",
                    "audience": "management",
                    "title": "收入与毛利率需要联合阅读",
                    "body": (
                        "收入描述经营规模，毛利率描述单位收入的毛利水平。二者方向分化时应分别"
                        "呈现，不能用其中一项替代另一项。"
                    ),
                    "evidence_refs": [
                        "evidence-audit-monthly-revenue",
                        "evidence-audit-margin",
                    ],
                },
                {
                    "placement": "governance",
                    "audience": "management",
                    "title": "退货率只展示当前状态",
                    "body": (
                        "退货率当前值为 3.2%，但没有相同口径的比较期数据，因此只能回答本期值，"
                        "不能判断是否改善。"
                    ),
                    "evidence_refs": ["evidence-audit-margin"],
                },
            ],
            "anomaly_observations": [
                {
                    "label": "毛利率变化",
                    "fact": "7 月毛利率为 18.0%，已验证比较期数值为 20.0%。",
                    "evidence": "evidence-audit-margin",
                }
            ],
            "management_follow_ups": [
                {
                    "priority": "中",
                    "fact": "7 月收入为 1,200 万元，毛利率为 18.0%。",
                    "evidence": "evidence-audit-monthly-revenue + evidence-audit-margin",
                    "confirmation": "请业务所有者结合已授权经营背景确认收入增长与毛利率变化的业务原因。",
                }
            ],
        },
        metric_versions={
            "revenue": "metric.revenue.v1",
            "gross_margin_rate": "metric.gross_margin_rate.v1",
            "return_rate": "metric.return_rate.v1",
        },
        trace_id="trace-report-skill-audit",
        release_id="report-skill-incubation-v1",
        created_at=FIXED_AT,
        created_by="offline-audit-fixture",
        created_by_role="owner",
        content_hash="pending",
    )
    raw_narratives = snapshot.source_snapshot.get("report_narratives", [])
    return _seal(
        snapshot.model_copy(
            update={
                "narratives_snapshot": _typed_audit_narratives(raw_narratives),
                "source_snapshot": {
                    key: value
                    for key, value in snapshot.source_snapshot.items()
                    if key != "report_narratives"
                },
            }
        )
    )


def _typed_audit_narratives(raw: object) -> list[ReportNarrativeSnapshotV1]:
    if not isinstance(raw, list):
        return []
    citation_by_evidence = {
        "evidence-audit-monthly-revenue": "CIT-AUDIT-001",
        "evidence-audit-margin": "CIT-AUDIT-002",
        "evidence-audit-product-structure": "CIT-AUDIT-003",
    }
    result: list[ReportNarrativeSnapshotV1] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        evidence_ids = tuple(str(value) for value in item.get("evidence_refs", []))
        placement = str(item.get("placement"))
        result.append(
            ReportNarrativeSnapshotV1(
                narrative_id=f"audit-narrative-{index}",
                placement="dimension" if placement == "product" else placement,
                title=str(item["title"]),
                body=str(item["body"]),
                claim_text_hash=canonical_sha256(
                    {"claim_id": f"audit-claim-{index}", "text": str(item["body"])}
                ),
                claim_ids=(f"audit-claim-{index}",),
                data_view_ids=(
                    ("product",)
                    if placement == "product"
                    else ("revenue-trend",)
                    if placement == "performance"
                    else ()
                ),
                citation_ids=tuple(citation_by_evidence[value] for value in evidence_ids),
                evidence_ids=evidence_ids,
            )
        )
    return result


def _with_updates(snapshot: ReportSnapshot, **updates: Any) -> ReportSnapshot:
    updated = snapshot.model_copy(update={**updates, "content_hash": "pending"}, deep=True)
    return _seal(updated)


def _seal(snapshot: ReportSnapshot) -> ReportSnapshot:
    content_hash = snapshot_content_hash(
        snapshot.metrics_snapshot,
        snapshot.charts_snapshot,
        snapshot.tables_snapshot,
        snapshot.narrative,
        report_governance_snapshot(snapshot),
    )
    sealed = snapshot.model_copy(update={"content_hash": content_hash})
    # model_copy intentionally skips validation; the audit fixture must cross
    # the same typed boundary as a persisted/runtime ReportSnapshot.
    return ReportSnapshot.model_validate(sealed.model_dump(mode="python"))


def _file_record(path: Path, content: bytes) -> dict[str, Any]:
    return {
        "name": path.name,
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }


def _index_html(entries: list[dict[str, Any]]) -> str:
    cards = []
    labels = {
        "01-complete": ("完整数据", "审计全部章节、趋势图、结构表和证据追溯。"),
        "02-limited": ("部分缺失", "审计缺失指标是否显式披露且没有被补造。"),
        "03-chart-degraded": ("图表降级", "审计不适合的图表是否降级为可访问数据表。"),
    }
    for entry in entries:
        slug = entry["scenario"]
        title, summary = labels[slug]
        links = [
            f'<a href="{escape(entry["files"][kind]["name"])}">{kind.upper()}</a>'
            for kind in ("html", "pdf", "xlsx")
            if kind in entry["files"]
        ]
        cards.append(
            f"<article><span>{escape(slug)}</span><h2>{escape(title)}</h2>"
            f"<p>{escape(summary)}</p><nav>{''.join(links)}</nav></article>"
        )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>报表 Skill 离线视觉审计</title><style>
:root{{--bg:#f7f5ef;--surface:#fffefa;--border:#e1dccf;--text:#242621;--sub:#6f6f66;--brand:#2f6d55;--soft:#e8f2ee}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
main{{width:min(1080px,calc(100% - 40px));margin:64px auto}}header{{max-width:760px}}header span,article>span{{color:var(--brand);font-size:11px;font-weight:800;letter-spacing:.1em}}
h1{{margin:10px 0 8px;font-size:34px}}header p,article p{{color:var(--sub)}}section{{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:32px}}
article{{border:1px solid var(--border);border-radius:12px;background:var(--surface);padding:22px;box-shadow:0 12px 30px rgba(44,42,35,.05)}}h2{{margin:8px 0 4px;font-size:20px}}
nav{{display:flex;flex-wrap:wrap;gap:8px;margin-top:22px}}a{{border:1px solid rgba(47,109,85,.28);border-radius:7px;background:var(--soft);padding:7px 11px;color:var(--brand);font-weight:750;text-decoration:none}}
footer{{margin-top:24px;border-left:3px solid var(--brand);padding:10px 14px;color:var(--sub)}}@media(max-width:760px){{section{{grid-template-columns:1fr}}main{{margin:32px auto}}}}
</style></head><body><main><header><span>OFFLINE AUDIT BUNDLE</span><h1>报表 Skill 离线视觉审计</h1><p>三个样例均来自合成冻结快照，并通过项目现有正式渲染链生成。选择 HTML 查看页面，选择 PDF 检查打印分页，选择 XLSX 检查数据交付。</p></header>
<section>{"".join(cards)}</section><footer>审计样例不连接生产数据库，不代表真实经营结果，也不表示 Skill 已接入运行时。</footer></main></body></html>"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--html-only", action="store_true")
    args = parser.parse_args()
    manifest = render_audit_bundle(
        args.output_dir,
        include_pdf=not args.html_only,
        include_xlsx=not args.html_only,
    )
    print(json.dumps(manifest, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
