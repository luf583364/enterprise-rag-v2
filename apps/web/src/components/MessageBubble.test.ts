import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it, vi } from "vitest";
import { createSSRApp, h } from "vue";
import { renderToString } from "vue/server-renderer";
import { createPinia } from "pinia";
import MessageBubble from "./MessageBubble.vue";
import type { ChatMessage } from "@/stores/chat";
import type { AnswerViewModel } from "@shared/answer-view-model";
import { CLIENT_STREAM_STOPPED } from "@/utils/messageRecovery";

it.each(["live", "history"])("uses a published document refusal on the %s message", async surface => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "binding", role: "assistant", status: "error", citations: [], content: "本次请求未形成可交付回答。",
    errorCode: "AGENT_DELIVERY_REFUSED",
    supervisorState: {
      schema_version: "supervisor-task-state-projection.v1", request_id: "binding", agent_run_id: "agent",
      attempt: 1, plan_revision: 1, plan_hash: "a".repeat(64), content_hash: "b".repeat(64),
      evidence_status: "pending", analysis_status: "pending", delivery_status: "refused",
      goals: [{ schema_version: "supervisor-goal-state-projection.v1", ordinal: 1, goal_id: "g1",
        requirement_id: "r1", goal_type: "knowledge.question_answer", depends_on_goal_ids: [],
        status: "refused", reason_code: "GOAL_KNOWLEDGE_ACCESS_OR_LINEAGE_INVALID" }],
    },
    ...(surface === "live" ? { traceSnapshot: {
      requestId: "binding", workspaceTraceId: "", sessionId: "s", startedAt: null, context: null,
      retrieval: null, warnings: [], error: "", latencyMs: null,
      route: { type: "route" as const, route: "clarify" as const, reason: "MULTI_GOAL_EXECUTION_REFUSED", flags: {} },
    } } : {}),
  } }));
  expect(html).toContain("资料范围或版本");
  expect(html).not.toContain("权限不足");
  expect(html).not.toContain("GOAL_KNOWLEDGE");
});

it.each([
  ["streaming", true, true, false],
  ["streaming", undefined, true, false],
  ["streaming", false, true, true],
  ["streaming", true, false, true],
  ["complete", true, true, true],
  ["error", true, true, true],
] as const)("handles compatible text on multi-goal %s with expected view %s and active %s", async (status, expected, active, visible) => {
  const html = await renderToString(h(MessageBubble, { active, reportMode: true, message: {
    id: "projection", role: "assistant", status, content: "已收到的兼容正文", citations: [],
    traceSnapshot: { requestId: "projection", workspaceTraceId: "", sessionId: "s", startedAt: null,
      context: null, retrieval: null, warnings: [], error: "", latencyMs: null,
      route: { type: "route", route: "doc", reason: "multi_goal_delivery_v1",
        flags: expected === undefined ? {} : { answer_view_expected: expected } } },
  } }));
  expect(html.includes("已收到的兼容正文")).toBe(visible);
});

it.each([false, true])("shows one registered download when the Markdown link is literal=%s", async literal => {
  const runId = "a".repeat(64);
  const url = `/api/chat/agent-runs/${runId}/files/extracted`;
  const link = `[下载 Excel](${url})`;
  const html = await renderToString(h(MessageBubble, { sessionId: "session", message: {
    id: "generated-file", role: "assistant", status: "complete", citations: [],
    content: literal ? `\`\`\`md\n${link}\n\`\`\`` : link,
    agentFiles: { type: "agent_files", session_id: "session", run_id: runId,
      files: [{ artifact_id: "extracted", filename: "extracted.xlsx", url, sha256: "b".repeat(64) }] },
  } }));
  expect(html.split(`href="${url}"`)).toHaveLength(2);
  expect(html.includes('aria-label="生成的文件"')).toBe(literal);
});

