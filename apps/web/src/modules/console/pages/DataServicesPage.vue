<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, ref, watch, onBeforeUnmount } from "vue";
import { BookOpen, ChartNoAxesCombined, Truck, Globe, ArrowRight, Info, Database, LayoutGrid, GitBranch, ListChecks, CircleHelp, FileText, TriangleAlert } from "@lucide/vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import DataServiceDetails from "@/modules/console/components/DataServiceDetails.vue";
import DataServiceCatalog from "@/modules/console/components/DataServiceCatalog.vue";
import DataServiceMappings from "@/modules/console/components/DataServiceMappings.vue";
import DataServiceReadIssues from "@/modules/console/components/DataServiceReadIssues.vue";
import DataServiceRelationshipExample from "@/modules/console/components/DataServiceRelationshipExample.vue";
import { demoResources, demoServices } from "@/modules/console/data/dataServicePreview";
import { hubStatuses, presentCatalog, sectionLabels } from "@/modules/console/data/dataServiceCatalog";
import { fetchDataServiceCatalog } from "@/modules/console/api/dataServiceHub";
import { useAuthStore } from "@/stores/auth";
import type { HubCatalog } from "@shared/dataServiceHub";
import type { HubResource } from "@/modules/console/data/dataServiceCatalog";
import "@/modules/console/styles/dataServices.css";

const tabs = [{ name: "数据源", icon: Database }, { name: "服务目录", icon: LayoutGrid }, { name: "业务映射", icon: GitBranch }];
const activeTab = ref(0);
const icons = { knowledge: BookOpen, sales: ChartNoAxesCombined, logistics: Truck, trade: Globe };
const auth = useAuthStore();
const catalog = ref<HubCatalog | null>(null);
const loading = ref(false);
const error = ref("");
const preview = ref(false);
let revision = 0;
let pending: AbortController | null = null;
const presentation = computed(() => !allowed.value ? { resources: [], services: [] } : preview.value
  ? { resources: demoResources, services: demoServices } : catalog.value ? presentCatalog(catalog.value) : { resources: [], services: [] });
const resources = computed(() => presentation.value.resources);
const services = computed(() => presentation.value.services);
const mappings = computed(() => catalog.value?.mappings.items ?? []);
const allowed = computed(() => auth.isAuthenticated && auth.hasCapability("system.platform.manage"));
const showContent = computed(() => allowed.value && (preview.value || catalog.value !== null));
function showPreview(): void {
  if (!allowed.value) return;
  revision++; pending?.abort(); loading.value = false;
  catalog.value = null; detail.value = null; catalogPreset.value = null;
  preview.value = true;
}
async function reload(): Promise<void> {
  preview.value = false;
  const current = ++revision;
  pending?.abort(); catalog.value = null; detail.value = null; catalogPreset.value = null;
  error.value = ""; loading.value = false;
  if (!allowed.value) { error.value = "请使用具有平台管理权限的登录会话查看目录。"; return; }
  pending = new AbortController(); loading.value = true;
  try {
    const result = await fetchDataServiceCatalog(pending.signal);
    if (revision === current && allowed.value) catalog.value = result;
  } catch (caught) {
    if (revision === current) {
      const status = (caught as { status?: number }).status;
      error.value = status === 401 ? "登录会话已失效，请重新登录。" : status === 403 ? "当前账号没有目录读取权限。"
        : status === 404 ? "Catalog 路由尚未接入，当前无目录数据。" : "目录读取失败或合同不兼容，请稍后重试。";
    }
  } finally { if (revision === current) loading.value = false; }
}
const detail = ref<HubResource | null>(null);
const catalogPreset = ref<{ source: string; publication: string } | null>(null);
const capabilities = computed(() => [...new Set(services.value.map(item => item.capability))].map(name => ({ name, count: services.value.filter(item => item.capability === name).length })));
const draftCount = computed(() => resources.value.filter(item => item.publication === "not_published").length);
const failedCount = computed(() => services.value.filter(item => item.verification === "not_verified").length);
const unknownCount = computed(() => resources.value.filter(item => item.configuration === "unknown").length);
watch(() => [auth.identityRevision, auth.accessContext?.authorization_revision, auth.capabilities.join("|"), allowed.value], () => { void reload(); }, { immediate: true, flush: "sync" });
onBeforeUnmount(() => { revision++; pending?.abort(); catalog.value = null; });
function showServices(source = "", publication = ""): void {
  catalogPreset.value = { source, publication }; activeTab.value = 1;
}
function moveTab(event: KeyboardEvent, index: number): void {
  let next = index;
  if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
  else if (event.key === "ArrowLeft") next = (index + tabs.length - 1) % tabs.length;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = tabs.length - 1;
  else return;
  event.preventDefault(); activeTab.value = next;
  (event.currentTarget as HTMLElement).parentElement?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus();
}
</script>

