import type { Component } from "vue";
import type { AnswerViewModel } from "@shared/answer-view-model";

import DeliveryChartBlock from "./DeliveryChartBlock.vue";
import DeliveryCitationBlock from "./DeliveryCitationBlock.vue";
import DeliveryMetricGridBlock from "./DeliveryMetricGridBlock.vue";
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import DeliveryResourceBlock from "./DeliveryResourceBlock.vue";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";
import UnknownDeliveryBlock from "./UnknownDeliveryBlock.vue";

export function isGoalAnswerSummary(viewId: string | undefined, block: { kind: string; block_id: string }): boolean {
  return block.kind === "summary" && Boolean(viewId?.startsWith("goal-answer-")) && block.block_id.startsWith("goal-summary-");
}

export function isAttachmentView(view: AnswerViewModel | null | undefined): boolean {
  return view?.schema_version === "answer-view-model.v1" &&
    (view.capabilities.some(c => c.capability_id === "attachment-document.v2" && c.enabled)
      || view.citations.length > 0 && view.citations.every(c => c.source_type === "temporary_attachment"));
}

export const DELIVERY_BLOCK_KINDS = [
  "summary",
  "key_findings",
  "metric_grid",
  "data_table",
  "chart",
  "limitations",
  "citations",
  "artifact",
  "actions",
  "refusal",
] as const;

/**
 * Analytics AnswerViewModelV2 deliberately exposes only the presentation
 * blocks approved for the first LF chat slice. Keep this allowlist separate
 * from the V1 registry so document-RAG delivery keeps its existing surface.
 */
export const ANALYTICS_V2_BLOCK_KINDS = [
  "summary",
  "key_findings",
  "metric_grid",
  "data_table",
  "chart",
  "limitations",
  "citations",
  "artifact",
  "actions",
] as const;

export type DeliveryBlockKind = (typeof DELIVERY_BLOCK_KINDS)[number];
export type AnalyticsV2BlockKind = (typeof ANALYTICS_V2_BLOCK_KINDS)[number];

const BLOCK_REGISTRY: Readonly<Record<DeliveryBlockKind, Component>> = {
  summary: DeliveryNarrativeBlock,
  key_findings: DeliveryNarrativeBlock,
  metric_grid: DeliveryMetricGridBlock,
  data_table: DeliveryTableBlock,
  chart: DeliveryChartBlock,
  limitations: DeliveryNarrativeBlock,
  citations: DeliveryCitationBlock,
  artifact: DeliveryResourceBlock,
  actions: DeliveryResourceBlock,
  refusal: DeliveryNarrativeBlock,
};

export function isDeliveryBlockKind(value: unknown): value is DeliveryBlockKind {
  return typeof value === "string" && DELIVERY_BLOCK_KINDS.includes(value as DeliveryBlockKind);
}

export function isAnalyticsV2BlockKind(value: unknown): value is AnalyticsV2BlockKind {
  return (
    typeof value === "string" && ANALYTICS_V2_BLOCK_KINDS.includes(value as AnalyticsV2BlockKind)
  );
}

export function resolveDeliveryBlockComponent(
  kind: unknown,
  schemaVersion: unknown = "answer-view-model.v1",
): Component {
  if (schemaVersion === "answer-view-model.v2" && !isAnalyticsV2BlockKind(kind)) {
    return UnknownDeliveryBlock;
  }
  return isDeliveryBlockKind(kind) ? BLOCK_REGISTRY[kind] : UnknownDeliveryBlock;
}
