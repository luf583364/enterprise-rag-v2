<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { ArrowUpRight, Globe2, RefreshCw, Search, ShieldCheck } from "@lucide/vue";
import type { EChartsCoreOption } from "echarts/core";
import type { ForeignTradeSnapshot, TradeBuyer, TradeCohort } from "@shared/foreignTrade";
import { foreignTradeApi } from "@/api/foreignTrade";
import { IdentityApiError } from "@/api/identity";
import { useAuthStore } from "@/stores/auth";
import { useColorTheme } from "@/composables/useColorTheme";
import ChartPanel from "@/modules/console/components/ChartPanel.vue";

const auth = useAuthStore();
const { colorTheme } = useColorTheme();
const snapshot = ref<ForeignTradeSnapshot | null>(null);
const cohortId = ref<TradeCohort["id"]>("raw_material_candidate");
const search = ref("");
const selectedBuyer = ref<TradeBuyer | null>(null);
const error = ref("");
const loading = ref(false);
let controller: AbortController | undefined;
let accessController: AbortController | undefined;
let timer: ReturnType<typeof setInterval> | undefined;
let disposed = false;
const canRead = computed(() => auth.isAuthenticated && auth.hasCapability("system.platform.manage"));
const cohort = computed(() => snapshot.value?.cohorts.find(item => item.id === cohortId.value));
const buyers = computed(() => cohort.value?.buyers.filter(buyer => buyer.name.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase())) ?? []);
const number = (value: number) => value.toLocaleString("zh-CN");
const generatedAt = computed(() => snapshot.value ? new Date(snapshot.value.generated_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false }) : "");
const colors = computed(() => {
  void colorTheme.value;
  const css = getComputedStyle(document.documentElement);
  return { brand: css.getPropertyValue("--c-brand").trim(), text: css.getPropertyValue("--c-text-sub").trim(), border: css.getPropertyValue("--c-border").trim() };
});
const chart = computed<EChartsCoreOption>(() => ({
  animation: false, color: [colors.value.brand],
  tooltip: { trigger: "axis", confine: true, renderMode: "richText" },
  grid: { top: 20, left: 12, right: 20, bottom: 12, containLabel: true },
  xAxis: { type: "category", data: cohort.value?.months.map(item => item.month) ?? [], axisLabel: { color: colors.value.text }, axisTick: { show: false } },
  yAxis: { type: "value", minInterval: 1, axisLabel: { color: colors.value.text }, splitLine: { lineStyle: { color: colors.value.border, type: "dashed" } } },
  series: [{ name: "来源记录数", type: "bar", barMaxWidth: 24, data: cohort.value?.months.map(item => item.records) ?? [], itemStyle: { borderRadius: [3, 3, 0, 0] } }],
}));

