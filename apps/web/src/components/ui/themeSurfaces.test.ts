import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

function styles(relative: string): string {
  const source = readFileSync(fileURLToPath(new URL(relative, import.meta.url)), "utf8");
  return source.slice(source.indexOf("<style"));
}

describe("shared theme surfaces", () => {
  it("uses readable on-brand text for selected dates and primary actions", () => {
    const calendar = styles("./AppDatePicker.vue");
    expect(calendar).toMatch(/\.date-picker__day\.is-selected[^}]*color: var\(--c-on-brand\)/s);
    expect(calendar).toMatch(/\.date-picker__footer \.date-picker__confirm[^}]*color: var\(--c-on-brand\)/s);
    expect(styles("../../views/BusinessView.vue")).toMatch(/\.business-composer button\s*\{[^}]*color: var\(--c-on-brand\)/s);
    expect(styles("../../views/MyAttachmentsView.vue")).toMatch(/\.filters button\s*\{[^}]*color: var\(--c-on-brand\)/s);
  });

  it("lets shared choice and tag controls inherit surface and foreground roles", () => {
    for (const file of ["./AppSelect.vue", "./AppDatePicker.vue", "./AppActionMenu.vue", "./ProfileTagEditor.vue"]) {
      const source = styles(file);
      expect(source).toContain("var(--c-brand-link)");
      expect(source).not.toContain("rgba(47, 109, 85");
      expect(source).not.toContain("background: #dceee7");
      expect(source).not.toContain("background: #dcece6");
    }
  });

  it("preserves attachment status semantics independently of theme selection", () => {
    const source = styles("../../views/MyAttachmentsView.vue");
    expect(source).toMatch(/\.badge\s*\{[^}]*color: var\(--c-success\)/s);
    expect(source).toMatch(/\.badge\.unavailable\s*\{[^}]*color: var\(--c-warning\)/s);
    expect(source).toMatch(/\.danger\s*\{[^}]*color: var\(--c-danger\)/s);
    expect(source).toMatch(/\.error\s*\{[^}]*color: var\(--c-danger\)/s);
  });

  it("themes shared citation, identity and empty-state controls while keeping the streaming indicator semantic", () => {
    expect(styles("../CitationBadges.vue")).toMatch(/\.citation-badges__count\s*\{[^}]*color: var\(--c-on-brand\)/s);
    expect(styles("../WorkspaceIdentityActions.vue")).toContain("color: var(--c-brand-link)");
    expect(styles("../business/AnalyticsEmptyState.vue")).toMatch(/\.empty-state__mark\s*\{[^}]*color: var\(--c-on-brand\)/s);
    expect(styles("../StreamingOutputToggle.vue")).toMatch(/\.dot\.on\s*\{[^}]*background: var\(--c-success\)/s);
  });
});
