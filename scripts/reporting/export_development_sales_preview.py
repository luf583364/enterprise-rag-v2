"""Export explicitly authorized validation snapshots as aggregate-only static HTML.

This local Delivery consumer never bootstraps the application or queries a business
source. Remove the generated development-sales directory to withdraw publication.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.application.reporting.report_render_service import ReportRenderService  # noqa: E402
from app.application.delivery.report_snapshot_v3_projection import _BUSINESS_LABELS  # noqa: E402
from app.domain.analytics.metric_registry import SMOKE_METRICS  # noqa: E402
from app.domain.reporting.render_model import FrozenDetailModel, ReportRenderModel  # noqa: E402
from app.domain.reporting.snapshot import ReportSnapshot  # noqa: E402
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore  # noqa: E402
from app.infrastructure.reporting.html_renderer import HtmlReportRenderer  # noqa: E402

MARKER = "<!-- enterprise-rag-development-sales-preview.v1 -->"
METRICS = frozenset(item.metric_id for item in SMOKE_METRICS if item.status == "ready")
TIME_COLUMNS = {"period", "date", "month", "quarter", "year", "time"}
TIME_LABEL = re.compile(r"\d{4}(?:[-/年]\d{1,2}(?:[-/月]\d{1,2}日?)?|[- ]?Q[1-4]|年)?")
NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")
MAX_REPORTS = 8
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024


def metric_ids(snapshot: ReportSnapshot) -> frozenset[str]:
    return frozenset(
        [*snapshot.metric_versions]
        + [
            str(item.get("metric_id", ""))
            for group in snapshot.metrics_snapshot
            for item in group.get("items", [])
        ]
        + [
            str(value)
            for plan in snapshot.plans_snapshot
            for value in plan.get("metric_ids", [])
        ]
    )


def eligible(snapshot: object) -> bool:
    if type(snapshot) is not ReportSnapshot:
        return False
    source = snapshot.source_snapshot
    ids = metric_ids(snapshot)
    return (
        source.get("source_profile") == "validation_snapshot"
        and source.get("production_binding_enabled") is False
        and snapshot.period_start <= snapshot.period_end <= snapshot.data_as_of.date()
        and bool(ids)
        and ids <= METRICS
        and all(
            set(plan.get("dimension_ids") or []) <= {"time"}
            and not plan.get("filters")
            and not plan.get("product_master_id")
            and not plan.get("source_product_ids")
            for plan in snapshot.plans_snapshot
        )
    )


def read_snapshots(state_db: Path) -> list[ReportSnapshot]:
    uri = state_db.resolve(strict=True).as_uri() + "?mode=ro"

    def connection():
        result = sqlite3.connect(uri, uri=True)
        result.execute("PRAGMA query_only=ON")
        return result

    engine = create_engine("sqlite://", creator=connection)
    try:
        results = SqliteReportStore(sessionmaker(engine)).list_snapshot_results()
        snapshots = [result.snapshot for result in results if eligible(result.snapshot)]
    finally:
        engine.dispose()
    snapshots.sort(
        key=lambda item: (
            item.period_end,
            len(metric_ids(item)),
            item.created_at,
            item.report_id,
        ),
        reverse=True,
    )
    unique: dict[tuple, ReportSnapshot] = {}
    for snapshot in snapshots:
        unique.setdefault(
            (snapshot.period_start, snapshot.period_end, metric_ids(snapshot)), snapshot
        )
    return list(unique.values())[:MAX_REPORTS]


def aggregate_model(snapshot: ReportSnapshot) -> ReportRenderModel:
    """Omit detail and free prose; retain only frozen numeric/time aggregates."""
    if not eligible(snapshot):
        raise ValueError(
            "snapshot is outside the authorized development publication scope"
        )
    model = ReportRenderService().build(snapshot)  # validates the original sealed hash
    tables = []
    for table in model.tables:
        if (
            table.is_detail
            or not table.columns
            or not set(table.columns) <= METRICS | TIME_COLUMNS
        ):
            continue
        if not all(
            len(row) == len(table.columns)
            and all(
                value is None
                or bool(
                    (TIME_LABEL if column in TIME_COLUMNS else NUMBER).fullmatch(
                        str(value)
                    )
                )
                for column, value in zip(table.columns, row, strict=True)
            )
            for row in table.rows
        ):
            continue
        tables.append(table.model_copy(update={"title": "已冻结聚合统计"}))
    table_ids = {table.table_id for table in tables}
    labels = {kpi.label for kpi in model.kpis} | METRICS
    charts = [
        chart.model_copy(update={"title": "已冻结聚合图表"})
        for chart in model.charts
        if chart.chart_id in table_ids
        and all(TIME_LABEL.fullmatch(label) for label in chart.labels)
        and all(series.name in labels for series in chart.series)
    ]
    return model.model_copy(
        update={
            "tables": tables,
            "charts": charts,
            "narratives": [],
            "detail": FrozenDetailModel(
                available=False, unavailable_reason="development_aggregate_only"
            ),
            "executive_summary": model.executive_summary.model_copy(
                update={
                    "narrative": "开发验证仅发布已冻结聚合指标与统计表；明细及自由文本解读未发布。",
                    "knowledge_enrichment": None,
                }
            ),
        }
    )


def validate_document(document: bytes, *, index: bool = False) -> None:
    text = document.decode("utf-8")
    if len(document) > MAX_FILE_BYTES or "connect-src 'none'" not in text:
        raise ValueError("static document failed size/CSP validation")
    if re.search(
        r"(?:/api(?:/|\b)|\b(?:password|api[_-]?key|authorization)\s*[:=]|Bearer\s)",
        text,
        re.I,
    ):
        raise ValueError(
            "static document contains a prohibited endpoint or credential field"
        )
    if re.search(r"(?:src|href)\s*=\s*['\"](?:https?:|//|javascript:)", text, re.I):
        raise ValueError("static document contains an external resource")
    if not index and re.search(r"<(?:script|iframe|form)\b|\son\w+\s*=", text, re.I):
        raise ValueError("report contains active content")


def index_document(models: list[ReportRenderModel]) -> bytes:
    def esc(value):
        return html.escape(str(value), quote=True)

    def label(kpi):
        if kpi.label != kpi.metric_id:
            return kpi.label
        return _BUSINESS_LABELS.get(kpi.metric_id) or next(
            item.display_name
            for item in SMOKE_METRICS
            if item.metric_id == kpi.metric_id
        )

    options, summaries = [], []
    for index, model in enumerate(models, 1):
        report = model.report
        period = f"{report.period_start.isoformat()} 至 {report.period_end.isoformat()}"
        context = f"期间：{period} ｜ 来源：{report.source_name} ｜ 数据截止：{report.data_as_of.isoformat()}"
        options.append(
            f'<option value="report-{index}.html" data-summary="summary-{index}" '
            f'data-context="{esc(context)}" data-kpi-count="{len(model.kpis)}">'
            f"{esc(period)} · {len(model.kpis)} 项已有指标 · 快照 {index}</option>"
        )
        cards = "".join(
            f'<article class="kpi"><span>{esc(label(kpi))}</span><strong>{esc(kpi.display_value)}</strong>'
            f"<small>{esc(kpi.unit or '源口径')}</small></article>"
            for kpi in model.kpis
        )
        limits = "".join(
            f"<li>{esc(item)}</li>" for item in model.executive_summary.limitations
        )
        summaries.append(
            f'<template id="summary-{index}"><div class="kpis">{cards}</div>'
            f'<ul class="limitations">{limits}</ul></template>'
        )
    script = """const select=document.querySelector('#report-select');
