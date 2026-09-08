import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AnswerViewRenderer from "./AnswerViewRenderer.vue";
import type {
  AnswerBlockV1,
  AnswerBlockV2,
  AnswerViewModelV1,
  AnswerViewModelV2,
  SummaryBlockV1,
} from "@shared/answer-view-model";
import type { ContentBindingV1 } from "@shared/delivery";

const binding: ContentBindingV1 = {
  claim_ids: [],
  data_view_ids: [],
  comparison_matrix_ids: [],
  calculation_ids: [],
  limitation_ids: [],
  evidence_ids: [],
};

function view(
  status: AnswerViewModelV1["status"] = "ready",
  blocks: AnswerBlockV1[] = [],
): AnswerViewModelV1 {
  return {
    schema_version: "answer-view-model.v1",
    view_model_id: "view-test",
    delivery_plan_ref: {
      artifact_id: "plan-test",
      revision: 1,
      artifact_hash: "sha256:plan",
    },
    request_id: "request-test",
    trace_id: "trace-test",
    status,
    locale: "zh-CN",
    timezone: "Asia/Shanghai",
    data_as_of: "2026-07-27 12:00:00",
    blocks,
    citations: [],
    artifacts: [],
    capabilities: [],
    reason_codes: [],
    created_at: "2026-07-27T04:00:00Z",
    content_hash: "sha256:view-test",
  };
}

function analyticsView(blocks: AnswerBlockV2[]): AnswerViewModelV2 {
  return {
    schema_version: "answer-view-model.v2",
    view_model_id: "view-lf-analytics",
    revision: 1,
    delivery_plan_ref: {
      schema_version: "versioned-artifact-ref.v1",
      artifact_id: "plan-lf-analytics",
      artifact_schema_version: "delivery-plan.v2",
      revision: 1,
      artifact_hash: "b".repeat(64),
    },
    request_id: "request-lf-analytics",
    trace_id: "request-lf-analytics",
    status: "partial",
    locale: "zh-CN",
    timezone: "Asia/Shanghai",
    data_as_of: "2025-12-31T00:00:00+08:00",
    blocks,
    citations: [
      {
        schema_version: "evidence-safe-citation.v2",
        citation_id: "citation-lf",
        evidence_id: "evidence-lf",
        source_type: "analytics",
        source_label_key: "sales_order_analytics",
      },
    ],
    artifacts: [],
    capabilities: [],
    reason_codes: ["SOURCE_CURRENCY_UNCONFIRMED"],
    created_at: "2026-08-24T09:00:00+08:00",
    content_hash: "c".repeat(64),
  };
}

const summaryBlock: SummaryBlockV1 = {
  block_id: "summary-test",
  kind: "summary",
  order: 1,
  binding,
  citation_ids: [],
  visibility: "primary",
  headline: "已验证摘要",
  body: "<strong>这里不是 HTML</strong>\n完整换行输出。",
};