it.each(["stream_timeout", "stream_incomplete"])("presents %s once without replacing the received body", async code => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "interrupted-body", role: "assistant", status: "error", content: "保留的回答正文", citations: [],
    transportError: code as "stream_timeout" | "stream_incomplete",
  } }));
  expect(html.match(/保留的回答正文/g)).toHaveLength(1);
  expect(html.match(/class="message__failure-help"/g)).toHaveLength(1);
  expect(html).toContain("避免重复执行");
  expect(html).not.toContain("处理失败");
  expect(html).not.toContain("报告中心");
});

it("keeps a typed refusal visible and its troubleshooting information in details", async () => {
  const html = await renderToString(h(MessageBubble, { reportMode: true, message: {
    id: "refused", role: "assistant", status: "error", content: "", citations: [],
    answerView: { schema_version: "answer-view-model.v1", view_model_id: "goal-answer-one",
      request_id: "req-one", status: "refused", blocks: [{
        kind: "refusal", block_id: "goal-refusal-one", title: "当前结果无法交付",
        message: "当前账号没有查询权限。", suggested_actions: [], citation_ids: [],
      }], citations: [], artifacts: [], capabilities: [], reason_codes: ["GOAL_DELIVERY_REFUSED"] } as unknown as AnswerViewModel,
  } }));
  expect(html).toContain("当前账号没有查询权限。");
  expect(html).not.toContain("当前结果无法交付");
  expect(html).toMatch(/<details[^>]*delivery-details[^>]*>[\s\S]*?请求编号 req-one[\s\S]*?查看处理详情[\s\S]*?<\/details>/);
});

it("does not describe a confirmed server error as a disconnected transport", async () => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "server-error", role: "assistant", status: "error", content: "已核验内容", citations: [],
    answerView: { schema_version: "answer-view-model.v1", status: "partial", blocks: [],
      citations: [], artifacts: [], capabilities: [], reason_codes: [] } as unknown as AnswerViewModel,
  } }));
  expect(html).toContain("这次回答没有完成");
  expect(html).not.toContain("连接已中断");
});

it("tells an interrupted user turn to check its result before submitting again", async () => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "interrupted-user", role: "user", status: "error", content: "已发送的问题", citations: [],
    transportError: "stream_incomplete",
  } }));
  expect(html).toContain("请刷新会话查看结果，避免重复发送。");
  expect(html).not.toContain("请检查连接后重新发送。");
});

it.each([false, true])("keeps the recorded partial result visible with progress=%s after history restore", async withProgress => {
  // Reproduce a persisted partial delivery without private conversation logs.
  const block = { binding: {}, citation_ids: [], visibility: "primary" };
  const saved = {
    message_id: "partial", content: "",
    structured_result: {
      answer_view_model: {
        schema_version: "answer-view-model.v1", status: "partial", request_id: "r",
        citations: [], artifacts: [], capabilities: [], reason_codes: ["DELIVERY_PLAN_DEGRADED"],
        blocks: [
          { ...block, kind: "summary", block_id: "overview", label: "文件概览", order: 0,
            headline: null, body: "已读原文提要：项目进度" },
          { ...block, kind: "limitations", block_id: "limits", label: "限制说明", order: 1,
            visibility: "secondary", items: [{ limitation_id: "l1", severity: "warning",
              code: "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE", message: "本次未能完成请求覆盖核对。" }] },
        ],
      },
      execution_progress: { schema_version: "execution-task-progress.v2", request_id: "r",
        agent_run_id: "run", sequence: 2, plan_revision: 1, phase: "delivery", status: "limited", nodes: [] },
    },
  };
  const result = JSON.parse(JSON.stringify(saved.structured_result));
  // The same persisted result also supports historical messages without progress snapshots.
  const html = await renderToString(h(MessageBubble, { message: {
    id: saved.message_id, role: "assistant", status: "complete", content: saved.content,
    citations: [], answerView: result.answer_view_model, shipmentFollowup: "请补充要查运单的销售订单号。",
    ...(withProgress ? { executionProgress: result.execution_progress } : {}),
  } }));
  expect(result.answer_view_model.status).toBe("partial");
  expect(html.match(/aria-label="(?:结构化交付结果|附件分析报告)"/g)).toHaveLength(1);
  expect(html).toContain("部分交付");
  expect(html).toContain("请补充要查运单的销售订单号。");
  expect(html).not.toContain("回答已完成");
  expect(html).toContain("已读原文提要");
  expect(html).toContain("本次未能完成请求覆盖核对");
});

