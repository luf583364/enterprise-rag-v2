"""Pure, fully escaped HTML presentation of frozen Goal report sections."""

from html import escape

from app.domain.reporting.goal_report_artifact import GoalReportSnapshotV1


def render_goal_report_html(snapshot: GoalReportSnapshotV1) -> bytes:
    snapshot = GoalReportSnapshotV1.model_validate(snapshot.model_dump(mode="json"))
    original = snapshot.input.composite.citation_catalog
    numbers = {citation.citation_id: index for index, citation in enumerate(original, 1)}
    report = next(
        goal
        for goal in snapshot.input.composite.route_plan.goals
        if goal.goal_id == snapshot.input.report_goal_id
    )
    lines = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        "<title>" + escape(report.standalone_query) + "</title>",
        "<style>body{font:16px/1.6 sans-serif;max-width:960px;margin:32px auto;padding:16px}"
        "table{border-collapse:collapse;width:100%}td,th{border:1px solid #aaa;padding:8px}"
        "section{margin:24px 0}small{color:#555}</style></head><body>",
        "<h1>" + escape(report.standalone_query) + "</h1>",
        "<p>报告生成时间：" + escape(snapshot.frozen_at.isoformat()) + "</p>",
        "<p>报告级统一业务时点：未知。</p>",
    ]
    for section in snapshot.sections:
        entry = section.entry
        lines.append(f"<section><h2>{entry.ordinal}. {escape(entry.standalone_query)}</h2>")
        if section.kind == "knowledge_facts":
            for claim in entry.verified_claims:
                refs = " ".join(f"【{numbers[cid]}】" for cid in claim.citation_ids)
                lines.append("<p>" + escape(claim.text) + " " + refs + "</p>")
        elif section.kind == "document_metadata":
            if entry.outcome == "empty":
                lines.append("<p>当前授权发布目录中无文档。</p>")
            for document in entry.documents:
                lines.append(
                    "<p>"
                    + escape(document.display_name)
                    + "（发布 "
                    + escape(document.release_id)
                    + "；修订 "
                    + escape(document.revision_id)
                    + "）</p>"
                )
            lines.append("<small>目录元数据来自授权活跃 Release；无公开原文引用。</small>")
        elif entry.outcome == "empty":
            lines.append("<p>本次授权查询未返回订单记录。</p>")
        else:
            lines.append(
                "<table><thead><tr>"
                + "".join("<th>" + escape(column) + "</th>" for column in entry.payload.columns)
                + "<th>来源</th></tr></thead><tbody>"
            )
            for record, citation in zip(entry.payload.records, entry.citations, strict=True):
                cells = "".join(
                    "<td>" + escape(str(record.values[column])) + "</td>"
                    if record.values[column] is not None
                    else "<td>未提供</td>"
                    for column in entry.payload.columns
                )
                lines.append("<tr>" + cells + f"<td>【{numbers[citation.citation_id]}】</td></tr>")
            lines.append("</tbody></table>")
        if "RESULT_TRUNCATED" in getattr(entry, "limitation_codes", ()):
            lines.append("<p>查询结果受批准的行数上限限制。</p>")
        lines.append("<p>来源业务时点未在报告合同中提供。</p></section>")
    if snapshot.citation_catalog:
        lines.append("<section><h2>来源</h2>")
        for citation in snapshot.citation_catalog:
            label = citation.file_name or citation.file_id or "受治理订单记录"
            locator = f"；页码 {citation.page}" if citation.page is not None else ""
            lines.append(
                f"<p>【{numbers[citation.citation_id]}】" + escape(label + locator) + "</p>"
            )
        lines.append("</section>")
    lines.append("</body></html>")
    return "\n".join(lines).encode("utf-8")
