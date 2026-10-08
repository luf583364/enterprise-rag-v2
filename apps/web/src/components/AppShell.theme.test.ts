import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const source = readFileSync(new URL("./AppShell.vue", import.meta.url), "utf8");

describe("approved shell theme boundary", () => {
  it("keeps both levels of actual navigation and the same route component keys", () => {
    expect(source).toContain("primaryNavigationForCapabilities(auth.capabilities)");
    expect(source).toContain('width: calc(100% - 18px)');
    expect(source).toContain('margin: 5px 0 2px 18px');
    expect(source).toContain('defaultWidth: 300');
    expect(source).toContain('--chat-sidebar-collapsed: 64px');
    expect(source).toContain(':key="renderedRoute.path"');
    expect(source).not.toContain(':key="colorTheme"');
  });

  it("adds only the picker to the existing topbar, not a second account or navigation rail", () => {
    const topbar = source.match(/<header class="app-topbar">([\s\S]*?)<\/header>/)?.[1] ?? "";
    expect(topbar).toContain("<ThemePicker />");
    expect(topbar).toContain("auth.hasCapability('report.read')");
    expect(topbar).toContain('@click="openProfile"');
  });

  it("limits workspace motion to the existing orbits and three dots", () => {
    expect(source).toContain('class="workspace-atmosphere" aria-hidden="true"');
    expect(source.match(/class="workspace-node workspace-node-/g)).toHaveLength(3);
    expect(source).toContain("@media (prefers-reduced-motion: no-preference)");
    expect(source).toContain("workspace-orbit-a-drift 56s");
    expect(source).toContain("workspace-orbit-b-drift 68s");
    expect(source).toContain("translate(3px, 2px)");
    const grid = source.match(/\.workspace-grid\s*\{([^}]+)\}/)?.[1] ?? "";
    expect(grid).toContain("background-size: 76px 76px");
    expect(grid).not.toContain("animation");
  });
});
