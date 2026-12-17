import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import AnswerFooter from "./AnswerFooter.vue";
import MessageBubble from "./MessageBubble.vue";
import { footerCitations, selectBlockCitations } from "./delivery/citationPresentation";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { ChatMessage } from "@/stores/chat";
import type { DeliveryChunkEvent } from "@shared/delivery-stream";
import { applyDeliveryChunk, type DeliveryDraft } from "@/utils/deliveryStream";

const citations: ChatMessage["citations"] = [
  { citation_id: "a", source_type: "chunk", file_name: "资料甲.pdf" },
  { citation_id: "b", source_type: "chunk", file_name: "资料乙.docx" },
];
function view(ids: string[][]): AnswerViewModel {
  return {
    schema_version: "answer-view-model.v1", status: "ready", citations, capabilities: [],
    blocks: ids.map((citation_ids, index) => ({ kind: "citations", block_id: `sources-${index}`,
      order: index, citation_ids, display: "numbered_list", visibility: "secondary", binding: {} })),
  } as unknown as AnswerViewModel;
}
const message: ChatMessage = { id: "answer", role: "assistant", content: "已核对。[1]", status: "complete", citations };

describe("unified answer Footer", () => {
  it("names only the selected source in the compact report footer", async () => {
    const html = await renderToString(h(MessageBubble, {
      reportMode: true, message: { ...message, answerView: view([["a"]]) },
    }));
    expect(html).toContain('aria-label="查看 1 项依据，资料甲.pdf"');
    expect(html).not.toContain("资料乙.docx");
    expect(html).toContain("处理详情");
    expect(html).not.toContain("message-row__avatar");
  });

  it("keeps the independently verified shipment citations alongside the attachment view", async () => {
    const html = await renderToString(h(AnswerFooter, { message: {
      ...message, answerView: view([["a"]]), shipmentFollowup: "物流查询结果",
      citations: [citations[1]],
    } }));
    expect(html).toContain("资料甲.pdf");
    expect(html).toContain("资料乙.docx");
  });
  it.each([undefined, view([["a"]])])("keeps selected citations and four actions in the same Footer: %s", async answerView => {
    const html = await renderToString(h(MessageBubble, { message: { ...message, answerView } }));
    const footer = html.slice(html.indexOf('<footer class="answer-footer"'), html.indexOf('</footer>') + 9);
    expect(html.match(/class="answer-footer"/g)).toHaveLength(1);
    expect(html).not.toContain('class="message__actions"');
    expect(html).not.toContain('class="citation-list"');
    expect(footer).toContain("资料甲.pdf");
    expect(footer).toContain("复制助手回答");
    expect(footer).toContain("赞同（仅本页，不提交后台）");
    expect(footer).toContain("反对（仅本页，不提交后台）");
    expect(footer).toContain("更多回答操作");
    if (answerView) expect(html).not.toContain("资料乙.docx");
  });

  it("has no empty left area and shows no sources or feedback while streaming", async () => {
    const plain = await renderToString(h(AnswerFooter, { message: { ...message, citations: [] } }));
    expect(plain).not.toContain('class="answer-footer__left"');
    const streaming = await renderToString(h(AnswerFooter, { message: { ...message, status: "streaming" } }));
    expect(streaming).not.toContain("answer-footer");
    expect(streaming).not.toContain("资料甲");
  });

  it.each(["begin", "metric", "row", "chart_period"])("only enables copying received facts after stopping at %s", async operation => {
    const [{ chunks }] = JSON.parse(readFileSync(new URL("../utils/__fixtures__/delivery-stream-v1.json", import.meta.url), "utf8")) as { chunks: DeliveryChunkEvent[] }[];
    let deliveryDraft: DeliveryDraft | null = null;
    for (const chunk of chunks) {
      deliveryDraft = applyDeliveryChunk(deliveryDraft, chunk, chunk.request_id);
      if (chunk.payload.operation === operation) break;
    }
    const html = await renderToString(h(AnswerFooter, { message: {
      ...message, content: "", status: "error", deliveryDraft,
    }, copyText: () => "已接收内容（未完成）" }));
    const button = html.match(/<button\b[^>]*aria-label="复制助手回答"[^>]*>/)?.[0];
    expect(button).toBeDefined();
    expect(button?.includes("disabled")).toBe(operation === "begin");
  });

  it("does not extend source scope, remap objects, or duplicate citations across blocks", () => {
    const selected = footerCitations(view([["b"], ["b"]]));
    expect(selected).toEqual([citations[1]]);
    expect(selected[0]).toBe(citations[1]);
    expect(footerCitations(view([]))).toEqual([]);
    expect(footerCitations(view([["unknown"]]))).toEqual([]);
    expect(footerCitations(view([[]]))).toEqual(citations);
    expect(selectBlockCitations(citations, ["a"])[0]).toBe(citations[0]);
  });

  it("keeps the user message's existing copy/time Footer without assistant feedback", async () => {
    const html = await renderToString(h(MessageBubble, { message: { ...message, role: "user" } }));
    expect(html).toContain('class="message__actions"');
    expect(html).toContain("复制用户问题");
    expect(html).not.toContain("answer-footer");
    expect(html).not.toContain("赞同");
  });
});
