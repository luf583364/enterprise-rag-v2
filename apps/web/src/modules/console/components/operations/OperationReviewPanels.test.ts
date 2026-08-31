import { createSSRApp, h } from "vue";
import { renderToString } from "@vue/server-renderer";
import { describe, expect, it } from "vitest";
import type { OperationReviewV1 } from "@shared";

import AnswerQualityReviewPanel from "./AnswerQualityReviewPanel.vue";
import ExecutionComparisonPanel from "./ExecutionComparisonPanel.vue";

const review: OperationReviewV1 = {
  schema_version: "operation-review.v1",
  request_id: "req-review-1",
  generated_at: "2026-08-21T10:00:00Z",
  query: {
    route: "hybrid",
    query_type: "business_lookup",
    standalone_query: "查询一月销量",
    answer_preview: "一月销量为 10 吨。",
    latency_ms: 48,
    disposition: "proceed",
    terminal_stage: "delivery",
    refused: false,
    execution_invoked: true,
    retrieval_invoked: true,
    reason_codes: [],
  },
  comparison: {
    verdict: "partial",
    reason_codes: ["FIVE_LAYER_PARTIAL"],
    rows: ["query_routing", "execution", "evidence", "analysis", "delivery"].map(
      (layer, index) => ({
        layer: layer as OperationReviewV1["comparison"]["rows"][number]["layer"],
        expected: "primary_succeeded",
        actual_status: index < 3 ? "succeeded" : "not_recorded",
        actual_authority: index < 3 ? "primary" : "none",
        assessment: index < 3 ? "match" : "missing",
        duration_ms: index < 3 ? 4 : null,
        metric_count: index < 3 ? 1 : 0,
        artifact_count: index < 3 ? 1 : 0,
        reason_codes: index < 3 ? ["STAGE_RECORDED"] : ["SOURCE_NOT_RECORDED"],
      }),
    ),
  },
  quality: {
    verdict: "review",
    checks: [
      ["answer_available", "回答可用性", "pass", "已记录回答摘要"],
      ["evidence_available", "证据可用性", "pass", "已记录 1 条证据"],
      ["citations_available", "引用完整性", "pass", "已绑定 1 个引用"],
      ["conflict_free", "证据冲突", "pass", "未记录矛盾"],
      ["audit_clean", "审计结果", "pass", "审计正常"],
      ["five_layer_complete", "五层闭合", "warning", "当前快照状态：partial"],
    ].map(([check_id, label, status, detail]) => ({
      check_id: check_id as OperationReviewV1["quality"]["checks"][number]["check_id"],
      label,
      status: status as OperationReviewV1["quality"]["checks"][number]["status"],
      detail,
    })),
    evidence_count: 1,
    citation_count: 1,
    evidence: [
      {
        citation_id: "citation-1",
        source_type: "document",
        file_id: "file-1",
        file_name: "销量月报.pdf",
        page: 2,
        score: 0.9,
        preview_text: "一月销量为 10 吨。",
      },
    ],
    linked_bad_case: null,
    reason_codes: ["ANSWER_QUALITY_REVIEW"],
  },
};

async function render(component: object): Promise<string> {
  return renderToString(createSSRApp({ render: () => h(component, { review }) }));
}

describe("operation review panels", () => {
  it("renders the fixed five-layer comparison with truthful missing states", async () => {
    const html = await render(ExecutionComparisonPanel);

    for (const label of ["Query Routing", "Execution", "Evidence", "Analysis", "Delivery"]) {
      expect(html).toContain(label);
    }
    expect(html).toContain("未记录");
    expect(html).toContain("不等同于该层一定没有执行");
  });

  it("renders answer checks and citation-safe evidence", async () => {
    const html = await render(AnswerQualityReviewPanel);

    expect(html).toContain("答案质量复核");
    expect(html).toContain("引用完整性");
    expect(html).toContain("销量月报.pdf");
    expect(html).toContain("citation-1");
  });
});