function clear(): void {
  controller?.abort();
  snapshot.value = null;
  selectedBuyer.value = null;
  loading.value = false;
}
async function showBuyer(buyer: TradeBuyer): Promise<void> {
  selectedBuyer.value = selectedBuyer.value?.key === buyer.key ? null : buyer;
  await nextTick();
  if (selectedBuyer.value) {
    const target = document.getElementById("trade-evidence");
    target?.scrollIntoView({ block: "start" });
    target?.focus({ preventScroll: true });
  }
}
function errorMessage(caught: unknown): string {
  if (caught instanceof IdentityApiError) {
    if ([401, 403].includes(caught.status)) return "当前账号没有外贸数据访问权限，请重新登录或联系管理员。";
    if (caught.status === 503) return "外贸快照暂不可用。请确认预处理已完成、看板已启用，或联系管理员检查服务。";
  }
  return "外贸数据读取失败，请重试。";
}
async function load(): Promise<void> {
  clear(); error.value = "";
  if (!canRead.value) return;
  const pending = controller = new AbortController();
  const identity = auth.identityRevision;
  const revision = auth.accessContext?.authorization_revision;
  loading.value = true;
  try {
    const response = await foreignTradeApi.snapshot(pending.signal);
    if (pending.signal.aborted || disposed || identity !== auth.identityRevision || revision !== auth.accessContext?.authorization_revision) return;
    if (response.snapshot.schema_version !== "foreign-trade-snapshot.v1" || response.snapshot.source_id !== "foreign_trade_local") throw new Error("snapshot mismatch");
    snapshot.value = response.snapshot;
  } catch (caught) {
    if (!pending.signal.aborted) error.value = errorMessage(caught);
  } finally {
    if (!pending.signal.aborted) loading.value = false;
  }
}
async function recheckAccess(): Promise<void> {
  if (disposed || accessController || !auth.isAuthenticated) return;
  const pending = accessController = new AbortController();
  const revision = auth.accessContext?.authorization_revision;
  const timeout = setTimeout(() => pending.abort(), 10_000);
  try {
    await auth.loadAccessContext({ signal: pending.signal, silent: true });
    if (pending.signal.aborted) throw new Error("access check timeout");
    if (!canRead.value || revision !== auth.accessContext?.authorization_revision) clear();
  } catch {
    clear();
    error.value = "无法确认当前访问权限，已清除数据，请重新加载。";
  } finally {
    clearTimeout(timeout); accessController = undefined;
  }
}
watch(cohortId, () => { selectedBuyer.value = null; search.value = ""; });
watch([() => auth.identityRevision, () => auth.accessContext?.authorization_revision, canRead], () => clear(), { flush: "sync" });
onMounted(() => {
  void load();
  window.addEventListener("focus", recheckAccess);
  timer = setInterval(recheckAccess, 60_000);
});
onBeforeUnmount(() => {
  disposed = true; clear(); accessController?.abort();
  clearInterval(timer); window.removeEventListener("focus", recheckAccess);
});
</script>

