<script setup lang="ts">
import { computed } from "vue";
import type { EChartsCoreOption } from "echarts/core";
import type { AnswerViewModelV2, MetricItemV2, ChartBlockV2, DataTableBlockV2 } from "@shared/answer-view-model";
import { ArrowUpRight, ChevronDown, Info, TrendingDown } from "@lucide/vue";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import { useColorTheme } from "@/composables/useColorTheme";
import { businessDisplayLabel } from "./businessDisplay";
import { compactDecimal } from "./decimalDisplay";
import { resolveDeliveryBlockComponent } from "./blockRegistry";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";

const props = defineProps<{ view: AnswerViewModelV2; metricId: string; startMonth: string; endMonth: string }>();
const emit = defineEmits<{ selectPeriod: [start: string, end: string] }>();
const { colorTheme } = useColorTheme();
const metrics = computed(() => props.view.blocks.flatMap(block => block.kind === "metric_grid" ? block.items : []));
const statistic = (key: string) => metrics.value.find(item => item.metric_id === `monthly_summary.${key}` || item.metric_id.startsWith(`monthly_summary.${key}.`));
const total = computed(() => metrics.value.find(item => item.metric_id === props.metricId));
const metricLabel = computed(() => businessDisplayLabel(total.value?.label, "销售指标"));
const chart = computed(() => props.view.blocks.find((block): block is ChartBlockV2 => block.kind === "chart" && block.chart_type === "line"));
const hasMonthlyComparison = computed(() => props.startMonth !== props.endMonth && (chart.value?.categories.length ?? 0) > 1);
const table = computed(() => props.view.blocks.find((block): block is DataTableBlockV2 => block.kind === "data_table" && block.block_id === chart.value?.accessible_table_block_id));
const details = computed(() => props.view.blocks.filter(block => !["metric_grid", "chart", "data_table"].includes(block.kind)));
const quarters = computed(() => metrics.value.filter(item => item.metric_id.startsWith("monthly_summary.quarter.")));
const cards = computed(() => [
  { key: "total", title: `期间${metricLabel.value}`, item: total.value, note: `${props.startMonth} 至 ${props.endMonth}`, chart: true },
  { key: "mean", title: `月均${metricLabel.value}`, item: statistic("mean"), note: "按已验证的完整月份计算", bars: true },
  { key: "half_change", title: "期间变化", item: statistic("half_change"), note: statistic("half_change")?.label || "月份不足或比较基期为零" },
  { key: "peak", title: "最高月份", item: statistic("peak"), note: statistic("peak")?.label, secondary: statistic("peak_vs_mean"), share: statistic("peak_share"), jump: true },
  { key: "low", title: "最低月份", item: statistic("low"), note: statistic("low")?.label, secondary: statistic("low_vs_mean"), jump: true },
  { key: "latest", title: "末月表现", item: statistic("latest"), note: statistic("latest")?.label, secondary: statistic("latest_change"), chart: true, jump: true },
]);
function display(item?: MetricItemV2) {
  if (!item) return { value: "—", scale: "" };
  if (item.unit === "percent") return { value: item.formatted_value, scale: "" };
  const compact = compactDecimal(item.value);
  return { value: compact.value, scale: compact.scale + (item.unit === "CNY" ? "元" : "") };
}
const currencyLabel = computed(() => total.value?.unit === "CNY" ? "金额单位：人民币（CNY）" : "");
function trend(item?: MetricItemV2): string {
  return item?.unit === "percent" ? String(item.value).startsWith("-") ? "is-down" : /^0(?:\.0+)?$/.test(String(item.value)) ? "" : "is-up" : "";
}
function selectableMonth(item?: MetricItemV2): string | undefined {
  // Month selection uses evidence-bound chart categories, never a guessed business entity.
  const match = chart.value?.categories.find(month => item?.label.endsWith(month));
  return match && !(props.startMonth === match && props.endMonth === match) ? match : undefined;
}
function selectMonth(item?: MetricItemV2) {
  const match = selectableMonth(item);
  if (match) emit("selectPeriod", match, match);
}
function selectQuarter(item: MetricItemV2) {
  const match = /quarter\.(\d{4})-Q([1-4])$/.exec(item.metric_id);
  if (match) {
    const month = (Number(match[2]) - 1) * 3 + 1;
    emit("selectPeriod", `${match[1]}-${String(month).padStart(2, "0")}`, `${match[1]}-${String(month + 2).padStart(2, "0")}`);
  }
}
function tokens() {
  void colorTheme.value;
  const css = getComputedStyle(document.documentElement);
  return { brand: css.getPropertyValue("--c-brand-link").trim(), text: css.getPropertyValue("--c-text-sub").trim(), border: css.getPropertyValue("--c-border").trim() };
}
const chartOption = computed<EChartsCoreOption>(() => {
  const colors = tokens();
  return {
    color: [colors.brand], animation: false, legend: { show: false },
    grid: { top: 32, left: 12, right: 28, bottom: 12, containLabel: true },
    xAxis: { type: "category", data: chart.value?.categories, axisLabel: { color: colors.text }, axisTick: { show: false }, axisLine: { lineStyle: { color: colors.border } } },
    yAxis: { type: "value", axisLabel: { color: colors.text, formatter: (value: number) => { const compact = compactDecimal(String(value)); return compact.value + compact.scale; } }, splitLine: { lineStyle: { color: colors.border, type: "dashed" } } },
    tooltip: { trigger: "axis", confine: true, renderMode: "richText", valueFormatter: (value: unknown) => String(value) },
    series: chart.value?.series.map(series => ({
      type: "line", name: businessDisplayLabel(series.label, "销售指标"), data: series.values,
      symbolSize: 7, lineStyle: { width: 2.5 }, areaStyle: { opacity: 0.035 },
      markLine: statistic("mean") ? { silent: true, symbol: "none", data: [{ yAxis: statistic("mean")!.value, name: "月均" }], label: { formatter: "月均", position: "insideEndTop", color: colors.text }, lineStyle: { color: colors.text, type: "dashed", opacity: .6 } } : undefined,
    })),
  };
});
function miniOption(kind: "line" | "bar", latest = false, hero = false): EChartsCoreOption {
  const colors = tokens();
  return { color: [hero ? getComputedStyle(document.documentElement).getPropertyValue("--c-on-brand").trim() : colors.brand], animation: false, tooltip: { show: false }, legend: { show: false },
    grid: { top: 4, left: 0, right: 0, bottom: 0 },
    xAxis: { type: "category", show: false, data: latest ? chart.value?.categories.slice(-3) : chart.value?.categories },
    yAxis: { type: "value", show: false },
    series: [{ type: kind, data: latest ? chart.value?.series[0]?.values.slice(-3) : chart.value?.series[0]?.values, symbol: "none", barMaxWidth: 10, lineStyle: { width: 2 }, itemStyle: { borderRadius: [2, 2, 0, 0] } }],
  };
}
const lineMini = computed(() => miniOption("line", false, true));
const latestMini = computed(() => miniOption("line", true));
const barsMini = computed(() => miniOption("bar"));
const focusMetrics = computed(() => [
  statistic("largest_decline"),
  metrics.value.filter(item => item.metric_id.startsWith("monthly_summary.quarter_change.")).at(-1),
  statistic("latest_change"),
].filter((item): item is MetricItemV2 => Boolean(item)));
</script>

