import { describe, expect, it } from "vitest";

import {
  allConsoleNavigationItems,
  consoleNavigationForCapabilities,
  consoleNavigationAreas,
  isPrimaryNavigationActive,
  primaryNavigationForCapabilities,
} from "@/navigation/registry";
import type { CapabilityKey } from "@/types/identity";

const managementCapabilities = [
  "system.runtime.read",
  "system.audit.read",
  "system.badcase.manage",
  "knowledge.kb.read",
  "system.entity_registry.read",
  "system.data_policy.read",
  "identity.user.read",
  "authorization.grant.read",
  "system.platform.manage",
  "report.read",
  "report.schedule.manage",
  "model_access.read",
] satisfies CapabilityKey[];

describe("类型化导航注册表", () => {
  it("把运行与质量拆成两个任务分组", () => {
    const groups = consoleNavigationAreas.operations.groups;
    expect(groups.map((group) => group.title)).toEqual(["运行", "质量"]);
    expect(groups.flatMap((group) => group.items).map(({ label, to }) => ({ label, to }))).toEqual([
      { label: "运行总览", to: "/admin/overview" },
      { label: "请求诊断", to: "/admin/traces" },
      { label: "问题闭环", to: "/admin/bad-cases" },
    ]);
  });

  it("为管理员提供真实治理页面入口", () => {
    expect(
      consoleNavigationAreas.governance.groups.flatMap((group) =>
        group.items.map((item) => item.label),
      ),
    ).toEqual([
      "数据源",
      "知识库运行健康",
      "数据字典",
      "Query Catalog",
      "人员管理",
      "角色管理",
      "权限诊断",
      "权限策略",
      "模型配置",
      "报告导出",
      "定时报告",
      "报告通知",
    ]);
    expect(allConsoleNavigationItems).toHaveLength(15);
  });

  it("没有管理 Capability 时只看到工作区，具备 Capability 时显示管理入口", () => {
    const viewerLabels = primaryNavigationForCapabilities([]).flatMap((group) =>
      group.items.map((item) => item.label),
    );
    const adminLabels = primaryNavigationForCapabilities(managementCapabilities).flatMap((group) =>
      group.items.map((item) => item.label),
    );
    expect(viewerLabels).toEqual(["工作台", "智能对话", "知识库"]);
    expect(adminLabels).toEqual([
      "工作台",
      "智能对话",
      "知识库",
      "报告导出",
      "定时报告",
      "报告通知",
      "运行与质量",
      "组织与权限",
      "平台配置",
    ]);
  });

  it("按 Capability 过滤系统治理二级菜单而不是按角色放开全部页面", () => {
    const navigation = consoleNavigationForCapabilities("governance", ["identity.user.read"]);
    expect(navigation.groups.flatMap((group) => group.items.map((item) => item.label))).toEqual([
      "人员管理",
    ]);
    expect(
      primaryNavigationForCapabilities(["identity.user.read"])
        .flatMap((group) => group.items)
        .find((item) => item.id === "organization")?.to,
    ).toBe("/admin/users");
    expect(
      primaryNavigationForCapabilities(["system.audit.read"])
        .flatMap((group) => group.items)
        .find((item) => item.id === "operations")?.to,
    ).toBe("/admin/traces");
  });

  it("只向具备运行态权限的账号展示知识库运行健康入口", () => {
    const runtimeItem = allConsoleNavigationItems.find((item) => item.id === "knowledge-runtime");
    expect(runtimeItem?.label).toBe("知识库运行健康");
    expect(runtimeItem?.requiredAnyCapabilities).toEqual(["system.runtime.read"]);
    expect(
      consoleNavigationForCapabilities("governance", ["knowledge.kb.read"])
        .groups.flatMap((group) => group.items)
        .some((item) => item.id === "knowledge-runtime"),
    ).toBe(false);
    expect(
      consoleNavigationForCapabilities("governance", ["system.runtime.read"])
        .groups.flatMap((group) => group.items)
        .some((item) => item.id === "knowledge-runtime"),
    ).toBe(true);
  });

  it("角色控制面只使用现有平台管理 Capability，不注册重复角色管理 key", () => {
    const navigation = consoleNavigationForCapabilities("governance", ["system.platform.manage"]);
    expect(navigation.groups.flatMap((group) => group.items.map((item) => item.label))).toContain(
      "角色管理",
    );
    expect(
      allConsoleNavigationItems.find((item) => item.to === "/admin/roles")?.requiredAnyCapabilities,
    ).toEqual(["system.platform.manage"]);
    expect(
      allConsoleNavigationItems.find((item) => item.to === "/admin/authorization-operations")
        ?.requiredAnyCapabilities,
    ).toEqual(["authorization.grant.read"]);
  });

  it("一级菜单按明确路径映射激活态", () => {
    const adminItems = primaryNavigationForCapabilities(managementCapabilities).flatMap(
      (group) => group.items,
    );
    const operations = adminItems.find((item) => item.id === "operations");
    const governance = adminItems.find((item) => item.id === "organization");
    expect(operations && isPrimaryNavigationActive(operations, "/admin/traces")).toBe(true);
    expect(operations && isPrimaryNavigationActive(operations, "/admin/users")).toBe(false);
    expect(governance && isPrimaryNavigationActive(governance, "/admin/users")).toBe(true);
  });

  it("每个控制台页面在新菜单中恰好出现一次，复用原页面权限", () => {
    const leaves = primaryNavigationForCapabilities(managementCapabilities)
      .flatMap((group) => group.items.flatMap<{ to: string; requiredAnyCapabilities?: CapabilityKey[] }>(
        (item) => item.children ?? [item],
      ))
      .filter((item) => item.to.startsWith("/admin/"));
    expect(leaves).toHaveLength(allConsoleNavigationItems.length);
    expect(new Set(leaves.map((item) => item.to)).size).toBe(leaves.length);
    for (const page of allConsoleNavigationItems) {
      expect(leaves.find((item) => item.to === page.to)?.requiredAnyCapabilities).toEqual(
        page.requiredAnyCapabilities,
      );
    }
  });

  it.each([
    ["report.schedule.manage", "定时报告", "/admin/report-schedules"],
    ["report.export", "报告导出", "/admin/exports"],
    ["authorization.grant.read", "组织与权限", "/admin/authorization-operations"],
    ["model_access.read", "平台配置", "/admin/model-config"],
  ] as const)("只有 %s 时不依赖旧父菜单权限且不展示其他页面", (capability, label, path) => {
    const groups = primaryNavigationForCapabilities([capability]);
    const entries = groups
      .flatMap((group) => group.items)
      .filter((item) => item.to.startsWith("/admin/"));
    expect(entries).toHaveLength(1);
    expect(entries[0].label).toBe(label);
    expect(entries[0].activePaths).toEqual([path]);
    expect(entries[0].children?.map((item) => item.to) ?? [entries[0].to]).toEqual([path]);
  });
});
