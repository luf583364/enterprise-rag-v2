<script setup lang="ts">
import { computed, ref, watch } from "vue";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import { dateValue } from "@/components/ui/calendar";
import type { DocumentValidityTerm, KnowledgeBaseDocumentCatalogItem, PublishKnowledgeBaseRequest } from "@/types/knowledgeBasePublishing";

const props = defineProps<{ documents: KnowledgeBaseDocumentCatalogItem[] }>();
// Older catalog responses support start dates only.
const supportsTerms = computed(() => props.documents.every(doc => "reviewed_validity_term" in doc));
const emit = defineEmits<{ change: [value: NonNullable<PublishKnowledgeBaseRequest["business_dates"]>] }>();
type Term = DocumentValidityTerm | "" | "date_only";
type Setting = { start: string; term: Term };
const terms = { one_year: "一年", two_years: "两年", permanent: "永久" } as const;
const start = ref(dateValue(new Date()));
const term = ref<Term | "keep">("keep");
const overrides = ref<Record<string, Setting>>({});
function setting(doc: KnowledgeBaseDocumentCatalogItem): Setting {
  if (overrides.value[doc.revision_id]) return overrides.value[doc.revision_id];
  if (term.value === "keep" && doc.reviewed_effective_date) {
    return { start: doc.reviewed_effective_date, term: doc.reviewed_validity_term ?? "date_only" };
  }
  return { start: start.value, term: term.value === "keep" ? "" : term.value };
}
function change(doc: KnowledgeBaseDocumentCatalogItem, patch: Partial<Setting>) {
  overrides.value[doc.revision_id] = { ...setting(doc), ...patch };
}
function selectedTerm(event: Event): Term {
  return (event.target as HTMLSelectElement).value as Term;
}
const reviews = computed(() => props.documents.flatMap(doc => {
  const value = setting(doc);
  return value.start && value.term ? [{
    document_id: doc.document_id, revision_id: doc.revision_id, content_hash: doc.content_hash,
    effective_date: value.start, ...(value.term === "date_only" ? {} : { validity_term: value.term }),
  }] : [];
}).sort((a, b) => a.document_id < b.document_id ? -1 : a.document_id > b.document_id ? 1 : 0));
watch(reviews, value => emit("change", value), { immediate: true, flush: "sync" });
</script>

<template>
  <section class="publication-dates" aria-label="文件有效期">
    <h3>文件有效期</h3>
    <p>{{ supportsTerms ? "选好生效日和有效期即可应用到整批文件。" : "当前服务支持批量审核生效日，固定期限待服务更新后可选。" }}单独调整的文件保留自己的设置。</p>
    <div class="date-controls">
      <div><span>批量生效日</span><AppDatePicker v-model="start" aria-label="批量生效日" /></div>
      <label>批量有效期
        <select v-model="term" :disabled="!start" aria-label="批量有效期">
          <option value="keep" :disabled="!supportsTerms">{{ supportsTerms ? "沿用已有设置" : "请选择" }}</option>
          <option value="">暂不审核</option>
          <option value="date_only">仅审核生效日</option>
          <template v-if="supportsTerms"><option v-for="(label, key) in terms" :key="key" :value="key">{{ label }}</option></template>
        </select>
      </label>
    </div>
    <p role="status">已设置 {{ reviews.length }} / {{ documents.length }} 个文件。未审核的文件可发布，回答现行制度时仍需核实日期。</p>
    <details>
      <summary>单独调整文件（{{ documents.length }}）</summary>
      <div v-for="doc in documents" :key="doc.revision_id" class="file-setting">
        <div class="file-name"><strong>{{ doc.display_name }}</strong><small>修订 {{ doc.revision_number }} · {{ overrides[doc.revision_id] ? "单独设置" : "跟随整批" }}</small></div>
        <div class="date-controls">
          <div><span>生效日</span><AppDatePicker :model-value="setting(doc).start" :aria-label="doc.display_name + ' 生效日'"
            @update:model-value="change(doc, { start: $event, term: $event ? setting(doc).term || 'date_only' : '' })" /></div>
          <label>有效期
            <select :value="setting(doc).term" :disabled="!setting(doc).start" :aria-label="doc.display_name + ' 有效期'"
              @change="change(doc, { term: selectedTerm($event) })">
              <option value="">暂不审核</option>
              <option value="date_only">仅审核生效日</option>
              <template v-if="supportsTerms"><option v-for="(label, key) in terms" :key="key" :value="key">{{ label }}</option></template>
            </select>
          </label>
        </div>
        <button v-if="overrides[doc.revision_id]" class="ghost-btn" type="button" @click="delete overrides[doc.revision_id]">恢复整批设置</button>
      </div>
    </details>
  </section>
</template>

<style scoped>
.publication-dates, .file-setting { display: grid; gap: 12px; }
.publication-dates h3, .publication-dates p { margin: 0; }
.publication-dates p, .file-name small { color: var(--c-text-sub); font-size: var(--text-label); }
.date-controls { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr)); gap: 12px; }
.date-controls > * { display: grid; align-content: start; gap: 5px; font-size: var(--text-label); }
select { min-height: 40px; padding: 0 10px; font: inherit; color: var(--c-text); background: var(--c-surface); border: 1px solid var(--c-border); border-radius: var(--r-sm); }
summary { cursor: pointer; padding: 8px 0; }
.file-setting { border-top: 1px solid var(--c-border); padding: 12px 0; }
.file-name { display: flex; align-items: baseline; flex-wrap: wrap; gap: 8px; overflow-wrap: anywhere; }
.file-setting button { justify-self: start; }
</style>
