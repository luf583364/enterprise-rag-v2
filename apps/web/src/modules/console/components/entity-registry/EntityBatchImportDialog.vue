<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from "vue";
import { ClipboardPaste, ShieldCheck } from "@lucide/vue";
import ConsoleDialog from "../ConsoleDialog.vue";

import type { CreateEntityRequest } from "@shared/entity-registry";

import {
  buildQuickEntityDraft,
  MAX_BATCH_ENTITY_NAMES,
  newEntityId,
  normalizeEntityNames,
} from "./entityDraftAssist";

const props = withDefaults(
  defineProps<{ saving?: boolean; error?: string; entityTypes?: string[] }>(),
  { saving: false, error: "", entityTypes: () => [] },
);
const emit = defineEmits<{
  close: [];
  save: [payloads: CreateEntityRequest[]];
}>();

const typeInput = ref<HTMLInputElement | null>(null);
const entityType = ref("");
const rawNames = ref("");
const allNames = computed(() => normalizeEntityNames(rawNames.value, Number.MAX_SAFE_INTEGER));
const names = computed(() => allNames.value.slice(0, MAX_BATCH_ENTITY_NAMES));
const truncatedCount = computed(() => Math.max(0, allNames.value.length - names.value.length));
const typeOptions = computed(() =>
  Array.from(new Set(props.entityTypes.map((value) => value.trim()).filter(Boolean))).sort(
    (left, right) => left.localeCompare(right, "zh-CN"),
  ),
);
const canSubmit = computed(
  () => Boolean(entityType.value.trim() && names.value.length) && !props.saving,
);

onMounted(() => {
  void nextTick(() => typeInput.value?.focus());
});

function makeEntityId(): string {
  const uuid =
    typeof crypto !== "undefined" && "randomUUID" in crypto ? () => crypto.randomUUID() : undefined;
  return newEntityId(uuid);
}

function submit(): void {
  if (!canSubmit.value) return;
  emit(
    "save",
    names.value.map((name) => buildQuickEntityDraft(name, entityType.value, makeEntityId())),
  );
}
</script>

<template>
  <ConsoleDialog
    title="批量创建实体草稿" close-label="关闭批量导入"
    size="wide" :busy="saving" @close="emit('close')"
  >
    <form id="entity-batch" class="import-dialog" @submit.prevent="submit">

      <label>
        <span>统一实体类型</span>
        <input
          ref="typeInput"
          v-model="entityType"
          list="batch-entity-type-options"
          maxlength="80"
          autocomplete="off"
          placeholder="本批次所有实体使用同一类型"
        >
        <datalist id="batch-entity-type-options">
          <option v-for="option in typeOptions" :key="option" :value="option" />
        </datalist>
      </label>

      <label>
        <span>实体名称（每行一个）</span>
        <textarea
          v-model="rawNames"
          rows="10"
          :placeholder="'T03\nT30S\nK8003'"
          aria-describedby="entity-batch-help"
        />
      </label>
      <p id="entity-batch-help" class="helper">
        仅导入首列，最多
        {{ MAX_BATCH_ENTITY_NAMES }} 条。
      </p>

      <section class="preview" aria-live="polite">
        <div>
          <ClipboardPaste :size="18" />
          <strong>{{ names.length }} 个有效草稿</strong>
          <span v-if="truncatedCount">另有 {{ truncatedCount }} 条超过单次上限，暂不处理。</span>
          <span v-else>保存为停用草稿</span>
        </div>
        <ol v-if="names.length">
          <li v-for="name in names.slice(0, 8)" :key="name">{{ name }}</li>
          <li v-if="names.length > 8" class="more">还有 {{ names.length - 8 }} 条…</li>
        </ol>
      </section>

      <aside>
        <ShieldCheck :size="17" />
      </aside>

      <p v-if="error" class="dialog-error" role="alert">{{ error }}</p>
    </form>
    <template #footer>
      <button type="button" class="ghost" :disabled="saving" @click="emit('close')">取消</button>
      <button type="submit" form="entity-batch" class="primary" :disabled="!canSubmit">
        {{ saving ? "正在创建…" : "创建 " + names.length + " 个草稿" }}
      </button>
    </template>
  </ConsoleDialog>
</template>

<style scoped>
.import-dialog { display: grid; gap: 16px; }
p { margin: 0; }
label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}
input,
textarea {
  width: 100%;
}
textarea {
  resize: vertical;
}
.helper {
  margin-top: -10px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.preview {
  display: grid;
  gap: 10px;
  min-height: 90px;
  padding: 13px 14px;
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
  background: var(--c-surface-2);
}
.preview > div {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--console-primary-ink);
}
.preview > div span {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.preview ol {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.preview li {
  padding: 5px 8px;
  border-radius: 7px;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
}
.preview li.more,
.preview > p {
  color: var(--console-text-muted);
  background: transparent;
  font-size: var(--text-caption);
}
aside {
  display: flex;
  gap: 9px;
  padding: 11px 12px;
  border-radius: 9px;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  line-height: 1.6;
}
aside svg {
  flex: none;
}
.icon-button {
  display: grid;
  flex: none;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: var(--console-page-bg);
  color: var(--console-text-secondary);
}
.dialog-error {
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--console-danger);
  background: var(--console-danger-soft);
  font-size: var(--text-caption);
}
.ghost {
  border: var(--border-width) solid var(--console-border);
  background: var(--c-surface);
  color: var(--console-text-secondary);
}
</style>