<template>
  <div class="data-services-page hub-workspace">
    <ConsolePageHeader title="数据服务" subtitle="查看业务资源与服务能力，维护经过确认的关联">
      <template #actions><div class="hub-preview-label"><StatusBadge tone="info">{{ preview ? '演示数据' : activeTab === 2 ? '关联管理' : '管理只读目录' }}</StatusBadge><span><Info :size="14" />{{ preview ? '静态预览 · 待连接真实服务' : '管理元数据 · 不提供业务工具执行' }}</span></div></template>
    </ConsolePageHeader>
    <div v-if="allowed" class="hub-mode-switch" role="group" aria-label="目录数据模式">
      <button class="hub-button" type="button" :aria-pressed="!preview" @click="reload">真实目录</button>
      <button class="hub-button" type="button" :aria-pressed="preview" @click="showPreview">演示预览</button>
      <span class="hub-muted">{{ preview ? '以下资源与服务均为演示；配置、发布与运行验证不代表真实结果。' : '真实目录读取失败时，可切换演示预览评审页面。' }}</span>
    </div>
    <div class="hub-tabs-row">
      <div class="hub-tabs" role="tablist" aria-label="数据服务视图">
        <button v-for="(tab, index) in tabs" :id="`hub-tab-${index}`" :key="tab.name" type="button" role="tab" :aria-selected="activeTab === index" :aria-controls="`hub-panel-${index}`" :tabindex="activeTab === index ? 0 : -1" @click="activeTab = index" @keydown="moveTab($event, index)"><component :is="tab.icon" :size="18" aria-hidden="true" />{{ tab.name }}</button>
      </div>
      <span class="hub-muted hub-tab-summary">{{ resources.length }} 类资源 / {{ services.length }} 项服务 / {{ preview ? '示例关系均待确认' : `${mappings.length} 项已发布绑定摘要` }}</span>
    </div>

    <div v-if="!preview && (loading || error)" class="hub-panel hub-empty" role="status"><p>{{ loading ? '正在读取目录元数据…' : error }}</p><ConsoleRefreshButton v-if="allowed && !loading" :loading="loading" label="重新读取目录" @refresh="reload" /></div>
    <p v-if="preview && error" class="hub-muted" role="status">真实目录：{{ error }} 当前仅展示演示数据。</p>
    <div v-if="catalog" class="hub-catalog-meta" role="status"><div><span>数据源：{{ sectionLabels[catalog.resources.status] }} · 服务：{{ sectionLabels[catalog.services.status] }} · 映射：{{ sectionLabels[catalog.mappings.status] }}</span><p class="hub-muted">生成时间：{{ catalog.generated_at }} · 按各权威来源独立一致，不承诺跨源事务快照。</p></div><ConsoleRefreshButton :loading="loading" label="重新读取目录" @refresh="reload" /></div>
    <DataServiceReadIssues v-if="catalog" :issues="catalog.issues ?? []" />
    <section v-if="showContent" v-show="activeTab === 0" id="hub-panel-0" role="tabpanel" aria-labelledby="hub-tab-0" tabindex="0" class="source-view">
      <section class="hub-panel resources-panel">
        <header class="hub-panel-header"><h2><Database :size="18" />数据源概览</h2><span class="hub-muted">配置、发布、运行验证独立展示</span></header>
        <div class="resource-grid">
          <article v-for="resource in resources" :key="resource.id" class="resource-card">
            <div class="resource-heading"><span class="resource-icon" :class="resource.kind"><component :is="icons[resource.kind]" :size="26" aria-hidden="true" /></span><div><h3>{{ resource.name }}</h3><p>{{ resource.type }}</p></div></div>
            <dl class="resource-facts">
              <div><dt>接入方式</dt><dd>{{ resource.access }}</dd></div>
              <div><dt>主要能力</dt><dd>{{ [...new Set(services.filter(item => item.resourceId === resource.id).map(item => item.capability))].join(' / ') }}</dd></div>
              <div><dt>配置状态</dt><dd><StatusBadge :tone="hubStatuses[resource.configuration].tone">{{ hubStatuses[resource.configuration].label }}</StatusBadge></dd></div>
              <div><dt>发布状态</dt><dd><StatusBadge :tone="hubStatuses[resource.publication].tone">{{ hubStatuses[resource.publication].label }}</StatusBadge></dd></div>
              <div><dt>运行验证</dt><dd><StatusBadge>{{ hubStatuses[resource.verification].label }}</StatusBadge></dd></div>
            </dl>
            <footer><button class="hub-text-button" type="button" :aria-label="`查看${resource.name}的服务`" @click="showServices(resource.id)">{{ services.filter(item => item.resourceId === resource.id).length }} 项服务</button><button class="hub-text-button" type="button" :aria-label="`${resource.name}资源详情`" @click="detail = resource">查看详情 <ArrowRight :size="14" /></button></footer>
          </article>
        </div>
      </section>
      <section class="hub-panel capability-panel">
        <header class="hub-panel-header"><h2><LayoutGrid :size="18" />服务能力与待办</h2><span class="hub-muted">仅统计本响应可见条目</span></header>
        <div class="capability-strip"><span>能力概览</span><span v-for="item in capabilities" :key="item.name"><strong>{{ item.name }}</strong><span>{{ item.count }} 项</span></span><button class="hub-text-button" type="button" @click="showServices()">查看全部服务 <ArrowRight :size="14" /></button></div>
        <div class="task-grid">
          <button type="button" class="task-card" @click="activeTab = 0"><FileText :size="23" /><span><strong>未发布资源 <b>{{ draftCount }}</b></strong><small>仅当前可见资源</small></span><ArrowRight :size="16" /></button>
          <button type="button" class="task-card" @click="activeTab = 2"><GitBranch :size="23" /><span><strong>已发布绑定 <b>{{ mappings.length }}</b></strong><small>摘要不证明跨源关联已打通</small></span><ArrowRight :size="16" /></button>
          <button type="button" class="task-card" @click="showServices()"><TriangleAlert :size="23" /><span><strong>服务未验证 <b>{{ failedCount }}</b></strong><small>需要精确版本运行凭据</small></span><ArrowRight :size="16" /></button>
          <button type="button" class="task-card" @click="activeTab = 0"><CircleHelp :size="23" /><span><strong>配置未知 <b>{{ unknownCount }}</b></strong><small>不推断连接成功</small></span><ArrowRight :size="16" /></button>
        </div>
      </section>
      <div class="source-bottom">
        <section class="hub-panel resource-state-panel">
          <header class="hub-panel-header"><h2><ListChecks :size="18" />资源状态清单</h2><span class="hub-muted">数据截止时间与目录生成时间独立</span></header>
          <div class="hub-table-scroll" tabindex="0" role="region" aria-label="资源状态表，可横向滚动"><table class="hub-table"><thead><tr><th scope="col">资源</th><th scope="col">接入方式</th><th scope="col">运行验证</th><th scope="col">业务数据截止时间</th><th scope="col">详情</th></tr></thead><tbody><tr v-for="resource in resources" :key="resource.id"><th scope="row">{{ resource.name }}</th><td>{{ resource.access }}</td><td><StatusBadge>{{ hubStatuses[resource.verification].label }}</StatusBadge></td><td>{{ resource.updatedAt }}</td><td><button class="hub-text-button" type="button" :aria-label="`${resource.name}状态详情`" @click="detail = resource"><ArrowRight :size="15" /></button></td></tr></tbody></table></div>
        </section>
        <aside class="hub-panel source-guide"><header class="hub-panel-header"><h2><Info :size="18" />如何阅读这些状态</h2></header><div><h3>配置就绪</h3><p>仅描述原来源配置事实，不证明连接成功。</p><h3>发布状态</h3><p>独立展示目录版本状态，不等于服务可用。</p><h3>运行验证</h3><p>只有精确服务版本及依赖范围对应的有效证据才能证明可用。</p></div><p class="hub-muted guide-footer">本页不配置连接、不执行同步或发布。</p></aside>
      </div>
    </section>
    <section v-if="showContent" v-show="activeTab === 1" id="hub-panel-1" role="tabpanel" aria-labelledby="hub-tab-1" tabindex="0"><DataServiceCatalog :key="String(preview)" :preview="preview" :preset="catalogPreset" :items="services" :resources="resources" /></section>
    <section v-if="showContent" v-show="activeTab === 2" id="hub-panel-2" role="tabpanel" aria-labelledby="hub-tab-2" tabindex="0"><DataServiceRelationshipExample v-if="preview" /><DataServiceMappings v-else-if="catalog" :items="mappings" :status="catalog.mappings.status" /></section>
    <p class="hub-boundary-note">目录可见性与关联发布不授予业务查询权限；每次执行仍须单独校验来源、对象与字段范围。</p>

    <DataServiceDetails v-if="detail" :title="detail.name" :subtitle="preview ? '资源详情 · 演示数据' : '资源详情 · 原来源只读元数据'" @close="detail = null">
      <p class="resource-detail-description">{{ detail.description }}</p>
      <dl class="resource-detail-facts"><div><dt>数据源类型</dt><dd>{{ detail.type }}</dd></div><div><dt>接入方式</dt><dd>{{ detail.access }}</dd></div><div><dt>配置状态</dt><dd><StatusBadge :tone="hubStatuses[detail.configuration].tone">{{ hubStatuses[detail.configuration].label }}</StatusBadge></dd></div><div><dt>发布状态</dt><dd><StatusBadge :tone="hubStatuses[detail.publication].tone">{{ hubStatuses[detail.publication].label }}</StatusBadge></dd></div><div><dt>运行验证</dt><dd>{{ hubStatuses[detail.verification].label }}</dd></div><div><dt>业务数据截止时间</dt><dd>{{ detail.updatedAt }}</dd></div><div><dt>可见范围</dt><dd>{{ detail.scope }}</dd></div></dl>
      <h3>权威发布引用</h3><p class="resource-detail-description">{{ detail.review }}</p>
    </DataServiceDetails>
  </div>
