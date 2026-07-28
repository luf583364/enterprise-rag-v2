import type { Component } from "vue";

import DeliveryChartBlock from "./DeliveryChartBlock.vue";
import DeliveryCitationBlock from "./DeliveryCitationBlock.vue";
import DeliveryMetricGridBlock from "./DeliveryMetricGridBlock.vue";
import DeliveryNarrativeBlock from "./DeliveryNarrativeBlock.vue";
import DeliveryResourceBlock from "./DeliveryResourceBlock.vue";
import DeliveryTableBlock from "./DeliveryTableBlock.vue";
import UnknownDeliveryBlock from "./UnknownDeliveryBlock.vue";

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

export type DeliveryBlockKind = (typeof DELIVERY_BLOCK_KINDS)[number];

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

export function resolveDeliveryBlockComponent(kind: unknown): Component {
  return isDeliveryBlockKind(kind) ? BLOCK_REGISTRY[kind] : UnknownDeliveryBlock;
}
