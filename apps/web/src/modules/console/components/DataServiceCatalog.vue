<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ArrowRight, Search, Info, ListFilter, FileText } from "@lucide/vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import StatusBadge from "./StatusBadge.vue";
import { filterServices, hubStatuses, resourceName } from "../data/dataServiceCatalog";
import type { HubService, HubResource } from "../data/dataServiceCatalog";
import { hubStatuses as demoStatuses } from "../data/dataServiceDemo";

const props = defineProps<{ preview?: boolean; preset: { source: string; publication: string } | null; items: HubService[]; resources: HubResource[] }>();
function statusOf(value: string) { return props.preview ? demoStatuses[value as keyof typeof demoStatuses] ?? hubStatuses[value] : hubStatuses[value]; }
function sourceName(id: string) { return props.resources.find(item => item.id === id)?.name ?? resourceName(id); }
const search = ref("");
const source = ref("");
const capability = ref("");
const publication = ref("");
const selectedId = ref("");
const sourceOptions = computed(() => [{ value: "", label: "全部来源" }, ...props.resources.map(item => ({ value: item.id, label: item.name }))]);
const capabilityOptions = computed(() => [{ value: "", label: "全部能力" }, ...[...new Set(props.items.map(item => item.capability))].map(value => ({ value, label: value }))]);
const statusOptions = computed(() => [{ value: "", label: "全部状态" }, ...[...new Set(props.items.map(item => item.publication))].map(value => ({ value, label: statusOf(value).label }))]);
const services = computed(() => filterServices(props.items, search.value, source.value, capability.value, publication.value));
const selected = computed(() => services.value.find(item => item.id === selectedId.value) ?? services.value[0] ?? null);
function resetFilters(): void { search.value = ""; source.value = ""; capability.value = ""; publication.value = ""; }
watch(() => props.preset, preset => {
  if (!preset) return;
  resetFilters(); source.value = preset.source; publication.value = preset.publication;
}, { immediate: true });
</script>

