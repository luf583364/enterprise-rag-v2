<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ArrowDown, ArrowLeftRight, ChevronDown, Info, PackageCheck, Truck } from "@lucide/vue";
import type { EChartsCoreOption } from "echarts/core";
import type { DataQueryResponseV1, DataQueryRule } from "@shared/dataPlatform";
import type { ChartBlockV2 } from "@shared/answer-view-model";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";
import AnswerViewRenderer from "./AnswerViewRenderer.vue";
import { compactDecimal } from "./decimalDisplay";
import { businessDisplayValue } from "./businessDisplay";
import { useColorTheme } from "@/composables/useColorTheme";

const props = defineProps<{
  results: DataQueryResponseV1[]; rules: DataQueryRule[];
  startMonth: string; endMonth: string; loading: boolean; error: string;
}>();
const metrics = [
  { id: "shipment_count", label: "发货票数", unit: "票", icon: PackageCheck },
  { id: "delivery_quantity_total", label: "配送量", unit: "吨", icon: Truck },
] as const;
const { colorTheme } = useColorTheme();
const selectedMonth = ref("");
const comparisonMonth = ref("");
const detailsElement = ref<HTMLElement | null>(null);
const sourcesElement = ref<HTMLDetailsElement | null>(null);
const panels = computed(() => metrics.map(metric => {
  const response = props.results.find(result => result.rule_id === metric.id);
  const blocks = response?.answer_view.blocks ?? [];
  const total = blocks.flatMap(block => block.kind === "metric_grid" ? block.items : [])
    .find(item => item.metric_id === metric.id);
  const chart = blocks.find(block => block.kind === "chart");
  const table = blocks.find(block => block.kind === "data_table" && block.block_id === chart?.accessible_table_block_id)
    ?? blocks.find(block => block.kind === "data_table");
  const ready = props.rules.some(rule => rule.rule_id === metric.id && rule.can_execute);
  return {
    ...metric, response, total, chart, table,
    totalText: total ? businessDisplayValue(total.formatted_value, metric.id) : "",
    state: props.loading ? "正在读取数据…" : props.error ? "查询未完成，请重试"
      : !ready ? "当前没有可用的查询权限或规则" : response ? "本次结果未提供该指标" : "选择期间后查询",
    notes: response ? { ...response.answer_view, blocks: blocks.filter(block =>
      block.kind !== "metric_grid" && block.kind !== "chart" && block.kind !== "data_table") } : null,
  };
}));
const months = computed(() => [...new Set(panels.value.flatMap(panel => panel.chart?.categories ?? []))].sort());
watch(months, values => {
  if (!values.includes(selectedMonth.value)) selectedMonth.value = values.at(-1) ?? "";
}, { immediate: true });
const comparisonOptions = computed(() => months.value
  .filter(month => month !== selectedMonth.value).map(month => ({ value: month, label: month })));
watch([months, selectedMonth], ([values, selected]) => {
  if (!comparisonOptions.value.some(option => option.value === comparisonMonth.value)) {
    comparisonMonth.value = values[values.indexOf(selected) - 1] ?? comparisonOptions.value[0]?.value ?? "";
  }
}, { immediate: true });
const partial = computed(() => props.results.some(result => result.answer_view.status === "partial"));
const colors = computed(() => {
  void colorTheme.value;
  const css = getComputedStyle(document.documentElement);
  return {
    brand: css.getPropertyValue("--c-brand").trim(), info: css.getPropertyValue("--c-info").trim(),
    text: css.getPropertyValue("--c-text-sub").trim(), border: css.getPropertyValue("--c-border").trim(),
  };
});

function displayTotal(formatted: string): string {
  return formatted.replace(/^(-?\d+)(?![\d,])/, digits => digits.replace(/\B(?=(\d{3})+(?!\d))/g, ","));
}

function monthValue(chart: ChartBlockV2 | undefined, month: string): string {
  const value = chart?.series[0]?.values[chart.categories.indexOf(month)];
  return value === null || value === undefined ? "—" : displayTotal(String(value));
}

function selectChartMonth(payload: unknown): void {
  if (!payload || typeof payload !== "object" || !("name" in payload)) return;
  if (typeof payload.name === "string" && months.value.includes(payload.name)) selectedMonth.value = payload.name;
}

