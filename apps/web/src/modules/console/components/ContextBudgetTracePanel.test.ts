import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./ContextBudgetTracePanel.vue", import.meta.url)),
  "utf8",
);

describe("ContextBudgetTracePanel", () => {
  it("shows rollout choice, four budgets, drops, and safe reason codes", () => {
    expect(source).toContain("上下文预算与切换");
    expect(source).toContain("context_selected_assembly");
    expect(source).toContain("context_rollout_mode");
    expect(source).toContain("context_quality_gate_passed");
    expect(source).toContain("context_rollout_fallback");
    expect(source).toContain('label: "Query"');
    expect(source).toContain('label: "Memory"');
    expect(source).toContain('label: "Evidence"');
    expect(source).toContain('label: "Output"');
    expect(source).toContain("context_memory_dropped_blocks");
    expect(source).toContain("context_evidence_dropped_blocks");
    expect(source).toContain("context_rollout_reason_codes");
    expect(source).toContain("context_memory_drop_reason_codes");
    expect(source).toContain("context_evidence_drop_reason_codes");
    expect(source).not.toContain("不展示原始上下文");
  });
});
