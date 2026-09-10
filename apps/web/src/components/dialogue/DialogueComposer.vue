<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import type {
  ChatAttachmentDraft,
  DialogueSubmitPayload,
} from "@/types/chatAttachments";
import { UPLOAD_FILE_ACCEPT } from "@/utils/uploadFileValidation";
import { chatAttachmentStageLabel } from "@/utils/chatAttachmentJobPresentation";

const ACCEPTED_FILE_TYPES =
  `${UPLOAD_FILE_ACCEPT},image/png,image/jpeg,application/pdf`;

const props = withDefaults(
  defineProps<{
    modelValue?: string;
    disabled?: boolean;
    busy?: boolean;
    placeholder?: string;
    hint?: string;
    attachments?: ChatAttachmentDraft[];
  }>(),
  {
    modelValue: "",
    disabled: false,
    busy: false,
    placeholder: "输入订单号、销售指标或其他业务问题...",
    hint: "问题会交给理解大脑统一分析。",
    attachments: () => [],
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
  sendMessage: [payload: DialogueSubmitPayload];
  filesSelected: [files: File[]];
  removeAttachment: [attachmentId: string];
  retryAttachment: [attachmentId: string];
}>();

const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
const dragDepth = ref(0);
const isDragging = ref(false);

const readyAttachments = computed(() =>
  props.attachments.filter(
    (attachment) => attachment.status === "ready" && attachment.attachmentRef,
  ),
);
const hasPendingAttachments = computed(() =>
  props.attachments.some((attachment) =>
    ["uploading", "processing"].includes(attachment.status),
  ),
);
const canSubmit = computed(
  () =>
    !props.disabled &&
    !props.busy &&
    !hasPendingAttachments.value &&
    Boolean(props.modelValue.trim() || readyAttachments.value.length),
);
const attachmentStatusAnnouncement = computed(() => {
  const uploading = props.attachments.filter((item) => item.status === "uploading").length;
  const processing = props.attachments.filter((item) => item.status === "processing").length;
  const ready = readyAttachments.value.length;
  const failed = props.attachments.filter((item) => item.status === "error").length;
  const parts = [];
  if (uploading) parts.push(`${uploading} 个附件正在上传`);
  if (processing) parts.push(`${processing} 个附件正在处理`);
  if (ready) parts.push(`${ready} 个附件上传完成`);
  if (failed) parts.push(`${failed} 个附件上传失败`);
  return parts.join("，");
});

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
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`;
  });
}

function submit(): void {
  if (!canSubmit.value) return;
  const message =
    props.modelValue.trim() ||
    "请分析我上传的文件。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。";
  emit("sendMessage", {
    message,
    attachmentRefs: readyAttachments.value
      .map((attachment) => attachment.attachmentRef)
      .filter((value): value is string => Boolean(value)),
  });
  emit("update:modelValue", "");
  autoResize();
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
}

function openFilePicker(): void {
  if (props.disabled || props.busy) return;
  fileInputRef.value?.click();
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  if (files.length) emit("filesSelected", files);
  input.value = "";
}

function onDragEnter(event: DragEvent): void {
  if (!hasFiles(event) || props.disabled || props.busy) return;
  dragDepth.value += 1;
  isDragging.value = true;
}

function onDragLeave(): void {
  dragDepth.value = Math.max(0, dragDepth.value - 1);
  if (dragDepth.value === 0) isDragging.value = false;
}

function onDrop(event: DragEvent): void {
  dragDepth.value = 0;
  isDragging.value = false;
  if (props.disabled || props.busy) return;
  const files = Array.from(event.dataTransfer?.files ?? []);
  if (files.length) emit("filesSelected", files);
}

function hasFiles(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes("Files");
}

function applyAttachmentAction(action: "summary" | "key-points" | "risks"): void {
  const names = readyAttachments.value.map((attachment) => attachment.name).join("、");
  if (!names) return;
  const target = readyAttachments.value.length === 1 ? `文件：${names}` : `以下文件：${names}`;
  const prompts = {
    summary: `请分析${target}。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。`,
    "key-points": `请分析${target}。请先概括主题，再用编号提取关键要点，并标明可识别的页码或表格位置。`,
    risks: `请分析${target}。请先给出风险结论，再按风险点、依据、影响和建议清晰排版。`,
  } as const;
  emit("update:modelValue", prompts[action]);
  void nextTick(() => {
    textareaRef.value?.focus();
    autoResize();
  });
}

function formatFileSize(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

function fileType(name: string): string {
  return name.split(".").pop()?.toUpperCase() || "FILE";
}
</script>

<template>
  <footer class="dialogue-composer">
    <form
      class="composer-card"
      :class="{ 'is-dragging': isDragging, 'is-busy': busy }"
      :aria-busy="busy || hasPendingAttachments"
      @submit.prevent="submit"
      @dragenter.prevent="onDragEnter"
      @dragover.prevent
      @dragleave.prevent="onDragLeave"
      @drop.prevent="onDrop"
    >
      <span id="dialogue-composer-hint" class="sr-only">{{ hint }}</span>
      <textarea
        ref="textareaRef"
        :value="modelValue"
        :disabled="disabled || busy"
        :placeholder="placeholder"
        aria-label="输入对话问题"
        aria-describedby="dialogue-composer-hint"
        @input="updateDraft(($event.target as HTMLTextAreaElement).value)"
        @keydown="onKeydown"
      />

      <div v-if="attachments.length" class="attachment-list" aria-label="已选择的附件">
        <article
          v-for="attachment in attachments"
          :key="attachment.id"
          class="attachment-card"
          :class="`is-${attachment.status}`"
        >
          <span class="attachment-icon" aria-hidden="true">
            <AppIcon name="file" :size="17" />
            <small>{{ fileType(attachment.name) }}</small>
          </span>
          <span class="attachment-details">
            <strong :title="attachment.name">{{ attachment.name }}</strong>
            <small v-if="attachment.status === 'uploading'">
              正在上传 · {{ attachment.progress }}%
            </small>
            <small v-else-if="attachment.status === 'processing'">
              {{ chatAttachmentStageLabel(attachment.jobStage) }}
            </small>
            <small v-else-if="attachment.status === 'ready'">
              {{ formatFileSize(attachment.size) }} · 已就绪
            </small>
            <small v-else class="attachment-error" :title="attachment.error">
              {{ attachment.error || "上传失败" }}
            </small>
            <button
              v-if="attachment.status === 'error' && attachment.canRefreshJob"
              class="retry-attachment"
              type="button"
              @click="emit('retryAttachment', attachment.id)"
            >
              刷新状态
            </button>
            <span v-if="attachment.status === 'uploading'" class="upload-track">
              <span :style="{ width: `${attachment.progress}%` }" />
            </span>
          </span>
          <button
            class="remove-attachment"
            type="button"
            :aria-label="`移除附件 ${attachment.name}`"
            :title="['uploading', 'processing'].includes(attachment.status) ? '取消处理' : '移除附件'"
            @click="emit('removeAttachment', attachment.id)"
          >
            <AppIcon name="x" :size="14" />
          </button>
        </article>
      </div>

      <div v-if="readyAttachments.length" class="attachment-actions" aria-label="文件分析快捷操作">
        <span>基于文件提问</span>
        <button type="button" @click="applyAttachmentAction('summary')">总结文件</button>
        <button type="button" @click="applyAttachmentAction('key-points')">提取关键要点</button>
        <button type="button" @click="applyAttachmentAction('risks')">识别风险/异常</button>
      </div>

      <div class="composer-bottom">
        <div class="attachment-control">
          <input
            ref="fileInputRef"
            class="sr-only"
            type="file"
            multiple
            :accept="ACCEPTED_FILE_TYPES"
            :disabled="disabled || busy"
            @change="onFileChange"
          >
          <button
            class="paperclip-btn"
            type="button"
            :disabled="disabled || busy"
            aria-label="上传图片或文件"
            title="上传图片或文件"
            @click="openFilePicker"
          >
            <AppIcon name="paperclip" :size="21" />
          </button>
          <span v-if="isDragging" class="drop-prompt">松开即可上传</span>
          <span v-else class="file-support">图片、PDF、Word、Excel 或文本</span>
        </div>
        <div class="composer-bottom-actions">
          <span class="keyboard-hint"><kbd>Enter</kbd> 发送 / <kbd>Shift + Enter</kbd> 换行</span>
          <button
            class="send-btn"
            type="submit"
            :class="{ busy }"
            :disabled="!canSubmit"
            :aria-label="busy ? '正在处理' : '发送消息'"
          >
            <AppIcon :name="busy ? 'activity' : 'send'" :size="17" />
            <span>{{ busy ? "处理中" : "发送" }}</span>
          </button>
        </div>
      </div>
      <p class="sr-only" role="status" aria-live="polite">{{ attachmentStatusAnnouncement }}</p>
    </form>
  </footer>
</template>

<style scoped>
.dialogue-composer {
  flex: none;
  background: transparent;
  padding: 14px 34px 30px;
}

.composer-card {
  position: relative;
  width: min(100%, 1040px);
  margin: 0 auto;
  overflow: hidden;
  border: 1px solid rgba(36, 47, 40, 0.13);
  border-radius: 18px;
  background: rgba(255, 254, 250, 0.98);
  box-shadow: 0 18px 46px rgba(36, 35, 31, 0.085);
  padding: 18px 20px 14px;
}

.composer-card:focus-within {
  border-color: rgba(47, 123, 93, 0.42);
  box-shadow: 0 18px 46px rgba(36, 35, 31, 0.085);
}

.composer-card.is-dragging {
  border-color: var(--c-brand);
  background: linear-gradient(180deg, #f5fbf8 0%, #fffefa 100%);
  box-shadow:
    inset 0 0 0 2px rgba(47, 109, 85, 0.12),
    0 20px 48px rgba(36, 35, 31, 0.09);
}

textarea {
  width: 100%;
  min-height: 70px;
  max-height: 144px;
  border: 0;
  outline: 0;
  resize: none;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  font-size: 15px;
  line-height: 1.65;
}

textarea:focus-visible {
  outline: 0;
  box-shadow: none;
}

textarea::placeholder {
  color: #999f9a;
}

.attachment-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 2px 0 10px;
}

.attachment-card {
  display: grid;
  grid-template-columns: 40px minmax(0, 1fr) 28px;
  align-items: center;
  flex: 0 1 220px;
  width: min(220px, 100%);
  gap: 9px;
  min-width: 0;
  border: 1px solid var(--c-border);
  border-radius: 11px;
  background: #f8f6ef;
  padding: 8px 8px 8px 9px;
}

.attachment-card.is-ready {
  border-color: rgba(47, 143, 107, 0.2);
  background: var(--c-success-bg);
}

.attachment-card.is-error {
  border-color: rgba(159, 63, 50, 0.2);
  background: var(--c-danger-bg);
}

.attachment-icon {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 9px;
  background: #ffffff;
  color: var(--c-brand);
  box-shadow: inset 0 0 0 1px rgba(36, 47, 40, 0.08);
}

.attachment-icon small {
  margin-top: -5px;
  font: 700 7px/1 var(--font-mono);
}

.attachment-details {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.attachment-details strong {
  overflow: hidden;
  color: var(--c-text);
  font-size: 12px;
  font-weight: 750;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attachment-details small {
  overflow: hidden;
  color: var(--c-text-muted);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attachment-details .attachment-error {
  color: var(--c-danger);
}

.retry-attachment {
  width: fit-content;
  border: 0;
  background: transparent;
  padding: 0;
  color: var(--c-brand);
  font-size: 10px;
}

.upload-track {
  height: 3px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(47, 109, 85, 0.12);
}

.upload-track > span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--c-brand);
  transition: width 0.18s ease;
}

.remove-attachment,
.paperclip-btn {
  display: inline-grid;
  place-items: center;
  border: 0;
  background: transparent;
  color: var(--c-text-sub);
}

.remove-attachment {
  width: 28px;
  height: 28px;
  border-radius: 7px;
}

.remove-attachment:hover {
  background: rgba(36, 47, 40, 0.08);
  color: var(--c-text);
}

.attachment-actions {
  display: flex;
  align-items: center;
  gap: 7px;
  overflow-x: auto;
  margin: 0 0 11px;
  scrollbar-width: none;
}

.attachment-actions > span {
  flex: none;
  color: var(--c-text-muted);
  font-size: 11px;
}

.attachment-actions button {
  flex: none;
  min-height: 28px;
  border: 1px solid rgba(47, 109, 85, 0.16);
  border-radius: 999px;
  background: rgba(232, 242, 238, 0.72);
  color: var(--c-brand-deep);
  padding: 0 10px;
  font-size: 11px;
  font-weight: 700;
}

.attachment-actions button:hover {
  border-color: rgba(47, 109, 85, 0.34);
  background: var(--c-brand-soft);
}

.composer-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-top: 1px solid rgba(31, 35, 32, 0.085);
  padding-top: 11px;
}

.attachment-control,
.composer-bottom-actions {
  display: flex;
  align-items: center;
  min-width: 0;
}

.attachment-control {
  gap: 8px;
}

.paperclip-btn {
  width: 40px;
  height: 40px;
  flex: none;
  border-radius: 10px;
}

.paperclip-btn:hover:not(:disabled) {
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.paperclip-btn:disabled {
  opacity: 0.42;
}

.file-support,
.drop-prompt {
  overflow: hidden;
  color: var(--c-text-muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drop-prompt {
  color: var(--c-brand);
  font-weight: 750;
}

.composer-bottom-actions {
  flex: none;
  gap: 15px;
}

.keyboard-hint {
  color: #818781;
  font-size: 12px;
  white-space: nowrap;
}

kbd {
  font: inherit;
}

.send-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-width: 102px;
  min-height: 42px;
  border: 0;
  border-radius: 10px;
  background: linear-gradient(135deg, #167f68 0%, #0f705d 100%);
  box-shadow: 0 7px 18px rgba(15, 112, 93, 0.2);
  color: #ffffff;
  padding: 0 18px;
  font-size: 14px;
  font-weight: 800;
}

.send-btn:hover:not(:disabled) {
  background: linear-gradient(135deg, #0f705d 0%, #095d4d 100%);
  box-shadow: 0 9px 22px rgba(15, 112, 93, 0.26);
  transform: translateY(-1px);
}

.send-btn:disabled {
  box-shadow: none;
  background: #cfd4cf;
}

.send-btn.busy svg {
  animation: send-pulse 1.1s ease-in-out infinite;
}

@keyframes send-pulse {
  50% {
    opacity: 0.42;
  }
}

@media (max-width: 760px) {
  .dialogue-composer {
    padding: 10px 10px 16px;
  }

  .composer-card {
    border-radius: 15px;
    padding: 14px 14px 11px;
  }

  textarea {
    min-height: 62px;
  }

  .file-support,
  .keyboard-hint {
    display: none;
  }

  .composer-bottom-actions {
    gap: 8px;
  }

  .send-btn {
    min-width: 88px;
    padding: 0 13px;
  }
}

@media (max-width: 430px) {
  .attachment-actions > span {
    display: none;
  }

  .composer-bottom {
    gap: 8px;
  }
}
</style>
