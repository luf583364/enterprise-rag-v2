<script setup lang="ts">
import { ChevronRight } from "@lucide/vue";
import { computed, ref, watch } from "vue";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { dateValue } from "@/components/ui/calendar";
import type { DocumentValidityTerm, KnowledgeBaseDocumentCatalogItem, PublishKnowledgeBaseRequest } from "@/types/knowledgeBasePublishing";

const props = defineProps<{ documents: KnowledgeBaseDocumentCatalogItem[] }>();
// Older catalog responses support start dates only.
const supportsTerms = computed(() => props.documents.every(doc => "reviewed_validity_term" in doc));
const emit = defineEmits<{ change: [value: NonNullable<PublishKnowledgeBaseRequest["business_dates"]>] }>();
type Term = DocumentValidityTerm | "" | "date_only";
type Setting = { start: string; term: Term };
const terms = { one_year: "一年", two_years: "两年", permanent: "永久" } as const;
const fileTermOptions = computed(() => [
  { value: "", label: "暂不审核" },
  { value: "date_only", label: "仅审核生效日" },
  ...(supportsTerms.value ? Object.entries(terms).map(([value, label]) => ({ value, label })) : []),
]);
const bulkTermOptions = computed(() => [
  { value: "keep", label: supportsTerms.value ? "沿用已有设置" : "请选择", disabled: !supportsTerms.value },
  ...fileTermOptions.value,
]);
const expanded = ref(false);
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
    <div class="date-heading">
      <h3>文件有效期</h3>
      <span role="status">已设置 {{ reviews.length }} / {{ documents.length }} 个文件</span>
    </div>
    <p v-if="!supportsTerms">当前服务仅支持审核生效日。</p>
    <div class="date-controls">
      <div><span>批量生效日</span><AppDatePicker v-model="start" aria-label="批量生效日" /></div>
      <div><span>批量有效期</span>
        <AppSelect :model-value="term" :options="bulkTermOptions" :disabled="!start" aria-label="批量有效期"
          @update:model-value="term = $event as Term | 'keep'" />
      </div>
    </div>
    <button class="adjust-files" type="button" :aria-expanded="expanded" @click="expanded = !expanded">
      <ChevronRight :size="16" />单独调整文件
    </button>
    <div v-if="expanded">
      <div class="file-setting columns">
        <span>文件名</span><span>生效日</span><span>有效期</span><span>设置</span>
      </div>
      <div v-for="doc in documents" :key="doc.revision_id" class="file-setting">
        <div class="file-name">
          <span :title="doc.display_name">{{ doc.display_name }}</span>
          <small>修订 {{ doc.revision_number }}</small>
        </div>
        <AppDatePicker :model-value="setting(doc).start" :aria-label="doc.display_name + ' 生效日'"
          @update:model-value="change(doc, { start: $event, term: $event ? setting(doc).term || 'date_only' : '' })" />
        <AppSelect :model-value="setting(doc).term" :options="fileTermOptions" :disabled="!setting(doc).start"
          :aria-label="doc.display_name + ' 有效期'" @update:model-value="change(doc, { term: $event as Term })" />
        <button v-if="overrides[doc.revision_id]" type="button" :aria-label="doc.display_name + ' 恢复整批设置'"
          @click="delete overrides[doc.revision_id]">恢复整批</button>
        <small v-else>跟随整批</small>
      </div>
    </div>
  </section>
</template>

<style scoped>
.publication-dates { display: grid; gap: 14px; padding-bottom: 20px; border-bottom: 1px solid var(--c-border); }
.date-heading { display: flex; align-items: center; justify-content: space-between; }
h3, p { margin: 0; font-size: inherit; }
p, small, .date-heading span { color: var(--c-text-sub); font-size: var(--text-label); }
.date-controls { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.date-controls > * { display: grid; gap: 7px; min-width: 0; font-size: var(--text-label); }
button { font: inherit; font-size: var(--text-label); color: var(--c-brand-link); padding: 0; border: 0; background: transparent; cursor: pointer; }
.adjust-files { display: flex; align-items: center; gap: 4px; justify-self: start; }
.adjust-files[aria-expanded="true"] svg { transform: rotate(90deg); }
.file-setting {
  display: grid;
  grid-template-columns: minmax(0, 1.4fr) repeat(2, minmax(170px, 1fr)) 64px;
  align-items: center;
  gap: 16px;
  border-bottom: 1px solid var(--c-border);
  padding: 9px 12px;
}
.file-setting > :last-child { justify-self: end; }
.columns {
  position: sticky;
  top: -24px;
  z-index: 1;
  background: var(--c-surface-2);
  margin-top: 12px;
  font-size: var(--text-label);
  color: var(--c-text-sub);
}
.file-name { display: flex; gap: 8px; align-items: center; }
.file-name span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.file-name small { flex: none; }
@media (max-width: 740px) {
  .file-setting { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .file-name { grid-column: 1 / -1; }
  .columns { display: none; }
}
</style>
