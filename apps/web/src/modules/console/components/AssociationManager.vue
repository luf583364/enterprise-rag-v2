<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { GitBranch, Database, FileText, RefreshCw } from "@lucide/vue";
import type { AssociationCatalog, AssociationDefinition, Cardinality } from "@shared/associations";
import type { EntityDraft, EntityRegistryOverview, EntityRegistryRelease } from "@shared/entity-registry";
import { getAssociationCatalog, discoverAssociations, validateAssociation, saveAssociation } from "../api/associations";
import { getEntityRegistryOverview, listEntityDrafts, listEntityRegistryReleases, publishEntityRegistry, activateEntityRegistryRelease } from "../api/entityRegistry";
import DocumentAssociationEditor from "./DocumentAssociationEditor.vue";

const catalog = ref<AssociationCatalog | null>(null);
const entities = ref<EntityDraft[]>([]);
const candidates = ref<AssociationDefinition[]>([]);
const selected = ref("");
const editor = ref<AssociationDefinition | null>(null);
const busy = ref(false);
const error = ref("");
const notice = ref("");
const review = ref<{ overview: EntityRegistryOverview; entities: EntityDraft[] } | null>(null);
const releases = ref<EntityRegistryRelease[]>([]);
const rollbackId = ref("");
const rollbackReason = ref("");
const linkingDocument = ref(false);
const cardinalities: Record<Cardinality, string> = { one_to_one: "一对一", one_to_many: "一对多", many_to_one: "多对一", many_to_many: "多对多" };
const definitions = computed(() => {
  const saved = catalog.value?.associations.map(item => item.draft.definition) ?? [];
  return [...saved, ...candidates.value.filter(item => !saved.some(other => other.association_id === item.association_id))];
});
function ends(item: AssociationDefinition): [string, string] {
  return item.result_relation ? [item.result_relation.source_capability, item.result_relation.target_capability]
    : [item.document_scope!.entity_id, `${item.document_scope!.document_id}:${item.document_scope!.heading}`];
}
const nodes = computed(() => [...new Set(definitions.value.flatMap(ends))].map((id, index) => ({
  id, name: catalog.value?.capabilities.find(item => item.capability_id === id)?.display_name
    ?? entities.value.find(item => item.entity_id === id)?.canonical_name
    ?? definitions.value.find(item => item.document_scope && ends(item)[1] === id)?.document_scope?.heading ?? id,
  source: catalog.value?.capabilities.find(item => item.capability_id === id)?.source_id
    ?? (entities.value.some(item => item.entity_id === id) ? "业务实体" : "文档内容范围"),
  x: 24 + (index % 3) * 280, y: 24 + Math.floor(index / 3) * 144,
})));
const graphHeight = computed(() => Math.max(170, Math.ceil(nodes.value.length / 3) * 144 + 24));
const graphWidth = computed(() => Math.max(570, Math.min(nodes.value.length, 3) * 280 + 24));
function edgePath(item: AssociationDefinition): string {
  const [left, right] = ends(item).map(id => nodes.value.find(node => node.id === id)!);
  return `M ${left.x + 114} ${left.y + 52} L ${right.x + 114} ${right.y + 52}`;
}
const inspection = computed(() => catalog.value?.associations.find(item => item.draft.definition.association_id === selected.value));
function state(item: AssociationDefinition): string {
  const saved = catalog.value?.associations.find(row => row.draft.definition.association_id === item.association_id);
  if (item.state === "disabled") return saved?.publication === "published" ? "已停用" : "停用待发布";
  if (saved?.validation === "invalid") return "验证失败 / 来源变化";
  if (item.state === "candidate") return "待确认";
  return saved?.publication === "published" ? "已发布 · 合同有效" : "已确认 · 待发布";
}
function choose(item: AssociationDefinition): void {
  selected.value = item.association_id;
  editor.value = JSON.parse(JSON.stringify(item)) as AssociationDefinition;
  notice.value = "";
}
function documentPrepared(item: AssociationDefinition): void {
  candidates.value = [...candidates.value.filter(other => other.association_id !== item.association_id), item];
  linkingDocument.value = false; choose(item);
}
async function run(action: () => Promise<void>): Promise<void> {
  busy.value = true; error.value = "";
  try { await action(); } catch (caught) {
    const status = (caught as { status?: number }).status;
    error.value = status === 503 ? "关联管理尚未加载或服务不可用。现有目录仍可查看。" : caught instanceof Error ? caught.message : "操作失败，请刷新后重试。";
  } finally { busy.value = false; }
}
async function load(): Promise<void> {
  [catalog.value, entities.value] = await Promise.all([getAssociationCatalog(), listEntityDrafts()]);
  review.value = null;
}
function refresh(): void { void run(load); }
function discover(): void { void run(async () => {
  candidates.value = await discoverAssociations();
  notice.value = `发现 ${candidates.value.length} 项候选；不会自动确认或发布。`;
}); }
function confirm(): void { void run(async () => {
  if (!editor.value) return;
  const definition = { ...editor.value, state: "confirmed" as const };
  const validation = await validateAssociation(definition);
  if (!validation.valid) { error.value = `未通过合同校验：${validation.reason_codes.join("、")}`; return; }
  await saveAssociation(definition, inspection.value?.draft.revision ?? null);
  await load(); choose(definition); notice.value = "已确认保存，发布后才参与执行。";
}); }
function disable(): void { void run(async () => {
  if (!editor.value || !inspection.value) return;
  await saveAssociation({ ...editor.value, state: "disabled" }, inspection.value.draft.revision);
  await load(); editor.value = null; notice.value = "已保存停用草稿；确认发布后生效。";
}); }
function previewPublish(): void { void run(async () => {
  await load();
  const [overview, entities] = await Promise.all([getEntityRegistryOverview(), listEntityDrafts()]);
  review.value = { overview, entities };
}); }
function publish(): void { void run(async () => {
  if (!review.value || !catalog.value || !review.value.overview.preview.validation.valid) return;
  await publishEntityRegistry({
    idempotency_key: crypto.randomUUID(),
    expected_active_release_id: review.value.overview.preview.active_release_id,
    expected_draft_revisions: Object.fromEntries(review.value.entities.map(item => [item.entity_id, item.revision])),
    expected_association_revisions: Object.fromEntries(catalog.value.associations.map(item => [item.draft.definition.association_id, item.draft.revision])),
  });
  await load(); notice.value = "关联版本已发布。查询时继续按当前权限与来源版本校验。";
}); }
function history(): void { void run(async () => { releases.value = await listEntityRegistryReleases(); }); }
function rollback(): void { void run(async () => {
  if (!rollbackId.value || !rollbackReason.value.trim() || !catalog.value) return;
  await activateEntityRegistryRelease(rollbackId.value, { expected_active_release_id: catalog.value.active_release_id, reason: rollbackReason.value });
  await load(); notice.value = "已切换活动版本；草稿仍保留，来源变化会在执行前重新检查。";
}); }
onMounted(refresh);
</script>

