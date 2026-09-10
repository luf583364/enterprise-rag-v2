import { createSSRApp, h } from "vue";
import { renderToString, type SSRContext } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import ReportPreviewDrawer from "./ReportPreviewDrawer.vue";

describe("ReportPreviewDrawer", () => {
  it("renders loading, ready and failed states in a sandboxed preview surface", async () => {
    expect(await drawerHtml({ status: "loading" })).toContain("正在生成正式预览");

    const ready = await drawerHtml({
      status: "ready",
      html: "<!doctype html><title>销售分析报告</title>",
      reportTitle: "销售分析报告",
      periodLabel: "2025-12",
      dataAsOf: "2026-07-16T09:00:00+08:00",
      quality: "limited",
      limitations: ["客户维度数据暂不可用"],
    });
    expect(ready).toContain("sandbox=\"\"");
    expect(ready).toContain("销售分析报告");
    expect(ready).toContain("2025-12");
    expect(ready).toContain("受限报告");
    expect(ready).toContain("客户维度数据暂不可用");

    expect(await drawerHtml({ status: "failed", error: "报告预览失败" })).toContain(
      "报告预览失败",
    );
  });
});

async function drawerHtml(
  props: Record<string, unknown>,
): Promise<string> {
  const context: SSRContext = {};
  await renderToString(
    createSSRApp({
      render: () => h(ReportPreviewDrawer, { open: true, ...props }),
    }),
    context,
  );
  return context.teleports?.body ?? "";
}
