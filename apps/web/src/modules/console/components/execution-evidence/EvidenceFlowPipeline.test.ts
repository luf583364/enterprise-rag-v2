import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
const source = readFileSync(
  fileURLToPath(new URL("./EvidenceFlowPipeline.vue", import.meta.url)),
  "utf8",
);
describe("EvidenceFlowPipeline", () => {
  it("uses only backend governance counts and marks partial results", () => {
    for (const field of [
      "accepted_count",
      "rejected_count",
      "deduplicated_count",
      "conflict_count",
      "covered_requirement_count",
      "limited_requirement_count",
      "sufficiency_outcome",
      "delta_attempts",
    ]) {
      expect(source).toContain(field);
    }
    expect(source).toContain("部分结果");
    expect(source).not.toContain("Math.random");
  });
});
