import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./ComparisonRequestList.vue", import.meta.url)),
  "utf8",
);

describe("ComparisonRequestList", () => {
  it("gives long request identifiers their own wrapping row", () => {
    expect(source).toContain('class="request-id"');
    expect(source).toMatch(/\.request-id\s*\{[^}]*overflow-wrap:\s*anywhere/s);
    expect(source).toMatch(/\.request-id\s*\{[^}]*white-space:\s*normal/s);
    expect(source).not.toMatch(/\.row strong,[\s\S]*white-space:\s*nowrap/);
  });

  it("keeps status and metadata in explicit non-overlapping sections", () => {
    expect(source).toContain('class="verdict"');
    expect(source).toContain('class="request-identity"');
    expect(source).toContain('class="record-meta"');
    for (const label of ["请求 ID", "时间", "能力", "延迟差"]) {
      expect(source).toContain(label);
    }
    expect(source).toMatch(/\.row\s*\{[^}]*flex-direction:\s*column/s);
  });
});
