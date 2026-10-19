<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { dataPlatformApi, type DataQueryRule } from "@/api/dataPlatform";
import { IdentityApiError } from "@/api/identity";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import SalesBiDashboard from "@/components/delivery/SalesBiDashboard.vue";
import { RefreshCw } from "@lucide/vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import { useAuthStore } from "@/stores/auth";
import type { SalesDataQueryResponseV1, SalesDataRuleId } from "@shared/dataPlatform";

const auth = useAuthStore();
const rules = ref<DataQueryRule[]>([]);
const selectedId = ref("");
const startMonth = ref("2025-01");
const endMonth = ref("2025-12");
const result = ref<SalesDataQueryResponseV1 | null>(null);
const error = ref("");
const loading = ref(false);
const querying = ref(false);
const checkingAccess = ref(false);
let listController: AbortController | undefined;
let queryController: AbortController | undefined;
let accessController: AbortController | undefined;
let disposed = false;
const salesRules: readonly string[] = ["sales_order_count", "sales_amount_total", "sales_actual_payable_total"];
const canRead = computed(() => auth.isAuthenticated && auth.hasCapability("business.analytics.execute"));
const selected = computed(() => rules.value.find(rule => rule.rule_id === selectedId.value));
const options = computed(() => rules.value.map(rule => ({
  value: rule.rule_id, label: `${rule.display_name}${rule.can_execute ? "" : " · 暂不可查询"}`,
  disabled: !rule.can_execute,
})));
const validPeriod = computed(() => /^202[45]-(0[1-9]|1[0-2])$/.test(startMonth.value)
  && /^202[45]-(0[1-9]|1[0-2])$/.test(endMonth.value) && startMonth.value <= endMonth.value);
const canQuery = computed(() => canRead.value && selected.value?.can_execute && validPeriod.value && !loading.value && !querying.value && !checkingAccess.value);
const hasMonthlySummary = computed(() => result.value?.answer_view.blocks.some(block => block.kind === "metric_grid" && block.items.some(item => item.metric_id === "monthly_summary.mean")));

function selectPeriod(start: string, end: string): void {
  startMonth.value = start; endMonth.value = end;
  void queryData();
}

function clearResult(): void {
  queryController?.abort();
  result.value = null;
  querying.value = false;
  error.value = "";
}

function message(caught: unknown): string {
  if (caught instanceof IdentityApiError && [401, 403].includes(caught.status)) {
    return "登录已失效或当前账号没有此规则的查询权限，请重新登录或联系管理员。";
  }
  if (caught instanceof IdentityApiError && caught.status === 409) return "规则已更新，请刷新规则列表后重新查询。";
  if (caught instanceof IdentityApiError && caught.status === 503) return "数据服务暂不可用，请联系管理员核对服务启用状态和数据来源后重试。";
  if (caught instanceof IdentityApiError && caught.message === "data_query_rule_disabled") return "此查询规则已停用，请刷新规则列表后重新选择。";
  if (caught instanceof IdentityApiError && caught.message === "data_query_rule_not_ready") return "此查询规则的数据来源尚未就绪，请联系管理员核对后重试。";
  return caught instanceof Error ? caught.message : "销售数据查询失败，请稍后重试。";
}

