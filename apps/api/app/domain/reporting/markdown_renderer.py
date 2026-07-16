"""Markdown and HTML previews for persisted report snapshots."""

from __future__ import annotations

import html
import json

from app.domain.reporting.snapshot import ReportSnapshot


def render_markdown(snapshot: ReportSnapshot) -> bytes:
    parts = [
        f"# {snapshot.report_type}",
        "",
        f"- 报告 ID：{snapshot.report_id}",
        f"- 周期：{snapshot.period_start.isoformat()} 至 {snapshot.period_end.isoformat()}",
        f"- 数据截止：{snapshot.data_as_of.isoformat()}",
        f"- 快照哈希：{snapshot.content_hash}",
        "",
        "## 报告叙述",
        "",
        snapshot.narrative,
    ]
    for title, value in (
        ("指标快照", snapshot.metrics_snapshot),
        ("图表快照", snapshot.charts_snapshot),
        ("表格快照", snapshot.tables_snapshot),
        ("产品知识证据", snapshot.source_snapshot.get("knowledge_enrichment")),
        ("分析轨迹", snapshot.source_snapshot.get("analysis_trace")),
    ):
        if not value:
            continue
        parts.extend(
            [
                "",
                f"## {title}",
                "",
                "```json",
                json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str),
                "```",
            ]
        )
    return ("\n".join(parts) + "\n").encode("utf-8")


def render_html(snapshot: ReportSnapshot) -> bytes:
    markdown_sections = []
    for title, value in (
        ("指标快照", snapshot.metrics_snapshot),
        ("图表快照", snapshot.charts_snapshot),
        ("表格快照", snapshot.tables_snapshot),
        ("产品知识证据", snapshot.source_snapshot.get("knowledge_enrichment")),
        ("分析轨迹", snapshot.source_snapshot.get("analysis_trace")),
    ):
        if not value:
            continue
        encoded = html.escape(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str)
        )
        markdown_sections.append(f"<section><h2>{title}</h2><pre>{encoded}</pre></section>")
    document = f"""<!doctype html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{html.escape(snapshot.report_type)}</title></head>
<body>
<main>
<h1>{html.escape(snapshot.report_type)}</h1>
<dl>
<dt>报告 ID</dt><dd>{html.escape(snapshot.report_id)}</dd>
<dt>周期</dt><dd>{snapshot.period_start.isoformat()} 至 {snapshot.period_end.isoformat()}</dd>
<dt>数据截止</dt><dd>{html.escape(snapshot.data_as_of.isoformat())}</dd>
<dt>快照哈希</dt><dd>{html.escape(snapshot.content_hash)}</dd>
</dl>
<section><h2>报告叙述</h2><pre>{html.escape(snapshot.narrative)}</pre></section>
{"".join(markdown_sections)}
</main>
</body>
</html>
"""
    return document.encode("utf-8")
