import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("DialogueComposer focus treatment", () => {
  it("keeps the editor focus state restrained without an inner focus ring", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueComposer.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain(".composer-card:focus-within");
    expect(source).toContain("border-color: rgba(47, 123, 93, 0.42)");
    expect(source).toContain("textarea:focus-visible");
    expect(source).toContain("box-shadow: none");
  });
});
