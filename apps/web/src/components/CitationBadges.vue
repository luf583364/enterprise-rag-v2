<script setup lang="ts">
import { computed } from "vue";

import type { CitationItem } from "@/types/events";

const props = defineProps<{
  citations: CitationItem[];
}>();

const emit = defineEmits<{
  openSource: [citation: CitationItem];
  previewSource: [citation: CitationItem | null];
}>();

const MAX_VISIBLE_PAGES = 4;

interface CitationSourceGroup {
  key: string;
  title: string;
  count: number;
  first: CitationItem;
  pages: number[];
  pagesLabel: string;
  pagesTitle: string;
}

const sourceGroups = computed<CitationSourceGroup[]>(() => {
  const groups = new Map<string, { key: string; title: string; count: number; first: CitationItem; pages: number[] }>();
  for (const item of props.citations) {
    const key = sourceKey(item);
    const existing = groups.get(key);
    if (existing) {
      existing.count += 1;
      addPage(existing.pages, item.page);
      continue;
    }
    const pages: number[] = [];
    addPage(pages, item.page);
    groups.set(key, { key, title: sourceTitle(item), count: 1, first: item, pages });
  }
  return [...groups.values()].map((group) => ({
    ...group,
    pagesLabel: formatPages(group.pages, MAX_VISIBLE_PAGES),
    pagesTitle: group.pages.map((page) => `p.${page}`).join(" / "),
  }));
});

function addPage(pages: number[], page?: number | null): void {
  if (page && !pages.includes(page)) {
    pages.push(page);
  }
}

function formatPages(pages: number[], limit: number): string {
  if (!pages.length) {
    return "";
  }
  const visible = pages
    .slice(0, limit)
    .map((page) => `p.${page}`)
    .join(" / ");
  const remaining = pages.length - limit;
  return remaining > 0 ? `${visible} 等${pages.length}页` : visible;
}

function sourceKey(item: CitationItem): string {
  return item.file_name || item.table_id || item.file_id || item.source_type || item.citation_id;
}

function sourceTitle(item: CitationItem): string {
  if (item.file_name) {
    return item.file_name;
  }
  if (item.table_id) {
    return `表格 ${item.table_id}`;
  }
  if (item.source_type === "table_fact") {
    return "表格事实";
  }
  if (item.file_id) {
    return `文档 ${item.file_id.slice(0, 8)}...`;
  }
  return item.source_type || item.citation_id;
}

</script>

<template>
  <div v-if="sourceGroups.length" class="citation-badges" aria-label="引用来源">
    <span class="citation-badges__count">{{ citations.length }} 条引用</span>
    <button
      v-for="group in sourceGroups"
      :key="group.key"
      type="button"
      class="citation-badges__item"
      :title="group.pagesTitle ? `${group.title} · ${group.pagesTitle}` : group.title"
      @click="emit('openSource', group.first)"
      @mouseenter="emit('previewSource', group.first)"
      @mouseleave="emit('previewSource', null)"
      @focus="emit('previewSource', group.first)"
      @blur="emit('previewSource', null)"
    >
      <span>{{ group.title }}</span>
      <small v-if="group.pagesLabel">{{ group.pagesLabel }}</small>
      <strong>{{ group.count }}</strong>
    </button>
  </div>
</template>

<style scoped>
.citation-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  margin-top: 0.65rem;
  animation: citation-reveal 150ms ease-out 110ms both;
}

.citation-badges__count,
.citation-badges__item {
  display: inline-flex;
  align-items: center;
  min-height: 1.5rem;
  border: 1px solid #dedbd2;
  border-radius: 8px;
  background: #fbfaf6;
  color: #555951;
  padding: 0 0.55rem;
  font-size: 0.74rem;
  line-height: 1;
}

.citation-badges__count {
  border-color: #2f6d55;
  background: #2f6d55;
  color: #ffffff;
}

.citation-badges__item {
  max-width: min(100%, 17rem);
  gap: 0.38rem;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, color 0.16s ease;
}

.citation-badges__item:hover {
  border-color: rgba(47, 109, 85, 0.36);
  background: #edf6f1;
  color: #2f6d55;
}

.citation-badges__item span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.citation-badges__item small {
  flex: none;
  max-width: 8.5rem;
  overflow: hidden;
  color: #8b887d;
  font-size: 0.68rem;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.citation-badges__item strong {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  min-width: 1.1rem;
  height: 1.1rem;
  border-radius: 999px;
  background: #e5eee7;
  color: #2f6d55;
  font-size: 0.68rem;
}

@keyframes citation-reveal {
  from {
    opacity: 0;
    transform: translateY(3px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

@media (prefers-reduced-motion: reduce) {
  .citation-badges {
    animation: none;
  }
}
</style>
