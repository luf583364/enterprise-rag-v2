import { describe, expect, it } from "vitest";
import { chatStepSummary, type RecordedStep } from "./chatStepSummary";

const step: RecordedStep = { trace_id: "one", span_id: "s", start_ts: "", duration_ms: 123,
  name: "retrieval.resource", status: "ok", attributes: { selected_kb_count: 4, resource_ordinal: 3, candidate_count: 15 } };

describe("chat execution details", () => {
  it("keeps candidates per library and pending fusion distinct from a completed answer", () => {
    expect(chatStepSummary(step, "one")).toBe("检索第 4 个知识库 · 返回 15 个候选");
    expect(chatStepSummary({ ...step, name: "operation.started", attributes: {
      stage_name: "retrieval.fusion", operation_pending: true,
    } }, "one")).toBe("合并各库候选 · 已开始，未记录结束");
    expect(chatStepSummary({ ...step, name: "model.provider_call", attributes: {
      purpose: "answer", status: "completed", finish_reason: "tool_calls",
    } }, "one")).toBe("回答模型已返回工具调用请求");
  });
  it("omits foreign requests, unknown operations and invalid counts", () => {
    expect(chatStepSummary(step, "two")).toBeUndefined();
    expect(chatStepSummary({ ...step, name: "internal.payload" }, "one")).toBeUndefined();
    expect(chatStepSummary({ ...step, attributes: { candidate_count: "private-value", resource_ordinal: -1 } }, "one")).toBe("检索单个知识库 · 步骤已结束");
    expect(chatStepSummary({ ...step, attributes: { candidate_count: 0 } }, "one")).toContain("返回 0 个候选");
  });
  it("reports a timeout before considering any candidate counts", () => {
    expect(chatStepSummary({ ...step, status: "error", attributes: { ...step.attributes, reason_code: "STEP_TIMEOUT" } }, "one")).toBe("检索第 4 个知识库 · 超时");
  });
});
