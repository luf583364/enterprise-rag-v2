import { describe, expect, it } from "vitest";

import { mapWithConcurrency } from "./boundedBatch";

describe("mapWithConcurrency", () => {
  it("preserves result order while respecting the concurrency limit", async () => {
    let active = 0;
    let peak = 0;

    const results = await mapWithConcurrency([1, 2, 3, 4, 5], 2, async (value) => {
      active += 1;
      peak = Math.max(peak, active);
      await new Promise((resolve) => setTimeout(resolve, 2));
      active -= 1;
      return value * 10;
    });

    expect(peak).toBe(2);
    expect(results).toEqual([
      { status: "fulfilled", value: 10 },
      { status: "fulfilled", value: 20 },
      { status: "fulfilled", value: 30 },
      { status: "fulfilled", value: 40 },
      { status: "fulfilled", value: 50 },
    ]);
  });

  it("contains one failure and continues the remaining tasks", async () => {
    const results = await mapWithConcurrency(["a", "bad", "c"], 3, async (value) => {
      if (value === "bad") throw new Error("rejected file");
      return value.toUpperCase();
    });

    expect(results[0]).toEqual({ status: "fulfilled", value: "A" });
    expect(results[1]).toMatchObject({ status: "rejected" });
    expect(results[2]).toEqual({ status: "fulfilled", value: "C" });
  });
});
