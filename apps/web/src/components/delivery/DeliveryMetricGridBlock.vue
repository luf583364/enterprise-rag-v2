<script setup lang="ts">
import { computed } from "vue";
import { CalendarDays, ChartNoAxesColumn, CircleArrowDown, CircleArrowUp, Wallet } from "@lucide/vue";

import { businessDisplayLabel, businessDisplayValue, compactMetricValue } from "./businessDisplay";
import type { AnswerBlockV1, MetricGridBlockV1, MetricItemV1 } from "@shared/answer-view-model";

const props = withDefaults(
  defineProps<{
    block: AnswerBlockV1;
    schemaVersion?: "answer-view-model.v1" | "answer-view-model.v2";
    pendingItems?: Pick<MetricItemV1, "metric_id" | "label" | "unit">[];
    receiving?: boolean;
    interrupted?: boolean;
  }>(),
  { schemaVersion: "answer-view-model.v1", pendingItems: undefined, receiving: false, interrupted: false },
);
const metricBlock = computed(() =>
  props.block.kind === "metric_grid" ? (props.block as MetricGridBlockV1) : null,
);
const slots = computed(() => props.pendingItems ?? metricBlock.value?.items ?? []);
const items = computed(() => new Map((metricBlock.value?.items ?? []).map(item => {
  // Older V1 cards can supply the unit separately. Use one value for the
  // visible number, tooltip and clipboard without editing the saved item.
  const appendUnit = props.schemaVersion === "answer-view-model.v1" && item.unit
    && !item.formatted_value.endsWith(` ${item.unit}`);
  return [item.metric_id, appendUnit
    ? { ...item, formatted_value: `${item.formatted_value} ${item.unit}` }
    : item] as const;
})));
const monthly = computed(
  () =>
    props.schemaVersion === "answer-view-model.v2" &&
    !props.block.label?.startsWith("delivery.metrics.") &&
    slots.value.some((item) => item.metric_id.startsWith("monthly_summary.")),
);
const overviewIds = [
  "monthly_summary.mean",
  "monthly_summary.peak",
  "monthly_summary.low",
];
const overview = computed(() =>
  slots.value.filter(
    (item) =>
      !item.metric_id.startsWith("monthly_summary.") || overviewIds.includes(item.metric_id),
  ),
);
const observations = computed(() =>
  slots.value.filter(
    (item) =>
      item.metric_id.startsWith("monthly_summary.") &&
      !overviewIds.includes(item.metric_id) &&
      !/^monthly_summary\.quarter(?:_change)?\./.test(item.metric_id),
  ),
);
const overviewIcons = [Wallet, ChartNoAxesColumn, CircleArrowUp, CircleArrowDown];
const serverPrimary = computed(() => props.block.label === "delivery.metrics.primary");
const quarters = computed(() =>
  [
    ...new Set(
      slots.value.flatMap(
        (item) =>
          item.metric_id.match(/^monthly_summary\.quarter(?:_change)?\.(\d{4}-Q[1-4])$/)?.[1] ?? [],
      ),
    ),
  ].sort(),
);
function exactValue(id: string): string {
  const item = items.value.get(id);
  return item
    ? businessDisplayValue(item.formatted_value, id)
    : props.receiving && slots.value.some((slot) => slot.metric_id === id)
      ? "待接收"
      : "—";
}
function displayValue(id: string): string {
  const item = items.value.get(id);
  return item ? compactMetricValue(item) : exactValue(id);
}

const trendLabel = {
  up: "上升",
  down: "下降",
  flat: "持平",
  unknown: "无趋势",
} as const;

</script>

