<script setup lang="ts">
import { computed } from "vue";

import SafeInlineText from "@/components/chat-home/SafeInlineText.vue";
import SafeMarkdownContent from "@/components/chat-home/SafeMarkdownContent.vue";
import { parseInlineMarkdown } from "@/utils/safeMarkdown";
import { businessDisplayLabel } from "./businessDisplay";

import type {
  AnswerBlockV1,
  KeyFindingsBlockV1,
  LimitationsBlockV1,
  RefusalBlockV1,
  SummaryBlockV1,
} from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; documentMode?: boolean; findingStart?: number; continuation?: boolean; actionGroup?: boolean }>();
const hasOutline = (text: string) => /(?:^|\n)\s*(?:[-*+] |\d+[.)] )/.test(text);

const summary = computed(() =>
  props.block.kind === "summary" ? (props.block as SummaryBlockV1) : null,
);
const findings = computed(() =>
  props.block.kind === "key_findings" ? (props.block as KeyFindingsBlockV1) : null,
);
const limitations = computed(() =>
  props.block.kind === "limitations" ? (props.block as LimitationsBlockV1) : null,
);
const refusal = computed(() =>
  props.block.kind === "refusal" ? (props.block as RefusalBlockV1) : null,
);
const isConclusion = computed(() => summary.value?.label === "结论");
const isActionList = computed(() => props.actionGroup || findings.value?.label === "行动建议");

const limitationMessageByCode: Record<string, string> = {
  POLICY_FILTER_COUNTS_UNAVAILABLE: "当前快照未提供筛选或脱敏的数据条数；这些数量未知，不能按零处理。",
  SOURCE_CURRENCY_UNCONFIRMED: "金额单位尚未确认。",
  PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE:
    "基准月份数值为零，因此本次只展示绝对变化，不展示变化率。",
  INVALID_DATE_SENTINEL: "部分源日期为无效占位值，已从月份汇总和时长计算中排除。",
  ORDER_HEADER_CONFLICT: "部分订单头信息存在冲突，相关订单未计入正式金额汇总。",
  SHIPMENT_CONFLICT: "部分运单核心信息存在冲突，相关运单未计入正式物流汇总。",
  ANALYSIS_DATA_AS_OF_UNKNOWN:
    "当前无法确认数据的更新时间，本次结果以来源文档中的内容为准。",
  ANALYSIS_CANDIDATE_CLAIMS_REJECTED: "部分候选表述未通过证据校验，已从最终结果中剔除。",
  ATTACHMENT_SEMANTIC_INTERPRETATION_WITHOUT_PREMISE:
    "部分结论或建议缺少已验证事实前提，已从结果中移除；请以已展示的核心发现为准。",
  ATTACHMENT_CHUNKS_UNPROCESSED: "附件仍有未完成处理的内容，本次结果只覆盖已成功读取的部分。",
  ATTACHMENT_SOURCE_TRUNCATED: "附件内容未被完整读取，本次结果只覆盖当前可用的文件内容。",
};

function limitationMessage(item: LimitationsBlockV1["items"][number]): string {
  const resolvedCode =
    item.code === "ANALYSIS_LIMITATION_LEGACY_TEXT" && /^[A-Z][A-Z0-9_:-]+$/.test(item.message)
      ? item.message
      : item.code;
  const approved = limitationMessageByCode[resolvedCode];
  if (approved) return approved;
  if (item.message !== item.code && !/^[A-Z][A-Z0-9_:-]+$/.test(item.message)) {
    return item.message;
  }
  return "当前结果存在数据口径或证据范围限制，请结合页面说明审慎使用。";
}

function emphasisParts(text: string): { lead: string; body: string } {
  const matched = text.match(/^([^：:\n]{1,32}[：:])\s*(.*)$/su);
  return matched ? { lead: matched[1], body: matched[2] } : { lead: "", body: text };
}

const displayFindings = computed(() =>
  (findings.value?.items ?? []).map((item, index) => {
    const parts = emphasisParts(item.text);
    if (props.documentMode) {
      if (parseInlineMarkdown(item.text).some((token) => token.type !== "text")) parts.lead = "";
      parts.body = item.text.slice(parts.lead.length);
    }
    const collapsible = props.documentMode && item.statement_kind !== "recommendation"
      && Boolean(parts.lead) && hasOutline(parts.body)
      && (parts.body.length > 240 || parts.body.split("\n").length > 4);
    return { ...item, index: index + (props.findingStart ?? 1), ...parts, collapsible };
  }),
);
const groupedActions = computed(() => !props.actionGroup && props.documentMode && isActionList.value && displayFindings.value.every((item) => item.lead && hasOutline(item.body)));

