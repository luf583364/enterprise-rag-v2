export interface RecordedStep {
  trace_id: string;
  span_id: string;
  name: string;
  start_ts: string;
  duration_ms: number;
  status: string;
  attributes: Record<string, string | number | boolean>;
}

function count(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

/** Only project named operations and numeric aggregates into a chat. */
export function chatStepSummary(row: RecordedStep, requestId: string): string | undefined {
  if (!requestId || row?.trace_id !== requestId || !row.attributes) return;
  const a = row.attributes;
  const started = row.name === "operation.started" && a.operation_pending === true;
  const stage = started ? a.stage_name : row.name;
  let label: string;
  switch (stage) {
    case "chat.query_routing": label = "识别问题与选择处理路径"; break;
    case "model.provider_call":
      if (a.purpose !== "answer") return;
      label = "请求回答模型";
      break;
    case "execution.tool":
      if (a.tool_name !== "knowledge_search") return;
      label = "检索知识库";
      break;
    case "retrieval.request_embedding": label = "准备检索向量"; break;
    case "retrieval.resource":
      label = count(a.resource_ordinal) && count(a.selected_kb_count) && a.resource_ordinal < a.selected_kb_count
        ? `检索第 ${a.resource_ordinal + 1} 个知识库` : "检索单个知识库";
      break;
    case "retrieval.fusion": label = "合并各库候选"; break;
    case "retrieval.global_rerank": label = "重排候选"; break;
    case "evidence.deduplication": label = "去除重复证据"; break;
    default: return;
  }
  if (row.status === "denied") return `${label} · 已拒绝`;
  if (row.status === "skipped") return `${label} · 已跳过`;
  if (row.status === "error") return `${label} · ${a.reason_code === "STEP_TIMEOUT" ? "超时" : "失败"}`;
  if (row.status !== "ok") return;
  if (started) return `${label} · 已开始，未记录结束`;
  if (stage === "model.provider_call") {
    if (a.status === "completed" && a.finish_reason === "tool_calls") return "回答模型已返回工具调用请求";
    return "已记录回答模型调用";
  }
  if (stage === "retrieval.request_embedding") {
    const details = [count(a.selected_kb_count) && `选中 ${a.selected_kb_count} 个知识库`,
      count(a.embedding_calls) && `查询向量调用 ${a.embedding_calls} 次`].filter(Boolean);
    if (details.length) return details.join(" · ");
  }
  if (stage === "retrieval.resource" && count(a.candidate_count)) return `${label} · 返回 ${a.candidate_count} 个候选`;
  return `${label} · 步骤已结束`;
}
