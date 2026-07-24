import { h } from "vue";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it, vi } from "vitest";

import type { BusinessAnalyticsResponse } from "@shared/analytics";
import type { BusinessExecutionStatus, BusinessMessagePayload } from "@shared/business";
import BusinessMessageRenderer from "./BusinessMessageRenderer.vue";

vi.mock("vue-echarts", () => ({
  default: { name: "VChart", render: () => null },
}));

describe("BusinessMessageRenderer", () => {
  it("marks explicit report requests for automatic frozen-report generation", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./BusinessMessageRenderer.vue", import.meta.url)),
      "utf8",
    );
    expect(source).toContain(
      ':auto-generate-report="payload.capability === \'report_generation\'"',
    );
  });

  it("renders a single KPI from the exact Decimal string", async () => {
    const payload = analyticsPayload({
      kpis: [{ metric_id: "sales_amount_total", value: "123456789012345.67" }],
    });
    const html = await render(payload);

    expect(html).toContain("¥123,456,789,012,345.67");
    expect(payload.analytics?.result?.kpis[0].value).toBe("123456789012345.67");
  });

  it("renders a trend as a chart and month table", async () => {
    const payload = analyticsPayload({
      charts: [
        {
          chart_type: "line",
          series: [{ metric_id: "sales_amount_total", data: [["2025-12", "33775.89"]] }],
        },
      ],
      tables: [
        {
          title: "月度趋势",
          columns: ["month", "sales_amount_total"],
          rows: [["2025-12", "33775.89"]],
        },
      ],
    });

    const html = await render(payload);
    expect(html).toContain("月度趋势");
    expect(html).toContain("chart-panel");
    expect(html).toContain("33775.89");
  });

  it("renders Top N ranking with structured rows", async () => {
    const payload = analyticsPayload({
      charts: [{ chart_type: "bar", series: [] }],
      tables: [
        {
          title: "客户排名",
          columns: ["customer", "sales_amount_total"],
          rows: [["C010", "35087.18"]],
        },
      ],
    });
    const html = await render(payload);

    expect(html).toContain("客户排名");
    expect(html).toContain("C010");
    expect(html).toContain("35087.18");
  });

  it("keeps the unknown bucket in a distribution", async () => {
    const payload = analyticsPayload({
      charts: [{ chart_type: "pie", series: [] }],
      tables: [
        { title: "区域分布", columns: ["region", "share_pct"], rows: [["未知区域", "1.33"]] },
      ],
    });
    const html = await render(payload);

    expect(html).toContain("区域分布");
    expect(html).toContain("未知区域");
    expect(html).toContain("1.33");
  });

  it("renders lookup rows without forcing KPI or charts", async () => {
    const html = await render({
      ...basePayload(),
      kind: "lookup",
      capability: "business_lookup",
      lookup: {
        columns: ["order_id", "order_status"],
        rows: [["SM2024010001", "completed"]],
        table_name: "订单查询",
      },
      source: {
        source_profile: "production",
        source_name: "sales_db",
        freshness: "本次受治理查询结果",
        data_as_of: null,
        limitations: [],
        production_binding_enabled: true,
      },
      text: "查询到 1 条订单记录。",
    });

    expect(html).toContain("订单查询");
    expect(html).toContain("SM2024010001");
    expect(html).toContain("sales_db 数据源");
    expect(html).not.toContain("unknown 数据源");
    expect(html).not.toContain("分析结果");
  });

  it.each([
    ["no_data", "未查询到数据"],
    ["capability_not_ready", "能力尚未开放"],
    ["source_binding_not_ready", "数据源尚未绑定"],
    ["permission_denied", "权限不足"],
    ["failed", "请求未完成"],
  ] as Array<[BusinessExecutionStatus, string]>)(
    "renders the %s state without turning it into zero data",
    async (status, expected) => {
      const html = await render({ ...basePayload(), status, text: "状态说明" });
      expect(html).toContain(expected);
      expect(html).not.toContain("¥0");
    },
  );

  it("renders source_unavailable separately from no_data", async () => {
    const html = await render({
      ...basePayload(),
      status: "source_unavailable",
      text: "连接失败",
    });
    expect(html).toContain("数据源暂不可用");
    expect(html).not.toContain("未查询到数据");
  });

  it("renders backend clarification choices instead of a generic text fallback", async () => {
    const payload = analyticsPayload({});
    payload.kind = "text";
    payload.capability = "clarify";
    payload.text = "请补充统计时间。";
    if (payload.analytics) {
      payload.analytics.result = null;
      payload.analytics.clarifications = [
        {
          option_id: "latest_year",
          label: "查看 2020 年销售额",
          message: "2020年销售额是多少？",
        },
      ];
    }

    const html = await render(payload);

    expect(html).toContain("需要补充分析条件");
    expect(html).toContain("查看 2020 年销售额");
  });

  it("shows the mandatory Smoke and production-binding notices", async () => {
    const html = await render(basePayload());
    expect(html).toContain("测试数据，仅用于功能验证，不代表真实业务数据。");
    expect(html).toContain("生产销售分析数据源尚未启用。");
  });

  it("does not expose raw response diagnostics in the user interface", async () => {
    const payload = basePayload();
    payload.raw_response = {
      sql: "select secret from customer",
      api_key: "top-secret",
      filters: { customer_id: "C001" },
      safe: "visible",
    };
    const html = await render(payload);

    expect(html).not.toContain("查看原始响应");
    expect(html).not.toContain("/api/business/analytics");
    expect(html).not.toContain("[已过滤]");
    expect(html).not.toContain("customer_id");
    expect(html).not.toContain("top-secret");
    expect(html).not.toContain("C001");
    expect(html).not.toContain("select secret from customer");
  });
});

