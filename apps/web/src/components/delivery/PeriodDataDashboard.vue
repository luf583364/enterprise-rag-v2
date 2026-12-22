<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { dataPlatformApi, type DataQueryRule } from "@/api/dataPlatform";
import { IdentityApiError } from "@/api/identity";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import BiQueryButton from "@/components/delivery/BiQueryButton.vue";
import type { PeriodDataQuery, PeriodDataResult, PeriodGrain, PeriodRuleId } from "@shared/dataPlatform";

const props = defineProps<{ rules: DataQueryRule[]; grain: PeriodGrain; checking: boolean }>();
const selected = ref("");
const sampleDay = import.meta.env.VITE_SHOWCASE_BUSINESS_DAY || "";
const day = ref<string>(sampleDay);
const weekStart = ref<string>(sampleDay);
const startMonth = ref<string>(sampleDay.slice(0, 7));
const endMonth = ref<string>(sampleDay.slice(0, 7));
const result = ref<PeriodDataResult | null>(null);
const pending = ref(false);
const error = ref("");
let controller: AbortController | undefined;
const options = computed(() => props.rules.map(r => ({
  value: r.rule_id, label: r.display_name, disabled: !r.can_execute,
})));
const rule = computed(() => props.rules.find(r => r.rule_id === selected.value));
const period = computed(() => {
  if (props.grain === "month" && (!startMonth.value || !endMonth.value || startMonth.value > endMonth.value)) return null;
  const firstDay = { month: startMonth.value + "-01", week: weekStart.value, day: day.value }[props.grain];
  if (!firstDay) return null;
  const start = new Date(firstDay + "T00:00:00Z");
  const end = props.grain === "month" ? new Date(endMonth.value + "-01T00:00:00Z") : new Date(start);
  if (props.grain === "month") end.setUTCMonth(end.getUTCMonth() + 1);
  else end.setUTCDate(end.getUTCDate() + (props.grain === "week" ? 7 : 1));
  return { period_start: start.toISOString().slice(0, 10), period_end_exclusive: end.toISOString().slice(0, 10) };
});
function clear() {
  controller?.abort(); pending.value = false; result.value = null; error.value = "";
}
watch(() => props.rules, entries => {
  if (!entries.some(r => r.rule_id === selected.value && r.can_execute))
    selected.value = (entries.find(r => r.can_execute && r.rule_id === "period_sales_volume") ?? entries.find(r => r.can_execute))?.rule_id ?? "";
}, { immediate: true });
watch([selected, day, weekStart, startMonth, endMonth, () => props.grain], clear, { flush: "sync" });
onBeforeUnmount(clear);
async function query() {
  const binding = rule.value;
  if (!binding?.can_execute || !period.value || pending.value || props.checking) return;
  clear();
  const active = controller = new AbortController();
  pending.value = true;
  const request: PeriodDataQuery = {
    ...period.value, schema_version: "period-data-query.v1", rule_id: binding.rule_id as PeriodRuleId,
    rule_version: binding.rule_version, definition_hash: binding.definition_hash, granularity: props.grain,
  };
  try {
    const response = await dataPlatformApi.period(request, active.signal);
    if (active.signal.aborted) return;
    if (response.schema_version !== "period-data-result.v1" || response.rule_id !== request.rule_id
      || response.source_id !== binding.source_id || response.definition_hash !== request.definition_hash
      || response.granularity !== request.granularity || response.period_start !== request.period_start
      || response.period_end_exclusive !== request.period_end_exclusive)
      throw new Error("数据回执与查询条件不一致，请刷新规则列表。");
    result.value = response;
  } catch (caught) {
    if (active.signal.aborted) return;
    error.value = caught instanceof IdentityApiError && [401, 403].includes(caught.status)
      ? "当前账号没有该查询权限。"
      : caught instanceof IdentityApiError && caught.status === 409
      ? "规则或快照已更新，请刷新后重新查询。"
      : caught instanceof Error && /[\u4e00-\u9fff]/.test(caught.message)
      ? caught.message : "本次未能核验最新数据，请检查所选期间及业务接口。";
  } finally {
    if (!active.signal.aborted) pending.value = false;
  }
}
</script>

