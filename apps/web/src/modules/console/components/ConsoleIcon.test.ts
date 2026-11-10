import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import ConsoleIcon from "./ConsoleIcon.vue";
import NavigationIcon from "@/components/ui/NavigationIcon.vue";
import { primaryNavigationGroups } from "@/navigation/registry";

describe("ConsoleIcon governance set", () => {
  const source = readFileSync(
    fileURLToPath(new URL("./ConsoleIcon.vue", import.meta.url)),
    "utf8",
  );

  it("uses distinct line icons for the governance navigation meanings", () => {
    for (const icon of [
      "server",
      "library",
      "book-open-text",
      "list-tree",
      "badge-check",
      "scan-search",
      "shield-check",
      "sliders-horizontal",
      "file-down",
    ]) {
      expect(source).toMatch(new RegExp(`(?:${icon}|\\"${icon}\\"):`));
    }
    expect(source).toContain(':stroke-width="1.8"');
  });

  it("uses different rendered glyphs for primary and secondary navigation", async () => {
    const primary = primaryNavigationGroups.flatMap(group => group.items);
    const glyph = (html: string) => {
      const name = html.match(/\blucide-[a-z0-9-]+-icon\b/)?.[0];
      expect(name).toBeTruthy();
      return name!;
    };
    const primaryGlyphs = new Set(await Promise.all(primary.map(async item => glyph(
      await renderToString(createSSRApp(NavigationIcon, { icon: item.icon, active: false, playing: false })),
    ))));
    const secondary = primary.flatMap(item => item.children ?? []);
    const secondaryGlyphs = await Promise.all(secondary.map(async item => {
      const name = glyph(await renderToString(createSSRApp(ConsoleIcon, { name: item.icon })));
      expect(primaryGlyphs.has(name), item.label).toBe(false);
      return name;
    }));
    expect(secondaryGlyphs.length).toBeGreaterThan(0);
    expect(new Set(secondaryGlyphs).size).toBe(secondary.length);
  });
});
