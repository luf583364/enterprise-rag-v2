<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, nextTick, ref, watch } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import HistoricalAnalysisPicker from "./HistoricalAnalysisPicker.vue";
import WorkbookPlanEditor from "./WorkbookPlanEditor.vue";
import type { RequestedAnalysisOutputRefV2, OfficeWorkbookPlanV1 } from "@shared/chat";
import { skillReason } from "@/api/managedSkills";
import type { AvailableManagedSkill, OfficeFormat } from "@/types/managedSkills";
import AnswerModelPicker from "./AnswerModelPicker.vue";
import type {
  ChatAttachmentDraft,
  DialogueSubmitPayload,
} from "@/types/chatAttachments";
import { UPLOAD_FILE_ACCEPT } from "@/utils/uploadFileValidation";
import { chatAttachmentStageLabel } from "@/utils/chatAttachmentJobPresentation";
import { ChartNoAxesCombined, Cloud, CornerDownRight, FileText, Files, Globe, LockKeyhole, MessageSquare, NotebookPen, Pencil, Plus, Square, Table2, Trash2 } from "@lucide/vue";
import { networkReason } from "@/api/networkPolicy";
import type { AnswerMethod, AnswerMethodAvailabilityV1, AnswerModelOptionV1 } from "@shared/networkPolicy";
import type { ChatSkillShortcutV1 } from "@shared/chatSkillShortcuts";
import type { QueuedDialogueMessage } from "@/stores/dialogue";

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
    skillsEnabled?: boolean;
    allowCsv?: boolean;
    skills?: ChatSkillShortcutV1[];
    managedSkills?: AvailableManagedSkill[];
    canManageSkills?: boolean;
    selectedSkill?: AvailableManagedSkill | null;
    selectedAnalysis?: RequestedAnalysisOutputRefV2 | null;
    skillsLoading?: boolean;
    skillsError?: string;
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
    skillsEnabled: false,
    allowCsv: false,
    skills: () => [],
    managedSkills: () => [],
    canManageSkills: false,
    selectedSkill: null,
    selectedAnalysis: null,
    skillsLoading: false,
    skillsError: "",
  },
);

const emit = defineEmits<{
  manageSkills: [];
  "update:modelValue": [value: string];
  sendMessage: [payload: DialogueSubmitPayload];
  stop: [];
  cancelTask: [];
  filesSelected: [files: File[]];
  removeAttachment: [attachmentId: string];
  retryAttachment: [attachmentId: string];
  answerMethod: [method: AnswerMethod];
  answerModel: [modelEntryId: string];
  reasoningEffort: [value: import("@shared/modelAccess").ReasoningEffort | null];
  refreshNetwork: [];
  refreshModels: [];
  loadSkills: [];
  selectSkill: [skill: AvailableManagedSkill | null];
  selectAnalysis: [value: RequestedAnalysisOutputRefV2 | null];
  queueMessage: [content: string];
  editQueuedMessage: [id: string];
  updateQueuedMessage: [id: string, content: string];
  saveQueuedMessage: [id: string];
  deleteQueuedMessage: [id: string];
  resumeQueuedMessages: [];
}>();

const fallbackModelLabel = computed(() => selectedMethod.value?.model_summary.find(item => item.purpose_id === "answer")?.display_name ?? "暂无可用模型");
const methodMenu = ref<HTMLDetailsElement | null>(null);
const methodLabels: Record<AnswerMethod, string> = { intranet: "内网问答", cloud: "云端问答", web_search: "联网搜索" };
const methodHints: Record<AnswerMethod, string> = {
  intranet: "内部知识与文件分析", cloud: "使用获准的外部模型", web_search: "查询公开网页与最新资料",
};
const selectedMethod = computed(() =>
  props.answerMethods.find((method) => method.answer_method === props.answerMethod),
);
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
  if (props.answerMethod) return methodLabels[props.answerMethod];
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
const composerFocused = ref(false);
const skillsDismissed = ref(false);
const activeSkill = ref(-1);
const outputFormat = ref<OfficeFormat>("docx");
const skillTitle = ref("");
const analysisReady = ref(false);
const workbookPlan = ref<OfficeWorkbookPlanV1 | null>(null);
const workbookProposal = ref<{ ref: string; revision: number } | null>(null);
const instructionSelected = computed(() => props.selectedSkill?.adapterKind === "instruction");
watch(() => props.selectedSkill, skill => { workbookPlan.value = null; workbookProposal.value = null; outputFormat.value = skill?.adapterKind === "table_processing" ? "xlsx" : "docx"; skillTitle.value = skill?.displayName ?? ""; }, { immediate: true });
type MenuSkill = ChatSkillShortcutV1 & { managed?: AvailableManagedSkill };
const skillIcons = { meeting_minutes: NotebookPen, policy_comparison: Files, source_report: FileText,
  verified_report: ChartNoAxesCombined, table_processing: Table2, instruction: NotebookPen };
