import { h } from "vue";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import CapabilityCatalogPicker from "./CapabilityCatalogPicker.vue";

const source = readFileSync(
  fileURLToPath(new URL("./CapabilityCatalogPicker.vue", import.meta.url)),
  "utf8",
);

describe("CapabilityCatalogPicker", () => {
  it("renders only server-catalog entries grouped by module without a free-text capability input", async () => {
    const html = await renderToString(h(CapabilityCatalogPicker, {
      catalog: [
        {
          key: "identity.user.read",
          module: "identity",
          name: "查看人员",
          description: "查看人员目录",
          risk_level: "LOW",
          builtin: true,
        },
        {
          key: "system.platform.manage",
          module: "system",
          name: "平台管理",
          description: "管理平台控制面",
          risk_level: "CRITICAL",
          builtin: true,
        },
      ],
      modelValue: ["identity.user.read"],
    }));

    expect(html).toContain("identity.user.read");
    expect(html).toContain("system.platform.manage");
    expect(html).toContain("身份与账户");
    expect(html).toContain("系统治理");
    expect(html).toContain("低风险");
    expect(html).toContain("极高风险");
    expect(html).toContain("已选 1");
    expect(html).toContain("共 2 项");
    expect(html).toContain("搜索能力名称、key 或说明");
    expect(html).toContain("展开全部");
    expect(html).toContain("1 / 1 项已选");
    expect(html).toContain('type="checkbox"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain('type="text"');
    expect(html).not.toContain('class="catalog-picker" aria-disabled');
  });

  it("preserves intrinsic group height so a bounded parent scrolls instead of clipping items", () => {
    expect(source).toContain("grid-auto-rows: max-content");
    expect(source).toContain("align-content: start");
  });
});
