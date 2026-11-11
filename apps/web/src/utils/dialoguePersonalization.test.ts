import { describe, expect, it } from "vitest";

import { buildDialoguePersonalization, getDialogueStarters } from "./dialoguePersonalization";

describe("dialogue personalization", () => {
  it.each([
    [true, true, ["knowledge", "attachment", "analytics"]],
    [true, false, ["knowledge", "attachment"]],
    [false, true, ["attachment", "analytics"]],
    [false, false, ["attachment"]],
  ] as const)("offers only authorized knowledge/analytics starters (%s, %s)", (canUseKnowledge, canUseAnalytics, ids) => {
    expect(getDialogueStarters({ canUseKnowledge, canUseAnalytics }).map(item => item.id)).toEqual(ids);
  });

  it("shows knowledge-only guidance for an HR viewer without sales language", () => {
    const guide = buildDialoguePersonalization({
      departmentName: "人事部",
      canUseKnowledge: true,
      canUseAnalytics: false,
    });

    expect(guide.title).toBe("从人事部已授权知识开始");
    expect(guide.railDescription).toBe("人事部 · 已授权知识查询");
    expect(guide.placeholder).toContain("知识问题");
    expect(JSON.stringify(guide)).not.toMatch(/销售|订单|经营数据/);
  });

  it("shows analytics guidance only when the account owns the capability", () => {
    const guide = buildDialoguePersonalization({
      departmentName: "销售部",
      canUseKnowledge: false,
      canUseAnalytics: true,
    });

    expect(guide.title).toBe("围绕销售部业务开始提问");
    expect(guide.subtitle).toContain("经营数据查询");
    expect(guide.scopeValue).toBe("由当前账号授权决定");
  });

  it("uses a combined guide when both governed capabilities are available", () => {
    const guide = buildDialoguePersonalization({
      departmentName: "管理部",
      canUseKnowledge: true,
      canUseAnalytics: true,
    });

    expect(guide.title).toBe("围绕管理部工作开始提问");
    expect(guide.scopeValue).toBe("业务能力与已授权知识");
  });

  it("fails to an explicit authorization state without inventing a department domain", () => {
    const guide = buildDialoguePersonalization({
      departmentName: "",
      canUseKnowledge: false,
      canUseAnalytics: false,
    });

    expect(guide.title).toBe("智能工作台");
    expect(guide.scopeValue).toBe("尚未开放");
    expect(guide.subtitle).toContain("联系管理员");
  });
});
