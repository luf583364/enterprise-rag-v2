<script setup lang="ts">
import { computed } from "vue";

import type {
  OperationLayer,
  OperationStageAuthority,
  OperationStageDto,
  OperationStageStatus,
} from "@/modules/console/api/types";
import { OPERATION_STAGE_LAYERS } from "@shared/operation-snapshot";

const props = defineProps<{ stages: OperationStageDto[] }>();

const layerLabels: Record<OperationLayer, string> = {
  query_routing: "查询路由",
  execution: "执行",
  evidence: "证据",
  analysis: "分析",
  delivery: "交付",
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

function reasonSummary(reasonCodes: string[]): string {
  if (!reasonCodes.length) return "无附加原因";
  if (reasonCodes.length === 1) return reasonCodes[0];
  return `${reasonCodes[0]} +${reasonCodes.length - 1}`;
}
</script>

<template>
  <ol class="stage-rail" aria-label="请求五层运行状态">
    <li
      v-for="layer in OPERATION_STAGE_LAYERS"
      :key="layer"
      :class="`tone-${stageTone(stageByLayer[layer]?.status)}`"
    >
      <div class="stage-heading">
        <span class="stage-index">0{{ OPERATION_STAGE_LAYERS.indexOf(layer) + 1 }}</span>
        <span class="authority">
          {{ stageByLayer[layer] ? authorityLabel(stageByLayer[layer]!.authority) : "未记录" }}
        </span>
      </div>
      <strong>{{ layerLabels[layer] }}</strong>
      <span class="status-text">
        {{ stageByLayer[layer] ? statusLabel(stageByLayer[layer]!.status) : "数据缺失" }}
      </span>
      <span v-if="stageByLayer[layer]?.durationMs != null" class="duration">
        {{ stageByLayer[layer]!.durationMs }} ms
      </span>
      <code :title="(stageByLayer[layer]?.reasonCodes ?? []).join(', ')">
        {{ reasonSummary(stageByLayer[layer]?.reasonCodes ?? []) }}
      </code>
    </li>
  </ol>
</template>

<style scoped>
.stage-rail {
  display: grid;
  grid-template-columns: repeat(5, minmax(136px, 1fr));
  gap: 8px;
  margin: 0;
  padding: 0 0 6px;
  overflow-x: auto;
  list-style: none;
  scrollbar-gutter: stable;
}

.stage-rail li {
  position: relative;
  min-height: 126px;
  padding: 11px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-top: 3px solid var(--console-neutral);
  border-radius: 9px;
}

.stage-rail li:not(:last-child)::after {
  position: absolute;
  top: 50%;
  right: -8px;
  z-index: 1;
  width: 8px;
  color: var(--console-text-muted);
  content: "›";
  text-align: center;
  transform: translateY(-50%);
}

.stage-rail li.tone-success {
  border-top-color: var(--console-success);
}

.stage-rail li.tone-warning {
  background: var(--console-warning-soft);
  border-top-color: var(--console-warning);
}

.stage-rail li.tone-danger {
  background: var(--console-danger-soft);
  border-top-color: var(--console-danger);
}

.stage-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.stage-index,
.authority {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.04em;
}

.authority {
  padding: 2px 6px;
  color: var(--console-text-secondary);
  background: var(--console-neutral-soft);
  border-radius: 999px;
  letter-spacing: 0;
}

strong,
.status-text,
.duration,
code {
  display: block;
}

strong {
  margin-top: 11px;
  color: var(--console-text-primary);
  font-size: var(--text-label);
}

.status-text {
  margin-top: 3px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}

.duration {
  margin-top: 7px;
  color: var(--console-primary-ink);
  font-size: var(--text-caption);
  font-variant-numeric: tabular-nums;
  font-weight: var(--weight-semibold);
}

code {
  margin-top: 8px;
  overflow: hidden;
  color: var(--console-text-muted);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 900px) {
  .stage-rail {
    grid-template-columns: repeat(5, minmax(150px, 1fr));
  }
}
</style>