<template>
  <main class="trade-page" :aria-busy="loading">
    <header class="trade-header">
      <div><p class="trade-eyebrow"><Globe2 :size="15" aria-hidden="true" /> 市场与客户观察</p><h1>外贸数据库</h1><p>从采购记录寻找客户线索，用原始证据判断跟进价值。</p></div>
      <button class="trade-button" type="button" :disabled="loading || !canRead" @click="load"><RefreshCw :size="16" aria-hidden="true" />{{ loading ? '正在读取' : '刷新快照' }}</button>
    </header>
    <p v-if="!canRead" class="trade-state" role="status">外贸数据目前仅向系统管理员开放。</p>
    <p v-else-if="error" class="trade-state trade-error" role="alert">{{ error }}</p>
    <p v-else-if="loading" class="trade-state" role="status">正在读取已完成的外贸分析快照…</p>
    <template v-else-if="snapshot && cohort">
      <div class="trade-provenance"><span><ShieldCheck :size="15" aria-hidden="true" /> 本地已采集 {{ number(snapshot.records) }} 条</span><span>{{ snapshot.period_start ?? '日期缺失' }} — {{ snapshot.period_end ?? '日期缺失' }}</span><span>处理时间 {{ generatedAt }}（北京时间）</span></div>
      <section class="trade-scope" aria-label="选择产品候选范围">
        <button v-for="item in snapshot.cohorts" :key="item.id" type="button" :aria-pressed="cohortId === item.id" @click="cohortId = item.id">
          <span>{{ item.label }}</span><strong>{{ number(item.records) }} <small>条</small></strong>
        </button>
      </section>
      <div class="trade-context"><strong>{{ cohort.label }}</strong><p>{{ cohortId === 'raw_material_candidate' ? '先核查近期有原料候选记录的采购方，再确认真实商业角色和采购需求。' : cohortId === 'finished_product_candidate' ? '制品进口方可作下游需求线索，不能直接认定为 PP 原料采购客户。' : '此范围用于检查数据质量；完成复核后再用于客户跟进判断。' }}</p></div>
      <section class="trade-metrics" aria-label="当前范围指标">
        <article><span>候选采购方</span><strong>{{ number(cohort.buyer_count) }}</strong><small>平台 ID 优先，名称匹配补充</small></article>
        <article><span>跨月活跃采购方</span><strong>{{ number(cohort.repeat_buyers) }}</strong><small>至少两个自然月出现记录</small></article>
        <article><span>来源记录数</span><strong>{{ number(cohort.records) }}</strong><small>保留主分单，不等于独立订单</small></article>
        <article><span>缺少采购方身份</span><strong>{{ number(cohort.missing_buyer) }}</strong><small>这些记录不进入采购方名单</small></article>
      </section>
      <div class="trade-analysis">
        <section class="trade-panel">
          <header><div><h2>采购记录节奏</h2><p>{{ cohort.label }} · 来源日期按月观察 · 单位：条</p></div><span class="trade-tag">局部样本</span></header>
          <ChartPanel title="月度来源记录数" unit="条" :option="chart" :height="240" :empty="!cohort.months.length" />
          <p class="trade-note">首尾月可能不完整，未采集月份不补零。日期缺失 {{ number(cohort.missing_date) }} 条。</p>
          <details><summary>查看精确月度数据</summary><div class="trade-month-table"><table><thead><tr><th>月份</th><th>记录数 / 条</th></tr></thead><tbody><tr v-for="month in cohort.months" :key="month.month"><td>{{ month.month }}</td><td>{{ number(month.records) }}</td></tr></tbody></table></div></details>
        </section>
        <aside class="trade-panel trade-guide">
          <header><div><h2>从线索到可跟进客户</h2><p>先验证三件事</p></div><ArrowUpRight :size="21" aria-hidden="true" /></header>
          <ol><li><strong>是不是目标产品</strong><p>核对描述、HS 和材料证据，优先排除混装或冲突记录。</p></li><li><strong>是不是实际采购方</strong><p>收货方可能是货代；平台 ID 或名称匹配不代表企业身份已核实。</p></li><li><strong>是否持续出现采购信号</strong><p>结合最近记录与活跃月份判断跟进时机，不把记录数当成采购吨数。</p></li></ol>
          <p class="trade-note">本页不生成客户评分、采购金额或 PP 消耗量。</p>
        </aside>
      </div>
      <section class="trade-panel trade-buyers">
        <header><div><h2>值得核查的采购方</h2><p>按最近记录日期、记录数排序 · 当前范围前 {{ cohort.displayed_buyers }} 个候选 · 搜索仅覆盖此列表</p></div><label class="trade-search"><Search :size="16" aria-hidden="true" /><input v-model="search" aria-label="搜索当前候选名单" placeholder="搜索当前名单中的企业" type="search" /></label></header>
        <p v-if="!buyers.length" class="trade-state" role="status">{{ search ? '当前候选名单没有匹配项；这不代表全量数据中不存在该企业。' : '此范围没有可识别的采购方记录。' }}</p>
        <div v-else class="trade-table-wrap"><table>
          <thead><tr><th>采购方 / 身份依据</th><th>最近记录</th><th>活跃月数</th><th>记录数 / 条</th><th>关联供应方</th><th>核查证据</th></tr></thead>
          <tbody><tr v-for="buyer in buyers" :key="buyer.key" :class="{ selected: selectedBuyer?.key === buyer.key }">
            <td><strong>{{ buyer.name }}</strong><small>{{ buyer.identity_basis === 'id' ? '平台 ID 分组' : '名称匹配候选' }}<span v-if="buyer.logistics_hint"> · 有物流名称线索</span></small></td>
            <td>{{ buyer.last_date ?? '未提供' }}</td><td>{{ buyer.active_months }}</td><td>{{ number(buyer.records) }}</td><td>{{ buyer.supplier_count }}</td>
            <td><button type="button" :aria-expanded="selectedBuyer?.key === buyer.key" aria-controls="trade-evidence" @click="showBuyer(buyer)">{{ selectedBuyer?.key === buyer.key ? '收起' : '查看记录' }}</button></td>
          </tr></tbody>
        </table></div>
      </section>
      <section v-if="selectedBuyer" id="trade-evidence" class="trade-panel trade-evidence" aria-live="polite" tabindex="-1">
        <header><div><p class="trade-eyebrow">采购方证据</p><h2>{{ selectedBuyer.name }}</h2><p>首次观察 {{ selectedBuyer.first_date ?? '未知' }} · 最近观察 {{ selectedBuyer.last_date ?? '未知' }} · 下列为最近 {{ selectedBuyer.evidence.length }} 条记录</p></div><button class="trade-button" type="button" @click="selectedBuyer = null">收起证据</button></header>
        <details><summary>查看该采购方的月度记录</summary><div class="trade-month-table"><table><thead><tr><th>月份</th><th>记录数 / 条</th></tr></thead><tbody><tr v-for="month in selectedBuyer.months" :key="month.month"><td>{{ month.month }}</td><td>{{ number(month.records) }}</td></tr></tbody></table></div></details>
        <article v-for="item in selectedBuyer.evidence" :key="item.record_id">
          <div><strong>{{ item.date ?? '日期缺失' }}</strong><span>{{ item.product }} · HS {{ item.hs_code || '未提供' }}</span></div>
          <p>{{ item.description || '来源未提供商品描述' }}</p>
          <small>供应方：{{ item.supplier }} · 提单号：{{ item.bill || '未提供' }}</small>
          <small>记录 ID：{{ item.record_id }} · 原始数组索引：{{ item.source_index }}（从 0 开始）</small>
        </article>
      </section>
      <details class="trade-panel trade-limitations"><summary>统计口径、来源与限制</summary><ul><li v-for="note in snapshot.limitations" :key="note">{{ note }}</li></ul><p>源文件：{{ snapshot.source_file }}</p><p>源文件 SHA256：<code>{{ snapshot.source_sha256 }}</code></p><p>规则版本：<code>{{ snapshot.rule_hash }}</code></p><p>快照版本：<code>{{ snapshot.snapshot_id }}</code></p></details>
    </template>
  </main>
