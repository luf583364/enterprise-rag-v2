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
});
