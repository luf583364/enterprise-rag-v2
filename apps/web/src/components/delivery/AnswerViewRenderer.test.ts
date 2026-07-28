import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AnswerViewRenderer from "./AnswerViewRenderer.vue";
import type { AnswerBlockV1, AnswerViewModelV1 } from "@shared/answer-view-model";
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

const summaryBlock: AnswerBlockV1 = {
  block_id: "summary-test",
  kind: "summary",
  order: 1,
  binding,
  citation_ids: [],
  visibility: "primary",
  headline: "已验证摘要",
  body: "<strong>这里不是 HTML</strong>\n完整换行输出。",
};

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
    expect(empty).toContain("暂无交付内容");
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
    expect(html).toContain("AUTHORIZED_SCOPE_INSUFFICIENT");
    expect(html).toContain("暂不支持的内容区块");
    expect(html).toContain("future_rich_card");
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
});
