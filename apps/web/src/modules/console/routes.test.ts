import { describe, expect, it } from "vitest";
import type { RouteRecordRaw } from "vue-router";

import { consoleRoutes } from "@/modules/console/routes";

function child(path: string): RouteRecordRaw | undefined {
  return consoleRoutes[0]?.children?.find((route) => route.path === path);
}

describe("运行观测路由", () => {
  it("注册运行与质量的常驻页面", () => {
    expect(
      ["overview", "traces", "answer-feedback", "bad-cases"].map((path) => child(path)?.meta?.title),
    ).toEqual(["运行总览", "请求诊断", "回答反馈", "问题闭环"]);
  });

  it("把真实治理页面放入系统治理二级导航", () => {
    for (const path of [
      "data-services",
      "datasources",
      "knowledge-bases",
      "query-catalog",
      "users",
      "roles",
      "authorization-operations",
      "policies",
      "exports",
      "report-schedules",
      "report-notifications",
      "dictionaries",
      "model-config",
    ]) {
      expect(child(path)?.meta?.consoleArea).toBe("governance");
      expect(child(path)?.meta?.hideConsoleSidebar).not.toBe(true);
    }
  });

  it("个人中心不要求管理员权限且不显示管理二级栏", () => {
    expect(child("profile")?.meta?.requiredAnyCapabilities).toBeUndefined();
    expect(child("profile")?.meta?.hideConsoleSidebar).toBe(true);
  });

  it("把页面所需 Capability 写入路由 meta", () => {
    expect(child("data-services")?.meta?.requiredAnyCapabilities).toEqual(["system.platform.manage"]);
    expect(child("data-services")?.component).toBeTypeOf("function");
    expect(child("users")?.meta?.requiredAnyCapabilities).toEqual(["identity.user.read"]);
    expect(child("roles")?.meta?.requiredAnyCapabilities).toEqual(["system.platform.manage"]);
    expect(child("query-catalog")?.meta?.requiredAnyCapabilities).toEqual([
      "system.data_policy.read", "authorization.grant.read",
    ]);
    expect(child("authorization-operations")?.meta?.requiredAnyCapabilities).toEqual([
      "authorization.grant.read",
    ]);
    expect(child("traces")?.meta?.requiredAnyCapabilities).toEqual(["system.audit.read"]);
    expect(child("model-config")?.meta?.requiredAnyCapabilities).toEqual([
      "model_access.read",
    ]);
    expect(child("report-schedules")?.meta?.requiredAnyCapabilities).toEqual([
      "report.schedule.manage",
    ]);
    expect(child("report-notifications")?.meta?.requiredAnyCapabilities).toEqual([
      "report.read",
    ]);
  });

  it("不再保留历史地址重定向", () => {
    for (const path of ["datasets", "experiments", "retrieval-analysis", "settings"]) {
      expect(child(path)).toBeUndefined();
    }
  });
});
