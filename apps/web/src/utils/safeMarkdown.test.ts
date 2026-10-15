import { describe, expect, it } from "vitest";

import { parseInlineMarkdown, parseSafeMarkdown } from "./safeMarkdown";

describe("safe markdown presentation", () => {
  it("turns report-style markdown into semantic reading blocks", () => {
    const blocks = parseSafeMarkdown(`**【文件概述】**
这是一份协议修改建议汇总。

## 核心发现
1. **责任与权限**：当前权责不对等。
2. **薪酬口径**：计算方式不清晰。
   - 需要明确固定金额

> 原文摘录仅在这里展示

| 主题 | 建议 |
| --- | --- |
| 签署 | 补充协议 |`);

    expect(blocks).toEqual([
      { type: "heading", level: 2, text: "文件概述" },
      { type: "paragraph", text: "这是一份协议修改建议汇总。" },
      { type: "heading", level: 2, text: "核心发现" },
      {
        type: "list",
        ordered: true,
        items: [
          { text: "**责任与权限**：当前权责不对等。", depth: 0 },
          { text: "**薪酬口径**：计算方式不清晰。", depth: 0 },
        ],
      },
      {
        type: "list",
        ordered: false,
        items: [{ text: "需要明确固定金额", depth: 1 }],
      },
      { type: "blockquote", text: "原文摘录仅在这里展示" },
      {
        type: "table",
        columns: ["主题", "建议"],
        rows: [["签署", "补充协议"]],
      },
    ]);
  });

  it("keeps escaped table separators, backslashes and citation numbers inside their cells", () => {
    expect(parseSafeMarkdown(String.raw`| 主体 | 核验结果 | 限制 |
| --- | --- | --- |
| 甲\|乙 | 路径 C:\\docs〔2〕 | <script>alert(1)</script> |`)).toEqual([{
      type: "table", columns: ["主体", "核验结果", "限制"],
      rows: [["甲|乙", String.raw`路径 C:\docs〔2〕`, "<script>alert(1)</script>"]],
    }]);
  });

  it("renders only bounded inline emphasis and code tokens", () => {
    expect(parseInlineMarkdown("普通 **重点** 和 `字段` <script>alert(1)</script>")).toEqual([
      { type: "text", content: "普通 " },
      { type: "strong", content: "重点" },
      { type: "text", content: " 和 " },
      { type: "code", content: "字段" },
      { type: "text", content: " <script>alert(1)</script>" },
    ]);
  });

  it("allows only the governed report preview and HTML export paths", () => {
    const base = "/api/reports/goal-artifacts/goal-report-0123456789abcdef0123456789abcdef";
    expect(parseInlineMarkdown(`[预览](${base}/preview) · [下载 HTML](${base}/export?format=html)`)).toEqual([
      { type: "link", content: "预览", href: `${base}/preview` },
      { type: "text", content: " · " },
      { type: "link", content: "下载 HTML", href: `${base}/export?format=html` },
    ]);
    for (const href of [
      "javascript:alert(1)", "data:text/html,<script>x</script>", "https://example.com/preview", "//example.com/preview",
      "/api/reports/goal-artifacts/goal-report-short/preview", `${base}/export?format=pdf`, `${base}/preview?x=1`,
      `${base}/export?format=html&extra=1`, `${base}/preview#fragment`, `${base}/../preview`,
      `${base.toUpperCase()}/preview`, `${base}/%70review`, `${base}/preview/`,
    ]) {
      expect(parseInlineMarkdown(`[链接](${href})`).some((token) => token.type === "link")).toBe(false);
    }
  });

  it("retains code, emphasis, images and citation text around report links", () => {
    const href = "/api/reports/goal-artifacts/goal-report-0123456789abcdef0123456789abcdef/preview";
    expect(parseInlineMarkdown(`**重点** \`[示例](${href})\` 【1】 [预览](${href})`)).toEqual([
      { type: "strong", content: "重点" }, { type: "text", content: " " },
      { type: "code", content: `[示例](${href})` }, { type: "text", content: " 【1】 " },
      { type: "link", content: "预览", href },
    ]);
    expect(parseInlineMarkdown(`![图片](${href})`)).toEqual([{ type: "text", content: `![图片](${href})` }]);
  });
});
