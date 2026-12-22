import type { ExecutionOperationProgressV2, RetrievalEvent } from "@shared/events";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { ChatMessage } from "@/stores/chat";
import type { useAuthStore } from "@/stores/auth";

export function activityRequestId(message: ChatMessage) {
  const ids = [message.requestId, message.executionProgress?.request_id, message.supervisorState?.request_id,
    message.traceSnapshot?.requestId].filter(Boolean);
  return ids.length && ids.every(id => id === ids[0]) ? ids[0] : undefined;
}

export function activityAuditScope(auth: ReturnType<typeof useAuthStore>) {
  return auth.hasCapability("system.audit.read")
    ? `${auth.identityRevision}/${auth.accessContext?.authorization_revision}` : undefined;
}

export const goalLabels: Record<string, string> = {
  "business.customer_orders": "销售订单", "business.order_shipments": "物流记录",
  "business.order.lookup": "订单记录查询", "business.descriptive_analysis": "业务分析",
  "business.comparison": "业务比较", "knowledge.question_answer": "知识问答",
  "knowledge.document_catalog": "查找资料", "knowledge.document_full_text": "读取文档",
  "delivery.report_request": "生成报告",
};

export function retrievalHitSummary(event: RetrievalEvent): string {
  const counts = [["向量", event.vector_hits], ["表事实", event.table_fact_hits], ["重排", event.rerank_hits]] as const;
  return counts.filter(([, hits]) => Number.isSafeInteger(hits) && hits >= 0)
    .map(([kind, hits]) => `${kind} ${hits}`).join(" / ");
}

// These names describe actions, never inferred business outcomes. A tool receipt
// may describe reuse, a permission decision, or a readiness check.
const tools = new Map<string, [string, string]>([
  ["knowledge_search", ["检索企业知识库", "知识库检索完成"]],
  ["descriptive_analytics", ["查询分析指标", "指标查询完成"]],
  ["read_attachment", ["查阅附件", "附件查阅完成"]],
  ["fixed_monthly_query", ["查询月度指标", "月度指标查询完成"]],
  ["search_enterprise_knowledge", ["检索企业知识库", "知识库检索完成"]],
  ["request_knowledge_supplement", ["补查缺失的资料", "补充检索完成"]],
  ["submit_knowledge_answer", ["整理知识问答", "知识问答已整理"]],
  ["submit_attachment_analysis", ["整理附件分析", "附件分析已整理"]],
  ["analyze_attachment", ["分析附件", "附件分析步骤已完成"]],
  ["revise_attachment_analysis", ["修订附件分析", "修订步骤已完成"]],
  ["lf_customer_order_detail_v1", ["查询销售订单", "销售订单查询完成"]],
  ["lf_order_shipment_detail_v1", ["查询物流记录", "物流记录查询完成"]],
]);
const coordination = new Set(["task", "existing_runtime", "execute_plan_goals", "recover_tool_observation"]);
const actorActions = { sales: "处理销售数据", logistics: "处理物流数据", rag: "分析知识资料" };
const kinds = { read: "查阅资料", query: "查询资料", verify: "核对处理结果", analyze: "分析请求", write: "整理输出" };

export function observationTitle(op: ExecutionOperationProgressV2) {
  const result = op.observation;
  if (op.status !== "completed" || !result) return;
  switch (result.kind) {
    case "orders": return `查到 ${result.count} 笔销售订单`;
    case "shipments": return `查到 ${result.count} 条物流记录`;
    case "matches": return `已匹配 ${result.count} 笔订单` + (result.unmatched ? `，另有 ${result.unmatched} 笔待核实` : "");
    case "excerpts": return `检索到 ${result.count} 个资料片段`;
    case "metrics": return `取得 ${result.count} 项指标`;
    case "monthly_rows": return `查到 ${result.count} 条月度记录`;
  }
}

export interface DeliveryTraceItem { key: string; title: string; detail?: string; warning?: boolean }

