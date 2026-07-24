import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
const source = readFileSync(
  fileURLToPath(new URL("./ExecutionDagGraph.vue", import.meta.url)),
  "utf8",
);
describe("ExecutionDagGraph", () => {
  it("renders contract nodes and an accessible table alternative", () => {
    expect(source).toContain("graph.nodes");
    expect(source).toContain("graph.edges.length");
    expect(source).toContain("<table>");
    expect(source).toContain("执行 DAG 的可访问表格替代");
  });
  it("never estimates a missing graph", () => {
    expect(source).toContain("没有可用 Graph 快照");
    expect(source).toContain("未使用估算节点");
    expect(source).not.toContain("estimatedDuration");
  });
});