it("distinguishes a local stop from a service failure while retaining the received answer", async () => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "stopped", role: "assistant", status: "error", content: "已经收到的资料", citations: [],
    business: { kind: "text", capability: "general_chat", status: "failed", text: "已经收到的资料",
      decision: null, analytics: null, lookup: null, raw_response: null,
      source: { source_profile: "unknown", freshness: "", data_as_of: null, limitations: [], production_binding_enabled: false },
      diagnostics: { request_id: "stopped", endpoint: "/api/chat", http_status: null, latency_ms: 0, error_code: CLIENT_STREAM_STOPPED } },
  } }));
  expect(html).toContain("已经收到的资料");
  expect(html).toContain("已停止");
  expect(html).not.toContain('class="message__failure-help"');
  expect(html).not.toContain("处理失败");
});

it.each(["failed", "refused", "cancelled"] as const)("stops the running presentation on terminal progress %s before done arrives", async status => {
  const html = await renderToString(h(MessageBubble, { active: true, message: {
    id: "terminal-progress", requestId: "terminal-progress", role: "assistant", status: "streaming", content: "", citations: [],
    executionProgress: { schema_version: "execution-task-progress.v2", request_id: "terminal-progress",
      agent_run_id: null, sequence: 2, plan_revision: 0, phase: "execution", status, nodes: [] },
  } }));
  expect(html).not.toContain("正在生成");
  expect(html).not.toContain('class="thinking-orb"');
  expect(html).not.toContain('class="message__failure-help"');
  expect(html).not.toContain("查看处理详情");
});

it("collapses only generic recovery advice when the report already shows an error", async () => {
  const message: ChatMessage = { id: "failure", role: "assistant", status: "error", content: "请求未完成", citations: [] };
  const render = (errorCode?: string) => renderToString(h(MessageBubble, { reportMode: true, message: { ...message, errorCode } }));
  const generic = await render();
  expect(generic).toContain('<details class="message__failure-help"');
  expect(generic).toContain("查看处理详情");
  expect(generic).not.toContain('class="message__processing"');
  const specific = await render("RECORD_ORDER_DATE_FIELD_MISSING");
  expect(specific).toContain("资料缺少订单/销售日期");
  expect(specific).toContain('role="alert"');
  expect(specific).not.toContain('<details class="message__failure-help"');
});

it("puts the processing details link immediately after the explanation once the response ends", async () => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "failed", requestId: "failed", role: "assistant", status: "error", content: "已显示的正文", citations: [],
  } }));
  const notice = html.match(/<div class="message__failure-help"[^>]*>[\s\S]*?<\/div>/)?.[0];
  expect(notice).toMatch(/<p[^>]*>[^<]+<button[^>]*>查看处理详情<\/button><\/p>/);
  expect(html.indexOf("已显示的正文")).toBeLessThan(html.indexOf('class="message__failure-help"'));
});

