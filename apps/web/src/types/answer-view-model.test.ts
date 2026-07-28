import { describe, expect, expectTypeOf, it } from "vitest";

import type {
  AnalysisOutputEnvelopeV1,
  AnswerBlockV1,
  AnswerViewModelV1,
  DataTableBlockV1,
  DeliveryPlanV1,
  SummaryBlockV1,
} from "@shared";

const binding = {
  claim_ids: ["claim-1"],
  data_view_ids: ["data-view-1"],
  comparison_matrix_ids: [],
  calculation_ids: [],
  limitation_ids: [],
  evidence_ids: ["evidence-1"],
};

const summary = {
  kind: "summary",
  block_id: "block-summary",
  label: null,
  order: 0,
  binding,
  citation_ids: ["citation-1"],
  visibility: "primary",
  headline: null,
  body: "订单信息已核验。",
} satisfies SummaryBlockV1;

function blockKind(block: AnswerBlockV1): AnswerBlockV1["kind"] {
  return block.kind;
}

describe("answer view model contract v1", () => {
  it("keeps a discriminated block union and canonical version fields", () => {
    const view = {
      schema_version: "answer-view-model.v1",
      view_model_id: "view-1",
      delivery_plan_ref: {
        artifact_id: "plan-1",
        revision: 1,
        artifact_hash: "a".repeat(64),
      },
      request_id: "request-1",
      trace_id: "request-1",
      status: "ready",
      locale: "zh-CN",
      timezone: "Asia/Shanghai",
      data_as_of: "2026-07-26T09:00:00+08:00",
      blocks: [summary],
      citations: [
        {
          schema_version: "citation-item.v2",
          citation_id: "citation-1",
          evidence_id: "evidence-1",
          source_type: "db_row",
        },
      ],
      artifacts: [],
      capabilities: [],
      reason_codes: ["DELIVERY_READY"],
      created_at: "2026-07-26T09:00:00+08:00",
      content_hash: "b".repeat(64),
    } satisfies AnswerViewModelV1;

    expect(view.schema_version).toBe("answer-view-model.v1");
    expect(blockKind(view.blocks[0])).toBe("summary");
    expectTypeOf(view.blocks[0]).toMatchTypeOf<AnswerBlockV1>();
  });

  it("makes table overflow and wrapping explicit contract literals", () => {
    expectTypeOf<DataTableBlockV1["overflow"]>().toEqualTypeOf<"horizontal_scroll">();
    expectTypeOf<DataTableBlockV1["wrap_cells"]>().toEqualTypeOf<true>();
  });

  it("keeps Analysis and Delivery lineage contracts distinct from frontend blocks", () => {
    expectTypeOf<AnalysisOutputEnvelopeV1["verified_data_views"]>().toMatchTypeOf<unknown[]>();
    expectTypeOf<DeliveryPlanV1["sections"]>().toMatchTypeOf<unknown[]>();
    expectTypeOf<AnswerViewModelV1["blocks"]>().toMatchTypeOf<unknown[]>();
  });
});
