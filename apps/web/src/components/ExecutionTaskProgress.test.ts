import { createSSRApp, effectScope, nextTick, reactive, ssrContextKey, type Ref } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import ExecutionTaskProgress from "./ExecutionTaskProgress.vue";

const progress: ExecutionTaskProgressV2 = {
  schema_version: "execution-task-progress.v2", request_id: "r1", agent_run_id: "run-1",
  sequence: 4, plan_revision: 1, phase: "analysis", status: "running", elapsed_ms: 1234,
  nodes: [], operations: [{ operation_id: "op-0123456789abcdef", ordinal: 1, kind: "read",
    label: "读取交接记录", status: "running", detail: "核对第 2–4 段的日期", source_name: "交接记录.docx" }],
};
const render = (value: ExecutionTaskProgressV2 | null = progress, extra = {}) => renderToString(createSSRApp(ExecutionTaskProgress, { progress: value, ...extra }));
afterEach(() => { vi.unstubAllGlobals(); });

describe("desktop business trace", () => {
  const op = progress.operations![0]!;
  const open = () => vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}' });

  it("keeps real counts above the answer and never interprets free text as a number", async () => {
    const html = await render({ ...progress, status: "limited", operations: [
      { ...op, kind: "query", status: "completed", detail: "另有 328 笔", observation: { kind: "orders", count: 8 } },
      { ...op, operation_id: "op-0000000000000002", ordinal: 2, kind: "verify", status: "completed",
        observation: { kind: "matches", count: 5, unmatched: 3 } },
    ] }, { compact: true });
    expect(html).toContain("已核对 8 笔订单");
    expect(html).toContain("查到 8 笔销售订单");
    expect(html).toContain("已匹配 5 笔订单，另有 3 笔待核实");
    expect(html).not.toContain("328");
  });

  it("only displays same-request Delivery fields and preserves the formatted metric", async () => {
    const answerView = { request_id: "r1", status: "partial", citations: [{ file_name: "测试手册", citation_id: "a" }],
      blocks: [
        { kind: "metric_grid", block_id: "grid", items: [{ label: "销量", formatted_value: "1,270.50 吨", value: "1270.50", claim_id: "m" }] },
        { kind: "limitations", block_id: "gap", items: [{ message: "缺少登记信息", severity: "warning" }] },
      ] };
    const props = { compact: true, resultStatus: "partial", answerView };
    const html = await render({ ...progress, status: "limited" }, props);
    expect(html).toContain("已查阅《测试手册》");
    expect(html).toContain("销量 1,270.50 吨");
    expect(html).toContain("缺少登记信息");
    expect(await render(progress, { ...props, answerView: { ...answerView, request_id: "other" } })).not.toContain("测试手册");
  });

  it("keeps coordination in the log while still surfacing an interrupted operation", async () => {
    const operations = [
      { ...op, kind: "verify" as const, record_only: true, status: "completed" as const,
        source_name: null, label: "整理获准交付的回答" },
      { ...op, operation_id: "op-0000000000000002", ordinal: 2, record_only: true,
        source_name: null, status: "blocked" as const, label: "物流受限" },
    ];
    const html = await render({ ...progress, operations }, { compact: true });
    expect(html).not.toContain("整理获准交付的回答");
    expect(html).toContain("物流受限");
    expect(await render({ ...progress, operations }, { recordOnly: true })).toContain("整理获准交付的回答");
  });

  it("draws only recorded timing ranges and preserves subsecond durations in the drawer", async () => {
    const html = await render({ ...progress, started_at: "2026-12-17T00:00:00Z", elapsed_ms: 2000, operations: [
      { ...op, status: "completed", started_at: "2026-12-17T00:00:00.500Z", finished_at: "2026-12-17T00:00:00.900Z" },
      { ...op, operation_id: "op-0000000000000002", ordinal: 2 },
      { ...op, operation_id: "op-0000000000000003", ordinal: 3, started_at: "2026-12-17T00:00:02.050Z" },
    ] }, { recordOnly: true });
    expect(html).toContain("400 毫秒");
    expect(html.match(/class="operation-track"/g)).toHaveLength(1);
    expect(html).toContain("margin-inline-start:25%;width:20%");
  });

  it("keeps coordination out of the reading view and available in the original record", async () => {
    const message = { ...progress, operations: [
      { ...op, actor: "supervisor" as const, tool_name: "execute_plan_goals", label: "查看原计划的就绪目标", source_name: null },
      { ...op, ordinal: 2, operation_id: "op-0000000000000002", parent_operation_id: op.operation_id,
        tool_name: "read_attachment", source_ref: "att_" + "a".repeat(32) },
    ] };
    const html = await render(message, { compact: true, sessionId: "a/b" });
    expect(html).toContain("查阅附件");
    expect(html).toContain("交接记录.docx");
    expect(html).toContain("session_id=a%2Fb");
    expect(html).toContain("查看完整执行记录");
    expect(html).not.toMatch(/查看原计划|主助手|技术详情|execute_plan_goals/);
    const full = await render(message, { recordOnly: true, requestId: "r1" });
    expect(full).toContain("查看原计划的就绪目标");
    expect(full).not.toContain("查看本次请求的执行明细");
    expect(await render(message, { recordOnly: true, requestId: "r1", auditScope: "a/1" })).toContain("查看本次请求的执行明细");
  });

  it("preserves a date-limited answer and a blocked step without reporting a failed answer", async () => {
    open();
    const html = await render({ ...progress, status: "limited", operations: [
      { ...op, status: "blocked", tool_name: "existing_runtime", reason_code: "LIMITED", elapsed_ms: 0 },
    ] }, { compact: true, resultStatus: "partial", resultReasons: ["GOAL_DELIVERY_DOCUMENT_DATE_ONLY"] });
    expect(html).toContain("有效性待确认");
    expect(html).toContain("本步受限");
    expect(html).not.toMatch(/暂不可执行|处理失败|LIMITED|0 秒|thinking-orb/);
  });

  it("keeps legacy operations and does not manufacture a branch for a missing parent", async () => {
    open();
    const html = await render({ ...progress, omitted_operation_count: 7, operations: [
      { ...op, parent_operation_id: "op-0000000000000010", source_ref: "https://example.invalid/unsafe" },
    ] }, { compact: true, interrupted: true, sessionId: "session" });
    expect(html).toContain("读取交接记录");
    expect(html).toContain("最后记录为处理中");
    expect(html).toContain("7 项较早的操作");
    expect(html).not.toMatch(/class="branch|href=|execution-progress__spinner/);
  });

  it("omits a completed direct reply but preserves a refusal", async () => {
    const simple = { ...progress, status: "completed" as const, operations: [],
      supervisor_plan: { schema_version: "supervisor-task-plan-projection.v1" as const, plan_hash: "a".repeat(64), plan_revision: 1 as const,
        goals: [{ schema_version: "supervisor-goal-projection.v1" as const, ordinal: 1, goal_id: "g", requirement_id: "r",
          goal_type: "conversation.social_reply", depends_on_goal_ids: [] }] } };
    expect(await render(simple, { compact: true })).not.toContain("任务处理进度");
    expect(await render(simple, { compact: true, resultStatus: "refused" })).toContain("已拒绝");
  });
});

