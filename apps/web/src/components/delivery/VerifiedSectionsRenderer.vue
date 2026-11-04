<script setup lang="ts">
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import type { VerifiedSectionEvent } from "@shared/events";
import type { KeyFindingsBlockV1 } from "@shared/answer-view-model";
import type { SourceCitation } from "@/utils/citationSources";

defineProps<{ sections: VerifiedSectionEvent[] }>();
const emit = defineEmits<{ openSource: [citation: SourceCitation] }>();
function block(event: VerifiedSectionEvent): KeyFindingsBlockV1 {
  const { section } = event;
  return {
    kind: "key_findings", block_id: section.section_id, order: 0, visibility: "primary",
    binding: { claim_ids: [section.finding.claim_id], calculation_ids: [], data_view_ids: [], comparison_matrix_ids: [],
      evidence_ids: section.finding.evidence_ids, limitation_ids: [] },
    citation_ids: section.finding.citation_ids, items: [section.finding],
  };
}
</script>

<template>
  <section aria-label="已核验内容" class="verified-sections">
    <DeliveryNarrativeBlock v-for="(event, index) in sections" :key="event.section.section_id"
      :block="block(event)" :citations="event.section.citations" document-mode
      :finding-start="index + 1" :continuation="index > 0" @open-source="emit('openSource', $event)" />
  </section>
</template>
