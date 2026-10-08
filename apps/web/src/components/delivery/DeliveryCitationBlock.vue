<script setup lang="ts">
import { computed } from "vue";
import {
  citationPreview,
  citationSourceTitle,
  citationWebUrl,
  groupCitationSources,
} from "@/utils/citationSources";

import type {
  AnswerBlockV1,
  CitationItemV2,
  CitationsBlockV1,
  EvidenceSafeCitationV2,
} from "@shared/answer-view-model";

type AnswerViewCitation = CitationItemV2 | EvidenceSafeCitationV2;

const props = defineProps<{
  block: AnswerBlockV1;
  citations?: AnswerViewCitation[];
  documentMode?: boolean;
}>();
const emit = defineEmits<{ openSource: [citation: AnswerViewCitation] }>();
const citationBlock = computed(() =>
  props.block.kind === "citations" ? (props.block as CitationsBlockV1) : null,
);
const visibleCitations = computed(() => {
  const ids = new Set(props.block.citation_ids);
  return (props.citations ?? []).filter((citation) => !ids.size || ids.has(citation.citation_id));
});
const sourceGroups = computed(() => groupCitationSources(visibleCitations.value));

function sourceLabel(citation: AnswerViewCitation): string {
  const page = "page" in citation && citation.page ? ` · p.${citation.page}` : "";
  return citationSourceTitle(citation) + page;
}
</script>

<template>
  <section v-if="citationBlock" class="citation-block" :aria-labelledby="`${block.block_id}-title`">
    <header>
      <h2 :id="`${block.block_id}-title`">{{ block.label || "引用来源" }}</h2>
      <span v-if="!documentMode">{{ sourceGroups.length }} 个来源 · {{ visibleCitations.length }} 条引用</span>
    </header>
    <ol v-if="citationBlock.display === 'numbered_list'" class="citation-list">
      <li v-for="citation in visibleCitations" :key="citation.citation_id">
        <strong>{{ sourceLabel(citation) }}</strong>
        <p v-if="citationPreview(citation)">{{ citationPreview(citation) }}</p>
        <a
          v-if="citationWebUrl(citation)"
          :href="citationWebUrl(citation) ?? undefined"
          target="_blank"
          rel="noopener noreferrer"
        >打开网页</a>
      </li>
    </ol>
    <div v-else class="citation-capsules">
      <template v-for="group in sourceGroups" :key="group.key">
        <article v-if="group.items[0].source_type === 'public_web'" class="web-citation">
          <strong>{{ group.title }}</strong>
          <p v-if="citationPreview(group.items[0])">{{ citationPreview(group.items[0]) }}</p>
          <a
            v-if="citationWebUrl(group.items[0])"
            :href="citationWebUrl(group.items[0]) ?? undefined"
            target="_blank"
            rel="noopener noreferrer"
          >打开网页</a>
        </article>
        <button
          v-else
          type="button"
          :title="`${sourceLabel(group.items[0])} · ${group.items.length} 条引用${citationPreview(group.items[0]) ? `：${citationPreview(group.items[0])}` : ''}`"
          :aria-label="`${group.title}，查看 ${group.items.length} 条引用详情`"
          @click="emit('openSource', group.items[0])"
        >
          {{ group.title }}
        </button>
      </template>
    </div>
    <p v-if="!visibleCitations.length" class="empty-copy">该交付结果没有可展示的引用。</p>
  </section>
</template>

<style scoped>
.citation-block {
  min-width: 0;
  border-top: 1px solid var(--c-border);
  padding-top: 14px;
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

h2 {
  margin: 0;
  font-size: 14px;
}

header span,
.empty-copy {
  color: var(--c-text-muted);
  font-size: 12px;
}

.citation-capsules {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 10px;
}

.citation-capsules button {
  cursor: pointer;
  max-width: 100%;
  border: 1px solid var(--c-border-strong);
  border-radius: var(--r-pill);
  background: var(--c-surface-soft);
  padding: 6px 10px;
  color: var(--c-brand-deep);
  font-size: 11px;
  line-height: 1.35;
  overflow-wrap: anywhere;
  white-space: normal;
}

.web-citation {
  display: grid;
  gap: 4px;
  max-width: 32rem;
  border: 1px solid var(--c-border-strong);
  border-radius: 12px;
  background: var(--c-surface-soft);
  padding: 8px 10px;
}

.web-citation p {
  margin: 0;
  color: var(--c-text-sub);
  font-size: 12px;
  line-height: 1.5;
}

.web-citation a,
.citation-list a {
  color: var(--c-brand-link);
  font-size: 12px;
  font-weight: 750;
}

.citation-capsules button:hover {
  background: var(--c-brand-soft);
  border-color: var(--c-brand);
}
.citation-capsules button:focus-visible {
  outline: 2px solid var(--c-brand);
  outline-offset: 3px;
}

.citation-list {
  display: grid;
  gap: 10px;
  margin: 10px 0 0;
  padding-left: 22px;
}

.citation-list strong {
  overflow-wrap: anywhere;
}

.citation-list p {
  margin: 4px 0 0;
  color: var(--c-text-sub);
  line-height: 1.6;
}
</style>
