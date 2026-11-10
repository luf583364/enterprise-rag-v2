<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { AssociationDefinition, AssociationDocumentPreview } from "@shared/associations";
import type { EntityDraft } from "@shared/entity-registry";
import { listKnowledgeBases, type KnowledgeBaseSummary } from "@/api/knowledgeBases";
import { listEntityDrafts } from "../api/entityRegistry";
import { getAssociationDocuments, previewAssociationDocument, prepareDocumentAssociation } from "../api/associations";

const emit = defineEmits<{ prepared: [definition: AssociationDefinition] }>();
const bases = ref<KnowledgeBaseSummary[]>([]);
const entities = ref<EntityDraft[]>([]);
const documents = ref<Awaited<ReturnType<typeof getAssociationDocuments>>["documents"]>([]);
const kb = ref(""); const document = ref(""); const entity = ref("");
const heading = ref(""); const basis = ref("");
const preview = ref<AssociationDocumentPreview | null>(null);
const spans = ref<string[]>([]);
const busy = ref(false); const error = ref("");
const suggested = computed(() => preview.value?.chunks.filter(chunk => chunk.candidate_entity_ids.includes(entity.value)) ?? []);
async function run(action: () => Promise<void>): Promise<void> {
  busy.value = true; error.value = "";
  try { await action(); } catch (caught) { error.value = caught instanceof Error ? caught.message : "资料读取失败"; }
  finally { busy.value = false; }
}
function chooseBase(): void { preview.value = null; document.value = ""; spans.value = []; documents.value = [];
  if (kb.value) void run(async () => { documents.value = (await getAssociationDocuments(kb.value)).documents; });
}
function chooseDocument(): void { preview.value = null; spans.value = [];
  if (document.value) void run(async () => { preview.value = await previewAssociationDocument(kb.value, document.value); });
}
function prepare(): void { void run(async () => {
  const p = preview.value;
  if (!p || !entity.value || !spans.value.length) return;
  const result = await prepareDocumentAssociation({
    entity_id: entity.value, kb_id: p.kb_id, document_id: p.document_id, revision_id: p.revision_id,
    release_id: p.release_id, content_hash: p.content_hash, source_spans: [...new Set(spans.value)], heading: heading.value,
  }, basis.value);
  emit("prepared", result);
}); }
onMounted(() => { void run(async () => { [bases.value, entities.value] = await Promise.all([listKnowledgeBases(), listEntityDrafts()]); }); });
</script>

<template>
  <section class="document-association hub-panel" aria-label="关联知识资料" :aria-busy="busy">
    <header><h3>关联知识资料</h3><a href="/admin/knowledge-bases" target="_blank" rel="noopener">上传或管理资料 ↗</a></header>
    <p>资料可独立检索。需要业务联动时，再选择已发布资料、业务对象及准确内容范围。</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div class="document-choices">
      <label>知识库<AppSelect v-model="kb" aria-label="知识库" :disabled="busy" :options="[{ value: '', label: '请选择' }, ...bases.map(base => ({ value: base.kb_id, label: base.name }))]" @change="chooseBase" /></label>
      <label>已发布资料<AppSelect v-model="document" aria-label="已发布资料" :disabled="busy || !kb" :options="[{ value: '', label: '请选择' }, ...documents.map(item => ({ value: item.document_id, label: item.display_name + (item.status !== 'active' ? ' · 待发布' : ''), disabled: !item.enabled || item.status !== 'active' }))]" @change="chooseDocument" /></label>
      <label>业务对象<AppSelect v-model="entity" aria-label="业务对象" :disabled="busy" :options="[{ value: '', label: '请选择' }, ...entities.filter(item => item.enabled).map(item => ({ value: item.entity_id, label: item.canonical_name + ' · ' + item.entity_id }))]" /></label>
    </div>
    <template v-if="preview">
      <p>已发现 {{ suggested.length }} 个包含该对象名称或别名的候选片段。请核对上下文，不会自动将同名内容认定为同一对象。</p>
      <div class="document-chunks" tabindex="0" role="region" aria-label="选择准确章节或表格范围">
        <label v-for="(chunk, index) in preview.chunks" :key="`${chunk.source_span}:${index}`" class="document-chunk" :class="{ suggested: chunk.candidate_entity_ids.includes(entity) }">
          <input v-model="spans" type="checkbox" :value="chunk.source_span" :disabled="busy || chunk.truncated" />
          <span><strong>{{ chunk.source_span }}{{ chunk.candidate_entity_ids.includes(entity) ? ' · 名称匹配候选' : '' }}</strong><span>{{ chunk.text }}</span><em v-if="chunk.truncated">片段过长，当前预览不完整，暂不能确认此片段。</em></span>
        </label>
      </div>
      <div class="document-choices"><label>章节 / 关联名称<input v-model="heading" maxlength="256" /></label><label>确认依据<input v-model="basis" maxlength="1000" placeholder="说明为什么这些内容属于所选对象" /></label></div>
      <p>已选择 {{ new Set(spans).size }} 个片段。若一个片段混合了多个对象且无法分清，先调整资料切分。</p>
      <button :disabled="busy || !entity || !spans.length || !heading.trim() || !basis.trim()" @click="prepare">预览这项关联</button>
    </template>
  </section>
</template>

<style scoped>
.document-association { padding:18px; margin-bottom:18px; }.document-association header { display:flex; align-items:center; justify-content:space-between; gap:14px; }.document-association h3 { margin:0; }.document-association a { color:var(--console-primary-ink); }.document-association p { color:var(--console-text-secondary); }.document-choices { display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; }.document-choices label { display:grid; gap:7px; margin:10px 0; }.document-association select,.document-association button { padding:9px; font:inherit; color:var(--console-text-primary); border:var(--border-width) solid var(--console-border); background:var(--console-card-bg); border-radius:var(--r-md); min-width:0; }.document-association input:not([type=checkbox]) { min-width:0; }.document-chunks { max-height:400px; overflow:auto; border:var(--border-width) solid var(--console-border); border-radius:var(--r-md); }.document-chunk { display:flex; gap:12px; align-items:flex-start; padding:14px; border-bottom:var(--border-width) solid var(--console-border); }.document-chunk > span > span { display:block; white-space:pre-wrap; line-height:1.7; margin-top:8px; }.document-chunk.suggested { background:var(--console-primary-soft); }.document-chunk input { margin-top:4px; }.document-association :focus-visible { outline:2px solid var(--console-primary-ink); outline-offset:2px; }.document-association button:disabled { opacity:.5; }
</style>
