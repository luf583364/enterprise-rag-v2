import { describe, expect, it } from "vitest";

import { formatDateTime24, formatElapsedTime, formatMessageTimestamp } from "@/utils/dateTime";

it.each([
  [300, "0 秒"], [4_200, "4 秒"], [4_800, "4 秒"], [9_999, "9 秒"], [59_999, "59 秒"], [60_000, "1 分钟"],
  [74_000, "1 分钟 14 秒"], [211_000, "3 分钟 31 秒"],
  [3_599_999, "59 分钟 59 秒"], [3_600_000, "1 小时"],
  [3_661_000, "1 小时 1 分钟 1 秒"], [NaN, "—"], [-1, "—"],
])("formats elapsed %s without rounding into an impossible unit", (ms, expected) => {
  expect(formatElapsedTime(ms as number)).toBe(expected);
});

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

describe("formatMessageTimestamp", () => {
  const now = new Date("2026-09-01T12:00:00+08:00");

  it("shows only the time for messages from today", () => {
    expect(formatMessageTimestamp("2026-09-01T09:40:00+08:00", "Asia/Shanghai", now)).toBe(
      "09:40",
    );
  });

  it("shows weekday and time for the previous seven days", () => {
    expect(formatMessageTimestamp("2026-08-30T19:40:00+08:00", "Asia/Shanghai", now)).toBe(
      "周日 19:40",
    );
  });

  it("shows month, day, and time for older messages", () => {
    expect(formatMessageTimestamp("2026-08-24T19:40:00+08:00", "Asia/Shanghai", now)).toBe(
      "8月24日 19:40",
    );
  });

  it("hides missing or invalid values", () => {
    expect(formatMessageTimestamp(null, "Asia/Shanghai", now)).toBe("");
    expect(formatMessageTimestamp("not-a-date", "Asia/Shanghai", now)).toBe("");
  });
});
