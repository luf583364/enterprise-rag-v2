import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { overviewDashboardFixture } from "@/modules/console/api/mock/overviewDashboard";

describe("overview dashboard visual model", () => {
  it("keeps route composition complete and bounded", () => {
    expect(overviewDashboardFixture.routeShare.reduce((sum, item) => sum + item.value, 0)).toBe(
      100,
    );
    expect(overviewDashboardFixture.routeShare.every((item) => item.value >= 0)).toBe(true);
  });

  it("uses the governed non-refusal definition instead of an ambiguous success rate", () => {
    const metric = overviewDashboardFixture.metrics.find((item) => item.id === "non-refused");
    expect(metric?.label).toBe("非拒绝请求占比");
    expect(metric?.definition).toContain("未被权限或策略拒绝");
  });

  it("separates runtime, observability and knowledge-base status", () => {
    expect(overviewDashboardFixture.statuses.map((item) => item.id)).toEqual([
      "runtime",
      "observability",
      "knowledge",
    ]);
  });

  it("ships no remote runtime dependency in the dashboard view", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./OverviewDashboardView.vue", import.meta.url)),
      "utf8",
    );
    expect(source).not.toMatch(/https?:\/\//);
    expect(source).not.toContain("系统运行正常");
    expect(source).not.toContain("异常 Trace");
  });
});
