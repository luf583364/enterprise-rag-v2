import { describe, expect, it } from "vitest";
import type { RouteRecordRaw } from "vue-router";

import { consoleRoutes } from "@/modules/console/routes";

function child(path: string): RouteRecordRaw | undefined {
  return consoleRoutes[0]?.children?.find((route) => route.path === path);
}

describe("运行观测路由", () => {
  it("注册精简后的四个常驻页面", () => {
    expect(
      ["overview", "traces", "bad-cases", "evaluations"].map((path) => child(path)?.meta?.title),
    ).toEqual(["运行总览", "请求诊断", "问题闭环", "评测中心"]);
  });

  it("把真实治理页面放入系统治理二级导航", () => {
    for (const path of [
      "datasources",
      "knowledge-bases",
      "query-catalog",
      "users",
      "policies",
      "exports",
      "dictionaries",
      "model-config",
    ]) {
      expect(child(path)?.meta?.consoleArea).toBe("governance");
      expect(child(path)?.meta?.hideConsoleSidebar).not.toBe(true);
    }
  });

  it("将被合并的评测旧地址重定向到评测中心", () => {
    expect(child("experiments")?.redirect).toBe("/admin/evaluations");
    expect(child("retrieval-analysis")?.redirect).toEqual({
      path: "/admin/evaluations",
      query: { view: "retrieval" },
    });
    expect(child("model-experiments")?.redirect).toEqual({
      path: "/admin/evaluations",
      query: { view: "model" },
    });
  });

  it("个人中心不要求管理员权限且不显示管理二级栏", () => {
    expect(child("profile")?.meta?.requiresAdmin).toBe(false);
    expect(child("profile")?.meta?.hideConsoleSidebar).toBe(true);
  });

  it("旧系统设置地址确定性进入系统治理", () => {
    expect(child("settings")?.redirect).toBe("/admin/datasources");
  });
});
