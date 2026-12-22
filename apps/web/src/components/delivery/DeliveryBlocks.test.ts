import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import DeliveryCitationBlock from "./DeliveryCitationBlock.vue";
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";
import DeliveryMetricGridBlock from "./DeliveryMetricGridBlock.vue";
import type { AnswerBlockV1, CitationItemV2 } from "@shared/answer-view-model";
import type { ContentBindingV1 } from "@shared/delivery";

const binding: ContentBindingV1 = {
  claim_ids: [],
  data_view_ids: [],
  comparison_matrix_ids: [],
  calculation_ids: [],
  limitation_ids: [],
  evidence_ids: [],
};

describe("delivery blocks", () => {
  it.each([
    ["100.00 CNY", "CNY", "100.00 元"],
    ["0 kg", "kg", "0 kg"],
    ["0", "kg", "0 kg"],
    ["12.50", null, "12.50"],
  ])("keeps one unit in V1 display and copy for %s", async (formatted, unit, expected) => {
    const block: AnswerBlockV1 = {
      block_id: "values", kind: "metric_grid", order: 1, binding, citation_ids: [],
      visibility: "primary", items: [{
        metric_id: "quantity", label: "计量值", unit, value: formatted.split(" ")[0],
        formatted_value: formatted, trend: "unknown", evidence_ids: ["source"],
      }],
    };
    const html = await renderToString(h(DeliveryMetricGridBlock, { block }));
    expect(html).toContain(`data-copy-value="${expected}"`);
    expect(html.match(/<dd\b[^>]*>(.*?)<\/dd>/s)?.[1].replace(/<[^>]*>/g, "").trim()).toBe(expected);
    expect(block.items[0].formatted_value).toBe(formatted);
  });

  it("shows four core cards and discloses supplementary and quarterly facts without changing their precision", async () => {
    const ids = ['sales_amount_total', 'monthly_summary.mean', 'monthly_summary.peak', 'monthly_summary.low', 'monthly_summary.latest_change', 'monthly_summary.quarter.2025-Q1', 'monthly_summary.quarter.2025-Q2', 'monthly_summary.quarter_change.2025-Q2'];
    const block: AnswerBlockV1 = {
      block_id: "monthly", kind: "metric_grid", order: 1, binding, citation_ids: [],
      visibility: "primary", items: ids.map((metric_id, index) => ({
        metric_id, label: `统计 ${index}`, unit: 'CNY',
        value: `${index}00000000.0100`, formatted_value: `${index}00000000.0100 CNY`, trend: "unknown" as const,
        evidence_ids: ["source"], calculation_id: `calculation-${index}`,
      })),
    };
    const before = JSON.stringify(block);
    const html = await renderToString(h(DeliveryMetricGridBlock, { block, schemaVersion: "answer-view-model.v2" }));
    expect(html).toContain('核心指标概览');
    expect(html).toContain('class="metric-overview"');
    expect(html).toContain('季度合计与已核验变化率');
    expect(html).toContain('2025-Q2');
    expect(html).toContain('data-copy-value="500,000,000.0100 元"');
    expect(html).toContain('>5.00 亿元<');
    expect(html.match(/<details/g)).toHaveLength(2);
    expect(html).not.toMatch(/<details[^>]*\bopen\b/);
    expect(html).not.toContain("无趋势");
    expect(JSON.stringify(block)).toBe(before);
    const partial = { ...block, items: block.items.slice(0, 1) };
    const waiting = await renderToString(h(DeliveryMetricGridBlock, { block: partial, schemaVersion: 'answer-view-model.v2', pendingItems: block.items, receiving: true }));
    expect(waiting).toContain('待接收');
    expect(waiting).not.toContain('>5.00 亿元<');
  });
  it("localizes logistics table units while preserving protected states and evidence", async () => {
    const block: AnswerBlockV1 = {
      block_id: "logistics", kind: "data_table", label: "物流", order: 1,
      binding, citation_ids: [], visibility: "primary", data_view_id: "view",
      columns: [{ column_id: "delivery_quantity_total", label: "metric.delivery_quantity_total", value_type: "decimal", unit: "tonne", width_hint: "normal" }],
      rows: (["supported", "masked", "missing", "conflicted"] as const).map(status => ({
        row_id: status, cells: [{ column_id: "delivery_quantity_total", value: "9007199254740993.0100",
          formatted_value: "9007199254740993.0100 tonne", status, citation_ids: ["source"] }],
      })),
      row_count: 4, preview_row_count: 4, overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
    };
    const before = JSON.stringify(block);
    const html = await renderToString(h(DeliveryTableBlock, { block }));
    expect(html).not.toContain("tonne");
    expect(html.match(/>9007199254740993\.0100 吨/g)).toHaveLength(2);
    expect(html).toContain("已脱敏");
    expect(html).toContain("—");
    expect(html).toContain("吨（存在冲突）");
    expect(JSON.stringify(block)).toBe(before);
  });
  it.each([false, true])("renders formulas in governed summaries in document mode=%s without changing bindings", async documentMode => {
    const block: AnswerBlockV1 = {
      block_id: "formula-summary", kind: "summary", label: "结论", order: 0,
      binding, citation_ids: [], visibility: "primary", headline: "数学公式",
      body: String.raw`区域 $\Omega$，公式 \[F=ma\]`,
    };
    const before = JSON.stringify(block);
    const html = await renderToString(h(DeliveryNarrativeBlock, { block, documentMode }));
    expect(html.match(/class="katex"/g)).toHaveLength(2);
    expect(JSON.stringify(block)).toBe(before);
  });
  it("preserves a continued list and separate formula in a governed document", async () => {
    const block: AnswerBlockV1 = {
      block_id: "steps", kind: "summary", order: 0, binding, citation_ids: [],
      visibility: "primary", body: "3. 核对基准\n4. 计算变化率\n\n$$r=(x-y)/y$$",
    };
    const html = await renderToString(h(DeliveryNarrativeBlock, { block, documentMode: true }));
    expect(html).toMatch(/<ol start="3"[^>]*>/);
    expect(html).toContain('katex-display');
    const formulaOnly = await renderToString(h(DeliveryNarrativeBlock, {
      block: { ...block, body: "$$\\begin{aligned}\nr&=(x-y)/y\n\\end{aligned}$$" },
      documentMode: true,
    }));
    expect(formulaOnly).toContain('class="safe-markdown"');
    expect(formulaOnly).toContain('katex-display');
  });

  it("uses one collapsed notice while keeping blocking limits directly visible", async () => {
    const block: AnswerBlockV1 = {
      block_id: "limits", kind: "limitations", order: 1, binding, citation_ids: [], visibility: "secondary",
      items: [
        ...Array.from({ length: 6 }, (_, index) => ({ limitation_id: `l${index}`, code: `LIMIT_${index}`, message: `具体限制 ${index}`, severity: "warning" as const })),
        { limitation_id: "blocked", code: "BLOCKED", message: "具体限制 0", severity: "blocking" },
      ],
    };
    const before = JSON.stringify(block);
    const html = await renderToString(h(DeliveryNarrativeBlock, { block }));
    expect(html.match(/本次结果存在以下资料或分析限制/g)).toHaveLength(1);
    expect(html).not.toContain("请注意");
    expect(html).not.toMatch(/<details[^>]*\bopen\b/);
    expect(html.slice(0, html.indexOf("<details"))).toContain("具体限制 0");
    expect(html).toContain('role="alert"');
    for (let index = 0; index < 6; index++) expect(html).toContain(`具体限制 ${index}`);
    expect(JSON.stringify(block)).toBe(before);
  });
  it("renders wrapped governed tables and preserves masked/conflicted states", async () => {
    const block: AnswerBlockV1 = {
      block_id: "table",
      kind: "data_table",
      label: "受治理宽表",
      order: 1,
      binding,
      citation_ids: [],
      visibility: "primary",
      data_view_id: "view",
      columns: [
        { column_id: "a", label: "长文本", value_type: "string", width_hint: "wide" },
        { column_id: "b", label: "敏感字段", value_type: "string", width_hint: "normal" },
      ],
      rows: [
        {
          row_id: "row",
          cells: [
            {
              column_id: "a",
              value: "完整显示的长文本",
              status: "conflicted",
              citation_ids: [],
            },
            { column_id: "b", value: null, status: "masked", citation_ids: [] },
          ],
        },
      ],
      row_count: 1,
      preview_row_count: 1,
      overflow: "horizontal_scroll",
      wrap_cells: true,
      sticky_header: true,
    };

    const html = await renderToString(h(DeliveryTableBlock, { block }));

    expect(html).toContain("受治理宽表");
    expect(html).toContain("完整显示的长文本（存在冲突）");
    expect(html).toContain("已脱敏");
    expect(html).toContain("可横向滚动查看所有列");
  });

  it("renders document tables with readable labels, one heading and unchanged values", async () => {
    const block: AnswerBlockV1 = {
      block_id: "document-table", kind: "data_table", label: "提交材料要求", order: 1,
      binding, citation_ids: [], visibility: "primary", data_view_id: "view",
      columns: [
        { column_id: "category", label: "category", value_type: "string", width_hint: "normal" },
        { column_id: "requirement", label: "requirement", value_type: "string", width_hint: "wide" },
      ],
      rows: [{ row_id: "row", cells: [
        { column_id: "category", value: "长期借用（超过一个自然月）", status: "supported", citation_ids: [] },
        { column_id: "requirement", value: "提交完整的借用记录\n保留原始设备编号", status: "supported", citation_ids: [] },
      ] }],
      row_count: 1, preview_row_count: 1, overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
    };
    const before = JSON.stringify(block);
    const html = await renderToString(h(DeliveryTableBlock, { block, documentMode: true, findingStart: 2 }));
    expect(html).toContain("result-table--document");
    expect(html).toContain('scope="col"');
    expect(html).toContain("类别");
    expect(html).toContain("要求");
    expect(html).not.toContain("表格结果");
    expect(html).toContain('aria-label="复制表格"');
    expect(html).toContain("长期借用（超过一个自然月）");
    expect(html).toContain("提交完整的借用记录\n保留原始设备编号");
    expect(JSON.stringify(block)).toBe(before);
  });

  it("renders citation capsules from the canonical CitationItemV2 list", async () => {
    const block: AnswerBlockV1 = {
      block_id: "citations",
      kind: "citations",
      order: 1,
      binding,
      citation_ids: ["citation-1"],
      visibility: "details",
      display: "capsules",
    };
    const citations: CitationItemV2[] = [
      {
        schema_version: "citation-item.v2",
        citation_id: "citation-1",
        evidence_id: "evidence-1",
        source_type: "chunk",
        file_name: "技术标准.pdf",
        page: 7,
        preview_text: "标准表格证据。",
      },
    ];

    const html = await renderToString(h(DeliveryCitationBlock, { block, citations }));

    expect(html).toContain("技术标准.pdf");
    expect(html).toContain("第 7 页");
    expect(html).not.toContain("标准表格证据。");
    expect(html).toContain("1 条");
  });

  it("renders a compact public web citation with its title and safe URL", async () => {
    const block: AnswerBlockV1 = {
      block_id: "web-citations",
      kind: "citations",
      order: 1,
      binding,
      citation_ids: ["web-1"],
      visibility: "details",
      display: "capsules",
    };
    const citations: CitationItemV2[] = [
      {
        schema_version: "citation-item.v2",
        citation_id: "web-1",
        evidence_id: "evidence-web-1",
        source_type: "public_web",
        file_name: "Python 官方文档",
        source_span: "https://docs.python.org/3/",
        preview_text: "Python documentation.",
      },
    ];

    const html = await renderToString(h(DeliveryCitationBlock, { block, citations }));

    expect(html).toContain("Python 官方文档");
    expect(html).not.toContain("Python documentation.");
    expect(html).toContain("docs.python.org");
    expect(html).toContain('href="https://docs.python.org/3/"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('data-source-kind="web"');
  });

  it("labels a temporary attachment citation without exposing its locator", async () => {
    const block: AnswerBlockV1 = {
      block_id: "citations",
      kind: "citations",
      order: 1,
      binding,
      citation_ids: ["citation-attachment"],
      visibility: "details",
      display: "capsules",
    };
    const citations: CitationItemV2[] = [
      {
        schema_version: "citation-item.v2",
        citation_id: "citation-attachment",
        evidence_id: "evidence-attachment",
        source_type: "temporary_attachment",
        file_id: "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      },
    ];

    const html = await renderToString(h(DeliveryCitationBlock, { block, citations }));

    expect(html).toContain("上传附件");
    expect(html).not.toContain("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
  });

  it("keeps database citation lineage out of the ordinary user label", async () => {
    const block: AnswerBlockV1 = {
      block_id: "citations",
      kind: "citations",
      order: 1,
      binding,
      citation_ids: ["citation-internal-42"],
      visibility: "details",
      display: "numbered_list",
    };
    const citations: CitationItemV2[] = [
      {
        schema_version: "citation-item.v2",
        citation_id: "citation-internal-42",
        evidence_id: "evidence-internal-42",
        source_type: "db_row",
        table_id: "DISSUSER.LF_CESHI",
        preview_text: "2025 年销售数据已完成受控聚合。",
      },
    ];

    const html = await renderToString(h(DeliveryCitationBlock, { block, citations }));

    expect(html).toContain("结构化业务数据");
    expect(html).toContain("2025 年销售数据已完成受控聚合。");
    expect(html).not.toContain("DISSUSER.LF_CESHI");
    expect(html).not.toContain("citation-internal-42");
    expect(html).not.toContain("evidence-internal-42");
    expect(html).not.toContain("db_row");
  });

  it("projects internal limitation codes to safe business messages", async () => {
    const block: AnswerBlockV1 = {
      block_id: "limitations",
      kind: "limitations",
      order: 1,
      binding,
      citation_ids: [],
      visibility: "secondary",
      items: [
        {
          limitation_id: "limitation-1",
          code: "PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE",
          message: "PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE",
          severity: "warning",
        },
      ],
    };

    const html = await renderToString(h(DeliveryNarrativeBlock, { block }));

    expect(html).toContain("基准月份数值为零");
    expect(html).not.toContain("PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE");
  });

  it("renders the requested section label and emphasizes structured findings", async () => {
    const block: AnswerBlockV1 = {
      block_id: "actions",
      kind: "key_findings",
      label: "行动建议",
      order: 1,
      binding: { ...binding, claim_ids: ["claim-1"] },
      citation_ids: [],
      visibility: "primary",
      items: [
        {
          finding_id: "finding-1",
          text: "落实书面文件：所有协商结果必须形成盖章文本。",
          statement_kind: "recommendation",
          claim_id: "claim-1",
          citation_ids: [],
          evidence_ids: [],
        },
      ],
    };

    const html = await renderToString(h(DeliveryNarrativeBlock, { block }));

    expect(html).toContain("行动建议");
    expect(html).toContain(">落实书面文件：</strong>");
    expect(html).toContain("1.");
  });

  it("preserves detailed subcases and emphasis without interpreting embedded HTML", async () => {
    const text = "办理步骤：\n先核对编号和配件。\n发现异常时记录部位，不得遗漏。\n<script>unsafe()</script>";
    const block: AnswerBlockV1 = {
      block_id: "details", kind: "key_findings", label: "核心发现", order: 2,
      binding, citation_ids: [], visibility: "primary",
      items: [{ finding_id: "detail", claim_id: "verified-detail", text,
        statement_kind: "fact", evidence_ids: [], citation_ids: [] }],
    };
    const html = await renderToString(h(DeliveryNarrativeBlock, { block, documentMode: true }));
    expect(html).toContain(">办理步骤：</strong>");
    expect(html).toContain("先核对编号和配件。\n发现异常时记录部位，不得遗漏。");
    expect(html.replace(/<!--.*?-->/g, '')).toMatch(/class="finding-prose"[^>]*>先核对编号/);
    expect(block.items[0].text).toBe(text);
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
  });

  it("collapses long document clauses while preserving every clause and visible recommendations", async () => {
    const text = "核对事项：\n- 编号\n- 数量\n- 配件\n- 签字\n- 归还时间";
    const block: AnswerBlockV1 = {
      block_id: "rules", kind: "key_findings", label: "核心发现", order: 2,
      binding, citation_ids: [], visibility: "primary",
      items: [{ finding_id: "rule", claim_id: "claim", text,
        statement_kind: "fact", evidence_ids: [], citation_ids: [] }],
    };
    const html = await renderToString(h(DeliveryNarrativeBlock, { block, documentMode: true }));
    expect(html).toMatch(/<details[^>]*class="finding-copy finding-details"/);
    expect(html).not.toMatch(/<details[^>]*\bopen\b/);
    expect(html).toContain("核对事项：");
    for (const clause of ["编号", "数量", "配件", "签字", "归还时间"]) expect(html).toContain(clause);
    const actions = { ...block, items: block.items.map(item => ({ ...item, statement_kind: "recommendation" as const })) };
    expect(await renderToString(h(DeliveryNarrativeBlock, { block: actions, documentMode: true }))).not.toContain("<details");
    expect(block.items[0].text).toBe(text);
  });

  it("deduplicates legacy limitation messages after safe projection", async () => {
    const block: AnswerBlockV1 = {
      block_id: "limitations",
      kind: "limitations",
      order: 1,
      binding,
      citation_ids: [],
      visibility: "secondary",
      items: [
        {
          limitation_id: "limitation-1",
          code: "ANALYSIS_LIMITATION_LEGACY_TEXT",
          message: "ANALYSIS_DATA_AS_OF_UNKNOWN",
          severity: "warning",
        },
        {
          limitation_id: "limitation-2",
          code: "ANALYSIS_LIMITATION_LEGACY_TEXT",
          message: "ANALYSIS_DATA_AS_OF_UNKNOWN",
          severity: "warning",
        },
      ],
    };

    const html = await renderToString(h(DeliveryNarrativeBlock, { block }));

    expect(html.match(/当前无法确认数据的更新时间/g)).toHaveLength(1);
    expect(html).not.toContain("<details");
    expect(html).not.toContain("ANALYSIS_DATA_AS_OF_UNKNOWN");
  });

  it("explains material attachment limitations without a generic warning", async () => {
    const block: AnswerBlockV1 = {
      block_id: "limitations",
      kind: "limitations",
      order: 1,
      binding,
      citation_ids: [],
      visibility: "secondary",
      items: [
        {
          limitation_id: "limitation-1",
          code: "ANALYSIS_LIMITATION_LEGACY_TEXT",
          message: "ATTACHMENT_SOURCE_TRUNCATED",
          severity: "warning",
        },
      ],
    };

    const html = await renderToString(h(DeliveryNarrativeBlock, { block }));

    expect(html).toContain("附件内容未被完整读取");
    expect(html).not.toContain("数据口径或证据范围限制");
  });
});
