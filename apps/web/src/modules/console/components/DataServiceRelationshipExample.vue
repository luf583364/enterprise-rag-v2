<script setup lang="ts">
import { computed, ref } from "vue";
import { Users, FileText, Package, Truck, Box, Globe, GitBranch, ArrowRight, Info, CircleHelp, ListChecks } from "@lucide/vue";
import StatusBadge from "./StatusBadge.vue";
import { demoCatalog, entityById, resourceName } from "../data/dataServiceDemo";

const { entities, mappings } = demoCatalog;
const selection = ref<{ kind: "entity" | "mapping"; id: string }>({ kind: "mapping", id: mappings[0].id });
const preview = ref<{ kind: "entity" | "mapping"; id: string } | null>(null);
const motionRevision = ref(0);
const selectedEntity = computed(() => selection.value.kind === "entity" ? entityById(selection.value.id) : null);
const selectedMapping = computed(() => selection.value.kind === "mapping" ? mappings.find(item => item.id === selection.value.id) : null);
const relatedMappings = computed(() => mappings.filter(item => item.entityId === selectedEntity.value?.id || item.targetEntityId === selectedEntity.value?.id));
const previewMappings = computed(() => mappings.filter(item => preview.value?.kind === "entity"
  ? item.entityId === preview.value.id || item.targetEntityId === preview.value.id
  : item.id === preview.value?.id));
const previewMappingIds = computed(() => new Set(previewMappings.value.map(item => item.id)));
const highlightedEntities = computed(() => new Set([...previewMappings.value, ...(selectedMapping.value ? [selectedMapping.value] : [])]
  .flatMap(item => [item.entityId, item.targetEntityId])));
const positions: Record<string, { x: number; y: number }> = {
  customer: { x: 10, y: 12 }, order: { x: 260, y: 12 }, shipment: { x: 510, y: 12 },
  waybill: { x: 760, y: 12 }, product: { x: 260, y: 148 }, trade: { x: 510, y: 148 },
};
const icons = { customer: Users, order: FileText, shipment: Package, waybill: Truck, product: Box, trade: Globe };
const paths: Record<string, string> = {
  "demo.order-shipment": "M480 64 H510", "demo.shipment-waybill": "M730 64 H760",
  "demo.order-customer": "M260 64 H230", "demo.trade-customer": "M620 148 V138 H120 V116",
  "demo.order-product": "M370 116 V148", "demo.trade-order": "M560 148 V128 H420 V116",
};
function chooseMapping(id: string): void { selection.value = { kind: "mapping", id }; motionRevision.value++; }
</script>

