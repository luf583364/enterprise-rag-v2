<script setup lang="ts">
import { ref, watch } from "vue";
import { consoleFetchJson } from "@/modules/console/api/client";

interface RecordedStep {
  span_id: string;
  name: string;
  start_ts: string;
  duration_ms: number;
  status: string;
  attributes: Record<string, string | number | boolean>;
}
const props = defineProps<{ requestId: string }>();
const rows = ref<RecordedStep[]>([]);
const message = ref("");
const loading = ref(false);
const loaded = ref(false);
let version = 0;
watch(() => props.requestId, () => {
  version++;
  rows.value = [];
  message.value = "";
  loaded.value = false;
  loading.value = false;
});

async function load(event?: Event): Promise<void> {
  if (event && !(event.target as HTMLDetailsElement).open) return;
  if (loading.value || (event && loaded.value)) return;
  const current = ++version;
  loading.value = true;
  message.value = "";
  try {
    const result = await consoleFetchJson<RecordedStep[]>(
      `/api/observability/spans/${encodeURIComponent(props.requestId)}`,
      undefined, { credentialMode: "session-only" },
    );
    if (current !== version) return;
    rows.value = result;
    loaded.value = true;
  } catch {
    if (current === version) message.value = "步骤记录暂不可读，请检查权限或重试。";
  } finally {
    if (current === version) loading.value = false;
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
  <details :key="requestId" class="operation-steps" @toggle="load">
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
            <td>{{ row.attributes.operation_pending ? "—" : `${row.duration_ms} ms` }}</td>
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
