import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { createPinia } from "pinia";
import ChatContainer from "./ChatContainer.vue";
import type { ChatMessage, TraceState } from "@/stores/chat";

const source = readFileSync(
  fileURLToPath(new URL("./ChatContainer.vue", import.meta.url)),
  "utf8",
);

describe("ChatContainer", () => {
  it.each(["clarify", "follow_up", "new_question", null] as const)(
    "groups a time reply only when the server confirms a clarification continuation: %s", async act => {
      const trace: TraceState = { requestId: "r", workspaceTraceId: "", sessionId: "s", startedAt: null,
        context: null, route: { type: "route", route: "clarify", reason: "", flags: {} },
        retrieval: null, warnings: [], error: "", latencyMs: null };
      const messages: ChatMessage[] = [
        { id: "q", role: "user", content: "查询 T03 订单", citations: [], status: "complete" },
        { id: "clarification", role: "assistant", content: "查询哪个时间范围？", citations: [], status: "complete", traceSnapshot: trace },
        { id: "time", role: "user", content: "上个月", citations: [], status: "complete" },
        { id: "answer", role: "assistant", content: "查询结果", citations: [], status: "complete",
          traceSnapshot: act ? { ...trace, route: null, context: { type: "context", dialogue_act: act,
            standalone_query: "查询上个月 T03 订单", inherits_previous_turn: act !== "new_question" } } : null },
      ];
      const html = await renderToString(createSSRApp({ render: () => h(ChatContainer, {
        messages, showConversationNavigator: true,
      }) }).use(createPinia()));
      const grouped = act === "clarify" || act === "follow_up";
      expect(html).toMatch(new RegExp(`class="directory-count"[^>]*>${grouped ? 1 : 2}<`));
      expect(html).toContain('aria-expanded="false"');
      expect(html).not.toContain('class="conversation-navigator__entry');
      expect(html).toContain("上个月");
      expect(html).toContain("查询 T03 订单");
    },
  );
  it("opens a conversation and a switched message source at the latest message", () => {
    expect(source).toContain("onMounted(() => {");
    expect(source).toContain("void scrollToBottomIfNeeded(true);");
    expect(source).toContain("() => props.sessionId,");
    expect(source).toContain("nextCount > previousMessageCount && !readerPaused.value");
    expect(source).toContain('selectionchange');
    expect(source).toContain("scrollContainer.scrollTo({ top: scrollContainer.scrollHeight, behavior });");
  });

  it("keeps the opt-in directory collapsed while showing the question count", async () => {
    const messages = Array.from({ length: 32 }, (_, index) => ({
      id: `u-${index}`, role: "user" as const, status: "complete" as const,
      content: `Question ${index + 1}`, citations: [], createdAt: "2026-10-14T00:00:00Z",
    }));
    const { h } = await import("vue");
    const { renderToString } = await import("vue/server-renderer");
    const { createPinia } = await import("pinia");
    const { createSSRApp } = await import("vue");
    const { default: ChatContainer } = await import("./ChatContainer.vue");
    const render = (enabled: boolean) => renderToString(createSSRApp({
      render: () => h(ChatContainer, { messages, showConversationNavigator: enabled }),
    }).use(createPinia()));
    const html = await render(true);
    expect(html).toContain('class="directory-toggle"');
    expect(html).toMatch(/class="directory-count"[^>]*>32</);
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain('class="conversation-navigator__entry');
    expect(await render(false)).not.toContain('class="directory-toggle"');
  });
});
