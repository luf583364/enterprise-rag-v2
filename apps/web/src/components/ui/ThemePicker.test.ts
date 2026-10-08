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
    expect(html).toContain('aria-haspopup="menu"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain('role="menuitemradio"');
  });

  it("uses one shared registry and labels choices beyond swatch color", () => {
    expect(source).toContain("useColorTheme()");
    expect(source).toContain('v-for="(theme, index) in themes"');
    expect(source).toContain('role="menuitemradio"');
    expect(source).toContain(':aria-checked="colorTheme === theme.id"');
    expect(source).toContain("theme.description");
    expect(source).toContain("默认配色");
    expect(source).toContain("使用中");
    expect(source).toContain("偏好保存在当前浏览器");
  });

  it("supports keyboard traversal, native activation and focus-safe dismissal", () => {
    for (const key of ["ArrowDown", "ArrowUp", "Home", "End", "Escape", "Tab"]) {
      expect(source).toContain(`event.key === "${key}"`);
    }
    expect(source).toContain('type="button"');
    expect(source).toContain("trigger.value?.focus()");
    expect(source).toContain('document.addEventListener("pointerdown", onDocumentPointerDown)');
    expect(source).toContain('document.removeEventListener("pointerdown", onDocumentPointerDown)');
    expect(source).toContain('@focusout="onFocusOut"');
  });

});
