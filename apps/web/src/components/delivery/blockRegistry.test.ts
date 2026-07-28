import { describe, expect, it } from "vitest";

import UnknownDeliveryBlock from "./UnknownDeliveryBlock.vue";
import {
  DELIVERY_BLOCK_KINDS,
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
});
