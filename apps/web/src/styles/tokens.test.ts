import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("global interaction tokens", () => {
  const source = readFileSync(
    fileURLToPath(new URL("./tokens.css", import.meta.url)),
    "utf8",
  );

  it("keeps feedback subtle, keyboard-visible, and motion-safe", () => {
    expect(source).toContain("--motion-fast: 120ms");
    expect(source).toContain("--motion-standard: 160ms");
    expect(source).toContain("--focus-outline:");
    expect(source).toContain("button:not(:disabled):active");
    expect(source).toContain("transform: scale(0.985)");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
  });
});
