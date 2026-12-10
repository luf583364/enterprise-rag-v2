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

  it.each([false, true])("shows the pending question above the main input, expired=%s", async expired => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      continuingTask: true,
      clarification: { messageId: "clarify", expiresAt: expired ? "2000-01-01T00:00:00Z" : "2099-01-01T00:00:00Z",
        question: "请选择公司" },
      subjectChoice: { schema_version: "subject-choice.v1", pendingId: "pending", question: "请选择公司",
        all_option_id: "all", options: [{ option_id: "one", label: "样本科技有限公司" }] },
    }));
    expect(html.indexOf('class="composer-clarification"')).toBeLessThan(html.indexOf('class="composer-card'));
    expect(html).not.toContain("aria-modal");
    if (expired) {
      expect(html).toContain("本次补充已过期");
      expect(html).not.toContain('aria-label="你的补充"');
      expect(html).not.toContain("都看一下");
    } else {
      expect(html).toContain("请选择公司");
      expect(html).toContain("样本科技有限公司");
      expect(html).toContain("都看一下");
      expect(html).toContain('aria-label="你的补充"');
      expect(html).toContain("取消当前任务");
    }
  });
});
