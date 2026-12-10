<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { formatElapsedTime } from "@/utils/dateTime";
import { failureReason } from "./requestDiagnostics";

import type {
  OperationLayer,
  OperationStageAuthority,
  OperationStageDto,
  OperationStageStatus,
} from "@/modules/console/api/types";
import { OPERATION_STAGE_LAYERS } from "@shared/operation-snapshot";

const props = defineProps<{ stages: OperationStageDto[] }>();
const selectedLayer = ref<OperationLayer>("query_routing");
watch(() => props.stages, (stages) => {
  selectedLayer.value = stages.find(stage => ["failed", "rejected", "clarification_required"].includes(stage.status))?.layer ?? "query_routing";
}, { immediate: true });
const selectedStage = computed(() => stageByLayer.value[selectedLayer.value]);

const layerLabels: Record<OperationLayer, string> = {
  query_routing: "请求理解",
  execution: "任务执行",
  evidence: "证据整理",
  analysis: "分析核验",
  delivery: "结果交付",
};

const stageByLayer = computed<Partial<Record<OperationLayer, OperationStageDto>>>(() =>
  Object.fromEntries(props.stages.map((stage) => [stage.layer, stage])),
);

function authorityLabel(authority: OperationStageAuthority): string {
  return {
    primary: "Primary",
    shadow: "Shadow",
    legacy: "Legacy",
    none: "未记录",
  }[authority];
}

function statusLabel(status: OperationStageStatus): string {
  return {
    succeeded: "成功",
    limited: "受限",
    failed: "失败",
    rejected: "已拒绝",
    clarification_required: "需要澄清",
    not_recorded: "未记录",
    not_applicable: "不适用",
  }[status];
}

function stageTone(status?: OperationStageStatus): string {
  if (status === "succeeded") return "success";
  if (status === "limited" || status === "clarification_required") {
    return "warning";
  }
  if (status === "failed" || status === "rejected") return "danger";
  return "neutral";
}

function legacyLimitedLabel(stage: OperationStageDto): string {
  if (stage.reasonCodes.includes("STAGE_PROJECTION_REJECTED")) return "记录不完整";
  if (stage.layer === "analysis") {
    if (stage.reasonCodes.includes("MODEL_NOT_CONFIGURED")) return "模型未配置";
    if (stage.reasonCodes.includes("COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS"))
      return "兼容回答已记录";
  }
  return "记录不完整";
}

function reasonSummary(reasonCodes: string[]): string {
  if (!reasonCodes.length) return "无附加原因";
  const failures = [...new Set(reasonCodes.map(failureReason).filter(Boolean))];
  if (failures.length) return failures.join(" ");
  const labels: Record<string, string> = {
    NO_TOOL_CHAT_RECORDED: "普通聊天，无工具与检索步骤",
    STOPPED_BEFORE_EXECUTION: "路由或授权已终止，未进入此阶段",
    RECORDED_OPERATION_WITHOUT_LAYER_OUTCOME: "有操作记录，整层结果未采集",
    COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS: "兼容回答生成，非证据验证分析",
    COMPATIBILITY_ANSWER_RECORDED_TRANSPORT_UNOBSERVED: "已有回答记录，历史未采集传输终态",
    SERVER_OUTPUT_COMPLETED: "服务端输出已完成",
    OFFICE_TASK_ACCEPTED: "办公任务已受理，最终结果以任务终态为准",
    OUTPUT_COMPLETED_WITHOUT_VERIFIED_DELIVERY: "已返回处理说明，尚无已验证交付结果",
    STOPPED_AFTER_QUERY_ROUTING: "路由已终止，未进入此阶段",
    STOPPED_AFTER_EXECUTION: "执行层已终止，未进入此阶段",
    STOPPED_AFTER_EVIDENCE: "证据层已终止，未进入此阶段",
    STOPPED_AFTER_ANALYSIS: "分析层已终止，未进入此阶段",
    TRANSPORT_INTERRUPTED: "输出中断或取消",
    TRANSPORT_ERROR: "输出失败",
    ANALYSIS_HANDOFF_ONLY: "仅记录分析移交，未证明分析完成",
    SOURCE_NOT_RECORDED: "没有可用的阶段记录",
    ROUTING_RUNTIME_SPAN_RECORDED: "已记录路由血缘",
    ROUTING_OPERATION_RECORDED: "已记录实际路由操作",
    REQUEST_OUTCOME_PENDING: "请求已登记，终态待确认；不能据此判断仍在运行、失败或已取消",
    STEP_OUTCOME_PENDING: "此步骤已开始，尚未记录结束结果",
    PLAIN_CHAT_GENERATED: "普通对话生成已完成；未执行证据验证分析",
    MODEL_NOT_CONFIGURED: "模型未配置，未生成完整回答",
    AUTHORIZED_RESULT_REUSED: "复用已授权的已有结果，本次未重新执行此阶段",
    DETERMINISTIC_CLOCK_REPLY: "已按请求时间生成确定性回答，未调用模型",
    STEP_CANCELLED: "步骤或输出连接已中断；后台任务是否取消以任务终态为准",
    STEP_TIMEOUT: "步骤执行超时",
    STAGE_PROJECTION_REJECTED: "阶段记录未通过校验，不能确认完整结果",
  };
  if (reasonCodes.includes("STAGE_PROJECTION_REJECTED"))
    return labels.STAGE_PROJECTION_REJECTED;
  if (reasonCodes.includes("COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS"))
    return labels.COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS;
  const reason = reasonCodes.find((code) => labels[code]);
  if (reason) return labels[reason];
  if (reasonCodes.length === 1) return reasonCodes[0];
  return `${reasonCodes[0]} +${reasonCodes.length - 1}`;
}
</script>