async function loadRules(): Promise<void> {
  accessController?.abort(); accessController = undefined; checkingAccess.value = false;
  listController?.abort();
  clearResult();
  rules.value = [];
  selectedId.value = "";
  loading.value = false;
  if (!canRead.value) return;
  const controller = listController = new AbortController();
  loading.value = true;
  try {
    const entries = await dataPlatformApi.rules(controller.signal);
    if (controller.signal.aborted) return;
    rules.value = entries.filter(rule => salesRules.includes(rule.rule_id));
    selectedId.value = rules.value.find(rule => rule.rule_id === "sales_amount_total" && rule.can_execute)?.rule_id
      ?? rules.value.find(rule => rule.can_execute)?.rule_id ?? "";
  } catch (caught) {
    if (!controller.signal.aborted) error.value = message(caught);
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

async function queryData(): Promise<void> {
  if (!canQuery.value || !selected.value) return;
  clearResult();
  const rule = selected.value;
  const [endYear, endNumber] = endMonth.value.split("-").map(Number);
  const input = {
    schema_version: "sales-data-query.v1" as const,
    rule_id: rule.rule_id as SalesDataRuleId, rule_version: rule.rule_version,
    definition_hash: rule.definition_hash,
    period_start: `${startMonth.value}-01`,
    period_end_exclusive: `${endNumber === 12 ? endYear + 1 : endYear}-${String(endNumber === 12 ? 1 : endNumber + 1).padStart(2, "0")}-01`,
    granularity: "month" as const,
  };
  const controller = queryController = new AbortController();
  querying.value = true;
  try {
    const response = await dataPlatformApi.query(input, controller.signal);
    if (controller.signal.aborted) return;
    if (response.schema_version !== "sales-data-result.v1" || response.rule_id !== input.rule_id
      || response.rule_version !== input.rule_version || response.period_start !== input.period_start
      || response.definition_hash !== input.definition_hash
      || response.period_end_exclusive !== input.period_end_exclusive || response.source_id !== rule.source_id
      || response.granularity !== input.granularity || response.answer_view.schema_version !== "answer-view-model.v2") {
      throw new Error("查询结果与当前规则或期间不一致，已停止展示，请刷新后重试。");
    }
    result.value = response;
  } catch (caught) {
    if (!controller.signal.aborted) error.value = message(caught);
  } finally {
    if (!controller.signal.aborted) querying.value = false;
  }
}

async function recheckAccess(): Promise<void> {
  if (disposed || checkingAccess.value || loading.value || !auth.isAuthenticated) return;
  const controller = accessController = new AbortController();
  const identity = auth.identityRevision;
  const authority = auth.accessContext?.authorization_revision;
  const previousRule = selected.value;
  checkingAccess.value = true;
  let timedOut = false;
  const timeout = setTimeout(() => { timedOut = true; controller.abort(); }, 10_000);
  try {
    await auth.loadAccessContext({ signal: controller.signal, silent: true });
    if (controller.signal.aborted || disposed) return;
    if (identity !== auth.identityRevision || !canRead.value) {
      clearResult(); rules.value = []; selectedId.value = "";
      error.value = "当前登录身份或查询权限已变化，请重新登录或联系管理员。";
      return;
    }
    const entries = await dataPlatformApi.rules(controller.signal);
    if (controller.signal.aborted || disposed) return;
    const fresh = entries.find(rule => rule.rule_id === selectedId.value);
    const unchanged = previousRule && fresh?.can_execute && previousRule.rule_id === selectedId.value
      && previousRule.definition_hash === fresh.definition_hash && previousRule.revision === fresh.revision
      && previousRule.source_id === fresh.source_id && previousRule.source_version === fresh.source_version
      && authority === auth.accessContext?.authorization_revision;
    rules.value = entries.filter(rule => salesRules.includes(rule.rule_id));
    if (!unchanged) {
      clearResult();
      if (!fresh) selectedId.value = "";
      if (previousRule) error.value = "规则或查询权限已更新，原结果已清除，请核对规则后重新查询。";
    }
  } catch (caught) {
    if (!controller.signal.aborted && !disposed) {
      clearResult(); rules.value = []; selectedId.value = ""; error.value = message(caught);
    }
  } finally {
    clearTimeout(timeout);
    if (accessController === controller) {
      checkingAccess.value = false;
      if (timedOut && !disposed) {
        clearResult(); rules.value = []; selectedId.value = "";
        error.value = "查询权限复核超时，原结果已清除，请刷新规则列表后重试。";
      }
    }
  }
}

function recheckVisibleAccess(): void {
  if (document.visibilityState !== "hidden") void recheckAccess();
}

watch([selectedId, startMonth, endMonth], clearResult, { flush: "sync" });
watch([() => auth.identityRevision, () => auth.accessContext?.authorization_revision, canRead],
  () => { if (!checkingAccess.value) void loadRules(); }, { immediate: true, flush: "sync" });
onMounted(() => {
  if (typeof window === "undefined") return;
  window.addEventListener("focus", recheckVisibleAccess);
  document.addEventListener("visibilitychange", recheckVisibleAccess);
});
onBeforeUnmount(() => {
  disposed = true; accessController?.abort(); listController?.abort(); clearResult();
  if (typeof window !== "undefined") {
    window.removeEventListener("focus", recheckVisibleAccess);
    document.removeEventListener("visibilitychange", recheckVisibleAccess);
  }
});
</script>

<template>
  <main class="sales-bi" aria-labelledby="sales-bi-title">
    <header class="sales-bi__header">
      <div>
        <p class="eyebrow">知识与数据 / 销售 BI</p><h1 id="sales-bi-title">销售分析</h1>
        <p>查看销售规模、阶段变化与值得关注的月份。</p>
      </div>
      <button type="button" :disabled="!canRead || loading" @click="loadRules"><RefreshCw :size="15" />刷新规则列表</button>
    </header>
    <form v-if="canRead" class="sales-bi__controls" aria-label="销售数据筛选" @submit.prevent="queryData">
      <label class="sales-bi__rule">查询规则<AppSelect v-model="selectedId" :options="options" aria-label="查询规则" placeholder="暂无可查询规则" :disabled="loading || !rules.length" /></label>
      <label class="sales-bi__month">开始月份<AppDatePicker v-model="startMonth" month-only min="2024-01" max="2025-12" aria-label="开始月份" /></label>
      <label class="sales-bi__month">结束月份（含当月）<AppDatePicker v-model="endMonth" month-only min="2024-01" max="2025-12" aria-label="结束月份（含当月）" /></label>
      <button type="submit" class="sales-bi__query" :disabled="!canQuery">{{ querying ? "查询中…" : "查询数据" }}</button>
      <div class="sales-bi__shortcuts" aria-label="快捷期间"><button type="button" :disabled="querying || !selected?.can_execute" @click="selectPeriod(`${startMonth.slice(0, 4)}-01`, `${startMonth.slice(0, 4)}-12`)">全年</button><button type="button" :disabled="querying || !selected?.can_execute" @click="selectPeriod(`${startMonth.slice(0, 4)}-01`, `${startMonth.slice(0, 4)}-06`)">上半年</button><button type="button" :disabled="querying || !selected?.can_execute" @click="selectPeriod(`${startMonth.slice(0, 4)}-07`, `${startMonth.slice(0, 4)}-12`)">下半年</button></div>
    </form>
    <p v-if="!canRead" class="sales-bi__state" role="alert">当前账号无权查询销售数据，请联系管理员。</p>
    <p v-else-if="error" class="sales-bi__state is-error" role="alert">{{ error }}</p>
    <p v-else-if="loading || querying" class="sales-bi__state" role="status">{{ loading ? '正在读取获准查询规则…' : '正在查询受控销售数据…' }}</p>
    <p v-else-if="checkingAccess && !result" class="sales-bi__state" role="status">正在复核查询权限…</p>
    <p v-else-if="!rules.length" class="sales-bi__state" role="status">暂无获准的销售查询规则，请联系管理员检查来源和规则授权。</p>
    <p v-else-if="!selected" class="sales-bi__state" role="status">销售规则暂未就绪或未启用，请联系管理员核对来源和规则状态。</p>
    <p v-else-if="!validPeriod" class="sales-bi__state is-error" role="alert">请选择 2024 年至 2025 年内的有效月份范围，开始月份不能晚于结束月份。</p>
    <p v-else-if="!result" class="sales-bi__state" role="status">请选择查询条件，点击“查询数据”后显示结果。</p>
    <details v-if="selected" class="sales-bi__context" aria-label="数据范围">
      <summary>{{ selected.display_name }} · {{ startMonth }} 至 {{ endMonth }}<span>查看数据范围与来源</span></summary>
      <strong>{{ selected.display_name }} · 规则 v{{ selected.rule_version }}</strong>
      <span>来源：{{ selected.source_id }} · 查询范围：{{ startMonth }} 至 {{ endMonth }}（含当月） · 按月汇总</span>
      <span>来源版本：{{ selected.source_version || '来源未提供' }} · 来源数据截止：{{ selected.data_as_of || '来源未提供' }}</span>
      <span v-if="result">数据截止：{{ result.answer_view.data_as_of || '来源未提供' }} · 请求编号：{{ result.request_id }}</span>
      <p>展示口径、单位与限制以服务返回的已验证结果为准。</p>
    </details>
    <section v-if="result" class="sales-bi__data" :aria-busy="checkingAccess" aria-label="销售数据结果">
      <SalesBiDashboard v-if="hasMonthlySummary" :view="result.answer_view" :metric-id="selectedId" :start-month="startMonth" :end-month="endMonth" @select-period="selectPeriod" />
      <AnswerViewRenderer v-else :view-model="result.answer_view" />
    </section>
  </main>
</template>

<style scoped>
.sales-bi { display: flex; flex-direction: column; gap: var(--sp-5); min-height: 100%; padding: var(--workspace-pad-y) var(--workspace-pad-x); background: transparent; }
.sales-bi__header, .sales-bi__controls { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-4); }
.sales-bi__header h1 { margin: var(--sp-1) 0 var(--sp-2); font-size: var(--text-title); }
p { margin: 0; }.eyebrow { color: var(--c-brand); font-weight: var(--weight-semibold); }
.sales-bi__header > div > p:last-child, .sales-bi__context > span, .sales-bi__context > p { color: var(--c-text-sub); font-size: var(--text-label); }
button, input { min-height: 40px; padding: var(--sp-2) var(--sp-4); border: 1px solid var(--c-border-strong); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text); font: inherit; }
button { display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2); cursor: pointer; white-space: nowrap; } button:disabled { opacity: .55; cursor: default; }
button:focus-visible, input:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.sales-bi__controls { flex-wrap: wrap; align-items: end; justify-content: flex-start; border: var(--panel-border); border-radius: var(--r-lg); background: var(--panel-bg); padding: var(--sp-4) var(--sp-5); }.sales-bi__controls label { display: grid; gap: var(--sp-2); font-size: var(--text-label); color: var(--c-text-sub); }.sales-bi__rule { flex: 1 1 240px; max-width: 420px; }
.sales-bi__query { background: var(--c-brand); color: var(--c-on-brand); border-color: var(--c-brand); }
.sales-bi__shortcuts { display: flex; gap: var(--sp-1); margin-left: auto; }.sales-bi__shortcuts button { border-color: transparent; background: transparent; padding-inline: var(--sp-3); font-size: var(--text-label); }.sales-bi__shortcuts button:hover:not(:disabled) { color: var(--c-brand); background: var(--c-brand-soft); }
.sales-bi__month { flex: 0 0 164px; }
.sales-bi__month :deep(.date-picker__trigger) { min-height: 40px; }
.sales-bi__context { color: var(--c-text-sub); font-size: var(--text-caption); }.sales-bi__context > summary { cursor: pointer; }.sales-bi__context > summary span { margin-left: var(--sp-4); color: var(--c-brand); }.sales-bi__context > span, .sales-bi__context > strong { display: block; margin-top: var(--sp-2); }.sales-bi__context > summary:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.sales-bi__state { padding: var(--sp-5); border: 1px solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); }.is-error { color: var(--c-danger); }
.sales-bi__data { min-width: 0; }
</style>
