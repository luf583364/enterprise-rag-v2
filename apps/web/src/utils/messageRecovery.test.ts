import { describe, expect, it } from "vitest";
import { CLIENT_STREAM_STOPPED, messageRecovery } from "./messageRecovery";

describe("published outcome recovery guidance", () => {
  it.each([CLIENT_STREAM_STOPPED, "stream_incomplete", "stream_timeout", "RETRIEVAL_TIMEOUT",
    "RETRIEVAL_BACKEND_UNAVAILABLE", "SEMANTIC_REPLY_UNAVAILABLE", "QUERY_HISTORY_SELECTION_UNAVAILABLE"])(
    "provides an outcome-specific next step for %s without inferring a business condition", code => {
      const result = messageRecovery("failed", [code]);
      expect(result).not.toEqual(messageRecovery("failed"));
      expect(result.title.length).toBeGreaterThan(0);
      expect(result.hint.length).toBeGreaterThan(0);
      expect(result.hint).not.toContain("请补充订单号");
    },
  );
  it.each([
    ["GOVERNED_ANALYTICS_CONTRACT_INVALID", "业务分析接口校验未通过", "重复发送相同问题不能修复此问题"],
    ["RECORD_ORDER_DATE_FIELD_MISSING", "资料缺少订单/销售日期", "交期和文件名日期不能代替"],
    ["RECORD_ORDER_DATE_FIELD_AMBIGUOUS", "资料的业务日期口径不明确", "确认"],
    ["RECORD_ORDER_DATE_VALUE_INVALID", "资料中的业务日期无法使用", "缺失或无法解析"],
    ["DOCUMENT_BUSINESS_DATE_UNKNOWN", "资料业务日期尚未审核", "不能替代资料日期审核"],
    ["RECORD_REQUESTED_FIELDS_UNAVAILABLE", "资料未包含所需字段", "不会自行省略字段"],
    ["RECORD_TABLE_BINDING_AMBIGUOUS", "记录来源需要确认", "重新核对授权"],
  ])("explains %s without changing query conditions", (code, title, hint) => {
    expect(messageRecovery("failed", [code])).toEqual({ title, hint: expect.stringContaining(hint) });
  });
  it("keeps permission denial ahead of source repair advice", () => {
    expect(messageRecovery("permission_denied", ["RECORD_ORDER_DATE_FIELD_MISSING"]).hint).toContain("不会自动获得授权");
  });
  it.each(["MULTI_GOAL_EXECUTION_REFUSED", "AGENT_DELIVERY_REFUSED"])("keeps %s neutral unless a cause was published", code => {
    expect(messageRecovery("failed", [code]).title).toBe("本次请求未能完成");
    expect(messageRecovery("failed", [code, "GOAL_EXECUTION_PERMISSION_DENIED"]).title).toContain("业务权限不足");
    expect(messageRecovery("failed", [code, "GOAL_KNOWLEDGE_ACCESS_OR_LINEAGE_INVALID"]).title).toContain("资料范围或版本");
    expect(messageRecovery("failed", [code, "RETRIEVAL_TIMEOUT"]).title).toContain("超时");
  });
  it.each(["egress_source_denied", "ATTACHMENT_SOURCE_EGRESS_DENIED", "KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED"])(
    "explains the scope of document egress for %s even under a generic denial", code => {
      const { title, hint } = messageRecovery("permission_denied", ["permission_denied", code]);
      expect(title).toContain("外发许可");
      for (const field of ["文档版本", "处理目的", "模型接收方"]) expect(hint).toContain(field);
      expect(hint).not.toContain("业务权限");
    },
  );
  it.each([
    ["network_permission_denied", "回答方式", "可用的回答方式"],
    ["source_not_readable", "无法读取", "读取权限"],
    ["source_version_changed", "版本已变化", "重新选择"],
    ["GOAL_EXECUTION_PERMISSION_DENIED", "业务权限", "业务操作"],
    ["permission_denied", "业务权限", "业务操作"],
  ])("preserves the specific action for %s", (code, title, hint) => {
    for (const status of ["failed", "permission_denied"] as const) {
      const result = messageRecovery(status, [code]);
      expect(result.title).toContain(title);
      expect(result.hint).toContain(hint);
    }
  });
  it.each(["no_data", "capability_not_ready", "source_binding_not_ready", "source_unavailable"] as const)(
    "keeps %s distinct from an unknown failure", status => {
      expect(messageRecovery(status).title).not.toBe(messageRecovery("failed").title);
    },
  );
  it("does not interpret prose, unknown codes or object prototype keys as a diagnosis", () => {
    for (const code of ["constructor", "toString", "__proto__", "unknown", "缺少订单日期"]) {
      expect(messageRecovery("failed", [code])).toEqual(messageRecovery("failed"));
    }
  });
});
