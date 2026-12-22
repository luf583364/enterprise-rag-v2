import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import type { ChatMessage, TraceState } from "@/stores/chat";
import ChatEvidencePanel from "./ChatEvidencePanel.vue";

describe("ChatEvidencePanel compact drawer", () => {
  it("keeps every citation expandable when opened from the answer footer", async () => {
    const html = await renderPanel(trace({}), assistant({ citations: [
      { schema_version: "citation-item.v2", evidence_id: "evidence-row-1",
        citation_id: "source-row-1", source_type: "temporary_attachment", file_id: "file-a",
        file_name: "records.xlsx", source_span: "rows:2-2", preview_text: "SO1001 | 物流甲" },
      { schema_version: "citation-item.v2", evidence_id: "evidence-row-2",
        citation_id: "source-row-2", source_type: "temporary_attachment", file_id: "file-a",
        file_name: "records.xlsx", source_span: "rows:3-3", preview_text: "SO1002 | 物流乙" },
    ] }));
    expect(html.match(/<details class="citation-detail"/g)).toHaveLength(2);
    expect(html).toContain("SO1001 | 物流甲");
    expect(html).toContain("SO1002 | 物流乙");
    expect(html).toContain("source-row-1");
    expect(html).toContain("source-row-2");
  });

  it("keeps the real processing timeline while hiding duplicate knowledge cards", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./ChatEvidencePanel.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain('<section v-if="!compact" class="evidence-card context-card">');
    expect(source).toContain('<section v-if="!compact" class="evidence-card">');
    expect(source).toContain(
      '<section v-if="!$slots.execution || selectedCitationId || recordTab === 2" class="evidence-card">\n      <header class="panel-head">\n        <h2>本次处理过程</h2>',
    );
    expect(source).toContain("处理时间");
    expect(source).toContain("const layerSteps = computed");
    expect(source).toContain('label: "查询路由"');
    expect(source).toContain('label: "执行处理"');
    expect(source).toContain('label: "证据整理"');
    expect(source).toContain('label: "分析生成"');
    expect(source).toContain('label: "结果交付"');
    expect(source).toContain("routeLabel");
    expect(source).toContain("相关度");
    expect(source).not.toContain("Bad Case");
    expect(source).toContain('step.failed ? "失败" : step.active ? "处理中" : "等待"');
    expect(source).toContain("done: Boolean(props.trace.context)");
    expect(source).toContain("done: Boolean(props.trace.route)");
    expect(source).toContain("done: executionDone.value");
    expect(source).toContain('class="pulse-dot"');
    expect(source).toContain("animation: stage-pulse");
    expect(source).toContain("highlightCitationId?: string | null");
    expect(source).toContain("const highlightedSourceGroup = computed");
    expect(source).toContain("source-row.preview");
    expect(source).toContain('name="resource-list"');
    expect(source).toContain("animation: resource-list-enter 150ms ease-out both");
    expect(source).toContain("<dt>路由追踪ID</dt>");
    expect(source).toContain("const fixedE0Primary = computed");
    expect(source).toContain("固定知识问答 · E0 只读");
  });

  it.each([false, true])("projects cancellation without inventing execution, preserving real errors: %s", async (failed) => {
    const cancelled = route("clarify");
    cancelled.reason = "CANCELLED_BY_USER";
    cancelled.flags = { route_plan_disposition: "reject" };
    const html = await renderPanel(
      trace({ route: cancelled, retrieval: null, latencyMs: 12, error: failed ? "server_memory_write_failed" : "" }),
      assistant({ status: failed ? "error" : "complete", content: "本次任务已取消。" }),
    );
    expect(html).toContain(failed ? ">失败<" : ">已取消<");
    expect(html).not.toContain(">等待补充<");
    for (const label of ["执行处理", "证据整理", "分析生成", "结果交付"]) {
      expect(stepText(html, label)).not.toContain("完成");
      if (!failed) expect(stepText(html, label)).not.toContain("失败");
    }
  });

  it("marks a successful DB execution complete without requiring a retrieval event", async () => {
    const html = await renderPanel(
      trace({ route: route("db"), retrieval: null, latencyMs: 6260 }),
      assistant({
        status: "complete",
        content: "查到 1 条记录。",
        table: {
          type: "table",
          columns: ["ORDERNUM"],
          rows: [["RD3601803140042"]],
          table_name: "销售订单明细",
        },
      }),
    );

    expect(stepText(html, "执行处理")).toContain("完成");
    expect(stepText(html, "结果交付")).toContain("完成");
    expect(stepText(html, "执行处理")).not.toContain("等待");
  });

  it("corrects the legacy composite route label using only verified database citations", async () => {
    const legacy = { ...route("doc"), reason: "multi_goal_delivery_v1" };
    const retrieval = { type: "retrieval", planner: "goal_execution_plan.v1",
      vector_hits: 0, table_fact_hits: 0, rerank_hits: 0 } as const;
    const html = await renderPanel(trace({ route: legacy, retrieval, latencyMs: 20 }), assistant({
      status: "complete", citations: [{ citation_id: "db:1", source_type: "db_row", source_span: "row:1" }],
      executionProgress: { schema_version: "execution-task-progress.v2", request_id: "request-1",
        agent_run_id: "run-1", sequence: 1, plan_revision: 1, phase: "delivery", status: "completed",
        nodes: [{ node_id: "step-0123456789abcdef", ordinal: 1, status: "completed" }] },
    }));
    expect(html).toContain("业务数据查询");
    expect(html).not.toContain("向量 0 / 表事实 0 / 重排 0");
  });

  it("shows an early policy refusal at routing with its reason outside technical details", async () => {
    const message = "本次问题或历史对话涉及的资料尚未获准用于当前云端处理。";
    const html = await renderPanel(
      trace({ route: null, context: null, error: `egress_source_denied: ${message}`, latencyMs: 1250 }),
      assistant({ status: "error", content: message }),
    );

    expect(stepText(html, "查询路由")).toContain("失败");
    for (const label of ["执行处理", "证据整理", "分析生成", "结果交付"]) {
      expect(stepText(html, label)).not.toContain("完成");
      expect(stepText(html, label)).not.toContain("失败");
    }
    expect(html.match(/<p[^>]*role="alert"[^>]*>(.*?)<\/p>/)?.[1]).toBe(message);
    expect(html.indexOf('role="alert"')).toBeLessThan(html.indexOf('<details class="technical-details"'));
    expect(html).toContain("1 秒");
    expect(html).toContain("文档版本");
    expect(html).toContain("模型接收方");
    expect(html).not.toContain("需要排查接口、数据库或检索链路");
  });

  it("uses the persisted refusal code when detailed trace events are absent", async () => {
    const html = await renderPanel(
      trace({ error: "", route: null, context: null }),
      assistant({ status: "error", errorCode: "network_permission_denied" }),
    );
    expect(html).toContain("回答方式");
    expect(html).not.toContain("需要排查接口、数据库或检索链路");
  });

  it("keeps a historical message copied into an empty trace from acting as an error code", async () => {
    const content = "egress_source_denied: example";
    const html = await renderPanel(trace({ error: content }), assistant({ status: "error", content }));
    expect(html).toContain("需要排查接口、数据库或检索链路");
  });

  it("marks every stage complete for a persisted successful answer with partial trace data", async () => {
    const result = assistant({
      status: "complete",
      content: "查到 1 条记录。",
      citations: [
        {
          citation_id: "db:sales_order:1",
          source_type: "db_row",
          source_span: "row:1",
          preview_text: "ORDERNUM=RD3601803140042",
        },
      ],
      table: {
        type: "table",
        columns: ["ORDERNUM"],
        rows: [["RD3601803140042"]],
        table_name: "销售订单明细",
      },
    });

    const html = await renderPanel(
      trace({
        context: null,
        route: null,
        retrieval: null,
        latencyMs: 6260,
      }),
      result,
    );

    expect(html).toContain("已完成");
    for (const label of ["查询路由", "执行处理", "证据整理", "分析生成", "结果交付"]) {
      expect(stepText(html, label)).toContain("完成");
      expect(stepText(html, label)).not.toContain("等待");
    }
  });

  it("marks a completed zero-row DB query complete", async () => {
    const result = assistant({
      status: "complete",
      content: "未查到匹配记录。",
      table: null,
    });
    result.business = {
      kind: "text",
      capability: "business_lookup",
      status: "no_data",
      text: result.content,
      decision: null,
      analytics: null,
      lookup: null,
      source: {
        source_profile: "production",
        source_name: "sales_db",
        freshness: "本次受治理查询结果",
        data_as_of: null,
        limitations: [],
        production_binding_enabled: true,
      },
      diagnostics: {
        request_id: "request-db",
        endpoint: "/api/chat",
        http_status: 200,
        latency_ms: 100,
        error_code: null,
      },
      raw_response: null,
    };

    const html = await renderPanel(
      trace({ route: route("db"), retrieval: null, latencyMs: 100 }),
      result,
    );

    expect(stepText(html, "执行处理")).toContain("完成");
  });

  it("marks a failed DB execution failed instead of leaving it waiting", async () => {
    const result = assistant({ status: "complete", content: "数据库暂不可用。", table: null });
    result.business = {
      kind: "text",
      capability: "business_lookup",
      status: "source_unavailable",
      text: result.content,
      decision: null,
      analytics: null,
      lookup: null,
      source: {
        source_profile: "production",
        source_name: "sales_db",
        freshness: "本次受治理查询结果",
        data_as_of: null,
        limitations: [],
        production_binding_enabled: true,
      },
      diagnostics: {
        request_id: "request-db",
        endpoint: "/api/chat",
        http_status: 200,
        latency_ms: 100,
        error_code: "source_unavailable",
      },
      raw_response: null,
    };

    const html = await renderPanel(
      trace({ route: route("db"), retrieval: null, latencyMs: 100 }),
      result,
    );

    expect(stepText(html, "执行处理")).toContain("失败");
    expect(stepText(html, "执行处理")).not.toContain("等待");
  });

  it("does not mark downstream knowledge stages complete after execution fails", async () => {
    const result = assistant({
      status: "error",
      content: "请求处理失败，请稍后重试并向管理员提供请求 ID。",
      table: null,
    });
    result.business = {
      kind: "text",
      capability: "general_chat",
      status: "failed",
      text: result.content,
      decision: null,
      analytics: null,
      lookup: null,
      source: {
        source_profile: "unknown",
        freshness: "本次请求未完成",
        data_as_of: null,
        limitations: [],
        production_binding_enabled: false,
      },
      diagnostics: {
        request_id: "request-kb-failed",
        endpoint: "/api/chat",
        http_status: 200,
        latency_ms: 19_950,
        error_code: "chat_pipeline_error",
      },
      raw_response: null,
    };

    const html = await renderPanel(
      trace({
        requestId: "request-kb-failed",
        route: route("doc"),
        retrieval: null,
        error: "chat_pipeline_error: 请求处理失败",
        latencyMs: 19_950,
      }),
      result,
    );

    expect(stepText(html, "执行处理")).toContain("失败");
    expect(stepText(html, "证据整理")).not.toContain("完成");
    expect(stepText(html, "分析生成")).not.toContain("完成");
    expect(stepText(html, "结果交付")).not.toContain("完成");
  });

  it("marks a governed attachment analysis failure at the Analysis layer", async () => {
    const failedRoute = {
      ...route("clarify"),
      reason: "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
      terminal_stage: "analysis" as const,
      flags: {
        route_plan_disposition: "reject",
        reason_codes: [
          "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
          "ATTACHMENT_SEMANTIC_PROPOSAL_RETRY_RESPONSE_INVALID",
        ],
      },
    };

    const html = await renderPanel(
      trace({
        requestId: "request-attachment-analysis-failed",
        route: failedRoute,
        retrieval: {
          type: "retrieval",
          planner: "route_plan_guard",
          table_fact_hits: 0,
          vector_hits: 0,
          rerank_hits: 0,
        },
        warnings: [
          {
            type: "warning",
            code: "delivery_view_unavailable",
            message: "结构化交付不可用。",
          },
        ],
        latencyMs: 29_220,
      }),
      assistant({
        status: "complete",
        content: "附件全文分析暂时无法完成。",
      }),
    );

    expect(stepText(html, "查询路由")).toContain("完成");
    expect(stepText(html, "执行处理")).toContain("完成");
    expect(stepText(html, "证据整理")).toContain("完成");
    expect(stepText(html, "分析生成")).toContain("失败");
    expect(stepText(html, "结果交付")).toContain("等待");
    expect(stepText(html, "结果交付")).not.toContain("失败");
  });

  it("does not infer an analysis failure from uncontrolled free text", async () => {
    const failedRoute = route("doc");
    failedRoute.reason = "upstream ANALYSIS proxy failed";
    failedRoute.flags = { reason_codes: ["NOT_A_GOVERNED_FAILURE_CODE"] };

    const html = await renderPanel(
      trace({
        route: failedRoute,
        retrieval: null,
        error: "chat_pipeline_error",
        latencyMs: 100,
      }),
      assistant({ status: "error", content: "请求失败。" }),
    );

    expect(stepText(html, "执行处理")).toContain("失败");
    expect(stepText(html, "分析生成")).not.toContain("失败");
  });

  it.each(["execution", "evidence", "analysis", "delivery"] as const)(
    "keeps routing complete when the server terminates at %s without a context event",
    async (terminalStage) => {
      const labels = ["执行处理", "证据整理", "分析生成", "结果交付"];
      const index = ["execution", "evidence", "analysis", "delivery"].indexOf(terminalStage);
      const html = await renderPanel(
        trace({
          context: null,
          route: { ...route("clarify"), terminal_stage: terminalStage,
            flags: { route_plan_disposition: "reject" } },
          latencyMs: 33_171,
        }),
        assistant({ status: "complete", content: "未能核验本次问题的主体。" }),
      );
      expect(stepText(html, "查询路由")).toContain("完成");
      labels.forEach((label, position) => {
        expect(stepText(html, label)).toContain(
          position < index ? "完成" : position === index ? "失败" : "等待",
        );
      });
    },
  );

  it("keeps document retrieval completion driven by the retrieval event", async () => {
    const html = await renderPanel(
      trace({
        route: route("doc"),
        retrieval: {
          type: "retrieval",
          planner: "hybrid",
          table_fact_hits: 0,
          vector_hits: 2,
          rerank_hits: 1,
        },
        latencyMs: 120,
      }),
      assistant({ status: "complete", content: "知识回答。", table: null }),
    );

    expect(stepText(html, "执行处理")).toContain("完成");
    expect(stepText(html, "结果交付")).toContain("完成");
  });

  it("shows governed resource names and actual hit states without exposing resource ids", async () => {
    const html = await renderPanel(
      trace({
        route: route("doc"),
        retrieval: {
          type: "retrieval",
          planner: "hybrid",
          table_fact_hits: 0,
          vector_hits: 2,
          rerank_hits: 1,
          resource_selection: {
            schema_version: "resource-selection-trace.v1",
            selection_mode: "auto",
            strategy: "deterministic_ranked",
            outcome: "selected",
            selector_version: "authorized-resource-selector.v1",
            catalog_hash: "a".repeat(64),
            hard_scope_applied: false,
            candidate_count: 2,
            selected_count: 1,
            max_selected: 3,
            selected_resources: [{ resource_id: "kb-procurement", name: "采购制度" }],
            searched_resource_ids: ["kb-procurement"],
            hit_resource_ids: ["kb-procurement"],
            failed_resource_ids: [],
            reason_codes: ["RESOURCE_SELECTION_DETERMINISTIC"],
            duration_ms: 2,
          },
        },
        latencyMs: 120,
      }),
      assistant({ status: "complete", content: "知识回答。", table: null }),
    );

    expect(html).toContain("自动选择");
    expect(html).toContain("采购制度");
    expect(html).toContain("已命中");
    expect(html).not.toContain("kb-procurement");
  });

  it("does not keep an old completed message timer running during a newer request", async () => {
    const html = await renderPanel(
      trace({
        route: route("doc"),
        retrieval: {
          type: "retrieval",
          planner: "hybrid",
          table_fact_hits: 0,
          vector_hits: 2,
          rerank_hits: 1,
        },
        latencyMs: 26080,
      }),
      assistant({ status: "complete", content: "历史回答。", table: null }),
      true,
    );

    expect(html).toContain("已完成");
    expect(html).not.toContain("处理中");
    expect(html).not.toMatch(/思考\s*\d+\.\d+\s*秒/);
  });

  it("localizes route values instead of exposing backend enum names", async () => {
    const html = await renderPanel(
      trace({ route: route("clarify"), retrieval: null, latencyMs: 100 }),
      assistant({ status: "complete", content: "请明确需要分析的对象。" }),
    );

    expect(html).toContain("需要澄清");
    expect(html).toContain("等待补充");
    expect(html).not.toContain("已完成");
    expect(stepText(html, "查询路由")).toContain("完成");
    for (const label of ["执行处理", "证据整理", "分析生成", "结果交付"]) {
      expect(stepText(html, label)).toContain("等待");
      expect(stepText(html, label)).not.toContain("完成");
    }
    expect(html).not.toContain(">clarify<");
  });

  it("shows a public web citation title, summary and safe explicit link", async () => {
    const html = await renderPanel(
      trace({ route: route("chat"), latencyMs: 100 }),
      assistant({
        content: "联网搜索结果。",
        citations: [
          {
            citation_id: "web-1",
            source_type: "public_web",
            file_name: "Python 官方文档",
            source_span: "https://docs.python.org/3/",
            preview_text: "Python documentation.",
          },
        ],
      }),
    );

    expect(html).toContain("Python 官方文档");
    expect(html).toContain("Python documentation.");
    expect(html).toContain('href="https://docs.python.org/3/"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain("打开网页");
  });

  it("does not present a terminal rejection as a clarification", async () => {
    const rejectedRoute = route("clarify");
    rejectedRoute.flags = { route_plan_disposition: "reject" };
    const html = await renderPanel(
      trace({ route: rejectedRoute, retrieval: null, latencyMs: 100 }),
      assistant({ status: "complete", content: "当前请求已安全终止。" }),
    );

    expect(html).toContain("请求已终止");
    expect(html).not.toContain("需要澄清");
  });
});