const skillListRef = ref<HTMLElement | null>(null);
const userSkills = computed(() => props.managedSkills.filter(skill => skill.userInvocable !== false));
const allSkills = computed<MenuSkill[]>(() => [...userSkills.value.map(managed => ({
  skillId: managed.skillPin.skill_id, displayName: managed.displayName,
  safeDescription: managed.safeDescription, available: managed.available, prompt: "", reasonCode: null, managed,
})), ...props.skills]);
const slashQuery = computed(() => props.skillsEnabled ? /^\/([^\s/]*)$/.exec(props.modelValue)?.[1] : undefined);
const skillMenuOpen = computed(() => props.skillsEnabled && composerFocused.value && slashQuery.value !== undefined &&
  !skillsDismissed.value && !props.disabled && !props.busy);
const matchingSkills = computed(() => {
  const query = slashQuery.value?.toLocaleLowerCase() ?? "";
  return allSkills.value.filter(item => `${item.displayName} ${item.skillId} ${item.safeDescription}`.toLocaleLowerCase().includes(query));
});
const activeSkillId = computed(() => skillMenuOpen.value && matchingSkills.value[activeSkill.value]?.available
  ? `dialogue-skill-option-${activeSkill.value}` : undefined);
const skillReasons = {
  skill_chat_path_unavailable: "聊天技能路径尚未开放",
  knowledge_scope_empty: "暂无已授权且包含文档的活跃知识库",
};
watch(skillMenuOpen, open => { if (open) emit("loadSkills"); });
watch(matchingSkills, items => { activeSkill.value = items.findIndex(item => item.available); });
watch(activeSkillId, async id => {
  await nextTick();
  const list = skillListRef.value;
  const option = id ? list?.querySelector<HTMLElement>(`#${id}`) : null;
  if (!list || !option) return;
  const listBox = list.getBoundingClientRect();
  const optionBox = option.getBoundingClientRect();
  if (optionBox.top < listBox.top) list.scrollTop += optionBox.top - listBox.top;
  else if (optionBox.bottom > listBox.bottom) list.scrollTop += optionBox.bottom - listBox.bottom;
});

