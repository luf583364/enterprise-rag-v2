import type { KnowledgeBaseDocumentCatalog, KnowledgeBasePublishReadiness } from "@/types/knowledgeBasePublishing";
import type { AdminFile } from "@/types/admin";

export const KNOWLEDGE_TABLE_PAGE_SIZE = 10;

export type KnowledgeSpaceRetrievalStatus = "loading" | "active" | "active_pending" | "pending" | "unpublished" | "unknown";

// Publication metadata does not establish an actor's query permission or current index health.
export function knowledgePublicationState(
  readiness: Pick<KnowledgeBasePublishReadiness, "kb_id" | "status" | "expected_active_release_id" | "candidate_content_version_id">,
  catalog: Pick<KnowledgeBaseDocumentCatalog, "kb_id" | "active_release_id" | "content_version_id">,
): KnowledgeSpaceRetrievalStatus {
  if (readiness.kb_id !== catalog.kb_id || readiness.expected_active_release_id !== catalog.active_release_id ||
    readiness.candidate_content_version_id !== catalog.content_version_id) return "unknown";
  if (catalog.active_release_id) return readiness.status === "up_to_date" ? "active" : "active_pending";
  if (readiness.status === "up_to_date") return "unknown";
  return readiness.status === "ready" || readiness.status === "profile_required" ? "pending" : "unpublished";
}

export function releaseDocumentState(file: Pick<AdminFile, "source" | "status" | "enabled">): string | null {
  if (file.source !== "release") return null;
  if (file.status === "pending_activation") return file.enabled ? "待发布 · 候选启用" : "待发布 · 候选停用";
  if (file.status === "ready") return file.enabled ? "已发布 · 启用" : "已发布 · 停用";
  return null;
}

export interface KnowledgeBoundItem {
  kbId: string;
}

export interface KnowledgeBoundJob {
  kb_id: string;
}

export function itemsForKnowledgeBase<T extends KnowledgeBoundItem>(
  items: readonly T[],
  kbId: string | null,
): T[] {
  if (!kbId) return [];
  return items.filter((item) => item.kbId === kbId);
}

export function jobsForKnowledgeBase<T extends KnowledgeBoundJob>(
  jobs: readonly T[],
  kbId: string | null,
): T[] {
  if (!kbId) return [];
  return jobs.filter((job) => job.kb_id === kbId);
}

export function pageCount(totalItems: number, pageSize = KNOWLEDGE_TABLE_PAGE_SIZE): number {
  return Math.max(1, Math.ceil(Math.max(0, totalItems) / pageSize));
}

export function clampPage(
  requestedPage: number,
  totalItems: number,
  pageSize = KNOWLEDGE_TABLE_PAGE_SIZE,
): number {
  return Math.min(Math.max(1, Math.trunc(requestedPage) || 1), pageCount(totalItems, pageSize));
}

export function pageItems<T>(
  items: readonly T[],
  requestedPage: number,
  pageSize = KNOWLEDGE_TABLE_PAGE_SIZE,
): T[] {
  const page = clampPage(requestedPage, items.length, pageSize);
  const start = (page - 1) * pageSize;
  return items.slice(start, start + pageSize);
}
