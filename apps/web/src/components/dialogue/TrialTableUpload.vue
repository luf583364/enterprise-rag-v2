<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { FileUp } from "@lucide/vue";
import { getChatAttachmentCapability, uploadChatAttachment, createChatAttachmentJob, uploadChatAttachmentOriginal, processChatAttachmentOriginal, getChatAttachmentJob, listChatAttachments } from "@/api/chatAttachments";
import { sessionsApi } from "@/api/sessions";
import { chatAttachmentJobError, chatAttachmentStageLabel } from "@/utils/chatAttachmentJobPresentation";
import { inspectWorkbook, validateWorkbookFile, type SheetSuggestion } from "@/utils/workbookStructure";
import type { ChatAttachmentItem } from "@/types/chatAttachments";

const props = defineProps<{ sessionId: string; disabled?: boolean; count: number }>();
const emit = defineEmits<{ uploaded: [file: ChatAttachmentItem, suggestions: SheetSuggestion[]]; busy: [value: boolean] }>();
const working = ref(false), status = ref(""), errors = ref<string[]>([]);
let controller: AbortController | null = null;
function stop() { controller?.abort(); controller = null; working.value = false; emit("busy", false); }
watch(() => props.sessionId, () => { stop(); status.value = ""; errors.value = []; }, { flush: "sync" });
onBeforeUnmount(stop);

async function upload(event: Event) {
  const input = event.target as HTMLInputElement;
  const files = [...(input.files ?? [])]; input.value = "";
  if (working.value || props.disabled || !props.sessionId || !files.length) return;
  errors.value = [];
  if (props.count + files.length > 15) { errors.value = ["一次任务最多选择 15 份文件，请减少文件后重试。"]; return; }
  const current = new AbortController(), sessionId = props.sessionId;
  controller = current; working.value = true; emit("busy", true);
  const options = { signal: current.signal };
  try {
    const capability = await getChatAttachmentCapability(sessionId, options);
    if (!["sync_v1", "async_job_v1", "original_job_v1"].includes(capability.mode)) throw new Error("附件服务返回了不支持的上传方式，请刷新后重试。");
    const binding = capability.mode === "original_job_v1"
      ? (await sessionsApi.list("dialogue", undefined, current.signal)).find(item => item.session_id === sessionId)?.network_binding : null;
    if (capability.mode === "original_job_v1" && (!binding || binding.session_id !== sessionId)) throw new Error("该会话尚未配置服务模式，请选择已配置的对话会话。");
    for (const file of files) {
      current.signal.throwIfAborted();
      try {
        validateWorkbookFile(file);
        if (/\.csv$/i.test(file.name) && !capability.allow_csv) throw new Error("当前服务尚未开放 CSV，请使用 XLSX。");
        status.value = `正在识别 ${file.name}…`;
        let suggestions: SheetSuggestion[] = [];
        try { suggestions = await inspectWorkbook(file); }
        catch (error) { current.signal.throwIfAborted(); errors.value.push(`${file.name}：${error instanceof Error ? error.message : "无法自动识别，请手动填写范围。"}`); }
        current.signal.throwIfAborted();
        status.value = `正在上传 ${file.name}…`;
        let ref = "";
        if (capability.mode === "sync_v1") ref = (await uploadChatAttachment(sessionId, file, options)).attachment_ref;
        else {
          const correlation = crypto.randomUUID();
          let job;
          if (capability.mode === "original_job_v1") {
            const original = await uploadChatAttachmentOriginal(sessionId, file, options);
            current.signal.throwIfAborted();
            job = await processChatAttachmentOriginal(original.attachment_ref, {
              schema_version: "chat-attachment-process.v1", session_id: sessionId,
              client_correlation_id: correlation, expected_network_binding_revision: binding!.revision,
            }, options);
          } else job = await createChatAttachmentJob(sessionId, file, correlation, options);
          const deadline = Date.now() + 120000;
          while (job.status === "queued" || job.status === "processing") {
            current.signal.throwIfAborted();
            if (Date.now() > deadline) throw new Error("仍在处理，请稍后重新选择会话刷新附件；无需重复上传。");
            status.value = `${file.name}：${chatAttachmentStageLabel(job.stage)}`;
            await new Promise<void>((resolve, reject) => {
              const abort = () => { clearTimeout(timer); reject(new DOMException("已取消", "AbortError")); };
              const timer = setTimeout(() => { current.signal.removeEventListener("abort", abort); resolve(); }, 750);
              current.signal.addEventListener("abort", abort, { once: true });
            });
            job = await getChatAttachmentJob(sessionId, job.job_id, options);
          }
          if (job.status !== "ready" || !job.attachment_ref) throw new Error(chatAttachmentJobError(job.error_code));
          ref = job.attachment_ref;
        }
        current.signal.throwIfAborted();
        const attachment = (await listChatAttachments(sessionId)).find(item => item.attachment_ref === ref);
        current.signal.throwIfAborted();
        if (!attachment) throw new Error("文件已上传，但尚未出现在可用附件中，请刷新会话附件。");
        emit("uploaded", attachment, suggestions);
      } catch (error) {
        if (current.signal.aborted) throw error;
        errors.value.push(`${file.name}：${error instanceof Error ? error.message : "上传失败，请重试。"}`);
      }
    }
    status.value = "上传检查结束，请在下方核对并确认范围。";
  } catch (error) {
    if (!current.signal.aborted) errors.value.push(error instanceof Error ? error.message : "附件服务暂不可用，请重试。");
  } finally {
    if (controller === current) { controller = null; working.value = false; emit("busy", false); }
  }
}
</script>

<template>
  <section class="trial-upload" :aria-busy="working">
    <strong>1. 上传试运行表格</strong>
    <p>直接上传到所选会话，无需跳转。支持 XLSX、UTF-8 逗号分隔 CSV；每份不超过 8 MiB。</p>
    <label class="upload-button"><FileUp :size="18" />选择文件（可多选）
      <input type="file" multiple accept=".xlsx,.csv" aria-label="上传试运行表格" :disabled="disabled || working || !sessionId" @change="upload">
    </label>
    <p>工作表与范围在本机识别，结果需你确认；上传和试运行继续遵守当前会话的访问权限。</p>
    <p v-if="!sessionId">请先选择上方的对话会话。</p>
    <p v-if="status" role="status">{{ status }}</p>
    <ul v-if="errors.length" role="alert"><li v-for="(error,index) in errors" :key="index">{{ error }}</li></ul>
  </section>
</template>

<style scoped>
.trial-upload { display:grid; gap:10px; border:1px dashed var(--c-border-strong); border-radius:12px; padding:16px; background:var(--c-surface); min-width:0; }
p { margin:0; color:var(--c-text-muted); font-size:var(--text-caption); line-height:1.6; }
.upload-button { position:relative; display:flex; align-items:center; gap:8px; padding:12px; border:var(--border-width) solid var(--c-border); border-radius:8px; color:var(--c-brand-link); cursor:pointer; }
.upload-button:focus-within { outline:var(--focus-outline); outline-offset:2px; }.upload-button:has(input:disabled) { opacity:.5; cursor:not-allowed; }
input { position:absolute; inset:0; width:100%; opacity:0; cursor:inherit; } ul { padding-left:18px; margin:0; color:var(--c-warning); font-size:var(--text-caption); overflow-wrap:anywhere; }
</style>
