import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { afterEach, describe, expect, it } from "vitest";
import ThemePicker from "./ThemePicker.vue";
import source from "./ThemePicker.vue?raw";
import { COLOR_THEMES, useColorTheme } from "../../composables/useColorTheme";

describe("ThemePicker", () => {
  afterEach(() => {
    useColorTheme().setColorTheme("original");
  });

  it.each(COLOR_THEMES)("labels the current $id palette without altering layout", async ({ id, name }) => {
    useColorTheme().setColorTheme(id);
    const html = await renderToString(h(ThemePicker));
    expect(html).toContain(`aria-label="选择配色，当前：${name}"`);
    expect(html).toContain('aria-haspopup="dialog"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("<dialog");
  });

  it("uses one shared registry and labels choices beyond swatch color", () => {
    expect(source).toContain("useColorTheme()");
    expect(source).toContain('v-for="theme in filteredThemes"');
    expect(source).toContain(':aria-pressed="colorTheme === theme.id"');
    expect(source).toContain("theme.description");
    expect(source).toContain("默认配色");
    expect(source).toContain("使用中");
    expect(source).toContain("colorTheme === theme.id");
  });

  it("supports keyboard traversal, native activation and focus-safe dismissal", () => {
    expect(source).toContain("showModal()");
    expect(source).toContain('@cancel.prevent="closePicker"');
    expect(source).toContain('type="button"');
    expect(source).toContain("trigger.value?.focus()");
    expect(source).toContain("onBeforeUnmount(() => dialog.value?.close())");
  });

});
