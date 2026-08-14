<script setup lang="ts">
/* eslint-disable vue/html-closing-bracket-newline, vue/html-indent, vue/html-self-closing -- Prettier owns Vue template formatting. */
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { Plus, ShieldCheck, Trash2, X } from "@lucide/vue";

import type {
  CreateEntityRequest,
  EntityDraft,
  EntitySourceBinding,
  UpdateEntityRequest,
} from "@shared/entity-registry";

const props = defineProps<{ draft: EntityDraft | null; saving?: boolean; error?: string }>();
const emit = defineEmits<{
  close: [];
  save: [payload: CreateEntityRequest | UpdateEntityRequest];
}>();

const closeButton = ref<HTMLButtonElement | null>(null);
const form = reactive({
  entityId: "",
  canonicalName: "",
  entityType: "",
  aliasesText: "",
  enabled: true,
  bindings: [] as EntitySourceBinding[],
});

const isEditing = computed(() => props.draft !== null);
const aliases = computed(() =>
  Array.from(
    new Set(
      form.aliasesText
        .split(/\r?\n/)
        .map((value) => value.trim())
        .filter(Boolean),
    ),
  ),
);
const bindingsValid = computed(() =>
  form.bindings.every(
    (binding) =>
      binding.source_id.trim() && binding.logical_field_ref.trim() && binding.match_value.trim(),
  ),
);
const canSave = computed(() => {
  if (props.saving) return false;
  if (!form.entityId.trim() || !form.canonicalName.trim() || !form.entityType.trim()) return false;
  if (!bindingsValid.value) return false;
  if (form.enabled && (!aliases.value.length || !form.bindings.length)) return false;
  return true;
});

watch(
  () => props.draft,
  (draft) => {
    form.entityId = draft?.entity_id ?? "";
    form.canonicalName = draft?.canonical_name ?? "";
    form.entityType = draft?.entity_type ?? "";
    form.aliasesText = draft?.aliases.map((alias) => alias.value).join("\n") ?? "";
    form.enabled = draft?.enabled ?? true;
    form.bindings = draft?.source_bindings.map((binding) => ({ ...binding })) ?? [emptyBinding()];
  },
  { immediate: true },
);

onMounted(() => {
  void nextTick(() => closeButton.value?.focus());
});

function emptyBinding(): EntitySourceBinding {
  return { source_id: "", logical_field_ref: "", match_value: "" };
}

function addBinding(): void {
  form.bindings.push(emptyBinding());
}

function removeBinding(index: number): void {
  form.bindings.splice(index, 1);
}

