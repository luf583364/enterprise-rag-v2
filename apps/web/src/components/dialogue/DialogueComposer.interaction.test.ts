import { describe, expect, it } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import DialogueComposer from "./DialogueComposer.vue";

describe("conversation controls", () => {
  it("stops the current response without submitting or losing the next draft", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      modelValue: "下一条提问", busy: true, queueEnabled: true, canStop: true,
      queuedMessages: [{ id: "next", content: "已暂存", editing: false, error: null, bindingRevision: null }],
    }));
    expect(html).toMatch(/<button[^>]*type="button"[^>]*aria-label="停止回答"/);
    expect(html.match(/class="[^"]*send-btn/g)).toHaveLength(1);
    expect(html).not.toContain('class="stop-btn"');
    expect(html).not.toContain('aria-label="发送消息"');
    expect(html).not.toContain('aria-label="暂存提问"');
    expect(html).toContain("下一条提问");
    expect(html).toContain("当前回答结束后发送");
  });

  it("keeps stop enabled even when sending is blocked and restores send when idle", async () => {
    const stopping = await renderToString(createSSRApp(DialogueComposer, { busy: true, canStop: true, disabled: true }));
    expect(stopping).toMatch(/<button[^>]*class="[^"]*send-btn[^>]*aria-label="停止回答"/);
    expect(stopping).not.toMatch(/<button[^>]*class="[^"]*send-btn[^>]*disabled/);
    const idle = await renderToString(createSSRApp(DialogueComposer, { modelValue: "继续查询" }));
    expect(idle).toMatch(/<button[^>]*type="submit"[^>]*aria-label="发送消息"/);
    expect(idle).not.toContain('aria-label="停止回答"');
  });

  it("makes cancellation explicit while keeping free text available for clarification", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, { continuingTask: true }));
    expect(html).toContain("继续当前问题");
    expect(html).not.toMatch(/<textarea[^>]*disabled/);
    expect(html).toMatch(/<button[^>]*type="button"[^>]*aria-label="取消当前任务"/);
  });
});
