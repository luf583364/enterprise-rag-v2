import { describe, expect, it } from "vitest";

import {
  KNOWLEDGE_TABLE_PAGE_SIZE,
  clampPage,
  itemsForKnowledgeBase,
  jobsForKnowledgeBase,
  pageCount,
  pageItems,
} from "./knowledgeViewState";

describe("knowledge view state", () => {
  it("isolates upload items and ingestion jobs by knowledge base", () => {
    const uploads = [
      { id: "u-a", kbId: "kb-a" },
      { id: "u-b", kbId: "kb-b" },
    ];
    const jobs = [
      { job_id: "j-a", kb_id: "kb-a" },
      { job_id: "j-b", kb_id: "kb-b" },
    ];

    expect(itemsForKnowledgeBase(uploads, "kb-a")).toEqual([{ id: "u-a", kbId: "kb-a" }]);
    expect(jobsForKnowledgeBase(jobs, "kb-b")).toEqual([{ job_id: "j-b", kb_id: "kb-b" }]);
    expect(itemsForKnowledgeBase(uploads, null)).toEqual([]);
    expect(jobsForKnowledgeBase(jobs, null)).toEqual([]);
  });

  it("paginates file and task rows at ten records per page", () => {
    const rows = Array.from({ length: 23 }, (_, index) => index + 1);

    expect(KNOWLEDGE_TABLE_PAGE_SIZE).toBe(10);
    expect(pageCount(rows.length)).toBe(3);
    expect(pageItems(rows, 1)).toEqual(rows.slice(0, 10));
    expect(pageItems(rows, 2)).toEqual(rows.slice(10, 20));
    expect(pageItems(rows, 3)).toEqual(rows.slice(20, 23));
  });

  it("clamps stale pages after switching knowledge bases or deleting rows", () => {
    expect(clampPage(4, 12)).toBe(2);
    expect(clampPage(0, 0)).toBe(1);
    expect(pageItems(["only"], 9)).toEqual(["only"]);
  });
});
