import { describe, expect, it } from "vitest";

import { parseInlineMarkdown, parseSafeMarkdown } from "./safeMarkdown";

describe("safe markdown presentation", () => {
  it("recognizes only complete Mermaid fences and keeps unfinished diagrams inert", () => {
    const source = "flowchart LR\nA[读取] --> B[核对]";
    expect(parseSafeMarkdown(`\`\`\`mermaid\n${source}\n\`\`\``)).toEqual([{ type: "diagram", text: source }]);
    expect(parseSafeMarkdown(`\`\`\`mermaid\n${source}`, true)).toEqual([{ type: "code", text: source }]);
    expect(parseSafeMarkdown(`\`\`\`mermaid\n${source}`)).toEqual([{ type: "code", text: source }]);
    expect(parseSafeMarkdown(`\`\`\`python\n${source}\n\`\`\``)).toEqual([{ type: "code", text: source }]);
  });
  it("waits for ambiguous trailing block markers without changing completed paragraphs", () => {
    for (const tail of ["*", "- ", "---", "1.", "##", "**标题", "**标题**", "**提示**："]) {
      expect(parseSafeMarkdown(`正文\n\n${tail}`, true)).toEqual([{ type: "paragraph", text: "正文" }]);
    }
    expect(parseSafeMarkdown("正文\n*", true)).toEqual([{ type: "paragraph", text: "正文" }]);
    expect(parseSafeMarkdown("**提示**：具体内容", true)).toEqual([{ type: "paragraph", text: "**提示**：具体内容" }]);
    expect(parseSafeMarkdown("**标题**\n", true)).toEqual([{ type: "heading", level: 2, text: "标题" }]);
    expect(parseSafeMarkdown("*", false)).toEqual([{ type: "paragraph", text: "*" }]);
    expect(parseSafeMarkdown("---", false)).toEqual([{ type: "rule" }]);
  });

  it("buffers an unfinished display formula but preserves malformed final source", () => {
    const source = "$$\\frac{a}{";
    expect(parseSafeMarkdown(source, true)).toEqual([]);
    expect(parseSafeMarkdown(source, false)).toEqual([{ type: "code", text: source }]);
    expect(parseSafeMarkdown("$$x^2$$", true)).toEqual([{ type: "math", text: "x^2", source: "$$x^2$$" }]);
  });

  it("buffers an unfinished Markdown table row during SSE and retains the final row on completion", () => {
    const header = "| 主体 | 结果 |\n| --- | --- |\n";
    expect(parseSafeMarkdown("| 主体 | 结", true)).toEqual([]);
    expect(parseSafeMarkdown(header + "| 甲 | 已核验 |\n| 乙 | 正在接收", true)).toEqual([
      { type: "table", columns: ["主体", "结果"], rows: [["甲", "已核验"]] },
    ]);
    expect(parseSafeMarkdown(header + "| 甲 | 已核验 |", true)).toEqual([
      { type: "table", columns: ["主体", "结果"], rows: [] },
    ]);
    expect(parseSafeMarkdown(header + "| 甲 | 已核验 |", false)).toEqual([
      { type: "table", columns: ["主体", "结果"], rows: [["甲", "已核验"]] },
    ]);
  });
  it("recognizes dollar and bracket math while preserving newlines and following text", () => {
    const text = String.raw`结论
$$
\begin{aligned}a &= b \\
c &= d\end{aligned}
$$
解释
\[x^2\] 后续内容`;
    const blocks = parseSafeMarkdown(text);
    expect(blocks.map(block => block.type)).toEqual(["paragraph", "math", "paragraph", "math", "paragraph"]);
    expect(blocks[1]).toMatchObject({ text: String.raw`\begin{aligned}a &= b \\
c &= d\end{aligned}` });
    expect(blocks[4]).toEqual({ type: "paragraph", text: "后续内容" });
    const tokens = parseInlineMarkdown(String.raw`区域 $\Omega$，速度 \(v\)，公式 $$x^2$$。`);
    expect(tokens.filter(token => token.type === "math")).toEqual([
      { type: "math", content: String.raw`\Omega`, source: String.raw`$\Omega$`, display: false },
      { type: "math", content: "v", source: String.raw`\(v\)`, display: false },
      { type: "math", content: "x^2", source: "$$x^2$$", display: true },
    ]);
  });

  it("keeps money, escaped dollars, inline/fenced code and incomplete streaming math literal", () => {
    for (const text of [String.raw`预算 $100 到 $200，保留 \$x\$`, "尚未结束 $x^2", "`$x$`", "``$x$``"]) {
      expect(parseInlineMarkdown(text).some(token => token.type === "math")).toBe(false);
    }
    expect(parseInlineMarkdown("$100 和 $200；公式 $x$，金额 USD 300").filter(token => token.type === "math"))
      .toEqual([{ type: "math", content: "x", source: "$x$", display: false }]);
    expect(parseSafeMarkdown("```latex\n$$x^2$$\n```\n\n$$\n\\frac{a}{"))
      .toEqual([{ type: "code", text: "$$x^2$$" }, { type: "code", text: "$$\n\\frac{a}{" }]);
  });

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
          { text: "**责任与权限**：当前权责不对等。" },
          { text: "**薪酬口径**：计算方式不清晰。", children: [{
            type: "list",
            ordered: false,
            items: [{ text: "需要明确固定金额" }],
          }] },
        ],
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

  it("allows owned agent file links without arbitrary paths or query strings", () => {
    const base = `/api/chat/agent-runs/${"a".repeat(64)}/files/`;
    for (const file of ["extracted", `query-${"b".repeat(24)}`]) {
      expect(parseInlineMarkdown(`[下载](${base}${file})`)).toEqual([{type:"link",content:"下载",href:base+file}]);
    }
    for (const file of ["../state.json","extracted?token=x","%65xtracted","extracted/","other"]) {
      expect(parseInlineMarkdown(`[下载](${base}${file})`).some(t=>t.type==="link")).toBe(false);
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
