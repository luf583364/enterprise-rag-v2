import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import type { BusinessAnalyticsResponse } from "@shared/analytics";
import AnalysisMessageCard from "./AnalysisMessageCard.vue";

vi.mock("vue-echarts", () => ({
  default: { name: "VChart", render: () => null },
}));

const RESPONSE: BusinessAnalyticsResponse = {
  decision: {
    capability: "descriptive_analytics",
    confidence: "rule",
    reason: "rule_match",
    plan: {
      plan_id: "analytics-region",
      analysis_type: "distribution",
      metric_ids: ["sales_amount_total"],
      dimension_ids: ["region"],
      time_range: {
        period_type: "month",
        start: "2025-12-01",
        end: "2025-12-31",
        timezone: "Asia/Shanghai",
      },
      comparison: "none",
      top_n: null,
      filters: {},
      requested_by_role: "admin",
    },
  },
  result: {
    plan_id: "analytics-region",
    generated_at: "2026-07-13T06:00:00Z",
    data_as_of: "2026-07-13T06:00:00Z",
    kpis: [{ metric_id: "sales_amount_total", value: "33775.89" }],
    charts: [
      {
        chart_type: "pie",
        series: [{ data: [["East", "11726.80", "34.72"]] }],
      },
    ],
    tables: [
      {
        title: "排名和分布",
        columns: ["region", "sales_amount_total", "share_pct"],
        rows: [
          ["East", "11726.80", "34.72"],
          ["West", "6812.40", "20.17"],
        ],
      },
    ],
    row_count: 7,
    source_query_ids: ["analytics-region"],
    narrative_facts: {},
  },
  narrative: "【核心指标】本月销售额为 33775.89。",
  narrative_mode: "template",
  fallback_used: false,
  warnings: [],
};

describe("AnalysisMessageCard", () => {
  it("renders API narrative, KPI, chart, table and source metadata through reused components", async () => {
    const html = await renderToString(h(AnalysisMessageCard, { response: RESPONSE }));

    expect(html).toContain("【核心指标】本月销售额为 33775.89。");
    expect(html).toContain("销售额");
    expect(html).toContain("¥33,775.89");
    expect(html).toContain("排名和分布");
    expect(html).toContain("East");
    expect(html).toContain("11726.80");
    expect(html).toContain("数据截止");
    expect(html).toContain("数据来源 1 项受治理查询");
    expect(html).toContain("导出");
  });

  it("delegates loading presentation to ChartPanel", async () => {
    const html = await renderToString(h(AnalysisMessageCard, { loading: true }));

    expect(html).toContain("正在计算分析结果");
    expect(html).toContain("加载图表数据...");
  });
});