function swapMonths(): void {
  if (!comparisonMonth.value) return;
  [selectedMonth.value, comparisonMonth.value] = [comparisonMonth.value, selectedMonth.value];
}

function showDetails(metricId: string): void {
  const card = detailsElement.value?.querySelector<HTMLElement>(`[data-metric="${metricId}"]`);
  card?.scrollIntoView({ block: "start" });
  card?.focus({ preventScroll: true });
}

function showSources(): void {
  if (!sourcesElement.value) return;
  sourcesElement.value.open = true;
  sourcesElement.value.scrollIntoView({ block: "start" });
  sourcesElement.value.querySelector("summary")?.focus({ preventScroll: true });
}

function chartOption(chart: ChartBlockV2, index: number): EChartsCoreOption {
  const ink = index ? colors.value.info : colors.value.brand;
  return {
    animation: false, color: [ink], legend: { show: false },
    grid: { top: 24, left: 8, right: 18, bottom: 2, containLabel: true },
    tooltip: {
      trigger: "axis", confine: true, renderMode: "richText",
      formatter: (payload: unknown) => {
        const item = Array.isArray(payload) ? payload[0] : payload;
        const month = item && typeof item === "object" && "name" in item ? String(item.name) : "";
        return `${month}\n${metrics[index]!.label}  ${monthValue(chart, month)} ${metrics[index]!.unit}`;
      },
    },
    xAxis: {
      type: "category", data: months.value,
      axisLabel: { color: colors.value.text }, axisTick: { show: false },
      axisLine: { lineStyle: { color: colors.value.border } },
    },
    yAxis: {
      type: "value", min: 0,
      axisLabel: { color: colors.value.text, formatter: (value: number) => { const label = compactDecimal(String(value)); return label.value + label.scale; } },
      splitLine: { lineStyle: { color: colors.value.border, type: "dashed" } },
    },
    series: chart.series.map(series => ({
      name: metrics[index]!.label, type: index ? "line" : "bar",
      // Category alignment is presentation only; absent observations remain gaps.
      data: months.value.map(month => ({
        value: series.values[chart.categories.indexOf(month)] ?? null,
        itemStyle: {
          opacity: index || month === selectedMonth.value ? 1 : month === comparisonMonth.value ? .65 : .3,
          borderColor: ink, borderWidth: month === comparisonMonth.value ? 2 : 0,
          borderType: month === comparisonMonth.value ? "dashed" : "solid",
        },
        symbolSize: month === selectedMonth.value ? 11 : month === comparisonMonth.value ? 9 : 5,
        symbol: month === comparisonMonth.value ? "diamond" : "circle",
      })),
      barMaxWidth: 32, showSymbol: true,
      lineStyle: { width: 2 }, areaStyle: index ? { opacity: .12 } : undefined,
      itemStyle: { borderRadius: index ? undefined : [3, 3, 0, 0] },
      markLine: selectedMonth.value ? {
        silent: true, symbol: "none", label: { show: false },
        data: [
          { xAxis: selectedMonth.value, lineStyle: { color: ink, opacity: .8, type: "solid", width: 2 } },
          ...(comparisonMonth.value ? [{ xAxis: comparisonMonth.value, lineStyle: { color: ink, opacity: .65, type: "dashed" } }] : []),
        ],
      } : undefined,
    })),
  };
}
</script>

