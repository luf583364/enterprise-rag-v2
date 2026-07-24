# Structured message persistence design

## Problem

The live chat path stores `TableEvent` in Pinia, while durable conversation
messages store only text, citations, and request ID. After refresh, hydration
therefore reconstructs the text and citations but cannot reconstruct the table.

## Decision

Persist a versioned `structured_result` envelope on each message. The envelope
contains ordered, typed blocks. `table` is the first supported block, but the
database and session DTO are intentionally not table-specific.

This keeps three responsibilities separate:

1. SSE events deliver live incremental state.
2. Pinia renders the current state.
3. The session message store persists the final snapshot used for hydration.

A nullable JSON column is used so old messages remain readable. Existing
messages are not inferred from answer text. New shadow/legacy messages persist
the final table after the full stream, and primary server-memory messages
capture the same table event before completing the turn.

## Rejected alternatives

- A dedicated `table_json` column hardcodes one capability into message storage.
- Markdown conversion loses the interactive table contract and presentation
  metadata.
- Browser local storage is not an authoritative, cross-device history store.

## Verification

- Migration upgrade/downgrade tests cover the nullable JSON column.
- Store tests cover structured-result round trips and idempotency conflicts.
- Frontend tests cover final assistant persistence and refresh hydration.
- Primary-memory tests prove the server-only writer persists the same block.
- Legacy messages with `structured_result = null` remain text-compatible.