describe("lightweight execution record", () => {
  it("keeps live disclosures collapsed until the user opens them", async () => {
    const saved = new Map<string, string>();
    vi.stubGlobal("sessionStorage", { getItem: (key: string) => saved.get(key), setItem: (key: string, value: string) => saved.set(key, value) });
    const first = { ...progress.operations![0]!, kind: "query" as const };
    const second = { ...first, operation_id: "op-fedcba9876543210", ordinal: 2, status: "pending" as const };
    const props = reactive({ progress: { ...progress, operations: [first, second] } as ExecutionTaskProgressV2 });
    const scope = effectScope();
    const app = createSSRApp(ExecutionTaskProgress).provide(ssrContextKey, { modules: new Set() });
    type Bindings = {
      expanded: Ref<boolean>;
      operationRows: Ref<{ open: boolean; live: boolean }[]>;
      toggle(key: string, current: boolean): void;
    };
    try {
      const view = scope.run(() => app.runWithContext(() =>
        (ExecutionTaskProgress as unknown as { setup(props: object, context: object): Bindings }).setup(props, { expose() {} })))!;
      const openRows = () => view.operationRows.value.map(row => row.open);
      expect(view.expanded.value).toBe(false);
      expect(openRows()).toEqual([false, false]);

      props.progress.operations = [{ ...first, status: "completed" }, { ...second, status: "running" }];
      await nextTick();
      expect(openRows()).toEqual([false, false]);
      expect(view.operationRows.value.map(row => row.live)).toEqual([false, true]);
      expect(saved.size).toBe(0);

      view.toggle("all", false);
      view.toggle(first.operation_id, false);
      props.progress.status = "completed";
      await nextTick();
      expect(view.expanded.value).toBe(true);
      expect(openRows()).toEqual([true, false]);
      expect(view.operationRows.value.every(row => !row.live)).toBe(true);
      expect(JSON.parse(saved.get("execution-progress-view:r1")!)).toEqual({ all: true, [first.operation_id]: true });

      props.progress = { ...props.progress, request_id: "r2" };
      await nextTick();
      expect(view.expanded.value).toBe(false);
      expect(openRows()).toEqual([false, false]);
    } finally { scope.stop(); }
  });
  it.each([
    { kind: "query" as const, detail: null, source_name: null },
    { kind: "query" as const, detail: "   ", source_name: null },
    { kind: "read" as const, detail: "核对日期", source_name: "交接记录.docx" },
  ])("offers no empty disclosure for a $kind step without additional details", async fields => {
    vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}', setItem: vi.fn() });
    const html = await render({ ...progress, operations: [{ ...progress.operations![0]!, ...fields }] });
    expect(html).not.toContain("本步未记录操作摘要");
    expect(html).not.toContain('class="execution-progress__detail"');
    const button = html.match(/<button\b[^>]*class="execution-progress__operation"[^>]*>/)?.[0];
    if (fields.detail?.trim()) {
      expect(button).not.toContain("disabled");
      expect(button).toContain('aria-expanded="false"');
    } else {
      expect(button).toContain("disabled");
      expect(button).not.toContain("aria-expanded");
    }
    expect(html).toContain("运行中");
    if (fields.kind === "read") expect(html).toContain("交接记录.docx");
  });
  it("exposes recorded timing without a placeholder when the summary is absent", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}', setItem: vi.fn() });
    const html = await render({ ...progress, operations: [{ ...progress.operations![0]!, detail: null, source_name: null,
      started_at: "2026-11-30T10:00:00Z" }] });
    expect(html).toMatch(/<button[^>]*class="execution-progress__operation"[^>]*disabled/);
    expect(html).not.toContain("开始于");
    expect(html).not.toContain("结束于");
    expect(html).not.toContain("本步未记录操作摘要");
  });
  it("shows the recorded actors on their rows and resolves the parent by ID", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true, "op-fedcba9876543210": true }), setItem: vi.fn() });
    const parent = { ...progress.operations![0]!, actor: "supervisor" as const, status: "completed" as const };
    const child = { ...parent, operation_id: "op-fedcba9876543210", ordinal: 3, actor: "sales" as const,
      kind: "query" as const, status: "running" as const, label: "查询订单", parent_operation_id: parent.operation_id,
      tool_name: "business_lookup", detail: null, source_name: null };
    const html = await render({ ...progress, operations: [parent,
      { ...parent, ordinal: 2, operation_id: "op-1123456789abcdef", label: "核对物流", actor: "logistics" }, child] });
    const rows = html.match(/<li\b[^>]*>[\s\S]*?<\/li>/g) ?? [];
    expect(rows).toHaveLength(3);
    expect(rows[0]).toContain("执行方 · 主助手");
    expect(rows[1]).toContain("执行方 · 物流子助手");
    expect(rows[2]).toContain("执行方 · 销售子助手");
    expect(rows[2]).toContain("父操作 · 步骤 1 · 读取交接记录");
    expect(rows[2]).not.toContain("核对物流");
    expect(rows[2]).toMatch(/<details\b[^>]*><summary[^>]*>技术详情<\/summary><p[^>]*>工具 · business_lookup<\/p>/);
  });
  it("keeps the old operation display for absent or null metadata and an omitted parent", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}', setItem: vi.fn() });
    const op = progress.operations![0]!;
    const legacy = await render(progress);
    expect(legacy).not.toMatch(/执行方|父操作|技术详情/);
    expect(await render({ ...progress, operations: [{ ...op, actor: null, parent_operation_id: null, tool_name: null }] })).toBe(legacy);
    const orphan = await render({ ...progress, omitted_operation_count: 1, operations: [
      { ...op, actor: "rag", parent_operation_id: "op-fedcba9876543210" },
    ] });
    expect(orphan).toContain("执行方 · 知识子助手");
    expect(orphan).not.toMatch(/父操作|op-fedcba9876543210/);
  });
  it("shows received retrieval counts independently of audit permission", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}', setItem: vi.fn() });
    const retrieval = { type: "retrieval", vector_hits: 3, table_fact_hits: 0, rerank_hits: 2,
      resource_selection: { selected_count: 4, searched_resource_ids: ["a", "b", "b"], hit_resource_ids: ["a"], failed_resource_ids: [] } };
    const html = await render(progress, { retrieval, requestId: "r1" });
    expect(html).toContain("选中 4 个资源 · 已检索 2 个 · 命中 1 个");
    expect(html).toContain("向量 3 / 表事实 0 / 重排 2");
    expect(html).not.toContain("查看本次请求的执行明细");
    expect(await render(progress, { requestId: "r1", auditScope: "1/1" })).toContain("查看本次请求的执行明细");
  });
  it("makes a bounded history window explicit without inventing an operation", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({ ...progress, status: "completed", omitted_operation_count: 17 });
    expect(html).toContain("较早的 17 项记录已折叠");
    expect(html).toContain("读取交接记录");
    expect(await render(progress)).not.toContain("项记录已折叠");
  });
  it.each([['ready', '回答已完成'], ['partial', '部分交付'], ['failed', '交付失败'], ['refused', '已拒绝']])(
    "uses finalized Delivery %s instead of a stale progress state", async (resultStatus, expected) => {
      const html = await render(progress, { resultStatus, interrupted: true });
      expect(html).toContain(expected);
      expect(html).not.toContain("进度已停止更新");
      expect(html).not.toContain("已用时");
    });
  it("opens the live timeline and times the running operation from its own start", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}', setItem: vi.fn() });
    const html = await render({ ...progress, started_at: "2026-11-30T10:00:00Z", operations: [
      { ...progress.operations![0]!, started_at: "2026-11-30T10:00:03Z" },
    ] }, { fallbackElapsedMs: 5100 });
    expect(html).toContain("读取交接记录");
    expect(html).toContain("已用时 5 秒");
    expect(html).toContain("2 秒");
    expect(html).toContain("execution-progress__spinner");
    expect(html).toMatch(/<button[^>]*class="execution-progress__summary"[^>]*aria-expanded="true"/);
    expect(html).toMatch(/<button[^>]*class="execution-progress__operation"[^>]*aria-expanded="false"/);
    expect(html).toContain("<ol");
    expect(html).not.toContain("核对第");
    expect(html).toContain("thinking-orb");
    expect(html).not.toContain("个处理步骤");
  });
  it("honors a manually collapsed live timeline", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => '{"all":false}' });
    const html = await render(progress);
    expect(html).toContain("thinking-orb");
    expect(html).not.toContain('aria-label="操作记录"');
  });
  it.each([{ interrupted: true }, { awaitingInput: true }, { resultStatus: "ready" }])(
    "never animates a stale running row with %o", async extra => {
      vi.stubGlobal("sessionStorage", { getItem: () => '{"all":true}' });
      const html = await render(progress, extra);
      expect(html).toContain("最后记录为处理中");
      expect(html).not.toContain("execution-progress__spinner");
      expect(html).not.toContain("thinking-orb");
    });
  it("renders the server-owned Goal order and dependencies", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({
      ...progress,
      supervisor_plan: {
        schema_version: "supervisor-task-plan-projection.v1",
        plan_hash: "a".repeat(64),
        plan_revision: 1,
        goals: [
          {
            schema_version: "supervisor-goal-projection.v1",
            ordinal: 1,
            goal_id: "sales",
            requirement_id: "sales-requirement",
            goal_type: "business.customer_orders",
            depends_on_goal_ids: [],
          },
          {
            schema_version: "supervisor-goal-projection.v1",
            ordinal: 2,
            goal_id: "shipments",
            requirement_id: "shipment-requirement",
            goal_type: "business.order_shipments",
            depends_on_goal_ids: ["sales"],
          },
        ],
      },
    });
    expect(html).toContain("权威任务计划");
    expect(html).toMatch(/<details\b(?![^>]*\bopen)[^>]*><summary[^>]*>技术详情<\/summary>.*?权威任务计划/s);
    expect(html).toContain("目标 2 · business.order_shipments");
    expect(html).toContain("依赖 sales");
  });
  it("renders read-only Supervisor Goal and layer statuses", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({
      ...progress,
      supervisor_state: {
        schema_version: "supervisor-task-state-projection.v1",
        request_id: "r1",
        agent_run_id: "run-1",
        attempt: 0,
        plan_hash: "a".repeat(64),
        plan_revision: 1,
        goals: [
          {
            schema_version: "supervisor-goal-state-projection.v1",
            ordinal: 1,
            goal_id: "sales",
            requirement_id: "sales-requirement",
            goal_type: "business.customer_orders",
            depends_on_goal_ids: [],
            status: "completed",
          },
          {
            schema_version: "supervisor-goal-state-projection.v1",
            ordinal: 2,
            goal_id: "shipments",
            requirement_id: "shipment-requirement",
            goal_type: "business.order_shipments",
            depends_on_goal_ids: ["sales"],
            status: "blocked",
            reason_code: "DEPENDENCY_FAILED",
          },
        ],
        evidence_status: "limited",
        analysis_status: "running",
        delivery_status: "pending",
        content_hash: "b".repeat(64),
      },
    });
    expect(html).toContain("Supervisor 状态");
    expect(html).toContain("Evidence");
    expect(html).toContain("部分完成");
    expect(html).toContain("Analysis");
    expect(html).toContain("处理中");
    expect(html).toContain("Delivery");
    expect(html).toContain("目标 1 · business.customer_orders");
    expect(html).toContain("已完成");
    expect(html).toContain("暂不可执行");
    expect(html).toContain("DEPENDENCY_FAILED");
  });
  it("keeps snapshots without supervisor_state compatible", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({ ...progress, supervisor_state: undefined });
    expect(html).toContain("读取交接记录");
    expect(html).not.toContain("Supervisor 状态");
  });
  it("renders a history-only Supervisor projection without inventing progress", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const plan = {
      schema_version: "supervisor-task-plan-projection.v1" as const,
      plan_hash: "a".repeat(64),
      plan_revision: 1 as const,
      goals: [{
        schema_version: "supervisor-goal-projection.v1" as const,
        ordinal: 1,
        goal_id: "sales",
        requirement_id: "sales-requirement",
        goal_type: "business.customer_orders",
        depends_on_goal_ids: [],
      }],
    };
    const state = {
      schema_version: "supervisor-task-state-projection.v1" as const,
      request_id: "history-request",
      agent_run_id: "history-run",
      attempt: 1,
      plan_hash: plan.plan_hash,
      plan_revision: 1 as const,
      goals: [{
        schema_version: "supervisor-goal-state-projection.v1" as const,
        ordinal: 1,
        goal_id: "sales",
        requirement_id: "sales-requirement",
        goal_type: "business.customer_orders",
        depends_on_goal_ids: [],
        status: "completed" as const,
      }],
      evidence_status: "completed" as const,
      analysis_status: "completed" as const,
      delivery_status: "completed" as const,
      content_hash: "b".repeat(64),
    };
    const html = await render(null, { supervisorPlan: plan, supervisorState: state });
    expect(html).toContain("权威任务计划");
    expect(html).toContain("Supervisor 状态");
    expect(html).toContain("business.customer_orders");
    expect(html).not.toContain("正在确认任务");
  });
  it("restores manual expansion and preserves attempts in an interrupted journal", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true, "op-0123456789abcdef": true }), setItem: vi.fn() });
    const html = await render({ ...progress, operations: [
      { ...progress.operations![0]!, status: "failed", elapsed_ms: 700, reason_code: "invalid_parameters" },
      { operation_id: "op-fedcba9876543210", ordinal: 2, kind: "read", status: "running", label: "补读日期所在段落", detail: "需要核对日期的适用范围" },
    ] }, { interrupted: true });
    expect(html).toContain("补读日期所在段落");
    expect(html).toContain("未完成");
    expect(html).toContain("0 秒");
    expect(html).toContain("核对第 2–4 段的日期");
    expect(html).toContain("技术详情");
    expect(html).not.toContain("<details open");
  });
  it.each(["completed", "failed", "cancelled"] as const)("keeps %s duration fixed and defaults to collapsed history", async status => {
    const html = await render({ ...progress, status, elapsed_ms: 5321 }, { interrupted: status !== "completed" });
    expect(html).toContain("用时 5 秒");
    expect(html).not.toContain("已用时");
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("进度已停止更新");
  });
  it("does not invent operations or elapsed time for old snapshots", async () => {
    const html = await render({ ...progress, operations: undefined, elapsed_ms: undefined });
    expect(html).toContain("正在分析资料");
    expect(html).not.toContain("秒");
    expect(html).not.toContain("步骤 1");
  });
  it("renders an unavailable operation separately from the final answer status", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true, "op-0123456789abcdef": true }), setItem: vi.fn() });
    const html = await render({ ...progress, status: "completed", operations: [{ ...progress.operations![0]!,
      status: "blocked", reason_code: "AGENT_QUERY_NOT_AVAILABLE", detail: "当前条件下该操作不可用，需要说明限制或澄清。" }] });
    expect(html).toContain("暂不可执行");
    expect(html).toContain("需要说明限制或澄清");
    expect(html).not.toContain("参数错误");
    expect(html).not.toContain("进度已停止更新");
  });
  it("marks a disconnected live snapshot as interrupted", async () => {
    expect(await render(progress, { interrupted: true })).toContain("进度已停止更新");
  });
  it("shows a source link beside the completed operation while its details remain collapsed", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({ ...progress, status: "completed", operations: [{ ...progress.operations![0]!,
      status: "completed", source_ref: `att_${"a".repeat(32)}` }] }, { sessionId: "session/one" });
    expect(html).toContain(`/api/chat/attachments/att_${"a".repeat(32)}/content?session_id=session%2Fone`);
    expect(html).toContain("交接记录.docx</a>");
    expect(html).not.toContain("核对第 2–4 段的日期");
    expect(html).not.toContain("execution-progress__read-scope");
    expect(html).not.toMatch(/<button\b[^>]*>(?:(?!<\/button>)[\s\S])*<a\b/);
    expect(html).toContain('rel="noopener noreferrer"');
  });
  it.each(["../../other", "https://example.com", "att_a", null])("never links an unbound or malformed source %s", async source_ref => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({ ...progress, status: "completed", operations: [{ ...progress.operations![0]!, source_ref }] }, { sessionId: "s1" });
    expect(html).not.toContain('<a ');
    expect(html).toContain("交接记录.docx");
  });
  it("keeps a manually expanded operation open after completion", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true, "op-0123456789abcdef": true }), setItem: vi.fn() });
    const html = await render({ ...progress, status: "completed", operations: [{ ...progress.operations![0]!, status: "completed" }] });
    expect(html).toContain("核对第 2–4 段的日期");
  });
  it("requires a current session before offering the original-file endpoint", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({ ...progress, status: "completed", operations: [{ ...progress.operations![0]!, source_ref: `att_${"a".repeat(32)}` }] });
    expect(html).not.toContain('<a ');
  });
});
