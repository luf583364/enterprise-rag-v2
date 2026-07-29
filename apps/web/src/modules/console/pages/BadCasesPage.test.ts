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
    expect(source).toContain('statusFilter.value === "all"');
    expect(source).toContain('categoryFilter.value === "all"');
  });

  it("paginates queue records and automatic candidates in independent five-item pages", () => {
    expect(source).toContain("const CASE_PAGE_SIZE = 5");
    expect(source).toContain("const queuePage = ref(1)");
    expect(source).toContain("const candidatePage = ref(1)");
    expect(source).toContain("visibleRecords.value.slice(start, start + CASE_PAGE_SIZE)");
    expect(source).toContain("candidates.value.slice(start, start + CASE_PAGE_SIZE)");
    expect(source).toContain('v-for="record in paginatedRecords"');
    expect(source).toContain('v-for="item in paginatedCandidates"');
    expect(source).toContain('aria-label="问题队列分页"');
    expect(source).toContain('aria-label="自动候选分页"');
  });

  it("resets queue pagination after filters change and selects the first visible case", () => {
    expect(source).toContain("watch([statusFilter, categoryFilter]");
    expect(source).toContain("queuePage.value = 1");
    expect(source).toContain("selectedCaseId.value = paginatedRecords.value[0]?.case_id ?? null");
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
