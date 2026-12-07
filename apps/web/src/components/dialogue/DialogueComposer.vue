<script setup lang="ts">
import AttachmentThumbnail from "./AttachmentThumbnail.vue";
import { attachmentFormat, formatAttachmentSize } from "@/utils/attachmentPresentation";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, nextTick, ref, watch } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import AnswerModelPicker from "./AnswerModelPicker.vue";
import type {
  ChatAttachmentDraft,
  DialogueSubmitPayload,
} from "@/types/chatAttachments";
import { UPLOAD_FILE_ACCEPT } from "@/utils/uploadFileValidation";
import { chatAttachmentStageLabel } from "@/utils/chatAttachmentJobPresentation";
import { Cloud, CornerDownRight, FileText, Globe, LockKeyhole, Paperclip, Pencil, Square, Trash2 } from "@lucide/vue";
import { networkReason } from "@/api/networkPolicy";
import type { AnswerMethod, AnswerMethodAvailabilityV1, AnswerModelOptionV1 } from "@shared/networkPolicy";
import type { QueuedDialogueMessage } from "@/stores/dialogue";
import type { RouteClarification } from "@/types/events";

const ACCEPTED_FILE_TYPES = computed(() =>
  `${UPLOAD_FILE_ACCEPT},image/png,image/jpeg,application/pdf` + (props.allowCsv ? ",.csv" : ""));

