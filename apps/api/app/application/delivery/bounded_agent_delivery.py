"""Project verified query results and export metadata for chat delivery."""

from datetime import date

from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.query_routing.lf_metric_intent import (
    lf_chat_concise_answer,
    lf_chat_output_shapes,
    lf_chat_total_only,
)
from app.application.delivery.report_snapshot_v4_projection import business_display_label


def unavailable_query_notices(state, *, outcome_filter=None):
    """Replay unresolved query failures; a successful retry clears its exact range."""
    pending = {}
    for call in state.get("tool_calls", ()):
        if call["name"] != "fixed_monthly_query":
            continue
        args = call["arguments"]
        key = (args["rule_id"], args.get("period_start"), args.get("period_end_exclusive"))
        if call["outcome"] in {"unavailable", "failed"}:
            pending[key] = call["outcome"]
        elif call["outcome"] == "completed":
            pending.pop(key, None)
    notices = []
    for (rule, start, end), outcome in pending.items():
        if outcome_filter is not None and outcome != outcome_filter:
            continue
        metric = f"metric.{rule}"
        label = business_display_label(metric)
        label = "所请求的指标" if label == metric else label
        period = ""
        if start and end:
            try:
                first, last = date.fromisoformat(start), date.fromisoformat(end)
            except ValueError:
                pass  # An unrecognized catalog entry can also have unvalidated dates.
            else:
                if first < last:
                    period = f"（{first} 至 {last}，不含结束日）"
        reason = (
            "查询执行发生技术故障，未取得可核实结果，不代表没有记录。"
            if outcome == "failed"
            else "当前可执行目录未提供这项查询。"
        )
        notices.append(f"{label}{period}未能核实：{reason}")
    return tuple(dict.fromkeys(notices))


def operation_delivery(result, query):
    """Compatibility Chat surface of retained verified content, without recalculation."""
    table_requested = "table" in lf_chat_output_shapes(query)
    concise = lf_chat_concise_answer(query)
    if "answer_view" in result:
        cls = (
            AnswerViewModelV1
            if result["answer_view"]["schema_version"] == "answer-view-model.v1"
            else AnswerViewModelV2
        )
        view = cls.model_validate(result["answer_view"])
        total_only = lf_chat_total_only(query) and bool(result.get("rule_id"))
        total_metric = result.get("rule_id")
        totals = [
            item
            for block in view.blocks
            if block.kind == "metric_grid"
            for item in block.items
            if total_only and item.metric_id == total_metric
        ]
        selected_total = totals[0] if len(totals) == 1 else None
        parts = []
        for block in sorted(view.blocks, key=lambda item: item.order):
            if block.kind == "summary":
                if total_only:
                    continue
                if block.headline:
                    parts.append(block.headline)
                parts.append(block.body)
            elif block.kind == "key_findings":
                if total_only:
                    continue
                parts.extend(item.text for item in block.items)
            elif block.kind == "metric_grid":
                for item in block.items:
                    if total_only and item != selected_total:
                        continue
                    parts.append(f"{business_display_label(item.label)}：{item.formatted_value}")
                    if item.comparison_text:
                        parts.append(item.comparison_text)
            elif block.kind == "chart":
                if total_only:
                    continue
                parts.append(block.accessible_summary)
            elif block.kind == "data_table":
                if total_only:
                    continue
                columns = [business_display_label(column.label) for column in block.columns]
                rows = []
                for row in block.rows:
                    cells = {cell.column_id: cell for cell in row.cells}
                    rows.append(
                        [
                            cells[column.column_id].formatted_value or "未提供"
                            for column in block.columns
                        ]
                    )
                parts.append(_present_rows(columns, rows, table_requested, concise=concise))
                if block.row_count > len(rows):
                    parts.append(f"当前展示 {len(rows)} 行，完整结果共 {block.row_count} 行。")
            elif block.kind == "limitations":
                parts.extend(item.message for item in block.items)
            elif block.kind == "refusal":
                parts.append(block.message)
        if total_only and selected_total is None:
            parts.insert(
                0,
                "当前已验证结果存在多个期间合计，缺少可唯一选择所请求期间的绑定；无法确认对应合计。"
                if totals
                else "当前已验证结果未提供所请求的期间合计，不能以月度预览代替全量合计。",
            )
        # An AnswerView's facts, limitations and citation identities remain intact.
        status = (
            "partial"
            if total_only and selected_total is None and view.status == "ready"
            else view.status
        )
        return _join(parts, concise), list(view.citations), status
    # Older checkpoints retain only the already-governed table projection.
    text = (
        "旧任务仅保留已验证的月度明细，没有可复用的期间合计；不能据此补算全量合计。"
        if lf_chat_total_only(query)
        else _present_rows(
            result["columns"],
            result["rows"],
            table_requested,
            concise=concise,
        )
    )
    return text, [], "partial" if lf_chat_total_only(query) else "ready"


def query_export_metadata(result):
    """Carry the original view's lineage and limitations into the existing workbook."""
    if "answer_view" not in result:
        return None, []
    view = AnswerViewModelV2.model_validate(result["answer_view"])
    if view.status in {"failed", "refused"}:
        raise ValueError("AGENT_QUERY_NOT_EXPORTABLE")
    tables = [block for block in view.blocks if block.kind == "data_table"]
    if len(tables) != 1:
        raise ValueError("AGENT_QUERY_EXPORT_TABLE_UNAVAILABLE")
    table = tables[0]
    limitations = [
        item.message for block in view.blocks if block.kind == "limitations" for item in block.items
    ]
    if table.row_count > len(table.rows):
        limitations.append(
            f"文件仅含当前已验证预览的 {len(table.rows)} 行，完整结果共 {table.row_count} 行；不是全量导出。"
        )
    if view.status == "partial":
        limitations.insert(0, "本次仅交付已通过核对的部分结果，请结合以下限制使用。")
    lineage = [
        (view.view_model_id, table.data_view_id, index + 1) for index in range(len(table.rows))
    ]
    return lineage, limitations


def _present_rows(columns, rows, table_requested, *, concise):
    def cell(value):
        return str(value if value is not None else "未提供").replace("|", "\\|").replace("\n", " ")

    if not rows:
        return "本次授权查询没有返回记录。"
    if table_requested:
        return "\n".join(
            [
                "| " + " | ".join(map(cell, columns)) + " |",
                "| " + " | ".join("---" for _ in columns) + " |",
                *("| " + " | ".join(map(cell, row)) + " |" for row in rows),
            ]
        )
    separator = "；" if concise else "\n\n"
    return separator.join(
        "、".join(
            f"{cell(column)}：{cell(value)}" for column, value in zip(columns, row, strict=True)
        )
        for row in rows
    )


def _join(parts, concise):
    parts = list(dict.fromkeys(part.strip() for part in parts if part.strip()))
    if not concise or any("\n" in part for part in parts):
        return "\n\n".join(parts)
    return "；".join(part.rstrip("。").replace("。", "；") for part in parts) + (
        "。" if parts else ""
    )
