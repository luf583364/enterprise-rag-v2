import { describe, expect, it } from "vitest";
import type { QueryLogRecord } from "@/types/observability";
import { hasEmptyRetrieval, retrievalSummary, requestFailure } from "./requestDiagnostics";

const record = {
  route: "chat", table_fact_hits: 0, vector_hits: 0, rerank_hits: 0,
} as QueryLogRecord;

describe("terminal diagnostics", () => {
  const failed = { ...record, refused: true, disposition: "reject", terminal_stage: "analysis",
    execution_invoked: true, retrieval_invoked: true, authorization_outcome: "full",
    reason_codes: ["ATTACHMENT_PRIMARY_ANALYSIS_FAILED", "MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED"],
  } as QueryLogRecord;
  it("describes the safe root cause and actual execution facts", () => {
    const diagnostic = requestFailure(failed)!;
    expect(diagnostic.label).toBe("处理失败");
    expect(diagnostic.layer).toBe("分析");
    expect(diagnostic.reason).toContain("附件来源绑定数量超过");
    expect(diagnostic.authorization).toBe("授权通过");
    expect(diagnostic.execution).toContain("已调用");
  });
  it("keeps historical missing detail explicit without guessing this incident's cause", () => {
    const diagnostic = requestFailure({ ...failed, reason_codes: ["ATTACHMENT_PRIMARY_ANALYSIS_FAILED"] })!;
    expect(diagnostic.label).toBe("处理失败");
    expect(diagnostic.reason).toContain("未采集");
    expect(diagnostic.reason).not.toContain("32");
  });
  it("does not treat attachment terminal placeholder zeroes as an empty search result", () => {
    const attachment = { ...failed, route: "route_guard", retrieved_count: 0 };
    expect(hasEmptyRetrieval(attachment)).toBe(false);
    expect(retrievalSummary(attachment)).toContain("附件读取已调用");
  });
  it("keeps permission refusal, clarification and pending separate", () => {
    expect(requestFailure({ ...failed, reason_codes: ["ATTACHMENT_SOURCE_EGRESS_DENIED"] })!.label).toBe("权限或资料许可拒绝");
    expect(requestFailure({ ...failed, disposition: "clarify", reason_codes: ["MISSING_INPUT"] })!.label).toBe("需要澄清");
    expect(requestFailure({ ...failed, reason_codes: ["REQUEST_OUTCOME_PENDING"] })).toBeNull();
  });
});

describe("request diagnostics across retrieval generations", () => {
  it("labels recorded counts without turning absent counts into failed evidence", () => {
    expect(retrievalSummary(record)).toBe("检索步骤未记录");
    expect(retrievalSummary({ ...record, retrieval_invoked: true, retrieved_count: 8, context_selected_count: 3 })).toBe("召回 8 / 入选 3");
    expect(retrievalSummary({ ...record, route: "doc", vector_hits: 4 })).toBe("旧计数 T0 / V4 / R0");
    expect(retrievalSummary({ ...record, record_source: "session_history" })).toBe("未采集");
  });
  it("does not classify normal chat, explicit skips, or history as empty retrieval", () => {
    expect(hasEmptyRetrieval(record)).toBe(false);
    expect(hasEmptyRetrieval({ ...record, route: "doc", retrieval_invoked: false })).toBe(false);
    expect(hasEmptyRetrieval({ ...record, route: "doc", record_source: "session_history" })).toBe(false);
  });
  it("accepts either real Goal counts or compatibility hit counts", () => {
    expect(hasEmptyRetrieval({ ...record, route: "doc", retrieved_count: 3 })).toBe(false);
    expect(hasEmptyRetrieval({ ...record, route: "doc", retrieved_count: 0, vector_hits: 2 })).toBe(false);
    expect(hasEmptyRetrieval({ ...record, route: "doc", retrieval_invoked: true })).toBe(true);
  });
});
