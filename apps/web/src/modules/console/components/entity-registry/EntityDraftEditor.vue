<script setup lang="ts">
/* eslint-disable vue/html-closing-bracket-newline, vue/html-indent, vue/html-self-closing -- Prettier owns Vue template formatting. */
import { computed, nextTick, onMounted, reactive, ref, watch } from "vue";
import { ChevronDown, Plus, ShieldCheck, Sparkles, Trash2, X } from "@lucide/vue";

import AppSelect from "@/components/ui/AppSelect.vue";
import type { AppSelectOption } from "@/components/ui/select";

import type {
  CreateEntityRequest,
  EntityDraft,
  EntityRegistryBindingOption,
  EntityRegistryBindingSource,
  EntitySourceBinding,
  UpdateEntityRequest,
} from "@shared/entity-registry";

import { mergeEntityAliases, newEntityId } from "./entityDraftAssist";

const props = withDefaults(
  defineProps<{
    draft: EntityDraft | null;
    saving?: boolean;
    error?: string;
    entityTypes?: string[];
    bindingOptions?: EntityRegistryBindingOption[];
    bindingSources?: EntityRegistryBindingSource[];
  }>(),
  {
    saving: false,
    error: "",
    entityTypes: () => [],
    bindingOptions: () => [],
    bindingSources: () => [],
  },
);
const emit = defineEmits<{
  close: [];
  save: [payload: CreateEntityRequest | UpdateEntityRequest];
}>();

const nameInput = ref<HTMLInputElement | null>(null);
const advancedOpen = ref(false);
const form = reactive({
  entityId: "",
  canonicalName: "",
  entityType: "",
  aliasesText: "",
  enabled: false,
  bindings: [] as EntitySourceBinding[],
});

const isEditing = computed(() => props.draft !== null);
const extraAliases = computed(() =>
  form.aliasesText
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter(Boolean),
);
const aliases = computed(() => mergeEntityAliases(form.canonicalName, extraAliases.value));
const typeOptions = computed(() =>
  Array.from(
    new Set([...props.entityTypes, form.entityType].map((value) => value.trim()).filter(Boolean)),
  ).sort((left, right) => left.localeCompare(right, "zh-CN")),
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
  if (form.enabled && !form.bindings.length) return false;
  return true;
});

watch(
  () => props.draft,
  (draft) => {
    if (!draft) {
      form.entityId = makeEntityId();
      form.canonicalName = "";
      form.entityType = "";
      form.aliasesText = "";
      form.enabled = false;
      form.bindings = [];
      advancedOpen.value = false;
      return;
    }

    form.entityId = draft.entity_id;
    form.canonicalName = draft.canonical_name;
    form.entityType = draft.entity_type;
    form.aliasesText = draft.aliases
      .map((alias) => alias.value)
      .filter(
        (value) =>
          value.trim().toLocaleLowerCase("zh-CN") !==
          draft.canonical_name.trim().toLocaleLowerCase("zh-CN"),
      )
      .join("\n");
    form.enabled = draft.enabled;
    form.bindings = draft.source_bindings.map((binding) => ({ ...binding }));
    advancedOpen.value = Boolean(form.aliasesText || form.bindings.length || form.enabled);
  },
  { immediate: true },
);

onMounted(() => {
  void nextTick(() => nameInput.value?.focus());
});

function makeEntityId(): string {
  const uuid =
    typeof crypto !== "undefined" && "randomUUID" in crypto ? () => crypto.randomUUID() : undefined;
  return newEntityId(uuid);
}

function emptyBinding(): EntitySourceBinding {
  return { source_id: "", logical_field_ref: "", match_value: "" };
}

function addBinding(): void {
  const option = props.bindingOptions[0];
  form.bindings.push(
    option
      ? {
          source_id: option.source_id,
          logical_field_ref: option.logical_field_ref,
          match_value: "",
        }
      : emptyBinding(),
  );
  advancedOpen.value = true;
}

function removeBinding(index: number): void {
  form.bindings.splice(index, 1);
  if (!form.bindings.length) form.enabled = false;
}