</template>

<style scoped>
.trade-page { padding: 28px 32px 40px; color: var(--c-text); display: grid; gap: 20px; }
.trade-header,.trade-panel>header { display: flex; justify-content: space-between; align-items: center; gap: 20px; }
h1,h2,p { margin: 0; } h1 { font-size: 27px; letter-spacing: -.7px; margin: 6px 0; } h2 { font-size: 17px; }
.trade-header p,.trade-panel header p { color: var(--c-text-sub); font-size: 13px; line-height: 1.7; }
.trade-eyebrow { display: flex; align-items: center; gap: 7px; font-size: 12px; color: var(--c-brand)!important; }
button,input { font: inherit; } button { cursor: pointer; } button:disabled { opacity: .55; cursor: wait; }
.trade-button { display: inline-flex; gap: 8px; align-items: center; justify-content: center; padding: 10px 15px; border: 1px solid var(--c-border-strong); border-radius: 8px; background: var(--c-surface); color: var(--c-text); white-space: nowrap; }
button:focus-visible,input:focus-visible,summary:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 3px; }
.trade-provenance { display: flex; flex-wrap: wrap; gap: 12px 24px; align-items: center; font-size: 12px; color: var(--c-text-sub); }
.trade-provenance span:first-child { display: inline-flex; gap: 7px; align-items: center; color: var(--c-brand); }
.trade-scope { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); gap: 1px; background: var(--c-border); border: 1px solid var(--c-border); border-radius: 10px; overflow: hidden; }
.trade-scope button { background: var(--c-surface); color: var(--c-text-sub); padding: 15px 20px; border: 0; text-align: left; border-bottom: 3px solid transparent; }
.trade-scope button[aria-pressed=true] { background: var(--c-brand-soft); color: var(--c-brand); border-bottom-color: var(--c-brand); }
.trade-scope span { display: block; font-size: 13px; margin-bottom: 7px; }.trade-scope strong { font-size: 22px; font-variant-numeric: tabular-nums; }.trade-scope small { font-size: 12px; font-weight: 400; }
.trade-context { display: flex; gap: 14px; align-items: baseline; font-size: 13px; line-height: 1.7; }.trade-context strong { color: var(--c-brand); white-space: nowrap; }.trade-context p { color: var(--c-text-sub); }
.trade-metrics { display: grid; grid-template-columns: repeat(4,minmax(0,1fr)); border-bottom: 1px solid var(--c-border); padding-bottom: 22px; }
.trade-metrics article { display: grid; gap: 8px; padding: 0 22px; border-left: 1px solid var(--c-border); }.trade-metrics article:first-child { padding-left: 0; border: 0; }
.trade-metrics span,.trade-metrics small { font-size: 12px; color: var(--c-text-sub); }.trade-metrics strong { font-size: 30px; font-weight: 600; font-variant-numeric: tabular-nums; }
.trade-analysis { display: grid; grid-template-columns: minmax(0,1.8fr) minmax(280px,1fr); gap: 20px; }
.trade-panel { border: 1px solid var(--c-border); border-radius: 10px; background: var(--c-surface); padding: 20px 22px; min-width: 0; }
.trade-tag { background: var(--c-surface-2); color: var(--c-text-sub); padding: 4px 8px; border-radius: 5px; white-space: nowrap; font-size: 12px; }
.trade-note { font-size: 12px; color: var(--c-text-sub); line-height: 1.7; }
.trade-guide ol { padding: 0 0 0 22px; margin: 24px 0 18px; }.trade-guide li { padding-left: 7px; margin-bottom: 19px; font-size: 13px; }.trade-guide li::marker { color: var(--c-brand); font-weight: 600; }.trade-guide li p { color: var(--c-text-sub); margin-top: 6px; line-height: 1.8; }
.trade-search { display: flex; align-items: center; gap: 8px; border: 1px solid var(--c-border-strong); padding: 8px 11px; border-radius: 7px; color: var(--c-text-sub); }.trade-search input { border: 0; outline: none; background: transparent; color: var(--c-text); width: 210px; font-size: 13px; }
.trade-table-wrap { margin-top: 20px; overflow: auto; max-height: 560px; }table { border-collapse: collapse; width: 100%; font-size: 13px; text-align: left; }th { color: var(--c-text-sub); background: var(--c-surface-2); font-weight: 500; white-space: nowrap; position: sticky; top: 0; }td,th { padding: 13px 12px; border-bottom: 1px solid var(--c-border); }td { font-variant-numeric: tabular-nums; }td:first-child { min-width: 250px; max-width: 460px; overflow-wrap: anywhere; }td small { display: block; color: var(--c-text-sub); font-size: 11px; margin-top: 5px; }td button { border: 0; color: var(--c-brand); background: transparent; white-space: nowrap; padding: 6px; }.selected { background: var(--c-brand-soft); }
.trade-evidence article { border-top: 1px solid var(--c-border); padding-top: 18px; margin-top: 18px; }.trade-evidence article div { display: flex; gap: 18px; font-size: 13px; }.trade-evidence article p { margin: 12px 0; line-height: 1.8; overflow-wrap: anywhere; font-size: 13px; }.trade-evidence small { display: block; color: var(--c-text-sub); margin-top: 6px; overflow-wrap: anywhere; }
summary { cursor: pointer; font-size: 13px; color: var(--c-brand); padding: 10px 0; }.trade-limitations { color: var(--c-text-sub); font-size: 12px; line-height: 1.9; }.trade-limitations p { overflow-wrap: anywhere; }code { font-size: 11px; }.trade-month-table { max-height: 230px; overflow: auto; }.trade-state { background: var(--c-surface); padding: 28px; border: 1px solid var(--c-border); border-radius: 8px; color: var(--c-text-sub); }.trade-error { color: var(--c-danger); }
@media(max-width:1100px) { .trade-analysis { grid-template-columns: 1fr; }.trade-guide ol { display: grid; grid-template-columns: repeat(3,1fr); gap: 24px; }.trade-panel>header { flex-wrap: wrap; } }
@media(max-width:700px) { .trade-page { padding: 18px 14px; gap: 16px; }.trade-header { align-items: flex-start; }h1 { font-size: 22px; }.trade-scope,.trade-metrics { grid-template-columns: repeat(2,minmax(0,1fr)); }.trade-metrics { gap: 20px; }.trade-metrics article { padding: 0 12px; }.trade-scope button { padding: 12px; }.trade-panel { padding: 16px; }.trade-guide ol { display: block; }.trade-context { display: block; }.trade-search,.trade-search input { width: 100%; }.trade-evidence article div { flex-wrap: wrap; } }
</style>