function focusComposer(): void {
  skillsDismissed.value = false;
  composerFocused.value = true;
}
defineExpose({ focus: () => textareaRef.value?.focus() });
function chooseSkill(item: MenuSkill): void {
  if (!skillMenuOpen.value || props.skillsLoading || !item.available) return;
  skillsDismissed.value = true;
  emit("selectSkill", item.managed ?? null);
  emit("update:modelValue", item.prompt);
  void nextTick(() => {
    textareaRef.value?.focus();
    textareaRef.value?.setSelectionRange(item.prompt.length, item.prompt.length);
    autoResize();
  });
}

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
    (!props.selectedSkill || (!props.busy && !props.queuedMessages.length && props.selectedSkill.available && props.selectedSkill.userInvocable !== false && (instructionSelected.value || Boolean(skillTitle.value.trim())))) &&
    (!instructionSelected.value || (!props.attachments.length && Boolean(props.modelValue.trim()))) &&
    (props.selectedSkill?.adapterKind !== "verified_report" || (analysisReady.value && Boolean(props.selectedAnalysis))) &&
    (props.selectedSkill?.adapterKind !== "table_processing" || Boolean(workbookPlan.value)) &&
    (!props.busy || (props.queueEnabled && !props.attachments.length)) &&
    (slashQuery.value === undefined || skillsDismissed.value ||
      (slashQuery.value !== "" && !props.skillsLoading && !matchingSkills.value.length)) &&
    (!props.queuedMessages.length || !props.attachments.length) &&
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
  () => { skillsDismissed.value = false; autoResize(); },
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
  const message =
    props.modelValue.trim() ||
    "请分析我上传的文件。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。";
  if (props.queueEnabled && (props.busy || (props.queuedMessages.length && !props.continuingTask)) && !props.attachments.length) {
    emit("queueMessage", message);
  } else {
    emit("sendMessage", {
      message,
      attachmentRefs: readyAttachments.value
        .map((attachment) => attachment.attachmentRef)
        .filter((value): value is string => Boolean(value)),
      ...(instructionSelected.value && props.selectedSkill ? { instructionSkillSelection: {
        schema_version: "instruction-skill-selection.v1" as const, pin: props.selectedSkill.skillPin,
      } } : props.selectedSkill ? { skillSelection: {
        pin: props.selectedSkill.skillPin, output_format: outputFormat.value, title: skillTitle.value.trim(),
        ...(props.selectedSkill.adapterKind === "table_processing" && workbookPlan.value ? { workbook_plan: workbookPlan.value,
          ...(workbookProposal.value ? { workbook_proposal_ref: workbookProposal.value.ref, workbook_proposal_revision: workbookProposal.value.revision } : {}) } : {}),
      } } : {}),
      ...(props.selectedSkill?.adapterKind === "verified_report" && props.selectedAnalysis ? { requestedAnalysisOutputRef: props.selectedAnalysis } : {}),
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
  if (skillMenuOpen.value && ["ArrowDown", "ArrowUp", "Enter", "Escape"].includes(event.key) &&
      !(event.key === "Enter" && canSubmit.value)) {
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") skillsDismissed.value = true;
    else if (event.key === "Enter") {
      const item = matchingSkills.value[activeSkill.value];
      if (item) chooseSkill(item);
    } else {
      const indices = matchingSkills.value.flatMap((item, index) => item.available ? [index] : []);
      if (indices.length) {
        const offset = event.key === "ArrowDown" ? 1 : -1;
        const position = indices.indexOf(activeSkill.value);
        activeSkill.value = indices[(position + offset + indices.length) % indices.length];
      }
    }
    return;
  }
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
  const names = readyAttachments.value.map((attachment) => attachment.name).join("、");
  if (!names) return;
  const target = `文件（${names}）`;
  const prompts = {
    summary: `请分析${target}。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。`,
    "key-points": `请分析${target}，提取关键要点，按编号列出，并标注可识别的页码或表格位置。`,
    risks: `请分析${target}，识别风险或异常，并按风险点、依据、影响和建议整理。`,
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
    <div v-if="continuingTask" class="composer-continuation" role="status">
      <span>继续当前问题<span class="continuation-hint"> · 已确认条件保留</span></span>
      <button type="button" aria-label="取消当前任务" :disabled="disabled || busy" @click="emit('cancelTask')">取消当前任务</button>
    </div>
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
    <form
      class="composer-card"
      :class="{ 'is-dragging': isDragging, 'is-busy': busy }"
      :aria-busy="hasPendingAttachments"
      @submit.prevent="submit"
      @dragenter.prevent="onDragEnter"
      @dragover.prevent
      @dragleave.prevent="onDragLeave"
      @drop.prevent="onDrop"
    >
      <span id="dialogue-composer-hint" class="sr-only">{{ hint }}</span>
      <section v-if="skillMenuOpen" class="skill-menu" aria-label="技能提问快捷入口">
        <header><strong>技能与快捷提问</strong><span>输入名称筛选</span></header>
        <p v-if="skillsLoading" role="status">正在确认可用技能…</p>
        <div v-if="!skillsLoading && skillsError" class="skill-menu-error" role="status">
          <span>{{ skillsError }}</span><ConsoleRefreshButton label="重试" @mousedown.prevent @refresh="emit('loadSkills')" />
        </div>
        <p v-if="!skillsLoading && !matchingSkills.length && !skillsError && allSkills.length" role="status">没有匹配的技能或提问示例</p>
        <div v-if="!skillsLoading && matchingSkills.length" id="dialogue-skill-menu" ref="skillListRef" role="listbox" aria-label="技能列表">
          <button
            v-for="(item, index) in matchingSkills" :id="`dialogue-skill-option-${index}`" :key="`${item.managed ? 'managed' : 'shortcut'}-${item.skillId}`"
            class="skill-option" :class="{ active: index === activeSkill, unavailable: !item.available }"
            type="button" role="option" tabindex="-1" :aria-selected="index === activeSkill"
            :aria-disabled="!item.available" @mousedown.prevent @click="chooseSkill(item)"
          >
            <component :is="item.managed ? skillIcons[item.managed.adapterKind] : MessageSquare" class="skill-option-icon" :size="18" aria-hidden="true" />
            <b class="skill-option-name" :title="item.displayName">{{ item.displayName }}</b>
            <span class="skill-option-description" :title="item.safeDescription">{{ item.safeDescription }}</span>
            <span class="skill-option-kind" :title="item.managed ? `版本 ${item.managed.skillPin.skill_version} · 仅绑定本次任务` : '填入示例后可继续修改'">{{ !item.available ? '暂不可用' : item.managed?.adapterKind === 'instruction' ? '指令技能' : item.managed ? '办公技能' : '提问示例' }}</span>
            <small v-if="!item.available" class="skill-option-reason">{{ item.managed ? item.managed.reasonCodes.map(skillReason).join('；') : skillReasons[item.reasonCode ?? 'skill_chat_path_unavailable'] }}</small>
          </button>
        </div>
        <div v-if="!skillsLoading && !userSkills.length && !skillsError" class="skill-catalog-empty" role="status">
          <strong>当前账号暂无可用企业技能</strong>
          <p>{{ canManageSkills ? '请在企业技能中添加技能、完成检查并确认使用范围；办公能力还需验证效果。' : '企业技能需由管理员启用并授权给你；提问示例可继续使用。' }}</p>
        </div>
        <footer><span><kbd>↑ ↓</kbd> 选择 <kbd>Enter</kbd> 确认 <kbd>Esc</kbd> 关闭</span><button v-if="canManageSkills" type="button" class="skill-catalog-link" @mousedown.prevent @click="emit('manageSkills')">查看企业技能 <AppIcon name="chevronRight" :size="13" /></button></footer>
      </section>
      <section v-if="selectedSkill" class="selected-skill" aria-label="本次任务技能">
        <div class="selected-skill-tag"><AppIcon name="book" :size="16" /><strong>{{ selectedSkill.displayName }}</strong><small>{{ selectedSkill.skillPin.skill_version }} · 仅本次任务</small><button type="button" aria-label="移除所选技能" @click="emit('selectSkill', null)"><AppIcon name="x" :size="14" /></button></div>
        <p v-if="instructionSelected" class="selected-skill-description">按技能方法处理本次输入的文字，不读取附件或知识库，不生成文件。<span v-if="attachments.length" role="status">请先移除附件，或移除该技能后继续处理文件。</span></p>
        <div v-else class="selected-skill-parameters"><label>任务名称<input v-model="skillTitle" maxlength="200" placeholder="输入任务名称"></label><label>输出格式<AppSelect v-model="outputFormat" :options="selectedSkill.adapterKind === 'table_processing' ? [{label:'表格 · XLSX',value:'xlsx'}] : selectedSkill.adapterKind === 'verified_report' ? [{label:'Word · DOCX',value:'docx'},{label:'演示文稿 · PPTX',value:'pptx'},{label:'表格 · XLSX',value:'xlsx'}] : [{label:'Word · DOCX',value:'docx'}]" /></label></div>
        <WorkbookPlanEditor v-if="selectedSkill.adapterKind === 'table_processing'" :key="selectedSkill.skillPin.content_hash" :files="readyAttachments.map(file => ({ sourceId: file.attachmentRef!, label: file.name }))" :suggestions="Object.fromEntries(readyAttachments.filter(file => file.workbookSuggestions).map(file => [file.attachmentRef!, file.workbookSuggestions!]))" :skill-pin="selectedSkill.skillPin" :session-id="sessionId" :instruction="modelValue" require-confirmation :disabled="disabled || busy" @change="workbookPlan = $event" @proposal="workbookProposal = $event" />
        <HistoricalAnalysisPicker v-if="selectedSkill.adapterKind === 'verified_report'" :key="selectedSkill.skillPin.content_hash" :model-value="selectedAnalysis" :disabled="disabled || busy" @update:model-value="emit('selectAnalysis', $event)" @ready="analysisReady = $event" />
      </section>
      <div v-if="attachments.length" class="attachment-list" role="group" aria-label="已选择的附件" tabindex="0">
        <article
          v-for="attachment in attachments"
          :key="attachment.id"
          class="attachment-card"
          :class="[`is-${attachment.status}`, { 'is-image': attachment.previewUrl }]"
        >
          <img v-if="attachment.previewUrl" class="attachment-thumbnail" :src="attachment.previewUrl" :alt="attachment.name">
          <span v-else class="attachment-icon" aria-hidden="true">
            <AppIcon name="file" :size="17" />
            <small>{{ fileType(attachment.name) }}</small>
          </span>
          <span class="attachment-details">
            <strong :title="attachment.name">{{ attachment.name }}</strong>
            <small class="attachment-meta">{{ fileType(attachment.name) }} · {{ formatFileSize(attachment.size) }}</small>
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
        :role="skillsEnabled ? 'combobox' : undefined"
        :aria-expanded="skillsEnabled ? skillMenuOpen : undefined"
        :aria-controls="skillMenuOpen && !skillsLoading && matchingSkills.length ? 'dialogue-skill-menu' : undefined"
        :aria-activedescendant="!skillsLoading ? activeSkillId : undefined"
        :aria-autocomplete="skillsEnabled ? 'list' : undefined"
        @focus="focusComposer"
        @blur="composerFocused = false"
        @input="updateDraft(($event.target as HTMLTextAreaElement).value)"
        @keydown="onKeydown"
        @paste="onPaste"
      />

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
            <Plus :size="21" />
            <span>上传</span>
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
              @click="guardMethodMenu"
            >
              <component :is="answerMethod === 'cloud' ? Cloud : answerMethod === 'web_search' ? Globe : LockKeyhole" :size="16" />
              {{ answerMethodLabel }}
              <AppIcon name="chevronDown" :size="14" />
            </summary>
            <div class="answer-method-menu" aria-label="选择回答方式">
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
      <p v-if="selectedMethodScope" class="method-scope">{{ selectedMethodScope }}</p>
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
  padding: 14px var(--workspace-pad-x) 30px;
}
.composer-continuation { display: flex; align-items: center; justify-content: space-between; gap: 16px; width: min(100%, var(--chat-content-width, 1080px)); box-sizing: border-box; margin: 0 auto 8px; color: var(--c-text); font-size: var(--text-label); }
.continuation-hint,.queue-caption { color: var(--c-text-sub); }
.queue-caption { margin: 0; font-size: var(--text-label); }
.composer-continuation button { border: 0; padding: 4px 0; background: transparent; color: var(--c-text-sub); font: inherit; cursor: pointer; }
.composer-continuation button:disabled { opacity: .5; cursor: not-allowed; }
.send-btn:focus-visible,.composer-continuation button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }

.attachment-thumbnail { display: block; width: 112px; height: 112px; box-sizing: border-box; object-fit: contain; border: 1px solid var(--c-border); border-radius: 12px; background: var(--c-surface-soft); }

.composer-card,
.queued-messages {
  width: min(100%, var(--chat-content-width));
  margin: 0 auto;
}

.composer-card {
  position: relative;
  overflow: visible;
  border: 1px solid var(--c-border-strong);
  border-radius: 14px;
  background: var(--c-surface);
  box-shadow: none;
  padding: 14px 18px 12px;
}

.composer-card:focus-within {
  border-color: var(--c-brand-link);
  box-shadow: none;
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
  border: 0;
  outline: 0;
  resize: none;
  background: transparent;
  color: var(--c-text);
  font-family: inherit;
  font-size: var(--text-chat);
  line-height: var(--leading-reading);
}

textarea:focus-visible {
  outline: 0;
  box-shadow: none;
}

textarea::placeholder {
  color: var(--c-text-muted);
}

.composer-input {
  display: block;
  height: 40px;
  min-height: 40px;
  max-height: min(240px, 30dvh);
  overflow-y: auto;
  scrollbar-width: thin;
  padding: 2px 0;
}

.queued-messages { display: grid; gap: 6px; max-height: min(210px, 25dvh); overflow-y: auto; margin-bottom: 8px; padding: 2px; }
.queued-message { display: flex; align-items: flex-start; gap: 10px; min-width: 0; border: 1px solid var(--c-border); border-radius: 14px; padding: 6px 10px; background: var(--c-surface-soft); }
.queued-message-icon { flex: none; margin-top: 8px; color: var(--c-text-muted); }
.queued-message-content { flex: 1; min-width: 0; }
.queued-message-content p { margin: 0; overflow: hidden; color: var(--c-text); font-size: var(--text-body); line-height: 32px; text-overflow: ellipsis; white-space: nowrap; }
.queued-message-content textarea { padding: 4px 6px; border: 1px solid var(--c-border-strong); border-radius: 6px; font-size: var(--text-body); }
.queued-message-content textarea:focus-visible { outline: 2px solid var(--c-brand); }
.queued-message-content .queued-error { display: block; margin: 3px 0; color: var(--c-warning); font-size: var(--text-caption); overflow-wrap: anywhere; }
.queued-message-actions { display: flex; gap: 4px; flex: none; }
.queued-message-actions button { display: grid; place-items: center; min-width: 32px; min-height: 32px; border: 0; border-radius: 6px; background: transparent; color: var(--c-text-sub); font-size: var(--text-caption); }
.queued-message-actions button:hover { background: var(--c-brand-soft); }
.queued-message-actions button:focus-visible { outline: 2px solid var(--c-brand); }

.skill-menu {
  position: absolute;
  bottom: calc(100% + 10px);
  inset-inline: 0;
  z-index: 20;
  padding: 8px;
  border: 1px solid var(--c-border);
  border-radius: 16px;
  background: var(--c-surface);
  box-shadow: var(--panel-shadow);
}
.skill-menu header, .skill-menu-error { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.skill-menu header { padding: 4px 10px 8px; }
.skill-menu header strong { font-size: var(--text-caption); font-weight: 500; color: var(--c-text-sub); }
.skill-menu header span, .skill-menu footer, .skill-shortcut-hint { color: var(--c-text-muted); font-size: var(--text-caption); }
.skill-menu p, .skill-menu-error { padding: 10px; color: var(--c-text-muted); font-size: var(--text-caption); line-height: 1.6; }
.skill-menu-error > span { min-width: 0; overflow-wrap: anywhere; }
.skill-menu [role="listbox"] { max-height: min(320px, 38dvh); overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; }
.skill-option { display: grid; grid-template-columns: 20px minmax(112px, 160px) minmax(0, 1fr) auto; align-items: center; column-gap: 12px; row-gap: 4px; width: 100%; min-height: 44px; padding: 10px; border: 0; border-radius: 8px; background: transparent; text-align: left; color: var(--c-text); cursor: pointer; }
.skill-option.active, .skill-option:hover:not(.unavailable) { background: var(--c-brand-soft); }
.skill-option:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
.skill-option-icon { color: var(--c-text-sub); }
.skill-option-name, .skill-option-description { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--text-label); }
.skill-option-name { font-weight: 500; }
.skill-option-description { color: var(--c-text-muted); }
.skill-option-kind { color: var(--c-text-muted); font-size: var(--text-caption); white-space: nowrap; }
.skill-option-reason { grid-column: 2 / -1; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.5; overflow-wrap: anywhere; }
.skill-option.unavailable { cursor: not-allowed; }
.skill-option.unavailable .skill-option-kind { color: var(--c-warning); }
.skill-menu footer { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 12px; margin-top: 6px; padding: 6px 10px 0; border-top: 1px solid var(--c-border); line-height: 1.6; }
.skill-menu kbd { margin-inline: 8px 2px; font: inherit; color: var(--c-text-sub); }
.skill-menu kbd:first-child { margin-left: 0; }
.skill-catalog-empty { padding: 10px; color: var(--c-text-sub); font-size: var(--text-caption); }
.skill-catalog-empty strong { font-weight: 500; }
.skill-catalog-empty p { margin: 3px 0 0; padding: 0; }
.skill-catalog-link { display: inline-flex; align-items: center; gap: 3px; padding: 4px 0; border: 0; background: transparent; color: var(--c-brand-link); font: inherit; cursor: pointer; }
.skill-catalog-link:focus-visible { outline: 2px solid var(--c-brand-link); outline-offset: 3px; }
.skill-shortcut-hint kbd { font-family: inherit; }
@media (max-width: 700px) {
  .skill-option { grid-template-columns: 20px minmax(0, 1fr) auto; column-gap: 10px; }
  .skill-option-name { grid-column: 2; }
  .skill-option-kind { grid-column: 3; grid-row: 1; }
  .skill-option-description { grid-column: 2 / -1; white-space: normal; overflow-wrap: anywhere; font-size: var(--text-caption); }
}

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
  border: 1px solid var(--c-border);
  border-radius: 12px;
  background: var(--c-surface);
  padding: 8px 8px 8px 9px;
}

.attachment-card.is-image { grid-template-columns: minmax(0, 1fr); flex-basis: 112px; width: 112px; gap: 7px; padding: 0; border: 0; background: transparent; }
.attachment-card.is-image .remove-attachment { position: absolute; top: 4px; right: 4px; background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 50%; }
.attachment-card.is-image .attachment-details { padding-inline: 2px; }

.attachment-card.is-error {
  border-color: var(--c-danger);
}
.attachment-card.is-image.is-error .attachment-thumbnail { border-color: var(--c-danger); }

.attachment-icon {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 9px;
  background: var(--c-surface);
  color: var(--c-brand-link);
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
.answer-method-picker summary { display: flex; align-items: center; gap: 7px; height: 36px; list-style: none; cursor: pointer; border: 1px solid var(--c-border); border-radius: 8px; padding: 5px 8px; color: var(--c-text); font-size: var(--text-caption); white-space: nowrap; }
.answer-method-picker summary::-webkit-details-marker { display: none; }
.answer-method-picker.disabled summary { cursor: default; color: var(--c-text-muted); }
.answer-method-menu { position: absolute; z-index: 25; bottom: calc(100% + 14px); left: 0; width: min(350px, 70vw); max-height: 65vh; overflow-y: auto; padding: 12px; border: 1px solid var(--c-border); border-radius: 16px; background: var(--c-surface); box-shadow: var(--panel-shadow); }
.answer-method-menu > strong { display: block; margin: 0 7px 9px; font-size: var(--text-label); }
.answer-method-option { display: flex; align-items: start; text-align: left; width: 100%; gap: 10px; padding: 11px 8px; border: 0; border-radius: 10px; background: transparent; color: var(--c-text); }
.answer-method-option.selected { background: var(--c-brand-soft); }
.answer-method-option:not(:disabled):hover { background: var(--c-surface-soft); }
.answer-method-option:disabled { color: var(--c-text-muted); cursor: not-allowed; }
.answer-method-option > span { display: grid; flex: 1; gap: 4px; }
.answer-method-option b { font-size: var(--text-label); }
.answer-method-option small { font-size: var(--text-caption); line-height: 1.5; color: var(--c-text-sub); }
.answer-method-menu p { border-top: 1px solid var(--c-border); padding-top: 9px; margin: 8px 0; font-size: var(--text-caption); line-height: 1.6; color: var(--c-text-muted); }
.method-scope { margin: 5px 0 0; overflow: hidden; color: var(--c-text-muted); font-size: var(--text-caption); text-overflow: ellipsis; white-space: nowrap; }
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
  padding-top: 8px;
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


.selected-skill { margin:0 0 12px; padding:12px; border:1px solid var(--c-border); border-radius:12px; background:var(--c-surface-2); }
.selected-skill-tag { display:flex; align-items:center; flex-wrap:wrap; gap:8px; font-size:var(--text-caption); }.selected-skill-tag small { color:var(--c-text-muted); }.selected-skill-tag button { margin-left:auto; display:flex; padding:5px; border:0; background:transparent; color:var(--c-text-sub); cursor:pointer; }
.selected-skill-parameters { display:grid; grid-template-columns:minmax(0,1fr) 170px; gap:12px; margin-top:10px; }.selected-skill-parameters label { display:grid; gap:5px; color:var(--c-text-sub); font-size:var(--text-caption); }.selected-skill-parameters input { min-width:0; padding:8px 10px; border:1px solid var(--c-border); border-radius:8px; background:var(--c-surface); color:var(--c-text); font:inherit; }.selected-skill p { margin:8px 0 0; font-size:var(--text-caption); color:var(--c-text-muted); }.selected-skill :is(input,button):focus-visible { outline:2px solid var(--c-brand); outline-offset:2px; }
@media (max-width:560px) { .selected-skill-parameters { grid-template-columns:1fr; } }
</style>
