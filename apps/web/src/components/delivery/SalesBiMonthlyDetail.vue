<script setup lang="ts">
import { computed, ref } from "vue";
import type { EChartsCoreOption } from "echarts/core";
import type { AnswerViewModelV2, ChartBlockV2, DataTableBlockV2 } from "@shared/answer-view-model";
import { ChevronDown, Info } from "@lucide/vue";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";
import { monthValue, parseDateValue, shiftMonth } from "@/components/ui/calendar";
import { useColorTheme } from "@/composables/useColorTheme";
import { businessDisplayLabel } from "./businessDisplay";
import { compactDecimal } from "./decimalDisplay";
import { resolveDeliveryBlockComponent } from "./blockRegistry";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";

const props = defineProps<{
  view: AnswerViewModelV2; comparison?: AnswerViewModelV2; metricId: string; month: string;
  comparisonStart: string; comparisonLoading: boolean; comparisonError: string;
}>();
const { colorTheme } = useColorTheme();
const comparisonExpanded = ref(false);
const metrics = computed(() => props.view.blocks.flatMap(block => block.kind === "metric_grid" ? block.items : []));
const total = computed(() => metrics.value.find(item => item.metric_id === props.metricId));
const label = computed(() => businessDisplayLabel(total.value?.label, "销售指标"));
const monthLabel = computed(() => props.month.replace("-", " 年 ") + " 月");
const previousMonth = computed(() => monthValue(shiftMonth(parseDateValue(`${props.month}-01`)!, -1)));
const comparisonMetrics = computed(() => props.comparison?.blocks.flatMap(block => block.kind === "metric_grid" ? block.items : []) ?? []);
const statistic = (key: string) => comparisonMetrics.value.find(item => item.metric_id === `monthly_summary.${key}`);
const chart = computed(() => props.comparison?.blocks.find((block): block is ChartBlockV2 =>
  block.kind === "chart" && block.chart_type === "line" && block.categories.at(-1) === props.month));
const previousValue = computed(() => {
  const index = chart.value?.categories.indexOf(previousMonth.value) ?? -1;
  return index < 0 ? undefined : chart.value?.series[0]?.values[index] ?? undefined;
});
const change = computed(() => previousValue.value !== undefined ? statistic("latest_change") : undefined);
const monthlyTable = computed(() => props.view.blocks.find((block): block is DataTableBlockV2 => block.kind === "data_table"));
const comparisonTable = computed(() => props.comparison?.blocks.find((block): block is DataTableBlockV2 =>
  block.kind === "data_table" && block.block_id === chart.value?.accessible_table_block_id));
const evidence = (view: AnswerViewModelV2) => view.blocks.filter(block => !["metric_grid", "chart", "data_table"].includes(block.kind));
const amount = (value: unknown) => {
  if (value === null || value === undefined) return { value: "—", scale: "" };
  const compact = compactDecimal(value);
  return { ...compact, scale: compact.scale + (total.value?.unit === "CNY" ? "元" : props.metricId === "sales_order_count" ? "单" : "") };
};
const unavailable = computed(() => props.comparisonLoading ? "正在加载对比数据…"
  : props.comparisonError ? "对比数据暂不可用，可点击“查询数据”重试。"
  : props.comparisonStart === props.month ? "已到可查询范围起点，暂无上月数据。"
  : "当前对比结果未提供上月数据。");
const changeNote = computed(() => previousValue.value === undefined ? unavailable.value
  : !change.value ? "上月为零或服务未提供已验证环比，不计算变化率。"
  : `${props.month} 较 ${previousMonth.value}`);
const changeClass = computed(() => !change.value || /^-?0(?:\.0+)?$/.test(String(change.value.value)) ? ""
  : String(change.value.value).startsWith("-") ? "is-down" : "is-up");
const contextRange = computed(() => `${props.comparisonStart} 至 ${props.month}`);
const chartOption = computed<EChartsCoreOption>(() => {
  void colorTheme.value;
  const css = getComputedStyle(document.documentElement);
  const brand = css.getPropertyValue("--c-brand").trim(), text = css.getPropertyValue("--c-text-sub").trim();
  return {
    color: [brand], animation: false, legend: { show: false },
    grid: { top: 24, left: 12, right: 28, bottom: 12, containLabel: true },
    xAxis: { type: "category", data: chart.value?.categories, axisLabel: { color: text }, axisTick: { show: false } },
    yAxis: { type: "value", axisLabel: { color: text, formatter: (value: number) => { const compact = compactDecimal(String(value)); return compact.value + compact.scale; } },
      splitLine: { lineStyle: { color: css.getPropertyValue("--c-border").trim(), type: "dashed" } } },
    tooltip: { trigger: "axis", confine: true, renderMode: "richText", valueFormatter: (value: unknown) => String(value) },
    series: chart.value?.series.map(series => ({
      type: "line", name: businessDisplayLabel(series.label, label.value), data: series.values, symbolSize: 7,
      lineStyle: { width: 2.5 }, areaStyle: { opacity: .04 },
      markLine: statistic("mean") ? { silent: true, symbol: "none", data: [{ yAxis: statistic("mean")!.value }],
        label: { formatter: "对比期月均", position: "insideEndTop", color: text }, lineStyle: { type: "dashed", opacity: .6 } } : undefined,
    })),
  };
});
</script>

