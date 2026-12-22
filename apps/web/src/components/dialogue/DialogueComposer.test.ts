import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";
import { createSSRApp, effectScope, reactive, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import DialogueComposer from "./DialogueComposer.vue";

vi.mock("vue", async (original) => ({
  ...(await original<typeof import("vue")>()),
  useSSRContext: () => ({ modules: new Set() }),
}));

describe("DialogueComposer focus treatment", () => {
  it("does not send an upload-only turn or replace a specific task with a shortcut", () => {
    const scope = effectScope();
    const emit = vi.fn();
    const props = reactive({ modelValue: "", queuedMessages: [],
      attachments: [{ id: "ready", name: "file.txt", status: "ready", attachmentRef: "attachment-ready" }],
      answerMethods: [], answerModels: [], disabled: false, busy: false,
    });
    try {
      const b = scope.run(() => (DialogueComposer as unknown as { setup(p: object, c: object): {
        canSubmit: Ref<boolean>; submit(): void; applyAttachmentAction(action: string): void;
      } }).setup(props, { emit, expose: () => {} }))!;
      expect(b.canSubmit.value).toBe(false);
      b.submit();
      expect(emit).not.toHaveBeenCalled();
      b.applyAttachmentAction("summary");
      expect(emit).toHaveBeenLastCalledWith("update:modelValue", "请总结文件（file.txt）。");
      emit.mockClear();
      props.modelValue = "只用三句话回答，不要表格，不要生成文件";
      b.applyAttachmentAction("risks");
      expect(emit).not.toHaveBeenCalled();
      b.submit();
      expect(emit).toHaveBeenCalledWith("sendMessage", expect.objectContaining({ message: props.modelValue }));
      props.attachments = [];
      props.modelValue = "继续总结上一份文件";
      expect(b.canSubmit.value).toBe(true);
    } finally { scope.stop(); }
  });
  it.each([false, true])("only advertises CSV when the server capability permits it (%s)", async allowCsv => {
    const html = await renderToString(createSSRApp(DialogueComposer, { allowCsv }));
    expect(/accept="[^"]*\.csv/.test(html)).toBe(allowCsv);
  });
  it("allows editing the next draft while busy but keeps submission disabled", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      modelValue: "next draft", busy: true,
    }));
    expect(/<textarea[^>]*disabled/.test(html)).toBe(false);
    expect(html).toMatch(/<button[^>]*class="[^"]*send-btn[^>]*disabled/);
  });

  it("enables text buffering while busy and exposes edit/delete for pending items", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      modelValue: "next question", busy: true, queueEnabled: true,
      queuedMessages: [{ id: "pending", content: "queued question", editing: false, error: null, bindingRevision: 1 }],
    }));
    expect(html).toContain('aria-label="暂存提问"');
    expect(html).not.toMatch(/<button[^>]*class="[^"]*send-btn[^>]*disabled/);
    expect(html).toContain("queued question");
    expect(html).toContain('aria-label="编辑待发送提问 1"');
    expect(html).toContain('aria-label="删除待发送提问 1"');
  });
  it.each([true, false])("locks answer method changes during streaming without locking the initial choice (%s)", async busy => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true, disabled: true, busy,
      answerMethods: [{ answer_method: "cloud", available: true, recipients: [], model_summary: [] }],
    }));
    expect(html).toContain(`aria-label="回答方式" aria-disabled="${busy}"`);
    expect(/<button[^>]*class="answer-method-option[^>]*disabled/.test(html)).toBe(busy);
  });
  it("shows the requested mode immediately and allows typing but not sending during the switch", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true, disabled: true, networkBusy: true, modelValue: "草稿",
      answerMethod: "cloud", pendingAnswerMethod: "web_search",
    }));
    expect(html).toContain("正在切换至联网搜索");
    expect(html).not.toMatch(/<textarea[^>]*disabled/);
    expect(html).toMatch(/<button[^>]*class="[^"]*send-btn[^>]*disabled/);
  });

  it("keeps saved originals out of sendable attachments until processing succeeds", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      modelValue: "分析此文件",
      attachments: [{ id: "original", name: "file.txt", size: 1, contentType: "text/plain", status: "error", progress: 99, originalRef: "raw-a", canReprocess: true, error: "原件已保存，等待管理员授权" }],
    }));
    expect(html).toContain("原件已保存，等待管理员授权");
    expect(html).toContain("重新处理");
    expect(html).toMatch(/<button[^>]*class="send-btn"[^>]*disabled/);
    expect(html).not.toContain('aria-label="文件分析快捷操作"');
  });
  it("keeps the single mode picker simple while retaining unavailable reasons", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true, answerMethod: "cloud", answerMethods: [
        { answer_method: "cloud", available: true, recipients: [{ destination_id: "provider", destination_revision: 1,
          display_name: "已批准服务", service_host: "provider.example", purposes: ["answer", "conversation_title"] }], model_summary: [] },
        { answer_method: "web_search", available: false, reason_code: "web_search_unavailable", recipients: [], model_summary: [] },
      ],
    }));
    expect(html).toContain("已批准服务 · provider.example");
    expect(html).toContain("云端 · 1 个服务");
    expect(html).not.toContain('class="method-scope"');
    expect(html).not.toContain("回答、会话标题");
    expect(html).toMatch(/<details class="method-recipients"[^>]*><summary[^>]*>查看接收方<\/summary>/);
    expect(html).not.toContain("将发送至");
    expect(html).toContain("联网搜索尚未开放");
    expect(html).not.toContain("模型由管理员配置，按任务自动选择。");
    expect(html).toContain('aria-pressed="true"');
    expect(html).not.toContain("Enter</kbd>");
  });
  it("displays the selected authorized answer model", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true,
      answerMethod: "cloud",
      answerModelId: "model-b",
      answerModels: [
        { model_entry_id: "model-a", display_name: "Model A", model_id: "a", is_default: true },
        { model_entry_id: "model-b", display_name: "Model B", model_id: "b", is_default: false },
      ],
    }));
    expect(html).toContain('aria-label="回答模型"');
    expect(html).toContain('aria-haspopup="menu"');
    expect(html).toContain("Model B");
    expect(html).not.toContain("已选择的回答模型从下一次发送开始生效。");
    expect(html).not.toContain("模型由管理员配置，按任务自动选择。");
  });
  it("keeps a single model visible and hides administration from ordinary users", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true, answerModels: [{ model_entry_id: "only", model_id: "only", display_name: "唯一模型", is_default: true, provider_key: "glm" }],
    }));
    expect(html).toContain("唯一模型");
    expect(html).toContain('aria-label="回答模型"');
    expect(html).not.toContain("管理模型");
  });
  it("locks model selection while busy and shows the server model when selection is disabled", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true, busy: true, answerModels: [{ model_entry_id: "only", model_id: "only", display_name: "唯一模型", is_default: true }],
    }));
    expect(html).toMatch(/<button[^>]*aria-label="回答模型"[^>]*disabled/);
    const fallback = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true, answerMethod: "cloud", answerMethods: [{ answer_method: "cloud", available: true, recipients: [], model_summary: [{ purpose_id: "answer", display_name: "服务端默认模型", model_id: "default", model_kind: "chat" }] }],
    }));
    expect(fallback).toContain("服务端默认模型");
    expect(fallback).toMatch(/<button[^>]*aria-label="回答模型"[^>]*disabled/);
  });
  it.each([
    { busy: true, label: "正在确认回答方式…" },
    { busy: false, label: "回答方式暂不可用" },
  ])("does not open an empty answer method menu ($label)", async ({ busy, label }) => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true,
      networkBusy: busy,
      answerMethods: [],
      networkError: busy ? "" : "回答方式暂时无法确认，请刷新后重试",
    }));
    expect(html).toContain(label);
    expect(html).toContain('aria-disabled="true"');
    if (!busy) expect(html).toMatch(/<button[^>]*aria-label="重试"/);
  });
  it("labels a populated menu as unavailable when every method is disabled", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true,
      answerMethods: (["intranet", "cloud", "web_search"] as const).map(answer_method => ({
        answer_method,
        available: false,
        reason_code: "purpose_model_unavailable",
        recipients: [],
        model_summary: [],
      })),
    }));

    expect(html).toContain("回答方式暂不可用");
    expect(html).not.toContain("选择回答方式</summary>");
  });
  it.each(["", "回答方式暂时无法确认，请刷新后重试"])("distinguishes disabled switching from a service failure (%s)", async (networkError) => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      networkVisible: true,
      networkError,
      answerMethods: (["intranet", "cloud", "web_search"] as const).map(answer_method => ({
        answer_method, available: false, reason_code: "network_modes_unavailable",
        recipients: [], model_summary: [],
      })),
    }));
    expect(html).toContain(networkError ? "回答方式暂不可用" : "回答方式切换未开放");
    expect(html).toContain('aria-label="回答方式"');
    const summary = html.match(/<summary[^>]*>([\s\S]*?)<\/summary>/)?.[1] ?? "";
    expect(summary).toContain(networkError ? "回答方式暂不可用" : "回答方式");
    if (!networkError) expect(summary).not.toContain("切换未开放");
  });
  it("restores complete shortcut prompts after an attachment is ready", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      attachments: [{
        id: "ready", name: "file.txt", size: 4, contentType: "text/plain",
        status: "ready", progress: 100, attachmentRef: "attachment-ready",
      }],
    }));
    expect(html).toContain("已就绪");
    expect(html).toContain("总结文件");
    expect(html).toContain("提取关键要点");
    expect(html).toContain("识别风险/异常");
    expect(html).toContain("文件分析快捷操作");

    const source = readFileSync(fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)), "utf8");
    expect(source).toContain("请总结${target}。");
    expect(source).toContain('emit("update:modelValue", prompts[action])');
  });
  it("uses the shared field shell for the draft editor", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer));
    expect(html).toMatch(/<form[^>]*class="composer-card field-shell"[^>]*>[\s\S]*?<textarea[^>]*class="composer-input"/);
  });

  it("uses the shared palette without changing the file selection workflow", () => {
    const source = readFileSync(fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)), "utf8");
    expect(source).toContain("border-radius: 14px");
    expect(source).toContain("color: var(--c-on-brand)");
    expect(source).toContain('aria-label="上传图片或文件"');
    expect(source).toContain('emit("filesSelected", files)');
    expect(source).toContain('emit("sendMessage", {');
    expect(source).toContain("attachmentRefs: readyAttachments.value");
  });

  it.each(["uploading", "processing", "ready", "error"] as const)("places image previews above the editor and preserves %s controls", async status => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      modelValue: "请结合图片分析",
      attachments: [{ id: "preview", name: "长文件名-截图.png", size: 2621440, contentType: "image/png",
        previewUrl: "blob:preview", status, progress: 45, jobStage: "parsing",
        ...(status === "ready" ? { attachmentRef: "att-ready" } : {}),
        ...(status === "error" ? { originalRef: "raw-preview", canReprocess: true, error: "等待资料解析授权" } : {}),
      }],
    }));
    expect(html).toContain('aria-label="已选择的附件"');
    expect(html.indexOf('aria-label="已选择的附件"')).toBeLessThan(html.indexOf('aria-label="输入对话问题"'));
    const classes = html.match(/<article class="([^"]+)"/)![1].split(/\s+/);
    expect(classes).toEqual(expect.arrayContaining(["attachment-card", `is-${status}`, "is-image"]));
    expect(html).toContain('aria-label="移除附件 长文件名-截图.png"');
    expect(html).toContain("2.5 MB");
    expect(/<button[^>]*class="send-btn"[^>]*disabled/.test(html)).toBe(status !== "ready");
    if (status === "uploading") expect(html).toContain("45%");
    if (status === "processing") { expect(html).toContain("处理中"); expect(html).toContain("正在解析内容"); }
    if (status === "ready") expect(html).toMatch(/class="sr-only"[^>]*>已就绪/);
    if (status === "error") { expect(html).toContain("等待资料解析授权"); expect(html).toContain("重新处理"); }
  });

  it("refreshes a failed attachment job without offering reprocessing when it is not allowed", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      attachments: [{ id: "job", name: "资料.pdf", size: 2048, status: "error", progress: 0,
        canRefreshJob: true, canReprocess: false, error: "状态暂不可用" }],
    }));
    expect(html).toMatch(/<button[^>]*class="console-refresh-button"[^>]*aria-label="刷新状态"/);
    expect(html).not.toContain("重新处理");
  });

  it("keeps ordinary documents identifiable without an image preview", async () => {
    const html = await renderToString(createSSRApp(DialogueComposer, {
      attachments: [{ id: "doc", name: "分析报告.pdf", size: 2048, contentType: "application/pdf",
        status: "ready", progress: 100, attachmentRef: "att-document" }],
    }));
    expect(html).toContain("分析报告.pdf");
    expect(html).toContain("PDF · 2.0 KB");
    expect(html).not.toContain('class="attachment-thumbnail"');
    expect(html).toContain('aria-label="移除附件 分析报告.pdf"');
  });

  it("uses the shared upload suffix list for the file picker", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('from "@/utils/uploadFileValidation"');
    expect(source).toContain("`${UPLOAD_FILE_ACCEPT},image/png,image/jpeg,application/pdf`");
  });

  it("asks for conclusion-first report formatting without decorative quote marks", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).not.toContain("请先给出结论");
    expect(source).not.toContain("文件概览、核心发现和行动建议");
    expect(source).not.toContain("`“${attachment.name}”`");
    expect(source).not.toContain("【文件概述】");
  });
});
