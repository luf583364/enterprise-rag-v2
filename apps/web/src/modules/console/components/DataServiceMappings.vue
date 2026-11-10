<script setup lang="ts">
import { computed, ref } from "vue";
import { GitBranch, Info, FileText } from "@lucide/vue";
import type { MappingView, SectionStatus } from "@shared/dataServiceHub";
import { resourceName, sectionLabels } from "../data/dataServiceCatalog";
import DataServiceRelationshipExample from "./DataServiceRelationshipExample.vue";
import AssociationManager from "./AssociationManager.vue";
const props = defineProps<{ items: MappingView[]; status: SectionStatus }>();
const view = ref<"published" | "example" | "associations">("published");
const selectedSource = ref("");
const selected = computed(() => props.items.find(item => item.source_id === selectedSource.value) ?? props.items[0]);
</script>

<template>
  <div class="mapping-view">
    <div class="mapping-view-switch" role="group" aria-label="业务映射展示方式">
      <button type="button" :aria-pressed="view === 'published'" @click="view = 'published'">已发布绑定</button>
      <button type="button" :aria-pressed="view === 'associations'" @click="view = 'associations'">关联</button>
      <button type="button" :aria-pressed="view === 'example'" @click="view = 'example'">关系图示例</button>
      <span class="hub-muted">{{ view === 'example' ? '演示数据仅供布局参考' : '关联定义与 Agent 执行共用版本' }}</span>
    </div>
    <DataServiceRelationshipExample v-if="view === 'example'" />
    <AssociationManager v-else-if="view === 'associations'" />
    <template v-else>
    <div class="mapping-summary"><Info :size="18" /><strong>仅已批准、已发布的来源绑定摘要</strong><span class="hub-muted">{{ sectionLabels[status] }}</span></div>
    <div class="mapping-layout">
      <section class="hub-panel mapping-table-panel">
        <header class="hub-panel-header"><h2><GitBranch :size="18" />业务映射目录</h2><span class="hub-muted">{{ items.length }} 项可见摘要</span></header>
        <div class="hub-table-scroll" tabindex="0" role="region" aria-label="已发布绑定列表，可横向滚动"><table class="hub-table mapping-table"><thead><tr><th scope="col">资源 / 来源</th><th scope="col">已批准绑定数</th><th scope="col">Registry 发布版本</th><th scope="col">已发布指标引用</th></tr></thead><tbody><tr v-for="item in items" :key="item.source_id" :class="{ selected: selected?.source_id === item.source_id }"><th scope="row"><button type="button" class="hub-text-button" :aria-pressed="selected?.source_id === item.source_id" @click="selectedSource = item.source_id">{{ resourceName(item.resource_key) }} · {{ item.source_id }}</button></th><td>{{ item.reviewed_binding_count }}</td><td>{{ item.registry_release_ref.version ?? '未知' }}</td><td>{{ item.metric_ids.join(' / ') || '无同源已发布指标引用' }}</td></tr></tbody></table></div>
        <div v-if="!items.length" class="hub-empty" role="status"><FileText :size="24" /><h3>无当前可见的已发布绑定</h3><p>{{ sectionLabels[status] }}；不显示草稿或候选关系。</p></div>
        <footer class="hub-panel-footer">不从绑定数量、名称或同名字段推导跨源关系。</footer>
      </section>
      <aside class="hub-panel" aria-label="映射选择详情"><header class="hub-panel-header"><h2><Info :size="18" />绑定摘要详情</h2></header><div class="selection-body"><template v-if="selected"><h3>{{ resourceName(selected.resource_key) }}</h3><dl><div><dt>来源</dt><dd>{{ selected.source_id }}</dd></div><div><dt>发布 ID</dt><dd>{{ selected.registry_release_ref.id }}</dd></div><div><dt>版本</dt><dd>{{ selected.registry_release_ref.version }}</dd></div><div><dt>定义 hash</dt><dd>{{ selected.registry_release_ref.definition_hash ?? '未提供' }}</dd></div></dl></template><p class="selection-note">当前合同未提供实体关系边、关联键、粒度、授权或跨源执行证据。绑定已发布不代表销售与物流已经打通，不展示可执行关系图。</p></div></aside>
    </div>
    </template>
  </div>
</template>

<style scoped>
.mapping-view-switch { display:flex; align-items:center; flex-wrap:wrap; gap:var(--sp-2); margin-bottom:var(--console-section-gap); }
.mapping-view-switch button { padding:8px 12px; border:var(--border-width) solid var(--console-border); border-radius:var(--r-lg); background:var(--console-card-bg); color:var(--console-text-secondary); font:inherit; font-size:var(--text-label); cursor:pointer; }
.mapping-view-switch button[aria-pressed="true"] { background:var(--console-primary-soft); color:var(--console-primary-ink); border-color:var(--console-primary); font-weight:var(--weight-semibold); }
.mapping-view-switch > span { margin-left:auto; }
.mapping-summary { display:flex; align-items:center; flex-wrap:wrap; gap:10px; padding:12px 16px; margin-bottom:14px; background:var(--console-primary-soft); border:var(--border-width) solid var(--console-border); border-radius:var(--r-lg); font-size:var(--text-label); }
.mapping-summary > svg { color:var(--console-primary-ink); }.mapping-layout { display:grid; grid-template-columns:minmax(0,1fr) 330px; gap:14px; align-items:start; }.mapping-table-panel { min-width:0; overflow:hidden; }.mapping-table { min-width:680px; }.mapping-table .selected { background:var(--console-primary-soft); }.selection-body { padding:0 16px 16px; }.selection-body h3 { font-size:var(--text-body); }.selection-body dl > div { display:grid; grid-template-columns:64px minmax(0,1fr); gap:10px; margin:10px 0; }.selection-body dt { color:var(--console-text-secondary); }.selection-body dd { margin:0; overflow-wrap:anywhere; }.selection-note { color:var(--console-warning); background:var(--console-warning-soft); padding:12px; border-radius:var(--r-md); line-height:1.8; }
@media(max-width:1050px) { .mapping-layout { grid-template-columns:1fr; } }
</style>
