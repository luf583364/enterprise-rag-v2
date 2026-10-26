import type { QueryLogRecord } from "@/types/observability";
import type { OperationSnapshotDto } from "@/modules/console/api/types";

const failureLabels: Record<string, string> = {
  MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED: "附件来源绑定数量超过允许上限，分析在来源校验时停止。",
  MODEL_SOURCE_INPUT_SOURCES_LIMIT_EXCEEDED: "模型输入的独立来源数量超过允许上限。",
  MODEL_SOURCE_DOCUMENT_LINEAGES_LIMIT_EXCEEDED: "文档来源版本记录数量超过允许上限。",
  MODEL_SOURCE_CONVERSATION_SOURCES_LIMIT_EXCEEDED: "会话来源授权记录数量超过允许上限。",
  MODEL_SOURCE_CONTRACT_INVALID: "模型输入来源信息未通过结构校验。",
  ATTACHMENT_CONTRACT_VALIDATION_FAILED: "附件处理数据未通过结构校验。",
  ATTACHMENT_SOURCE_EGRESS_DENIED: "附件的云端分析许可不可用或已到期。",
  egress_source_denied: "资料的云端使用许可不可用或已到期。",
  source_lineage_unresolved: "无法核对资料的来源或版本，已停止处理。",
  source_version_changed: "资料版本已变化，与本次请求绑定的版本不一致。",
  source_not_readable: "当前账号无法读取本次请求引用的资料。",
  STEP_TIMEOUT: "处理步骤超时，未完成本次请求。",
  STEP_CANCELLED: "处理步骤已中断或取消。",
  EXECUTION_INVOKED_OUTCOME_NOT_RECORDED: "已调用执行；该阶段的完整结果与耗时未采集。",
};

export function failureReason(code: string): string | undefined {
  if (failureLabels[code]) return failureLabels[code];
  if (/^ATTACHMENT_SEMANTIC_.*_TIMEOUT$/.test(code)) return "附件分析模型响应超时。";
  if (/^ATTACHMENT_SEMANTIC_.*_RESPONSE_INVALID$/.test(code)) return "附件分析模型返回格式不符合要求。";
  if (/^ATTACHMENT_SEMANTIC_.*_PROVIDER_UNAVAILABLE$/.test(code)) return "附件分析模型服务不可用。";
  return undefined;
}

export function requestFailure(record: QueryLogRecord, snapshot?: OperationSnapshotDto | null) {
  const terminal = snapshot?.stages.find(stage => ["failed", "rejected", "clarification_required"].includes(stage.status));
  const codes = [...new Set([...(terminal?.reasonCodes ?? []), ...record.reason_codes])];
  if (codes.includes("REQUEST_OUTCOME_PENDING")) return null;
  if (!terminal && !record.refused && record.disposition !== "clarify" && record.disposition !== "reject") return null;
  const denied = record.authorization_outcome === "denied" || codes.some(code =>
    ["ATTACHMENT_SOURCE_EGRESS_DENIED", "egress_source_denied", "source_not_readable"].includes(code));
  const failed = !denied && (terminal?.status === "failed" || codes.some(code =>
    ["STEP_TIMEOUT", "STEP_FAILED", "STEP_CANCELLED", "ATTACHMENT_INTERNAL_ERROR"].includes(code)
    || /^ATTACHMENT_[A-Z_]+_(FAILED|TIMEOUT|RESPONSE_INVALID|PROVIDER_UNAVAILABLE)$/.test(code)
    || /^MODEL_SOURCE_.*(_LIMIT_EXCEEDED|_INVALID)$/.test(code)));
  const clarify = record.disposition === "clarify" || terminal?.status === "clarification_required";
  const labels: Record<string, string> = { query_routing: "查询路由", routing: "查询路由", authorization: "授权检查", execution: "执行", evidence: "证据", analysis: "分析", delivery: "交付" };
  const layer = labels[terminal?.layer ?? record.terminal_stage ?? ""] ?? "阶段未记录";
  const details = [...new Set(codes.map(failureReason).filter((text): text is string => Boolean(text)))];
  const label = clarify ? "需要澄清" : failed ? "处理失败" : denied ? "权限或资料许可拒绝" : "请求未获交付";
  return {
    label, layer, codes, details, tone: failed ? "danger" as const : "warning" as const,
    reason: details[0] ?? (clarify ? "需要补充或确认条件后才能继续。" : failed
      ? "已记录阶段失败，但未采集可展示的具体根因；不能据此判断为权限不足。"
      : "请求未获交付，请结合原因码和处理结果核对；不等同于系统异常。"),
    authorization: record.authorization_outcome == null ? "未记录" : ({ full: "授权通过", partial: "部分授权", denied: "授权拒绝", unavailable: "授权结果不可用" })[record.authorization_outcome],
    execution: record.execution_invoked == null ? "未记录" : record.execution_invoked ? "已调用（不代表成功）" : "未调用",
    retrieval: record.retrieval_invoked == null ? "未记录" : record.retrieval_invoked ? "已调用（不代表命中）" : "未调用",
  };
}

export function hasEmptyRetrieval(record: QueryLogRecord): boolean {
  if (record.record_source === "session_history" || record.retrieval_invoked === false) return false;
  if (isAttachmentTerminal(record)) return false;
  if (record.retrieval_invoked !== true && !["doc", "hybrid"].includes(record.route)) return false;
  // Old rows acquire default zeroes on read; either recorded family can prove a hit.
  const hits = Math.max(record.retrieved_count ?? 0,
    record.table_fact_hits + record.vector_hits + record.rerank_hits);
  return hits === 0;
}

export function retrievalSummary(record: QueryLogRecord): string {
  if (record.record_source === "session_history") return "未采集";
  if (record.retrieval_invoked === false) return "未执行检索";
  if (isAttachmentTerminal(record)) return "附件读取已调用；命中计数未采集";
  if (record.retrieval_invoked === true && record.retrieved_count != null) {
    return `召回 ${record.retrieved_count} / 入选 ${record.context_selected_count ?? "未记录"}`;
  }
  if (record.table_fact_hits + record.vector_hits + record.rerank_hits > 0 || ["doc", "hybrid"].includes(record.route)) {
    return `旧计数 T${record.table_fact_hits} / V${record.vector_hits} / R${record.rerank_hits}`;
  }
  return record.retrieval_invoked === true ? "已调用检索；命中计数未采集" : "检索步骤未记录";
}

function isAttachmentTerminal(record: QueryLogRecord): boolean {
  return record.route === "route_guard" && record.retrieval_invoked === true
    && record.reason_codes?.some(code => code.startsWith("ATTACHMENT_"));
}
