import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AnalyticsClarification from "./AnalyticsClarification.vue";

describe("AnalyticsClarification", () => {
  it("renders only backend-provided clickable correction options", async () => {
    const html = await renderToString(
      h(AnalyticsClarification, {
        message: "请补充统计时间。",
        options: [
          {
            option_id: "latest_year",
            label: "查看 2020 年销售额",
            message: "2020年销售额是多少？",
          },
        ],
      }),
    );

    expect(html).toContain("需要补充分析条件");
    expect(html).toContain("请补充统计时间。");
    expect(html).toContain("查看 2020 年销售额");
  });
});
