import { describe, expect, it } from "vitest";

import UnknownDeliveryBlock from "./UnknownDeliveryBlock.vue";
import {
  ANALYTICS_V2_BLOCK_KINDS,
  DELIVERY_BLOCK_KINDS,
  isAnalyticsV2BlockKind,
  isDeliveryBlockKind,
  resolveDeliveryBlockComponent,
} from "./blockRegistry";

describe("delivery block registry", () => {
  it("registers every AnswerViewModel v1 block kind", () => {
    expect(DELIVERY_BLOCK_KINDS).toEqual([
      "summary",
      "key_findings",
      "metric_grid",
      "data_table",
      "chart",
      "limitations",
      "citations",
      "artifact",
      "actions",
      "refusal",
    ]);
    for (const kind of DELIVERY_BLOCK_KINDS) {
      expect(isDeliveryBlockKind(kind)).toBe(true);
      expect(resolveDeliveryBlockComponent(kind)).not.toBe(UnknownDeliveryBlock);
    }
  });

  it("degrades an unknown block locally instead of guessing a renderer", () => {
    expect(isDeliveryBlockKind("future_rich_card")).toBe(false);
    expect(resolveDeliveryBlockComponent("future_rich_card")).toBe(UnknownDeliveryBlock);
    expect(resolveDeliveryBlockComponent(null)).toBe(UnknownDeliveryBlock);
  });

  it("keeps the analytics v2 renderer on its approved report-capable surface", () => {
    expect(ANALYTICS_V2_BLOCK_KINDS).toEqual([
      "summary",
      "key_findings",
      "metric_grid",
      "data_table",
      "chart",
      "limitations",
      "citations",
      "artifact",
      "actions",
    ]);
    for (const kind of ANALYTICS_V2_BLOCK_KINDS) {
      expect(isAnalyticsV2BlockKind(kind)).toBe(true);
      expect(resolveDeliveryBlockComponent(kind, "answer-view-model.v2")).not.toBe(
        UnknownDeliveryBlock,
      );
    }
    expect(resolveDeliveryBlockComponent("summary", "answer-view-model.v2")).not.toBe(
      UnknownDeliveryBlock,
    );
    expect(resolveDeliveryBlockComponent("actions", "answer-view-model.v2")).not.toBe(
      UnknownDeliveryBlock,
    );

    // V1 document delivery remains unchanged.
    expect(resolveDeliveryBlockComponent("summary", "answer-view-model.v1")).not.toBe(
      UnknownDeliveryBlock,
    );
  });
});
