<script setup lang="ts">
import { computed } from "vue";

import type { CitationItem } from "@/types/events";
import {
  citationPreview,
  citationSourceKey,
  citationSourceTitle,
  citationWebUrl,
} from "@/utils/citationSources";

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
  preview: string;
  url: string | null;
}

const sourceGroups = computed<CitationSourceGroup[]>(() => {
  const groups = new Map<string, { key: string; title: string; count: number; first: CitationItem; pages: number[] }>();
  for (const item of props.citations) {
    const key = citationSourceKey(item);
    const existing = groups.get(key);
    if (existing) {
      existing.count += 1;
      addPage(existing.pages, item.page);
      continue;
    }
    const pages: number[] = [];
    addPage(pages, item.page);
    groups.set(key, { key, title: citationSourceTitle(item), count: 1, first: item, pages });
  }
  return [...groups.values()].map((group) => ({
    ...group,
    pagesLabel: formatPages(group.pages, MAX_VISIBLE_PAGES),
    pagesTitle: group.pages.map((page) => `p.${page}`).join(" / "),
    preview: citationPreview(group.first),
    url: citationWebUrl(group.first),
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

</script>

<template>
  <div v-if="sourceGroups.length" class="citation-badges" aria-label="引用来源">
    <span class="citation-badges__count">{{ citations.length }} 条引用</span>
    <template v-for="group in sourceGroups" :key="group.key">
      <article v-if="group.first.source_type === 'public_web'" class="citation-badges__item citation-badges__web">
        <span>{{ group.title }}</span>
        <small v-if="group.preview">{{ group.preview }}</small>
        <a v-if="group.url" :href="group.url" target="_blank" rel="noopener noreferrer">打开网页</a>
        <strong>{{ group.count }}</strong>
      </article>
      <button
        v-else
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
    </template>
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
  border: 1px solid var(--c-border);
  border-radius: 8px;
  background: var(--c-surface-soft);
  color: var(--c-text-sub);
  padding: 0 0.55rem;
  font-size: 0.74rem;
  line-height: 1;
}

.citation-badges__web {
  cursor: default;
}

.citation-badges__web small {
  max-width: 16rem;
}

.citation-badges__web a {
  flex: none;
  color: var(--c-brand-link);
  font-weight: 750;
}

.citation-badges__count {
  border-color: var(--c-brand);
  background: var(--c-brand);
  color: var(--c-on-brand);
}

.citation-badges__item {
  max-width: min(100%, 17rem);
  gap: 0.38rem;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, color 0.16s ease;
}

.citation-badges__item:hover {
  border-color: rgba(var(--c-brand-rgb), 0.36);
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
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
  color: var(--c-text-muted);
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
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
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
