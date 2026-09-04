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

  it("renders only bounded inline emphasis and code tokens", () => {
    expect(parseInlineMarkdown("普通 **重点** 和 `字段` <script>alert(1)</script>")).toEqual([
      { type: "text", content: "普通 " },
      { type: "strong", content: "重点" },
      { type: "text", content: " 和 " },
      { type: "code", content: "字段" },
      { type: "text", content: " <script>alert(1)</script>" },
    ]);
  });
});
