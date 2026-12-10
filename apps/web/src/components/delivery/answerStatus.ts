import type { AnswerViewModel } from "@shared/answer-view-model";

export function answerStatusLabel(status: AnswerViewModel["status"], reasons: readonly string[] = []) {
  if (status === "partial" && reasons.includes("GOAL_DELIVERY_DOCUMENT_DATE_ONLY")) {
    return "已按文档作答 · 有效性待确认";
  }
  return { ready: "回答已完成", partial: "部分交付", refused: "已拒绝", failed: "交付失败" }[status];
}
