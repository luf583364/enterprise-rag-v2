import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const layoutSource = readFileSync(
  fileURLToPath(new URL("./ConsoleLayout.vue", import.meta.url)),
  "utf8",
);
const appShellSource = readFileSync(
  fileURLToPath(new URL("../../../components/AppShell.vue", import.meta.url)),
  "utf8",
);

describe("ConsoleLayout scroll ownership", () => {
  it("lets the outer app shell own vertical page scrolling", () => {
    expect(layoutSource).toContain(".ai-console {");
    expect(layoutSource).toContain(".content {");
    expect(layoutSource).toContain("overflow: visible;");
    expect(appShellSource).toContain(".main-panel {");
    expect(appShellSource).toContain("overflow: auto;");
    expect(layoutSource).not.toContain("overflow: auto;");
  });

  it("uses the primary navigation flyout instead of a second console rail", () => {
    expect(layoutSource).not.toContain("<ConsoleSidebar");
    expect(layoutSource).not.toContain("console-rail-resizer");
    expect(appShellSource).toContain('class="navigation-submenu"');
    expect(appShellSource).toContain("primaryNavigationForCapabilities(auth.capabilities)");
  });

  it("renders flyout items through the shared console icon resolver", () => {
    const submenuSource = appShellSource.slice(
      appShellSource.indexOf('<Transition name="navigation-submenu">'),
      appShellSource.indexOf("</Transition>", appShellSource.indexOf('<Transition name="navigation-submenu">')),
    );
    expect(submenuSource).toContain(':name="child.icon" :size="17"');
    expect(submenuSource).toContain(':playing="clickedNavigationIcon === child.id"');
    expect(submenuSource).toContain("<RouterLink");
    expect(submenuSource).toContain('v-for="child in item.children"');
    expect(submenuSource).toContain(':to="child.to"');
    expect(submenuSource).toContain('@click="onNavigationClick(child.id)"');
  });

  it("keeps the matching console navigation group open after child-route navigation", () => {
    expect(appShellSource).toContain("function activeConsoleAreaForRoute(): string | null");
    expect(appShellSource).toContain("openNavigationMenu.value = activeConsoleAreaForRoute();");
    expect(appShellSource).not.toContain("closeNavigationMenu();\n  if (route.path === to)");
  });

  it("keeps the expanded navigation group open when the content area is clicked", () => {
    expect(appShellSource).not.toContain("handleDocumentPointerDown");
    expect(appShellSource).not.toContain(
      'document.addEventListener("pointerdown", handleDocumentPointerDown)',
    );
  });

  it("adds restrained motion to every routed page without changing page content", () => {
    expect(appShellSource.match(/<Transition name="route-page" mode="out-in" appear>/g)).toHaveLength(
      2,
    );
    const routeMotionStyles = appShellSource.slice(
      appShellSource.indexOf(".route-page-enter-active"),
      appShellSource.indexOf(".brand-row"),
    );
    expect(appShellSource).toContain(".route-page-enter-active {");
    expect(appShellSource).toContain("scrollbar-gutter: stable;");
    expect(routeMotionStyles).toContain("opacity");
    expect(routeMotionStyles).not.toContain("transform");
    expect(appShellSource).toContain("@media (prefers-reduced-motion: reduce)");
  });

  it("uses a quiet button reset for secondary navigation items", () => {
    expect(appShellSource).toContain(".submenu-item {");
    expect(appShellSource).toContain("border: 0;");
    expect(appShellSource).toContain("background: transparent;");
  });
});
