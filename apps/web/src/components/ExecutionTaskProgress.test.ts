import { createSSRApp } from "vue";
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
const render = (value = progress, extra = {}) => renderToString(createSSRApp(ExecutionTaskProgress, { progress: value, ...extra }));
afterEach(() => { vi.unstubAllGlobals(); });

describe("lightweight execution record", () => {
  it("shows only the actual current action, measured time and expansion control by default", async () => {
    const html = await render();
    expect(html).toContain("读取交接记录");
    expect(html).toContain("已用时 1.2 秒");
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("核对第");
    expect(html).not.toContain("thinking-orb");
    expect(html).not.toContain("个处理步骤");
  });
  it("restores manual expansion and preserves failed attempts alongside a running follow-up", async () => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true, "op-0123456789abcdef": true }), setItem: vi.fn() });
    const html = await render({ ...progress, operations: [
      { ...progress.operations![0]!, status: "failed", elapsed_ms: 700, reason_code: "invalid_parameters" },
      { operation_id: "op-fedcba9876543210", ordinal: 2, kind: "read", status: "running", label: "补读日期所在段落", detail: "需要核对日期的适用范围" },
    ] });
    expect(html).toContain("补读日期所在段落");
    expect(html).toContain("未完成");
    expect(html).toContain("0.7 秒");
    expect(html).toContain("核对第 2–4 段的日期");
    expect(html).toContain("技术详情");
    expect(html).not.toContain("<details open");
  });
  it.each(["completed", "failed", "cancelled"] as const)("keeps %s duration fixed and defaults to collapsed history", async status => {
    const html = await render({ ...progress, status, elapsed_ms: 5321 }, { interrupted: status !== "completed" });
    expect(html).toContain("用时 5.3 秒");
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
    expect(html).not.toMatch(/<button\b[^>]*>(?:(?!<\/button>)[\s\S])*<a\b/);
    expect(html).toContain('rel="noopener noreferrer"');
  });
  it.each(["../../other", "https://example.com", "att_a", null])("never links an unbound or malformed source %s", async source_ref => {
    vi.stubGlobal("sessionStorage", { getItem: () => JSON.stringify({ all: true }), setItem: vi.fn() });
    const html = await render({ ...progress, operations: [{ ...progress.operations![0]!, source_ref }] }, { sessionId: "s1" });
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
    const html = await render({ ...progress, operations: [{ ...progress.operations![0]!, source_ref: `att_${"a".repeat(32)}` }] });
    expect(html).not.toContain('<a ');
  });
});
