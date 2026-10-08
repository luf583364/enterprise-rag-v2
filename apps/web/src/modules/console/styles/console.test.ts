import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./console.css", import.meta.url)), "utf8");
const personnel = readFileSync(fileURLToPath(new URL("../pages/UserManagementPage.vue", import.meta.url)), "utf8");

function contentComponents(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((item) => {
    const path = join(directory, item.name);
    if (item.isDirectory()) return contentComponents(path);
    return item.name.endsWith(".vue") && item.name !== "TracesPage.vue" ? [path] : [];
  });
}

describe("console content theme", () => {
  it("inherits shared theme roles without redefining a color palette", () => {
    expect(source).toContain("--console-primary: var(--c-brand)");
    expect(source).toContain("--console-primary-ink: var(--c-brand-link)");
    expect(source).toContain("--console-card-bg: var(--c-surface)");
    expect(source).toContain("--console-text-primary: var(--c-text)");
    expect(source).not.toMatch(/--console-[\w-]+:\s*#[a-f\d]+/i);
  });

  it("keeps status colors semantic instead of applying the selected brand to every state", () => {
    for (const tone of ["success", "warning", "danger", "info"]) {
      expect(source).toContain(`--console-${tone}: var(--c-${tone})`);
    }
    expect(source).toContain("--console-sidebar-width: var(--workspace-sidebar-w, 300px)");
    expect(source).toContain("--console-page-padding: var(--workspace-pad-x)");
  });

  it("uses theme-aware foregrounds on personnel actions without recoloring destructive actions", () => {
    const styles = personnel.slice(personnel.indexOf("<style scoped>"));
    expect(styles).toMatch(/\.primary\s*\{[^}]*color:\s*var\(--c-on-brand\)/s);
    expect(styles).toContain("font-family: var(--font-display)");
    expect(styles).toContain("background: var(--console-danger); color: white");
    expect(styles).not.toContain("rgba(47,109,85");
  });

  it("keeps all console content text separate from brand fills, including primary-btn controls", () => {
    expect(source).toContain(".ai-console .content .primary-btn");
    const directories = ["../pages", "../components"].map((path) => fileURLToPath(new URL(path, import.meta.url)));
    for (const file of directories.flatMap(contentComponents)) {
      const component = readFileSync(file, "utf8");
      const styles = component.slice(component.indexOf("<style"));
      expect(styles, file).not.toMatch(/(?<![\w-])color:\s*var\(--console-primary\)/);
      for (const block of styles.matchAll(/\{([^{}]*)\}/g)) {
        if (/(?<![\w-])background(?:-color)?:\s*var\(--console-primary\)(?:;|\s|$)/.test(block[1])) {
          expect(block[1], file).not.toMatch(/(?<![\w-])color:\s*(?:white|#fff(?:fff)?)(?=\s*(?:;|$))/i);
        }
      }
    }
  });
});