it.each([
  ["error", "这条提问未完成", "重新发送这条问题"],
  ["streaming", "这条提问的状态尚待确认", "请刷新会话查看结果，避免重复发送。"],
] as const)("explains a restored %s user turn without inventing a running task", async (status, title, hint) => {
  const html = await renderToString(createSSRApp({ render: () => h(MessageBubble, {
    sessionId: "restored-session",
    submitting: false,
    message: { id: "restored-user", role: "user", status, content: "原始提问内容", citations: [],
      attachmentRefs: ["original-attachment"] },
    attachments: [{ attachment_ref: "original-attachment", file_name: "原始附件.txt", content_type: "text/plain",
      size_bytes: 12, source_type: "document", content_truncated: false, created_at: "2026-10-20T00:00:00Z" }],
  }) }).use(createPinia()));

  const help = html.match(/<div class="message__failure-help"[^>]*>[\s\S]*?<\/div>/)?.[0];
  expect(help).toContain('role="status"');
  expect(help).toContain(title);
  expect(help).toContain(hint);
  expect(html).toContain("原始提问内容");
  expect(html).toContain("原始附件.txt");
  expect(html.includes('aria-label="复制用户问题"')).toBe(status === "error");
  expect(html).not.toContain("查看处理详情");
  expect(html).not.toContain("正在生成");
  expect(html).not.toContain('class="assistant-thinking"');
});

it("renders persisted failed work below the user turn without creating assistant facts", async () => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "failed-user", role: "user", status: "error", content: "Keep the four requested columns", citations: [],
    executionProgress: { schema_version: "execution-task-progress.v2", request_id: "r", agent_run_id: "run",
      sequence: 2, plan_revision: 0, phase: "execution", status: "cancelled", nodes: [], elapsed_ms: 2400 },
  } }));
  expect(html).toContain('aria-label="未完成的处理记录"');
  expect(html).toContain("DHE 助手");
  expect(html).toContain("已取消");
  expect(html).toContain("用时 2 秒");
  expect(html).toContain("Keep the four requested columns");
  expect(html).not.toContain("已用时");
});

it.each([["r", true], ["other", false]] as const)("binds retrieval and audit details to the message request (%s)", async (traceRequest, matches) => {
  vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}', setItem: vi.fn() });
  const html = await renderToString(h(MessageBubble, { active: true, auditScope: "1/1", message: {
    id: "turn", role: "assistant", requestId: "r", status: "streaming", citations: [], content: "",
    executionProgress: { schema_version: "execution-task-progress.v2", request_id: "r", agent_run_id: "run",
      sequence: 1, plan_revision: 0, phase: "execution", status: "running", nodes: [] },
    traceSnapshot: { requestId: traceRequest, sessionId: "s", workspaceTraceId: "", startedAt: null,
      latencyMs: null, route: null, context: null, warnings: [], error: "",
      retrieval: { type: "retrieval", planner: "test", vector_hits: 5, rerank_hits: 2, table_fact_hits: 0 } },
  } }));
  expect(html.includes("向量 5 / 表事实 0 / 重排 2")).toBe(matches);
  expect(html.includes("查看本次请求的执行明细")).toBe(matches);
});

it.each([
  ["complete", false], ["complete", true], ["streaming", true],
] as const)("keeps user recovery hints hidden for status=%s and submitting=%s", async (status, submitting) => {
  const html = await renderToString(h(MessageBubble, { submitting, message: {
    id: "user", role: "user", status, content: "已发送的原始问题", citations: [],
  } }));
  expect(html).not.toContain('class="message__failure-help"');
  expect(html).toContain("已发送的原始问题");
});

it("shows safe next steps for a failed plain-text record query and preserves the server answer", async () => {
  const html = await renderToString(h(MessageBubble, {
    message: { id: "record", role: "assistant", status: "error", content: "原始安全失败说明", citations: [],
      traceSnapshot: { requestId: "record", workspaceTraceId: "", sessionId: "s", startedAt: null,
        context: null, retrieval: null, warnings: [], error: "", latencyMs: null,
        route: { type: "route", route: "doc", reason: "RECORD_ORDER_DATE_FIELD_MISSING", flags: {} } } },
  }));
  expect(html).toContain("原始安全失败说明");
  expect(html).toContain("资料缺少订单/销售日期");
  expect(html).toContain("交期和文件名日期不能代替");
  expect(html).not.toContain('>返回输入框</button>');
});

