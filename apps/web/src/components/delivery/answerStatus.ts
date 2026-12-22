import type { AnswerViewModel } from "@shared/answer-view-model";

const optionalChartReasons = new Set([
  "DELIVERY_OPTIONAL_CHART_BUDGET_EXCEEDED",
  "DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE",
]);

export function answerStatusLabel(status: AnswerViewModel["status"], reasons: readonly string[] = []) {
  if (status === "partial" && reasons.includes("GOAL_DELIVERY_DOCUMENT_DATE_ONLY")) {
    return "已按文档作答 · 有效性待确认";
  }
  if (status === "partial" && reasons.some(reason => optionalChartReasons.has(reason))
    && reasons.every(reason => reason === "DELIVERY_PLAN_DEGRADED" || optionalChartReasons.has(reason))) {
    return "已展示表格 · 省略可选图表";
  }
  return { ready: "回答已完成", partial: "部分交付", refused: "已拒绝", failed: "交付失败" }[status];
}
