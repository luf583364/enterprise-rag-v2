<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from "vue";
import { ClipboardPaste, ShieldCheck, X } from "@lucide/vue";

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
  <div class="modal-backdrop" @click.self="emit('close')" @keydown.esc.stop="emit('close')">
    <form
      class="import-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="entity-batch-title"
      @submit.prevent="submit"
    >
      <header>
        <div>
          <p class="eyebrow">PASTE FROM EXCEL</p>
          <h2 id="entity-batch-title">批量创建实体草稿</h2>
          <p>从 Excel 复制一列名称，系统自动去空、去重并生成实体 ID 与主别名。</p>
        </div>
        <button type="button" class="icon-button" aria-label="关闭批量导入" @click="emit('close')">
          <X :size="18" />
        </button>
      </header>

      <label>
        <span>统一实体类型</span>
        <input
          ref="typeInput"
          v-model="entityType"
          list="batch-entity-type-options"
          maxlength="80"
          autocomplete="off"
          placeholder="本批次所有实体使用同一类型"
        />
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
        支持直接粘贴 Excel 单列；如果粘贴了多列，每行只读取第一列。单次最多
        {{ MAX_BATCH_ENTITY_NAMES }} 条。
      </p>

      <section class="preview" aria-live="polite">
        <div>
          <ClipboardPaste :size="18" />
          <strong>{{ names.length }} 个有效草稿</strong>
          <span v-if="truncatedCount">另有 {{ truncatedCount }} 条超过单次上限，暂不处理。</span>
          <span v-else>将保存为停用草稿，不会自动发布。</span>
        </div>
        <ol v-if="names.length">
          <li v-for="name in names.slice(0, 8)" :key="name">{{ name }}</li>
          <li v-if="names.length > 8" class="more">还有 {{ names.length - 8 }} 条…</li>
        </ol>
        <p v-else>粘贴名称后会在这里预览。</p>
      </section>

      <aside>
        <ShieldCheck :size="17" />
        <span>批量创建不会启用或发布实体。来源绑定需要在字段目录接入后审核补充。</span>
      </aside>

      <p v-if="error" class="dialog-error" role="alert">{{ error }}</p>

      <footer>
        <button type="button" class="ghost" @click="emit('close')">取消</button>
        <button type="submit" class="primary" :disabled="!canSubmit">
          {{ saving ? "正在创建…" : "创建 " + names.length + " 个草稿" }}
        </button>
      </footer>
    </form>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 72;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(26, 28, 25, 0.42);
  backdrop-filter: blur(3px);
}
.import-dialog {
  display: grid;
  gap: 16px;
  width: min(680px, 100%);
  max-height: calc(100vh - 48px);
  overflow: auto;
  padding: 25px;
  border: 1px solid rgba(255, 255, 255, 0.8);
  border-radius: 14px;
  background: var(--console-card-bg);
  box-shadow: 0 28px 80px rgba(23, 24, 22, 0.24);
}
header,
footer {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: 16px;
}
h2,
p {
  margin: 0;
}
h2 {
  margin-top: 3px;
  color: var(--console-text-primary);
  font-size: 22px;
}
header p:last-child {
  margin-top: 7px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}
.eyebrow {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.12em;
}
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
  padding: 10px 11px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  outline: 0;
  background: #fff;
  color: var(--console-text-primary);
}
textarea {
  resize: vertical;
  font-family: var(--font-mono);
  line-height: 1.6;
}
input:focus,
textarea:focus {
  border-color: var(--console-primary);
  box-shadow: 0 0 0 3px rgba(47, 109, 85, 0.1);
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
  border: 1px solid var(--console-border);
  border-radius: 10px;
  background: #fbfaf6;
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
footer {
  justify-content: flex-end;
}
.primary,
.ghost {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 36px;
  padding: 0 14px;
  border-radius: 8px;
  font-weight: var(--weight-semibold);
}
.primary {
  border: 0;
  background: var(--console-primary);
  color: var(--c-on-brand);
}
.primary:disabled {
  opacity: 0.45;
}
.ghost {
  border: 1px solid var(--console-border);
  background: #fff;
  color: var(--console-text-secondary);
}
@media (max-width: 680px) {
  .preview > div {
    align-items: start;
    flex-direction: column;
  }
}
</style>
