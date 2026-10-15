import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./ChatContainer.vue", import.meta.url)),
  "utf8",
);

describe("ChatContainer", () => {
  it("opens a conversation and a switched message source at the latest message", () => {
    expect(source).toContain("onMounted(() => {");
    expect(source).toContain("void scrollToBottomIfNeeded(true);");
    expect(source).toContain("() => props.messages,");
    expect(source).toContain("scrollContainer.scrollTo({ top: scrollContainer.scrollHeight, behavior });");
  });

  it("renders an opt-in, ordered directory with every user question", async () => {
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
    expect(html).toContain('aria-label="对话目录"');
    expect(html.match(/class="conversation-navigator__entry/g)).toHaveLength(32);
    expect(html.indexOf('title="Question 1"')).toBeLessThan(html.indexOf('title="Question 32"'));
    expect(await render(false)).not.toContain('aria-label="对话目录"');
  });
});