</template>

<style scoped>
.hub-mode-switch { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; margin-bottom: var(--console-section-gap); }
.hub-mode-switch button[aria-pressed="true"] { background: var(--console-primary-soft); color: var(--console-primary-ink); border-color: var(--console-primary); }
.hub-preview-label { display: flex; flex-direction: column; align-items: flex-end; gap: 7px; }.hub-preview-label > span { display: flex; gap: 5px; align-items: center; color: var(--console-text-secondary); font-size: var(--text-caption); }
.hub-tabs-row { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-3); border-bottom: var(--border-width) solid var(--console-border); margin-bottom: var(--console-section-gap); }
.hub-tabs { display: flex; gap: var(--sp-6); }
.hub-tabs button { display: flex; align-items: center; gap: var(--sp-2); padding: 0 0 var(--sp-3); margin-bottom: -1px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: var(--console-text-secondary); font: inherit; font-weight: var(--weight-semibold); cursor: pointer; }
.hub-tabs button[aria-selected="true"] { color: var(--console-primary-ink); border-bottom-color: var(--console-primary-ink); }
.hub-tab-summary { text-align: right; padding-bottom: var(--sp-3); }
.source-view { display: grid; gap: var(--console-section-gap); }.resource-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); padding: 0 16px 16px; }.resource-card { min-width: 0; padding: 16px 16px 0; border: var(--border-width) solid var(--console-border); border-radius: 10px; background: var(--console-card-bg); }.resource-heading { display: flex; align-items: center; gap: 12px; }.resource-heading h3 { margin: 0; font-size: var(--text-chat); }.resource-heading p { margin: 5px 0 0; color: var(--console-text-secondary); font-size: var(--text-caption); }.resource-icon { width: 44px; height: 48px; display: grid; place-items: center; flex: none; border-radius: 10px; background: var(--console-primary-soft); color: var(--console-primary-ink); }
.resource-facts { display: grid; gap: 6px; margin: 12px 0 10px; font-size: var(--text-label); }.resource-facts > div { display: grid; grid-template-columns: 62px 1fr; align-items: center; gap: 8px; }.resource-facts dt { color: var(--console-text-secondary); }.resource-facts dd { margin: 0; overflow-wrap: anywhere; }.resource-card footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 4px 0; border-top: var(--border-width) solid var(--console-border); }
.capability-strip { display: flex; align-items: center; flex-wrap: wrap; gap: 14px 24px; margin: 0 16px 10px; padding-bottom: 6px; border-bottom: var(--border-width) solid var(--console-border); font-size: var(--text-label); }.capability-strip > span:first-child { color: var(--console-text-secondary); }.capability-strip > span > span { margin-left: 10px; color: var(--console-primary-ink); }.capability-strip > button { margin-left: auto; }
.task-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); padding: 0 16px 16px; }.task-card { display: flex; align-items: center; gap: 12px; padding: 10px; border: var(--border-width) solid var(--console-border); border-radius: 8px; background: var(--console-card-bg); color: var(--console-primary-ink); font: inherit; text-align: left; cursor: pointer; }.task-card > span { flex: 1; min-width: 0; }.task-card > svg { flex: none; }.task-card strong { display: block; color: var(--console-text-primary); font-size: var(--text-label); font-weight: var(--weight-medium); }.task-card strong b { margin-left: 8px; font-size: var(--text-chat); font-variant-numeric: tabular-nums; }.task-card small { display: block; margin-top: 7px; color: var(--console-text-secondary); font-size: var(--text-caption); }.task-card:hover { background: var(--console-primary-soft); border-color: var(--console-primary-ink); }.task-card.failure > svg:first-child { color: var(--console-danger); }
.source-bottom { display: grid; grid-template-columns: minmax(0, 1fr) 320px; align-items: stretch; gap: var(--console-section-gap); }.source-view .resource-state-panel { min-height: 0; overflow: hidden; }.resource-state-panel table { min-width: 650px; }.source-guide > div { padding: 0 16px; }.source-guide h3 { font-size: var(--text-label); margin: 0 0 4px; }.source-guide p { color: var(--console-text-secondary); font-size: var(--text-caption); margin: 0 0 12px; line-height: 1.7; }.source-guide .guide-footer { padding: 0 16px; }
.resource-detail-facts { display: grid; gap: 16px; margin: 20px 0; }.resource-detail-facts > div { display: grid; grid-template-columns: 98px minmax(0,1fr); gap: 12px; }.resource-detail-facts dt { color: var(--console-text-secondary); }.resource-detail-facts dd { margin: 0; }.resource-detail-description { color: var(--console-text-secondary); line-height: 1.8; }
@media (max-width: 1550px) { .resource-grid, .task-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }.hub-tab-summary { display: none; } }
@media (max-width: 1050px) { .source-bottom { grid-template-columns: 1fr; }.hub-preview-label { align-items: flex-start; }.hub-tabs button { min-width: 0; } }
@media (max-width: 700px) { .resource-grid, .task-grid { grid-template-columns: 1fr; }.hub-tabs { width: 100%; }.hub-tabs button { flex: 1; padding: 10px 8px; }.hub-tabs button svg { display: none; }.resource-detail-facts > div { grid-template-columns: 1fr; gap: 5px; } }
</style>