<template>
  <div class="month-detail">
    <header class="month-detail__heading">
      <div><p class="month-detail__eyebrow">单月分析</p><h2>{{ monthLabel }} · {{ label }}</h2></div>
      <p>本月指标与近期对比分开呈现<span>数据截止：{{ view.data_as_of || '来源未提供' }}</span></p>
    </header>
    <section class="month-detail__cards" aria-label="本月核心指标">
      <article class="month-card month-card--primary" data-metric="month-total">
        <h3>本月{{ label }}</h3><p class="month-card__value" :title="total?.formatted_value"><strong>{{ amount(total?.value).value }}</strong><span>{{ amount(total?.value).scale }}</span></p>
        <p>{{ monthLabel }}<span v-if="total?.unit === 'CNY'"> · 人民币（CNY）</span></p>
      </article>
      <article class="month-card" data-metric="previous-month">
        <h3>上月{{ label }}</h3><p class="month-card__value" :title="previousValue === undefined ? undefined : String(previousValue)"><strong>{{ amount(previousValue).value }}</strong><span>{{ amount(previousValue).scale }}</span></p>
        <p>{{ previousValue === undefined ? unavailable : previousMonth + ' · 同一查询规则与数据来源' }}</p>
      </article>
      <article class="month-card" data-metric="month-change">
        <h3>较上月变化</h3><p class="month-card__value" :class="changeClass"><strong>{{ change?.formatted_value || '—' }}</strong></p><p>{{ changeNote }}</p>
      </article>
    </section>
    <p v-if="view.status !== 'ready'" class="month-detail__notice"><Info :size="16" />本月结果存在数据或分析限制，详见下方口径与来源。</p>
    <div class="month-detail__analysis">
      <section class="month-detail__trend" aria-label="近期趋势对比" :aria-busy="comparisonLoading">
        <header><h3>近 6 个月趋势</h3><p>对比范围：{{ contextRange }}（含本月，最多 6 个月）</p></header>
        <ChartPanel v-if="chart && chart.categories.length > 1 && !comparisonLoading" title=""
          :subtitle="`实线为月度值，虚线为对比期月均${total?.unit === 'CNY' ? ' · 人民币（元）' : ''}`" :option="chartOption" :height="260" />
        <p v-else class="month-detail__empty" role="status">{{ unavailable }}</p>
        <p v-if="comparisonError" class="month-detail__error">{{ comparisonError }}</p>
        <footer v-if="comparison && statistic('mean') && chart">
          <div><span>对比期月均</span><strong>{{ amount(statistic('mean')?.value).value }}{{ amount(statistic('mean')?.value).scale }}</strong></div>
          <div v-if="statistic('peak')"><span>{{ statistic('peak')?.label }}</span><strong>{{ amount(statistic('peak')?.value).value }}{{ amount(statistic('peak')?.value).scale }}</strong></div>
          <div v-if="statistic('low')"><span>{{ statistic('low')?.label }}</span><strong>{{ amount(statistic('low')?.value).value }}{{ amount(statistic('low')?.value).scale }}</strong></div>
        </footer>
      </section>
      <section class="month-detail__reading" aria-label="本月解读">
        <h3>本月解读</h3><span class="month-detail__tag">基于已验证的月度汇总</span>
        <div><h4>本月规模</h4><p>{{ monthLabel }}的{{ label }}为 <strong>{{ amount(total?.value).value }}{{ amount(total?.value).scale }}</strong>。</p></div>
        <div><h4>与上月对比</h4>
          <p v-if="previousValue !== undefined">上月为 <strong>{{ amount(previousValue).value }}{{ amount(previousValue).scale }}</strong>。<template v-if="change">本月环比 <strong :class="changeClass">{{ change.formatted_value }}</strong>。</template><template v-else>{{ changeNote }}</template></p>
          <p v-else>{{ unavailable }}</p>
        </div>
        <div><h4>近期参照</h4><p v-if="statistic('mean') && chart">在 {{ contextRange }} 的对比范围内，月均为 <strong>{{ amount(statistic('mean')?.value).value }}{{ amount(statistic('mean')?.value).scale }}</strong>。高低月份见趋势下方，可结合对应月份的明细定位变化。</p><p v-else>取得近期对比数据后，可核对月均和高低月份。</p></div>
        <p class="month-detail__cause"><strong>原因结论：待明细核查</strong>月度汇总能说明规模和变化，尚不能确认客户、产品或价格因素的影响。</p>
      </section>
    </div>
    <section class="month-detail__suggestions" aria-label="原因核查与建议">
      <header><div><h3>原因核查与建议</h3><p>以下为核查方向，尚未被当前数据证实；建议先核对，再采取业务措施。</p></div></header>
      <ol>
        <li><span>01</span><div><h4>{{ metricId === 'sales_order_count' ? '核对订单增减' : '拆分数量与金额变化' }}</h4><p>{{ metricId === 'sales_order_count' ? '对比本月与上月新增、取消及跨月确认的订单，核对订单统计口径是否一致。' : '结合订单数量、销售数量及单价明细，核查金额变化来自业务规模还是价格调整。' }}</p></div></li>
        <li><span>02</span><div><h4>定位客户与产品贡献</h4><p>按客户、产品拆分本月与上月，优先复核变动较大的项目，再判断是否存在集中订单或结构变化。</p></div></li>
        <li><span>03</span><div><h4>核查确认时点与调整</h4><p>检查跨月确认、退货调整及重复记录，并与业务台账核对；避免将统计时点差异直接解读为经营变化。</p></div></li>
      </ol>
    </section>
    <details v-if="monthlyTable" class="month-detail__details">
      <summary><strong>本月明细</strong><span>{{ month }} · 保留来源精度</span><ChevronDown :size="16" /></summary>
      <DeliveryTableBlock :block="monthlyTable" />
    </details>
    <details v-if="chart" class="month-detail__details month-detail__comparison"
      @toggle="comparisonExpanded = ($event.target as HTMLDetailsElement).open">
      <summary><strong>趋势对比图</strong><span>{{ contextRange }} · 按月查看变化</span><ChevronDown :size="16" /></summary>
      <div v-if="comparisonExpanded" class="month-detail__expanded-chart" role="region" aria-label="展开的月度趋势图">
        <ChartPanel :title="businessDisplayLabel(chart.title, '月度趋势')" :subtitle="`实线为月度值，虚线为对比期月均${total?.unit === 'CNY' ? ' · 人民币（元）' : ''}`"
          :option="chartOption" :height="360" />
      </div>
      <details v-if="comparisonTable" class="month-detail__details month-detail__raw-data">
        <summary><strong>查看精确数据</strong><span>{{ comparisonTable.row_count }} 行 · 保留来源精度，可复制</span><ChevronDown :size="16" /></summary>
        <DeliveryTableBlock :block="comparisonTable" />
      </details>
    </details>
    <details class="month-detail__details">
      <summary><strong>口径、限制与来源</strong><span>本月与对比数据分别列示</span><ChevronDown :size="16" /></summary>
      <div class="month-detail__evidence"><h4>本月数据 · {{ month }}</h4>
        <component :is="resolveDeliveryBlockComponent(block.kind, view.schema_version)" v-for="block in evidence(view)" :key="block.block_id"
          :block="block" :schema-version="view.schema_version" :citations="view.citations" />
        <template v-if="comparison"><h4>趋势对比 · {{ contextRange }}</h4><p>数据截止：{{ comparison.data_as_of || '来源未提供' }} · {{ comparison.status === 'ready' ? '已验证数据' : '存在数据或分析限制' }}</p>
          <component :is="resolveDeliveryBlockComponent(block.kind, comparison.schema_version)" v-for="block in evidence(comparison)" :key="block.block_id"
            :block="block" :schema-version="comparison.schema_version" :citations="comparison.citations" />
        </template>
      </div>
    </details>
  </div>
