<script setup lang="ts">
import { computed } from "vue";
import CitationBadges from "@/components/CitationBadges.vue";
import { citationPreview, citationSourceTitle, citationWebUrl, type SourceCitation } from "@/utils/citationSources";
import type { AnswerBlockV1, CitationsBlockV1 } from "@shared/answer-view-model";
import { selectBlockCitations } from "./citationPresentation";

const props = defineProps<{
  block: AnswerBlockV1;
  citations?: SourceCitation[];
  documentMode?: boolean;
  compact?: boolean;
  dataAsOf?: string | null;
  periodLabel?: string | null;
  metricLabels?: string[];
}>();
const emit = defineEmits<{ openSource: [citation: SourceCitation] }>();
const citationBlock = computed(() => props.block.kind === "citations" ? props.block as CitationsBlockV1 : null);
const visibleCitations = computed(() => selectBlockCitations(props.citations ?? [], props.block.citation_ids));
const numbered = computed(() => citationBlock.value?.display === "numbered_list" && !props.compact);
function sourceLabel(citation: SourceCitation): string {
  const page = "page" in citation && citation.page ? ` · p.${citation.page}` : "";
  return citationSourceTitle(citation) + page;
}
</script>

<template>
  <section v-if="citationBlock && visibleCitations.length" class="citation-block" :aria-label="block.label || '引用来源'">
    <template v-if="numbered">
      <h2 :id="`${block.block_id}-title`">{{ block.label || "引用来源" }}</h2>
      <ol class="citation-list">
        <li v-for="citation in visibleCitations" :key="citation.citation_id">
          <strong>{{ sourceLabel(citation) }}</strong>
          <p v-if="citationPreview(citation)">{{ citationPreview(citation) }}</p>
          <a v-if="citationWebUrl(citation)" :href="citationWebUrl(citation) ?? undefined" target="_blank" rel="noopener noreferrer">打开网页</a>
        </li>
      </ol>
    </template>
    <CitationBadges
      v-else :citations="visibleCitations" :data-as-of="dataAsOf" :period-label="periodLabel"
      :metric-labels="metricLabels" @open-source="emit('openSource', $event)"
    />
  </section>
</template>

<style scoped>
.citation-block { min-width: 0; }
.citation-block h2 { margin: 0; font-size: var(--text-body); }
.citation-list { display: grid; gap: 10px; margin: 10px 0 0; padding-left: 22px; }
.citation-list strong { overflow-wrap: anywhere; }
.citation-list p { margin: 4px 0 0; color: var(--c-text-sub); line-height: 1.6; }
.citation-list a { color: var(--c-brand-link); font-size: var(--text-caption); }
</style>
