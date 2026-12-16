import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import AppSelect from "./AppSelect.vue";
import source from "./AppSelect.vue?raw";

const options = [
  { value: "auto", label: "自动判断" },
  { value: "analytics", label: "经营数据" },
  { value: "knowledge", label: "企业知识" },
] as const;

describe("AppSelect", () => {
  it("renders the selected value and accessible combobox contract", async () => {
    const html = await renderToString(h(AppSelect, {
      modelValue: "analytics",
      options,
      ariaLabel: "查询方式",
    }));

    expect(html).toContain("经营数据");
    expect(html).toContain('role="combobox"');
    expect(html).toContain('aria-label="查询方式"');
    expect(html).toContain('aria-expanded="false"');
  });

  it("preserves numeric option values instead of coercing them to strings", async () => {
    const html = await renderToString(h(AppSelect, {
      modelValue: 20,
      options: [
        { value: 10, label: "10 条/页" },
        { value: 20, label: "20 条/页" },
      ],
    }));

    expect(html).toContain("20 条/页");
    expect(source).toContain('emit("update:modelValue", option.value)');
  });

  it("implements listbox keyboard and dismissal behavior", () => {
    for (const key of ["ArrowDown", "ArrowUp", "Home", "End", "Enter", "Escape", "Tab"]) {
      expect(source).toContain(`event.key === "${key}"`);
    }
    expect(source).toContain('document.addEventListener("pointerdown", onDocumentPointerDown)');
    expect(source).toContain(`<Teleport v-if="open" to="body" :disabled="!!trigger?.closest('dialog')">`);
  });
});
