<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { Download } from "@lucide/vue";
import { downloadSkillArtifact, managedSkillsApi, skillError, skillReason } from "@/api/managedSkills";
import { fullCopyVerificationNotice, verifiedFilesNotice, skillRunHasFullCopy, skillRunStatusLabel, skillRunTerminal } from "@/types/managedSkills";
import type { ManagedSkillRun, SkillRunArtifact } from "@/types/managedSkills";

const props = defineProps<{ runId: string; sessionId: string; initialRun?: ManagedSkillRun }>();
const emit = defineEmits<{ updated: [run: ManagedSkillRun] }>();
const run = ref<ManagedSkillRun | null>(props.initialRun ?? null);
const partiallyCompleted = computed(() => run.value?.status === "succeeded" && (run.value.workbook_summary?.unresolved_count ?? 0) > 0);
const fullCopy = computed(() => skillRunHasFullCopy(run.value));
const error = ref("");
const busy = ref(false), cancelling = ref(false), downloading = ref("");
let controller: AbortController | null = null;
let timer: ReturnType<typeof setTimeout> | null = null;
let generation = 0;
function clear(): void { controller?.abort(); controller = null; if (timer) clearTimeout(timer); timer = null; }
async function refresh(): Promise<void> {
  clear();
  const current = ++generation;
  const request = new AbortController(); controller = request;
  error.value = ""; busy.value = true;
  try {
    const result = await managedSkillsApi.run(props.runId, props.sessionId, request.signal);
    if (current !== generation) return;
    run.value = result; emit("updated", result);
    cancelling.value = false;
    if (!skillRunTerminal(result.status)) timer = setTimeout(() => void refresh(), 2000);
  } catch (caught) {
    if (current === generation && !request.signal.aborted) { error.value = skillError(caught); run.value = null; }
  } finally { if (current === generation) busy.value = false; }
}
async function cancel(): Promise<void> {
  if (cancelling.value || !run.value || skillRunTerminal(run.value.status)) return;
  clear();
  const current = ++generation;
  cancelling.value = true; error.value = "";
  try {
    const result = await managedSkillsApi.cancel(props.runId, props.sessionId);
    if (current !== generation) return;
    run.value = result; emit("updated", result);
    cancelling.value = false;
    if (!skillRunTerminal(result.status)) await refresh();
  } catch (caught) { if (current === generation) { error.value = skillError(caught); run.value = null; } }
  finally { if (current === generation) { cancelling.value = false; busy.value = false; } }
}
async function download(artifact: SkillRunArtifact, output?: "pdf" | "png"): Promise<void> {
  if (!run.value || run.value.status !== "succeeded") return;
  downloading.value = `${artifact.artifact_id}:${output ?? "original"}`; error.value = "";
  try { await downloadSkillArtifact(run.value, artifact, output); }
  catch (caught) { error.value = skillError(caught); }
  finally { downloading.value = ""; }
}
watch(() => [props.runId, props.sessionId], () => {
  ++generation; clear(); cancelling.value = false; run.value = props.initialRun ?? null; void refresh();
}, { immediate: true });
onBeforeUnmount(() => { ++generation; clear(); });
</script>