<template>
  <section class="association-manager" aria-label="关联管理" :aria-busy="busy">
    <header class="association-toolbar">
      <div><h2><GitBranch :size="19" />业务对象与资料关联</h2><p>从已接入能力发现关系，核对依据后发布。</p></div>
      <div class="association-actions">
        <button :disabled="busy" @click="refresh"><RefreshCw :size="15" />检查变化</button>
        <button :disabled="busy || !catalog" @click="discover">发现候选</button>
        <button :disabled="busy || !catalog" @click="linkingDocument = !linkingDocument">关联资料</button>
        <button :disabled="busy || !catalog" @click="previewPublish">预览发布</button>
        <button :disabled="busy || !catalog" @click="history">版本记录</button>
      </div>
    </header>
    <p v-if="error" role="alert" class="association-error">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <template v-if="catalog">
      <DocumentAssociationEditor v-if="linkingDocument" @prepared="documentPrepared" />
      <div class="association-layout">
        <div>
          <section class="hub-panel">
            <header class="hub-panel-header"><h3>关系图</h3><span class="hub-muted">{{ definitions.length }} 项定义 · 点击节点或连线查看</span></header>
            <div class="association-graph-scroll" tabindex="0" role="region" aria-label="业务关系图，可横向滚动">
              <div class="association-graph" :style="{ height: `${graphHeight}px`, minWidth: `${graphWidth}px` }">
                <svg :viewBox="`0 0 ${graphWidth} ${graphHeight}`" :style="{ width: `${graphWidth}px` }" aria-label="关联关系">
                  <g v-for="item in definitions" :key="item.association_id" role="button" tabindex="0" :aria-label="item.display_name" :class="{ selected: selected === item.association_id }" @click="choose(item)" @keydown.enter="choose(item)" @keydown.space.prevent="choose(item)">
                    <path class="association-edge-hit" :d="edgePath(item)" /><path class="association-edge" :d="edgePath(item)" />
                  </g>
                </svg>
                <button v-for="node in nodes" :key="node.id" class="association-node" :style="{ left: `${node.x}px`, top: `${node.y}px` }" @click="choose(definitions.find(item => ends(item).includes(node.id))!)">
                  <strong><Database :size="17" />{{ node.name }}</strong><small>{{ node.source }}</small>
                </button>
                <p v-if="!nodes.length" class="hub-empty">尚无关联定义。可从已接入能力发现候选；相同字段名称不会自动建立关系。</p>
              </div>
            </div>
          </section>
          <section class="hub-panel association-list">
            <header class="hub-panel-header"><h3>关联列表</h3><span class="hub-muted">与 Agent 使用同一份发布定义</span></header>
            <div class="hub-table-scroll"><table class="hub-table"><thead><tr><th>关联</th><th>基数 / 范围</th><th>状态</th></tr></thead><tbody>
              <tr v-for="item in definitions" :key="item.association_id" :class="{ selected: selected === item.association_id }"><th scope="row"><button class="hub-text-button" @click="choose(item)">{{ item.display_name }}</button></th><td>{{ item.result_relation ? cardinalities[item.result_relation.cardinality] : `${item.document_scope?.source_spans.length} 个内容片段` }}</td><td>{{ state(item) }}</td></tr>
            </tbody></table></div>
          </section>
        </div>
        <aside class="hub-panel association-detail" aria-label="关联详情">
          <h3><FileText :size="18" />核对关联依据</h3>
          <template v-if="editor">
            <label>关联名称<input v-model="editor.display_name" maxlength="160" /></label>
            <label>确认依据<textarea v-model="editor.basis" maxlength="1000" rows="3" /></label>
            <dl v-if="editor.result_relation">
              <dt>标识空间</dt><dd>{{ editor.result_relation.entity_namespace }}</dd>
              <dt>关联键</dt><dd>{{ editor.result_relation.source_fields.join(' + ') }} → {{ editor.result_relation.target_fields.join(' + ') }}</dd>
              <dt>数据粒度</dt><dd>{{ editor.result_relation.source_grain.join(' + ') }} → {{ editor.result_relation.target_grain.join(' + ') }}</dd>
            </dl>
            <label v-if="editor.result_relation">关系基数（须按业务核对）<AppSelect v-model="editor.result_relation.cardinality" aria-label="关系基数" :options="Object.entries(cardinalities).map(([value, label]) => ({ value, label }))" /></label>
            <p v-if="editor.document_scope">章节：{{ editor.document_scope.heading }}<br />范围：{{ editor.document_scope.source_spans.join('、') }}</p>
            <label>生效日期（可留空）<input v-model="editor.valid_from" type="date" @change="editor.valid_from ||= null" /></label>
            <label>失效日期（不含当日）<input v-model="editor.valid_until" type="date" @change="editor.valid_until ||= null" /></label>
            <details><summary>来源版本与校验</summary><dl><template v-for="(version, source) in editor.source_versions" :key="source"><dt>{{ source }}</dt><dd>{{ version }}</dd></template></dl><p>{{ inspection?.reason_codes.join('、') || '未记录失败；仅验证合同，不代表业务数据验证。' }}</p></details>
            <p v-if="inspection?.publication === 'changed'" class="association-warning">草稿有变化，当前执行仍使用上一发布版本。</p>
            <div class="association-actions"><button :disabled="busy || !editor.basis.trim()" @click="confirm">校验并确认</button><button :disabled="busy || !inspection" @click="disable">停用草稿</button></div>
          </template>
          <p v-else class="hub-muted">选择一条关系，查看来源、字段、数据粒度与版本。尚未接入的系统需先配置连接器。</p>
        </aside>
      </div>
      <section v-if="review" class="hub-panel association-review" aria-label="发布预览">
        <h3>核对本次发布范围</h3>
        <p>关联变化 {{ review.overview.preview.changed_association_ids?.length ?? 0 }} 项；实体新增 {{ review.overview.preview.added_entity_ids.length }} 项、修改 {{ review.overview.preview.changed_entity_ids.length }} 项、移除 {{ review.overview.preview.removed_entity_ids.length }} 项。</p>
        <p>发布包含当前实体字典及关联草稿；状态变化时会拒绝覆盖。</p>
        <ul v-if="!review.overview.preview.validation.valid"><li v-for="issue in review.overview.preview.validation.blocking_issues" :key="issue.path + issue.code">{{ issue.path }}：{{ issue.message }}（{{ issue.code }}）</li></ul>
        <button :disabled="busy || !review.overview.preview.validation.valid" @click="publish">确认发布此版本</button>
      </section>
      <section v-if="releases.length" class="hub-panel association-review" aria-label="版本回退">
        <h3>发布版本</h3><label>选择版本<AppSelect v-model="rollbackId" aria-label="选择版本" :options="[{ value: '', label: '请选择' }, ...releases.map(release => ({ value: release.release_id, label: 'V' + release.release_version + ' · ' + release.published_at + ' · ' + release.change_summary }))]" /></label>
        <label>切换原因<input v-model="rollbackReason" maxlength="256" /></label><button :disabled="busy || !rollbackId || !rollbackReason.trim() || rollbackId === catalog.active_release_id" @click="rollback">切换到此版本</button>
      </section>
      <p v-for="text in catalog.limitations" :key="text" class="hub-muted">{{ text }}</p>
    </template>
  </section>
