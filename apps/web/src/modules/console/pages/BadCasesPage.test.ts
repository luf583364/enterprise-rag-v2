import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./BadCasesPage.vue", import.meta.url)), "utf8");

describe("BadCasesPage", () => {
  it("formats persisted UTC timestamps through the shared 24-hour formatter", () => {
    expect(source).toContain('import { formatDateTime24 } from "@/utils/dateTime"');
    expect(source).not.toContain('value.slice(0, 19).replace("T", " ")');
  });

  it("renders Chinese labels while preserving English backend codes", () => {
    for (const label of [
      "问题样本处理工作台",
      "路由判断",
      "授权范围",
      "检索召回",
      "证据治理与映射",
      "执行编排",
      "分析生成",
      "待复核",
      "已进入候选",
      "已驳回",
    ]) {
      expect(source).toContain(label);
    }
    for (const code of [
      'value: "routing"',
      'value: "authorization"',
      'value: "retrieval"',
      'value: "evidence_mapping"',
      'value: "execution"',
      'value: "analysis"',
      'value: "pending"',
      'value: "promoted"',
      'value: "rejected"',
    ]) {
      expect(source).toContain(code);
    }
  });

  it("filters the queue by status and backend category without mutating records", () => {
    expect(source).toContain("categoryFilter");
    expect(source).toContain("caseCategory(record)");
    expect(source).toContain("statusFilter.value === \"all\"");
    expect(source).toContain("categoryFilter.value === \"all\"");
  });

  it("keeps the queue heading separate from its filters", () => {
    expect(source).toContain('class="panel-title queue-panel-title"');
    expect(source).toContain('class="queue-heading"');
    expect(source).toContain("grid-template-columns: repeat(2, minmax(0, 1fr))");
    expect(source).toContain("white-space: nowrap");
  });

  it("keeps desktop workbench panels visually aligned while scrolling inside panels", () => {
    expect(source).toContain("--bad-case-workbench-height: max(560px, calc(100vh - 250px))");
    expect(source).toContain("align-items: stretch");
    expect(source).toContain(".workbench > .panel");
    expect(source).toContain("min-height: var(--bad-case-workbench-height)");
    expect(source).toContain("max-height: var(--bad-case-workbench-height)");
    expect(source).toContain('class="queue-tab-panel"');
    expect(source).toContain(".queue-tab-panel");
    expect(source).toContain("flex: 1");
    expect(source).toContain("min-height: 0");
  });
});
