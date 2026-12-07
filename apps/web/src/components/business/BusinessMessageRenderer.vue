<script setup lang="ts">
import { computed } from "vue";
import { Database } from "@lucide/vue";

import DynamicResultTable from "@/components/DynamicResultTable.vue";
import AnalysisMessageCard from "@/components/business/AnalysisMessageCard.vue";
import AnalyticsClarification from "@/components/business/AnalyticsClarification.vue";
import BusinessStatusCard from "@/components/business/BusinessStatusCard.vue";
import type { BusinessMessagePayload } from "@shared/business";

const props = defineProps<{ payload: BusinessMessagePayload; reportMode?: boolean; reasonCodes?: string[] }>();
const emit = defineEmits<{ prompt: [message: string] }>();

const showStatusCard = computed(() =>
  [
    "no_data",
    "capability_not_ready",
    "source_binding_not_ready",
    "permission_denied",
    "source_unavailable",
    "failed",
  ].includes(props.payload.status),
);
</script>

<template>
  <section class="business-message" :data-status="payload.status">
    <div v-if="payload.source.source_profile === 'smoke'" class="smoke-banner">
      <Database :size="15" aria-hidden="true" />
      <div>
        <strong>Smoke · 测试数据</strong>
        <p>测试数据，仅用于功能验证，不代表真实业务数据。生产销售分析数据源尚未启用。</p>
      </div>
    </div>

    <div
      v-else-if="payload.source.source_profile === 'validation_snapshot'"
      class="snapshot-banner"
    >
      <Database :size="15" aria-hidden="true" />
      <div>
        <strong>{{ payload.source.source_name ?? "LF_CESHI 真实测试表快照" }}</strong>
        <p>{{ payload.source.limitations.join("；") }}</p>
      </div>
    </div>

    <BusinessStatusCard v-if="showStatusCard" :status="payload.status" :message="payload.text"
      :reason-codes="reasonCodes" :reason-code="payload.diagnostics.error_code" />

    <AnalyticsClarification
      v-else-if="payload.analytics?.clarifications?.length"
      :message="payload.text"
      :options="payload.analytics.clarifications"
      @select="emit('prompt', $event)"
    />

    <AnalysisMessageCard
      v-else-if="payload.kind === 'analytics' && payload.analytics"
      :response="payload.analytics"
      :auto-generate-report="payload.capability === 'report_generation'"
      @prompt="emit('prompt', $event)"
    />

    <template v-else-if="payload.kind === 'lookup' && payload.lookup">
      <p v-if="payload.text" class="business-message__text">{{ payload.text }}</p>
      <DynamicResultTable
        :title="payload.lookup.table_name ?? '精确业务查询'"
        :columns="payload.lookup.columns"
        :rows="payload.lookup.rows"
        :progressive="!reportMode && (payload.lookup.presentation?.progressive_reveal ?? false)"
        :row-batch-size="payload.lookup.presentation?.row_batch_size ?? 4"
      />
      <p class="business-message__meta">
        {{ payload.lookup.rows.length }} 条结果 ·
        {{ payload.source.source_name ?? payload.source.source_profile }} 数据源
      </p>
    </template>

    <p v-else class="business-message__text">{{ payload.text }}</p>
  </section>
</template>

<style scoped>
.business-message {
  display: grid;
  gap: 12px;
  width: min(100%, 1120px);
}

.smoke-banner {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  border: 1px solid color-mix(in srgb, var(--c-warning) 18%, transparent);
  border-radius: 11px;
  background: var(--c-warning-soft);
  color: var(--c-warning);
  padding: 10px 12px;
}

.snapshot-banner {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  border: 1px solid color-mix(in srgb, var(--c-success) 22%, transparent);
  border-radius: 11px;
  background: color-mix(in srgb, var(--c-success) 9%, var(--c-surface));
  color: var(--c-success);
  padding: 10px 12px;
}

.smoke-banner strong,
.smoke-banner p,
.snapshot-banner strong,
.snapshot-banner p,
.business-message__text,
.business-message__meta {
  margin: 0;
}

.smoke-banner strong {
  font-size: var(--text-caption);
  letter-spacing: 0.03em;
}

.snapshot-banner strong {
  font-size: var(--text-caption);
  letter-spacing: 0.03em;
}

.smoke-banner p {
  margin-top: 2px;
  font-size: var(--text-caption);
  line-height: 1.55;
}

.snapshot-banner p {
  margin: 2px 0 0;
  font-size: var(--text-caption);
  line-height: 1.55;
}

.business-message__text {
  color: var(--c-text);
  line-height: 1.72;
  white-space: pre-wrap;
}

.business-message__meta {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}
</style>