<template>
  <div class="stage-flow">
    <ol class="stage-rail" aria-label="请求五层运行状态">
      <li
        v-for="layer in OPERATION_STAGE_LAYERS"
        :key="layer"
        :class="`tone-${stageTone(stageByLayer[layer]?.status)}`"
      >
        <button
          type="button"
          :aria-pressed="selectedLayer === layer"
          @click="selectedLayer = layer"
        >
          <span class="stage-heading"
            ><span class="stage-marker" aria-hidden="true"></span
            ><strong>{{ layerLabels[layer] }}</strong></span
          >
          <span class="status-text"
            ><i aria-hidden="true" />{{
              stageByLayer[layer]?.reasonCodes.includes("REQUEST_OUTCOME_PENDING") ||
              stageByLayer[layer]?.reasonCodes.includes("STEP_OUTCOME_PENDING")
                ? "终态待确认"
                : stageByLayer[layer]?.reasonCodes.includes("OFFICE_TASK_ACCEPTED")
                ? "任务已受理"
                : stageByLayer[layer]?.reasonCodes.includes("OUTPUT_COMPLETED_WITHOUT_VERIFIED_DELIVERY")
                ? "未确认交付"
                : stageByLayer[layer]?.authority === "legacy" &&
              stageByLayer[layer]?.status === "limited"
                ? legacyLimitedLabel(stageByLayer[layer]!)
                : stageByLayer[layer]
                  ? statusLabel(stageByLayer[layer]!.status)
                  : "数据缺失"
            }}</span
          >
          <span class="duration">{{
            stageByLayer[layer]?.durationMs != null
              ? formatElapsedTime(stageByLayer[layer]!.durationMs!)
              : "—"
          }}</span>
        </button>
        <section v-if="selectedLayer === layer" class="stage-detail" aria-live="polite" aria-label="阶段详情">
          <div class="detail-heading">
            <strong>{{ layerLabels[selectedLayer] }}</strong
            ><span>{{ selectedStage ? authorityLabel(selectedStage.authority) : "未记录" }}</span>
          </div>
          <p>{{ reasonSummary(selectedStage?.reasonCodes ?? []) }}</p>
          <details v-if="selectedStage?.artifactRefs.length" :key="`${selectedLayer}-artifacts`">
            <summary>产物追溯 · {{ selectedStage.artifactRefs.length }} 项</summary>
            <div v-for="artifact in selectedStage.artifactRefs" :key="artifact.artifactId">
              <code>{{ artifact.artifactType }} · {{ artifact.artifactId }}</code>
              <code v-if="artifact.artifactHash">SHA-256 · {{ artifact.artifactHash }}</code>
            </div>
            <p>仅显示产物标识与指纹，正文按原有权限和保存期限管理。</p>
          </details>
          <details v-if="selectedStage?.reasonCodes.length" :key="selectedLayer">
            <summary>查看记录代码</summary>
            <code v-for="reason in selectedStage.reasonCodes" :key="reason">{{ reason }}</code>
          </details>
        </section>
      </li>
    </ol>
    <p class="record-note">未记录不代表未执行；不适用阶段不表示失败。</p>

  </div>
</template>

<style scoped>
.stage-rail { list-style: none; padding: 0; margin: 0; }
.stage-rail li { position: relative; min-width: 0; --stage-color: var(--console-neutral); }
.stage-rail li:not(:last-child)::before { content: ""; position: absolute; left: 12px; top: 29px; bottom: -12px; width: 1px; background: var(--console-border); }
.tone-success { --stage-color: var(--console-success) !important; }
.tone-warning { --stage-color: var(--console-warning) !important; }
.tone-danger { --stage-color: var(--console-danger) !important; }
button { position: relative; display: flex; align-items: center; gap: 18px; width: 100%; min-height: 42px; padding: 9px 6px; border: 0; border-radius: 6px; background: transparent; text-align: left; cursor: pointer; }
button:hover { background: var(--console-surface-subtle); }
.stage-heading { display: flex; align-items: center; gap: 18px; }
.stage-marker { display: block; flex: none; width: 13px; height: 13px; box-sizing: border-box; border: 2px solid var(--stage-color); border-radius: 50%; background: var(--console-card-bg); }
button[aria-pressed=true] .stage-marker { box-shadow: inset 0 0 0 2px var(--console-card-bg); background: var(--stage-color); }
strong { font-size: 14px; color: var(--console-text-primary); }
.status-text { font-size: 13px; color: var(--stage-color); }
.duration { margin-left: auto; font-size: 12px; color: var(--console-text-muted); font-variant-numeric: tabular-nums; }
.stage-detail { margin: 0 0 12px 39px; padding-bottom: 8px; }
.detail-heading { display: none; }
p { margin: 2px 0 0; color: var(--console-text-secondary); font-size: 13px; line-height: 1.7; overflow-wrap: anywhere; }
details { margin-top: 10px; color: var(--console-text-muted); font-size: 12px; }
summary { cursor: pointer; width: fit-content; }
code { display: block; margin-top: 6px; overflow-wrap: anywhere; font-family: var(--font-mono); }
.record-note { margin: 12px 0 18px; font-size: 12px; color: var(--console-text-muted); }
button:focus-visible, summary:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }
</style>
