import { describe, expect, it } from "vitest";

import { formatDateTime24 } from "@/utils/dateTime";

describe("formatDateTime24", () => {
  it("converts UTC timestamps to the business timezone with a 24-hour clock", () => {
    expect(formatDateTime24("2026-07-24T03:47:31+00:00")).toBe("2026-07-24 11:47:31");
  });

  it("uses hour 00 rather than 24 at midnight", () => {
    expect(formatDateTime24("2026-07-23T16:05:06+00:00")).toBe("2026-07-24 00:05:06");
  });

  it("preserves invalid source values and supports an explicit empty label", () => {
    expect(formatDateTime24("not-a-date")).toBe("not-a-date");
    expect(formatDateTime24(null, "Asia/Shanghai", "暂无数据")).toBe("暂无数据");
  });
});
