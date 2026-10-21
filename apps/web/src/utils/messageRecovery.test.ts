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
