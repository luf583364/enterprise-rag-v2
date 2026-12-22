<script setup lang="ts">
import { computed, watch } from "vue";
import { useStreamingText } from "@/composables/useStreamingText";
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import type { VerifiedSectionEvent } from "@shared/events";
import type { KeyFindingsBlockV1 } from "@shared/answer-view-model";
import type { SourceCitation } from "@/utils/citationSources";

const props = defineProps<{ sections: VerifiedSectionEvent[]; active?: boolean }>();
const emit = defineEmits<{ openSource: [citation: SourceCitation]; textRevealed: []; revealing: [value: boolean] }>();
// One queue for the whole reply keeps simultaneous batches in reading order.
const received = computed(() => props.sections.map(event => event.section.finding.text).join("\n"));
// Keep the visible tail alive after transport completion.
const { text, isRevealing } = useStreamingText(() => ({
  id: props.sections[0]?.request_id ?? "", content: received.value, status: "streaming",
}), () => true, true);
watch(isRevealing, value => emit("revealing", value), { immediate: true });
watch(text, () => emit("textRevealed"), { flush: "post" });

function block(event: VerifiedSectionEvent, visible: string): KeyFindingsBlockV1 {
  const { section } = event;
  return {
    kind: "key_findings", block_id: section.section_id, order: 0, visibility: "primary",
    binding: { claim_ids: [section.finding.claim_id], calculation_ids: [], data_view_ids: [], comparison_matrix_ids: [],
      evidence_ids: section.finding.evidence_ids, limitation_ids: [] },
    citation_ids: section.finding.citation_ids, items: [{ ...section.finding, text: visible }],
  };
}
const visibleSections = computed(() => {
  const visible = [];
  let remaining = text.value.length;
  for (const event of props.sections) {
    if (remaining <= 0) break;
    const finding = event.section.finding.text;
    const complete = remaining >= finding.length;
    visible.push({ event, complete, block: block(event, finding.slice(0, remaining)) });
    remaining -= finding.length + 1;
  }
  return visible;
});
</script>

<template>
  <section aria-label="已核验内容" class="verified-sections">
    <DeliveryNarrativeBlock v-for="{ event, block: visibleBlock, complete } in visibleSections" :key="event.section.section_id"
      :knowledge-answer="event.section.analysis_input_ref.artifact_id.startsWith('goal-analysis-')"
      :block="visibleBlock" :citations="complete ? event.section.citations : []" content-mode :streaming="!complete"
      @open-source="emit('openSource', $event)" />
    <p v-if="active || isRevealing" class="batch-status" role="status">
      <span aria-hidden="true" class="batch-status__dots" :class="{ 'is-waiting': !isRevealing }">
        <span v-for="dot in 3" :key="dot"></span>
      </span>
      {{ isRevealing ? "正在继续回答…" : "还在处理中，请稍等…" }}
    </p>
  </section>
</template>

<style scoped>
.batch-status {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 12px 0 0;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}
.batch-status__dots { display: inline-flex; gap: 3px; }
.batch-status__dots > span {
  width: 4px;
  height: 4px;
  border-radius: 50%;
  background: currentColor;
  opacity: .65;
}
@media (prefers-reduced-motion: no-preference) {
  .batch-status__dots.is-waiting > span { animation: batch-pulse 1.4s ease-in-out infinite; }
  .batch-status__dots.is-waiting > span:nth-child(2) { animation-delay: .18s; }
  .batch-status__dots.is-waiting > span:nth-child(3) { animation-delay: .36s; }
}
@keyframes batch-pulse { 0%, 70%, 100% { opacity: .35; } 35% { opacity: 1; } }
</style>