function trace(patch: Partial<TraceState>): TraceState {
  return {
    requestId: "request-1",
    workspaceTraceId: "workspace-1",
    sessionId: "session-1",
    startedAt: 1,
    context: {
      type: "context",
      dialogue_act: "new_question",
      standalone_query: "query",
      inherits_previous_turn: false,
    },
    route: null,
    retrieval: null,
    warnings: [],
    error: "",
    latencyMs: null,
    ...patch,
  };
}

function route(routeName: "doc" | "db" | "chat" | "hybrid" | "clarify") {
  return {
    type: "route" as const,
    route: routeName,
    reason: "test",
    flags: {},
  };
}

function assistant(patch: Partial<ChatMessage>): ChatMessage {
  return {
    id: "assistant-1",
    role: "assistant",
    content: "",
    status: "complete",
    citations: [],
    table: null,
    ...patch,
  };
}

async function renderPanel(
  traceState: TraceState,
  latestAssistant: ChatMessage,
  isStreaming = false,
): Promise<string> {
  return renderToString(
    h(ChatEvidencePanel, {
      bound: true,
      knowledgeName: "企业知识库",
      trace: traceState,
      latestAssistant,
      isStreaming,
      compact: true,
    }),
  );
}

function stepText(html: string, label: string): string {
  const start = html.indexOf(`>${label}<`);
  if (start === -1) return "";
  return html.slice(start, html.indexOf("</div>", start));
}