const displayLimitations = computed(() => {
  const seen = new Map<string, LimitationsBlockV1["items"][number] & { displayMessage: string }>();
  const severity = { info: 0, warning: 1, blocking: 2 };
  for (const item of limitations.value?.items ?? []) {
    const displayMessage = limitationMessage(item);
    const existing = seen.get(displayMessage);
    if (!existing || severity[item.severity] > severity[existing.severity]) {
      seen.set(displayMessage, { ...item, displayMessage });
    }
  }
  return [...seen.values()];
});

const hasVisibleContent = computed(
  () =>
    Boolean(summary.value || findings.value || refusal.value) ||
    displayLimitations.value.length > 0,
);
</script>

<template>
  <section
    v-if="hasVisibleContent"
    class="narrative-block"
    :class="{
      'is-limitation': limitations,
      'is-refusal': refusal,
      'is-document': documentMode,
      'is-conclusion': isConclusion,
    }"
    :aria-labelledby="continuation ? undefined : `${block.block_id}-title`"
  >
    <template v-if="summary">
      <p v-if="!documentMode" class="eyebrow">结构化分析</p>
      <h2 :id="`${block.block_id}-title`">{{ summary.headline || block.label || "摘要" }}</h2>
      <div class="summary-copy" :class="{ 'is-conclusion-copy': isConclusion }">
        <SafeMarkdownContent v-if="documentMode && hasOutline(summary.body)" :content="summary.body" :allow-tables="false" />
        <SafeInlineText v-else :text="summary.body" />
      </div>
    </template>

    <template v-else-if="findings">
      <header v-if="!continuation">
        <div>
          <p v-if="!documentMode" class="eyebrow">分析要点</p>
          <h2 :id="`${block.block_id}-title`">{{ actionGroup ? "行动建议" : block.label || "已验证结论" }}</h2>
        </div>
        <span v-if="!documentMode">{{ displayFindings.length }} 项</span>
      </header>
      <h3 v-if="actionGroup">{{ block.label }}</h3>
      <component :is="groupedActions ? 'ul' : 'ol'" :start="groupedActions ? undefined : findingStart || 1" class="finding-list" :class="{ 'is-action-list': isActionList, 'is-grouped': groupedActions }">
        <li v-for="item in displayFindings" :key="item.finding_id">
          <span v-if="!groupedActions" class="item-index">{{ item.index }}.</span>
          <component :is="item.collapsible ? 'details' : 'div'" class="finding-copy" :class="{ 'finding-details': item.collapsible }">
            <summary v-if="item.collapsible">{{ item.lead }}<span>查看条款</span></summary>
            <strong v-else-if="item.lead" v-text="item.lead" />
            <SafeMarkdownContent v-if="documentMode && hasOutline(item.body)" :content="item.body" :allow-tables="false" />
            <SafeInlineText
              v-else
              :text="item.body"
            />
          </component>
        </li>
      </component>
    </template>

    <template v-else-if="limitations && displayLimitations.length">
      <h2 :id="`${block.block_id}-title`" class="limitation-heading">{{ businessDisplayLabel(block.label, "限制说明") }}</h2>
      <p class="limitation-summary">{{ displayLimitations.length === 1 ? displayLimitations[0].displayMessage : "本次结果存在以下资料或分析限制。" }}</p>
      <p v-for="item in displayLimitations.filter(item => item.severity === 'blocking')" :key="item.limitation_id" class="blocking-notice" role="alert">{{ item.displayMessage }}</p>
      <details v-if="displayLimitations.length > 1" class="limitation-details">
        <summary>查看详情<span v-if="!documentMode"> · {{ displayLimitations.length }} 项</span></summary>
        <ul class="limitation-list">
        <li
          v-for="item in displayLimitations"
          :key="item.limitation_id"
          :class="`severity-${item.severity}`"
        >
          <p>{{ item.displayMessage }}</p>
        </li>
        </ul>
      </details>
    </template>

    <template v-else-if="refusal">
      <p class="eyebrow">无法交付</p>
      <h2 :id="`${block.block_id}-title`">{{ refusal.title }}</h2>
      <p class="summary-copy">{{ refusal.message }}</p>
      <ul v-if="refusal.suggested_actions.length" class="suggestion-list">
        <li v-for="action in refusal.suggested_actions" :key="action">{{ action }}</li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.narrative-block {
  min-width: 0;
  padding: 0 0 20px;
}

.narrative-block + .narrative-block {
  margin-top: 18px;
  padding-top: 18px;
  border-top: 1px solid var(--c-border);
}

.narrative-block.is-limitation {
  margin-top: 18px;
  border-color: color-mix(in srgb, var(--c-warning) 28%, transparent);
  border-width: 1px;
  border-style: solid;
  border-radius: 10px;
  background: var(--c-warning-soft);
  padding: 12px 16px;
}

.narrative-block.is-refusal {
  border: 1px solid color-mix(in srgb, var(--c-danger) 24%, transparent);
  border-radius: 10px;
  background: var(--c-danger-soft);
  padding: 18px;
}

