<script setup lang="ts">
import type { CitationItem } from "@/types/events";

defineProps<{
  citations: CitationItem[];
}>();
</script>

<template>
  <div v-if="citations.length" class="citation-badges" aria-label="citations">
    <span class="citation-badges__count">{{ citations.length }}</span>
    <span
      v-for="item in citations"
      :key="item.citation_id"
      class="citation-badges__item"
      :title="item.preview_text || item.citation_id"
    >
      {{ item.source_type }}<template v-if="item.page"> p.{{ item.page }}</template>
    </span>
  </div>
</template>

<style scoped>
.citation-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 0.35rem;
  margin-top: 0.65rem;
}

.citation-badges__count,
.citation-badges__item {
  display: inline-flex;
  align-items: center;
  min-height: 1.5rem;
  border: 1px solid #c9d2df;
  border-radius: 999px;
  background: #f7f9fb;
  color: #385f71;
  padding: 0 0.55rem;
  font-size: 0.74rem;
  line-height: 1;
}

.citation-badges__count {
  border-color: #385f71;
  background: #385f71;
  color: #ffffff;
}
</style>
