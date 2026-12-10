import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import SafeMarkdownContent from "./SafeMarkdownContent.vue";

describe("governed narrative rendering", () => {
  it("places standalone references at the end of the previous paragraph, table and list", async () => {
    const content = [
      "### 请假范围\n\n可申请年休假。\n\n〔1〕",
      "### 计算单位\n\n| 类别 | 单位 |\n| --- | --- |\n| 病假 | 小时 |\n\n〔2〕",
      "### 请假流程\n\n- 提交申请\n  - 等待审批。\n\n〔3〕 〔4〕",
      "```text\n〔5〕\n```",
    ].join("\n\n");
    const html = (await renderToString(h(SafeMarkdownContent, { content, verifiedSource: true })))
      .replace(/<!--.*?-->/g, "");
    expect(html).toMatch(/<p[^>]*>可申请年休假。\u2060<sup[^>]*>\[1\]<\/sup><\/p>/);
    expect(html).toMatch(/<td[^>]*>小时\u2060<sup[^>]*>\[2\]<\/sup><\/td>/);
    expect(html).toMatch(/<li>等待审批。\u2060<sup[^>]*>\[3\]<\/sup>\u2060<sup[^>]*>\[4\]<\/sup><\/li>/);
    expect(html).toMatch(/<code[^>]*>〔5〕<\/code>/);
  });

  it("keeps branches inside their numbered step and continues numbering after them", async () => {
    const content = "3. 核对数量\n   - 相符则登记\n   - 不符则隔离\n4. 通知交接方";
    const html = await renderToString(h(SafeMarkdownContent, { content }));
    expect(html.match(/<ol\b/g)).toHaveLength(1);
    expect(html).toMatch(/<ol start="3"[^>]*>.*核对数量.*<ul>.*相符则登记.*<\/ul>.*<\/li>.*通知交接方/s);
  });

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
