# Citation refresh persistence design

## Problem

Knowledge answers receive the canonical `CitationItem[]` through the SSE
`citations` event and render citation pills during the live turn. The browser
currently starts the best-effort assistant-message write from the `done` event
handler. In the affected runtime, the stored `chat_messages.citations_json` is
`null`, so a later history hydration has no citation data to render.

This is a persistence defect, not a presentation defect. Reconstructing
citations from `[1]` markers in answer text is explicitly out of scope because
it would create a second citation mapping and violate the repository's citation
single-source rule.

## Chosen boundary

For legacy and shadow session-memory modes, persist the assistant message only
after `streamChat()` has consumed the complete response body. Capture an
immutable final snapshot containing content, request ID, and `CitationItem[]`.
The `done` event remains responsible for finalizing the UI state, but no longer
starts a detached database write from inside the event callback.

Primary server-memory mode remains unchanged: the server is the single writer
and the browser must not append either side of the turn.

## Alternatives rejected

- Parse citation markers from answer text after refresh: loses source metadata
  and creates a conflicting mapping.
- Store citation pills only in browser storage: does not survive another
  browser/device and is not the authoritative conversation record.
- Add a citation-specific update endpoint: introduces an avoidable second
  message write and an intermediate incomplete record.

## Acceptance criteria

1. A non-empty SSE citation array is included unchanged in the assistant append
   request after stream completion.
2. Rehydrating the stored `MessageDTO` restores the same citation pills.
3. Primary mode performs no browser message writes.
4. Empty-citation answers remain compatible and are stored as an empty array.
5. No SSE or DTO contract changes are introduced.
