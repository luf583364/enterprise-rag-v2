import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { h } from "vue";
import { topicParagraphs } from "@/utils/safeMarkdown";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import DeliveryDraftRenderer from "./DeliveryDraftRenderer.vue";
import MessageBubble from "../MessageBubble.vue";
import type { DeliveryDraft } from "@/utils/deliveryStream";
import AnswerViewRenderer from "./AnswerViewRenderer.vue";
import { answerViewFromStructuredResult, structuredResultFromMessage } from "@/utils/messageStructuredResult";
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

it.each([false, true])("renders verified knowledge structure with a date-only limitation=%s", async dateOnly => {
  const model = view("partial", [{
    ...summaryBlock, block_id: "goal-summary-1", headline: null, label: null,
    body: "#### 【办理流程】\n\n- 提交申请\n  - 填表\n- 等待批准\n  - 留存回执\n\n**特别说明**\n\n单位：按下表计量。\n\n### 计量单位\n\n|category|单位|\n|---|---|\n|事假|小时|\n\n〔1〕",
  }]);
  model.view_model_id = "goal-answer-1";
  model.reason_codes = dateOnly ? ["GOAL_DELIVERY_PARTIAL", "GOAL_DELIVERY_DOCUMENT_DATE_ONLY"] : ["GOAL_DELIVERY_PARTIAL"];
  const html = await renderToString(h(AnswerViewRenderer, { viewModel: model, reportMode: true }));
  expect(html).toContain(dateOnly ? "已按文档作答 · 有效性待确认" : "部分交付");
  expect(html).not.toContain(">摘要<");
  expect(html).toMatch(/<h4\b[^>]*>[\s\S]*?【办理流程】[\s\S]*?<\/h4>/);
  expect(html.match(/<h3\b/g)).toHaveLength(1);
  expect(html.match(/<ul\b/g)).toHaveLength(3);
  expect(html).toMatch(/<strong\b[^>]*>特别说明<\/strong>/);
  expect(html).not.toMatch(/<strong\b[^>]*>单位：/);
  expect(html).toContain("category");
  expect(html).toMatch(/<table\b/);
  expect(html).toContain('aria-label="引用 1"');
});

it("preserves attachment paragraphs, nested lists and supplied order without inventing a report layout", async () => {
  const paragraph = "这是同一段中的限定条件。".repeat(30);
  const model = view("partial", [
    { kind: "summary", body: paragraph, block_id: "lead", binding, citation_ids: [], visibility: "primary", order: 0 },
    ...["### 规则差异\n\n- 配置\n  - 使用默认值\n- 上传\n  - 保留两份记录", "### 存储\n\n保留业务记录。", "### 审计\n\n记录访问。"].map((text, i) => ({
      kind: "key_findings" as const, block_id: "topic-" + i, binding, citation_ids: [], visibility: "primary" as const, order: i + 1,
      items: [{ finding_id: "f" + i, claim_id: "c" + i, text, statement_kind: "fact" as const, evidence_ids: [], citation_ids: [] }],
    })),
  ]);
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const html = await renderToString(h(AnswerViewRenderer, { viewModel: model, externalStatus: true }));
  expect(html).not.toContain("附件总结");
  expect(html).not.toContain("reading-pairs");
  expect(html).not.toContain("reading-topic");
  expect(html).not.toContain("is-lead");
  expect(html).toContain(paragraph);
  expect(html.match(/<ul\b/g)?.length).toBe(3);
  expect(html).toContain("使用默认值");
  expect(html.indexOf(paragraph)).toBeLessThan(html.indexOf("规则差异"));
  expect(html.indexOf("规则差异")).toBeLessThan(html.indexOf("存储"));
  expect(html).toBe(await renderToString(h(AnswerViewRenderer, {
    viewModel: JSON.parse(JSON.stringify(model)), externalStatus: true,
  })));
});