</template>

<style scoped>
.association-toolbar,.association-actions { display:flex; align-items:center; flex-wrap:wrap; gap:10px; }.association-toolbar { justify-content:space-between; margin-bottom:18px; }.association-toolbar h2,.association-detail h3 { display:flex; align-items:center; gap:8px; margin:0; font-size:var(--text-body); }.association-toolbar p { margin:6px 0 0; color:var(--console-text-secondary); }
.association-manager button:not(.hub-text-button):not(.association-node) { display:inline-flex; align-items:center; gap:6px; padding:9px 12px; background:var(--console-card-bg); border:var(--border-width) solid var(--console-border); border-radius:var(--r-md); color:var(--console-primary-ink); font:inherit; cursor:pointer; }.association-manager button:disabled { opacity:.5; cursor:not-allowed; }.association-manager :focus-visible { outline:2px solid var(--console-primary-ink); outline-offset:3px; }
.association-layout { display:grid; grid-template-columns:minmax(0,1fr) 320px; gap:16px; align-items:start; }.association-graph-scroll { overflow:auto; }.association-graph { position:relative; min-width:850px; }.association-graph > svg { position:absolute; inset:0; width:850px; height:100%; }.association-edge-hit { stroke:transparent; stroke-width:16; fill:none; cursor:pointer; }.association-edge { stroke:var(--console-border); stroke-width:2; fill:none; pointer-events:none; }.selected .association-edge { stroke:var(--console-primary-ink); stroke-width:3; }
.association-node { position:absolute; width:228px; min-height:104px; padding:14px; text-align:left; background:var(--console-card-bg); border:var(--border-width) solid var(--console-border); border-radius:var(--r-lg); color:var(--console-text-primary); cursor:pointer; font:inherit; }.association-node strong { display:flex; align-items:flex-start; gap:8px; }.association-node small { display:block; margin-top:10px; color:var(--console-text-secondary); overflow-wrap:anywhere; }.association-node:hover { border-color:var(--console-primary-ink); }.association-list { margin-top:16px; }.association-list .selected { background:var(--console-primary-soft); }.association-detail,.association-review { padding:18px; }.association-review { margin-top:16px; }.association-manager label { display:grid; gap:6px; margin:14px 0; }.association-manager input,.association-manager textarea { min-width:0; width:100%; box-sizing:border-box; }.association-manager select { min-width:0; width:100%; padding:8px; border:var(--border-width) solid var(--console-border); border-radius:var(--r-md); background:var(--console-card-bg); color:var(--console-text-primary); font:inherit; box-sizing:border-box; }.association-manager dl { font-size:var(--text-caption); line-height:1.8; }.association-manager dt { color:var(--console-text-secondary); margin-top:8px; }.association-manager dd { margin:0; overflow-wrap:anywhere; }.association-error,.association-warning { padding:12px; background:var(--console-warning-soft); color:var(--console-warning); border-radius:var(--r-md); }.association-detail details { margin:14px 0; }.association-manager .hub-muted { font-size:var(--text-caption); }
@media(max-width:1200px) { .association-layout { grid-template-columns:1fr; } }
</style>