header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

header > span {
  color: var(--c-text-muted);
  font-size: var(--text-caption);
}

.eyebrow {
  margin: 0 0 5px;
  color: var(--c-brand);
  font-size: var(--text-caption);
  font-weight: var(--weight-regular);
}

h2 {
  margin: 0 0 12px;
  padding: 0;
  color: var(--c-text);
  font-size: 19px;
  font-weight: var(--weight-semibold);
  line-height: 1.45;
}

.narrative-block > .eyebrow + h2,
.narrative-block header h2 {
  margin-bottom: 0;
}

.summary-copy {
  /* Keep narrative text on the same reading column as the other delivery blocks. */
  margin: 12px 0 0;
  color: var(--c-text);
  font-size: var(--text-chat);
  line-height: var(--leading-reading);
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.summary-copy.is-conclusion-copy {
  font-weight: var(--weight-semibold);
}

.finding-list,
.limitation-list,
.suggestion-list {
  display: grid;
  gap: 10px;
  margin: 16px 0 0;
  padding: 0;
  list-style: none;
}

.finding-list li {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px;
  align-items: start;
}

.finding-list .item-index {
  min-width: 22px;
  padding-top: 1px;
  color: var(--c-brand-deep);
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
  text-align: right;
}

.finding-list .finding-copy,
.limitation-list p {
  margin: 0;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.finding-list .finding-copy strong {
  font-weight: var(--weight-semibold);
}

.limitation-list li {
  border-left: 3px solid var(--c-info);
  padding: 4px 0 4px 12px;
}

.limitation-list .severity-warning {
  border-left-color: var(--c-warning);
}

.limitation-list .severity-blocking {
  border-left-color: var(--c-danger);
}

.narrative-block .limitation-heading { margin: 0; padding: 0; border: 0; font-size: var(--text-body); line-height: 1.5; }
.limitation-summary { margin: 5px 0 0; font-size: var(--text-label); line-height: 1.6; }
.limitation-details { margin-top: 6px; font-size: var(--text-caption); }
.limitation-details summary { cursor: pointer; color: var(--c-text-sub); }
.limitation-details summary:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 3px; }
.blocking-notice { color: var(--c-danger); font-weight: var(--weight-semibold); }

.suggestion-list {
  padding-left: 20px;
  list-style: disc;
}

.suggestion-list li {
  line-height: 1.65;
}

.narrative-block.is-document {
  margin: 0;
  padding: 0;
}

.narrative-block.is-document:not(.is-limitation):not(.is-refusal) {
  border-top: 0;
}

.is-document h2,
.is-document header h2 {
  margin: 0 0 var(--sp-3);
  padding: 0 0 10px;
  border-left: 0;
  font-size: var(--text-chat);
  line-height: 1.5;
}

.is-document header > div {
  min-width: 0;
  width: 100%;
}

.is-document .summary-copy {
  margin: 0;
  font-size: inherit;
  line-height: inherit;
  white-space: pre-wrap;
}

.is-document.is-conclusion h2 { border: 0; font-size: 21px; letter-spacing: -0.025em; }
.is-document .is-conclusion-copy { font-size: var(--text-chat); font-weight: var(--weight-semibold); line-height: 1.85; }
.is-document .finding-list.is-grouped { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; }
.is-document .finding-list.is-grouped > li + li { margin-top: 0; }
.is-document h3 { margin: 12px 0; font-size: var(--text-body); }
@media (max-width: 720px) { .is-document .finding-list.is-grouped { grid-template-columns: 1fr; } }

.is-document .finding-list,
.is-document .limitation-list,
.is-document .suggestion-list {
  margin-top: 0;
  gap: var(--sp-3);
}

.is-document .finding-list .finding-copy,
.is-document .limitation-list p,
.is-document .suggestion-list li {
  line-height: inherit;
  white-space: pre-wrap;
}

.is-document :deep(strong) {
  font-weight: var(--weight-semibold);
}

.finding-copy > .safe-markdown {
  margin-top: 8px;
  white-space: normal;
}
.finding-details summary { cursor: pointer; font-weight: var(--weight-semibold); }
.finding-details summary span { margin-left: 12px; font-size: var(--text-caption); font-weight: var(--weight-regular); color: var(--c-text-sub); }
.finding-details summary:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 4px; }
.finding-details[open] summary { margin-bottom: 12px; }
.finding-list.is-grouped > li {
  display: block;
}
.finding-list.is-grouped > li + li {
  margin-top: 12px;
}

.is-document :deep(code) {
  border-radius: var(--r-sm);
  background: var(--c-surface-2);
  padding: 1px var(--sp-1);
  font-family: var(--font-mono);
  font-size: 0.9em;
  overflow-wrap: anywhere;
}

.is-document.is-limitation,
.is-document.is-refusal {
  padding: var(--sp-4);
}
</style>
