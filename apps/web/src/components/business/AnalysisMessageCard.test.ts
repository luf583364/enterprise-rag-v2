import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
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
      comparison_time_range: null,
      granularity: null,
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
    presentation: {
      template: "distribution",
      title: "分布分析",
      summary: "展示各分组的确定性汇总结果。",
      primary_chart: "pie",
      primary_metric_id: "sales_amount_total",
      primary_chart_index: 0,
      primary_table_index: 0,
      show_kpis: true,
      detail_mode: "aggregate_table",
      display_order: ["context", "kpis", "primary_chart", "summary", "primary_table", "actions"],
      comparison_labels: [],
    },
  },
  narrative: "【核心指标】本月销售额为 33775.89。",
  narrative_mode: "template",
  fallback_used: false,
  warnings: [],
  source: {
    source_profile: "smoke",
    source_name: "Sales Smoke Dataset",
    production_binding_enabled: false,
    limitations: ["测试数据"],
  },
  detail: {
    detail_id: "detail-1",
    plan_id: "analytics-region",
    source_version: "sales-smoke:1",
    data_as_of: "2026-07-13T06:00:00Z",
    total_rows: 7,
    columns: ["sale_date", "order_id", "sales_amount"],
    page_size: 50,
  },
};

describe("AnalysisMessageCard", () => {
  it("renders API narrative, KPI, chart, table and source metadata through reused components", async () => {
    const html = await renderToString(h(AnalysisMessageCard, { response: RESPONSE }));

    expect(html).toContain("【核心指标】本月销售额为 33775.89。");
    expect(html).toContain("展示各分组的确定性汇总结果。");
    expect(html).toContain("Sales Smoke Dataset");
    expect(html).toContain("销售额");
    expect(html).toContain("¥33,775.89");
    expect(html).toContain("排名和分布");
    expect(html).toContain("East");
    expect(html).toContain("11726.80");
    expect(html).toContain("数据截止");
    expect(html).toContain("数据来源 1 项受治理查询");
    expect(html).toContain("导出正式 XLSX");
    expect(html).toContain("导出正式 PDF");
    expect(html).toContain("查看明细");
    expect(html).toContain("7 条 · 仅显示权限允许字段");
  });

  it("delegates loading presentation to ChartPanel", async () => {
    const html = await renderToString(h(AnalysisMessageCard, { loading: true }));

    expect(html).toContain("正在计算分析结果");
    expect(html).toContain("加载图表数据...");
  });

  it("auto-freezes the verified analysis only for an explicit report request", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./AnalysisMessageCard.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("autoGenerateReport?: boolean");
    expect(source).toContain("props.autoGenerateReport && props.response?.result");
    expect(source).toContain("void generateReportSummary()");
  });

  it("renders bounded T1 product evidence and a public analysis trace", async () => {
    const response: BusinessAnalyticsResponse = {
      ...RESPONSE,
      result: {
        ...RESPONSE.result!,
        knowledge_enrichment: {
          status: "available",
          product_master_id: "pm-resin-a",
          kb_id: "kb-products",
          citations: [
            {
              citation_id: "c1",
              source_type: "chunk",
              file_id: "file-a",
              file_name: "Resin A产品资料.md",
              page: 2,
              score: 0.91,
              preview_text: "产品储存与使用背景。",
            },
          ],
          disclaimer: "以下为与产品/时期相关的知识背景，用于形成待验证假设，不构成因果证明。",
          message: "已找到 1 条与该产品相关的内部知识证据。",
        },
        analysis_trace: {
          trust_level: "T1",
          steps: [
            {
              step_id: "data_query",
              label: "确定性数据计算",
              status: "completed",
              summary: "已完成受治理查询。",
              evidence_count: null,
            },
          ],
          limitations: ["知识背景不构成因果证明"],
        },
      },
    };

    const html = await renderToString(h(AnalysisMessageCard, { response }));

    expect(html).toContain("分析过程");
    expect(html).toContain("T1 · 1 步");
    expect(html).toContain("知识库背景");
    expect(html).toContain("Resin A产品资料.md");
    expect(html).toContain("不构成因果证明");
  });

  it("renders knowledge enrichment separately and hides it when absent", async () => {
    const enriched = structuredClone(RESPONSE) as BusinessAnalyticsResponse & {
      result: NonNullable<BusinessAnalyticsResponse["result"]> & {
        knowledge_enrichment: {
          status: "available";
          product_master_id: string;
          kb_id: string;
          disclaimer: string;
          message: string;
          citations: Array<{
            citation_id: string;
            source_type: "chunk";
            file_id: string;
            file_name: string;
            page: number;
            preview_text: string;
          }>;
        };
      };
    };
    enriched.result.knowledge_enrichment = {
      status: "available",
      product_master_id: "P300",
      kb_id: "kb-products",
      message: "已命中 Resin A 产品资料。",
      disclaimer: "以下为知识库背景信息，非本次数据分析的因果解释。",
      citations: [
        {
          citation_id: "c1",
          source_type: "chunk",
          file_id: "product-policy",
          file_name: "产品管理制度.md",
          page: 2,
          preview_text: "Polymer A 产品适用的知识库制度背景。",
        },
      ],
    };

    const baselineHtml = await renderToString(h(AnalysisMessageCard, { response: RESPONSE }));
    const enrichedHtml = await renderToString(h(AnalysisMessageCard, { response: enriched }));

    expect(baselineHtml).not.toContain("知识库背景");
    expect(enrichedHtml).toContain("知识库背景");
    expect(enrichedHtml).toContain("非本次数据分析的因果解释");
    expect(enrichedHtml).toContain("产品管理制度.md");
    expect(enrichedHtml).toContain("Polymer A 产品适用的知识库制度背景");
  });
});
