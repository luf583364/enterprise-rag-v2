import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import MessageBubble from "./MessageBubble.vue";
import type { AnswerViewModel } from "@shared/answer-view-model";

it.each([false, true])("renders accessible subject choices, expired=%s", async expired => {
  const html = await renderToString(h(MessageBubble, {
    message: { id: "clarify", role: "assistant", status: "complete", citations: [], content: "请选择公司" },
    subjectChoice: { schema_version: "subject-choice.v1", pendingId: "pending", question: "请选择公司",
      expiresAt: expired ? "2000-01-01T00:00:00Z" : "2099-01-01T00:00:00Z", all_option_id: "all",
      options: [{ option_id: "one", label: "样本科技有限公司" }, { option_id: "two", label: "样本材料有限公司" }] },
    submitting: true,
  }));
  expect(html).toContain('aria-label="确认查询主体"');
  if (expired) {
    expect(html).toContain("过期");
    expect(html).not.toContain("都看一下</button>");
  } else {
    expect(html).toContain("样本科技有限公司");
    expect(html).toContain("都看一下</button>");
    expect(html).toContain('type="button" disabled');
  }
});

describe("MessageBubble retrieval activity", () => {
  it("offers one-click reanalysis for a failed attachment request without citations", async () => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "failed-attachment", role: "assistant", status: "error", citations: [],
      content: "附件分析未完成", attachmentAnalysisRequest: {
        message: "分析附件", attachment_refs: ["att-synthetic"],
      },
    } }));

    expect(html).toContain('aria-label="更多回答操作"');
    expect(html.match(/class="answer-footer"/g)).toHaveLength(1);
  });

  it("offers one-click reanalysis for a failed attachment request without citations", async () => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "failed-attachment", role: "assistant", status: "error", citations: [],
      content: "附件分析未完成", attachmentAnalysisRequest: {
        message: "分析附件", attachment_refs: ["att-synthetic"],
      },
    } }));

    expect(html).not.toContain('class="message__actions"');
  });

  it("keeps an explicit interruption visible when an approved view arrived before transport failed", async () => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "interrupted", role: "assistant", status: "error", citations: [],
      content: "hidden partial text", answerView: {
        schema_version: "answer-view-model.v1", view_model_id: "view", request_id: "request",
        status: "ready", blocks: [], citations: [], artifacts: [], capabilities: [], reason_codes: [],
      } as unknown as AnswerViewModel,
    } }));
    expect(html).toContain('role="alert"');
    expect(html).toContain("本次回答未完成");
    expect(html).toContain("可能不完整");
    expect(html.indexOf("本次回答未完成")).toBeGreaterThan(html.indexOf('class="answer-view"'));
  });
  it("shows an animated retrieval state only while the assistant is streaming", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./MessageBubble.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('message.activity === "retrieving"');
    expect(source).toContain("!hasRenderableContent.value");
    expect(source).toContain('<AssistantAvatar v-if="message.role === \'assistant\'"');
    expect(source).toContain('<UserAvatar v-else');
    expect(source).toContain("openProcessing: [message: ChatMessage]");
    expect(source).toContain("@click=\"emit('openProcessing', message)\"");
    expect(source).toContain('<ThinkingOrb :state="thinkingOrbState" :size="20"');
    expect(source).not.toContain("thinking-spin");
    expect(source).not.toContain("wave-dots");
    expect(source).toContain("const usesBusinessRenderer = computed");
    expect(source).toContain('props.message.business?.kind === "analytics"');
    expect(source).toContain('props.message.business?.kind === "lookup"');
    expect(source).toContain(
      "usesBusinessRenderer && message.business && message.status !== 'streaming'",
    );
    expect(source).toContain("const rendersAnswerView = computed");
    expect(source).toContain("Delivery owns every approved AnswerView");
    expect(source).not.toContain("usesAttachmentMarkdownReport");
    expect(source).toContain('v-if="message.table && !usesBusinessRenderer && !rendersAnswerView"');
    expect(source).toContain('v-if="rendersAnswerView && message.answerView"');
    expect(source).toContain(':view-model="message.answerView"');
    expect(source).toContain("previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }]");
    expect(source).toContain("@preview-source=\"emit('previewCitationSource', { citation: $event, message })\"");
    expect(source).toContain("SafeMarkdownContent");
    expect(source).toContain(':content="message.content"');
    expect(source).toContain("copyPlainText(props.message.content)");
    expect(source).toContain('import { formatMessageTimestamp } from "@/utils/dateTime"');
    expect(source).toContain("const messageTimestamp = computed");
    expect(source).toContain("formatMessageTimestamp(props.message.createdAt)");
    expect(source).toContain('v-else-if="canCopy || messageTimestamp"');
    expect(source).toContain('class="message__timestamp"');
    expect(source).toContain("复制用户问题");
    expect(source).toContain("复制助手回答");
    expect(source).toContain('copyState === "copied"');
    expect(source).toContain(".message:hover .message__actions");
    expect(source).toContain(".message:focus-within .message__actions");
    expect(source).toContain("@media (hover: none), (pointer: coarse)");
    expect(source).toContain(".message__timestamp {");
    expect(source).toContain(":class=\"{ 'is-visible': copyState !== 'idle' }\"");
    expect(source).not.toContain("v-html");
    expect(source).toContain("max-width: min(88%, 960px)");
    expect(source).toContain(
      ':progressive="message.table.presentation?.progressive_reveal ?? false"',
    );
    expect(source).toContain(
      ':row-batch-size="message.table.presentation?.row_batch_size ?? 4"',
    );
  });
});