<template>
  <section class="skill-run-panel" aria-label="技能执行任务">
    <header><div><strong>{{ run ? skillRunStatusLabel(run) : busy ? '正在读取任务…' : '任务状态待确认' }}</strong><small v-if="run">{{ run.skill_pin.skill_version }} · 第 {{ run.attempt }} 次执行</small></div><button v-if="run && !skillRunTerminal(run.status)" type="button" :disabled="cancelling || run.status === 'cancelling'" @click="cancel">{{ cancelling || run.status === 'cancelling' ? '正在取消…' : '取消任务' }}</button><ConsoleRefreshButton v-else :disabled="busy" aria-label="刷新技能任务" :loading="busy" label="刷新技能任务" @refresh="refresh" /></header>
    <p v-if="run?.status === 'succeeded' && run.workbook_summary" class="run-state">选区输入合计 {{ run.workbook_summary.input_rows }} 行 · 选区结果 {{ run.workbook_summary.output_rows }} 行 · 匹配关系 {{ run.workbook_summary.matched_count }} 条 · 修改 {{ run.workbook_summary.changed_count }} 个单元格。未解决问题 {{ run.workbook_summary.unresolved_count }} 条（不代表行数）。输入合计包含基准与各来源的选区，不能直接与选区结果行数比较。</p>
    <p v-if="partiallyCompleted" class="run-state">无歧义记录已处理；存在未匹配、冲突或无效键等待处理问题，未自动填零、选取重复来源或覆盖冲突值。请下载结果，查看“异常”工作表中的具体原因、影响及处理建议，修正资料或处理规则后重新提交。</p>
    <p class="run-state" role="status" aria-live="polite">{{ run?.status === 'verifying' ? '文件已生成，正在核对内容与来源。验证通过后才能下载。' : run?.status === 'cancelling' ? '已请求停止，正在确认执行与资源清理；终态待确认。' : run?.status === 'succeeded' ? fullCopy ? fullCopyVerificationNotice + '可下载以下文件。' : verifiedFilesNotice : run?.status === 'queued' ? '任务已提交，等待可用执行资源。' : run?.status === 'running' ? '正在按所选技能版本处理本次资料。' : '' }}</p>
    <p v-if="run?.error_code" class="run-error" role="alert">{{ skillReason(run.error_code) }}</p>
    <p v-if="fullCopy" class="run-state">完整副本保留原工作簿范围和公式，但未重算，计算结果未验证，暂不提供预览。另附 result-selection.xlsx 选区核验结果，未匹配和冲突明细在该文件的“异常”工作表；完整副本不添加工作表，以上选区行数不代表完整副本总行数。</p>
    <p v-if="error" class="run-error" role="alert">{{ error }}<ConsoleRefreshButton :disabled="busy" :loading="busy" label="重试" @refresh="refresh" /></p>
    <ul v-if="run?.status === 'succeeded'" class="run-artifacts">
      <li v-for="artifact in run.artifacts" :key="artifact.artifact_id">
        <span><b>{{ artifact.filename }}</b><small>{{ (artifact.size_bytes / 1024).toFixed(1) }} KB · {{ artifact.filename.startsWith('result-copy-unrecalculated.') ? '写入与保留检查通过；计算结果未验证' : '已验证' }}</small></span>
        <div class="artifact-actions">
          <button type="button" :disabled="Boolean(downloading)" :aria-label="`下载 ${artifact.filename}`" @click="download(artifact)"><Download :size="15" />{{ downloading === `${artifact.artifact_id}:original` ? '下载中…' : '下载' }}</button>
          <button v-if="/\.(docx|pptx)$/i.test(artifact.filename)" type="button" :disabled="Boolean(downloading)" :aria-label="`导出 PDF ${artifact.filename}`" @click="download(artifact, 'pdf')">{{ downloading === `${artifact.artifact_id}:pdf` ? '正在生成…' : '导出 PDF' }}</button>
          <button v-if="/\.(docx|pptx|xlsx)$/i.test(artifact.filename) && !artifact.filename.startsWith('result-copy-unrecalculated.')" type="button" :disabled="Boolean(downloading)" :aria-label="`下载首页预览 PNG ${artifact.filename}`" @click="download(artifact, 'png')">{{ downloading === `${artifact.artifact_id}:png` ? '正在生成…' : '下载首页预览（PNG）' }}</button>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.skill-run-panel { padding:16px; border:var(--border-width) solid var(--c-border); border-radius:12px; background:var(--c-surface); color:var(--c-text); }
header,.run-artifacts li { display:flex; justify-content:space-between; align-items:center; gap:14px; }header small,.run-artifacts small { display:block; color:var(--c-text-muted); font-size:var(--text-caption); margin-top:5px; }.run-state { margin:12px 0 0; color:var(--c-text-sub); font-size:var(--text-caption); line-height:1.7; }.run-state:empty { display:none; }
.run-artifacts li { flex-wrap:wrap; }.artifact-actions { display:flex; align-items:center; flex-wrap:wrap; gap:6px; }
button { display:inline-flex; align-items:center; gap:6px; border:var(--border-width) solid var(--c-border); border-radius:8px; background:var(--c-surface); color:var(--c-text); cursor:pointer; padding:7px 10px; font:inherit; font-size:var(--text-caption); white-space:nowrap; }button:focus-visible { outline:2px solid var(--c-brand); outline-offset:3px; }button:disabled { opacity:.5; cursor:not-allowed; }.run-error { color:var(--c-danger); font-size:var(--text-caption); overflow-wrap:anywhere; }.run-error button { margin-left:8px; }.run-artifacts { list-style:none; padding:0; margin:12px 0 0; }.run-artifacts li { padding:12px 0; border-top:var(--border-width) solid var(--c-border); }.run-artifacts b { font-weight:500; overflow-wrap:anywhere; }.run-artifacts span { min-width:0; }
</style>
