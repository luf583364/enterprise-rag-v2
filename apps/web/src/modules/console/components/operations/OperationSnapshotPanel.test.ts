import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./OperationSnapshotPanel.vue", import.meta.url)),
  "utf8",
);

describe("OperationSnapshotPanel", () => {
  it("renders only the typed payload-free snapshot projection", () => {
    expect(source).toContain("OperationSnapshotDto");
    expect(source).toContain("OperationStageRail");
    expect(source).toContain(':stages="snapshot.stages"');
    expect(source).toContain('aria-live="polite"');
    expect(source).not.toContain("QueryLogRecord");
    expect(source).not.toContain("getTraceQueries");
    expect(source).not.toContain("table_fact_hits");
  });

  it("makes partial state explicit and drops metrics outside the display allowlist", () => {
    expect(source).toContain('partial: "部分数据"');
    expect(source).toContain("metricLabels[metric.name]");
    expect(source).toContain("if (!label) return null");
    expect(source).toContain("filter(isVisibleMetric)");
    expect(source).toContain("数据可用性");
    expect(source).toContain("审计摘要");
  });
});
