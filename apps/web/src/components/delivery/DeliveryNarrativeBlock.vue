<script setup lang="ts">
import { computed } from "vue";

import type {
  AnswerBlockV1,
  KeyFindingsBlockV1,
  LimitationsBlockV1,
  RefusalBlockV1,
  SummaryBlockV1,
} from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1 }>();

const summary = computed(() =>
  props.block.kind === "summary" ? (props.block as SummaryBlockV1) : null,
);
const findings = computed(() =>
  props.block.kind === "key_findings" ? (props.block as KeyFindingsBlockV1) : null,
);
const limitations = computed(() =>
  props.block.kind === "limitations" ? (props.block as LimitationsBlockV1) : null,
);
const refusal = computed(() =>
  props.block.kind === "refusal" ? (props.block as RefusalBlockV1) : null,
);

const findingKindLabel = {
  fact: "事实",
  calculation: "计算",
  comparison: "对比",
  inference: "推断",
  recommendation: "建议",
} as const;

const limitationLabel = {
  info: "说明",
  warning: "请注意",
  blocking: "当前限制",
} as const;

const limitationMessageByCode: Record<string, string> = {
  SOURCE_CURRENCY_UNCONFIRMED: "金额单位尚未确认。",
  PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE:
    "基准月份数值为零，因此本次只展示绝对变化，不展示变化率。",
  INVALID_DATE_SENTINEL:
    "部分源日期为无效占位值，已从月份汇总和时长计算中排除。",
  ORDER_HEADER_CONFLICT:
    "部分订单头信息存在冲突，相关订单未计入正式金额汇总。",
  SHIPMENT_CONFLICT:
    "部分运单核心信息存在冲突，相关运单未计入正式物流汇总。",
};

function limitationMessage(item: LimitationsBlockV1["items"][number]): string {
  const approved = limitationMessageByCode[item.code];
  if (approved) return approved;
  if (item.message !== item.code && !/^[A-Z][A-Z0-9_:-]+$/.test(item.message)) {
    return item.message;
  }
  return "当前结果存在数据口径或证据范围限制，请结合页面说明审慎使用。";
}
</script>

<template>
  <section
    class="narrative-block"
    :class="{
      'is-limitation': limitations,
      'is-refusal': refusal,
    }"
    :aria-labelledby="`${block.block_id}-title`"
  >
    <template v-if="summary">
      <p class="eyebrow">摘要</p>
      <h2 v-if="summary.headline" :id="`${block.block_id}-title`">{{ summary.headline }}</h2>
      <h2 v-else :id="`${block.block_id}-title`" class="sr-only">摘要</h2>
      <p class="summary-copy">{{ summary.body }}</p>
    </template>

    <template v-else-if="findings">
      <header>
        <div>
          <p class="eyebrow">核心发现</p>
          <h2 :id="`${block.block_id}-title`">{{ block.label || "已验证结论" }}</h2>
        </div>
        <span>{{ findings.items.length }} 项</span>
      </header>
      <ol class="finding-list">
        <li v-for="item in findings.items" :key="item.finding_id">
          <span>{{ findingKindLabel[item.statement_kind] }}</span>
          <p>{{ item.text }}</p>
        </li>
      </ol>
    </template>

    <template v-else-if="limitations">
      <header>
        <div>
          <p class="eyebrow">证据限制</p>
          <h2 :id="`${block.block_id}-title`">{{ block.label || "阅读前请注意" }}</h2>
        </div>
        <span>{{ limitations.items.length }} 项</span>
      </header>
      <ul class="limitation-list">
        <li
          v-for="item in limitations.items"
          :key="item.limitation_id"
          :class="`severity-${item.severity}`"
        >
          <strong>{{ limitationLabel[item.severity] }}</strong>
          <p>{{ limitationMessage(item) }}</p>
        </li>
      </ul>
    </template>

    <template v-else-if="refusal">
      <p class="eyebrow">无法交付</p>
      <h2 :id="`${block.block_id}-title`">{{ refusal.title }}</h2>
      <p class="summary-copy">{{ refusal.message }}</p>
      <ul v-if="refusal.suggested_actions.length" class="suggestion-list">
        <li v-for="action in refusal.suggested_actions" :key="action">{{ action }}</li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.narrative-block {
  min-width: 0;
  padding: 0 0 20px;
}

.narrative-block + .narrative-block {
  margin-top: 18px;
  padding-top: 18px;
  border-top: 1px solid var(--c-border);
}

.narrative-block.is-limitation {
  margin-top: 18px;
  border-color: color-mix(in srgb, var(--c-warning) 28%, transparent);
  border-width: 1px;
  border-style: solid;
  border-radius: 10px;
  background: var(--c-warning-soft);
  padding: 18px;
}

.narrative-block.is-refusal {
  border: 1px solid color-mix(in srgb, var(--c-danger) 24%, transparent);
  border-radius: 10px;
  background: var(--c-danger-soft);
  padding: 18px;
}

header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

header > span {
  color: var(--c-text-muted);
  font-size: 12px;
}

.eyebrow {
  margin: 0 0 5px;
  color: var(--c-brand);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

h2 {
  margin: 0 0 12px;
  border-bottom: 1px solid var(--c-border);
  border-left: 3px solid var(--c-brand);
  padding: 0 0 9px 10px;
  color: var(--c-text);
  font-size: clamp(17px, 1.6vw, 21px);
  line-height: 1.35;
}

.narrative-block > .eyebrow + h2,
.narrative-block header h2 {
  margin-bottom: 0;
}

.summary-copy {
  margin: 12px 0 0;
  color: var(--c-text);
  font-size: 14px;
  line-height: 1.8;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.finding-list,
.limitation-list,
.suggestion-list {
  display: grid;
  gap: 10px;
  margin: 16px 0 0;
  padding: 0;
  list-style: none;
}

.finding-list {
  counter-reset: finding;
}

.finding-list li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px;
  align-items: start;
}

.finding-list li > span {
  border-radius: var(--r-pill);
  background: var(--c-brand-soft);
  padding: 3px 8px;
  color: var(--c-brand-deep);
  font-size: 11px;
  font-weight: 750;
}

.finding-list p,
.limitation-list p {
  margin: 0;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.limitation-list li {
  border-left: 3px solid var(--c-info);
  padding: 4px 0 4px 12px;
}

.limitation-list .severity-warning {
  border-left-color: var(--c-warning);
}

.limitation-list .severity-blocking {
  border-left-color: var(--c-danger);
}

.limitation-list strong {
  display: block;
  margin-bottom: 3px;
  font-size: 12px;
}

.suggestion-list {
  padding-left: 20px;
  list-style: disc;
}

.suggestion-list li {
  line-height: 1.65;
}
</style>