</template>

<style scoped>
.month-detail { display: grid; gap: var(--sp-4); min-width: 0; }
h2, h3, h4, p { margin: 0; } h2 { font-size: var(--text-section); } h3 { font-size: var(--text-body); } h4 { font-size: var(--text-label); }
.month-detail__heading { display: flex; justify-content: space-between; gap: var(--sp-4); align-items: end; }
.month-detail__eyebrow { color: var(--c-brand-link); font-size: var(--text-caption); margin-bottom: var(--sp-1); }
.month-detail__heading > p { text-align: right; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.8; }.month-detail__heading > p > span { display: block; }
.month-detail__cards { display: grid; grid-template-columns: 1.2fr 1fr 1fr; gap: var(--sp-4); }
.month-card, .month-detail__trend, .month-detail__reading, .month-detail__suggestions, .month-detail__details { border: var(--panel-border); border-radius: var(--r-lg); background: var(--panel-bg); min-width: 0; }
.month-card { padding: var(--sp-5); }.month-card h3 { color: var(--c-text-sub); font-size: var(--text-label); font-weight: var(--weight-regular); }
.month-card > p:last-child { color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.6; }
.month-card__value { display: flex; align-items: baseline; flex-wrap: wrap; gap: var(--sp-2); margin: var(--sp-3) 0; font-variant-numeric: tabular-nums; }
.month-card__value strong { font-size: clamp(26px, 2.2vw, 38px); font-weight: var(--weight-semibold); overflow-wrap: anywhere; }.month-card__value span { font-size: var(--text-section); }
.month-card--primary { background: var(--c-brand); border-color: var(--c-brand); color: var(--c-on-brand); }.month-card--primary h3, .month-card--primary > p:last-child { color: var(--c-on-brand); opacity: .85; }
.month-detail__notice { display: flex; align-items: center; gap: var(--sp-2); color: var(--c-text-sub); font-size: var(--text-caption); }.month-detail__notice svg { flex: none; }
.month-detail__analysis { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(280px, 1fr); gap: var(--sp-4); align-items: stretch; }
.month-detail__trend { overflow: hidden; }.month-detail__trend > header { padding: var(--sp-5) var(--sp-5) var(--sp-2); }.month-detail__trend > header > p { color: var(--c-text-sub); font-size: var(--text-caption); margin-top: var(--sp-2); }
.month-detail__trend :deep(.chart-panel) { border: 0; box-shadow: none; border-radius: 0; background: transparent; padding: var(--sp-2) var(--sp-5); }
.month-detail__trend > footer { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--sp-3); padding: var(--sp-4) var(--sp-5); border-top: 1px solid var(--c-border); }
.month-detail__trend > footer > div { display: grid; gap: var(--sp-2); }.month-detail__trend footer span { font-size: var(--text-caption); color: var(--c-text-sub); }.month-detail__trend footer strong { font-size: var(--text-body); overflow-wrap: anywhere; }
.month-detail__empty { padding: var(--sp-8) var(--sp-5); color: var(--c-text-sub); font-size: var(--text-label); }.month-detail__error { padding: 0 var(--sp-5) var(--sp-4); color: var(--c-warning); font-size: var(--text-caption); }
.month-detail__reading { padding: var(--sp-5); }.month-detail__tag { display: inline-block; margin-top: var(--sp-2); color: var(--c-text-sub); font-size: var(--text-caption); }
.month-detail__reading > div { margin-top: var(--sp-4); }.month-detail__reading p, .month-detail__suggestions p { margin-top: var(--sp-2); font-size: var(--text-label); color: var(--c-text-sub); line-height: 1.8; }
.month-detail__reading p strong { color: var(--c-text); }.month-detail__reading .month-detail__cause { padding-top: var(--sp-4); margin-top: var(--sp-4); border-top: 1px solid var(--c-border); }.month-detail__cause > strong { display: block; margin-bottom: var(--sp-1); }
.month-detail__suggestions { padding: var(--sp-5); }.month-detail__suggestions header p { font-size: var(--text-caption); }
.month-detail__suggestions ol { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--sp-5); list-style: none; margin: var(--sp-5) 0 0; padding: 0; }
.month-detail__suggestions li { display: flex; gap: var(--sp-3); }.month-detail__suggestions li > span { color: var(--c-brand-link); font-size: var(--text-caption); font-variant-numeric: tabular-nums; padding-top: 2px; }
.month-detail__details > summary { display: flex; align-items: center; gap: var(--sp-3); cursor: pointer; list-style: none; padding: var(--sp-4) var(--sp-5); font-size: var(--text-label); }.month-detail__details > summary span { color: var(--c-text-sub); font-size: var(--text-caption); }.month-detail__details summary svg { margin-left: auto; flex: none; }.month-detail__details[open] > summary svg { transform: rotate(180deg); }
.month-detail__expanded-chart { padding: 0 var(--sp-5) var(--sp-4); }.month-detail__expanded-chart :deep(.chart-panel) { border: 0; box-shadow: none; padding: 0; background: transparent; }
.month-detail__raw-data { margin: 0 var(--sp-5) var(--sp-5); }
.month-detail__details > :deep(.table-block), .month-detail__evidence { padding: 0 var(--sp-5) var(--sp-5); }.month-detail__evidence { display: grid; gap: var(--sp-3); font-size: var(--text-caption); }
summary:focus-visible { outline: var(--focus-outline); outline-offset: -3px; }
.is-down { color: var(--c-warning) !important; }.is-up { color: var(--c-success) !important; }
@media (max-width: 1100px) { .month-detail__analysis { grid-template-columns: 1fr; } }
@media (max-width: 720px) {
  .month-detail__heading { display: grid; }.month-detail__heading > p { text-align: left; }
  .month-detail__cards, .month-detail__suggestions ol { grid-template-columns: 1fr; }
  .month-detail__trend > footer { grid-template-columns: 1fr; }.month-detail__details > summary { flex-wrap: wrap; }
}
</style>
