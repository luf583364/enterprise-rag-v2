<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import StreamingOutputToggle from "@/components/StreamingOutputToggle.vue";
import type { AdminKb } from "@/types/admin";

const props = withDefaults(
  defineProps<{
    modelValue?: string;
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
    placeholder?: string;
  }>(),
  {
    modelValue: "",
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
    placeholder: "输入资料问题、订单查询或继续追问...",
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
  sendMessage: [message: string];
  uploadFile: [payload: { file: File }];
  openKnowledgePicker: [];
  selectKnowledge: [kb: AdminKb];
  closeKnowledgePicker: [];
  clearKnowledge: [];
  newChat: [];
}>();

const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const pickerWrapRef = ref<HTMLElement | null>(null);

watch(
  () => props.modelValue,
  () => autoResize(),
);

function updateDraft(value: string): void {
  emit("update:modelValue", value);
  autoResize();
}

function autoResize(): void {
  void nextTick(() => {
    const el = textareaRef.value;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, props.hasMessages ? 126 : 142)}px`;
  });
}

function submit(): void {
  const value = props.modelValue.trim();
  if (!value || props.disabled) return;
  emit("sendMessage", value);
  emit("update:modelValue", "");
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
    <form class="composer-card" :class="{ compact: hasMessages }" @submit.prevent="submit">
      <textarea
        ref="textareaRef"
        :value="modelValue"
        :disabled="disabled"
        :placeholder="placeholder"
        @input="updateDraft(($event.target as HTMLTextAreaElement).value)"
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

          <StreamingOutputToggle />

          <div ref="pickerWrapRef" class="knowledge-picker-wrap">
            <span v-if="knowledgeName && selectedKnowledgeId" class="knowledge-pill" :title="`当前知识库：${knowledgeName}`">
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
              <span class="kb-trigger-text">{{ knowledgeName || "知识库" }}</span>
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
                      <strong>{{ kb.name || "未命名知识库" }}</strong>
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
          <button class="send-btn" type="submit" :disabled="disabled || !modelValue.trim()" title="发送 (Enter)">
            <AppIcon name="send" :size="14" />
            <span>发送</span>
          </button>
        </div>
      </div>

      <p class="composer-hint">回答将基于当前绑定知识库与授权业务数据生成。</p>
    </form>
  </footer>
</template>

<style scoped>
.composer-wrap {
  width: 100%;
}

.composer-wrap.compact {
  flex: none;
  border-top: 0;
  background: transparent;
  padding: 10px clamp(16px, 3vw, 32px) 24px;
}

.composer-card {
  width: 100%;
  min-height: 136px;
  border: 1px solid rgba(31, 35, 32, 0.13);
  border-radius: 14px;
  background: #fffefa;
  box-shadow: 0 18px 44px rgba(36, 35, 31, 0.08);
  padding: 18px 20px 14px;
}

.composer-wrap.compact .composer-card {
  width: min(100%, 1040px);
  max-width: 1040px;
  min-height: 108px;
  margin: 0 auto;
}

.composer-card:focus-within {
  border-color: #2f7b5d;
  box-shadow: 0 0 0 3px rgba(47, 123, 93, 0.12);
}

textarea {
  width: 100%;
  min-height: 62px;
  max-height: 142px;
  border: 0;
  outline: none;
  resize: none;
  background: transparent;
  color: #242621;
  padding: 0 0 14px;
  font-family: inherit;
  font-size: 16px;
  line-height: 1.65;
}

.compact textarea {
  min-height: 46px;
}

textarea::placeholder {
  color: #a7a39a;
}

.tool-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-top: 1px solid rgba(31, 35, 32, 0.09);
  padding-top: 12px;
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
  height: 30px;
  border: 1px solid #e3e0d8;
  border-radius: 8px;
  background: #fffefa;
  color: #555951;
  font-size: 13px;
}

.icon-btn {
  width: 34px;
  height: 34px;
}

.icon-btn:hover:not(:disabled),
.kb-trigger:hover {
  border-color: #b9cfc2;
  background: #f2f7f4;
  color: #242621;
}

.icon-btn:disabled {
  opacity: 0.45;
}

.kb-trigger {
  gap: 6px;
  max-width: 240px;
  height: 34px;
  padding: 0 10px;
}

.kb-trigger.active {
  border-color: #c8ddd1;
  background: #edf6f1;
  color: #2f6d55;
  font-weight: 700;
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
  width: 26px;
  height: 34px;
  border: 1px solid #e3e0d8;
  border-left: 0;
  border-radius: 0 8px 8px 0;
  margin-left: -1px;
  background: #ffffff;
  color: #98a2b3;
}

.clear-kb-btn:hover {
  border-color: #fee2e2;
  background: #fef2f2;
  color: #dc2626;
}

.knowledge-popover {
  position: absolute;
  left: 0;
  bottom: 38px;
  z-index: 30;
  width: min(360px, calc(100vw - 80px));
  border: 1px solid #e7e3dc;
  border-radius: 12px;
  background: #ffffff;
  box-shadow: 0 18px 36px rgba(11, 31, 58, 0.14);
  overflow: hidden;
}

.popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: 42px;
  border-bottom: 1px solid #eef1f6;
  background: #faf9f5;
  padding: 0 14px;
}

.popover-head strong {
  color: #172033;
  font-size: 13px;
  font-weight: 700;
}

.popover-head button {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #667085;
  padding: 0 8px;
  font-size: 12px;
}

.popover-head button:hover {
  background: #f0f4fb;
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
  border-radius: 8px;
  background: transparent;
  padding: 8px 10px;
  text-align: left;
}

.kb-picker-item:hover {
  background: #f8fbff;
}

.kb-picker-item.selected {
  background: #eaf2ff;
}

.kb-picker-icon {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: #f1f5f9;
  color: #667085;
}

.selected .kb-picker-icon {
  background: #2563eb;
  color: #ffffff;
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
  color: #172033;
  font-size: 13px;
  font-weight: 700;
}

.kb-picker-text small {
  color: #98a2b3;
  font-size: 11px;
}

.kb-check {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  color: #2563eb;
}

.picker-state {
  margin: 0;
  padding: 18px 12px;
  color: #98a2b3;
  font-size: 13px;
  text-align: center;
}

.picker-state.error {
  color: #dc2626;
}

.new-chat-btn {
  color: #2f6d55;
}

.new-chat-btn:hover {
  border-color: #b9cfc2;
  background: #edf6f1;
}

.send-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 38px;
  border: 0;
  border-radius: 8px;
  background: #0f8f72;
  color: #ffffff;
  padding: 0 18px;
  font-size: 14px;
  font-weight: 800;
}

.send-btn:hover:not(:disabled) {
  background: #087960;
}

.send-btn:disabled {
  background: #d7dce5;
  color: rgba(255, 255, 255, 0.86);
}

.composer-hint {
  margin: 9px 0 0;
  color: #8b897f;
  font-size: 13px;
  text-align: center;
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
    width: 34px;
    justify-content: center;
    padding: 0;
  }
}
</style>
