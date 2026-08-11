import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const indexPath = fileURLToPath(new URL("../index.html", import.meta.url));
const faviconPath = fileURLToPath(new URL("../public/favicon.svg", import.meta.url));

describe("application favicon", () => {
  it("declares a real static favicon matching the existing DHE brand mark", () => {
    const index = readFileSync(indexPath, "utf8");

    expect(index).toContain('rel="icon"');
    expect(index).toContain('href="/favicon.svg"');
    expect(existsSync(faviconPath)).toBe(true);
    expect(readFileSync(faviconPath, "utf8")).toContain("DHE");
  });
});
