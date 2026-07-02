<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import type { AdminKb } from "@/types/admin";

const props = withDefaults(
  defineProps<{
    disabled?: boolean;
    hasMessages?: boolean;
    knowledgeName?: string;
    knowledgeBases?: AdminKb[];
    selectedKnowledgeId?: string;
    knowledgePickerOpen?: boolean;
    knowledgeLoading?: boolean;
    knowledgeError?: string;
    uploadDisabled?: boolean;
    uploadDisabledReason?: string;
    uploading?: boolean;
  }>(),
  {
    disabled: false,
    hasMessages: false,
    knowledgeName: "",
    knowledgeBases: () => [],
    selectedKnowledgeId: "",
    knowledgePickerOpen: false,
    knowledgeLoading: false,
    knowledgeError: "",
    uploadDisabled: false,
    uploadDisabledReason: "",
    uploading: false,
  },
);

const emit = defineEmits<{
  sendMessage: [message: string];
  uploadFile: [payload: { file: File }];
  openKnowledgePicker: [];
  selectKnowledge: [kb: AdminKb];
  closeKnowledgePicker: [];
  clearKnowledge: [];
  newChat: [];
}>();

const draft = ref("");
const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const pickerWrapRef = ref<HTMLElement | null>(null);

function autoResize(): void {
  void nextTick(() => {
    const el = textareaRef.value;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, props.hasMessages ? 130 : 150)}px`;
  });
}

function submit(): void {
  const value = draft.value.trim();
  if (!value || props.disabled) return;
  emit("sendMessage", value);
  draft.value = "";
  autoResize();
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    submit();
  }
  if (event.key === "Escape" && props.knowledgePickerOpen) {
    emit("closeKnowledgePicker");
  }
}

function openFilePicker(): void {
  if (props.uploadDisabled || props.uploading) return;
  fileInputRef.value?.click();
}

function onFileSelected(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (file) emit("uploadFile", { file });
  input.value = "";
}

function onDocumentPointerDown(event: PointerEvent): void {
  if (!props.knowledgePickerOpen) return;
  const target = event.target as Node | null;
  if (target && pickerWrapRef.value?.contains(target)) return;
  emit("closeKnowledgePicker");
}

onMounted(() => {
  document.addEventListener("pointerdown", onDocumentPointerDown);
  autoResize();
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocumentPointerDown);
});
</script>

<template>
  <footer class="composer-wrap" :class="{ compact: hasMessages }">
    <form class="composer-card" @submit.prevent="submit">
      <textarea
        ref="textareaRef"
        v-model="draft"
        :disabled="disabled"
        placeholder="输入资料问题、订单查询或继续追问..."
        @input="autoResize"
        @keydown="onKeydown"
      />

      <div class="tool-row">
        <div class="tool-left">
          <input
            ref="fileInputRef"
            class="file-input"
            type="file"
            accept=".xls,.xlsx,.doc,.docx,.pdf,.txt,.md"
            :disabled="uploadDisabled || uploading"
            @change="onFileSelected"
          >
          <button
            class="icon-btn"
            type="button"
            :disabled="uploadDisabled || uploading"
            :title="uploadDisabled ? uploadDisabledReason || '请先选择知识库' : '上传附件'"
            @click="openFilePicker"
          >
            <AppIcon name="paperclip" />
          </button>

          <div ref="pickerWrapRef" class="knowledge-picker-wrap">
            <span v-if="knowledgeName" class="knowledge-pill" :title="`当前知识库：${knowledgeName}`">
              <button class="kb-trigger active" type="button" @click.stop="emit('openKnowledgePicker')">
                <AppIcon name="book" :size="14" />
                <span class="kb-trigger-text">{{ knowledgeName }}</span>
              </button>
              <button class="clear-kb-btn" type="button" title="清除知识库绑定" @click.stop="emit('clearKnowledge')">
                <AppIcon name="x" :size="12" />
              </button>
            </span>
            <button v-else class="kb-trigger" type="button" title="选择知识库" @click.stop="emit('openKnowledgePicker')">
              <AppIcon name="book" :size="14" />
              <span class="kb-trigger-text">知识库</span>
            </button>

            <section v-if="knowledgePickerOpen" class="knowledge-popover" @click.stop>
              <header class="popover-head">
                <strong>选择知识库</strong>
                <button type="button" @click="emit('clearKnowledge')">
                  <AppIcon name="x" :size="13" />
                  <span>取消绑定</span>
                </button>
              </header>

              <div class="kb-picker-list">
                <p v-if="knowledgeLoading" class="picker-state">正在加载知识库...</p>
                <p v-else-if="knowledgeError" class="picker-state error">{{ knowledgeError }}</p>
                <p v-else-if="!knowledgeBases.length" class="picker-state">暂无可选知识库</p>
                <template v-else>
                  <button
                    v-for="kb in knowledgeBases"
                    :key="kb.kb_id"
                    class="kb-picker-item"
                    :class="{ selected: kb.kb_id === selectedKnowledgeId }"
                    type="button"
                    @click="emit('selectKnowledge', kb)"
                  >
                    <span class="kb-picker-icon" aria-hidden="true">
                      <AppIcon name="book" />
                    </span>
                    <span class="kb-picker-text">
                      <strong>{{ kb.name || '未命名知识库' }}</strong>
                      <small>{{ kb.kb_id }} · {{ kb.file_count }} files</small>
                    </span>
                    <span v-if="kb.kb_id === selectedKnowledgeId" class="kb-check" aria-label="已选中">
                      <AppIcon name="check" />
                    </span>
                  </button>
                </template>
              </div>
            </section>
          </div>
        </div>

        <div class="tool-right">
          <button class="icon-btn new-chat-btn" type="button" title="新对话" @click="emit('newChat')">
            <AppIcon name="plus" />
          </button>
          <button class="send-btn" type="submit" :disabled="disabled || !draft.trim()" title="发送 (Enter)">
            <AppIcon name="send" :size="14" />
            <span>发送</span>
          </button>
        </div>
      </div>
    </form>
  </footer>
</template>

<style scoped>
.composer-wrap {
  width: min(820px, calc(100% - 48px));
  margin: 0 auto;
}

.composer-wrap.compact {
  flex: none;
  width: 100%;
  border-top: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: 14px 24px 16px;
}

.composer-card {
  width: 100%;
  max-width: 820px;
  margin: 0 auto;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  box-shadow: var(--sh-1);
  padding: 12px 14px;
}

.composer-card:focus-within {
  border-color: var(--c-brand);
  box-shadow: 0 0 0 3px rgba(31, 74, 133, 0.1);
}

textarea {
  width: 100%;
  min-height: 60px;
  max-height: 150px;
  border: 0;
  outline: none;
  resize: none;
  background: transparent;
  color: var(--c-text);
  padding: 4px 2px 8px;
  font-family: inherit;
  font-size: 14px;
  line-height: 1.65;
}

.compact textarea {
  min-height: 44px;
}

textarea::placeholder {
  color: var(--c-text-muted);
}

.tool-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border-top: 1px solid var(--c-border);
  margin-top: 4px;
  padding-top: 10px;
}

.tool-left,
.tool-right {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.tool-left {
  flex-wrap: wrap;
}

.file-input {
  display: none;
}

.icon-btn,
.kb-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 28px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  color: var(--c-text-sub);
  font-size: 12px;
}

.icon-btn {
  width: 28px;
}

.icon-btn:hover:not(:disabled),
.kb-trigger:hover {
  border-color: var(--c-border-strong);
  background: var(--c-surface-hover);
  color: var(--c-text);
}

.icon-btn:disabled {
  opacity: 0.45;
}

.kb-trigger {
  gap: 5px;
  max-width: 240px;
  padding: 0 10px;
}

.kb-trigger.active {
  border-color: var(--c-brand);
  background: var(--c-brand-soft);
  color: var(--c-brand);
  font-weight: 600;
}

.kb-trigger-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.knowledge-picker-wrap {
  position: relative;
  min-width: 0;
}

.knowledge-pill {
  display: inline-flex;
  align-items: center;
  gap: 2px;
}

.clear-kb-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 28px;
  border: 1px solid var(--c-border);
  border-left: 0;
  border-radius: 0 var(--r-md) var(--r-md) 0;
  margin-left: -1px;
  background: var(--c-surface);
  color: var(--c-text-muted);
}

.clear-kb-btn:hover {
  border-color: var(--c-danger-bg);
  background: var(--c-danger-bg);
  color: var(--c-danger);
}

.knowledge-popover {
  position: absolute;
  left: 0;
  bottom: 36px;
  z-index: 30;
  width: min(360px, calc(100vw - 80px));
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  box-shadow: var(--sh-3);
  overflow: hidden;
}

.popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: 42px;
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface-2);
  padding: 0 14px;
}

.popover-head strong {
  color: var(--c-text);
  font-size: 13px;
  font-weight: 600;
}

.popover-head button {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  border: 0;
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--c-text-muted);
  padding: 0 8px;
  font-size: 12px;
}

.popover-head button:hover {
  background: var(--c-surface-hover);
  color: var(--c-text-sub);
}

.kb-picker-list {
  max-height: 320px;
  overflow-y: auto;
  padding: 6px;
}

.kb-picker-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 46px;
  border: 0;
  border-radius: var(--r-md);
  background: transparent;
  padding: 8px 10px;
  text-align: left;
}

.kb-picker-item:hover {
  background: var(--c-surface-hover);
}

.kb-picker-item.selected {
  background: var(--c-brand-soft);
}

.kb-picker-icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: var(--r-md);
  background: var(--c-surface-2);
  color: var(--c-text-sub);
}

.selected .kb-picker-icon {
  background: var(--c-brand);
  color: #fff;
}

.kb-picker-text {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}

.kb-picker-text strong,
.kb-picker-text small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kb-picker-text strong {
  color: var(--c-text);
  font-size: 13px;
  font-weight: 600;
}

.kb-picker-text small {
  color: var(--c-text-muted);
  font-size: 11px;
}

.kb-check {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  color: var(--c-brand);
}

.picker-state {
  margin: 0;
  padding: 18px 12px;
  color: var(--c-text-muted);
  font-size: 13px;
  text-align: center;
}

.picker-state.error {
  color: var(--c-danger);
}

.new-chat-btn {
  color: var(--c-brand);
}

.new-chat-btn:hover {
  border-color: var(--c-brand);
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.send-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  border: 0;
  border-radius: var(--r-md);
  background: var(--c-brand);
  color: #fff;
  padding: 0 14px;
  font-size: 12px;
  font-weight: 600;
}

.send-btn:hover:not(:disabled) {
  background: var(--c-brand-hover);
}

.send-btn:disabled {
  background: var(--c-border-strong);
  color: rgba(255, 255, 255, 0.85);
}

@media (max-width: 900px) {
  .composer-wrap {
    width: calc(100vw - var(--sidebar-w-collapsed) - 28px);
  }

  .composer-wrap.compact {
    width: 100%;
    padding: 12px;
  }
}

@media (max-width: 520px) {
  .tool-row {
    align-items: stretch;
    flex-direction: column;
  }

  .tool-right {
    justify-content: flex-end;
  }

  .send-btn span {
    display: none;
  }

  .send-btn {
    width: 32px;
    justify-content: center;
    padding: 0;
  }
}
</style>
