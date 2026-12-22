import type { InjectionKey } from "vue";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { SourceCitation } from "@/utils/citationSources";
import { businessDisplayLabel } from "./businessDisplay";

export const resolveInlineCitation: InjectionKey<(number: number) => (() => void) | undefined> =
  Symbol("resolveInlineCitation");

export function selectBlockCitations(citations: SourceCitation[], citationIds: string[]): SourceCitation[] {
  const ids = new Set(citationIds);
  return citations.filter(citation => !ids.size || ids.has(citation.citation_id));
}

export function citationPresentation(view: AnswerViewModel) {
  const summary = view.schema_version === "answer-view-model.v2" ? view.report_summary : null;
  return {
    dataAsOf: view.data_as_of || null,
    periodLabel: summary?.period_label,
    metricLabels: view.blocks.flatMap(block => block.kind === "metric_grid"
      ? block.items.map(metric => businessDisplayLabel(metric.label, "受治理指标")) : []),
  };
}

export function footerCitations(view: AnswerViewModel): SourceCitation[] {
  const blocks = view.blocks.filter(block => block.kind === "citations");
  if (!blocks.length) return [];
  return selectBlockCitations(view.citations, blocks.some(block => !block.citation_ids.length)
    ? [] : blocks.flatMap(block => block.citation_ids));
}
