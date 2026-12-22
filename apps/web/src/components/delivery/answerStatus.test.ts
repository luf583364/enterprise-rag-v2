import { expect, it } from "vitest";
import { answerStatusLabel } from "./answerStatus";

it.each([
  "DELIVERY_OPTIONAL_CHART_BUDGET_EXCEEDED",
  "DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE",
])("distinguishes a table fallback from missing data (%s)", reason => {
  const reasons = ["DELIVERY_PLAN_DEGRADED", reason];
  expect(answerStatusLabel("partial", reasons)).toBe("已展示表格 · 省略可选图表");
  for (const other of ["DELIVERY_ANALYSIS_OUTPUT_LIMITED", "DELIVERY_FULL_TABLE_EXCEEDS_INLINE_ROW_BUDGET", "UNKNOWN"]) {
    expect(answerStatusLabel("partial", [...reasons, other])).toBe("部分交付");
  }
  expect(answerStatusLabel("refused", reasons)).toBe("已拒绝");
});

it("keeps an unspecified partial answer visibly partial", () => {
  expect(answerStatusLabel("partial", ["DELIVERY_PLAN_DEGRADED"])).toBe("部分交付");
  expect(answerStatusLabel("partial")).toBe("部分交付");
});