function basePayload(): BusinessMessagePayload {
  return {
    kind: "text",
    capability: "general_chat",
    status: "success",
    text: "普通业务对话",
    decision: null,
    analytics: null,
    lookup: null,
    source: {
      source_profile: "smoke",
      freshness: "功能验证数据",
      data_as_of: null,
      limitations: ["测试数据"],
      production_binding_enabled: false,
    },
    diagnostics: {
      request_id: "request-1",
      endpoint: "/api/business/analytics",
      http_status: 200,
      latency_ms: 12,
      error_code: null,
    },
    raw_response: { ok: true },
  };
}

function analyticsPayload(
  resultPatch: Partial<NonNullable<BusinessAnalyticsResponse["result"]>>,
): BusinessMessagePayload {
  const analytics: BusinessAnalyticsResponse = {
    decision: {
      capability: "descriptive_analytics",
      confidence: "rule",
      reason: "rule_match",
      plan: {
        plan_id: "plan-1",
        analysis_type: "total",
        metric_ids: ["sales_amount_total"],
        dimension_ids: [],
        time_range: {
          period_type: "month",
          start: "2025-12-01",
          end: "2025-12-31",
          timezone: "Asia/Shanghai",
        },
        comparison: "none",
        comparison_time_range: null,
        granularity: null,
        top_n: null,
        filters: {},
        requested_by_role: "admin",
      },
    },
    result: {
      plan_id: "plan-1",
      generated_at: "2026-07-13T06:00:00Z",
      data_as_of: "2025-12-31T23:59:59+08:00",
      kpis: [],
      charts: [],
      tables: [],
      row_count: 1,
      source_query_ids: ["analytics-plan-1"],
      narrative_facts: {},
      ...resultPatch,
    },
    narrative: "【数据范围】2025年12月。",
    narrative_mode: "template",
    fallback_used: false,
    warnings: [],
    source: {
      source_profile: "smoke",
      source_name: "Sales Smoke Dataset",
      production_binding_enabled: false,
      limitations: ["测试数据"],
    },
  };
  return {
    ...basePayload(),
    kind: "analytics",
    capability: "descriptive_analytics",
    decision: analytics.decision,
    analytics,
    text: analytics.narrative,
  };
}

async function render(payload: BusinessMessagePayload): Promise<string> {
  return renderToString(h(BusinessMessageRenderer, { payload }));
}