<template>
  <div class="bi-dashboard">
    <div class="bi-dashboard__scope" role="status">
      <span class="quality">{{ view.status === 'ready' ? '已验证数据' : '数据受限' }}</span>
      <span>数据截止：{{ view.data_as_of || '来源未提供' }}</span>
      <span v-if="view.status === 'partial'">仅覆盖本次已验证证据，详见口径与限制。</span>
      <span v-if="currencyLabel">{{ currencyLabel }}</span>
    </div>
    <section class="bi-cards" aria-label="销售核心指标">
      <article v-for="card in cards" :key="card.key" class="bi-card" :class="{ 'bi-card--total': card.key === 'total' }" :data-metric="card.key">
        <header><span>{{ card.title }}</span><button v-if="card.jump && selectableMonth(card.item)" type="button" :aria-label="`查看该月并查询：${card.note}`" :title="`查看该月并查询：${card.note}`" @click="selectMonth(card.item)">查看该月</button></header>
        <p class="bi-card__value" :class="trend(card.item)" :title="card.item?.formatted_value"><strong>{{ display(card.item).value }}</strong><span>{{ display(card.item).scale }}</span></p>
        <p class="bi-card__note">{{ card.note }}</p>
        <div v-if="hasMonthlyComparison && (card.chart || card.bars)" class="mini-chart" aria-hidden="true"><ChartPanel title="" :height="38" :option="card.bars ? barsMini : card.key === 'latest' ? latestMini : lineMini" /></div>
        <footer v-if="card.secondary || card.share"><span v-if="card.secondary" :class="trend(card.secondary)">{{ card.secondary.label }} <b>{{ card.secondary.formatted_value }}</b></span><span v-if="card.share">占期间 <b>{{ card.share.formatted_value }}</b></span></footer>
        <p v-else-if="!card.item" class="bi-card__note">暂无可比较数据</p>
      </article>
    </section>
    <aside class="bi-summary" aria-label="期间观察"><Info :size="17" /><p>期间合计 <strong>{{ display(total).value }}{{ display(total).scale }}</strong>，月均 <strong>{{ display(statistic('mean')).value }}{{ display(statistic('mean')).scale }}</strong>。<template v-if="statistic('half_change')">{{ statistic('half_change')!.label }} <strong>{{ statistic('half_change')!.formatted_value }}</strong>。</template></p><span>描述统计 · 不代表原因判断</span></aside>
    <div class="bi-analysis">
      <section class="bi-trend" aria-label="销售月度趋势">
        <ChartPanel v-if="chart" :title="businessDisplayLabel(chart.title, '月度趋势')" :subtitle="`实线为月度值，虚线为期间月均；精确值见明细${currencyLabel ? ' · 人民币（元）' : ''}`" :option="chartOption" :height="290" :empty="!chart.series.length" />
        <div v-if="quarters.length" class="bi-quarters" aria-label="完整季度对比">
          <button v-for="quarter in quarters" :key="quarter.metric_id" type="button" @click="selectQuarter(quarter)"><span>{{ quarter.label }}</span><strong :title="quarter.formatted_value">{{ display(quarter).value }}<small>{{ display(quarter).scale }}</small></strong><span :class="trend(statistic(`quarter_change.${quarter.metric_id.split('.').at(-1)}`))">{{ statistic(`quarter_change.${quarter.metric_id.split('.').at(-1)}`)?.formatted_value || '暂无可比变化率' }}</span></button>
        </div>
      </section>
      <aside class="bi-focus" aria-labelledby="bi-focus-title"><h2 id="bi-focus-title">值得关注的变化</h2><p class="bi-focus__hint">从当前范围识别变化，再核查业务原因。</p>
        <article v-for="item in focusMetrics" :key="item.metric_id"><TrendingDown v-if="trend(item) === 'is-down'" :size="17" /><ArrowUpRight v-else :size="17" /><div><p>{{ item.label }}</p><strong :class="trend(item)">{{ item.formatted_value }}</strong></div></article>
        <p v-if="!focusMetrics.length">月份不足或基期为零，暂无变化率。</p>
        <div class="bi-focus__next"><strong>下一步核查</strong><p>可结合客户、产品与订单明细核查变化来源。当前结果没有这些维度，不据此推断增长或回落原因。</p></div>
      </aside>
    </div>
    <details v-if="table" class="bi-details"><summary><strong>月度明细</strong><span>保留来源精度 · {{ table.row_count }} 行</span><ChevronDown :size="16" /></summary><DeliveryTableBlock :block="table" /></details>
    <section class="bi-evidence" aria-label="口径与限制"><component :is="resolveDeliveryBlockComponent(block.kind, view.schema_version)" v-for="block in details" :key="block.block_id" :block="block" :schema-version="view.schema_version" :citations="view.citations" /></section>
  </div>
