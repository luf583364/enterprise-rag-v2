import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import DynamicResultTable from "./DynamicResultTable.vue";

describe("DynamicResultTable", () => {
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
});