<template>
  <section
    v-if="metricBlock"
    class="metric-block"
    :class="{ 'metric-block--monthly': monthly || serverPrimary, 'metric-block--single': slots.length === 1 }"
    :aria-labelledby="`${block.block_id}-title`"
  >
    <header>
      <div>
        <p>关键指标</p>
        <h2 :id="`${block.block_id}-title`">
          {{ monthly ? "核心指标概览" : businessDisplayLabel(block.label, "指标概览") }}
        </h2>
      </div>
      <span v-if="receiving" role="status">正在接收 {{ metricBlock.items.length }}/{{ slots.length }}</span>
      <span v-else-if="interrupted" role="status" data-copy-keep>接收未完成</span>
      <span v-else>{{ slots.length }} 项已核验指标</span>
    </header>
    <template v-if="monthly">
      <dl class="metric-overview" aria-label="核心指标">
        <div v-for="(slot, index) in overview" :key="slot.metric_id"
          :data-metric-id="slot.metric_id" :data-copy-omit="!items.has(slot.metric_id) ? '' : undefined">
          <dt><component :is="overviewIcons[index] || CalendarDays" :size="17" aria-hidden="true" />{{ businessDisplayLabel(slot.label, "期间指标") }}</dt>
          <dd :aria-label="items.has(slot.metric_id) ? undefined : '待接收'">
            <strong :title="exactValue(slot.metric_id)" :data-copy-value="exactValue(slot.metric_id)">{{ displayValue(slot.metric_id) }}</strong>
          </dd>
        </div>
      </dl>
      <details v-if="observations.length" class="metric-statistics-group is-disclosure" aria-label="补充统计">
        <summary>变化与补充统计<span>{{ observations.length }} 项</span></summary>
        <table class="metric-statistics">
          <caption class="sr-only">已核验的月度变化与补充统计</caption>
          <tbody>
            <tr
              v-for="slot in observations"
              :key="slot.metric_id"
              :class="{ 'is-total': !slot.metric_id.startsWith('monthly_summary.') }"
              :data-metric-id="slot.metric_id"
              :data-copy-omit="!items.has(slot.metric_id) ? '' : undefined"
            >
              <th scope="row">{{ businessDisplayLabel(slot.label, "期间指标") }}</th>
              <td :aria-label="items.has(slot.metric_id) ? undefined : '待接收'">
                <strong
                  :title="exactValue(slot.metric_id)"
                  :data-copy-value="exactValue(slot.metric_id)"
                >{{ displayValue(slot.metric_id) }}</strong>
              </td>
            </tr>
          </tbody>
        </table>
      </details>
      <details
        v-if="quarters.length"
        class="metric-statistics-group is-disclosure metric-quarterly"
        aria-label="季度对照"
      >
        <summary>
          季度对照<span>{{ quarters.length }} 个季度</span>
        </summary>
        <table>
          <caption class="sr-only">
            季度合计与已核验变化率
          </caption>
          <thead>
            <tr>
              <th scope="col">季度</th>
              <th scope="col">季度合计</th>
              <th scope="col">较上个完整季度</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="quarter in quarters" :key="quarter">
              <th scope="row">{{ quarter }}</th>
              <td
                v-for="prefix in ['quarter', 'quarter_change']"
                :key="prefix"
                :data-metric-id="`monthly_summary.${prefix}.${quarter}`"
              >
                <strong
                  :aria-label="
                    receiving &&
                      !items.has(`monthly_summary.${prefix}.${quarter}`) &&
                      slots.some((slot) => slot.metric_id === `monthly_summary.${prefix}.${quarter}`)
                      ? '待接收'
                      : undefined
                  "
                  :title="exactValue(`monthly_summary.${prefix}.${quarter}`)"
                  :data-copy-value="exactValue(`monthly_summary.${prefix}.${quarter}`)"
                >{{
                  !slots.some((slot) => slot.metric_id === `monthly_summary.${prefix}.${quarter}`)
                    ? "—"
                    : displayValue(`monthly_summary.${prefix}.${quarter}`)
                }}</strong>
              </td>
            </tr>
          </tbody>
        </table>
        <p class="metric-quarterly__note">
          变化率沿用本次已核验的比较口径；未提供或不可计算时显示“—”。
        </p>
      </details>
    </template>
    <template v-else>
      <dl :class="{ 'metric-overview': serverPrimary }">
        <div
          v-for="slot in slots"
          :key="slot.metric_id"
          :data-metric-id="slot.metric_id"
          :data-copy-omit="!items.has(slot.metric_id) ? '' : undefined"
        >
          <dt>{{ businessDisplayLabel(slot.label, "受治理指标") }}</dt>
          <dd v-if="items.has(slot.metric_id)">
            <strong :title="exactValue(slot.metric_id)" :data-copy-value="exactValue(slot.metric_id)">{{ displayValue(slot.metric_id) }}</strong>
          </dd>
          <dd v-else aria-label="待接收"><strong>—</strong></dd>
          <p
            v-if="
              items.get(slot.metric_id)?.trend !== 'unknown' ||
                items.get(slot.metric_id)?.comparison_text
            "
          >
            {{
              items.get(slot.metric_id)?.trend && items.get(slot.metric_id)?.trend !== "unknown"
                ? trendLabel[items.get(slot.metric_id)!.trend]
                : ""
            }}
            <span v-if="items.get(slot.metric_id)?.comparison_text">
              · {{ items.get(slot.metric_id)?.comparison_text }}</span>
          </p>
        </div>
      </dl>
    </template>
  </section>