describe("MessageBubble brand avatar lifecycle", () => {
  it.each([
    [undefined, undefined, "thinking"],
    ["retrieving", undefined, "retrieving"],
    ["retrieving", "evidence", "thinking"],
    [undefined, "analysis", "thinking"],
    [undefined, "delivery", "thinking"],
  ] as const)("uses the current activity %s / phase %s", async (activity, phase, expected) => {
    const html = await renderToString(h(MessageBubble, { active: true, message: {
      id: "thinking", role: "assistant", status: "streaming", content: "", citations: [], activity,
      ...(phase ? { executionProgress: {
        schema_version: "execution-task-progress.v2", request_id: "request", agent_run_id: "run", sequence: 1, phase,
        status: "running", nodes: [], plan_revision: 1,
      } satisfies import("@shared/events").ExecutionTaskProgressV2 } : {}),
    } }));
    expect(html).toContain(`data-avatar-state="${expected}"`);
    expect(html).toContain('src="/dhe-launcher-icon.png"');
    expect(html).toContain('class="assistant-thinking"');
    expect(html).toContain('<button');
    expect(html).toContain('aria-label="查看本次处理过程"');
    expect(html).toContain('aria-label="助手正在处理请求"');
    expect(html).toContain('class="thinking-orb"');
    expect(html).toContain('class="message__duration"');
    expect(html).toContain('0 秒');
    expect(html).not.toContain('<article');
    expect(html).not.toContain('class="execution-progress"');
    expect(html).not.toContain("思考中");
  });

  it.each([
    ["assistant", "complete", ""],
    ["assistant", "error", ""],
    ["assistant", "streaming", "已有回答"],
    ["user", "streaming", ""],
  ] as const)("keeps historical avatars static for %s / %s / %s", async (role, status, content) => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "finished", role, status, content, citations: [],
    } }));
    if (role === "assistant") expect(html).toContain('data-avatar-state="default"');
    else expect(html).toContain("user-avatar");
    expect(html).not.toContain('data-avatar-state="thinking"');
    expect(html).not.toContain('data-avatar-state="done"');
  });
});

describe("message processing time", () => {
  it.each(["complete", "error"] as const)("shows recorded seconds for %s", async status => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "timed", role: "assistant", status, content: "已处理", citations: [],
      traceSnapshot: { requestId: "timed", workspaceTraceId: "", sessionId: "s", startedAt: 1,
        context: null, route: null, retrieval: null, warnings: [], error: "", latencyMs: 17719 },
    } }));
    expect(html).toContain("用时 17.72 秒");
    expect(html).toContain("服务端记录的本次处理时间");
    expect(html).not.toContain('class="thinking-orb"');
  });

  it("does not invent timing for restored history without a trace", async () => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "history", role: "assistant", status: "complete", content: "历史回答", citations: [], createdAt: "2000-01-01T00:00:00Z",
    } }));
    expect(html).not.toContain('class="message__duration"');
    expect(html).not.toContain('class="thinking-orb"');
  });
});