function attachmentView(status: AnswerViewModelV1["status"] = "ready"): AnswerViewModelV1 {
  return {
    ...view(status, [
      {
        ...summaryBlock,
        label: "结论",
        headline: null,
        body: "**已验证结论**：按 `OA` 记录执行。",
      },
      {
        ...summaryBlock,
        block_id: "overview",
        order: 2,
        label: "文件概览",
        headline: null,
        body: "本文件包括年休假天数及申请流程。",
      },
      {
        block_id: "findings",
        kind: "key_findings",
        label: "核心发现",
        order: 3,
        binding,
        citation_ids: ["attachment-citation"],
        visibility: "primary",
        items: [
          {
            finding_id: "finding-one",
            claim_id: "claim-one",
            text: "**年休假天数**：满1年不满10年5天；满10年不满20年10天；满20年15天。",
            statement_kind: "fact",
            evidence_ids: ["attachment-evidence"],
            citation_ids: ["attachment-citation"],
          },
          {
            finding_id: "finding-two",
            claim_id: "claim-two",
            text: '<img src=x onerror="alert(1)"> **<script>alert(2)</script>** `javascript:alert(3)`',
            statement_kind: "fact",
            evidence_ids: ["attachment-evidence"],
            citation_ids: ["attachment-citation"],
          },
        ],
      },
      {
        block_id: "limitations",
        kind: "limitations",
        label: "限制说明",
        order: 4,
        binding,
        citation_ids: [],
        visibility: "details",
        items: [
          {
            limitation_id: "limited",
            code: "ATTACHMENT_CHUNKS_UNPROCESSED",
            message: "ATTACHMENT_CHUNKS_UNPROCESSED",
            severity: "warning",
          },
        ],
      },
      {
        block_id: "citations",
        kind: "citations",
        label: "引用来源",
        order: 5,
        binding,
        citation_ids: ["attachment-citation"],
        visibility: "details",
        display: "capsules",
      },
    ]),
    citations: [
      {
        schema_version: "citation-item.v2",
        citation_id: "attachment-citation",
        evidence_id: "attachment-evidence",
        source_type: "temporary_attachment",
        file_name: "考勤4.png",
        page: 1,
        preview_text: "可定位的附件原文。",
      },
    ],
  };
}

describe("attachment document reading", () => {
  it("keeps typed content, order, dates and citations without dashboard metadata", async () => {
    const model = attachmentView();
    const before = JSON.stringify(model);
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));

    expect(html).toContain("is-document");
    for (const hidden of ["已验证交付", "结构化分析", "分析要点", "2 项", "1 项", "1 条"]) {
      expect(html).not.toContain(hidden);
    }
    for (const retained of [
      "结论",
      "文件概览",
      "核心发现",
      "满1年不满10年5天；满10年不满20年10天；满20年15天。",
      "附件仍有未完成处理的内容",
      "考勤4.png · p.1",
      "数据截止：2026-07-27 12:00:00",
    ]) {
      expect(html).toContain(retained);
    }
    expect(html.indexOf("本文件包括")).toBeLessThan(html.indexOf("满1年不满10年5天"));
    expect(html).toContain('aria-label="考勤4.png · p.1，查看引用预览"');
    expect(html).toContain('title="可定位的附件原文。"');
    expect(JSON.stringify(model)).toBe(before);
  });

  it("renders safe inline emphasis but never interprets HTML or links", async () => {
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: attachmentView() }));
    expect(html).toMatch(/<strong[^>]*>已验证结论<\/strong>/);
    expect(html).toMatch(/<strong[^>]*>年休假天数<\/strong>/);
    expect(html).toMatch(/<code[^>]*>OA<\/code>/);
    expect(html).toContain("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;");
    expect(html).toContain("&lt;script&gt;alert(2)&lt;/script&gt;");
    expect(html).not.toMatch(/<img|<script|href="javascript:/);
  });

  it.each(["partial", "failed", "refused"] as const)("retains the %s status", async (status) => {
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: attachmentView(status) }));
    expect(html).toContain(`status-${status}`);
    expect(html).toContain({ partial: "部分交付", failed: "交付失败", refused: "已拒绝" }[status]);
    expect(html).toContain("限制说明");
  });

  it.each(["ordinary", "mixed"])(
    "keeps %s sources in the existing presentation",
    async (source) => {
      const model = attachmentView();
      if (source === "ordinary") model.citations[0].source_type = "chunk";
      else {
        model.citations.push({
          schema_version: "citation-item.v2",
          citation_id: "business-citation",
          evidence_id: "business-evidence",
          source_type: "db_row",
        });
      }
      const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
      expect(html).not.toContain("is-document");
      expect(html).toContain("已验证交付");
      expect(html).toContain("结构化分析");
      expect(html).toContain("分析要点");
      expect(html).toContain("2 项");
      expect(html).toContain("**年休假天数**");
    },
  );

  it.each([
    ["plain text", "年休假天数：  满1年不满10年5天；<img src=x>保持为文字。", true],
    ["inline code", "年休假天数：  按 `OA` 记录执行；<img src=x>保持为文字。", false],
  ] as const)("preserves the existing lead and body rules for %s", async (_name, text, hasLead) => {
    const model = attachmentView();
    const findings = model.blocks.find((block) => block.kind === "key_findings");
    if (findings?.kind !== "key_findings") throw new Error("Missing finding fixture");
    findings.items[0].text = text;
    const before = JSON.stringify(model);
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
    expect(/<strong[^>]*>年休假天数：<\/strong>/.test(html)).toBe(hasLead);
    expect(html).toContain(hasLead ? "  满1年不满10年5天；" : "年休假天数：  按 ");
    expect(html).toContain("&lt;img src=x&gt;保持为文字。");
    if (!hasLead) expect(html).toMatch(/<code[^>]*>OA<\/code>/);
    expect(html).not.toContain("<img");
    expect(JSON.stringify(model)).toBe(before);
  });

  it("keeps typed tables without inventing table structure from narrative", async () => {
    const model = attachmentView();
    model.blocks = [
      { ...summaryBlock, label: null, headline: null, body: "|文字|\n|---|\n|仍是正文|" },
      {
        block_id: "typed-table",
        kind: "data_table",
        order: 2,
        binding,
        citation_ids: ["attachment-citation"],
        visibility: "details",
        label: "已验证明细",
        data_view_id: "approved-data",
        row_count: 1,
        preview_row_count: 1,
        overflow: "horizontal_scroll",
        wrap_cells: true,
        sticky_header: true,
        columns: [
          { column_id: "days", label: "天数", value_type: "integer", width_hint: "compact" },
        ],
        rows: [
          {
            row_id: "approved-row",
            cells: [
              {
                column_id: "days",
                value: 15,
                formatted_value: "15 天",
                status: "supported",
                citation_ids: ["attachment-citation"],
              },
            ],
          },
        ],
      },
    ];
    model.data_as_of = null;
    const before = JSON.stringify(model);
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
    expect(html).toContain("摘要");
    expect(html).toContain("|文字|\n|---|\n|仍是正文|");
    expect(html.match(/<table(?:\s|>)/g)).toHaveLength(1);
    expect(html).toContain("已验证明细");
    expect(html).toContain("15 天");
    expect(html).toContain('tabindex="0"');
    expect(html).not.toContain('class="view-meta"');
    expect(JSON.stringify(model)).toBe(before);
  });
});

