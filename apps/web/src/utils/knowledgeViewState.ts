export const KNOWLEDGE_TABLE_PAGE_SIZE = 10;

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
