import { describe, expect, it } from "vitest";

import type { AccessReviewFinding } from "@/modules/console/api/types";
import {
  CATEGORY_OPTIONS,
  SEVERITY_OPTIONS,
  displayProtocolValue,
  findingAction,
  findingSummary,
  findingTitle,
} from "@/modules/console/pages/authorizationDisplay";

const organizationFinding: AccessReviewFinding = {
  code: "ORGANIZATION_POLICY_UNRESOLVED",
  severity: "BLOCKER",
  category: "LEGACY_COMPATIBILITY",
  subject_id: null,
  resource_id: null,
  summary: "Active V1 Organization grants have no frozen V2 subject semantics.",
  evidence: ["grant:legacy"],
  recommended_action: "Obtain an owner-approved Organization authorization decision before enforce.",
};

describe("authorization diagnostics display labels", () => {
  it("uses Chinese option labels without changing English request values", () => {
    expect(SEVERITY_OPTIONS).toEqual([
      { label: "全部", value: "" },
      { label: "阻断", value: "BLOCKER" },
      { label: "高风险", value: "HIGH" },
      { label: "警告", value: "WARNING" },
      { label: "信息", value: "INFO" },
    ]);
    expect(CATEGORY_OPTIONS).toContainEqual({
      label: "兼容性遗留",
      value: "LEGACY_COMPATIBILITY",
    });
  });

  it("translates protocol states and preserves unknown values for diagnostics", () => {
    expect(displayProtocolValue("READY")).toBe("已就绪");
    expect(displayProtocolValue("ALLOW")).toBe("允许");
    expect(displayProtocolValue("KNOWLEDGE_BASE")).toBe("知识库");
    expect(displayProtocolValue("QUERY")).toBe("查询");
    expect(displayProtocolValue("FUTURE_BACKEND_VALUE")).toBe("FUTURE_BACKEND_VALUE");
  });

  it("translates finding title, summary, and recommended action by English code", () => {
    expect(findingTitle(organizationFinding.code)).toBe("组织授权策略未明确");
    expect(findingSummary(organizationFinding)).toBe(
      "有效的 V1 组织授权尚未确定对应的 V2 主体语义。",
    );
    expect(findingAction(organizationFinding)).toBe(
      "进入强制模式前，需由负责人批准组织授权处理方案。",
    );
  });

  it("covers every finding code currently emitted by the access review service", () => {
    const codes = [
      "ORGANIZATION_POLICY_UNRESOLVED",
      "ACTIVE_USER_WITHOUT_DEPARTMENT",
      "ACTIVE_USER_WITHOUT_V2_RESOURCE",
      "LEGACY_ONLY_RESOURCE_ACCESS",
      "ARCHIVED_USER_WITH_ACTIVE_RELATIONSHIPS",
      "DIRECT_USER_GRANT",
      "EXPIRED_GRANT",
      "DIRECT_USER_GRANT_EXPIRING",
      "MEMBERSHIP_ACCESS_DISABLED",
      "MEMBERSHIP_EXPIRING",
      "USER_WITHOUT_EFFECTIVE_ROLE",
      "CUSTOM_ROLE_UNUSED",
      "DISABLED_ROLE_WITH_ASSIGNMENTS",
      "UNKNOWN_CAPABILITY_BINDING",
      "PLATFORM_MANAGER",
      "HIGH_RISK_CAPABILITY_HOLDER",
      "SINGLE_PLATFORM_MANAGER",
      "GRANT_WITH_NO_EFFECTIVE_SUBJECTS",
      "RESOURCE_WITH_NO_EFFECTIVE_USERS",
      "AUTHORIZED_RESOURCE_UNAVAILABLE",
    ];

    for (const code of codes) expect(findingTitle(code)).not.toBe(code);
  });
});
