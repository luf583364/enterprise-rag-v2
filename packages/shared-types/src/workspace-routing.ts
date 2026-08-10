import type { ResourceScopeMode } from "./chat";

export type RoutingPreference = "auto" | "knowledge" | "analytics";
export type WorkspaceRoute = "knowledge" | "analytics" | "hybrid" | "clarify";
export type WorkspaceDecisionSource = "manual" | "rule" | "llm_fallback" | "clarify";

export interface HybridTask {
  task_id: string;
  engine: "analytics" | "knowledge";
  input_source: "original_query" | "bound_entity";
  depends_on: string[];
}

export interface HybridExecutionPlan {
  tasks: HybridTask[];
  merge_policy: "data_facts_then_knowledge_evidence";
  failure_policy: "preserve_deterministic_results";
}

export interface WorkspaceRouteDecision {
  route: WorkspaceRoute;
  decision_source: WorkspaceDecisionSource;
  confidence: number;
  reason_codes: string[];
  fallback_used: boolean;
  rule_version: string;
  hybrid_plan: HybridExecutionPlan | null;
}

export interface WorkspaceRouteRequest {
  message: string;
  session_id?: string;
  routing_preference?: RoutingPreference;
  kb_id?: string | null;
  resource_scope_mode?: ResourceScopeMode;
  resource_ids?: string[];
  history?: Array<{ role: string; content: string }>;
}

export interface WorkspaceRouteResponse {
  trace_id: string;
  decision: WorkspaceRouteDecision;
}