</template>

<style scoped>
.metric-block {
  min-width: 0;
}

header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 10px;
}

header p {
  margin: 0 0 4px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}

header h2 {
  margin: 0;
  font-size: var(--text-section);
}

header > span {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

dl {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 12px;
  margin: 0;
}

dl > div {
  min-width: 0;
  border: var(--panel-border);
  border-radius: var(--r-lg);
  background: var(--panel-bg);
  padding: 15px 16px;
  box-shadow: var(--panel-shadow-soft);
}

dt {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

dd {
  display: flex;
  align-items: baseline;
  gap: 5px;
  margin: 6px 0 0;
}

dd strong {
  font-size: 19px;
  font-variant-numeric: tabular-nums;
  line-height: 1.2;
  overflow-wrap: anywhere;
}

dd span,
dl p {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

dl p {
  margin: 7px 0 0;
}

.trend-up {
  color: var(--c-success);
}

.trend-down {
  color: var(--c-danger);
}

.metric-statistics {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}
.metric-overview {
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.metric-overview > div {
  padding: 16px 14px;
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface-soft);
  box-shadow: none;
}
.metric-overview dt {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  min-height: 40px;
  line-height: 1.6;
}
.metric-overview dt svg { flex: none; margin-top: 2px; color: var(--c-brand-link); }
.metric-overview dd { margin-top: 12px; }
.metric-overview dd strong { font-size: 20px; font-weight: var(--weight-semibold); line-height: 1.45; }
.metric-statistics th,
.metric-statistics td {
  padding: 12px 0;
  border-bottom: var(--border-width) solid var(--c-border);
  vertical-align: middle;
  line-height: 1.6;
}
.metric-statistics th {
  width: 64%;
  padding-right: 20px;
  text-align: left;
  font-weight: normal;
  color: var(--c-text-sub);
  overflow-wrap: anywhere;
}
.metric-statistics td {
  text-align: right;
  overflow-wrap: anywhere;
}
.metric-statistics strong {
  font-size: var(--text-body);
  font-weight: var(--weight-medium);
}
.metric-statistics thead th {
  padding-top: 0;
  font-size: var(--text-caption);
}
.metric-statistics thead th:last-child {
  width: auto;
  padding-right: 0;
  text-align: right;
}
.metric-statistics .is-total th {
  color: var(--c-text);
  font-weight: var(--weight-semibold);
}
.metric-statistics .is-total strong {
  font-size: 24px;
  font-weight: var(--weight-semibold);
}
.metric-statistics-group.is-disclosure {
  border-bottom: var(--border-width) solid var(--c-border);
}
.metric-statistics-group > summary {
  min-height: 44px;
  padding: 12px 0;
  cursor: pointer;
  color: var(--c-text);
  font-size: var(--text-label);
  line-height: 20px;
}
.metric-statistics-group > summary > span {
  margin-left: 10px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}
.metric-statistics-group > summary:focus-visible {
  outline: var(--focus-outline);
  outline-offset: -2px;
}
.metric-statistics-group[open] > summary {
  font-weight: var(--weight-semibold);
}
.metric-statistics-group[open] {
  padding-bottom: 12px;
}
.metric-quarterly {
  overflow-x: auto;
}
.metric-quarterly table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--text-label);
  font-variant-numeric: tabular-nums;
}
.metric-quarterly th,
.metric-quarterly td {
  padding: 12px 8px;
  text-align: right;
  border-bottom: var(--border-width) solid var(--c-border);
}
.metric-quarterly th:first-child {
  text-align: left;
  padding-left: 0;
  white-space: nowrap;
}
.metric-quarterly thead th {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  font-weight: normal;
}
.metric-quarterly tbody th {
  font-weight: normal;
}
.metric-quarterly strong {
  font-weight: var(--weight-medium);
}
.metric-quarterly__note {
  margin-top: 12px;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  line-height: 1.6;
}
</style>
