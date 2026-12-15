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
    expect(topbar).toContain("<ThemePicker workspace />");
    expect(topbar).toContain("<NotificationBell");
    expect(topbar).toContain('@click="openProfile"');
  });

  it("renders the classic decoration only when the gradient is selected", () => {
    expect(source).toContain(`v-if="workspaceBackground === 'gradient'" class="workspace-atmosphere" aria-hidden="true"`);
    expect(source).toContain("@media (prefers-reduced-motion: no-preference)");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
  });
});
