<script setup lang="ts">
import { computed, ref } from "vue";

import { mergeProfileTerms, removeProfileTerm } from "@/utils/profileTerms";

const props = withDefaults(
  defineProps<{
    modelValue: string[];
    label: string;
    placeholder: string;
    hint?: string;
    maxItems?: number;
  }>(),
  {
    hint: "",
    maxItems: 32,
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string[]];
}>();

const draft = ref("");
const inputRef = ref<HTMLInputElement | null>(null);
const composing = ref(false);
const atLimit = computed(() => props.modelValue.length >= props.maxItems);

function addTerms(value: string): void {
  const next = mergeProfileTerms(props.modelValue, value, props.maxItems);
  draft.value = "";
  if (next.length !== props.modelValue.length) emit("update:modelValue", next);
}

function commitDraft(): void {
  if (composing.value || !draft.value.trim()) return;
  addTerms(draft.value);
}

function onInput(event: Event): void {
  draft.value = (event.target as HTMLInputElement).value;
  if (!composing.value && /[,，、;；\n]/.test(draft.value)) commitDraft();
}

function onKeydown(event: KeyboardEvent): void {
  if (composing.value || event.isComposing) return;
  if (["Enter", ",", "，", ";", "；"].includes(event.key)) {
    event.preventDefault();
    commitDraft();
    return;
  }
  if (event.key === "Backspace" && !draft.value && props.modelValue.length) {
    emit("update:modelValue", props.modelValue.slice(0, -1));
  }
}

function onPaste(event: ClipboardEvent): void {
  const text = event.clipboardData?.getData("text") ?? "";
  if (!text.trim()) return;
  event.preventDefault();
  addTerms(`${draft.value}${draft.value ? " " : ""}${text}`);
}

function onCompositionEnd(event: CompositionEvent): void {
  composing.value = false;
  draft.value = (event.target as HTMLInputElement).value;
  if (/[,，、;；\n]/.test(draft.value)) commitDraft();
}

function removeTerm(term: string): void {
  emit("update:modelValue", removeProfileTerm(props.modelValue, term));
}
</script>

<template>
  <fieldset class="profile-tag-editor">
    <legend class="sr-only">{{ label }}</legend>
    <div class="profile-tag-heading">
      <span aria-hidden="true">{{ label }}</span>
      <small aria-live="polite">已添加 {{ modelValue.length }} / {{ maxItems }}</small>
    </div>
    <div
      class="profile-tag-list"
      :class="{ 'is-focused': draft.length > 0 }"
      @click="inputRef?.focus()"
    >
      <button
        v-for="term in modelValue"
        :key="term"
        class="profile-tag"
        type="button"
        :aria-label="`移除${term}`"
        @click.stop="removeTerm(term)"
      >
        <span>{{ term }}</span>
        <span aria-hidden="true">×</span>
      </button>
      <input
        ref="inputRef"
        :value="draft"
        :placeholder="modelValue.length ? '继续添加…' : placeholder"
        :aria-label="`添加${label}`"
        :disabled="atLimit"
        @input="onInput"
        @keydown="onKeydown"
        @paste="onPaste"
        @blur="commitDraft"
        @compositionstart="composing = true"
        @compositionend="onCompositionEnd"
      >
    </div>
    <p v-if="hint" class="profile-tag-hint">{{ hint }}</p>
  </fieldset>
</template>

<style scoped>
.profile-tag-editor {
  display: grid;
  min-width: 0;
  margin: 0;
  border: 0;
  padding: 0;
}

.profile-tag-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 7px;
  color: var(--kb-sub, var(--c-text-sub));
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.profile-tag-heading small {
  color: var(--kb-muted, var(--c-text-muted));
  font-size: var(--text-caption);
  font-weight: var(--weight-medium);
}

.profile-tag-list {
  display: flex;
  flex-wrap: wrap;
  align-content: flex-start;
  gap: 7px;
  min-height: 48px;
  max-height: 144px;
  overflow-y: auto;
  border: 1px solid var(--kb-border, var(--c-border));
  border-radius: 8px;
  background: var(--c-surface);
  padding: 8px;
  cursor: text;
  scrollbar-gutter: stable;
}

.profile-tag-list:focus-within,
.profile-tag-list.is-focused {
  border-color: var(--kb-border-strong, var(--c-border-strong));
  box-shadow: 0 0 0 3px rgba(var(--c-brand-rgb), 0.08);
}

.profile-tag {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  max-width: 100%;
  height: 30px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.14);
  border-radius: 999px;
  background: var(--kb-green-soft, var(--c-brand-soft));
  color: var(--c-brand-link);
  padding: 0 9px 0 10px;
  font-size: var(--text-caption);
  line-height: 1;
  font-weight: var(--weight-semibold);
}

.profile-tag:hover {
  border-color: rgba(var(--c-brand-rgb), 0.28);
  background: var(--c-brand-soft);
}

.profile-tag span:first-child {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.profile-tag span:last-child {
  font-size: var(--text-chat);
  font-weight: var(--weight-regular);
  line-height: 1;
}

.profile-tag-list input {
  flex: 1 1 180px;
  min-width: 140px;
  height: 30px;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--kb-text, var(--c-text));
  padding: 0 4px;
  font: inherit;
  font-size: var(--text-caption);
}

.profile-tag-list input::placeholder {
  color: var(--kb-muted, var(--c-text-muted));
}

.profile-tag-list input:disabled {
  cursor: not-allowed;
}

.profile-tag-hint {
  margin: 6px 0 0;
  color: var(--kb-muted, var(--c-text-muted));
  font-size: var(--text-caption);
  font-weight: var(--weight-regular);
  line-height: 1.5;
}

@media (max-width: 720px) {
  .profile-tag-list {
    max-height: 176px;
  }
}
</style>
