# Message Structured Result v1

## Purpose

Conversation history must restore the same structured answer that was rendered
during the live SSE turn. Pinia remains a transient rendering store; the server
message record is the durable source after refresh.

## Contract

`MessageDTO` and `AppendMessageRequest` may carry `structured_result`:

```json
{
  "version": "message-structured-result.v1",
  "blocks": [
    {
      "kind": "table",
      "payload": {
        "type": "table",
        "columns": ["订单号", "订单状态"],
        "rows": [["RD3601803140042", "已完结"]],
        "table_name": "销售订单明细"
      }
    }
  ]
}
```

- `version` is fixed to `message-structured-result.v1`.
- `blocks` preserves display order and contains at most 16 blocks.
- `office_skill_run` is optional/nullable and uses the existing
  `OfficeSkillRunEventV1` contract from `managed_skills_v1.md`. Both history v1
  and v2 accept this same typed event; a restored task card fetches the current
  authorized run before exposing verified artifact downloads. This is a history
  projection of the existing SSE event, not a new event or an authorization grant.
- `kind` is a stable capability identifier, not a data-source or business-table
  name.
- `payload` is owned and validated by the renderer registered for that `kind`.
- Unknown block kinds must be retained by storage and ignored safely by clients
  that do not support them.
- Absence or `null` is the backward-compatible representation for legacy text-
  only messages.

The first supported block kind is `table`. Its payload is the canonical
`TableEvent` shape, including optional presentation metadata and the
citation-safe `source` projection. A missing source is serialized as `null` so
live SSE and history reload retain one stable table shape. Future chart,
report, or artifact blocks extend the block registry without changing the
message table schema.

## Persistence and ownership

- In disabled or shadow server-memory mode, the browser writes one final
  assistant snapshot after the complete response stream has been consumed.
- In primary server-memory mode, the server captures structured events and is
  the only message writer.
- A structured result is included in idempotency comparisons. Reusing an
  idempotency key with a different structured result is a conflict.
- Structured results never broaden authorization or data scope; they only
  persist the already-authorized answer presentation.
