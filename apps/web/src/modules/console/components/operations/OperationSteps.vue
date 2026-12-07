<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from "vue";
import { formatElapsedTime } from "@/utils/dateTime";
import { consoleFetchJson } from "@/modules/console/api/client";
import { chatStepSummary, type RecordedStep } from "./chatStepSummary";

const props = defineProps<{ requestId: string; chat?: boolean }>();
const rows = ref<RecordedStep[]>([]);
const summaries = ref<{ id: string; text: string }[]>([]);
const message = ref("");
const loading = ref(false);
const loaded = ref(false);
let pending: AbortController | undefined;
function clear() {
  pending?.abort();
  rows.value = [];
  summaries.value = [];
  message.value = "";
  loaded.value = false;
  loading.value = false;
}
watch(() => props.requestId, clear, { flush: "sync" });
onBeforeUnmount(() => pending?.abort());

async function load(event?: Event): Promise<void> {
  if (event && !(event.target as HTMLDetailsElement).open) {
    if (props.chat) clear();
    return;
  }
  if (loading.value || (event && loaded.value)) return;
  const request = pending = new AbortController();
  loading.value = true;
  message.value = "";
  try {
    const result = await consoleFetchJson<RecordedStep[]>(
      `/api/observability/spans/${encodeURIComponent(props.requestId)}`,
      { signal: request.signal }, { credentialMode: "session-only" },
    );
    if (request.signal.aborted) return;
    if (props.chat) {
      summaries.value = result.flatMap(row => {
        const text = chatStepSummary(row, props.requestId);
        return text ? [{ id: row.span_id, text }] : [];
      });
    } else rows.value = result;
    loaded.value = true;
  } catch {
    if (request.signal.aborted) return;
    rows.value = [];
    summaries.value = [];
    loaded.value = false;
    message.value = "步骤记录暂不可读，请检查权限或重试。";
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
}
function outcome(row: RecordedStep): string {
  if (row.attributes.operation_pending) return "终态待确认";
  let status = String(row.attributes.outcome ?? row.status);
  if (typeof row.attributes.operation_stage === "string" && row.status !== "error") {
    try { status = JSON.parse(row.attributes.operation_stage).status ?? status; } catch { /* Keep the recorded operation status. */ }
  }
  return ({ ok: "完成", empty: "无结果", denied: "拒绝", failed: "失败",
    succeeded: "成功", limited: "受限", rejected: "拒绝", clarification_required: "待澄清",
    not_applicable: "不适用", not_recorded: "未记录",
    error: "失败", timeout: "超时", cancelled: "取消", blocked: "阻断", skipped: "跳过" } as Record<string, string>)[status] ?? status;
}
</script>

<template>
  <details v-if="chat" :key="requestId" class="chat-steps" @toggle="load">
    <summary>查看本次请求的执行明细</summary>
    <ol v-if="summaries.length" aria-label="服务端执行明细">
      <li v-for="step in summaries" :key="step.id">{{ step.text }}</li>
    </ol>
    <p v-if="message" role="alert">{{ message }}</p>
    <p v-else-if="loaded && !summaries.length">本次请求没有可展示的执行明细。</p>
    <button type="button" :disabled="loading" @click="load()">{{ loading ? "正在读取…" : "刷新执行明细" }}</button>
  </details>
  <details v-else :key="requestId" class="operation-steps" @toggle="load">
    <summary>中间步骤记录</summary>
    <p>按实际执行顺序查看操作状态和产物指纹；操作完成不等于整层业务成功。</p>
    <button type="button" :disabled="loading" @click="load()">{{ loading ? "正在读取…" : "刷新步骤" }}</button>
    <p v-if="message" role="alert">{{ message }}</p>
    <p v-else-if="loaded && !rows.length">此请求没有保留可读的步骤记录。</p>
    <div v-if="rows.length" class="steps-scroll" tabindex="0" aria-label="中间步骤记录列表">
      <table>
        <thead><tr><th>步骤 / 节点</th><th>结果</th><th>耗时</th><th>追溯信息</th></tr></thead>
        <tbody>
          <tr v-for="row in rows" :key="row.span_id">
            <td><code>{{ row.attributes.stage_name ?? row.name }}</code><small v-if="row.attributes.node_id">{{ row.attributes.node_id }}</small></td>
            <td>{{ outcome(row) }}</td>
            <td>{{ row.attributes.operation_pending ? "—" : formatElapsedTime(row.duration_ms) }}</td>
            <td>
              <code>Span · {{ row.span_id }}</code>
              <code v-if="row.attributes.reason_code">原因 · {{ row.attributes.reason_code }}</code>
              <code v-if="row.attributes.tool_call_id">调用 · {{ row.attributes.tool_call_id }}</code>
              <code v-if="row.attributes.result_hash">SHA-256 · {{ row.attributes.result_hash }}</code>
              <code v-if="row.attributes.reused_request_id">复用请求 · {{ row.attributes.reused_request_id }}</code>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </details>
</template>

<style scoped>
.chat-steps { margin: 6px 0 0 24px; color: var(--c-text-sub); }
.chat-steps summary, .chat-steps button { color: var(--c-brand-link); }
.chat-steps ol { margin: 6px 0 2px; padding-inline-start: 20px; line-height: 1.8; }
.chat-steps li::marker { color: var(--c-text-muted); font-variant-numeric: tabular-nums; }
.chat-steps p { color: inherit; margin-block: 6px; }
.chat-steps button { background: none; border: 0; padding: 2px 0; }
.operation-steps { margin-top: 20px; border-top: var(--border-width) solid var(--console-border); padding-top: 16px; }
summary, button { cursor: pointer; }
p, small { color: var(--console-text-secondary); font-size: var(--text-caption); }
.steps-scroll { overflow: auto; max-height: 440px; margin-top: 12px; }
table { width: 100%; border-collapse: collapse; text-align: left; font-size: var(--text-caption); }
th, td { padding: 10px 12px; border-bottom: var(--border-width) solid var(--console-border); vertical-align: top; }
th { background: var(--c-surface-2); position: sticky; top: 0; }
td:nth-child(2), td:nth-child(3) { white-space: nowrap; }
code, small { display: block; overflow-wrap: anywhere; }
code { font-size: inherit; }
button { margin-top: 4px; padding: 6px 12px; border: var(--border-width) solid var(--console-border); border-radius: 6px; color: inherit; background: var(--c-surface); font: inherit; }
summary:focus-visible, button:focus-visible, .steps-scroll:focus-visible { outline: 2px solid var(--console-primary-ink); outline-offset: 3px; }
</style>