it.each(["complete", "error"] as const)("uses the typed clarification route for progress without masking a real %s outcome", async status => {
  const html = await renderToString(h(MessageBubble, {
    message: { id: "clarify", role: "assistant", status, content: "请补充查询对象", citations: [],
      executionProgress: { schema_version: "execution-task-progress.v2", request_id: "clarify", agent_run_id: null,
        sequence: 1, plan_revision: 1, phase: "planning", status: "failed", nodes: [] },
      traceSnapshot: { requestId: "clarify", workspaceTraceId: "", sessionId: "s", startedAt: null,
        context: null, retrieval: null, warnings: [], error: status === "error" ? "service unavailable" : "", latencyMs: null,
        route: { type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {} } } },
  }));
  const progress = html.match(/<section class="execution-progress".*?<\/section>/s)?.[0];
  expect(progress).toContain(status === "error" ? "处理未完成" : "等待补充条件");
  expect(progress).not.toContain("本次处理未完成");
  expect(html).not.toContain("处理失败");
  expect(html).not.toContain("回答已核验");
});

it.each([false, true])("shows recovery once when a business result uses AnswerView=%s", async usesAnswerView => {
  const html = await renderToString(h(MessageBubble, {
    message: {
      id: "failed-record", role: "assistant", status: "error", content: "资料无法完成查询", citations: [],
      business: {
        kind: "lookup", capability: "business_lookup", status: "failed", text: "资料无法完成查询",
        decision: null, analytics: null, lookup: null, raw_response: null,
        source: { source_profile: "unknown", freshness: "", data_as_of: null,
          limitations: [], production_binding_enabled: false },
        diagnostics: { request_id: "failed-record", endpoint: "/api/chat", http_status: 200,
          latency_ms: 100, error_code: "RECORD_ORDER_DATE_FIELD_MISSING" },
      },
      ...(usesAnswerView ? { answerView: {
        schema_version: "answer-view-model.v1", view_model_id: "view", request_id: "failed-record",
        status: "refused", blocks: [], citations: [], artifacts: [], capabilities: [],
        reason_codes: ["RECORD_ORDER_DATE_FIELD_MISSING"],
      } as unknown as AnswerViewModel } : {}),
    },
  }));
  expect(html.match(/交期和文件名日期不能代替/g)).toHaveLength(1);
  expect(html.includes('class="message__failure-help"')).toBe(usesAnswerView);
});

it.each(["text", "lookup"] as const)("shows the specific published denial once on the %s surface", async kind => {
  const html = await renderToString(h(MessageBubble, { message: {
    id: "policy", role: "assistant", status: "error", content: "已保留的内容", citations: [],
    business: { kind, status: "permission_denied", capability: "business_lookup", text: "已保留的内容",
      analytics: null, lookup: null, decision: null, raw_response: null,
      source: { source_profile: "unknown", freshness: "", data_as_of: null, limitations: [], production_binding_enabled: false },
      diagnostics: { request_id: "policy", endpoint: "/api/chat", http_status: 200, latency_ms: 1, error_code: "permission_denied" } },
    traceSnapshot: { requestId: "policy", workspaceTraceId: "", sessionId: "s", startedAt: null, context: null,
      retrieval: null, warnings: [], error: "", latencyMs: null,
      route: { type: "route", route: "doc", reason: "ROUTE_PLAN_REJECT", flags: { reason_codes: ["egress_source_denied"] } } },
  } }));
  expect(html.match(/资料未通过外发许可检查/g)).toHaveLength(1);
  expect(html).toContain("模型接收方");
  expect(html).toContain("已保留的内容");
  expect(html).not.toContain("权限不足");
});

