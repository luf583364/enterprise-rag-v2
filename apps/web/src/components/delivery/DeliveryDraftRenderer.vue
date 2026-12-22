<script setup lang="ts">
import { computed, ref, watch } from "vue";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";
import DeliveryChartBlock from "./DeliveryChartBlock.vue";
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import DeliveryMetricGridBlock from "./DeliveryMetricGridBlock.vue";
import { provideChartColumns } from "./useChartMetrics";
import ReportInlineSummary from "./ReportInlineSummary.vue";
import AnswerViewRenderer from "./AnswerViewRenderer.vue";
import { isGoalAnswerSummary } from "./blockRegistry";
import { businessDisplayLabel, disclosureLabel, isReportReceipt } from "./businessDisplay";
import {
  draftBlockContent,
  type DeliveryDraft,
  type DeliveryDraftBlock,
} from "@/utils/deliveryStream";
import type { AnswerBlockV1, AnswerViewModel } from "@shared/answer-view-model";
import { ATTACHMENT_DEMAND_OUTPUT_CAPABILITY } from "@shared/answer-view-model";
import type { SourceCitation } from "@/utils/citationSources";
import { renderedAnswerText } from "@/utils/copyPlainText";
import { formatDateTime24 } from "@/utils/dateTime";

provideChartColumns();
const props = defineProps<{
  draft: DeliveryDraft;
  interrupted?: boolean;
  receiving?: boolean;
  finalView?: AnswerViewModel | null;
  active?: boolean;
}>();
const reportSummary = computed(() => {
  if (props.finalView) return props.finalView.schema_version === "answer-view-model.v2" ? props.finalView.report_summary : null;
  return props.receiving && !props.interrupted ? props.draft.pendingReportSummary : null;
});
const bodyBlocks = computed(() => props.draft.blocks.filter(({ header, body, complete }) =>
  header.kind !== "citations" && !(reportSummary.value && complete && header.kind === "summary"
    && !header.headline && isReportReceipt(body, header.citation_ids))));
const demandOutput = computed(() => props.draft.manifest.capabilities?.some(c =>
  c.capability_id === ATTACHMENT_DEMAND_OUTPUT_CAPABILITY && c.enabled) ?? false);
const revealSummary = ref(Boolean(props.active));
watch(() => props.active, active => { if (active) revealSummary.value = true; });
const narrativeCitations = computed(() => demandOutput.value && props.finalView ? [] : props.draft.manifest.citations);
const emit = defineEmits<{ openSource: [citation: SourceCitation]; revealing: [value: boolean]; textRevealed: [] }>();
const revealingBlocks = new Set<string>();
function setRevealing(blockId: string, value: boolean): void {
  if (value) revealingBlocks.add(blockId); else revealingBlocks.delete(blockId);
  emit("revealing", revealingBlocks.size > 0);
}
const element = ref<HTMLElement | null>(null);
defineExpose({ copyText: () => renderedAnswerText(element.value, {
  viewId: props.draft.viewModelId,
  citations: props.draft.manifest.citations,
  blocks: bodyBlocks.value.map(block => block.header),
  hasFinalReportSummary: !!props.finalView && !!reportSummary.value,
}) });
// Render-only block props; this never constructs or persists a sealed ViewModel.
const blockProps = (block: DeliveryDraftBlock) => draftBlockContent(block) as AnswerBlockV1;
</script>