<template>
  <div class="relationship-example">
    <div class="example-notice"><Info :size="17" /><div><strong>演示数据 · 6 类实体 / 6 项待确认关联</strong><p>所有关系均未获业务批准。连线动效只表示选中关系，不表示真实数据流转。</p></div><StatusBadge tone="warning">仅供界面评审</StatusBadge></div>
    <div class="example-layout">
      <div class="example-main">
        <section class="hub-panel example-graph" aria-label="示例实体关系图">
          <header class="hub-panel-header"><div><h2><GitBranch :size="18" />核心业务对象</h2><p>点击节点、连线或列表，查看同页示例详情。</p></div><span class="graph-legend"><i />待确认关系</span></header>
          <div class="graph-scroll" tabindex="0" role="region" aria-label="示例关系图，可横向滚动">
            <div class="graph-canvas">
              <svg class="relationship-lines" viewBox="0 0 1000 264" preserveAspectRatio="none" aria-label="待确认示例关联">
                <defs><marker id="hub-example-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0 L10 5 L0 10 Z" fill="context-stroke" /></marker></defs>
                <g v-for="mapping in mappings" :key="mapping.id" role="button" tabindex="0"
                  :aria-label="`${entityById(mapping.entityId).name}到${entityById(mapping.targetEntityId).name}，待确认示例关系`"
                  :aria-pressed="selectedMapping?.id === mapping.id" :class="{ selected: selectedMapping?.id === mapping.id, preview: previewMappingIds.has(mapping.id) }"
                  @pointerenter="preview = { kind: 'mapping', id: mapping.id }" @pointerleave="preview = null"
                  @focus="preview = { kind: 'mapping', id: mapping.id }" @blur="preview = null"
                  @click="chooseMapping(mapping.id)" @keydown.enter="chooseMapping(mapping.id)" @keydown.space.prevent="chooseMapping(mapping.id)">
                  <path class="edge-hit" :d="paths[mapping.id]" />
                  <path :key="selectedMapping?.id === mapping.id ? motionRevision : 'idle'" class="edge" :d="paths[mapping.id]" marker-end="url(#hub-example-arrow)" />
                </g>
              </svg>
              <button v-for="entity in entities" :key="entity.id" type="button" class="entity-node"
                :class="{ selected: selectedEntity?.id === entity.id, related: highlightedEntities.has(entity.id) }"
                :aria-pressed="selectedEntity?.id === entity.id" :style="{ left: `${positions[entity.id].x / 10}%`, top: `${positions[entity.id].y}px` }"
                :aria-label="`${entity.name}示例实体详情`" @click="selection = { kind: 'entity', id: entity.id }"
                @pointerenter="preview = { kind: 'entity', id: entity.id }" @pointerleave="preview = null"
                @focus="preview = { kind: 'entity', id: entity.id }" @blur="preview = null">
                <span class="node-heading"><component :is="icons[entity.id as keyof typeof icons]" :size="18" /><strong>{{ entity.name }}</strong><span>待确认</span></span>
                <span class="node-fact"><span>示例来源</span>{{ resourceName(entity.resourceId) }}</span>
                <span class="node-fact"><span>示例标识</span><code>{{ entity.key }}</code></span>
              </button>
            </div>
          </div>
        </section>
        <section class="hub-panel example-field-panel" aria-label="示例字段映射关系">
          <header class="hub-panel-header"><div><h2><ListChecks :size="18" />字段映射关系</h2><p>拟议关联用于布局评审，不代表实际业务映射已建立。</p></div><span class="hub-muted">{{ mappings.length }} 项示例</span></header>
          <div class="hub-table-scroll" tabindex="0" role="region" aria-label="示例字段映射表，可横向滚动">
            <table class="hub-table example-field-table"><thead><tr><th scope="col">来源 / 实体</th><th scope="col">关联字段</th><th scope="col">目标实体</th><th scope="col">映射方式</th><th scope="col">状态</th><th scope="col">详情</th></tr></thead>
              <tbody><tr v-for="mapping in mappings" :key="mapping.id" :class="{ selected: selectedMapping?.id === mapping.id }" @click="chooseMapping(mapping.id)">
                <th scope="row"><strong>{{ entityById(mapping.entityId).name }}</strong><small>{{ resourceName(entityById(mapping.entityId).resourceId) }}</small></th>
                <td><code>{{ mapping.fields[0]?.source ?? '待确认' }}</code></td><td>{{ entityById(mapping.targetEntityId).name }}</td><td>{{ mapping.method }}</td>
                <td><StatusBadge tone="warning">待确认</StatusBadge></td><td><button class="hub-text-button" type="button" :aria-label="`${entityById(mapping.entityId).name}到${entityById(mapping.targetEntityId).name}示例映射详情`" @click.stop="chooseMapping(mapping.id)"><ArrowRight :size="15" /></button></td>
              </tr></tbody>
            </table>
          </div>
        </section>
      </div>
      <aside class="example-side">
        <section class="hub-panel example-issues" aria-label="示例待确认事项">
          <header class="hub-panel-header"><h2><CircleHelp :size="18" />待确认事项</h2><span class="hub-muted">演示数据</span></header>
          <button v-for="mapping in mappings" :key="mapping.id" type="button" class="issue-item" :class="{ selected: selectedMapping?.id === mapping.id }" @click="chooseMapping(mapping.id)">
            <span class="issue-dot" /><span><strong>{{ mapping.issue }}</strong><small>{{ mapping.note }}</small></span><ArrowRight :size="14" />
          </button>
        </section>
        <section class="hub-panel example-detail" aria-label="示例关系选择详情" aria-live="polite">
          <header class="hub-panel-header"><h2><Info :size="18" />{{ selectedEntity ? '实体详情' : '关联详情' }}</h2><span class="hub-muted">演示数据</span></header>
          <Transition name="hub-example-detail" mode="out-in">
          <div v-if="selectedEntity" :key="`entity:${selectedEntity.id}`" class="example-detail-body">
            <h3>{{ selectedEntity.name }}</h3><dl><div><dt>示例来源</dt><dd>{{ resourceName(selectedEntity.resourceId) }}</dd></div><div><dt>示例标识</dt><dd><code>{{ selectedEntity.key }}</code></dd></div><div><dt>数据粒度</dt><dd>{{ selectedEntity.grain }}</dd></div></dl>
            <h4>相关待确认关联</h4><button v-for="mapping in relatedMappings" :key="mapping.id" class="related-link" type="button" @click="chooseMapping(mapping.id)">{{ entityById(mapping.entityId).name }} → {{ entityById(mapping.targetEntityId).name }}<ArrowRight :size="14" /></button>
          </div>
          <div v-else-if="selectedMapping" :key="`mapping:${selectedMapping.id}`" class="example-detail-body">
            <h3>{{ entityById(selectedMapping.entityId).name }} → {{ entityById(selectedMapping.targetEntityId).name }}</h3>
            <dl><div><dt>示例版本</dt><dd>{{ selectedMapping.version }}</dd></div><div><dt>关联基数</dt><dd>{{ selectedMapping.cardinality }}</dd></div><div><dt>数据粒度</dt><dd>{{ selectedMapping.grain }}</dd></div><div><dt>映射方式</dt><dd>{{ selectedMapping.method }}</dd></div></dl>
            <h4>关联字段（示例）</h4><p v-for="field in selectedMapping.fields" :key="field.source" class="field-detail"><code>{{ field.source }} → {{ field.target }}</code><span>{{ field.meaning }}</span></p>
            <p v-if="!selectedMapping.fields.length" class="field-detail">暂无可核验的关联字段，当前不可执行。</p>
            <p class="example-note">{{ selectedMapping.note }}</p>
          </div>
          </Transition>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.example-notice { display:flex; align-items:center; flex-wrap:wrap; gap:var(--sp-3); padding:10px 14px; margin-bottom:var(--console-section-gap); border:var(--border-width) solid var(--console-border); border-radius:var(--r-lg); background:var(--console-neutral-soft); font-size:var(--text-label); }
