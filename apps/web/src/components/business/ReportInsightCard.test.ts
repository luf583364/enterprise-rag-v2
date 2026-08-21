import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import ReportInsightCard from "./ReportInsightCard.vue";

describe("ReportInsightCard", () => {
  it("uses frozen preview fields for the report card and only exposes available actions", async () => {
    const html = await renderToString(
      h(ReportInsightCard, {
        preview: {
          schema_version: 1,
          template_id: "sales_analysis_v1",
          template_version: "2.1.0",
          renderer_version: "report-renderer-2.1.0",
          render_input_hash: "render-hash",
          report: {
            report_id: "report-1",
            title: "销售分析报告",
            subtitle: "2025 年 12 月",
            report_type: "sales_summary",
            period_label: "2025-12-01 至 2025-12-31",
            period_start: "2025-12-01",
            period_end: "2025-12-31",
            data_as_of: "2026-07-18T09:00:00+08:00",
            source_name: "冻结销售快照",
            source_version: "v1",
            snapshot_content_hash: "snapshot-hash",
            trace_id: null,
            report_created_at: "2026-07-18T09:01:00+08:00",
            report_created_by: "owner",
            report_created_by_role: "analyst",
          },
          executive_summary: { narrative: "本期销售额来自冻结快照。", limitations: ["区域字段未开放。"] },
          kpis: [
            { metric_id: "sales", label: "销售额", raw_decimal_string: "100.00", display_value: "100.00", unit: "元", comparison_value: null, comparison_rate: null, status: "ready" },
          ],
          charts: [{ chart_id: "trend", title: "月度销售趋势", chart_type: "line", labels: [], series: [], unit: null, x_axis_label: null, y_axis_label: null, render_warning: null }],
          tables: [],
          detail: { available: true, unavailable_reason: null, frozen_row_count: 1, columns: ["order_id"], preview_rows: [["SO-1"]] },
          data_as_of: "2026-07-18T09:00:00+08:00",
          source: { source_name: "冻结销售快照" },
          limitations: ["区域字段未开放。"],
        },
        sourceQueryCount: 2,
        knowledgeAvailable: true,
      }),
    );

    expect(html).toContain("销售分析报告已生成");
    expect(html).toContain("100.00 元");
    expect(html).toContain("本期销售额来自冻结快照。");
    expect(html).toContain("解释销售趋势");
    expect(html).toContain("查看明细");
    expect(html).toContain("结合知识库了解相关产品");
    expect(html).toContain("2 项受治理查询");
  });
});