<template>
  <section class="logistics-dashboard" aria-label="物流双指标运营总览" :aria-busy="loading">
    <div class="logistics-dashboard__heading"><h2>发运规模</h2><span>{{ startMonth }} — {{ endMonth }} · 按实际出库月</span></div>
    <div class="logistics-dashboard__grid">
      <article v-for="(panel, index) in panels" :key="panel.id" class="logistics-kpi" :data-metric="panel.id" :class="{ 'logistics-kpi--primary': !index }" :aria-label="panel.label">
        <div class="logistics-kpi__label"><component :is="panel.icon" :size="19" aria-hidden="true" />{{ panel.label }}<span>期间合计</span></div>
        <strong class="logistics-kpi__value">
          <template v-if="panel.totalText.endsWith(` ${panel.unit}`)">{{ displayTotal(panel.totalText.slice(0, -2)) }} <small>{{ panel.unit }}</small></template>
          <template v-else>{{ panel.total ? displayTotal(panel.totalText) : '—' }}</template>
        </strong>
        <div class="logistics-kpi__footer">
          <span v-if="panel.total">统计期间</span>
          <p>{{ panel.total ? `${startMonth} 至 ${endMonth}` : panel.state }}</p>
        </div>
      </article>
    </div>
    <template v-if="results.length">
      <div class="logistics-status">
        <Info :size="16" aria-hidden="true" />
        <p>{{ partial ? '本次结果含数据限制，请结合口径说明使用。' : '按实际出库月份汇总；点击图表或月份按钮查看当月数据。' }}</p>
        <button type="button" @click="showSources">查看口径 <ArrowDown :size="14" aria-hidden="true" /></button>
      </div>
      <div class="logistics-analysis">
        <section class="logistics-trend" aria-label="物流月度趋势">
          <header class="logistics-section-head">
            <div><h2>发运节奏</h2><p>点击图中月份切换观察 · 两项指标独立刻度</p></div>
            <div class="logistics-chart-key" aria-live="polite">
              <span><i aria-hidden="true" />观察 {{ selectedMonth || '—' }}</span>
              <span v-if="comparisonMonth"><i class="is-comparison" aria-hidden="true" />对照 {{ comparisonMonth }}</span>
            </div>
          </header>
          <section v-for="(panel, index) in panels" :key="panel.id" class="logistics-chart" :data-metric="panel.id" :aria-label="`${panel.label}月度趋势`">
            <template v-if="panel.chart">
              <ChartPanel
                :title="`${panel.label}月度趋势`" :unit="panel.unit" :option="chartOption(panel.chart, index)" :height="195"
                :empty="!panel.chart.series.length || !panel.chart.categories.length" @chart-click="selectChartMonth"
              />
              <p class="sr-only">{{ panel.chart.accessible_summary }}</p>
            </template>
            <p v-else class="logistics-dashboard__empty">{{ panel.label }} · {{ panel.state }}</p>
          </section>
        </section>
        <aside class="logistics-focus" aria-label="月份观察">
          <header>
            <div class="logistics-focus__heading"><span class="logistics-tag">月份对照</span><button type="button" :disabled="!comparisonMonth" aria-label="交换观察与对照月份" @click="swapMonths"><ArrowLeftRight :size="15" aria-hidden="true" />交换</button></div>
            <h2 aria-live="polite">{{ selectedMonth || '暂无月份' }}</h2><p>当前观察月份 · 在下方选择月份</p>
          </header>
          <div class="logistics-compare-picker">
            <span>对照月份</span>
            <AppSelect v-model="comparisonMonth" :options="comparisonOptions" aria-label="对照月份" placeholder="没有其他月份" :disabled="!comparisonOptions.length" size="small" />
          </div>
          <div class="logistics-focus__values" aria-live="polite">
            <div v-for="panel in panels" :key="panel.id" class="logistics-month-value" :data-metric="panel.id">
              <span><component :is="panel.icon" :size="16" aria-hidden="true" />{{ panel.label }}</span>
              <div class="logistics-month-pair">
                <div><span>观察 · {{ selectedMonth || '—' }}</span><strong>{{ monthValue(panel.chart, selectedMonth) }} <small>{{ panel.unit }}</small></strong></div>
                <div><span>对照 · {{ comparisonMonth || '—' }}</span><strong>{{ monthValue(panel.chart, comparisonMonth) }} <small>{{ panel.unit }}</small></strong></div>
              </div>
            </div>
          </div>
          <div class="logistics-months" role="group" aria-label="选择观察月份">
            <button v-for="month in months" :key="month" type="button" :class="{ 'is-comparison': comparisonMonth === month }" :aria-label="`查看 ${month}`" :aria-pressed="selectedMonth === month" :aria-description="comparisonMonth === month ? '当前对照月份' : undefined" @click="selectedMonth = month">
              <span>{{ comparisonMonth === month ? '对照' : month.slice(0, 4) }}</span>{{ month.slice(5) }}月
            </button>
          </div>
          <p class="logistics-focus__note">在本次查询期间内对照；缺失值为“—”，不代表零。</p>
          <div class="logistics-focus__links">
            <button v-for="panel in panels" :key="panel.id" type="button" :disabled="!panel.table" @click="showDetails(panel.id)">查看{{ panel.label }}明细 <ArrowDown :size="14" aria-hidden="true" /></button>
          </div>
        </aside>
      </div>
      <section ref="detailsElement" class="logistics-details" aria-label="物流月度明细">
        <header class="logistics-dashboard__heading">
          <h2>月度明细</h2><span>双指标同屏对照 · 完整精度 · 可分别展开、复制</span>
        </header>
        <div class="logistics-details__grid">
          <section v-for="panel in panels" :key="panel.id" class="logistics-detail" :data-metric="panel.id" :aria-label="`${panel.label}明细`" tabindex="-1">
            <header class="logistics-section-head">
              <h3><component :is="panel.icon" :size="18" aria-hidden="true" />{{ panel.label }}</h3>
              <span class="logistics-tag">单位：{{ panel.unit }}</span>
            </header>
            <DeliveryTableBlock v-if="panel.table" :block="panel.table" />
            <p v-else class="logistics-dashboard__empty">{{ panel.state }}</p>
          </section>
        </div>
      </section>
      <details ref="sourcesElement" class="logistics-sources" aria-label="数据范围与来源">
        <summary><Info :size="17" aria-hidden="true" /><strong>口径与数据说明</strong><span>{{ partial ? '含限制说明与引用来源' : '查看来源、数据截止与引用' }}</span><ChevronDown :size="17" aria-hidden="true" /></summary>
        <div class="logistics-sources__body">
          <p class="logistics-dashboard__note">两项指标按同一所选期间分别查询；总量、月度值及限制均以各自返回结果为准。</p>
          <div v-for="panel in panels" :key="panel.id" class="logistics-source">
            <template v-if="panel.response && panel.notes">
              <h3>{{ panel.label }}</h3>
              <p class="logistics-dashboard__note">来源：{{ panel.response.source_id }} · 数据截止：{{ panel.response.answer_view.data_as_of || '来源未提供' }}</p>
              <AnswerViewRenderer :view-model="panel.notes" compact-sources />
            </template>
          </div>
        </div>
      </details>
    </template>
  </section>
