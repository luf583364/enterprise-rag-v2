# Message Structured Result v2

## Purpose

`message-structured-result.v2` is the persisted chat-message projection for a
final governed `AnswerViewModelV1` or `AnswerViewModelV2`. The live SSE path and history hydration path
must consume the same model; neither the server nor the frontend may reconstruct
tables, citations, metrics, or other blocks from Markdown after refresh.

## Contract

```text
MessageStructuredResultV2
  version = "message-structured-result.v2"
  answer_view_model: AnswerViewModelV1 | AnswerViewModelV2
  attachment_analysis_request?: { message: string, attachment_refs: string[] } | null
  office_skill_run?: OfficeSkillRunEventV1 | null
  agent_files?: AgentFilesEvent | null
  execution_progress?: ExecutionTaskProgressV2 | null
  shipment_followup?: string | null
```

The view's `schema_version` selects the
[V1](answer_view_model_v1.md) or [V2](answer_view_model_v2.md) contract. Older
stored messages can omit optional fields. The HTTP history response may
serialize absent optional fields as null.

The optional `shipment_followup` field is defined by the
[attachment/shipment decision](../decisions/2026-11-07-order-shipment-detail-and-resume.md).
With the mixed-request flag enabled, the view belongs to the independently
verified attachment summary. The sibling field contains the governed shipment
result or its missing-condition/access notice. Clients render it after the
summary and include it when copying. A missing shipment result keeps the whole
request limited. Existing records omit this field.

## Write and read rules

1. When an authoritative `answer_view` exists, the server writes V2 once with
   the assistant message.
2. The server-memory path remains the primary writer. The compatibility client
   writer may only run when server memory is not primary.
3. A repeated publication with the same `content_hash` is idempotent.
4. A second publication for the same request with a different `content_hash`
   is a contract conflict and fails closed.
5. V1 table results remain readable through the existing V1 adapter.
6. A V1 record is never guessed into a V2 view model from free-form text.

## Live SSE ordering

When `FF_V2_DELIVERY_VIEW_SSE_V1=true`, the final ordering is:

```text
start
  -> context?
  -> route
  -> retrieval?
  -> (answer_delta* | table)
  -> citations?
  -> warning*
  -> answer_view?
  -> done
```

`answer_view` is the authoritative structured result. The preceding text,
table, and citation events remain as compatibility output for old clients.
Clients that understand V2 render `answer_view` and suppress duplicate legacy
table/citation rendering.

If Delivery was attempted but no closed view could be produced, the stream
emits `warning(code="delivery_view_unavailable")` and retains the complete
legacy answer. Composite requests are not allowed to publish one partial
sub-result as the final view, except the explicitly scoped attachment/shipment
profile above, which preserves both requirements through the sibling field and
the request's progress/pending-task state.

That profile uses the existing warning codes `MIXED_TASK_ORDER_REQUIRED` and
`MIXED_TASK_SHIPMENT_UNDELIVERED` for safe notices, or
`route(reason="mixed_shipment_result")` followed by verified answer deltas
for a same-turn shipment result. History stores the explicit sibling field,
without inferring the split from text.

## Hydration equivalence

The following paths must produce equivalent frontend state and DOM:

```text
live answer_view SSE
  == persisted message-structured-result.v2
  == session-history hydration
```

History hydration does not run Delivery again and does not parse Markdown.

## Rollout and rollback

- Flag: `FF_V2_DELIVERY_VIEW_SSE_V1`
- Safe default: `false`
- Required dependency: `FF_V2_DELIVERY_VIEW_MODEL_V1=true`
- Transitive D3 dependencies: Analysis Shadow v1, Analysis Directive v1, and
  Observability
- Activation: update the complete local/runtime configuration set and restart
  the API
- Rollback: set the flag to `false` and restart the API

Rollback removes `answer_view` publication and V2 writes while preserving the
legacy text/table/citation SSE contract, authorization controls, evidence
verification, query logs, and existing persisted V1/V2 history reads.

