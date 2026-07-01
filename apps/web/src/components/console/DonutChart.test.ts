import { renderToString } from "@vue/server-renderer";
import { describe, expect, it } from "vitest";
import { createSSRApp, h } from "vue";

import DonutChart from "./DonutChart.vue";

describe("DonutChart", () => {
  it("renders totals and segment labels", async () => {
    const app = createSSRApp({
      render: () =>
        h(DonutChart, {
          title: "Route distribution",
          items: [
            { label: "doc", value: 2, color: "#1f4a85" },
            { label: "db", value: 1, color: "#a9670f" },
          ],
        }),
    });
    const html = await renderToString(app);

    expect(html).toContain("Route distribution");
    expect(html).toContain("doc");
    expect(html).toContain("db");
    expect(html).toContain("3");
  });
});