it("reflows dense explanations without breaking code, quotes or exact text", () => {
  const token = "`alpha。beta`";
  const quote = "“保留此句。也保留下一句。”";
  const text = "核对".repeat(34) + token + "。" + quote + "注意".repeat(36) + "。其余条件照原文。";
  const paragraphs = topicParagraphs(text);
  expect(paragraphs.length).toBeGreaterThan(1);
  expect(paragraphs.join("")).toBe(text);
  expect(paragraphs.some(line => line.includes(token))).toBe(true);
  expect(paragraphs.some(line => line.includes(quote))).toBe(true);
});

it("keeps a sole informational citation note quiet and accessible", async () => {
  const model = view("ready", [{
    kind: "limitations", block_id: "source", order: 1, binding, citation_ids: [], visibility: "primary",
    items: [{ limitation_id: "s", code: "ATTACHMENT_CITATION_SCOPE_INFO", severity: "info", message: "已核对引用。" }],
  }]);
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
  expect(html).toContain("is-citation-note");
  expect(html).toContain("已核对引用。");
  expect(html).not.toContain("is-limitation");
});

it("leads with the supplied verification causes and preserves all details collapsed", async () => {
  const summary = "1 项缺少原文支持；3 项未取得有效核验回执。相关内容未交付。";
  const model = view("partial", [{
    kind: "limitations", block_id: "limits", order: 0, binding, citation_ids: [], visibility: "primary",
    items: [
      { limitation_id: "scope", code: "ATTACHMENT_SELECTED_RANGE_ONLY", message: "按所引片段核对。", severity: "warning" },
      { limitation_id: "rejected", code: "ANALYSIS_CANDIDATE_CLAIMS_REJECTED", message: summary, severity: "warning" },
    ],
  }]);
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
  expect(html.indexOf(summary)).toBeLessThan(html.indexOf("<details"));
  expect(html).not.toMatch(/<details[^>]* open/);
  expect(html).toContain("按所引片段核对。");
});

it("renders new demand-driven content unchanged on restore without inferred report headings or missing-file actions", async () => {
  const model = view("ready", [{
    kind: "key_findings", block_id: "one", order: 0, binding, citation_ids: [], visibility: "primary",
    items: [{ finding_id: "f1", claim_id: "c1", text: "期限为五天。", statement_kind: "fact", evidence_ids: [], citation_ids: [] }],
  }, {
    kind: "actions", block_id: "actions", order: 1, binding, citation_ids: [], visibility: "secondary",
    actions: [{ action_id: "missing", action_type: "open_artifact", target_artifact_id: "absent", label: "打开文件", enabled: true }],
  }]);
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const render = (value: AnswerViewModelV1) => renderToString(h(AnswerViewRenderer, { viewModel: value, reportMode: true, externalStatus: true }));
  const live = await render(model);
  expect(live).toBe(await render(JSON.parse(JSON.stringify(model))));
  expect(live).toContain("期限为五天。");
  for (const unwanted of ["已验证结论", "文件概览", "结构化分析", "行动建议", "打开文件", "item-index", "is-report"])
    expect(live).not.toContain(unwanted);
});

it("renders one list only for the unlabeled group supplied by attachment Delivery", async () => {
  const values = ["场地免费开放。", "入口在东门。", "周三闭馆。"];
  const model = view("ready", [{
    kind: "key_findings", block_id: "items", order: 0, binding, citation_ids: [], visibility: "primary",
    items: values.map((text, i) => ({
      finding_id: "f" + i, claim_id: "c" + i, statement_kind: "fact" as const, text,
      evidence_ids: ["e1"], citation_ids: [],
    })),
  }]);
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const render = (value: AnswerViewModelV1) => renderToString(h(AnswerViewRenderer, { viewModel: value }));
  const html = await render(model);
  expect(html).toBe(await render(JSON.parse(JSON.stringify(model))));
  expect(html.match(/<ul\b/g)).toHaveLength(1);
  expect(html.match(/<li\b/g)).toHaveLength(values.length);
  const visible = html.replace(/<[^>]+>/g, "");
  for (const text of values) expect(visible.split(text)).toHaveLength(2);
  model.blocks[0].label = "补充建议";
  expect(await render(model)).not.toContain("<ul");
});