</template>

<style scoped>
.bi-dashboard { display: grid; gap: var(--sp-4); min-width: 0; }
.bi-dashboard__scope { display: flex; flex-wrap: wrap; align-items: center; gap: var(--sp-3); color: var(--c-text-sub); font-size: var(--text-caption); }
.quality { padding: var(--sp-1) var(--sp-2); border-radius: var(--r-sm); background: var(--c-brand-soft); color: var(--c-brand-link); font-weight: var(--weight-semibold); }
.bi-cards { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--sp-4); }
.bi-card { min-width: 0; position: relative; border: var(--panel-border); border-radius: var(--r-lg); background: var(--panel-bg); padding: var(--sp-5); }
.bi-card header { display: flex; justify-content: space-between; align-items: center; gap: var(--sp-2); min-height: 24px; color: var(--c-text-sub); font-size: var(--text-label); }
.bi-card header button { flex: none; border: 0; border-radius: var(--r-sm); padding: var(--sp-1); background: transparent; color: var(--c-brand-link); font: inherit; font-size: var(--text-caption); cursor: pointer; }
.bi-card header button:hover { background: var(--c-brand-soft); }
.bi-card__value { display: flex; align-items: baseline; gap: var(--sp-2); margin: var(--sp-2) 0; font-variant-numeric: tabular-nums; }
.bi-card__value strong { font-size: clamp(26px, 2.1vw, 38px); line-height: 1.25; font-weight: var(--weight-semibold); letter-spacing: -.035em; overflow-wrap: anywhere; }
.bi-card__value > span { font-size: var(--text-section); }
.bi-card__note { color: var(--c-text-sub); font-size: var(--text-caption); margin: 0; }
.bi-card footer { display: flex; justify-content: space-between; flex-wrap: wrap; gap: var(--sp-2); margin-top: var(--sp-3); font-size: var(--text-caption); color: var(--c-text-sub); }
.bi-card--total { background: var(--c-brand); color: var(--c-on-brand); border-color: var(--c-brand); }
.bi-card--total header, .bi-card--total .bi-card__note { color: var(--c-on-brand); opacity: .85; }
.mini-chart { height: 38px; margin-top: var(--sp-2); }
.mini-chart :deep(.chart-panel) { border: 0; border-radius: 0; padding: 0; background: transparent; box-shadow: none; }
.mini-chart :deep(.chart-head) { display: none; }.mini-chart :deep(.chart-body) { height: 38px; }
.bi-card--total .mini-chart { opacity: .75; }
.bi-summary { display: flex; align-items: flex-start; gap: var(--sp-3); padding: var(--sp-4); border-radius: var(--r-md); background: var(--c-brand-soft); color: var(--c-brand-link); font-size: var(--text-label); }
.bi-summary > svg { flex: none; margin-top: 2px; }.bi-summary p { margin: 0; }.bi-summary > span { margin-left: auto; white-space: nowrap; font-size: var(--text-caption); }
.bi-analysis { display: grid; grid-template-columns: minmax(0, 1fr) 300px; align-items: stretch; gap: var(--sp-4); }
.bi-trend, .bi-focus, .bi-details { min-width: 0; border: var(--panel-border); border-radius: var(--r-lg); background: var(--panel-bg); overflow: hidden; }
.bi-trend :deep(.chart-panel) { border: 0; box-shadow: none; background: transparent; padding: var(--sp-5); }
.bi-quarters { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); border-top: var(--border-width) solid var(--c-border); }
.bi-quarters button { display: grid; gap: var(--sp-1); border: 0; border-right: var(--border-width) solid var(--c-border); padding: var(--sp-4); text-align: left; background: transparent; color: var(--c-text); cursor: pointer; }
.bi-quarters button:hover { background: var(--c-brand-soft); }.bi-quarters span { font-size: var(--text-caption); color: var(--c-text-sub); }.bi-quarters strong { font-size: var(--text-section); font-variant-numeric: tabular-nums; }.bi-quarters small { margin-left: var(--sp-1); font-weight: var(--weight-regular); }
.bi-focus { padding: var(--sp-5); }.bi-focus h2 { margin: 0 0 var(--sp-1); font-size: var(--text-section); }.bi-focus__hint { margin: 0; color: var(--c-text-sub); font-size: var(--text-caption); }
.bi-focus article { display: flex; gap: var(--sp-3); padding: var(--sp-4) 0; border-bottom: var(--border-width) solid var(--c-border); }.bi-focus article > svg { margin-top: var(--sp-1); color: var(--c-brand-link); flex: none; }.bi-focus article p { margin: 0 0 var(--sp-1); color: var(--c-text-sub); font-size: var(--text-caption); }.bi-focus article strong { font-size: var(--text-section); font-variant-numeric: tabular-nums; }
.bi-focus__next { padding-top: var(--sp-4); font-size: var(--text-caption); }.bi-focus__next p { margin: var(--sp-1) 0 0; color: var(--c-text-sub); }
.bi-details > summary { display: flex; align-items: center; gap: var(--sp-3); padding: var(--sp-4) var(--sp-5); cursor: pointer; list-style: none; }.bi-details > summary > span { color: var(--c-text-sub); font-size: var(--text-caption); }.bi-details > summary > svg { margin-left: auto; }.bi-details[open] > summary > svg { transform: rotate(180deg); }.bi-details :deep(.table-block) { padding: 0 var(--sp-5) var(--sp-5); }
.bi-evidence { min-width: 0; color: var(--c-text-sub); }
.is-down { color: var(--c-warning) !important; }.is-up { color: var(--c-success) !important; }
button:focus-visible, summary:focus-visible { outline: var(--focus-outline); outline-offset: -3px; }
@media (max-width: 1250px) { .bi-analysis { grid-template-columns: minmax(0, 1fr) 260px; }.bi-summary > span { display: none; } }
</style>