<template>
  <div class="catalog-view">
    <div class="hub-panel catalog-filters">
      <label class="hub-search field-shell"><Search :size="17" aria-hidden="true" /><input v-model="search" type="search" aria-label="搜索服务" placeholder="搜索服务名称 / 能力 / 数据源" /></label>
      <label class="filter-field"><span>数据源</span><AppSelect v-model="source" :options="sourceOptions" aria-label="来源筛选" /></label>
      <label class="filter-field"><span>能力</span><AppSelect v-model="capability" :options="capabilityOptions" aria-label="能力类型筛选" /></label>
      <label class="filter-field"><span>状态</span><AppSelect v-model="publication" :options="statusOptions" aria-label="发布状态筛选" /></label>
      <button class="hub-text-button" type="button" @click="resetFilters">重置筛选</button>
    </div>
    <div class="catalog-layout">
      <section class="hub-panel service-list" aria-label="服务清单">
        <header class="hub-panel-header"><h2><ListFilter :size="18" />服务清单</h2><span class="hub-muted">{{ services.length }} / {{ items.length }} 项可见服务</span></header>
        <div class="hub-table-scroll" tabindex="0" role="region" aria-label="服务列表，可横向滚动">
          <table class="hub-table service-table"><caption class="hub-sr-only">选择服务行，右侧更新服务详情；{{ preview ? '当前为静态演示数据。' : '仅展示当前获准读取的发布元数据。' }}</caption>
            <thead><tr><th scope="col">服务名称 / 来源</th><th scope="col">能力类型</th><th scope="col">输入摘要</th><th scope="col">输出摘要</th><th scope="col">发布状态</th><th scope="col">版本</th><th scope="col">操作</th></tr></thead>
            <tbody><tr v-for="service in services" :key="service.id" :class="{ selected: selected?.id === service.id }" @click="selectedId = service.id">
              <th scope="row"><button class="service-choice" type="button" :aria-pressed="selected?.id === service.id" @click="selectedId = service.id"><span class="service-icon"><FileText :size="19" /></span><span><strong>{{ service.name }}</strong><small>{{ sourceName(service.resourceId) }}</small></span></button></th>
              <td>{{ service.capability }}</td><td>{{ service.input }}</td><td>{{ service.output }}</td>
              <td><StatusBadge :tone="statusOf(service.publication).tone">{{ statusOf(service.publication).label }}</StatusBadge></td><td class="version">{{ service.version }}</td>
              <td><button class="hub-text-button" type="button" :aria-label="`${service.name}详情`" @click="selectedId = service.id"><ArrowRight :size="16" /></button></td>
            </tr></tbody>
          </table>
        </div>
        <div v-if="!services.length" class="hub-empty" role="status"><Search :size="24" /><h3>没有匹配的可见服务</h3><p>调整关键词、来源、能力或发布状态。</p><button class="hub-button" type="button" @click="resetFilters">重置筛选，查看全部</button></div>
        <footer class="hub-panel-footer" aria-live="polite">共 {{ services.length }} 条记录<span>选择任意服务行查看详情</span></footer>
      </section>
      <aside class="hub-panel service-detail" aria-label="服务详情" aria-live="polite">
        <header class="hub-panel-header"><h2><FileText :size="18" />服务详情</h2><span class="hub-muted">{{ preview ? '演示数据' : '只读预览' }}</span></header>
        <div v-if="selected" class="service-detail-body">
          <div class="detail-title"><span class="service-icon large"><FileText :size="26" /></span><div><h3>{{ selected.name }}</h3><StatusBadge :tone="statusOf(selected.publication).tone">{{ statusOf(selected.publication).label }}</StatusBadge></div></div>
          <p class="description">{{ selected.description }}</p>
          <div class="detail-tags"><span>{{ sourceName(selected.resourceId) }}</span><span>{{ selected.capability }}</span><span>{{ selected.version }}</span></div>
          <dl class="identity-facts"><div><dt>服务标识</dt><dd><code>{{ selected.identity }}</code></dd></div><div><dt>运行验证</dt><dd>{{ hubStatuses[selected.verification].label }}</dd></div></dl>
          <dl class="identity-facts"><div><dt>规则启用</dt><dd>{{ selected.enabled }}</dd></div><div><dt>定义就绪</dt><dd>{{ selected.ready }}</dd></div><div><dt>来源配置就绪</dt><dd>{{ selected.sourceReady }}</dd></div><div><dt>来源版本</dt><dd>{{ selected.sourceVersion }}</dd></div><div><dt>业务数据截止</dt><dd>{{ selected.dataAsOf }}</dd></div><div><dt>定义 hash</dt><dd><code>{{ selected.definitionHash }}</code></dd></div><div><dt>验证证据</dt><dd>{{ selected.verificationBasis }}</dd></div></dl>
          <h4>输入摘要</h4><p class="inline-empty">{{ selected.input }}</p>
          <h4>输出摘要</h4><p class="inline-empty">{{ selected.output }}</p>
          <h4>当前限制</h4><p class="limitation" :class="{ failed: selected.publication === 'failed' }">{{ selected.limitation }}</p>
          <p class="demo-caption"><Info :size="15" />{{ preview ? '演示数据，待连接真实服务；不代表已发布或已验证。' : '管理员只读目录；不提供工具调用或执行授权。' }}</p>
        </div>
        <div v-else class="hub-empty"><FileText :size="26" /><h3>暂无可选服务</h3><p>清空筛选或检查目录分区状态。</p></div>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.catalog-filters { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding: 14px 16px; margin-bottom: 14px; }
