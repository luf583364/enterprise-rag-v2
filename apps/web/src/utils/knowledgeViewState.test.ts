import { describe, expect, it } from "vitest";

import {
  KNOWLEDGE_TABLE_PAGE_SIZE,
  clampPage,
  itemsForKnowledgeBase,
  jobsForKnowledgeBase,
  pageCount,
  pageItems,
  knowledgePublicationState,
  releaseDocumentState,
} from "./knowledgeViewState";

describe("knowledge view state", () => {
  it("keeps a published version distinct from pending changes and query authorization", () => {
    const catalog = { kb_id: "a", active_release_id: "release", content_version_id: "candidate" };
    const readiness = { kb_id: "a", status: "ready" as const, expected_active_release_id: "release", candidate_content_version_id: "candidate" };
    expect(knowledgePublicationState(readiness, catalog)).toBe("active_pending");
    expect(knowledgePublicationState({ ...readiness, status: "up_to_date" }, catalog)).toBe("active");
    expect(knowledgePublicationState({ ...readiness, status: "profile_required", expected_active_release_id: null }, { ...catalog, active_release_id: null })).toBe("pending");
    expect(knowledgePublicationState({ ...readiness, expected_active_release_id: "new-release" }, catalog)).toBe("unknown");
    expect(knowledgePublicationState({ ...readiness, candidate_content_version_id: "new-candidate" }, catalog)).toBe("unknown");
    expect(knowledgePublicationState({ ...readiness, kb_id: "other" }, catalog)).toBe("unknown");
  });

  it("does not present candidate enable or disable changes as current publication", () => {
    expect(releaseDocumentState({ source: "release", status: "pending_activation", enabled: true })).toBe("待发布 · 候选启用");
    expect(releaseDocumentState({ source: "release", status: "pending_activation", enabled: false })).toBe("待发布 · 候选停用");
    expect(releaseDocumentState({ source: "release", status: "ready", enabled: false })).toBe("已发布 · 停用");
    expect(releaseDocumentState({ source: "legacy", status: "ready", enabled: true })).toBeNull();
  });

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
