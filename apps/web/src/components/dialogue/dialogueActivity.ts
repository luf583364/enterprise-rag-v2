import type { RetrievalEvent } from "@shared/events";

export const goalLabels: Record<string, string> = {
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
