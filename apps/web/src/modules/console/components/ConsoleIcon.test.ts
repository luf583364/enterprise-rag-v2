import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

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
});
