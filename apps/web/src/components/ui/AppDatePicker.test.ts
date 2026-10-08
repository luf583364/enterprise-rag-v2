import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import AppDatePicker from "./AppDatePicker.vue";
import { dateValue, localDate, monthDays, parseDateValue, shiftMonth, validTime } from "./calendar";

describe("calendar civil dates", () => {
  it("keeps local dates intact including leap days and years before 100", () => {
    for (const value of ["2024-02-29", "2026-09-10T15:47", "0099-12-31", "0001-01-01", "9999-12-31"]) {
      expect(dateValue(parseDateValue(value)!)).toBe(value.slice(0, 10));
    }
  });
  it.each(["2026-02-29", "2026-04-31", "2026-00-10", "0000-01-01", "2026-09-10T24:00", "2026-09-10T12:60", "2026-09-10T00:00Z", ""]) ("rejects invalid or nonlocal input %s", (value) => {
    expect(parseDateValue(value)).toBeNull();
  });
  it("clamps month navigation and crosses year boundaries", () => {
    expect(dateValue(shiftMonth(localDate(2024, 0, 31), 1))).toBe("2024-02-29");
    expect(dateValue(shiftMonth(localDate(2026, 0, 31), 1))).toBe("2026-02-28");
    expect(dateValue(shiftMonth(localDate(2026, 0, 31), -1))).toBe("2025-12-31");
  });
  it("provides six complete Monday-first weeks with adjacent dates", () => {
    const days = monthDays(localDate(2026, 8, 10));
    expect(days).toHaveLength(42);
    expect(days[0].getDay()).toBe(1);
    expect(dateValue(days[0])).toBe("2026-08-31");
    expect(dateValue(days[41])).toBe("2026-10-11");
    expect(new Set(days.map(dateValue)).size).toBe(42);
  });
  it("rejects empty, fractional and overflowing times without clamping", () => {
    expect(validTime("0", "5")).toBe(true);
    expect(validTime("23", "59")).toBe(true);
    for (const [hour, minute] of [["", "30"], ["24", "00"], ["-1", "00"], ["12", "60"], ["1.5", "00"]]) {
      expect(validTime(hour, minute)).toBe(false);
    }
  });
});

describe("AppDatePicker trigger", () => {
  it("announces the field and exact local value without timezone conversion", async () => {
    const html = await renderToString(h(AppDatePicker, {
      modelValue: "2026-09-10T15:47", withTime: true, ariaLabel: "到期时间",
    }));
    expect(html).toContain("2026-09-10  15:47");
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).toContain('aria-label="到期时间，2026-09-10  15:47"');
    expect(html).not.toContain('type="datetime-local"');
  });
  it("preserves date-only and disabled empty states", async () => {
    const html = await renderToString(h(AppDatePicker, { ariaLabel: "开始日期", disabled: true }));
    expect(html).toContain("请选择日期");
    expect(html).toContain("开始日期，未选择");
    expect(html).toContain("disabled");
  });
});
