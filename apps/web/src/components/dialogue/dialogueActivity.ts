import type { ExecutionOperationProgressV2, RetrievalEvent } from "@shared/events";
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

function actionName(op: ExecutionOperationProgressV2) {
  const tool = op.tool_name && tools.get(op.tool_name);
  if (tool) return op.status === "completed" ? tool[1] : tool[0];
  if (op.actor && op.actor !== "supervisor" && !op.tool_name) return actorActions[op.actor];
  if (op.actor === "supervisor" && !op.tool_name) return kinds[op.kind];
  if (op.tool_name && coordination.has(op.tool_name)) return "协调处理步骤";
  return op.label;
}

export function businessTrace(operations: readonly ExecutionOperationProgressV2[]) {
  const ids = new Set(operations.map(op => op.operation_id));
  const visible = operations.filter(op => {
    if (op.source_name || op.source_ref || op.reason_code || !["completed", "pending", "running"].includes(op.status)) return true;
    if (op.tool_name) return !coordination.has(op.tool_name);
    return op.actor !== "supervisor" || op.kind !== "analyze";
  });
  return visible.map(op => ({
    op, title: actionName(op),
    branch: Boolean(op.parent_operation_id && op.parent_operation_id !== op.operation_id && ids.has(op.parent_operation_id)),
  }));
}