const frame=document.querySelector('#report-frame');
function show(){const option=select.selectedOptions[0];
document.querySelector('#snapshot-context').textContent=option.dataset.context;
document.querySelector('#snapshot-summary').replaceChildren(document.getElementById(option.dataset.summary).content.cloneNode(true));
frame.dataset.kpiCount=option.dataset.kpiCount;frame.src=option.value;}
select.addEventListener('change',show);
document.querySelector('#reload-static').addEventListener('click',()=>location.reload());show();"""
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return (
        MARKER
        + f"""<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; frame-src 'self'; connect-src 'none'; img-src data:; base-uri 'none'; form-action 'none'">
<title>企业销售BI · 开发历史快照</title><style>
:root{{font-family:'Segoe UI','Microsoft YaHei',sans-serif;color:#183c32;background:#f5f3eb}}
*{{box-sizing:border-box}}body{{margin:0}}main{{max-width:1440px;margin:auto;padding:38px 32px}}
.eyebrow{{font-size:12px;letter-spacing:.14em;color:#617b6b}}h1{{font-size:32px;margin:12px 0}}p{{line-height:1.75;color:#617267}}
.toolbar{{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin:26px 0 18px}}
select,button{{font:inherit;padding:12px 16px;border:1px solid #b8c7b9;border-radius:7px;background:#fffdf7;color:#183c32}}
select{{min-width:310px}}button{{cursor:pointer;background:#214f3d;color:#fff}}#snapshot-context{{font-size:13px;line-height:1.8;overflow-wrap:anywhere}}
.kpis{{display:flex;gap:16px;flex-wrap:wrap;margin-top:22px}}.kpi{{min-width:220px;flex:1;padding:24px;background:#fffdf7;border:1px solid #dce1d6;border-top:3px solid #526f45}}
.kpi span,.kpi small{{display:block;font-size:13px;color:#617267}}.kpi strong{{display:block;font-size:34px;font-weight:600;margin:12px 0;overflow-wrap:anywhere}}
.limitations{{font-size:13px;color:#617267;line-height:1.9;padding-left:20px}}h2{{font-size:19px;margin:32px 0 10px}}iframe{{width:100%;height:1050px;border:1px solid #dce1d6;background:white;border-radius:7px}}
@media(max-width:600px){{main{{padding:24px 16px}}h1{{font-size:26px}}select{{min-width:0;width:100%}}.kpi strong{{font-size:29px}}}}
</style></head><body><main><div class="eyebrow">ENTERPRISE SALES / DEVELOPMENT PREVIEW</div>
<h1>企业销售BI</h1><p><b>开发验证·历史对账快照</b> · 仅展示已存 LF_CESHI 销售物流对账快照的聚合指标，非实时销售数据。<br>
免登录开发预览；明细及自由文本解读未发布。正式平台将按用户权限调用中台 API。</p>
<div class="toolbar"><label for="report-select">选择历史快照</label><select id="report-select">{"".join(options)}</select>
<button id="reload-static" type="button">重新加载静态页</button></div>
<div id="snapshot-context" role="status"></div><div id="snapshot-summary"></div>
<p>共 {len(models)} 份聚合快照（最多 {MAX_REPORTS} 份，按完整期间、已有指标丰富度和创建时间排序；同期间同指标集合仅保留最近快照）。重新加载只重读已发布静态文件。</p>
<h2>已冻结报告与图表</h2><iframe id="report-frame" title="已冻结历史报告" sandbox="" referrerpolicy="no-referrer"></iframe>
{"".join(summaries)}<script>{script}</script></main></body></html>"""
    ).encode("utf-8")


def export_preview(state_db: Path, output: Path) -> dict:
    snapshots = read_snapshots(state_db)
    if not snapshots:
        raise ValueError("no complete authorized validation snapshots are available")
    models = [aggregate_model(snapshot) for snapshot in snapshots]
    renderer = HtmlReportRenderer()
    documents = {
        f"report-{index}.html": MARKER.encode()
        + renderer.render(
            model,
            max_detail_rows=0,
            include_technical_lineage=False,
        )
        for index, model in enumerate(models, 1)
    }
    documents["index.html"] = index_document(models)
    for name, document in documents.items():
        validate_document(document, index=name == "index.html")
    if sum(map(len, documents.values())) > MAX_TOTAL_BYTES:
        raise ValueError("static publication exceeds the total size limit")
    # Stage and validate everything before touching the public directory. Unknown
    # files are never overwritten or deleted; index is installed last.
    if output.is_symlink():
        raise ValueError("publication directory may not be a symlink")
    output = output.resolve()
    for name in documents:
        target = output / name
        if target.exists() and (
            target.is_symlink() or not target.read_bytes().startswith(MARKER.encode())
        ):
            raise ValueError("refusing to overwrite an unowned publication file")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(
        prefix=".development-sales-stage-", dir=output.parent
    ) as temporary:
        staged = Path(temporary)
        for name, document in documents.items():
            (staged / name).write_bytes(document)
        output.mkdir(exist_ok=True)
        for name in documents:  # dict insertion order publishes index last
            if (output / name).exists() and (output / name).read_bytes() == documents[
                name
            ]:
                continue
            os.replace(staged / name, output / name)
    report = models[0].report
    return {
        "report_count": len(models),
        "default_period_start": report.period_start.isoformat(),
        "default_period_end": report.period_end.isoformat(),
        "default_kpi_count": len(models[0].kpis),
        "output_bytes": sum(map(len, documents.values())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-db", type=Path, default=ROOT / "data" / "app.db")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "apps/web/.audit/development-sales"
    )
    args = parser.parse_args()
    print(json.dumps(export_preview(args.state_db, args.output), ensure_ascii=True))


if __name__ == "__main__":
    main()