function sourceChoicesFor(binding: EntitySourceBinding): EntityRegistryBindingSource[] {
  const choices = new Map<string, EntityRegistryBindingSource>();
  props.bindingSources.forEach((source) => choices.set(source.source_id, source));
  props.bindingOptions.forEach((option) => {
    if (!choices.has(option.source_id)) {
      choices.set(option.source_id, {
        source_id: option.source_id,
        display_name: option.source_id,
        source_type: "analytics",
        binding_enabled: true,
      });
    }
  });
  if (binding.source_id && !choices.has(binding.source_id)) {
    choices.set(binding.source_id, {
      source_id: binding.source_id,
      display_name: binding.source_id,
      source_type: "analytics",
      binding_enabled: false,
    });
  }
  return [...choices.values()];
}

function sourceTypeLabel(source: EntityRegistryBindingSource): string {
  return source.source_type === "knowledge" ? "知识库" : "结构化数据";
}

function sourceSelectOptionsFor(binding: EntitySourceBinding): AppSelectOption[] {
  return sourceChoicesFor(binding).map((source) => ({
    value: source.source_id,
    label: `${source.display_name}（${sourceTypeLabel(source)}）${
      source.binding_enabled ? "" : " · 当前不可字段绑定"
    }`,
    // Keep a persisted, no-longer-approved source visible so the user can correct it.
    disabled: !source.binding_enabled && source.source_id !== binding.source_id,
  }));
}

function optionsFor(binding: EntitySourceBinding): EntityRegistryBindingOption[] {
  const approved = props.bindingOptions.filter((option) => option.source_id === binding.source_id);
  if (approved.some((option) => option.logical_field_ref === binding.logical_field_ref)) {
    return approved;
  }
  return binding.logical_field_ref
    ? [
        ...approved,
        {
          source_id: binding.source_id,
          logical_field_ref: binding.logical_field_ref,
          display_name: binding.logical_field_ref,
        },
      ]
    : approved;
}

function fieldSelectOptionsFor(binding: EntitySourceBinding): AppSelectOption[] {
  return optionsFor(binding).map((option) => ({
    value: option.logical_field_ref,
    label: `${option.display_name}（${option.logical_field_ref}）`,
  }));
}

function resetBindingField(binding: EntitySourceBinding): void {
  binding.logical_field_ref =
    props.bindingOptions.find((option) => option.source_id === binding.source_id)
      ?.logical_field_ref ?? "";
}

function changeBindingSource(binding: EntitySourceBinding, sourceId: string): void {
  if (binding.source_id === sourceId) return;
  binding.source_id = sourceId;
  resetBindingField(binding);
}

