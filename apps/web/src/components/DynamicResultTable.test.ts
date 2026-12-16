import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import DynamicResultTable from "./DynamicResultTable.vue";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

describe("DynamicResultTable", () => {
  it("aligns each full column, including missing values, mixed labels and cited numbers", async () => {
    const html = await renderToString(h(DynamicResultTable, {
      columns: ["标识", "比率", "数量", "备注"],
      rows: [["A1", "23.4%", 12, null], ["42", "-3%", "—", "-"]],
    }, { cellSuffix: ({ columnIndex }: { columnIndex: number }) => columnIndex === 1 ? h("sup", "[1]") : null }));
    const aligned = [...html.matchAll(/<(?:th|td)\b([^>]*)>/g)].map(match => match[1].includes("is-numeric"));
    expect(aligned).toEqual(Array(3).fill([false, true, true, false]).flat());
    expect(html).toMatch(/23\.4%[^<]*<span[^>]*class="cell-suffix"[^>]*>.*?<sup\b[^>]*>\[1\]<\/sup>/);
  });
  it("renders arbitrary columns, rows, empty values and long objects", async () => {
    const html = await renderToString(
      h(DynamicResultTable, {
        title: "结构化结果",
        columns: ["订单号", "状态", "扩展"],
        rows: [
          ["RD0792504250068", null, { source: "db", score: 0.92 }],
          ["RD0792504250069", "已发货", "这是一段很长的动态字段内容，用于验证表格不会撑破消息区域"],
        ],
      }),
    );

    expect(html).toContain("结构化结果");
    expect(html).toContain("2 行");
    expect(html).toMatch(/<div class="result-table__actions" data-copy-omit\b/);
    expect(html).toMatch(/<caption class="sr-only" data-copy-omit[^>]*>结构化结果<\/caption>/);
    expect(html).toContain("RD0792504250068");
    expect(html).toContain("-");
    expect(html).toContain("&quot;source&quot;:&quot;db&quot;");
  });

  it("keeps an empty result visible", async () => {
    const html = await renderToString(
      h(DynamicResultTable, {
        columns: ["字段"],
        rows: [],
      }),
    );

    expect(html).toContain("暂无结构化数据");
  });

  it("exposes table actions in document layout without repeating the section title", async () => {
    const html = await renderToString(h(DynamicResultTable, {
      title: "订单与关联运单", layout: "document", columns: ["销售订单", "关联运单", "登记状态"],
      rows: [["RD000000000001", "EP000000000001", "已送达"]],
    }));

    expect(html).toContain('aria-label="复制表格"');
    expect(html).toContain('aria-label="展开表格"');
    expect(html).not.toMatch(/<strong[^>]*>订单与关联运单<\/strong>/);
  });

  it("implements bounded progressive row reveal with accessible status", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DynamicResultTable.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain(':aria-busy="isRevealing"');
    expect(source).toContain("visibleRowCount.value + Math.max(1, props.rowBatchSize)");
    expect(source).toContain("}, 60);");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
  });

  it("wraps complete cell content and exposes an accessible bottom scrollbar without reserving a blank column", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DynamicResultTable.vue", import.meta.url)),
      "utf8",
    );
    const cellRule = source.match(/\ntd \{\n  color:([\s\S]*?)\n\}/)?.[1] ?? "";

    expect(source).toContain('tabindex="0"');
    expect(source).toContain('aria-label="表格内容，可横向滚动查看所有列"');
    expect(source).toContain("overflow-x: auto");
    expect(source).not.toContain("scrollbar-gutter");
    expect(source).toContain(".result-table__scroll::-webkit-scrollbar");
    expect(source).toContain("overflow-wrap: anywhere");
    expect(cellRule).toContain("white-space: pre-wrap");
    expect(cellRule).not.toContain("text-overflow: ellipsis");
    expect(cellRule).not.toContain("overflow: hidden");
  });
});