it("uses the shared footer sources for new output while standalone readers retain source access", async () => {
  const model = attachmentView();
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const before = JSON.stringify(model);
  const standalone = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
  const inChat = await renderToString(h(AnswerViewRenderer, { viewModel: model, externalSources: true }));
  expect(standalone).toContain('class="inline-evidence"');
  expect(inChat).not.toContain('class="inline-evidence"');
  expect(JSON.stringify(model)).toBe(before);
});

it("renders the entire topical finding before any interaction and keeps its sentence order", async () => {
  const sentences = ["甲".repeat(65) + "。", "乙".repeat(65) + "。"];
  const model = view("ready", [{
    kind: "key_findings", block_id: "one", order: 0, binding, citation_ids: [], visibility: "primary",
    items: [{ finding_id: "f1", claim_id: "c1", text: "### 交接安排\n\n" + sentences.join(""),
      statement_kind: "fact", evidence_ids: [], citation_ids: [] }],
  }]);
  model.capabilities = [{ capability_id: "attachment-demand-output.v1", enabled: true }];
  const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
  expect(html).toContain("交接安排");
  expect(html).not.toContain("<details");
  expect(html.indexOf(sentences[0])).toBeGreaterThan(0);
  expect(html.indexOf(sentences[1])).toBeGreaterThan(html.indexOf(sentences[0]));
  expect(html).toContain(sentences.join(""));
});

it.each(["pending", "failed", "ready"] as const)("retains %s file status and offers only a supported ready operation", async status => {
  const model = view("partial", [{ kind: "artifact", block_id: "file", artifact_id: "report-one", artifact_kind: "report",
    title: "材料报告", status, open_mode: "drawer", order: 0, binding, citation_ids: [], visibility: "primary" }, {
    kind: "actions", block_id: "actions", order: 1, binding, citation_ids: [], visibility: "primary",
    actions: [
      { action_id: "open", action_type: "open_artifact", target_artifact_id: "report-one", enabled: true, label: "打开文件" },
      { action_id: "pdf", action_type: "export_pdf", target_artifact_id: "report-one", enabled: true, label: "下载 PDF" },
    ],
  }]);
  model.artifacts = [{ artifact_id: "report-one", kind: "report", version: "1", title: "材料报告", status,
    snapshot_ref: model.delivery_plan_ref, available_formats: status === "ready" ? ["html"] : [], created_at: model.created_at }];
  const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
  expect(html).toContain(status === "ready" ? "报告已就绪" : status === "failed" ? "报告生成失败" : "报告正在准备");
  expect(html).not.toContain("下载 PDF");
  expect(html.includes("打开文件")).toBe(status === "ready");
});

