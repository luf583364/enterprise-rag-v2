import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import DeliveryCitationBlock from "./DeliveryCitationBlock.vue";
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";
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

    expect(html).toContain("技术标准.pdf · p.7");
    expect(html).toContain("标准表格证据。");
    expect(html).toContain("1 条");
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
    expect(html).toContain("\n先核对编号和配件。\n发现异常时记录部位，不得遗漏。");
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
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

    expect(html.match(/附件未标注可用于时效判断的业务日期/g)).toHaveLength(1);
    expect(html).toContain("1 项");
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
