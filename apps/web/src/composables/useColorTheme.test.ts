import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import {
  COLOR_THEMES,
  COLOR_THEME_STORAGE_KEY,
  initializeColorTheme,
  useColorTheme,
  type ColorThemeId,
} from "./useColorTheme";

describe("color theme preference", () => {
  const getItem = vi.fn<[key: string], string | null>();
  const setItem = vi.fn();
  const setAttribute = vi.fn();
  const reload = vi.fn();

  beforeEach(() => {
    vi.resetAllMocks();
    getItem.mockReturnValue(null);
    vi.stubGlobal("window", { localStorage: { getItem, setItem }, location: { reload } });
    vi.stubGlobal("document", { documentElement: { setAttribute } });
    initializeColorTheme();
  });

  afterEach(() => { vi.unstubAllGlobals(); });

  it("starts with the original palette and does not overwrite browser storage", () => {
    expect(useColorTheme().colorTheme.value).toBe("original");
    expect(useColorTheme().workspaceBackground.value).toBe("white");
    expect(setAttribute).toHaveBeenCalledWith("data-workspace-background", "white");
    expect(setAttribute).toHaveBeenLastCalledWith("data-color-theme", "original");
    expect(getItem).toHaveBeenCalledWith(COLOR_THEME_STORAGE_KEY);
    expect(setItem).not.toHaveBeenCalled();
  });

  it("restores the workspace background independently of the saved accent palette", () => {
    const stored = new Map([[COLOR_THEME_STORAGE_KEY, "apricot"]]);
    getItem.mockImplementation((key: string) => stored.get(key) ?? null);
    setItem.mockImplementation((key: string, value: string) => stored.set(key, value));
    const appearance = useColorTheme();

    appearance.setWorkspaceBackground("gradient");
    initializeColorTheme();

    expect(appearance.workspaceBackground.value).toBe("gradient");
    expect(appearance.colorTheme.value).toBe("apricot");
    expect(setAttribute).toHaveBeenCalledWith("data-workspace-background", "gradient");

    appearance.setWorkspaceBackground("white");
    initializeColorTheme();

    expect(appearance.workspaceBackground.value).toBe("white");
    expect(appearance.colorTheme.value).toBe("apricot");
  });

  it.each(COLOR_THEMES)("restores the persisted $id palette before mount", ({ id }) => {
    getItem.mockReturnValue(id);
    initializeColorTheme();
    expect(useColorTheme().colorTheme.value).toBe(id);
    expect(setAttribute).toHaveBeenLastCalledWith("data-color-theme", id);
  });

  it.each(["dark", "VIOLET", "", "null", '{"theme":"slate"}'])("rejects invalid stored theme %s", (id) => {
    getItem.mockReturnValue(id);
    initializeColorTheme();
    expect(useColorTheme().colorTheme.value).toBe("original");
  });

  it("shares a readonly reactive preference across login and workspace without reload", () => {
    const login = useColorTheme();
    const workspace = useColorTheme();
    for (const { id } of COLOR_THEMES) {
      login.setColorTheme(id);
      expect(workspace.colorTheme).toBe(login.colorTheme);
      expect(workspace.colorTheme.value).toBe(id);
      expect(setItem).toHaveBeenLastCalledWith(COLOR_THEME_STORAGE_KEY, id);
      expect(setAttribute).toHaveBeenLastCalledWith("data-color-theme", id);
    }
    expect(reload).not.toHaveBeenCalled();
  });

  it("falls back on failed reads while retaining live switching on failed writes", () => {
    getItem.mockImplementation(() => { throw new Error("Storage disabled"); });
    setItem.mockImplementation(() => { throw new Error("Storage quota exceeded"); });
    expect(() => initializeColorTheme()).not.toThrow();
    expect(useColorTheme().colorTheme.value).toBe("original");
    expect(() => useColorTheme().setColorTheme("apricot")).not.toThrow();
    expect(useColorTheme().colorTheme.value).toBe("apricot");
  });

  it("tolerates an inaccessible storage property and non-browser rendering", () => {
    vi.stubGlobal("window", { get localStorage() { throw new Error("Blocked"); } });
    expect(() => initializeColorTheme()).not.toThrow();
    expect(() => useColorTheme().setColorTheme("violet")).not.toThrow();
    vi.stubGlobal("window", undefined);
    vi.stubGlobal("document", undefined);
    expect(() => initializeColorTheme()).not.toThrow();
    expect(() => useColorTheme().setColorTheme("slate")).not.toThrow();
  });

  it("ignores unsupported theme values passed by an untyped caller", () => {
    useColorTheme().setColorTheme("unsupported" as ColorThemeId);
    expect(useColorTheme().colorTheme.value).toBe("original");
    expect(setItem).not.toHaveBeenCalled();
  });
});

