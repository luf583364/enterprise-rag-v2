import { describe, expect, it } from "vitest";
import type { RouteRecordRaw } from "vue-router";

import { consoleRoutes } from "@/modules/console/routes";

function child(path: string): RouteRecordRaw | undefined {
  return consoleRoutes[0]?.children?.find((route) => route.path === path);
}

describe("运行观测路由", () => {
  it("注册精简后的三个常驻页面", () => {
    expect(
      ["overview", "traces", "bad-cases"].map((path) => child(path)?.meta?.title),
    ).toEqual(["运行总览", "请求诊断", "问题闭环"]);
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

  it("个人中心不要求管理员权限且不显示管理二级栏", () => {
    expect(child("profile")?.meta?.requiresAdmin).toBe(false);
    expect(child("profile")?.meta?.hideConsoleSidebar).toBe(true);
  });

  it("不再保留历史地址重定向", () => {
    for (const path of ["datasets", "experiments", "retrieval-analysis", "settings"]) {
      expect(child(path)).toBeUndefined();
    }
  });
});