.example-notice > svg { flex:none; color:var(--console-primary-ink); }.example-notice > div { flex:1; }.example-notice p { margin:4px 0 0; color:var(--console-text-secondary); font-size:var(--text-caption); }
.example-layout { display:grid; grid-template-columns:minmax(0,1fr) 310px; gap:var(--console-section-gap); align-items:start; }.example-main,.example-side { min-width:0; display:grid; gap:var(--console-section-gap); }.example-graph,.example-field-panel { overflow:hidden; }
.graph-legend { display:flex; align-items:center; gap:8px; white-space:nowrap; font-size:var(--text-caption); color:var(--console-text-secondary); }.graph-legend i { width:22px; border-top:2px dashed currentColor; }
.graph-scroll { overflow-x:auto; padding:0 12px 6px; }.graph-canvas { position:relative; min-width:820px; height:264px; }.relationship-lines { position:absolute; inset:0; width:100%; height:100%; color:var(--console-text-secondary); }
.relationship-lines g { cursor:pointer; }.edge-hit { pointer-events:stroke; stroke:transparent; stroke-width:20; fill:none; }.edge { transition:stroke-width var(--motion-fast),stroke var(--motion-fast); stroke:currentColor; stroke-width:1.8; stroke-dasharray:5 4; fill:none; }
.relationship-lines g.selected,.relationship-lines g.preview,.relationship-lines g:focus-visible { color:var(--console-primary-ink); }.relationship-lines g.preview .edge { stroke-width:2.6; }.relationship-lines g:focus-visible .edge { stroke-width:3.5; }.relationship-lines g.selected .edge { stroke-width:3; animation:hub-example-relation 900ms ease-out 1; }
.entity-node { position:absolute; width:22%; height:104px; padding:10px; text-align:left; border:var(--border-width) solid var(--console-border); border-radius:var(--r-lg); background:var(--console-card-bg); color:var(--console-text-primary); font:inherit; cursor:pointer; transition:background-color var(--motion-standard),border-color var(--motion-standard); }
.entity-node.related { background:var(--console-neutral-soft); border-color:var(--console-border-strong); }.entity-node:hover,.entity-node.selected { border-color:var(--console-primary); background:var(--console-primary-soft); }
.node-heading { display:flex; align-items:center; gap:6px; margin-bottom:10px; }.node-heading > svg { color:var(--console-primary-ink); flex:none; }.node-heading strong { font-size:var(--text-label); white-space:nowrap; }.node-heading > span { margin-left:auto; font-size:var(--text-caption); color:var(--console-warning); white-space:nowrap; }
.node-fact { display:flex; gap:9px; margin-top:6px; font-size:var(--text-caption); }.node-fact > span { color:var(--console-text-secondary); flex:none; }.node-fact code { overflow-wrap:anywhere; }
.example-field-table { min-width:680px; }.example-field-panel .example-field-table :is(th,td) { padding:6px 10px; }.example-field-table small { display:block; margin-top:4px; font-weight:var(--weight-regular); color:var(--console-text-secondary); }.example-field-table tbody tr { cursor:pointer; }.example-field-table .selected { background:var(--console-primary-soft); }
.example-issues { padding-bottom:6px; }.issue-item { display:flex; align-items:flex-start; gap:8px; width:calc(100% - 24px); padding:8px 3px; margin:0 12px; border:0; border-top:var(--border-width) solid var(--console-border); background:transparent; color:var(--console-text-primary); text-align:left; font:inherit; cursor:pointer; }.issue-item.selected,.issue-item:hover { background:var(--console-primary-soft); }.issue-item > span:nth-child(2) { min-width:0; flex:1; }.issue-item strong { display:block; font-size:var(--text-label); font-weight:var(--weight-medium); }.issue-item small { display:block; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; color:var(--console-text-secondary); margin-top:5px; font-size:var(--text-caption); }.issue-item > svg { flex:none; margin-top:3px; color:var(--console-primary-ink); }.issue-dot { flex:none; width:6px; height:6px; border-radius:50%; background:var(--console-warning); margin-top:7px; }
.example-detail-body { padding:0 16px 16px; }.example-detail-body h3 { margin:0; font-size:var(--text-body); }.example-detail-body dl { display:grid; gap:7px; margin:12px 0; font-size:var(--text-label); }.example-detail-body dl > div { display:grid; grid-template-columns:64px minmax(0,1fr); gap:10px; }.example-detail-body dt { color:var(--console-text-secondary); }.example-detail-body dd { margin:0; line-height:1.6; overflow-wrap:anywhere; }.example-detail-body h4 { font-size:var(--text-label); margin:12px 0 8px; }
.field-detail { font-size:var(--text-caption); line-height:1.7; overflow-wrap:anywhere; }.field-detail span { display:block; margin-top:5px; color:var(--console-text-secondary); }.example-note { padding:10px; margin:14px 0 0; color:var(--console-warning); background:var(--console-warning-soft); border-radius:var(--r-md); line-height:1.7; font-size:var(--text-caption); }
.related-link { display:flex; justify-content:space-between; align-items:center; width:100%; gap:8px; padding:8px 0; border:0; border-bottom:var(--border-width) solid var(--console-border); background:transparent; color:var(--console-primary-ink); font:inherit; font-size:var(--text-label); cursor:pointer; }
.hub-example-detail-enter-active { transition:opacity 160ms ease-out; }.hub-example-detail-leave-active { transition:opacity 80ms ease-out; }.hub-example-detail-enter-from,.hub-example-detail-leave-to { opacity:0; }
@keyframes hub-example-relation { from { stroke-dashoffset:27; } to { stroke-dashoffset:0; } }
@media(prefers-reduced-motion:reduce) { .relationship-lines g.selected .edge { animation:none; }.entity-node,.edge,.hub-example-detail-enter-active,.hub-example-detail-leave-active { transition:none; } }
@media(max-width:1550px) { .example-layout { grid-template-columns:1fr; }.example-side { grid-template-columns:repeat(2,minmax(0,1fr)); } }
@media(max-width:700px) { .example-side { grid-template-columns:1fr; } }
</style>
