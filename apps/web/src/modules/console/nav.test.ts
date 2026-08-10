import { describe, expect, it } from "vitest";

import {
  allConsoleNavigationItems,
  consoleNavigationAreas,
  isPrimaryNavigationActive,
  primaryNavigationForRole,
} from "@/navigation/registry";

describe("类型化导航注册表", () => {
  it("把运行与质量拆成两个任务分组", () => {
    const groups = consoleNavigationAreas.operations.groups;
    expect(groups.map((group) => group.title)).toEqual(["运行", "质量"]);
    expect(groups.flatMap((group) => group.items).map(({ label, to }) => ({ label, to }))).toEqual([
      { label: "运行总览", to: "/admin/overview" },
      { label: "请求诊断", to: "/admin/traces" },
      { label: "问题闭环", to: "/admin/bad-cases" },
      { label: "评测中心", to: "/admin/evaluations" },
    ]);
  });

  it("为管理员提供真实治理页面入口", () => {
    expect(
      consoleNavigationAreas.governance.groups.flatMap((group) =>
        group.items.map((item) => item.label),
      ),
    ).toEqual([
      "数据源",
      "知识库运行状态",
      "数据字典",
      "Query Catalog",
      "人员管理",
      "权限策略",
      "模型配置",
      "报告导出",
    ]);
    expect(allConsoleNavigationItems).toHaveLength(12);
  });

  it("普通用户只看到工作区，管理员额外看到管理入口", () => {
    const viewerLabels = primaryNavigationForRole("viewer").flatMap((group) =>
      group.items.map((item) => item.label),
    );
    const adminLabels = primaryNavigationForRole("admin").flatMap((group) =>
      group.items.map((item) => item.label),
    );
    expect(viewerLabels).toEqual(["首页", "智能对话", "知识库"]);
    expect(adminLabels).toEqual(["首页", "智能对话", "知识库", "运行与质量", "系统治理"]);
  });

  it("一级菜单按明确路径映射激活态", () => {
    const adminItems = primaryNavigationForRole("admin").flatMap((group) => group.items);
    const operations = adminItems.find((item) => item.id === "operations");
    const governance = adminItems.find((item) => item.id === "governance");
    expect(operations && isPrimaryNavigationActive(operations, "/admin/traces")).toBe(true);
    expect(operations && isPrimaryNavigationActive(operations, "/admin/users")).toBe(false);
    expect(governance && isPrimaryNavigationActive(governance, "/admin/users")).toBe(true);
  });
});
