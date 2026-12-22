<script setup lang="ts">
import { computed, provide, watch } from "vue";
import { useStreamingText } from "@/composables/useStreamingText";

import SafeInlineText from "@/components/chat-home/SafeInlineText.vue";
import SafeMarkdownContent from "@/components/chat-home/SafeMarkdownContent.vue";
import { parseInlineMarkdown } from "@/utils/safeMarkdown";
import { businessDisplayLabel } from "./businessDisplay";
import { resolveInlineCitation, selectBlockCitations } from "./citationPresentation";
import { citationSourceTitle, type SourceCitation } from "@/utils/citationSources";

import type {
  AnswerBlockV1,
  KeyFindingsBlockV1,
  LimitationsBlockV1,
  RefusalBlockV1,
  SummaryBlockV1,
} from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; knowledgeAnswer?: boolean; externalSources?: boolean; contentMode?: boolean; documentMode?: boolean; findingStart?: number; continuation?: boolean; actionGroup?: boolean; reportMode?: boolean; citations?: SourceCitation[]; streaming?: boolean; revealText?: boolean }>();
const emit = defineEmits<{ openSource: [citation: SourceCitation]; revealing: [value: boolean]; textRevealed: [] }>();
function citationsFor(ids: string[]): SourceCitation[] {
  return ids.length ? selectBlockCitations(props.citations ?? [], ids) : [];
}
const hasOutline = (text: string) => /(?:^|\n)\s*(?:[-*+] |\d+[.)] )/.test(text);
const hasRichBlock = (text: string) => hasOutline(text)
  || /(?:^|\n)[ \t]*(?:`{3,}|~{3,}|\$\$|\\\[)/.test(text);

const summary = computed(() =>
  props.block.kind === "summary" ? (props.block as SummaryBlockV1) : null,
);
const summaryTitle = computed(() => {
  if (summary.value?.headline) return summary.value.headline;
  const label = props.block.label;
  if (props.reportMode && (!label || label === "摘要" || label === "Summary")) return "";
  return label || "摘要";
});

// Only numbered references emitted for this verified block can open a source.
provide(resolveInlineCitation, (number) => {
  if (!props.knowledgeAnswer || !summary.value) return;
  const source = props.citations?.[number - 1];
  if (source && summary.value.citation_ids.includes(source.citation_id)) {
    return () => emit("openSource", source);
  }
});
const { text: summaryText, isRevealing } = useStreamingText(() => ({
  id: props.block.block_id, content: summary.value?.body ?? "", status: props.streaming ? "streaming" : "complete",
}), () => Boolean(props.revealText), true);
watch(isRevealing, value => emit("revealing", value), { immediate: true });
watch(summaryText, () => emit("textRevealed"), { flush: "post" });
const findings = computed(() =>
  props.block.kind === "key_findings" ? (props.block as KeyFindingsBlockV1) : null,
);
const groupedFacts = computed(() => !props.block.label && (findings.value?.items.length ?? 0) > 1);
const limitations = computed(() =>
  props.block.kind === "limitations" ? (props.block as LimitationsBlockV1) : null,
);
const citationNote = computed(() => props.contentMode && limitations.value?.items.length === 1
  && limitations.value.items[0].code === "ATTACHMENT_CITATION_SCOPE_INFO"
  && limitations.value.items[0].severity === "info");
const refusal = computed(() =>
  props.block.kind === "refusal" ? (props.block as RefusalBlockV1) : null,
);
const showRefusalTitle = computed(() => !props.reportMode || refusal.value?.title !== "当前结果无法交付");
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
  if (props.contentMode && item.code === "ANALYSIS_CANDIDATE_CLAIMS_REJECTED") return item.message;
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

const checkSummary = computed(() => {
  if (!props.contentMode) return "";
  const items = displayLimitations.value;
  const first = items.find(item => item.severity === "blocking")
    ?? items.find(item => ["ATTACHMENT_CHUNKS_UNPROCESSED", "ATTACHMENT_SOURCE_TRUNCATED", "ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE"].includes(item.code));
  if (first) return first.displayMessage;
  const rejected = items.find(item => item.code === "ANALYSIS_CANDIDATE_CLAIMS_REJECTED");
  const incomplete = items.find(item => item.code === "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE");
  if (rejected && incomplete && rejected.message === "已移除缺少证据支持或不满足证据约束的候选内容。")
    return "部分内容未交付，其中有内容未取得完整核验结果。";
  return (rejected ?? incomplete ?? items[0])?.displayMessage ?? "";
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
      'is-limitation': limitations && !citationNote,
      'is-citation-note': citationNote,
      'is-refusal': refusal,
      'is-document': documentMode,
      'is-conclusion': isConclusion,
      'is-report': reportMode && !knowledgeAnswer,
      'is-content': contentMode,
      'is-knowledge': knowledgeAnswer,
    }"
    :aria-labelledby="continuation || ((contentMode || knowledgeAnswer) && !block.label) || (summary && !summaryTitle) || (refusal && !showRefusalTitle) ? undefined : `${block.block_id}-title`"
  >
    <template v-if="knowledgeAnswer && summary">
      <h2 v-if="block.label" :id="`${block.block_id}-title`">{{ block.label }}</h2>
      <SafeMarkdownContent :content="summaryText" :streaming="streaming || isRevealing" verified-source />
      <template v-if="!externalSources">
        <button v-for="source in citationsFor(block.citation_ids)" :key="source.citation_id"
          type="button" class="inline-evidence" @click="emit('openSource', source)">{{ citationSourceTitle(source) }}</button>
      </template>
    </template>
    <template v-else-if="contentMode && (summary || findings)">
      <h2 v-if="block.label" :id="`${block.block_id}-title`">{{ block.label }}</h2>
      <SafeMarkdownContent v-if="summary" :content="summaryText" :streaming="streaming || isRevealing" :allow-tables="false" />
      <component v-if="findings" :is="groupedFacts ? 'ul' : 'div'" class="content-findings">
        <component v-for="item in findings.items" :key="item.finding_id" :is="groupedFacts ? 'li' : 'div'"
          class="content-item" :data-copy-value="groupedFacts ? '- ' + item.text : undefined">
          <SafeMarkdownContent :content="item.text" :streaming="streaming" :allow-tables="!!knowledgeAnswer" :verified-source="knowledgeAnswer" />
          <button v-for="citation in citationsFor(item.citation_ids)" :key="citation.citation_id" type="button" class="inline-evidence" :aria-label="`查看依据：${citationSourceTitle(citation)}`" @click="emit('openSource', citation)">依据</button>
        </component>
      </component>
      <button v-if="summary && citationsFor(block.citation_ids).length" type="button" class="inline-evidence" @click="emit('openSource', citationsFor(block.citation_ids)[0])">查看依据</button>
    </template>
    <template v-else-if="summary">
      <h2 v-if="summaryTitle" :id="`${block.block_id}-title`">{{ summaryTitle }}</h2>
      <div class="summary-copy" :class="{ 'is-conclusion-copy': isConclusion }">
        <SafeMarkdownContent v-if="reportMode || revealText || documentMode && hasRichBlock(summary.body)" :content="summaryText" :streaming="streaming || isRevealing" :allow-tables="false" />
        <SafeInlineText v-else :text="summary.body" />
        <button v-if="!externalSources && (reportMode || documentMode) && citationsFor(block.citation_ids).length" type="button" class="inline-evidence" :aria-label="`查看摘要的 ${citationsFor(block.citation_ids).length} 项依据`" @click="emit('openSource', citationsFor(block.citation_ids)[0])">查看 {{ citationsFor(block.citation_ids).length }} 项依据</button>
      </div>
    </template>

    <template v-else-if="findings">
      <header v-if="!continuation">
        <div>
          <h2 :id="`${block.block_id}-title`">{{ actionGroup ? "行动建议" : block.label || "已验证结论" }}</h2>
        </div>
        <span v-if="!documentMode">{{ displayFindings.length }} 项</span>
      </header>
      <h3 v-if="actionGroup">{{ block.label }}</h3>
      <component :is="groupedActions ? 'ul' : 'ol'" :start="groupedActions ? undefined : findingStart || 1" class="finding-list" :class="{ 'is-action-list': isActionList, 'is-grouped': groupedActions }">
        <li v-for="item in displayFindings" :key="item.finding_id">
          <span v-if="!groupedActions" class="item-index">{{ item.index }}.</span>
          <component :is="item.collapsible ? 'details' : 'div'" class="finding-copy" :class="{ 'finding-details': item.collapsible }">
            <summary v-if="item.collapsible">{{ item.lead }}<span data-copy-omit>查看条款</span></summary>
            <strong v-else-if="item.lead" v-text="item.lead" />
            <SafeMarkdownContent v-if="documentMode && hasRichBlock(item.body)" :content="item.body" :allow-tables="false" />
            <span v-else class="finding-prose"><SafeInlineText :text="documentMode ? item.body.replace(/^(?:\r?\n)+|(?:\r?\n)+$/g, '') : item.body" /></span>
            <template v-if="reportMode || documentMode"><button v-for="citation in citationsFor(item.citation_ids)" :key="citation.citation_id" type="button" class="inline-evidence" :aria-label="`查看依据：${citationSourceTitle(citation)}`" @click.stop="emit('openSource', citation)">依据</button></template>
          </component>
        </li>
      </component>
    </template>

    <p v-else-if="citationNote && block.visibility === 'details'">{{ displayLimitations[0].displayMessage }}</p>
    <details v-else-if="citationNote" class="limitation-details">
      <summary :id="`${block.block_id}-title`">{{ businessDisplayLabel(block.label, "引用说明") }}</summary>
      <p>{{ displayLimitations[0].displayMessage }}</p>
    </details>
    <template v-else-if="limitations && displayLimitations.length">
      <h2 :id="`${block.block_id}-title`" :class="{ 'sr-only': reportMode && displayLimitations.length === 1 }" class="limitation-heading">{{ contentMode && displayLimitations.some(item => item.code === 'ANALYSIS_CANDIDATE_CLAIMS_REJECTED') ? "核验说明" : businessDisplayLabel(block.label, "限制说明") }}</h2>
      <p class="limitation-summary">{{ checkSummary || (displayLimitations.length === 1 ? displayLimitations[0].displayMessage : "本次结果存在以下资料或分析限制。") }}</p>
      <p v-for="item in displayLimitations.filter(item => item.severity === 'blocking' && displayLimitations.length > 1)" :key="item.limitation_id" class="blocking-notice" role="alert" data-copy-omit>{{ item.displayMessage }}</p>
      <details v-if="displayLimitations.length > 1" class="limitation-details">
        <summary data-copy-omit>查看详情<span v-if="!documentMode"> · {{ displayLimitations.length }} 项</span></summary>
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
      <p v-if="!reportMode" class="eyebrow">无法交付</p>
      <h2 v-if="showRefusalTitle" :id="`${block.block_id}-title`">{{ refusal.title }}</h2>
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

.narrative-block.is-content, .narrative-block.is-report, .narrative-block.is-knowledge { padding: 0; }
.is-content > h2 + .content-findings { margin-top: 4px; }
.is-content ul.content-findings { display: grid; gap: 8px; margin: 0; padding-inline-start: 1.45rem; list-style: disc; }
.is-content li.content-item { padding-inline-start: 2px; }
.is-content li.content-item::marker { color: var(--c-brand-link); font-weight: var(--weight-semibold); }
.is-content div.content-item + .content-item { margin-top: 12px; }
.is-content .inline-evidence { margin-top: 5px; }
.is-content.is-limitation { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 12px; }
.is-content.is-limitation .limitation-summary { margin: 0; flex: 1 1 16em; }
.is-content.is-limitation .limitation-details { margin: 0; }
.is-content.is-limitation .limitation-details[open], .is-content.is-limitation .blocking-notice { flex-basis: 100%; }
.is-content :deep(.safe-markdown h2), .is-content :deep(.safe-markdown h3) {
  margin: 0; color: var(--c-text); font-size: var(--text-section);
  line-height: 1.4; font-weight: var(--weight-semibold); text-wrap: balance;
}

.narrative-block + .narrative-block {
  margin-top: 18px;
  padding-top: 18px;
  border-top: var(--border-width) solid var(--c-border);
}

.is-citation-note .limitation-details { margin: 0; }
.is-citation-note .limitation-details p { margin: 4px 0 0; }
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
  color: var(--c-brand-link);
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
.is-report .summary-copy { white-space: normal; }
.summary-copy:first-child { margin-top: 0; }
.is-report.is-refusal, .is-report.is-limitation {
  background: none;
  border: none;
  margin: 0;
  padding: 0;
}
.limitation-details > summary, .finding-details > summary { list-style: none; }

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
  border-left: 1px solid var(--c-info);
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
