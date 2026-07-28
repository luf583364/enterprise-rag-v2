import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("DeliveryShadowPreviewPage", () => {
  it("is an explicit contract preview and does not claim a live D3 payload", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DeliveryShadowPreviewPage.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("D4 · CONTRACT PREVIEW");
    expect(source).toContain("当前使用本地契约样例");
    expect(source).toContain("真实 View Model 的 SSE 与持久化接入属于 D5");
    expect(source).toContain("AnswerViewRenderer");
    expect(source).toContain("ReportPreviewDrawer");
    expect(source).toContain("AppSelect");
    expect(source).not.toContain('v-html="');
    expect(source).not.toContain("fetch(");
  });

  it("is registered as an independent console page", () => {
    const routes = readFileSync(
      fileURLToPath(new URL("../routes.ts", import.meta.url)),
      "utf8",
    );
    const nav = readFileSync(
      fileURLToPath(new URL("../nav.ts", import.meta.url)),
      "utf8",
    );

    expect(routes).toContain('"/admin/delivery-preview"');
    expect(routes).toContain("DeliveryShadowPreviewPage.vue");
    expect(nav).toContain('label: "交付预览"');
  });
});