describe("palette token contract", () => {
  const originalTokens = readFileSync(fileURLToPath(new URL("../styles/tokens.css", import.meta.url)), "utf8");
  const paletteTokens = readFileSync(fileURLToPath(new URL("../styles/themes.css", import.meta.url)), "utf8");
  const token = (css: string, name: string) => css.match(new RegExp(`${name}:\\s*(#[a-f\\d]+)`, "i"))?.[1];
  const luminance = (hex: string) => {
    const rgb = hex.slice(1).match(/../g)!.map((channel) => Number.parseInt(channel, 16) / 255)
      .map((channel) => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
    return rgb[0] * 0.2126 + rgb[1] * 0.7152 + rgb[2] * 0.0722;
  };
  const contrast = (a: string, b: string) => {
    const values = [luminance(a), luminance(b)].sort((x, y) => x - y);
    return (values[1] + 0.05) / (values[0] + 0.05);
  };

  it("keeps the original palette as the default without overriding dimensions or status roles", () => {
    expect(token(originalTokens, "--c-bg")).toBe("#f7f8fa");
    expect(token(originalTokens, "--c-brand")).toBe("#2f6d55");
    expect(paletteTokens).not.toContain('[data-color-theme="original"]');
    expect(paletteTokens).not.toMatch(/--(?:sidebar|workspace-sidebar|workspace-pad|workspace-gap|topbar|app-topbar|r-|sp-|motion-|c-success|c-danger|c-warning)/);
    expect(paletteTokens).not.toContain("@keyframes");
  });

  it("keeps status text readable on status badges and separates text from pale brand fills", () => {
    for (const status of ["success", "warning", "danger", "info"]) {
      expect(contrast(token(originalTokens, `--c-${status}`)!, token(originalTokens, `--c-${status}-soft`)!)).toBeGreaterThanOrEqual(4.5);
    }
    for (const { id } of COLOR_THEMES) {
      const overrides = paletteTokens.match(new RegExp(`:root\\[data-color-theme="${id}"\\]\\s*\\{([^}]+)\\}`))?.[1] ?? "";
      expect(contrast(token(overrides, "--c-brand-link") ?? token(originalTokens, "--c-brand-link")!, token(overrides, "--c-brand-soft") ?? token(originalTokens, "--c-brand-soft")!)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(COLOR_THEMES)("keeps $id primary action text above AA contrast", ({ id }) => {
    const overrides = paletteTokens.match(new RegExp(`:root\\[data-color-theme="${id}"\\]\\s*\\{([^}]+)\\}`))?.[1] ?? "";
    const foreground = token(overrides, "--c-on-brand") ?? token(originalTokens, "--c-on-brand")!;
    for (const name of ["--c-brand", "--c-brand-hover"]) {
      const background = token(overrides, name) ?? token(originalTokens, name)!;
      expect(contrast(foreground, background)).toBeGreaterThanOrEqual(4.5);
    }
  });

  // Mirrors CSS color-mix(in srgb, brand 10%, white) for all persisted themes.
  const soft = (brand: string) => '#' + brand.slice(1).match(/../g)!.map(channel =>
    Math.round(Number.parseInt(channel, 16) * .1 + 255 * .9).toString(16).padStart(2, '0')).join('');

  it.each(COLOR_THEMES)("keeps $id text and selected labels readable on neutral surfaces", ({ id }) => {
    const overrides = paletteTokens.match(new RegExp(`:root\\[data-color-theme="${id}"\\]\\s*\\{([^}]+)\\}`))?.[1] ?? "";
    const value = (name: string) => token(overrides, name) ?? token(originalTokens, name)!;
    for (const role of ["--c-text", "--c-text-sub", "--c-text-muted", "--c-brand-link", "--c-brand-deep"]) {
      for (const surface of ["--c-bg", "--c-surface", "--c-surface-2"]) {
        expect(contrast(value(role), value(surface))).toBeGreaterThanOrEqual(4.5);
      }
      expect(contrast(value(role), soft(value("--c-brand")))).toBeGreaterThanOrEqual(4.5);
    }
    expect(overrides).not.toMatch(/--c-(?:bg|surface|text)(?:-|:)/);
    expect(contrast(value("--c-interactive-border"), value("--c-bg"))).toBeGreaterThanOrEqual(2);
    const rgb = value("--c-brand").slice(1).match(/../g)!.map(channel => Number.parseInt(channel, 16));
    const rgbCss = (overrides || originalTokens).match(/--c-brand-rgb:\s*([^;]+)/)?.[1];
    expect(rgbCss?.split(",").map(Number)).toEqual(rgb);
  });
});

describe("evidence and report surface palette regression", () => {
  const css = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8").split("<style scoped>")[1];

  it.each([
    "../components/chat-home/ChatEvidencePanel.vue",
    "../components/business/AnalysisMessageCard.vue",
    "../components/business/ReportPreviewDrawer.vue",
    "../components/KnowledgeBaseAccessControl.vue",
  ])("uses shared foreground and tint roles in %s", (path) => {
    const styles = css(path);
    expect(styles).toContain("var(--c-brand-link)");
    expect(styles).not.toMatch(/rgba\((?:47,\s*109,\s*85|16,\s*115,\s*92)/);
    expect(styles).not.toMatch(/(?<![-\w])color: var\(--(?:c-brand|kb-green)\);/);
  });

  it("preserves status semantics separately from brand accents", () => {
    const evidence = css("../components/chat-home/ChatEvidencePanel.vue");
    expect(evidence).toMatch(/\.step-row\.done\s*\{[^}]*color: var\(--c-success\)/s);
    expect(evidence).toMatch(/\.step-row\.failed\s*\{[^}]*color: var\(--c-danger\)/s);
    const report = css("../components/business/ReportPreviewDrawer.vue");
    expect(report).toMatch(/\.report-preview-drawer__quality\.is-complete\s*\{[^}]*color: var\(--c-success\)/s);
    expect(report).toMatch(/\.report-preview-drawer__limitation\s*\{[^}]*color: var\(--c-warning\)/s);
    const access = css("../components/KnowledgeBaseAccessControl.vue");
    expect(access).toMatch(/\.grant-status\.active\s*\{[^}]*color: var\(--c-success\)/s);
    expect(access).toMatch(/\.access-footer button\s*\{[^}]*color: var\(--c-on-brand\)/s);
    expect(access).toMatch(/\.department-option\.selected \.department-check\s*\{[^}]*color: var\(--c-on-brand\)/s);
  });
});