.hub-search { flex: 1 1 260px; }
.filter-field { display: flex; align-items: center; gap: 8px; font-size: var(--text-label); color: var(--console-text-secondary); }
.filter-field :deep(.app-select) { width: 150px; }
.catalog-layout { display: grid; grid-template-columns: minmax(0, 1fr) 370px; align-items: start; gap: 14px; }
.service-list { min-width: 0; overflow: hidden; }
.service-table { min-width: 820px; }
.service-table th:first-child { min-width: 170px; }
.service-table td { max-width: 150px; }
.service-table tr.selected { background: var(--console-primary-soft); }
.service-table tbody tr { cursor: pointer; }
.service-choice { display: flex; align-items: center; gap: 10px; width: 100%; background: transparent; padding: 0; border: 0; text-align: left; font: inherit; color: inherit; cursor: pointer; }
.service-choice strong { display: block; font-size: var(--text-label); }
.service-choice small { display: block; margin-top: 5px; font-size: var(--text-caption); color: var(--console-text-secondary); font-weight: var(--weight-regular); }
.service-icon { display: inline-flex; align-items: center; justify-content: center; flex: none; width: 34px; height: 38px; border-radius: 8px; color: var(--console-primary-ink); background: var(--console-primary-soft); }
.service-icon.large { width: 48px; height: 52px; }
.version { white-space: nowrap; font-size: var(--text-caption); }
.service-detail { min-width: 0; }
.service-detail-body { padding: 0 16px 16px; }
.detail-title { display: flex; gap: 12px; align-items: center; }
.detail-title h3 { margin: 0 0 7px; font-size: var(--text-chat); }
.description { margin: 10px 0; line-height: 1.75; color: var(--console-text-secondary); font-size: var(--text-label); }
.detail-tags { display: flex; flex-wrap: wrap; gap: 6px; }
.detail-tags > span { padding: 3px 8px; border-radius: var(--r-md); background: var(--console-neutral-soft); color: var(--console-text-secondary); font-size: var(--text-caption); }
.identity-facts { display: grid; gap: 10px; margin: 12px 0; font-size: var(--text-caption); }
.identity-facts > div { display: grid; grid-template-columns: 88px minmax(0, 1fr); gap: 8px; }
dt { color: var(--console-text-secondary); } dd { margin: 0; overflow-wrap: anywhere; }
h4 { margin: 14px 0 8px; font-size: var(--text-body); } h4 small { font-size: var(--text-caption); color: var(--console-text-secondary); font-weight: var(--weight-regular); margin-left: 6px; }
.parameter-table { table-layout: fixed; } .service-detail .parameter-table :is(th, td) { padding: 7px 5px; overflow-wrap: anywhere; font-size: var(--text-caption); } .parameter-table th:first-child { width: 34%; } .parameter-table th:nth-child(2) { width: 18%; } .parameter-table th:nth-child(3) { width: 14%; } .parameter-table thead th { white-space: nowrap; }
.output-fields { padding: 0; margin: 0; list-style: none; }
.output-fields li { display: grid; grid-template-columns: 1fr auto; gap: 5px 8px; padding: 6px 0; border-bottom: var(--border-width) solid var(--console-border); font-size: var(--text-caption); }
.output-fields p { grid-column: 1 / -1; margin: 0; color: var(--console-text-secondary); }
.limitation, .inline-empty { margin: 0; padding: 10px 12px; background: var(--console-neutral-soft); color: var(--console-text-secondary); line-height: 1.7; font-size: var(--text-label); border-radius: var(--r-md); }
.limitation.failed { background: var(--console-danger-soft); color: var(--console-danger); }
.demo-caption { display: flex; align-items: flex-start; gap: 7px; font-size: var(--text-caption); color: var(--console-text-secondary); margin: 12px 0 0; line-height: 1.6; }.demo-caption svg { flex: none; margin-top: 2px; }
@media (max-width: 1350px) { .catalog-layout { grid-template-columns: minmax(0, 1fr) 330px; } }
@media (max-width: 1050px) { .catalog-layout { grid-template-columns: 1fr; }.service-detail-body { display: block; }.filter-field { flex: 1 1 180px; }.filter-field :deep(.app-select) { width: auto; flex: 1; } }
</style>