<template>
  <form class="period-filters" aria-label="期间查询" @submit.prevent="query">
    <label v-if="rules.length > 1">查询指标<AppSelect v-model="selected" :options="options" aria-label="查询指标" /></label>
    <template v-if="grain === 'month'">
      <label>开始月份<AppDatePicker v-model="startMonth" month-only aria-label="开始月份" /></label>
      <label>结束月份<AppDatePicker v-model="endMonth" month-only aria-label="结束月份" /></label>
    </template>
    <label v-else-if="grain === 'week'" class="period-week">统计周<AppDatePicker v-model="weekStart" week-only aria-label="统计周" /></label>
    <label v-else>业务日期<AppDatePicker v-model="day" aria-label="业务日期" /></label>
    <BiQueryButton :disabled="!rule?.can_execute || !period || pending || checking">{{ pending ? '正在核验…' : '查询数据' }}</BiQueryButton>
  </form>
  <p v-if="!rules.some(r => r.can_execute)" role="status">期间查询尚未就绪，请核对业务接口绑定和规则状态。</p>
  <p v-if="error" role="alert">{{ error }}</p>
  <section v-if="result" class="period-result" aria-live="polite">
    <h2>{{ result.title }} · {{ { day: '日分析', week: '周趋势', month: '月度趋势' }[grain] }}</h2>
    <p v-for="line in result.summary" :key="line">{{ line }}</p>
    <figure v-if="grain !== 'day' && result.rows.some(row => row.bar_percent !== null)" class="period-trend" aria-label="期间分布，数值见下表">
      <div v-for="row in result.rows" :key="row.label" class="period-point" :title="row.label + ' · ' + row.cells[0]">
        <div class="period-track"><i v-if="row.bar_percent !== null" :style="{ height: row.bar_percent + '%' }" /></div>
        <small>{{ grain === 'week' ? row.label.slice(5) : row.label }}</small>
      </div>
    </figure>
    <div v-if="result.rows.length" class="period-table"><table>
      <thead><tr><th v-for="column in result.columns" :key="column" scope="col">{{ column }}</th></tr></thead>
      <tbody><tr v-for="row in result.rows" :key="row.label"><th scope="row">{{ row.label }}
        <span v-if="grain === 'day' && result.rule_id === 'period_sales_volume' && row.bar_percent !== null"
          class="grade-bar" aria-hidden="true" :style="{ width: row.bar_percent + '%' }" /></th>
        <td v-for="(cell, index) in row.cells" :key="index">{{ cell }}</td></tr></tbody>
    </table></div>
    <details><summary>数据来源与核验时间</summary>
      <p>{{ { created: '首次生成快照', reused: '已核验，数据未变', updated: '已更新快照' }[result.snapshot_state] }} · {{ new Date(result.verified_at).toLocaleString() }}</p>
      <p>数据截止 {{ new Date(result.data_as_of).toLocaleString() }} · 来源 {{ result.source_id }} · 版本 {{ result.data_version }}</p>
      <p>查询回执 {{ result.receipt_id }}</p>
    </details>
  </section>
</template>

<style scoped>
.period-filters, .period-result { padding: var(--sp-4); border: 1px solid var(--c-border); border-radius: var(--r-lg); }
.period-filters { display: flex; align-items: end; flex-wrap: wrap; gap: var(--sp-4); }
label { display: grid; gap: var(--sp-2); min-width: 12rem; }
.period-week { width: min(18rem, 100%); }
.period-result { display: grid; gap: var(--sp-3); }
h2, p { margin: 0; }
.period-table { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { padding: var(--sp-2); text-align: right; border-bottom: 1px solid var(--c-border); }
th:first-child { text-align: left; }
details { color: var(--c-text-sub); }
.grade-bar, .period-track i { display: block; background: var(--c-brand-link); border-radius: 3px; }
.grade-bar { height: 4px; margin-top: var(--sp-1); }
.period-trend { display: flex; align-items: end; gap: var(--sp-2); overflow-x: auto; margin: var(--sp-3) 0; }
.period-point { min-width: 3rem; flex: 1; text-align: center; }
.period-track { height: 6rem; display: flex; align-items: end; justify-content: center; border-bottom: 1px solid var(--c-border); }
.period-track i { width: min(68%, 3rem); }
small { color: var(--c-text-sub); }

</style>
