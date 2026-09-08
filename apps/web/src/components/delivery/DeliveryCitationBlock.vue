<script setup lang="ts">
import { computed } from "vue";

import type {
  AnswerBlockV1,
  CitationItemV2,
  CitationsBlockV1,
  EvidenceSafeCitationV2,
} from "@shared/answer-view-model";

type AnswerViewCitation = CitationItemV2 | EvidenceSafeCitationV2;

const analyticsSourceLabel: Record<EvidenceSafeCitationV2["source_label_key"], string> = {
  sales_order_analytics: "销售订单数据",
  sales_order_item_analytics: "销售商品明细数据",
  logistics_shipment_analytics: "物流运单数据",
  order_shipment_bridge_analytics: "订单与运单关联数据",
};

const governedSourceLabel: Record<CitationItemV2["source_type"], string> = {
  table_fact: "结构化知识数据",
  chunk: "知识库文档",
  db_row: "业务数据",
  analytics_snapshot: "已验证分析数据",
  temporary_attachment: "上传附件",
};

const props = defineProps<{
  block: AnswerBlockV1;
  citations?: AnswerViewCitation[];
  documentMode?: boolean;
}>();
const citationBlock = computed(() =>
  props.block.kind === "citations" ? (props.block as CitationsBlockV1) : null,
);
const visibleCitations = computed(() => {
  const ids = new Set(props.block.citation_ids);
  return (props.citations ?? []).filter((citation) => !ids.size || ids.has(citation.citation_id));
});

function sourceLabel(citation: AnswerViewCitation): string {
  if ("file_name" in citation && citation.file_name) {
    return `${citation.file_name}${citation.page ? ` · p.${citation.page}` : ""}`;
  }
  if ("source_label_key" in citation) {
    return analyticsSourceLabel[citation.source_label_key] ?? "受治理分析数据";
  }
  if ("table_id" in citation && citation.table_id) return "结构化业务数据";
  return governedSourceLabel[citation.source_type] ?? "受治理业务数据";
}

function citationPreview(citation: AnswerViewCitation): string | null {
  return "preview_text" in citation ? (citation.preview_text ?? null) : null;
}
</script>

<template>
  <section v-if="citationBlock" class="citation-block" :aria-labelledby="`${block.block_id}-title`">
    <header>
      <h2 :id="`${block.block_id}-title`">{{ block.label || "引用来源" }}</h2>
      <span v-if="!documentMode">{{ visibleCitations.length }} 条</span>
    </header>
    <ol v-if="citationBlock.display === 'numbered_list'" class="citation-list">
      <li v-for="citation in visibleCitations" :key="citation.citation_id">
        <strong>{{ sourceLabel(citation) }}</strong>
        <p v-if="citationPreview(citation)">{{ citationPreview(citation) }}</p>
      </li>
    </ol>
    <div v-else class="citation-capsules">
      <button
        v-for="citation in visibleCitations"
        :key="citation.citation_id"
        type="button"
        :title="citationPreview(citation) || sourceLabel(citation)"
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