</template>

<style scoped>
.logistics-dashboard { display: grid; gap: var(--sp-4); min-width: 0; }
[data-metric] { --metric-ink: var(--c-brand); }
[data-metric="delivery_quantity_total"] { --metric-ink: var(--c-info); }
.logistics-dashboard__heading { display: flex; align-items: baseline; justify-content: space-between; gap: var(--sp-3); flex-wrap: wrap; }
h2, h3, p { margin: 0; } h2 { font-size: var(--text-body); } h3 { font-size: var(--text-label); }
.logistics-dashboard__heading > span, .logistics-dashboard__note, .logistics-kpi p, h3 > span { color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.7; }
.logistics-dashboard__grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-4); }
.logistics-kpi, .logistics-trend, .logistics-focus, .logistics-detail, .logistics-sources { min-width: 0; background: var(--panel-bg); border: var(--panel-border); border-radius: var(--r-lg); }
.logistics-kpi { display: flex; flex-direction: column; padding: var(--sp-5) var(--sp-6); }
.logistics-kpi__label { display: flex; align-items: center; gap: var(--sp-2); color: var(--metric-ink); font-weight: var(--weight-semibold); }
.logistics-kpi:not(.logistics-kpi--primary) { box-shadow: inset 0 3px var(--metric-ink); }
.logistics-kpi__label > span { margin-left: auto; font-size: var(--text-caption); font-weight: normal; color: var(--c-text-sub); }
.logistics-kpi__value { display: block; margin: var(--sp-5) 0; font-size: clamp(24px, 2.3vw, 40px); font-weight: var(--weight-semibold); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; letter-spacing: -.03em; }
.logistics-kpi__value small { font-size: var(--text-body); font-weight: normal; letter-spacing: 0; white-space: nowrap; }
.logistics-kpi__footer { display: flex; align-items: baseline; justify-content: space-between; gap: var(--sp-3); margin-top: auto; padding-top: var(--sp-3); border-top: 1px solid var(--c-border); font-size: var(--text-caption); }
.logistics-kpi__footer > span { color: var(--c-text-sub); }
.logistics-kpi--primary { background: var(--c-brand); border-color: var(--c-brand); color: var(--c-on-brand); }
.logistics-kpi--primary .logistics-kpi__label, .logistics-kpi--primary .logistics-kpi__label > span, .logistics-kpi--primary p { color: var(--c-on-brand); }
.logistics-kpi--primary p, .logistics-kpi--primary .logistics-kpi__label > span { opacity: .85; }
.logistics-kpi--primary .logistics-kpi__footer { border-color: color-mix(in srgb, var(--c-on-brand) 25%, transparent); }
.logistics-kpi--primary .logistics-kpi__footer > span { color: var(--c-on-brand); opacity: .85; }
.logistics-status { display: flex; gap: var(--sp-2); align-items: center; flex-wrap: wrap; color: var(--c-text-sub); font-size: var(--text-caption); }
.logistics-status > svg { flex: none; }.logistics-status > button { margin-left: auto; }
button { display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2); font: inherit; color: var(--c-brand); border: 0; background: transparent; cursor: pointer; }
button:disabled { opacity: .5; cursor: default; } button:focus-visible, summary:focus-visible, .logistics-detail:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.logistics-analysis { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: var(--sp-4); align-items: stretch; }
.logistics-trend { display: grid; grid-template-rows: auto 1fr 1fr; }
.logistics-chart-key { display: flex; flex-wrap: wrap; gap: var(--sp-3); font-size: var(--text-caption); color: var(--c-text-sub); }
.logistics-chart-key > span { display: inline-flex; align-items: center; gap: var(--sp-2); }
.logistics-chart-key i { width: 16px; border-top: 2px solid var(--c-brand); }
.logistics-chart-key i.is-comparison { border-top-style: dashed; }
.logistics-section-head { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); flex-wrap: wrap; padding: var(--sp-5) var(--sp-6); }
.logistics-section-head h2 { font-size: var(--text-section); }.logistics-section-head p { margin-top: var(--sp-1); color: var(--c-text-sub); font-size: var(--text-caption); }
.logistics-tag { padding: var(--sp-1) var(--sp-2); background: var(--c-brand-soft); border-radius: var(--r-sm); color: var(--c-brand); font-size: var(--text-caption); }
.logistics-chart { display: flex; flex-direction: column; padding: 0 var(--sp-6) var(--sp-4); }.logistics-chart + .logistics-chart { border-top: 1px solid var(--c-border); padding-top: var(--sp-4); }
.logistics-chart :deep(.chart-panel) { display: flex; flex-direction: column; flex: 1; padding: 0; border: 0; box-shadow: none; background: transparent; }
.logistics-chart :deep(.chart-body) { position: relative; flex: 1; }
.logistics-chart :deep(.chart) { position: absolute; inset: 0; min-height: 0; }
.logistics-chart :deep(.chart-head h3) { color: var(--c-text); font-size: var(--text-label); }
.logistics-chart :deep(.chart-head h3)::before { content: ""; display: inline-block; width: 7px; height: 7px; border-radius: 50%; margin-right: var(--sp-2); background: var(--metric-ink); }
.logistics-chart :deep(.chart-head p) { color: var(--c-text-sub); }
.logistics-focus { display: flex; flex-direction: column; padding: var(--sp-5); }.logistics-focus h2 { margin: var(--sp-3) 0 var(--sp-1); font-size: 30px; font-weight: var(--weight-semibold); font-variant-numeric: tabular-nums; }
.logistics-focus__heading { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-2); }
.logistics-focus__heading button { font-size: var(--text-caption); min-height: 30px; }
.logistics-compare-picker { display: grid; grid-template-columns: auto minmax(0, 1fr); align-items: center; gap: var(--sp-3); margin-top: var(--sp-4); color: var(--c-text-sub); font-size: var(--text-caption); }
.logistics-focus header > p, .logistics-focus__note { color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.7; }
.logistics-focus__values { display: grid; gap: var(--sp-3); margin: var(--sp-4) 0; }
.logistics-month-value { padding: var(--sp-3); border: 1px solid color-mix(in srgb, var(--metric-ink) 18%, var(--c-border)); border-radius: var(--r-md); background: color-mix(in srgb, var(--metric-ink) 5%, var(--panel-bg)); }
.logistics-month-value > span { display: flex; align-items: center; gap: var(--sp-2); color: var(--metric-ink); font-size: var(--text-caption); font-weight: var(--weight-semibold); }
.logistics-month-pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-3); margin-top: var(--sp-3); }
.logistics-month-pair > div + div { padding-left: var(--sp-3); border-left: 1px dashed var(--c-border); }
.logistics-month-pair > div > span { color: var(--c-text-sub); font-size: var(--text-caption); }
.logistics-month-pair strong { display: block; margin-top: var(--sp-1); font-size: 18px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.logistics-month-value small { font-size: var(--text-caption); font-weight: normal; }
.logistics-months { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--sp-2); margin-bottom: var(--sp-3); }
.logistics-months button { display: grid; gap: 2px; min-height: 46px; padding: var(--sp-1); border: 1px solid var(--c-border); border-radius: var(--r-md); color: var(--c-text); font-size: var(--text-label); }
.logistics-months button > span { color: var(--c-text-sub); font-size: 10px; }
.logistics-months button[aria-pressed="true"] { color: var(--c-on-brand); background: var(--c-brand); border-color: var(--c-brand); }.logistics-months button[aria-pressed="true"] > span { color: inherit; }
.logistics-months button:hover:not([aria-pressed="true"]) { background: var(--c-brand-soft); }
.logistics-months button.is-comparison { border: 1px dashed var(--c-brand); background: var(--c-brand-soft); }
.logistics-focus__note { padding-bottom: var(--sp-4); }
.logistics-focus__links { display: grid; gap: var(--sp-2); margin-top: auto; padding-top: var(--sp-3); border-top: 1px solid var(--c-border); font-size: var(--text-caption); }.logistics-focus__links button { justify-content: space-between; min-height: 28px; }
.logistics-details { display: grid; gap: var(--sp-4); min-width: 0; }
.logistics-details__grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--sp-4); }
.logistics-detail { scroll-margin-top: var(--sp-5); }
.logistics-detail h3 { display: flex; align-items: center; gap: var(--sp-2); color: var(--metric-ink); }
.logistics-detail .logistics-tag { color: var(--metric-ink); background: color-mix(in srgb, var(--metric-ink) 10%, var(--panel-bg)); }
.logistics-details :deep(.table-block) { padding: 0 var(--sp-6) var(--sp-5); }
.logistics-details :deep(table) { width: 100%; table-layout: fixed; }
.logistics-details :deep(th:last-child), .logistics-details :deep(td:last-child) { text-align: right; font-variant-numeric: tabular-nums; }
.logistics-details :deep(th:first-child) { width: 38%; }
.logistics-details :deep(tbody tr:nth-child(even) td) { background: color-mix(in srgb, var(--c-surface-2) 35%, transparent); }
.logistics-details :deep(tbody tr:hover td) { background: var(--c-brand-soft); }
.logistics-sources > summary { display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-4) var(--sp-6); cursor: pointer; list-style: none; }.logistics-sources > summary > span { font-size: var(--text-caption); color: var(--c-text-sub); }.logistics-sources > summary > svg:last-child { margin-left: auto; flex: none; }.logistics-sources[open] > summary > svg:last-child { transform: rotate(180deg); }
.logistics-sources__body { display: grid; gap: var(--sp-4); padding: 0 var(--sp-6) var(--sp-5); }.logistics-source:empty { display: none; }.logistics-source h3 { margin-bottom: var(--sp-2); }
.logistics-dashboard__empty { padding: var(--sp-5); color: var(--c-text-sub); font-size: var(--text-label); background: var(--panel-bg); border-radius: var(--r-lg); }
@media (min-width: 1680px) { .logistics-analysis { grid-template-columns: minmax(0, 1fr) 380px; } }
@media (max-width: 900px) { .logistics-dashboard__grid, .logistics-analysis, .logistics-details__grid { grid-template-columns: minmax(0, 1fr); }.logistics-months { grid-template-columns: repeat(auto-fit, minmax(52px, 1fr)); }.logistics-sources > summary { flex-wrap: wrap; }.logistics-kpi__footer { flex-wrap: wrap; } }
</style>
