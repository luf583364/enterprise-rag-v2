<script setup lang="ts">
import { computed } from "vue";
import { Activity, CalendarRange, Database, Layers3 } from "@lucide/vue";

import { analysisContextFromPayload, type BusinessMessagePayload } from "@shared/business";

const props = defineProps<{ payload?: BusinessMessagePayload | null }>();

const context = computed(() =>
  props.payload ? analysisContextFromPayload(props.payload) : null,
);

function listLabel(values: string[]): string {
  return values.length ? values.join("、") : "—";
}
</script>

<template>
  <aside class="context-panel" aria-label="本次分析上下文">
    <header>
      <p>Business Context</p>
      <h2>本次分析上下文</h2>
    </header>

    <div v-if="context" class="context-panel__content">
      <dl>
        <div>
          <dt><Activity :size="14" /> 执行状态</dt>
          <dd><span class="status-dot" />{{ context.execution_status }}</dd>
        </div>
        <div>
          <dt><Layers3 :size="14" /> 业务能力</dt>
          <dd>{{ context.business_capability }}</dd>
        </div>
        <div>
          <dt>分析类型</dt>
          <dd>{{ context.analysis_type ?? "—" }}</dd>
        </div>
        <div>
          <dt>指标</dt>
          <dd>{{ listLabel(context.metric_ids) }}</dd>
        </div>
        <div>
          <dt>维度</dt>
          <dd>{{ listLabel(context.dimension_ids) }}</dd>
        </div>
        <div>
          <dt><CalendarRange :size="14" /> 统计周期</dt>
          <dd>
            {{ context.period_start ?? "—" }}
            <template v-if="context.period_end"> 至 {{ context.period_end }}</template>
          </dd>
        </div>
        <div>
          <dt>比较 / Top N</dt>
          <dd>{{ context.comparison ?? "—" }} / {{ context.top_n ?? "—" }}</dd>
        </div>
        <div>
          <dt><Database :size="14" /> 数据源</dt>
          <dd>{{ context.source_profile }}</dd>
        </div>
        <div>
          <dt>数据截止</dt>
          <dd>{{ context.data_as_of ?? "—" }}</dd>
        </div>
        <div>
          <dt>有效行数</dt>
          <dd>{{ context.row_count ?? "—" }}</dd>
        </div>
      </dl>
    </div>

    <div v-else class="context-panel__empty">
      <Layers3 :size="21" aria-hidden="true" />
      <p>提交业务问题后，这里会显示后端返回的分析计划与执行范围。</p>
    </div>

    <footer :class="{ 'context-panel__source--snapshot': context?.source_profile === 'validation_snapshot' }">
      <strong>数据源状态</strong>
      <p v-if="context?.source_profile === 'validation_snapshot'">
        当前连接 LF_CESHI 真实测试表快照；非 Oracle 实时直连。
      </p>
      <p v-else-if="context">当前分析连接 Smoke 验证集，生产销售分析数据源尚未启用。</p>
      <p v-else>尚未执行分析；提交问题后将显示本次实际使用的数据来源与限制。</p>
    </footer>
  </aside>
</template>

<style scoped>
.context-panel {
  min-width: 0;
  height: 100%;
  overflow: auto;
  border-left: var(--panel-border);
  background: rgba(255, 254, 250, 0.78);
  padding: 24px 20px;
}

.context-panel header {
  padding-bottom: 18px;
}

.context-panel header p,
.context-panel header h2,
.context-panel__empty p,
.context-panel footer p {
  margin: 0;
}

.context-panel footer.context-panel__source--snapshot {
  background: color-mix(in srgb, var(--c-success) 9%, var(--c-surface));
  color: var(--c-success);
}

.context-panel header p {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.13em;
  text-transform: uppercase;
}

.context-panel header h2 {
  margin-top: 4px;
  font-size: 17px;
}

.context-panel dl {
  display: grid;
  gap: 0;
  margin: 0;
}

.context-panel dl > div {
  border-top: var(--border-width) solid var(--c-border);
  padding: 11px 0;
}

.context-panel dt {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.context-panel dd {
  margin: 4px 0 0;
  color: var(--c-text);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.status-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-right: 6px;
  border-radius: 50%;
  background: var(--c-success);
}

.context-panel__empty {
  display: grid;
  justify-items: start;
  gap: 9px;
  border: 1px dashed var(--c-border-strong);
  border-radius: 12px;
  color: var(--c-text-muted);
  padding: 16px;
  line-height: 1.6;
}

.context-panel footer {
  margin-top: 18px;
  border-radius: 12px;
  background: var(--c-warning-soft);
  color: var(--c-warning);
  padding: 13px;
}

.context-panel footer strong {
  font-size: var(--text-caption);
}

.context-panel footer p {
  margin-top: 4px;
  font-size: var(--text-caption);
  line-height: 1.6;
}
</style>
