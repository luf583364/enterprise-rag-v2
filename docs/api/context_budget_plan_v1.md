# ContextBudgetPlan v1

## 1. Purpose

`ContextBudgetPlanV1` is the versioned Query Routing artifact that describes
how much model context is available to a request before downstream execution
starts.

The first rollout is **Shadow-only**. It observes the current request and emits
numeric telemetry, but it does not:

- select or remove conversation messages;
- change retrieval depth, reranking, or evidence selection;
- rewrite prompts;
- clamp the live model output;
- alter the answer or SSE contract.

This boundary exists so the current implementation can later become a
LangGraph node without moving policy decisions into framework-specific state.

## 2. Ownership and extension point

- **Owning layer:** Query Routing
- **Stable capability ID:** `context_budget_compiler_v1`
- **Schema:** `context_budget_plan.v1`
- **Runtime mode:** Shadow observation
- **Feature flag:** `FF_V2_CONTEXT_BUDGET_COMPILER`
- **Current consumer:** QueryLog and the `context.budget.shadow` trace span
- **Future consumers:** Execution and Evidence may consume a later
  owner-approved version through typed inputs. They must not import the current
  compiler implementation directly.

The compiler is a pure function. The application adapter owns the feature-flag
guard and the chat service owns safe observability. This keeps the contract
independent of FastAPI, storage, SSE, and any future graph runtime.

## 3. Input

The compiler receives only the values needed to calculate a budget:

| Field | Meaning |
| --- | --- |
| `request_id` | Stable request identity |
| `workspace_trace_id` | Existing workspace routing trace, when available |
| `query_type` | Server-classified semantic query type |
| `query` | Used only for local token estimation; never copied to the output |
| `memory_tokens` | Tokens already selected by the existing memory path |
| `total_memory_turns` | Number of eligible memory turns before existing selection |
| `selected_memory_turns` | Number retained by the existing selector |
| `query_policy` | Existing query-type limits |
| `generation` | Existing output-token limits |
| `context` | Existing model-context and safety-margin limits |
| `working_memory` | Existing memory budget configuration |

The current compiler does not read a database, vector store, session store, or
retrieval result.

## 4. Output

`ContextBudgetPlanV1` is immutable and rejects unknown fields.

| Field | Meaning |
| --- | --- |
| `schema_version` | Always `context_budget_plan.v1` |
| `request_id` | Request identity |
| `workspace_trace_id` | Routing trace identity, if present |
| `query_type` | Server-classified query type |
| `estimator` | Token estimator version, currently `heuristic_v1` |
| `shadow` | Always `true` in v1 |
| `model_context_limit_tokens` | Configured model context limit |
| `output_reserve_tokens` | Reserved answer budget |
| `safety_margin_tokens` | Non-consumable safety margin |
| `available_input_tokens` | Context left for query, memory, and evidence |
| `query_tokens` | Estimated query tokens |
| `memory_tokens` | Tokens retained by the existing selector |
| `memory_budget_tokens` | Configured working-memory budget |
| `evidence_budget_tokens` | Observed remaining evidence budget |
| `configured_evidence_budget_tokens` | Evidence budget before observation-time clamping |
| `estimated_input_tokens` | Query plus already-selected memory |
| `selected_memory_turns` | Existing selected-turn count |
| `dropped_memory_turns` | Existing pre-selection minus selected-turn count |
| `overflow` | Whether query plus selected memory already exceeds available input |
| `reason_codes` | Stable machine-readable observations |

Raw queries, memory text, evidence text, prompts, credentials, authorization
details, and source metadata are forbidden in this contract and its trace
projection.

## 5. Deterministic calculation

The v1 calculation is:

```text
output_reserve =
  min(query_type.max_output_tokens, generation.hard_max_tokens)

available_input =
  max(0, model_context_limit - output_reserve - safety_margin)

estimated_input =
  estimated_query_tokens + existing_selected_memory_tokens

evidence_budget =
  min(configured_evidence_budget, max(0, available_input - estimated_input))
```

The compiler reports existing memory selection. It does not perform a second
selection.

## 6. Reason codes

| Code | Meaning |
| --- | --- |
| `CONTEXT_BUDGET_SHADOW` | Artifact was produced by the Shadow compiler |
| `MEMORY_SELECTION_DROPPED` | The existing selector retained fewer turns than were eligible |
| `INPUT_BUDGET_EXCEEDED` | Query plus selected memory exceeds available input |
| `EVIDENCE_BUDGET_CLAMPED` | Remaining input is below the configured evidence budget |

Reason codes are observations, not instructions to mutate the live request.

## 7. Failure semantics and rollback

- Authorization and data-control behavior is unchanged.
- When the flag is off, no plan or span is emitted and QueryLog fields retain
  backward-compatible defaults.
- A compiler/configuration failure emits an error trace span and is swallowed
  at the Shadow boundary. It cannot fail the chat request.
- Rollback is `FF_V2_CONTEXT_BUDGET_COMPILER=false` followed by an API restart.
- QueryLog schema v4 adds optional/defaulted context-budget fields. It does not
  change the chat response or SSE event schema.

## 8. LangGraph migration

A future graph may model this compiler as a deterministic node:

```text
QueryEnvelope -> ContextBudgetPlanV1 -> RoutePlan
```

The graph state should carry the versioned artifact, not the compiler's Python
object internals. Activation of memory trimming, retrieval budgeting, or
prompt assembly requires a new ADR, a versioned contract update, and adjacent
layer compatibility tests.