it("keeps server-selected supplementary metrics collapsed for live and restored views", async () => {
  const html = await renderToString(h(AnswerViewRenderer, {
    viewModel: analyticsView([{
      kind: "metric_grid", block_id: "supplementary", label: "delivery.metrics.supplementary",
      order: 0, binding: { ...binding, data_view_ids: ["summary-view"], calculation_ids: ["calc"] },
      citation_ids: [], visibility: "details", items: [{
        metric_id: "monthly_summary.latest", label: "末月", value_type: "decimal", value: "123.4500",
        formatted_value: "123.4500 count", unit: "count", calculation_id: "calc", claim_id: null,
        evidence_ids: [], trend: "unknown", comparison_text: null,
      }],
    }]),
    reportMode: true,
  }));
  expect(html).toContain("<details");
  expect(html).toContain("变化与补充统计");
  expect(html).toContain("123.4500");
  expect(html).not.toMatch(/<details[^>]*\sopen(?:\s|>)/);
});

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
  it("uses the same final reading for a sealed attachment with or without a live draft", async () => {
    const model = attachmentView();
    const draft: DeliveryDraft = {
      requestId: model.request_id, traceId: model.trace_id, viewModelId: model.view_model_id,
      sequence: 1, manifest: {
        operation: "begin", view_schema_version: model.schema_version, citations: model.citations,
        blocks: [], expected_content_hash: model.content_hash, delivery_plan_ref: model.delivery_plan_ref,
        locale: model.locale, timezone: model.timezone,
      }, blocks: [],
    };
    const render = (status: "complete" | "streaming" | "error", live: boolean) =>
      renderToString(h(MessageBubble, { reportMode: true, message: {
        id: "file", role: "assistant", status, content: "", citations: [], answerView: model,
        ...(live ? { deliveryDraft: draft } : {}),
      } }));
    const history = await render("complete", false);
    expect(history).toContain("已验证结论");
    expect(await render("complete", true)).toEqual(history);
    for (const state of ["streaming", "error"] as const) {
      expect(await render(state, true)).toContain("delivery-draft");
    }
  });
  it("keeps the Delivery-selected unavailable answer visible while incidental limits stay folded", async () => {
    const model = view("partial", [{
      kind: "limitations", block_id: "answer-unavailable", label: "限制说明", order: 0,
      binding: { ...binding, limitation_ids: ["unavailable"] }, citation_ids: [], visibility: "primary",
      items: [{ limitation_id: "unavailable", code: "ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE",
        message: "当前已核验材料不足以回答该问题。", severity: "warning" }],
    }, {
      kind: "limitations", block_id: "incidental", label: "限制说明", order: 1,
      binding: { ...binding, limitation_ids: ["range", "as-of"] }, citation_ids: [], visibility: "secondary",
      items: [
        { limitation_id: "range", code: "ATTACHMENT_SELECTED_RANGE_ONLY", message: "仅核对已选择范围。", severity: "warning" },
        { limitation_id: "as-of", code: "ANALYSIS_DATA_AS_OF_UNKNOWN", message: "资料截至时间未知。", severity: "warning" },
      ],
    }]);
    const restored = answerViewFromStructuredResult(JSON.parse(JSON.stringify(
      structuredResultFromMessage({ answerView: model }),
    )));
    for (const viewModel of [model, restored]) {
      const html = await renderToString(h(AnswerViewRenderer, { viewModel, reportMode: true }));
      const defaultVisible = html.replace(/<details\b[^>]*>[\s\S]*?<\/details>/g, "");
      expect(defaultVisible).toContain("当前已核验材料不足以回答该问题。");
      expect(defaultVisible).not.toContain("仅核对已选择范围。");
      expect(html).toContain("仅核对已选择范围。");
      expect(html).not.toMatch(/<details[^>]*\sopen(?:\s|>)/);
    }
  });

  it.each(["primary", "details"] as const)("preserves %s overview visibility after history restoration", async (visibility) => {
    const model = attachmentView();
    const overview = model.blocks.find(block => block.block_id === "overview")!;
    overview.visibility = visibility;
    const restored = answerViewFromStructuredResult(JSON.parse(JSON.stringify(
      structuredResultFromMessage({ answerView: model }),
    )));
    for (const viewModel of [model, restored]) {
      const html = await renderToString(h(AnswerViewRenderer, { viewModel, reportMode: true }));
      expect(html).toContain("本文件包括年休假天数及申请流程。");
      const overviewDisclosure = /<details[^>]*><summary[^>]*>文件概览<\/summary>/;
      if (visibility === "details") expect(html).toMatch(overviewDisclosure);
      else expect(html).not.toMatch(overviewDisclosure);
    }
  });

  it("keeps per-finding source buttons when the persisted attachment view is restored", async () => {
    const model = attachmentView();
    const findings = model.blocks.find(block => block.kind === "key_findings");
    if (!findings || findings.kind !== "key_findings") throw new Error("missing findings");
    model.citations = [1, 2].map(index => ({ ...model.citations[0],
      citation_id: `citation-${index}`, evidence_id: `evidence-${index}`,
      file_id: "same-attachment", source_span: `paragraph-${index}`,
    }));
    findings.items.forEach((item, index) => { item.citation_ids = [`citation-${index + 1}`]; });
    findings.citation_ids = model.citations.map(citation => citation.citation_id);
    const restored = JSON.parse(JSON.stringify(model));
    const html = await renderToString(h(AnswerViewRenderer, {
      viewModel: restored, compactSources: true, externalSources: true,
    }));
    expect(html.match(/class="inline-evidence"/g)).toHaveLength(2);
    expect(restored.citations).toEqual(model.citations);
    expect(restored.blocks).toEqual(model.blocks);
  });

  it("groups independently verified recommendation steps by their typed block label", async () => {
    const model = attachmentView("partial");
    const actions = model.blocks.find((block) => block.kind === "key_findings");
    if (!actions || actions.kind !== "key_findings") throw new Error("missing fixture findings");
    model.blocks = model.blocks.filter((block) => block.label !== "行动建议");
    for (const [index, audience] of ["员工端", "HR端"].entries()) {
      model.blocks.push({ ...actions, block_id: `audience-${index}`, label: audience, order: 10 + index,
        items: [{ ...actions.items[0], finding_id: `step-${index}`, statement_kind: "recommendation",
          text: `建议${index}：保留这一条已核验建议。` }],
      });
    }
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
    expect(html.match(/>行动建议<\/h2>/g)).toHaveLength(1);
    expect(html).toMatch(/<h3[^>]*>员工端<\/h3>/);
    expect(html).toMatch(/<h3[^>]*>HR端<\/h3>/);
    expect(html.indexOf("HR端")).toBeLessThan(html.lastIndexOf("限制说明"));
  });

  it("keeps one core heading, continuous topic numbers, typed records and grouped actions before notices", async () => {
    const model = attachmentView("partial");
    const findings = model.blocks.find((block) => block.kind === "key_findings")!;
    if (findings.kind !== "key_findings") throw new Error("missing fixture findings");
    findings.items = [1, 2, 3].map((index) => ({ ...findings.items[0], finding_id: `finding-${index}`, claim_id: `claim-${index}`, text: `规则${index}：\n- 子项甲\n- 子项乙` }));
    model.blocks.push({
      block_id: "records", kind: "data_table", label: "各类请假证明要求", order: 3.5,
      binding: { ...binding, claim_ids: ["record-claim"], data_view_ids: ["records"] },
      citation_ids: [], visibility: "primary", data_view_id: "records",
      columns: ["请假类型", "需提交证明材料", "提交时点/方式"].map((label, index) => ({ column_id: `c${index}`, label, value_type: "string", width_hint: "normal" })),
      rows: Array.from({ length: 5 }, (_, index) => ({ row_id: `r${index}`, cells: ["假别", "证明原件", "5个工作日内"].map((value, column) => ({ column_id: `c${column}`, value: `${value}${index}`, status: "supported", citation_ids: [] })) })),
      row_count: 5, preview_row_count: 5, overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
    });
    model.blocks.push({ ...findings, block_id: "last-finding", order: 3.6, items: [{ ...findings.items[0], text: "考勤异常：\n- 无出勤记录" }] });
    model.blocks.push({ ...findings, block_id: "actions", label: "行动建议", order: 3.7, items: ["员工端", "HR端"].map((group, index) => ({ ...findings.items[0], finding_id: `action-${index}`, text: `${group}：\n1. 建议提前准备。\n2. 建议保留材料。`, statement_kind: "recommendation" })) });
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
    expect(html.match(/>核心发现<\/h2>/g)).toHaveLength(1);
    expect(html).toMatch(/4\. 各类请假证明要求/);
    expect(html).toMatch(/class="item-index"[^>]*>5\.<\/span>/);
    expect(html).toContain("is-grouped");
    expect(html.match(/>建议提前准备。/g)).toHaveLength(2);
    for (const text of ["员工端：", "HR端：", "证明原件4", "5个工作日内4"]) expect(html).toContain(text);
    expect(html.indexOf("行动建议")).toBeLessThan(html.lastIndexOf("限制说明"));
    expect(html.indexOf("HR端：")).toBeLessThan(html.indexOf("部分交付"));
    expect(html.indexOf("HR端：")).toBeLessThan(html.indexOf("数据截止："));
  });

  it("keeps typed content, order, dates and citations without dashboard metadata", async () => {
    const model = attachmentView();
    const before = JSON.stringify(model);
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));

    expect(html).toContain("is-document");
    expect(html).not.toMatch(/<details[^>]*><summary[^>]*>文件概览/);
    for (const hidden of ["已验证交付", "结构化分析", "分析要点", "2 项", "1 项", "1 条"]) {
      expect(html.replace(/<[^>]*>/g, "")).not.toContain(hidden);
    }
    for (const retained of [
      "结论",
      "文件概览",
      "核心发现",
      "满1年不满10年5天；满10年不满20年10天；满20年15天。",
      "附件仍有未完成处理的内容",
      "考勤4.png",
      "数据截止：2026-07-27 12:00:00",
    ]) {
      expect(html).toContain(retained);
    }
    expect(html.indexOf("本文件包括")).toBeLessThan(html.indexOf("满1年不满10年5天"));
    expect(html).toContain('aria-label="图片 · 考勤4.png · 第 1 页 · 1 条引用"');
    expect(html).not.toContain("可定位的附件原文。");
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

  it("shows attachment coverage before the content and retains full limitations", async () => {
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: attachmentView("partial") }));
    expect(html).toContain('class="delivery-notice is-partial"');
    expect(html.indexOf("当前结果只覆盖已验证证据")).toBeLessThan(html.indexOf('class="block-stack"'));
    expect(html.indexOf("部分交付")).toBeGreaterThan(html.lastIndexOf("限制说明"));
    expect(html.indexOf('class="document-status"')).toBeGreaterThan(html.indexOf('class="block-stack"'));
    expect(html).toContain("附件仍有未完成处理的内容");
    expect(html).not.toContain("本次仅展示已核验内容。");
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
      expect(html).not.toContain("结构化分析");
      expect(html).not.toContain("分析要点");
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

  it("renders resources without repeating the enclosing answer metadata or narrative", async () => {
    const model = view("partial", [summaryBlock, {
      block_id: "resources", kind: "actions", order: 2, binding,
      citation_ids: [], visibility: "primary",
      actions: [{ action_id: "open-report", action_type: "open_artifact", label: "打开报告",
        enabled: true, target_artifact_id: "report-one" }],
    }]);
    model.artifacts = [{ artifact_id: "report-one", kind: "report", version: "1", title: "报告", status: "ready",
      snapshot_ref: model.delivery_plan_ref, available_formats: ["html"], created_at: model.created_at }];
    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model, resourcesOnly: true }));
    expect(html).toContain("打开报告");
    expect(html).not.toContain("数据截止：");
    expect(html).not.toContain("delivery-notice");
    expect(html).not.toContain("已验证摘要");
    const ordinary = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
    expect(ordinary).toContain("数据截止：");
    expect(ordinary).toContain("部分交付");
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
    expect(partial).toContain("结果已生成；使用时请留意下方的数据范围与限制");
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
    expect(narrativeSource).toContain("border-top: var(--border-width) solid var(--c-border)");
    expect(narrativeSource).not.toContain("border-left: 3px solid var(--c-brand)");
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
    expect(html.match(/>1890916\.125 吨</g)).toHaveLength(1);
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

  it("renders every governed report KPI from the snapshot-bound inline summary", async () => {
    const model = analyticsView([summaryBlock]);
    const reportHash = "d".repeat(64);
    model.report_summary = {
      schema_version: "report-inline-summary.v1",
      snapshot_ref: {
        schema_version: "versioned-artifact-ref.v1",
        artifact_id: "report-sales-day",
        artifact_schema_version: "report-snapshot.v4",
        revision: 1,
        artifact_hash: reportHash,
      },
      report_family: "sales_standard_v1",
      period_label: "2025-11-25 销售日报",
      quality: "limited",
      kpis: [
        {
          metric_id: "sales_order_count",
          label: "销售订单数",
          raw_decimal_string: "76",
          display_value: "76",
          unit: "count",
          status: "ready",
        },
        {
          metric_id: "sales_amount_total",
          label: "销售总额",
          raw_decimal_string: "45508950",
          display_value: "45,508,950.00",
          unit: "CNY",
          status: "ready",
        },
        {
          metric_id: "sales_actual_payable_total",
          label: "实际应付总额",
          raw_decimal_string: "45508950",
          display_value: "45,508,950.00",
          unit: "CNY",
          status: "ready",
        },
      ],
      limitations: [
        {
          schema_version: "analysis-limitation.v1",
          limitation_id: "currency-limited",
          code: "SOURCE_CURRENCY_UNCONFIRMED",
          message: "币种仍需确认。",
          severity: "warning",
          related_claim_ids: [],
          related_data_view_ids: [],
          evidence_ids: [],
        },
      ],
    };
    model.artifacts = [
      {
        artifact_id: "report-sales-day",
        kind: "report",
        version: "report-snapshot.v4",
        title: "销售日报",
        status: "ready",
        snapshot_ref: {
          artifact_id: "report-sales-day",
          revision: 1,
          artifact_hash: reportHash,
        },
        available_formats: ["html", "pdf", "xlsx", "csv"],
        created_at: "2026-09-08T09:00:00+08:00",
      },
    ];

    const draft: DeliveryDraft = {
      requestId: model.request_id, traceId: model.trace_id, viewModelId: model.view_model_id,
      sequence: 1, manifest: {
        operation: "begin", view_schema_version: model.schema_version, citations: model.citations,
        blocks: [], expected_content_hash: model.content_hash, delivery_plan_ref: model.delivery_plan_ref,
        locale: model.locale, timezone: model.timezone,
      }, blocks: [],
    };
    draft.pendingReportSummary = { ...model.report_summary, period_label: "待生成报告" };
    const preview = await renderToString(h(DeliveryDraftRenderer, { draft, receiving: true }));
    expect(preview).toContain("待生成报告");
    expect(preview).not.toContain("预览报告");
    const interrupted = await renderToString(h(DeliveryDraftRenderer, { draft, interrupted: true }));
    expect(interrupted).not.toContain("待生成报告");
    for (const rendered of await Promise.all([
      renderToString(h(DeliveryDraftRenderer, { draft, finalView: model })),
      renderToString(h(AnswerViewRenderer, { viewModel: model, reportMode: true, externalStatus: true })),
    ])) {
      expect(rendered).not.toContain("待生成报告");
      expect(rendered.match(/报表核心指标/g)).toHaveLength(1);
      expect(rendered.match(/数据截止/g)).toHaveLength(1);
      expect(rendered).toContain("45,508,950.00");
      expect(rendered).toContain("币种仍需确认。");
    }

    const html = await renderToString(h(AnswerViewRenderer, { viewModel: model }));

    for (const text of [
      "2025-11-25 销售日报",
      "数据受限",
      "销售订单数",
      "76",
      "销售总额",
      "实际应付总额",
      "45,508,950.00",
      "CNY",
      "币种仍需确认。",
    ]) {
      expect(html).toContain(text);
    }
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

  it("respects details visibility in report mode without collapsing ordinary answers", async () => {
    const model = view("ready", [{ ...summaryBlock, visibility: "details" }]);
    const report = await renderToString(h(AnswerViewRenderer, { viewModel: model, reportMode: true }));
    const ordinary = await renderToString(h(AnswerViewRenderer, { viewModel: model }));
    expect(report).toContain("<details");
    expect(report).not.toContain("<details open");
    expect(ordinary).not.toContain("<details");
    expect(report).toContain("已验证摘要");
  });
});
