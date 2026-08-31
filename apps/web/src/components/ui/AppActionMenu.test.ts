import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./AppActionMenu.vue", import.meta.url)), "utf8");

describe("AppActionMenu", () => {
  it("uses an accessible menu and keeps disabled reasons visible", () => {
    expect(source).toContain('aria-haspopup="menu"');
    expect(source).toContain('role="menuitem"');
    expect(source).toContain(':disabled="item.disabled"');
    expect(source).toContain("item.reason");
    expect(source).toContain('emit("select", item.id)');
  });
});
