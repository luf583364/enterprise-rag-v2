import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const layoutSource = readFileSync(
  fileURLToPath(new URL("./ConsoleLayout.vue", import.meta.url)),
  "utf8",
);
const sidebarSource = readFileSync(
  fileURLToPath(new URL("./ConsoleSidebar.vue", import.meta.url)),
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

  it("keeps the console sidebar pinned to the viewport", () => {
    expect(sidebarSource).toContain("position: sticky;");
    expect(sidebarSource).toContain("height: 100vh;");
  });
});