<template>
  <div
    ref="element"
    class="delivery-draft block-stack"
    :aria-busy="receiving"
    :aria-label="receiving ? '正在接收的分析结果' : interrupted ? '未完成的分析结果' : '分析结果'"
  >
    <ReportInlineSummary v-if="reportSummary" :summary="reportSummary" />
    <component
      :is="block.header.visibility === 'details' ? 'details' : 'section'"
      v-for="block in bodyBlocks"
      :key="block.header.block_id"
      :data-copy-block="block.header.block_id"
      :data-copy-incomplete="!block.complete && !block.whole ? '' : undefined"
      class="delivery-section"
      :class="{ 'document-disclosure': block.header.visibility === 'details' }"
    >
      <summary v-if="block.header.visibility === 'details'">
        {{ disclosureLabel(block.header) }}
      </summary>
      <template v-if="block.header.kind === 'summary'">
        <DeliveryNarrativeBlock :block="blockProps(block)" :streaming="!block.complete && !interrupted" :reveal-text="Boolean(draft.manifest.view_schema_version !== 'answer-view-model.v2' && revealSummary && !interrupted)" :citations="narrativeCitations" :content-mode="demandOutput" :report-mode="!demandOutput"
          external-sources
          :knowledge-answer="isGoalAnswerSummary(draft.viewModelId, block.header)"
          @open-source="emit('openSource', $event)" @revealing="setRevealing(block.header.block_id, $event)" @text-revealed="emit('textRevealed')" />
      </template>
      <DeliveryMetricGridBlock v-else-if="block.header.kind === 'metric_grid'" :block="blockProps(block)" :schema-version="draft.manifest.view_schema_version" :pending-items="block.header.items" :receiving="!block.complete && !interrupted" :interrupted="interrupted && !block.complete" />
      <template v-else-if="block.header.kind === 'data_table'">
        <p v-if="!block.complete" role="status" class="draft-reception" :data-copy-keep="interrupted ? '' : undefined">
          {{ interrupted ? "明细未接收完整" : "正在接收明细" }}
          {{ block.rows.length }}/{{ block.total }}
        </p>
        <DeliveryTableBlock
          :block="blockProps(block)"
          :citations="draft.manifest.citations"
          :receiving="!block.complete"
          :schema-version="draft.manifest.view_schema_version"
          report-mode
          @open-source="emit('openSource', $event)"
        />
      </template>
      <template v-else-if="block.header.kind === 'chart'">
        <DeliveryChartBlock v-if="block.complete" :block="blockProps(block)" report-mode />
        <section v-else class="chart-panel chart-receiving" :aria-label="block.header.title">
          <h3>
            {{ businessDisplayLabel(block.header.title, "数据变化")
            }}<small v-if="block.header.unit"> · {{ block.header.unit }}</small>
          </h3>
          <p role="status" :data-copy-keep="interrupted ? '' : undefined">
            {{ interrupted ? "图表接收未完成" : "正在接收图表数据" }} {{ block.periods.length }}/{{
              block.total
            }}
          </p>
          <div class="period-table">
            <table>
              <thead>
                <tr>
                  <th>时段</th>
                  <th v-for="series in block.header.series" :key="series.series_id">
                    {{ businessDisplayLabel(series.label, "指标") }}
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(category, index) in block.header.categories" :key="index"
                  :data-copy-omit="index >= block.periods.length ? '' : undefined">
                  <th scope="row">{{ category }}</th>
                  <td v-for="series in block.header.series" :key="series.series_id">
                    {{
                      index < block.periods.length
                        ? (block.periods[index].find((v) => v.series_id === series.series_id)
                            ?.value ?? "缺失")
                        : "待接收"
                    }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </template>
      <DeliveryNarrativeBlock
        v-else-if="block.whole && block.whole.kind !== 'citations'"
        :block="block.whole"
        :external-sources="!!finalView"
        :citations="narrativeCitations"
        :content-mode="demandOutput"
        :report-mode="!demandOutput"
        @open-source="emit('openSource', $event)"
      />
    </component>
    <AnswerViewRenderer
      v-if="finalView"
      :view-model="finalView"
      :artifact-interrupted="Boolean(receiving || interrupted)"
      resources-only
      report-mode
      external-sources
      @open-source="emit('openSource', $event)"
    />
    <p v-if="finalView?.data_as_of" class="draft-data-as-of">数据截止：{{ formatDateTime24(finalView.data_as_of) }}（北京时间）</p>
  </div>
</template>

<style scoped>
.delivery-draft {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 22px;
  min-width: 0;
}
.delivery-section { min-width: 0; }
.draft-data-as-of { margin: 0; padding-top: 12px; border-top: var(--border-width) solid var(--c-border); color: var(--c-text-muted); font-size: var(--text-caption); }
.draft-reception {
  font-size: 11px;
  color: var(--c-text-muted);
}
.period-table {
  overflow: auto;
}
.period-table table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}
.period-table td,
.period-table th {
  padding: 8px 7px;
  border-bottom: var(--border-width) solid var(--c-border);
  text-align: left;
  font-weight: 400;
}
.chart-receiving h3 {
  font-size: 14px;
  margin: 0;
}
.chart-receiving p {
  font-size: 12px;
  color: var(--c-text-muted);
}
.chart-receiving small {
  font: inherit;
  color: var(--c-text-sub);
}
</style>
