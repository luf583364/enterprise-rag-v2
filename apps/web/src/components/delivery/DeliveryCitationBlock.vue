<script setup lang="ts">
import { computed } from "vue";

import type { AnswerBlockV1, CitationItemV2, CitationsBlockV1 } from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; citations?: CitationItemV2[] }>();
const citationBlock = computed(() =>
  props.block.kind === "citations" ? (props.block as CitationsBlockV1) : null,
);
const visibleCitations = computed(() => {
  const ids = new Set(props.block.citation_ids);
  return (props.citations ?? []).filter((citation) => !ids.size || ids.has(citation.citation_id));
});

function sourceLabel(citation: CitationItemV2): string {
  if (citation.file_name) {
    return `${citation.file_name}${citation.page ? ` · p.${citation.page}` : ""}`;
  }
  if (citation.table_id) return `数据表 ${citation.table_id}`;
  return `${citation.source_type} · ${citation.citation_id}`;
}
</script>

<template>
  <section
    v-if="citationBlock"
    class="citation-block"
    :aria-labelledby="`${block.block_id}-title`"
  >
    <header>
      <h2 :id="`${block.block_id}-title`">{{ block.label || "引用来源" }}</h2>
      <span>{{ visibleCitations.length }} 条</span>
    </header>
    <ol v-if="citationBlock.display === 'numbered_list'" class="citation-list">
      <li v-for="citation in visibleCitations" :key="citation.citation_id">
        <strong>{{ sourceLabel(citation) }}</strong>
        <p v-if="citation.preview_text">{{ citation.preview_text }}</p>
      </li>
    </ol>
    <div v-else class="citation-capsules">
      <button
        v-for="citation in visibleCitations"
        :key="citation.citation_id"
        type="button"
        :title="citation.preview_text || sourceLabel(citation)"
        :aria-label="`${sourceLabel(citation)}，查看引用预览`"
      >
        {{ sourceLabel(citation) }}
      </button>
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
