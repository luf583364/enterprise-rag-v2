import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import SafeMarkdownContent from "./SafeMarkdownContent.vue";

describe("governed narrative rendering", () => {
  it("retains safe lists while disabling tables inferred from narrative text", async () => {
    const content = "- 检查原件\n- <script>alert(1)</script>\n\n| 类别 | 要求 |\n| --- | --- |\n| A | 原件 |";
    const plain = await renderToString(h(SafeMarkdownContent, { content, allowTables: false }));
    expect(plain).toContain("<ul");
    expect(plain).toContain("检查原件");
    expect(plain).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
    expect(plain).not.toContain("<script");
    expect(plain).not.toContain("<table");
    expect(plain).toContain("A | 原件");
    const legacy = await renderToString(h(SafeMarkdownContent, { content }));
    expect(legacy).toContain("<table");
  });

  it("uses the same readable table layout for historical Markdown replies", async () => {
    const content = "### 材料要求\n\n| category | requirement |\n| --- | --- |\n| A | 完整原件 |";
    const html = await renderToString(h(SafeMarkdownContent, { content }));
    expect(html).toContain("result-table--document");
    expect(html).toContain("类别");
    expect(html).toContain("要求");
    expect(html).toContain("完整原件");
    expect(html).not.toContain("表格结果");
  });
});