const props = withDefaults(
  defineProps<{
    modelValue?: string;
    sessionId?: string;
    identityRevision?: number;
    disabled?: boolean;
    busy?: boolean;
    canStop?: boolean;
    continuingTask?: boolean;
    clarification?: { messageId: string; expiresAt: string; question: string } | null;
    clarificationError?: string;
    subjectChoice?: (NonNullable<RouteClarification["subject_choice"]> & { pendingId: string }) | null;
    queueEnabled?: boolean;
    queuedMessages?: QueuedDialogueMessage[];
    placeholder?: string;
    hint?: string;
    attachments?: ChatAttachmentDraft[];
    networkVisible?: boolean;
    answerMethod?: AnswerMethod | null;
    answerMethods?: AnswerMethodAvailabilityV1[];
    answerModelId?: string | null;
    reasoningEffort?: import("@shared/modelAccess").ReasoningEffort | null;
    answerModels?: AnswerModelOptionV1[];
    canConfigureModels?: boolean;
    networkBusy?: boolean;
    networkError?: string;
    allowCsv?: boolean;
  }>(),
  {
    modelValue: "",
    sessionId: "",
    identityRevision: 0,
    disabled: false,
    busy: false,
    canStop: false,
    continuingTask: false,
    queueEnabled: false,
    queuedMessages: () => [],
    placeholder: "输入订单号、销售指标或其他业务问题...",
    hint: "可以直接提问、补充条件或更正要求。",
    attachments: () => [],
    networkVisible: false,
    answerMethod: null,
    answerMethods: () => [],
    answerModelId: null,
    answerModels: () => [],
    canConfigureModels: false,
    networkBusy: false,
    networkError: "",
    allowCsv: false,
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
  sendMessage: [payload: DialogueSubmitPayload];
  stop: [];
  cancelTask: [];
  clarificationAnswer: [payload: { messageId: string; answer: string }];
  subjectChoice: [payload: { pendingId: string; optionId: string }];
  filesSelected: [files: File[]];
  removeAttachment: [attachmentId: string];
  retryAttachment: [attachmentId: string];
  answerMethod: [method: AnswerMethod];
  answerModel: [modelEntryId: string];
  reasoningEffort: [value: import("@shared/modelAccess").ReasoningEffort | null];
  refreshNetwork: [];
  refreshModels: [];
  queueMessage: [content: string];
  editQueuedMessage: [id: string];
  updateQueuedMessage: [id: string, content: string];
  saveQueuedMessage: [id: string];
  deleteQueuedMessage: [id: string];
  resumeQueuedMessages: [];
}>();

const clarificationAnswer = ref("");
const clarificationInput = ref<HTMLTextAreaElement | null>(null);
const clarificationExpired = ref(false);
const clarificationLocked = computed(() => props.disabled || props.busy || clarificationExpired.value);
watch(() => [props.sessionId, props.identityRevision, props.clarification?.messageId], () => {
  clarificationAnswer.value = "";
});
watch([clarificationInput, clarificationLocked], ([input, locked]) => {
  if (!locked) input?.focus({ preventScroll: true });
}, { flush: "post" });
watch(() => props.clarification?.expiresAt, (expiresAt, _, onCleanup) => {
  const remaining = expiresAt ? Date.parse(expiresAt) - Date.now() : 0;
  clarificationExpired.value = !Number.isFinite(remaining) || remaining <= 0;
  if (typeof window !== "undefined" && !clarificationExpired.value) {
    const timer = setTimeout(() => { clarificationExpired.value = true; }, remaining);
    onCleanup(() => clearTimeout(timer));
  }
}, { immediate: true });

function submitClarification(): void {
  const pending = props.clarification;
  const answer = clarificationAnswer.value.trim();
  if (pending && !clarificationLocked.value && answer) {
    emit("clarificationAnswer", { messageId: pending.messageId, answer });
  }
}

const fallbackModelLabel = computed(() => selectedMethod.value?.model_summary.find(item => item.purpose_id === "answer")?.display_name ?? "暂无可用模型");
const methodMenu = ref<HTMLDetailsElement | null>(null);
const methodLabels: Record<AnswerMethod, string> = { intranet: "内网问答", cloud: "云端问答", web_search: "联网搜索" };
const methodHints: Record<AnswerMethod, string> = {
  intranet: "内部知识与文件分析", cloud: "使用获准的外部模型", web_search: "查询公开网页与最新资料",
};
const selectedMethod = computed(() =>
  props.answerMethods.find((method) => method.answer_method === props.answerMethod),
);
const recipientCount = computed(() => new Set(selectedMethod.value?.recipients.map(item => item.destination_id)).size);
const selectedMethodScope = computed(() => {
  if (!selectedMethod.value?.available) return "";
  if (selectedMethod.value.answer_method === "intranet") return "仅使用内网服务";
  const names = [...new Set(selectedMethod.value.recipients.map((item) => item.display_name))];
  return names.length ? `将发送至 ${names.join("、")}` : "";
});
const canOpenMethodMenu = computed(() => !props.networkBusy && !props.busy && props.answerMethods.length > 0);
const methodSwitchUnavailable = computed(() => !props.networkError && props.answerMethods.length > 0 &&
  props.answerMethods.every(method => !method.available && method.reason_code === "network_modes_unavailable"));
const answerMethodLabel = computed(() => {
  if (props.answerMethod) {
    if (props.answerMethod === 'intranet') return '内网';
    const label = props.answerMethod === 'cloud' ? '云端' : '联网搜索';
    return selectedMethod.value?.available && recipientCount.value ? `${label} · ${recipientCount.value} 个服务` : label;
  }
  if (props.networkBusy) return "正在确认回答方式…";
  if (!props.answerMethods.length) return "回答方式暂不可用";
  if (methodSwitchUnavailable.value) return "回答方式";
  if (props.answerMethods.every((method) => !method.available)) return "回答方式暂不可用";
  return "选择回答方式";
});
function chooseMethod(method: AnswerMethod): void {
  if (!canOpenMethodMenu.value) return;
  emit("answerMethod", method);
  if (methodMenu.value) methodMenu.value.open = false;
}
function guardMethodMenu(event: MouseEvent): void {
  if (!canOpenMethodMenu.value) event.preventDefault();
}
function closeMethodMenu(event: KeyboardEvent): void {
  if (event.key !== "Escape" || !methodMenu.value) return;
  methodMenu.value.open = false;
  methodMenu.value.querySelector("summary")?.focus();
  event.stopPropagation();
}

const textareaRef = ref<HTMLTextAreaElement | null>(null);
const fileInputRef = ref<HTMLInputElement | null>(null);
function onPaste(event: ClipboardEvent): void {
  if (props.disabled || props.busy || props.queuedMessages.length) return;
  const images = Array.from(event.clipboardData?.files ?? []).filter(file => ["image/png", "image/jpeg"].includes(file.type));
  if (!images.length) return;
  event.preventDefault();
  emit("filesSelected", images);
}
const dragDepth = ref(0);
const isDragging = ref(false);
defineExpose({ focus: () => textareaRef.value?.focus() });

const readyAttachments = computed(() =>
  props.attachments.filter(
    (attachment) => attachment.status === "ready" && attachment.attachmentRef,
  ),
);
const hasPendingAttachments = computed(() =>
  props.attachments.some((attachment) =>
    ["uploading", "processing"].includes(attachment.status) || Boolean(attachment.originalRef && attachment.status !== "ready"),
  ),
);
const canSubmit = computed(
  () =>
    !props.disabled &&
    (!props.busy || (props.queueEnabled && !props.attachments.length)) &&
    (!props.queuedMessages.length || !props.attachments.length) &&
    !hasPendingAttachments.value &&
    Boolean(props.modelValue.trim()),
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
  autoResize,
);

function updateDraft(value: string): void {
  emit("update:modelValue", value);
  autoResize();
}

function autoResize(): void {
  void nextTick(() => {
    const el = textareaRef.value;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${el.scrollHeight}px`;
  });
}

watch(textareaRef, (element, _previous, onCleanup) => {
  if (!element) return;
  autoResize();
  if (typeof ResizeObserver === "undefined") return;
  let width = 0;
  const observer = new ResizeObserver(([entry]) => {
    // Reflow wrapped drafts after a sidebar or window resize, without a height feedback loop.
    if (entry.contentRect.width === width) return;
    width = entry.contentRect.width;
    autoResize();
  });
  observer.observe(element);
  onCleanup(() => observer.disconnect());
});

function submit(): void {
  if (!canSubmit.value) return;
  const message = props.modelValue.trim();
  if (props.queueEnabled && (props.busy || (props.queuedMessages.length && !props.continuingTask)) && !props.attachments.length) {
    emit("queueMessage", message);
  } else {
    emit("sendMessage", {
      message,
      attachmentRefs: readyAttachments.value
        .map((attachment) => attachment.attachmentRef)
        .filter((value): value is string => Boolean(value)),
    });
  }
  emit("update:modelValue", "");
  autoResize();
}

function stopIfRunning(event: MouseEvent): void {
  if (!props.canStop) return;
  // Vue may restore type="submit" before the browser performs the click's default action.
  event.preventDefault();
  emit("stop");
}

function onKeydown(event: KeyboardEvent): void {
  if (event.isComposing) return;
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
}

function openFilePicker(): void {
  if (props.disabled || props.busy || props.queuedMessages.length) return;
  fileInputRef.value?.click();
}

function onFileChange(event: Event): void {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  if (files.length) emit("filesSelected", files);
  input.value = "";
}

function onDragEnter(event: DragEvent): void {
  if (!hasFiles(event) || props.disabled || props.busy || props.queuedMessages.length) return;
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
  if (props.disabled || props.busy || props.queuedMessages.length) return;
  const files = Array.from(event.dataTransfer?.files ?? []);
  if (files.length) emit("filesSelected", files);
}

function hasFiles(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes("Files");
}

function applyAttachmentAction(action: "summary" | "key-points" | "risks"): void {
  if (props.modelValue.trim()) { textareaRef.value?.focus(); return; }
  const names = readyAttachments.value.map((attachment) => attachment.name).join("、");
  if (!names) return;
  const target = `文件（${names}）`;
  const prompts = {
    summary: `请总结${target}。`,
    "key-points": `请提取${target}的关键要点。`,
    risks: `请检查${target}中的风险或异常，并说明依据。`,
  } as const;
  emit("update:modelValue", prompts[action]);
  void nextTick(() => {
    textareaRef.value?.focus();
    autoResize();
  });
}

</script>

<template>
  <footer class="dialogue-composer">
    <section v-if="queuedMessages.length" class="queued-messages" aria-label="待发送提问">
      <p class="queue-caption">{{ queuedMessages.length }} 条待发送<span v-if="continuingTask"> · 补充或取消当前问题后可发送</span><span v-else-if="busy"> · 当前回答结束后发送</span></p>
      <article v-for="(item, index) in queuedMessages" :key="item.id" class="queued-message">
        <CornerDownRight class="queued-message-icon" :size="16" aria-hidden="true" />
        <div class="queued-message-content">
          <textarea
            v-if="item.editing" :value="item.content" :aria-label="`编辑待发送提问 ${index + 1}`"
            @input="emit('updateQueuedMessage', item.id, ($event.target as HTMLTextAreaElement).value)"
            @keydown.ctrl.enter.prevent="emit('saveQueuedMessage', item.id)"
          />
          <p v-else :title="item.content">{{ item.content }}</p>
          <small v-if="item.error" class="queued-error" role="status">{{ item.error }}</small>
        </div>
        <div class="queued-message-actions">
          <button v-if="item.editing" type="button" :disabled="!item.content.trim()" @click="emit('saveQueuedMessage', item.id)">保存</button>
          <button v-else type="button" :aria-label="`编辑待发送提问 ${index + 1}`" title="编辑" @click="emit('editQueuedMessage', item.id)"><Pencil :size="15" /></button>
          <button v-if="index === 0 && item.error && !item.editing" type="button" :disabled="busy || disabled || continuingTask" @click="emit('resumeQueuedMessages')">发送</button>
          <button type="button" :aria-label="`删除待发送提问 ${index + 1}`" title="删除" @click="emit('deleteQueuedMessage', item.id)"><Trash2 :size="15" /></button>
        </div>
      </article>
    </section>
    <form v-if="clarification" class="composer-clarification" aria-labelledby="composer-clarification-title"
      :aria-busy="busy" @submit.prevent="submitClarification">
      <div class="composer-continuation">
        <strong id="composer-clarification-title">补充信息</strong>
        <button v-if="!clarificationExpired" type="button" :disabled="clarificationLocked" @click="emit('cancelTask')">
          取消当前任务
        </button>
      </div>
      <p v-if="clarificationExpired" role="status">本次补充已过期，请重新提出完整问题。</p>
      <template v-else>
        <p id="composer-clarification-question">{{ clarification.question }}</p>
        <div v-if="subjectChoice" class="composer-clarification__choices" role="group" aria-label="确认查询主体">
          <button v-for="option in subjectChoice.options" :key="option.option_id" type="button"
            :disabled="clarificationLocked" @click="emit('subjectChoice', { pendingId: subjectChoice.pendingId, optionId: option.option_id })">
            {{ option.label }}
          </button>
          <button v-if="subjectChoice.all_option_id" type="button" :disabled="clarificationLocked"
            @click="emit('subjectChoice', { pendingId: subjectChoice.pendingId, optionId: subjectChoice.all_option_id })">
            都看一下
          </button>
        </div>
        <textarea ref="clarificationInput" v-model="clarificationAnswer" rows="2" maxlength="16000"
          aria-label="你的补充" aria-describedby="composer-clarification-question"
          :placeholder="subjectChoice ? '或填写完整公司名称…' : '在这里补充信息…'" :disabled="clarificationLocked"
          @keydown.ctrl.enter.prevent="!$event.isComposing && submitClarification()" />
        <p v-if="clarificationError" class="composer-clarification__error" role="alert">{{ clarificationError }}</p>
        <div class="composer-clarification__actions">
          <span>已确认的条件会保留</span>
          <button type="submit" :disabled="clarificationLocked || !clarificationAnswer.trim()">{{ busy ? '正在继续…' : '继续' }}</button>
        </div>
      </template>
    </form>
    <div v-else-if="continuingTask" class="composer-continuation composer-continuation--standalone" role="status">
      <span>继续当前问题 · 已确认条件保留</span>
      <button type="button" aria-label="取消当前任务" :disabled="disabled || busy" @click="emit('cancelTask')">取消当前任务</button>
    </div>
    <form
      class="composer-card field-shell"
      :class="{ 'is-dragging': isDragging, 'is-busy': busy }"
      :aria-busy="hasPendingAttachments"
      @submit.prevent="submit"
      @dragenter.prevent="onDragEnter"
      @dragover.prevent
      @dragleave.prevent="onDragLeave"
      @drop.prevent="onDrop"
    >
      <span id="dialogue-composer-hint" class="sr-only">{{ hint }}</span>
      <div v-if="attachments.length" class="attachment-list" role="group" aria-label="已选择的附件" tabindex="0">
        <article
          v-for="attachment in attachments"
          :key="attachment.id"
          class="attachment-card"
          :class="[`is-${attachment.status}`, { 'is-image': attachment.previewUrl }]"
        >
          <AttachmentThumbnail compact :format="attachmentFormat(attachment.name, attachment.contentType)" :src="attachment.previewUrl" />
          <span class="attachment-details">
            <strong :title="attachment.name">{{ attachment.name }}</strong>
            <small class="attachment-meta">{{ attachmentFormat(attachment.name, attachment.contentType).badge }} · {{ formatAttachmentSize(attachment.size) }}</small>
            <small v-if="attachment.status === 'uploading'" class="attachment-status">
              正在上传 · {{ attachment.progress }}%
            </small>
            <small v-else-if="attachment.status === 'processing'" class="attachment-status" :title="chatAttachmentStageLabel(attachment.jobStage)">
              处理中<span class="sr-only">：{{ chatAttachmentStageLabel(attachment.jobStage) }}</span>
            </small>
            <span v-else-if="attachment.status === 'ready'" class="sr-only">已就绪</span>
            <small v-else class="attachment-error" :title="attachment.error">
              {{ attachment.error || "上传失败" }}
            </small>
            <button
              v-if="attachment.status === 'error' && attachment.canReprocess"
              class="retry-attachment"
              type="button"
              @click="emit('retryAttachment', attachment.id)"
            >
              重新处理
            </button>
            <ConsoleRefreshButton
              v-else-if="attachment.status === 'error' && attachment.canRefreshJob"
              label="刷新状态"
              @refresh="emit('retryAttachment', attachment.id)"
            />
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

      <textarea
        ref="textareaRef"
        class="composer-input"
        rows="1"
        :value="modelValue"
        :disabled="disabled"
        :placeholder="placeholder"
        aria-label="输入对话问题"
        aria-describedby="dialogue-composer-hint"
        @input="updateDraft(($event.target as HTMLTextAreaElement).value)"
        @keydown="onKeydown"
        @paste="onPaste"
      />

      <p v-if="readyAttachments.length && !modelValue.trim()" role="status" class="attachment-status">文件已就绪，请说明希望如何处理，或选择下方操作。</p>
      <div v-if="readyAttachments.length && !modelValue.trim()" class="attachment-actions" aria-label="文件分析快捷操作">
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
            :disabled="disabled || busy || queuedMessages.length > 0"
            @change="onFileChange"
          >
          <button
            class="paperclip-btn"
            type="button"
            :disabled="disabled || busy || queuedMessages.length > 0"
            aria-label="上传图片或文件"
            title="上传图片或文件"
            @click="openFilePicker"
          >
            <Paperclip :size="19" />
            <span>附件</span>
          </button>
          <span v-if="isDragging" class="drop-prompt">松开即可上传</span>
          <span v-else-if="!networkVisible" class="file-support">图片、PDF、Word、Excel 或文本</span>
          <details
            v-if="networkVisible"
            ref="methodMenu"
            class="answer-method-picker"
            :class="{ disabled: !canOpenMethodMenu }"
            @keydown="closeMethodMenu"
          >
            <summary
              aria-label="回答方式"
              :aria-disabled="!canOpenMethodMenu"
              :title="selectedMethodScope"
              @click="guardMethodMenu"
            >
              <component :is="answerMethod === 'cloud' ? Cloud : answerMethod === 'web_search' ? Globe : LockKeyhole" :size="16" />
              {{ answerMethodLabel }}
              <AppIcon name="chevronDown" :size="14" />
            </summary>
            <div class="answer-method-menu" aria-label="选择回答方式">
              <div v-if="selectedMethodScope" class="method-recipients">
                <strong>{{ selectedMethodScope }}</strong>
                <p>{{ answerMethod ? methodHints[answerMethod] : '' }}</p>
                <p v-for="recipient in selectedMethod?.recipients" :key="recipient.destination_id">{{ recipient.display_name }} · {{ recipient.service_host }}</p>
              </div>
              <strong>回答方式</strong>
              <p v-if="methodSwitchUnavailable">回答方式切换未开放。</p>
              <button
                v-for="method in answerMethods" :key="method.answer_method" type="button"
                class="answer-method-option" :class="{ selected: answerMethod === method.answer_method }"
                :disabled="networkBusy || busy || !method.available" :aria-pressed="answerMethod === method.answer_method"
                @click="chooseMethod(method.answer_method)"
              >
                <component :is="method.answer_method === 'cloud' ? Cloud : method.answer_method === 'web_search' ? Globe : LockKeyhole" :size="19" />
                <span><b>{{ methodLabels[method.answer_method] }}</b>
                  <small>{{ method.available ? methodHints[method.answer_method] : networkReason(method.reason_code) }}</small>
                </span>
                <AppIcon v-if="answerMethod === method.answer_method" name="check" :size="16" />
              </button>
              <p>{{ answerModels.length > 1 ? "已选择的回答模型从下一次发送开始生效。" : "模型由管理员配置，按任务自动选择。" }}</p>
            </div>
          </details>
        </div>
        <div class="composer-bottom-actions">
          <span v-if="busy" class="keyboard-hint" role="status">{{ queueEnabled ? 'Enter 暂存提问，当前回答结束后自动发送' : '可先写下一条，回答结束后发送' }}</span>
          <span v-if="!networkVisible && !busy" class="keyboard-hint"><kbd>Enter</kbd> 发送 / <kbd>Shift + Enter</kbd> 换行</span>
          <AnswerModelPicker
            v-if="networkVisible" :options="answerModels" :model-value="answerModelId"
            :reasoning-effort="reasoningEffort" @update:reasoning-effort="emit('reasoningEffort', $event)"
            :fallback-label="fallbackModelLabel" :disabled="networkBusy || disabled || busy"
            :can-configure="canConfigureModels" @update:model-value="emit('answerModel', $event)"
            @refresh="emit('refreshModels')"
          />
          <button
            class="send-btn"
            :type="canStop ? 'button' : 'submit'"
            :class="{ busy, 'is-stop': canStop }"
            :disabled="!canStop && !canSubmit"
            :aria-label="canStop ? '停止回答' : busy && queueEnabled ? '暂存提问' : busy ? '正在处理' : '发送消息'"
            :title="canStop ? '停止本次回答，保留已显示内容和待发送提问' : '发送消息'"
            @click="stopIfRunning"
          >
            <Transition name="composer-action" mode="out-in">
              <Square v-if="canStop" key="stop" class="composer-action-icon" :size="15" fill="currentColor" aria-hidden="true" />
              <AppIcon v-else key="send" class="composer-action-icon" :name="busy && !queueEnabled ? 'activity' : 'send'" :size="17" />
            </Transition>
          </button>
        </div>
      </div>
      <p v-if="networkError" class="network-error" role="alert">
        <span>{{ networkError }}</span>
        <ConsoleRefreshButton label="重试" @refresh="emit('refreshNetwork')" />
      </p>
      <p class="sr-only" role="status" aria-live="polite">{{ attachmentStatusAnnouncement }}</p>
    </form>
  </footer>
</template>

<style scoped>
.dialogue-composer {
  flex: none;
  background: transparent;
  padding: 8px var(--workspace-pad-x) 18px;
}
.composer-continuation { display: flex; align-items: center; justify-content: space-between; gap: 16px; }
.composer-continuation--standalone { width: min(100%, var(--chat-content-width)); margin: 0 auto 8px; font-size: var(--text-label); }
.queue-caption { color: var(--c-text-sub); }
.queue-caption { margin: 0; font-size: var(--text-label); }
.composer-continuation button { border: 0; padding: 4px 0; background: transparent; color: var(--c-text-sub); font: inherit; cursor: pointer; }
.composer-continuation button:disabled,.composer-clarification button:disabled { opacity: .5; cursor: not-allowed; }
.send-btn:focus-visible,.composer-clarification button:focus-visible,.composer-continuation button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.composer-clarification {
  display: grid;
  gap: 8px;
  box-sizing: border-box;
  width: min(100%, var(--chat-content-width));
  max-height: 42vh;
  overflow: auto;
  margin: 0 auto 8px;
  padding: 12px 14px;
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  font-size: var(--text-body);
}
.composer-clarification p { margin: 0; line-height: 1.5; overflow-wrap: anywhere; }
.composer-clarification textarea { box-sizing: border-box; width: 100%; font: inherit; resize: none; }
.composer-clarification__choices { display: flex; flex-wrap: wrap; gap: 6px; }
.composer-clarification__choices button {
  border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-sm);
  padding: 5px 10px;
  background: var(--c-surface-2);
  color: var(--c-brand-link);
  font: inherit;
  cursor: pointer;
}
.composer-clarification__actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; color: var(--c-text-sub); font-size: var(--text-label); }
.composer-clarification__actions button { border: 0; border-radius: var(--r-sm); padding: 7px 16px; background: var(--c-brand); color: var(--c-on-brand); font: inherit; cursor: pointer; }
.composer-clarification__error { color: var(--c-danger); }


.composer-card {
  width: min(100%, var(--chat-content-width));
  margin: 0 auto;
}


.queued-messages {
  width: min(100%, var(--chat-content-width));
  margin: 0 auto;
}

.composer-card {
  position: relative;
  overflow: visible;
  padding: 8px 12px 7px;
}

.composer-card.is-dragging {
  border-color: var(--c-brand);
  background: var(--c-brand-soft);
  box-shadow:
    inset 0 0 0 2px rgba(var(--c-brand-rgb), 0.12),
    0 20px 48px rgba(36, 35, 31, 0.09);
}

textarea {
  width: 100%;
  min-height: 48px;
  max-height: 144px;
  resize: none;
}

.composer-input {
  --field-font-size: var(--text-chat);
  line-height: var(--leading-ui);
  display: block;
  height: 26px;
  min-height: 26px;
  max-height: min(240px, 30dvh);
  overflow-y: auto;
  scrollbar-width: thin;
  padding: 0 2px;
}

.queued-messages { display: grid; gap: 6px; max-height: min(210px, 25dvh); overflow-y: auto; margin-bottom: 8px; padding: 2px; }
.queued-message { display: flex; align-items: flex-start; gap: 10px; min-width: 0; border: var(--border-width) solid var(--c-border); border-radius: 14px; padding: 6px 10px; background: var(--c-surface-soft); }
.queued-message-icon { flex: none; margin-top: 8px; color: var(--c-text-muted); }
.queued-message-content { flex: 1; min-width: 0; }
.queued-message-content p { margin: 0; overflow: hidden; color: var(--c-text); font-size: var(--text-body); line-height: 32px; text-overflow: ellipsis; white-space: nowrap; }
.queued-message-content .queued-error { display: block; margin: 3px 0; color: var(--c-warning); font-size: var(--text-caption); overflow-wrap: anywhere; }
.queued-message-actions { display: flex; gap: 4px; flex: none; }
.queued-message-actions button { display: grid; place-items: center; min-width: 32px; min-height: 32px; border: 0; border-radius: 6px; background: transparent; color: var(--c-text-sub); font-size: var(--text-caption); }
.queued-message-actions button:hover { background: var(--c-brand-soft); }
.queued-message-actions button:focus-visible { outline: 2px solid var(--c-brand); }

.attachment-list {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  overflow-x: auto;
  max-width: 100%;
  margin: 0 0 14px;
  padding: 4px 0;
  scrollbar-width: thin;
}
.attachment-list:focus-visible { outline: var(--focus-outline); outline-offset: 3px; border-radius: 4px; }

.attachment-card {
  display: grid;
  position: relative;
  box-sizing: border-box;
  grid-template-columns: 40px minmax(0, 1fr) 28px;
  align-items: center;
  flex: 0 0 220px;
  width: min(220px, 100%);
  gap: 9px;
  min-width: 0;
  border: var(--border-width) solid var(--c-border);
  border-radius: 12px;
  background: var(--c-surface);
  padding: 8px 8px 8px 9px;
}

.attachment-card.is-error {
  border-color: var(--c-danger);
}
.attachment-details {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.attachment-details strong {
  overflow: hidden;
  color: var(--c-text);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attachment-details small {
  overflow: hidden;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attachment-details .attachment-error {
  color: var(--c-danger);
  white-space: normal;
  overflow-wrap: anywhere;
}
.attachment-details .attachment-status { justify-self: start; max-width: 100%; border-radius: 5px; background: var(--c-brand-soft); color: var(--c-brand-deep); padding: 2px 5px; white-space: normal; overflow-wrap: anywhere; }

.retry-attachment {
  width: fit-content;
  border: 0;
  background: transparent;
  padding: 0;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
}

.upload-track {
  height: 3px;
  overflow: hidden;
  border-radius: 999px;
  background: rgba(var(--c-brand-rgb), 0.12);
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

.paperclip-btn:has(span) { display: flex; width: auto; gap: 7px; white-space: nowrap; font-size: var(--text-caption); }
.answer-method-picker { position: relative; }
.answer-method-picker summary { display: flex; align-items: center; gap: 7px; height: 36px; list-style: none; cursor: pointer; border: var(--border-width) solid var(--c-border); border-radius: 8px; padding: 5px 8px; color: var(--c-text); font-size: var(--text-caption); white-space: nowrap; }
.answer-method-picker summary::-webkit-details-marker { display: none; }
.answer-method-picker.disabled summary { cursor: default; color: var(--c-text-muted); }
.answer-method-menu { position: absolute; z-index: 25; bottom: calc(100% + 14px); left: 0; width: min(350px, 70vw); max-height: 65vh; overflow-y: auto; padding: 12px; border: var(--border-width) solid var(--c-border); border-radius: 16px; background: var(--c-surface); box-shadow: var(--elevation-panel); }
.answer-method-menu > strong { display: block; margin: 0 7px 9px; font-size: var(--text-label); }
.answer-method-option { display: flex; align-items: start; text-align: left; width: 100%; gap: 10px; padding: 11px 8px; border: 0; border-radius: 10px; background: transparent; color: var(--c-text); }
.answer-method-option.selected { background: var(--c-brand-soft); }
.answer-method-option:not(:disabled):hover { background: var(--c-surface-soft); }
.answer-method-option:disabled { color: var(--c-text-muted); cursor: not-allowed; }
.answer-method-option > span { display: grid; flex: 1; gap: 4px; }
.answer-method-option b { font-size: var(--text-label); }
.answer-method-option small { font-size: var(--text-caption); line-height: 1.5; color: var(--c-text-sub); }
.answer-method-menu p { border-top: var(--border-width) solid var(--c-border); padding-top: 9px; margin: 8px 0; font-size: var(--text-caption); line-height: 1.6; color: var(--c-text-muted); }
.method-recipients { padding: 4px 7px 12px; overflow-wrap: anywhere; }
.method-recipients strong { font-size: var(--text-label); }
.answer-method-menu .method-recipients p { border: 0; padding: 0; margin: 5px 0; }
.network-error { display: flex; align-items: center; gap: 8px; margin: 8px 0 0; color: var(--c-danger); font-size: var(--text-caption); }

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
  font-size: var(--text-caption);
}

.attachment-actions button {
  flex: none;
  min-height: 28px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.16);
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand-deep);
  padding: 0 10px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.attachment-actions button:hover {
  border-color: rgba(var(--c-brand-rgb), 0.34);
}


.composer-bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 3px;
  flex-wrap: wrap;
}

.attachment-control,
.composer-bottom-actions {
  display: flex;
  align-items: center;
  min-width: 0;
}

.attachment-control {
  gap: 8px;
  flex-wrap: wrap;
}

.paperclip-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-height: 36px;
  padding: 5px 8px;
  border: 0;
  background: transparent;
  color: var(--c-text-sub);
  font: inherit;
  font-size: var(--text-caption);
  white-space: nowrap;
  flex: none;
  border-radius: 8px;
}
.paperclip-btn:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }

.paperclip-btn:hover:not(:disabled) {
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
}

.paperclip-btn:disabled {
  opacity: 0.42;
}

.file-support,
.drop-prompt {
  overflow: hidden;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drop-prompt {
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
}

.composer-bottom-actions {
  flex: none;
  gap: 8px;
  margin-left: auto;
}

.keyboard-hint {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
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
  width: 36px;
  min-width: 36px;
  min-height: 36px;
  border: 0;
  border-radius: 10px;
  background: var(--c-brand);
  box-shadow: none;
  color: var(--c-on-brand);
  padding: 0;
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
}

.send-btn:hover:not(:disabled) {
  background: var(--c-brand-hover);
  box-shadow: none;
  transform: translateY(-1px);
}

.send-btn:disabled {
  box-shadow: none;
  background: var(--c-surface-2);
  color: var(--c-text-muted);
}

.send-btn { transition: background-color 160ms ease, color 160ms ease; }
.send-btn.is-stop { background: var(--c-brand-soft); color: var(--c-brand-link); }
.send-btn.is-stop:hover { background: var(--c-interactive-hover); transform: none; }
.composer-action-enter-active { transition: opacity 140ms ease, transform 140ms cubic-bezier(.16, 1, .3, 1); }
.composer-action-leave-active { transition: opacity 80ms ease, transform 80ms ease; }
.composer-action-enter-from { opacity: 0; transform: scale(.65) rotate(-20deg); }
.composer-action-leave-to { opacity: 0; transform: scale(.65) rotate(20deg); }
@media (prefers-reduced-motion: reduce) {
  .composer-action-enter-active,.composer-action-leave-active { transition: opacity 80ms linear; }
  .composer-action-enter-from,.composer-action-leave-to { transform: none; }
}


</style>