// Only project public Delivery fields. Never parse the answer or recompute a metric.
export function deliveryTrace(view?: AnswerViewModel | null) {
  const items: DeliveryTraceItem[] = [];
  if (!view || !["ready", "partial"].includes(view.status)) return items;
  const citations = new Set(view.citations.map(c => c.citation_id));
  const names = [...new Set(view.citations.flatMap(c => "file_name" in c && c.file_name ? [c.file_name] : []))];
  if (names.length) items.push({ key: "sources", title: names.length === 1 ? `已查阅《${names[0]}》` : `已查阅 ${names.length} 个来源`,
    detail: names.length > 1 ? names.join("、") : undefined });
  for (const block of view.blocks) {
    if (block.visibility === "details") continue;
    if (block.kind === "metric_grid") {
      const metrics = block.items.filter(m => m.value != null && (m.claim_id || m.calculation_id || m.evidence_ids.length));
      const labels = metrics.map(m => {
        const unit = m.unit && !m.formatted_value.endsWith(m.unit) ? m.unit : "";
        return [m.label, m.formatted_value, unit, m.comparison_text].filter(Boolean).join(" ");
      });
      if (labels.length) items.push({ key: "metrics-" + block.block_id, title: labels.slice(0, 2).join("，"),
        detail: labels.slice(2).join(" · ") });
    } else if (block.kind === "key_findings") {
      const findings = block.items.filter(f => ["comparison", "calculation", "fact"].includes(f.statement_kind)
        && f.citation_ids.length && f.citation_ids.every(id => citations.has(id)));
      if (findings.length) items.push({ key: block.block_id,
        title: findings.length === 1 && findings[0]!.text.length <= 58 ? findings[0]!.text : `已找到 ${findings.length} 项有依据的结论`,
        detail: findings.map(f => f.text).join(" · ") });
    } else if (block.kind === "limitations" && block.items.length) {
      const messages = block.items.map(i => i.message);
      items.push({ key: block.block_id, title: messages[0]!, warning: block.items.some(i => i.severity !== "info"),
        detail: messages.slice(1).join(" · ") });
    }
  }
  if (view.schema_version === "answer-view-model.v2" && view.report_summary) {
    const report = view.report_summary;
    const kpis = report.kpis.filter(m => m.status === "ready");
    if (kpis.length) items.push({ key: "report", title: report.period_label,
      detail: kpis.map(m => [m.label, m.display_value, m.comparison_value, m.comparison_rate].filter(Boolean).join(" ")).join(" · ") });
  }
  return items;
}

function actionName(op: ExecutionOperationProgressV2) {
  const result = observationTitle(op);
  if (result) return result;
  const tool = op.tool_name && tools.get(op.tool_name);
  if (tool) return op.status === "completed" ? tool[1] : tool[0];
  if (op.kind === "verify") return op.label;
  if (op.actor && op.actor !== "supervisor" && !op.tool_name) return actorActions[op.actor];
  if (op.actor === "supervisor" && !op.tool_name) return kinds[op.kind];
  if (op.tool_name && coordination.has(op.tool_name)) return "协调处理步骤";
  return op.label;
}

export function businessTrace(operations: readonly ExecutionOperationProgressV2[]) {
  const ids = new Set(operations.map(op => op.operation_id));
  const queryKinds = new Set(operations.filter(op => !op.parent_operation_id && ["completed", "running"].includes(op.status))
    .map(op => op.tool_name));
  const visible = operations.filter(op => {
    if (op.observation) return true;
    if (!op.reason_code && !op.source_ref && !op.source_name && ["running", "completed"].includes(op.status)) {
      if (op.record_only) return false;
      if (op.parent_operation_id && (op.actor === "sales" && queryKinds.has("lf_customer_order_detail_v1")
          || op.actor === "logistics" && queryKinds.has("lf_order_shipment_detail_v1"))) return false;
      if (op.tool_name === "search_enterprise_knowledge" && queryKinds.has("knowledge_search")) return false;
    }
    if (op.source_name || op.source_ref || op.reason_code || !["completed", "pending", "running"].includes(op.status)) return true;
    if (op.tool_name) return !coordination.has(op.tool_name);
    return op.actor !== "supervisor" || op.kind !== "analyze";
  });
  return visible.map(op => ({
    op, title: actionName(op), warning: Boolean(op.observation?.unmatched),
    branch: Boolean((op.tool_name === "lf_customer_order_detail_v1" || op.tool_name === "lf_order_shipment_detail_v1")
      && queryKinds.has("lf_customer_order_detail_v1") && queryKinds.has("lf_order_shipment_detail_v1")
      || op.parent_operation_id && op.parent_operation_id !== op.operation_id && ids.has(op.parent_operation_id)),
  }));
}