describe("MessageBubble retrieval activity", () => {
  it.each([undefined, { schema_version: 'execution-task-progress.v2' as const, request_id: 'r', agent_run_id: null, sequence: 1, plan_revision: 1, phase: 'planning' as const, status: 'running' as const, nodes: [] }])("keeps the thinking animation in report mode with progress=%s", async executionProgress => {
    const html = await renderToString(h(MessageBubble, { active: true, reportMode: true, message: {
      id: 'r', role: 'assistant', status: 'streaming', content: '', citations: [], executionProgress,
    } }));
    if (executionProgress) {
      expect(html).toContain("正在确认任务");
      expect(html).toContain('data-orb-state="working"');
      expect(html).toContain("已用时");
    } else expect(html).toContain('data-orb-state="working"');
    expect(html).not.toContain('class="spinner"');
  });
  it.each([
    ["planning", "正在确认任务"], ["execution", "正在处理资料"],
    ["evidence", "正在核对资料与来源"], ["analysis", "正在分析资料"], ["delivery", "正在整理回答"],
  ] as const)("keeps the waiting label in sync with the %s animation", async (phase, label) => {
    const html = await renderToString(h(MessageBubble, { active: true, message: {
      id: "phase", role: "assistant", status: "streaming", content: "", citations: [],
      activity: "retrieving",
      executionProgress: { schema_version: "execution-task-progress.v2", request_id: "phase",
        agent_run_id: null, sequence: 1, plan_revision: 1, phase, status: "running", nodes: [] },
    } }));
    const waiting = html.match(/<section class="execution-progress".*?<\/section>/s)?.[0];
    expect(waiting).toContain(`>${label}</span>`);
    if (phase !== "planning") expect(waiting).not.toContain('>正在思考</span>');
  });

  it("describes execution as processing when no retrieval activity was reported", async () => {
    const html = await renderToString(h(MessageBubble, { active: true, message: {
      id: "execution", role: "assistant", status: "streaming", content: "", citations: [],
      executionProgress: { schema_version: "execution-task-progress.v2", request_id: "execution",
        agent_run_id: null, sequence: 1, plan_revision: 1, phase: "execution", status: "running", nodes: [] },
    } }));
    const waiting = html.match(/<section class="execution-progress".*?<\/section>/s)?.[0];
    expect(waiting).toContain('>正在处理资料</span>');
    expect(waiting).not.toContain('>正在检索资料</span>');
  });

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
      transportError: "stream_incomplete",
      content: "hidden partial text", answerView: {
        schema_version: "answer-view-model.v1", view_model_id: "view", request_id: "request",
        status: "ready", blocks: [], citations: [], artifacts: [], capabilities: [], reason_codes: [],
      } as unknown as AnswerViewModel,
    } }));
    expect(html).toContain('role="alert"');
    expect(html).toContain("连接已中断");
    expect(html).toContain("已接收的结果已保留");
    expect(html.indexOf("连接已中断")).toBeGreaterThan(html.indexOf('class="answer-view"'));
  });
  it("shows an animated retrieval state only while the assistant is streaming", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./MessageBubble.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('message.activity === "retrieving"');
    expect(source).toContain("!hasRenderableContent.value");
    expect(source).toContain('<AssistantAvatar v-if="message.role === \'assistant\' && !reportMode"');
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
    expect(source).toContain('v-if="message.table && !usesBusinessRenderer && !rendersAnswerView && !message.deliveryDraft"');
    expect(source).toContain(':view-model="message.answerView"');
    expect(source).toContain("previewCitationSource: [payload: { citation: CitationItem | null; message: ChatMessage }]");
    expect(source).toContain("@preview-source=\"emit('previewCitationSource', { citation: $event, message })\"");
    expect(source).toContain("SafeMarkdownContent");
    expect(source).toContain(':content="visibleContent"');
    expect(source).toContain("copyPlainText(props.message.content)");
    expect(source).toContain('import { formatElapsedTime, formatMessageTimestamp } from "@/utils/dateTime"');
    expect(source).toContain("const messageTimestamp = computed");
    expect(source).toContain("formatMessageTimestamp(props.message.createdAt)");
    expect(source).toContain('v-else-if="canCopy || messageTimestamp"');
    expect(source).toContain('class="message__timestamp"');
    expect(source).toContain("复制用户问题");
    expect(source).toContain("复制助手回答");
    expect(source).toContain('copyState === "copied"');
    expect(source).toContain(".message:hover .message__actions");
    expect(source).toContain(".message:has(:focus-visible) .message__actions");
    expect(source).toContain(".message__timestamp {");
    expect(source).not.toContain("v-html");
    expect(source).toContain(
      ':progressive="!reportMode && (message.table.presentation?.progressive_reveal ?? false)"',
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
    if (phase) {
      expect(html).toContain('class="execution-progress"');
      expect(html).not.toContain('class="assistant-thinking"');
      expect(html.match(/class="thinking-orb"/g)).toHaveLength(1);
      return;
    }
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
  it("keeps activity visible after the first answer text without progress events", async () => {
    const html = await renderToString(h(MessageBubble, { active: true, message: {
      id: "legacy-stream", role: "assistant", status: "streaming", content: "已开始输出", citations: [],
    } }));
    expect(html).toContain('class="message__processing"');
    expect(html.match(/class="thinking-orb"/g)).toHaveLength(1);
    expect(html).not.toContain('class="assistant-thinking"');
  });

  it.each([
    [true, "streaming", "running", true],
    [false, "streaming", "running", false],
    [true, "complete", "running", false],
    [true, "error", "running", false],
    [true, "streaming", "failed", false],
  ] as const)("keeps process display truthful for active=%s, message=%s, progress=%s", async (active, status, progressStatus, running) => {
    const html = await renderToString(h(MessageBubble, { active, message: {
      id: "progress", role: "assistant", status, content: "已经开始输出的回答", citations: [],
      executionProgress: { schema_version: "execution-task-progress.v2", request_id: "progress", agent_run_id: "run",
        sequence: 1, plan_revision: 1, phase: "analysis", status: progressStatus, nodes: [] },
    } }));
    expect(html.includes('class="thinking-orb"')).toBe(running);
    if (running) {
      expect(html).toContain("正在分析资料");
      expect(html).toContain("已用时");
    }
    else if (progressStatus === "running") expect(html).toContain("进度已停止更新");
    expect(html).not.toContain("返回输入框");
  });

  it.each(["complete", "error"] as const)("shows recorded seconds for %s", async status => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "timed", role: "assistant", status, content: "已处理", citations: [],
      traceSnapshot: { requestId: "timed", workspaceTraceId: "", sessionId: "s", startedAt: 1,
        context: null, route: null, retrieval: null, warnings: [], error: "", latencyMs: 17719 },
    } }));
    expect(html).toContain("用时 17 秒");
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


describe.each(["proposal_ref", "metric_choice_ref"] as const)("display receipt for %s", key => {
  it.each(["streaming", "complete", "error"] as const)("marks only completed questions (%s)", async status => {
    const ref = "a".repeat(64);
    const html = await renderToString(h(MessageBubble, { message: {
      id: "review", role: "assistant", status, citations: [], content: "按这个范围看吗？",
      traceSnapshot: { requestId: "r", workspaceTraceId: "", sessionId: "s", startedAt: null,
        context: null, retrieval: null, warnings: [], error: "", latencyMs: null,
        route: { type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
          clarification: { pending_route_state_id: "id", resume_token: "x".repeat(32),
            [key]: ref, attempt: 1, max_attempts: 3, expires_at: "2030-01-01T00:00:00Z" } } },
    } as ChatMessage }));
    expect(html.includes('data-proposal-ref="' + ref + '"')).toBe(status === "complete");
    if (status === "complete") expect(html).toMatch(/data-proposal-message="review"[^>]*>按这个范围看吗？<\/p>/);
  });
});
