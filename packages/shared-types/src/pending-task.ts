// Mirror domain/query_routing/pending_task.py. Metadata is not a continuation credential.
export interface PendingTaskSummaryV1 {
  pending_route_state_id: string;
  revision: string;
  goals: { ordinal: number; goal_type: string; missing_requirements: string[] }[];
  question: string;
  expires_at: string;
  attempt: number;
  max_attempts: number;
}

export interface PendingTaskViewV1 {
  schema_version: "pending-task-view.v1";
  enabled: boolean;
  status: "none" | "awaiting_input" | "unavailable";
  task: PendingTaskSummaryV1 | null;
}

export interface RecoverPendingTaskRequestV1 {
  pending_route_state_id: string;
  expected_revision: string;
}