function submit(): void {
  if (!canSave.value) return;
  const common = {
    canonical_name: form.canonicalName.trim(),
    entity_type: form.entityType.trim(),
    aliases: aliases.value,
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
      : { entity_id: form.entityId, ...common },
  );
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')" @keydown.esc.stop="emit('close')">
    <form
      class="editor"
      role="dialog"
      aria-modal="true"
      aria-labelledby="entity-editor-title"
      @submit.prevent="submit"
    >
      <header>
        <div>
          <p class="eyebrow">{{ isEditing ? "EDIT ENTITY DRAFT" : "QUICK ENTITY DRAFT" }}</p>
          <h2 id="entity-editor-title">{{ isEditing ? "编辑实体草稿" : "快速新增实体" }}</h2>
          <p class="intro">
            {{
              isEditing
                ? "修改内容只进入草稿，发布后才会影响运行时。"
                : "先填写类型和名称即可；系统会自动生成标识与主别名。"
            }}
          </p>
        </div>
        <button type="button" class="icon-button" aria-label="关闭编辑器" @click="emit('close')">
          <X :size="18" />
        </button>
      </header>

      <section class="quick-fields" aria-label="快速创建字段">
        <label>
          <span>实体类型</span>
          <input
            v-model="form.entityType"
            list="entity-type-options"
            maxlength="80"
            autocomplete="off"
            placeholder="选择已有类型或输入新类型"
          />
          <datalist id="entity-type-options">
            <option v-for="option in typeOptions" :key="option" :value="option" />
          </datalist>
        </label>
        <label>
          <span>标准名称</span>
          <input
            ref="nameInput"
            v-model="form.canonicalName"
            maxlength="128"
            autocomplete="off"
            placeholder="例如 T03"
          />
        </label>
      </section>

      <div class="automation-summary">
        <Sparkles :size="17" />
        <div>
          <strong>已自动处理</strong>
          <span
            >实体 ID：<code>{{ form.entityId }}</code></span
          >
          <span>主别名：{{ form.canonicalName.trim() || "将在填写名称后自动生成" }}</span>
        </div>
      </div>

      <button
        type="button"
        class="advanced-toggle"
        :aria-expanded="advancedOpen"
        aria-controls="entity-advanced-settings"
        @click="advancedOpen = !advancedOpen"
      >
        <span><strong>高级设置</strong><small>额外别名、来源绑定与发布启用</small></span>
        <ChevronDown :size="17" :class="{ rotated: advancedOpen }" />
      </button>

      <div v-if="advancedOpen" id="entity-advanced-settings" class="advanced-settings">
        <label>
          <span>额外别名（每行一个）</span>
          <textarea
            v-model="form.aliasesText"
            rows="3"
            placeholder="只填写不同于标准名称的叫法；重复项会自动去重"
          />
        </label>

        <section class="bindings" aria-labelledby="entity-bindings-title">
          <header>
            <div>
              <h3 id="entity-bindings-title">逻辑来源绑定</h3>
              <p>从已批准的逻辑字段中选择；只需手动填写该实体对应的匹配值。</p>
            </div>
            <button type="button" class="ghost" @click="addBinding">
              <Plus :size="15" />增加绑定
            </button>
          </header>
          <div v-if="!form.bindings.length" class="binding-empty">
            暂无绑定。选择受控逻辑字段后，再填写该实体在该字段中的匹配值。
          </div>
          <div v-for="(binding, index) in form.bindings" :key="index" class="binding-row">
            <label>
              <span>数据源</span>
              <AppSelect
                :model-value="binding.source_id"
                :options="sourceSelectOptionsFor(binding)"
                aria-label="选择数据源"
                placeholder="选择数据源"
                @update:model-value="changeBindingSource(binding, String($event))"
              />
            </label>
            <label>
              <span>逻辑字段</span>
              <AppSelect
                :model-value="binding.logical_field_ref"
                :options="fieldSelectOptionsFor(binding)"
                :disabled="!fieldSelectOptionsFor(binding).length"
                aria-label="选择逻辑字段"
                placeholder="该数据源暂无已批准字段"
                @update:model-value="binding.logical_field_ref = String($event)"
              />
            </label>
            <label>
              <span>匹配值</span>
              <input v-model="binding.match_value" maxlength="256" placeholder="例如：东华能源" />
            </label>
            <button
              type="button"
              class="remove"
              :aria-label="'删除第 ' + (index + 1) + ' 条绑定'"
              @click="removeBinding(index)"
            >
              <Trash2 :size="15" />
            </button>
          </div>
          <div v-if="bindingSources.length" class="source-catalog" aria-label="已同步系统来源">
            <span v-for="source in bindingSources" :key="source.source_id" class="source-catalog-item">
              <strong>{{ source.display_name }}</strong>
              <small>{{ source.source_type === "knowledge" ? "知识库检索来源" : "结构化数据来源" }}</small>
              <em :class="{ available: source.binding_enabled }">
                {{ source.binding_enabled ? "可绑定" : "仅检索，待字段审批" }}
              </em>
            </span>
          </div>
        </section>

        <label class="enabled-toggle">
          <input v-model="form.enabled" type="checkbox" :disabled="!form.bindings.length" />
          <span
            ><strong>发布后启用该实体</strong
            ><small>{{
              form.bindings.length
                ? "启用后仍需通过服务端来源、字段和冲突校验。"
                : "补充至少一条有效绑定后才可启用。"
            }}</small></span
          >
        </label>
      </div>

      <aside class="governance-note">
        <ShieldCheck :size="17" />
        <span
          >快速创建只保存草稿，不会自动发布。这里不会接收数据库地址、表名、物理列或
          SQL；所有绑定仍需通过服务端来源与逻辑字段目录校验。</span
        >
      </aside>

      <p v-if="error" class="dialog-error" role="alert">{{ error }}</p>

      <footer>
        <button type="button" class="ghost" @click="emit('close')">取消</button>
        <button type="submit" class="primary" :disabled="!canSave">
          {{ saving ? "正在保存…" : isEditing ? "保存修改" : "保存快速草稿" }}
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
  gap: 17px;
  width: min(720px, 100%);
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
  font-size: var(--text-body);
}
.eyebrow {
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.12em;
}
.intro {
  margin-top: 7px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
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
.quick-fields {
  display: grid;
  grid-template-columns: 0.8fr 1.2fr;
  gap: 14px;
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
.automation-summary {
  display: flex;
  gap: 11px;
  padding: 13px 14px;
  border: 1px solid rgba(47, 109, 85, 0.16);
  border-radius: 10px;
  background: linear-gradient(120deg, var(--console-primary-soft), #fbfcf8);
  color: var(--console-primary-ink);
}
.automation-summary > svg {
  flex: none;
  margin-top: 2px;
}
.automation-summary div {
  display: grid;
  gap: 3px;
}
.automation-summary span {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
.automation-summary code {
  color: var(--console-text-muted);
  font-family: var(--font-mono);
}
.advanced-toggle {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 12px 13px;
  border: 1px solid var(--console-border);
  border-radius: 9px;
  background: #fff;
  color: var(--console-text-secondary);
  text-align: left;
}
.advanced-toggle span {
  display: grid;
  gap: 2px;
}
.advanced-toggle strong {
  color: var(--console-text-primary);
}
.advanced-toggle small {
  color: var(--console-text-muted);
}
.advanced-toggle svg {
  transition: transform 160ms ease;
}
.advanced-toggle svg.rotated {
  transform: rotate(180deg);
}
.advanced-settings {
  display: grid;
  gap: 15px;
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
  font-size: var(--text-caption);
}
.binding-row {
  display: grid;
  grid-template-columns: 0.8fr 1.15fr 1fr 34px;
  gap: 9px;
  align-items: end;
}
.binding-empty {
  padding: 16px;
  text-align: center;
  color: var(--console-text-muted);
  background: var(--console-page-bg);
  border-radius: 8px;
}
.source-catalog {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.source-catalog-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 30px;
  padding: 5px 8px;
  color: var(--console-text-secondary);
  background: var(--console-page-bg);
  border: 1px solid var(--console-border);
  border-radius: 8px;
  font-size: var(--text-caption);
}
.source-catalog-item strong {
  color: var(--console-text-primary);
  font-weight: var(--weight-semibold);
}
.source-catalog-item small {
  color: var(--console-text-muted);
}
.source-catalog-item em {
  padding: 2px 5px;
  color: var(--console-text-muted);
  background: #f0eee7;
  border-radius: 999px;
  font-style: normal;
}
.source-catalog-item em.available {
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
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
  font-weight: var(--weight-regular);
}
.governance-note {
  display: flex;
  gap: 9px;
  padding: 11px 12px;
  border-radius: 9px;
  background: var(--console-primary-soft);
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  line-height: 1.6;
}
.governance-note svg {
  flex: none;
  margin-top: 1px;
}
.dialog-error {
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--console-danger);
  background: var(--console-danger-soft);
  font-size: var(--text-caption);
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
@media (prefers-reduced-motion: reduce) {
  .advanced-toggle svg {
    transition: none;
  }
}
@media (max-width: 700px) {
  .quick-fields,
  .binding-row {
    grid-template-columns: 1fr;
  }
  .remove {
    width: 100%;
  }
}
</style>