describe("AnswerViewRenderer", () => {
  it("renders typed blocks in order and treats content as text", async () => {
    const later = { ...summaryBlock, block_id: "later", order: 20, body: "第二块" };
    const earlier = {
      ...summaryBlock,
      block_id: "earlier",
      order: 10,
      body: `第一块\n${summaryBlock.body}`,
    };
    const html = await renderToString(
      h(AnswerViewRenderer, { viewModel: view("ready", [later, earlier]) }),
    );

    expect(html).toContain("已验证交付");
    expect(html).toContain("数据截止：2026-07-27 12:00:00");
    expect(html.indexOf("第一块")).toBeLessThan(html.indexOf("第二块"));
    expect(html).toContain("&lt;strong&gt;这里不是 HTML&lt;/strong&gt;");
    expect(html).not.toContain("<strong>这里不是 HTML</strong>");
  });

  it("covers loading, empty, error and partial states", async () => {
    const loading = await renderToString(h(AnswerViewRenderer, { state: "loading" }));
    const empty = await renderToString(h(AnswerViewRenderer, { state: "empty" }));
    const error = await renderToString(
      h(AnswerViewRenderer, { state: "error", errorMessage: "受控失败" }),
    );
    const partial = await renderToString(
      h(AnswerViewRenderer, { viewModel: view("partial", [summaryBlock]) }),
    );

    expect(loading).toContain("正在整理交付视图");
    expect(empty).toContain("暂无可展示结果");
    expect(error).toContain("受控失败");
    expect(error).toContain('role="alert"');
    expect(partial).toContain("部分交付");
    expect(partial).toContain("当前结果只覆盖已验证证据");
  });

  it("renders refused and unknown blocks without breaking the view", async () => {
    const refusal: AnswerBlockV1 = {
      block_id: "refusal",
      kind: "refusal",
      order: 1,
      binding,
      citation_ids: [],
      visibility: "primary",
      title: "授权不足",
      message: "无法访问请求范围。",
      reason_code: "AUTHORIZED_SCOPE_INSUFFICIENT",
      recoverable: true,
      suggested_actions: ["缩小范围"],
    };
    const unknown = {
      block_id: "future",
      kind: "future_rich_card",
      order: 2,
      binding,
      citation_ids: [],
      visibility: "secondary",
    } as unknown as AnswerBlockV1;

    const html = await renderToString(
      h(AnswerViewRenderer, { viewModel: view("refused", [refusal, unknown]) }),
    );

    expect(html).toContain("已拒绝");
    expect(html).toContain("授权不足");
    expect(html).toContain("无法访问请求范围。");
    expect(html).not.toContain("AUTHORIZED_SCOPE_INSUFFICIENT");
    expect(html).toContain("暂不支持的内容区块");
    expect(html).not.toContain("future_rich_card");
  });

  it("does not use v-html and keeps a bounded internal table scroller", () => {
    const rendererSource = readFileSync(
      fileURLToPath(new URL("./AnswerViewRenderer.vue", import.meta.url)),
      "utf8",
    );
    const tableSource = readFileSync(
      fileURLToPath(new URL("../DynamicResultTable.vue", import.meta.url)),
      "utf8",
    );

    expect(rendererSource).not.toContain("v-html");
    expect(tableSource).toContain("overflow-x: auto");
    expect(tableSource).toContain("white-space: pre-wrap");
    expect(tableSource).toContain('tabindex="0"');
  });

  it("keeps narrative delivery in a continuous reading layout instead of separate cards", () => {
    const rendererSource = readFileSync(
      fileURLToPath(new URL("./AnswerViewRenderer.vue", import.meta.url)),
      "utf8",
    );
    const narrativeSource = readFileSync(
      fileURLToPath(new URL("./DeliveryNarrativeBlock.vue", import.meta.url)),
      "utf8",
    );

    expect(rendererSource).toContain("gap: 0");
    expect(narrativeSource).toContain("border-top: 1px solid var(--c-border)");
    expect(narrativeSource).toContain("border-left: 3px solid var(--c-brand)");
    expect(narrativeSource).not.toContain("box-shadow: var(--panel-shadow-soft)");
  });

  it("dispatches analytics v2 blocks without changing Decimal strings", async () => {
    const blocks: AnswerBlockV2[] = [
      {
        block_id: "metrics",
        kind: "metric_grid",
        label: "2025 年指标",
        order: 1,
        binding,
        citation_ids: ["citation-lf"],
        visibility: "primary",
        items: [
          {
            metric_id: "sales_amount_total",
            label: "销售总额",
            value_type: "decimal",
            value: "14204779443.75",
            formatted_value: "14204779443.75",
            unit: null,
            trend: "unknown",
            evidence_ids: ["evidence-lf"],
          },
          {
            metric_id: "delivery_quantity_total",
            label: "实际出库量",
            value_type: "decimal",
            value: "1890916.125",
            formatted_value: "1890916.125 tonne",
            unit: "tonne",
            trend: "unknown",
            evidence_ids: ["evidence-lf"],
          },
        ],
      },
      {
        block_id: "table",
        kind: "data_table",
        label: "月度销售趋势",
        order: 2,
        binding,
        citation_ids: ["citation-lf"],
        visibility: "details",
        data_view_id: "view-monthly-sales",
        columns: [
          { column_id: "month", label: "月份", value_type: "string", width_hint: "compact" },
          {
            column_id: "sales_amount_total",
            label: "销售总额",
            value_type: "decimal",
            width_hint: "normal",
          },
        ],
        rows: [
          {
            row_id: "2025-01",
            cells: [
              {
                column_id: "month",
                value_type: "string",
                value: "2025-01",
                formatted_value: "2025-01",
                status: "supported",
                citation_ids: ["citation-lf"],
              },
              {
                column_id: "sales_amount_total",
                value_type: "decimal",
                value: "1418332346",
                formatted_value: "1418332346",
                status: "supported",
                citation_ids: ["citation-lf"],
              },
            ],
          },
        ],
        row_count: 1,
        preview_row_count: 1,
        overflow: "horizontal_scroll",
        wrap_cells: true,
        sticky_header: true,
      },
      {
        block_id: "chart",
        kind: "chart",
        label: "月度销售趋势",
        order: 3,
        binding,
        citation_ids: ["citation-lf"],
        visibility: "primary",
        chart_type: "line",
        title: "月度销售趋势",
        unit: null,
        categories: ["2025-01"],
        series: [
          {
            series_id: "sales-series",
            label: "销售总额",
            value_type: "decimal",
            values: ["1418332346"],
            data_view_id: "view-monthly-sales",
            evidence_ids: ["evidence-lf"],
          },
        ],
        accessible_summary: "图表数据与可访问表格一致。",
        accessible_table_block_id: "table",
      },
      {
        block_id: "limitations",
        kind: "limitations",
        label: "口径限制",
        order: 4,
        binding,
        citation_ids: [],
        visibility: "details",
        items: [
          {
            limitation_id: "currency-unconfirmed",
            code: "SOURCE_CURRENCY_UNCONFIRMED",
            message: "金额单位尚未确认。",
            severity: "warning",
          },
        ],
      },
      {
        block_id: "citations",
        kind: "citations",
        label: "引用来源",
        order: 5,
        binding,
        citation_ids: ["citation-lf"],
        visibility: "details",
        display: "capsules",
      },
    ];

    const html = await renderToString(h(AnswerViewRenderer, { viewModel: analyticsView(blocks) }));

    expect(html).toContain("14204779443.75");
    expect(html).not.toContain("is-document");
    expect(html).toContain("1418332346");
    expect(html.match(/1890916\.125 tonne/g)).toHaveLength(1);
    expect(html).toContain("金额单位尚未确认。");
    expect(html).toContain("销售订单数据");
    expect(html).not.toContain("SOURCE_CURRENCY_UNCONFIRMED");
    expect(html).not.toContain("sales_order_analytics");
    expect(html).not.toContain("citation-lf");
    expect(html).not.toContain("cccccccccccc");
    expect(html).not.toContain("可访问数据表：table");
    expect(html).not.toMatch(/CNY|人民币|美元/);

    const chartSource = readFileSync(
      fileURLToPath(new URL("./DeliveryChartBlock.vue", import.meta.url)),
      "utf8",
    );
    expect(chartSource).not.toMatch(/Number\s*\(|parseFloat\s*\(|parseInt\s*\(/);
    expect(chartSource).toContain("data: series.values");
  });

  it("degrades non-line analytics v2 charts without changing v1 delivery", async () => {
    const unsupportedChart = {
      block_id: "chart",
      kind: "chart",
      order: 1,
      binding,
      citation_ids: [],
      visibility: "primary",
      chart_type: "bar",
      title: "不批准的图表",
      categories: ["2025-01"],
      series: [],
      accessible_summary: "",
      accessible_table_block_id: "table",
    } as unknown as AnswerBlockV2;
    const v2Html = await renderToString(
      h(AnswerViewRenderer, { viewModel: analyticsView([unsupportedChart]) }),
    );
    const v1Html = await renderToString(
      h(AnswerViewRenderer, { viewModel: view("ready", [summaryBlock]) }),
    );

    expect(v2Html).toContain("暂不支持的内容区块");
    expect(v2Html).toContain("当前内容形式暂不支持展示");
    expect(v2Html).not.toContain("unsupported_v2_chart");
    expect(v2Html).not.toContain("类型 <code");
    expect(v1Html).toContain("已验证摘要");
    expect(v1Html).toContain("&lt;strong&gt;这里不是 HTML&lt;/strong&gt;");
  });
});
