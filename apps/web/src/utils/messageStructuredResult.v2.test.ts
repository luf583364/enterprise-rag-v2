import { describe, expect, it } from "vitest";
import type { AnswerViewModelV2 } from "@shared/answer-view-model";
import {
  answerViewFromStructuredResult,
  structuredResultFromMessage,
  supervisorProjectionsFromStructuredResult,
} from "./messageStructuredResult";
import type { SupervisorTaskPlanProjectionV1, SupervisorTaskStateProjectionV1 } from "@shared/events";

describe("message structured result AnswerViewModelV2", () => {
  it("round-trips the version and authoritative Decimal string unchanged", () => {
    const view = answerViewV2();

    const stored = structuredResultFromMessage({ answerView: view });
    const restored = answerViewFromStructuredResult(stored);

    expect(stored?.version).toBe("message-structured-result.v2");
    expect(restored?.schema_version).toBe("answer-view-model.v2");
    if (restored?.schema_version !== "answer-view-model.v2") {
      throw new Error("expected AnswerViewModelV2");
    }
    const block = restored.blocks[0];
    if (block.kind !== "metric_grid") throw new Error("expected metric grid");
    expect(block.items[0].value).toBe("14204779443.75");
    expect(typeof block.items[0].value).toBe("string");
  });

  it("round-trips Supervisor plan and state when history has no progress snapshot", () => {
    const plan: SupervisorTaskPlanProjectionV1 = {
      schema_version: "supervisor-task-plan-projection.v1",
      plan_hash: "b".repeat(64),
      plan_revision: 1,
      goals: [{
        schema_version: "supervisor-goal-projection.v1",
        ordinal: 1,
        goal_id: "goal-1",
        requirement_id: "requirement-1",
        goal_type: "business.customer_orders",
        depends_on_goal_ids: [],
      }],
    };
    const state: SupervisorTaskStateProjectionV1 = {
      schema_version: "supervisor-task-state-projection.v1",
      request_id: "request-1",
      agent_run_id: "run-1",
      attempt: 1,
      plan_hash: plan.plan_hash,
      plan_revision: 1,
      goals: [{
        schema_version: "supervisor-goal-state-projection.v1",
        ordinal: 1,
        goal_id: "goal-1",
        requirement_id: "requirement-1",
        goal_type: "business.customer_orders",
        depends_on_goal_ids: [],
        status: "completed",
        result_hash: "c".repeat(64),
      }],
      evidence_status: "completed",
      analysis_status: "completed",
      delivery_status: "completed",
      answer_view_hash: "d".repeat(64),
      content_hash: "e".repeat(64),
    };

    const stored = structuredResultFromMessage({ supervisorPlan: plan, supervisorState: state });
    expect(supervisorProjectionsFromStructuredResult(stored)).toEqual({
      supervisorPlan: plan,
      supervisorState: state,
    });
    expect(supervisorProjectionsFromStructuredResult(stored, "other-request")).toEqual({});
    expect(supervisorProjectionsFromStructuredResult({
      version: "message-structured-result.v1", blocks: [],
      execution_progress: {
        schema_version: "execution-task-progress.v2", request_id: state.request_id, agent_run_id: state.agent_run_id,
        plan_revision: 1, sequence: 1, phase: "execution", status: "completed", nodes: [],
      },
      supervisor_state: { ...state, goals: null as unknown as typeof state.goals },
    })).toEqual({});
  });
});

function answerViewV2(): AnswerViewModelV2 {
  return {
    schema_version: "answer-view-model.v2",
    view_model_id: "answer-view-1",
    revision: 1,
    delivery_plan_ref: {
      schema_version: "versioned-artifact-ref.v1",
      artifact_id: "delivery-plan-1",
      artifact_schema_version: "delivery-plan.v2",
      revision: 1,
      artifact_hash: "b".repeat(64),
    },
    request_id: "request-1",
    trace_id: "request-1",
    status: "ready",
    locale: "zh-CN",
    timezone: "Asia/Shanghai",
    blocks: [
      {
        block_id: "metric-grid-1",
        kind: "metric_grid",
        order: 1,
        binding: {
          claim_ids: [],
          data_view_ids: [],
          comparison_matrix_ids: [],
          calculation_ids: ["calculation-1"],
          limitation_ids: [],
          evidence_ids: ["evidence-1"],
        },
        citation_ids: ["citation-1"],
        visibility: "primary",
        items: [
          {
            metric_id: "sales_amount_total",
            label: "sales_amount_total",
            value_type: "decimal",
            value: "14204779443.75",
            formatted_value: "14204779443.75",
            trend: "unknown",
            calculation_id: "calculation-1",
            evidence_ids: ["evidence-1"],
          },
        ],
      },
    ],
    citations: [
      {
        schema_version: "evidence-safe-citation.v2",
        citation_id: "citation-1",
        evidence_id: "evidence-1",
        source_type: "analytics",
        source_label_key: "sales_order_analytics",
      },
    ],
    artifacts: [],
    capabilities: [],
    reason_codes: ["ANALYTICS_VERIFIED"],
    created_at: "2026-08-24T00:00:00Z",
    content_hash: "a".repeat(64),
  };
}
