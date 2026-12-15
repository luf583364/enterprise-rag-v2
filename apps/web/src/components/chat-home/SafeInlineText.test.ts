import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import SafeInlineText from "./SafeInlineText.vue";
import SafeMarkdownContent from "./SafeMarkdownContent.vue";

const base = "/api/reports/goal-artifacts/goal-report-0123456789abcdef0123456789abcdef";

describe("governed report links", () => {
  it("renders citation markers as small superscripts without changing code or source text", async () => {
    const html = await renderToString(h(SafeInlineText, { text: "正文〔1〕，补充〔12〕，代码 `〔2〕`" }));
    expect(html).toContain('class="citation-ref" aria-label="引用 1">[1]</sup>');
    expect(html).toContain('class="citation-ref" aria-label="引用 12">[12]</sup>');
    expect(html).toContain('<code>〔2〕</code>');
    expect(html.match(/<sup /g)).toHaveLength(2);
  });
  it("renders clickable native links through the complete Markdown chain", async () => {
    const content = `### 3. 合成报告\n\nHTML 报告已保存：[预览](${base}/preview) · [下载 HTML](${base}/export?format=html)`;
    const html = await renderToString(h(SafeMarkdownContent, { content }));
    expect(html).toContain(`<a href="${base}/preview">预览</a>`);
    expect(html).toContain(`<a href="${base}/export?format=html">下载 HTML</a>`);
    expect(html.match(/<a /g)).toHaveLength(2);
  });

  it("escapes labels and leaves unsafe links as inert text", async () => {
    const text = `[<img src=x onerror=alert(1)>](${base}/preview) [坏链接](javascript:alert(1)) **重点** \`字段\` 【1】`;
    const html = await renderToString(h(SafeInlineText, { text }));
    expect(html).toContain(`<a href="${base}/preview">&lt;img src=x onerror=alert(1)&gt;</a>`);
    expect(html).not.toContain("<img");
    expect(html).not.toContain('href="javascript:');
    expect(html).toContain("<strong>重点</strong>");
    expect(html).toContain("<code>字段</code>");
    expect(html).toContain("【1】");
  });
});