function submit(): void {
  if (!canSave.value) return;
  const common = {
    canonical_name: form.canonicalName.trim(),
    entity_type: form.entityType.trim(),
    aliases: aliases.value.map((value) => ({ value })),
    source_bindings: form.bindings.map((binding) => ({
      source_id: binding.source_id.trim(),
      logical_field_ref: binding.logical_field_ref.trim(),
      match_value: binding.match_value.trim(),
    })),
    enabled: form.enabled,
  };
  emit(
    "save",
    props.draft
      ? { revision: props.draft.revision, ...common }
      : { entity_id: form.entityId.trim(), ...common },
  );
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')" @keydown.esc="emit('close')">
    <form
      class="editor"
      role="dialog"
      aria-modal="true"
      aria-labelledby="entity-editor-title"
      @submit.prevent="submit"
    >
      <header>
        <div>
          <p class="eyebrow">{{ isEditing ? "EDIT ENTITY DRAFT" : "NEW ENTITY DRAFT" }}</p>
          <h2 id="entity-editor-title">{{ isEditing ? "编辑实体草稿" : "新增实体草稿" }}</h2>
        </div>
        <button
          ref="closeButton"
          type="button"
          class="icon-button"
          aria-label="关闭编辑器"
          @click="emit('close')"
        >
          <X :size="18" />
        </button>
      </header>

      <div class="form-grid">
        <label>
          <span>实体 ID</span>
          <input
            v-model="form.entityId"
            :disabled="isEditing"
            maxlength="80"
            autocomplete="off"
            placeholder="稳定的逻辑标识"
          />
        </label>
        <label>
          <span>实体类型</span>
          <input v-model="form.entityType" maxlength="80" placeholder="owner 审核的逻辑类型" />
        </label>
        <label class="wide">
          <span>标准名称</span>
          <input v-model="form.canonicalName" maxlength="128" placeholder="用于管理与展示" />
        </label>
        <label class="wide">
          <span>别名（每行一个）</span>
          <textarea
            v-model="form.aliasesText"
            rows="4"
            placeholder="输入用户可能使用的称呼；重复项会自动去重"
          />
        </label>
      </div>

      <section class="bindings" aria-labelledby="entity-bindings-title">
        <header>
          <div>
            <h3 id="entity-bindings-title">逻辑来源绑定</h3>
            <p>只允许受控的来源 ID、逻辑字段引用和匹配值。</p>
          </div>
          <button type="button" class="ghost" @click="addBinding">
            <Plus :size="15" />增加绑定
          </button>
        </header>
        <div v-if="!form.bindings.length" class="binding-empty">停用实体可以暂不配置绑定。</div>
        <div v-for="(binding, index) in form.bindings" :key="index" class="binding-row">
          <label><span>来源 ID</span><input v-model="binding.source_id" maxlength="80" /></label>
          <label
            ><span>逻辑字段</span><input v-model="binding.logical_field_ref" maxlength="160"
          /></label>
          <label><span>匹配值</span><input v-model="binding.match_value" maxlength="256" /></label>
          <button
            type="button"
            class="remove"
            :aria-label="`删除第 ${index + 1} 条绑定`"
            @click="removeBinding(index)"
          >
            <Trash2 :size="15" />
          </button>
        </div>
      </section>

      <label class="enabled-toggle">
        <input v-model="form.enabled" type="checkbox" />
        <span
          ><strong>发布后启用该实体</strong
          ><small>启用实体必须至少包含一个别名和一个有效绑定。</small></span
        >
      </label>

      <aside class="governance-note">
        <ShieldCheck :size="17" />
        <span
          >这里不会接收数据库地址、表名、物理列或
          SQL。所有绑定仍需通过服务端来源与逻辑字段目录校验。</span
        >
      </aside>

      <p v-if="error" class="dialog-error" role="alert">{{ error }}</p>

      <footer>
        <button type="button" class="ghost" @click="emit('close')">取消</button>
        <button type="submit" class="primary" :disabled="!canSave">
          {{ saving ? "正在保存…" : "保存草稿" }}
        </button>
      </footer>
    </form>
  </div>
</template>

<style scoped>
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(26, 28, 25, 0.42);
  backdrop-filter: blur(3px);
}
.editor {
  display: grid;
  gap: 19px;
  width: min(760px, 100%);
  max-height: calc(100vh - 48px);
  overflow: auto;
  padding: 25px;
  border: 1px solid rgba(255, 255, 255, 0.8);
  border-radius: 14px;
  background: var(--console-card-bg);
  box-shadow: 0 28px 80px rgba(23, 24, 22, 0.24);
}
.editor > header,
.bindings > header,
.editor footer {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: 16px;
}
h2,
h3,
p {
  margin: 0;
}
h2 {
  margin-top: 3px;
  color: var(--console-text-primary);
  font-size: 22px;
}
h3 {
  color: var(--console-text-primary);
  font-size: 14px;
}
.eyebrow {
  color: var(--console-primary);
  font-size: 10px;
  font-weight: 800;
  letter-spacing: 0.12em;
}
.icon-button,
.remove {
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
.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.wide {
  grid-column: 1 / -1;
}
label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: 12px;
  font-weight: 650;
}
input,
textarea {
  width: 100%;
  padding: 9px 11px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  outline: 0;
  background: #fff;
  color: var(--console-text-primary);
}
input:focus,
textarea:focus {
  border-color: var(--console-primary);
  box-shadow: 0 0 0 3px rgba(47, 109, 85, 0.1);
}
input:disabled {
  background: var(--console-page-bg);
  color: var(--console-text-muted);
}
.bindings {
  display: grid;
  gap: 12px;
  padding: 15px;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}
.bindings header p {
  margin-top: 4px;
  color: var(--console-text-muted);
  font-size: 11px;
}
.binding-row {
  display: grid;
  grid-template-columns: 0.8fr 1.15fr 1fr 34px;
  gap: 9px;
  align-items: end;
}
.binding-empty {
  padding: 18px;
  text-align: center;
  color: var(--console-text-muted);
  background: var(--console-page-bg);
  border-radius: 8px;
}
.remove {
  color: var(--console-danger);
  background: transparent;
  border-color: var(--console-border);
}
.enabled-toggle {
  display: flex;
  align-items: start;
  gap: 9px;
}
.enabled-toggle input {
  width: auto;
  margin-top: 3px;
}
.enabled-toggle span {
  display: grid;
  gap: 2px;
}
.enabled-toggle strong {
  color: var(--console-text-primary);
}
.enabled-toggle small {
  color: var(--console-text-muted);
  font-weight: 400;
}
.governance-note {
  display: flex;
  gap: 9px;
  padding: 11px 12px;
  border-radius: 9px;
  background: var(--console-primary-soft);
  color: var(--console-primary);
  font-size: 11px;
  line-height: 1.6;
}
.governance-note svg {
  flex: none;
  margin-top: 1px;
}
.dialog-error {
  margin: 0;
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--console-danger);
  background: var(--console-danger-soft);
  font-size: 12px;
}
.editor footer {
  justify-content: flex-end;
  padding-top: 2px;
}
.primary,
.ghost {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 36px;
  padding: 0 14px;
  border-radius: 8px;
  font-weight: 700;
}
.primary {
  border: 0;
  background: var(--console-primary);
  color: #fff;
}
.primary:disabled {
  opacity: 0.45;
}
.ghost {
  border: 1px solid var(--console-border);
  background: #fff;
  color: var(--console-text-secondary);
}
@media (max-width: 700px) {
  .form-grid,
  .binding-row {
    grid-template-columns: 1fr;
  }
  .wide {
    grid-column: auto;
  }
  .remove {
    width: 100%;
  }
}
</style>
