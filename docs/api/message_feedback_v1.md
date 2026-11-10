# Message Feedback V1

Owner approval: integrated execution plan §20.3, 2026-10-22 (“批准两项，按草案实施”).
This is an identity/quality control-plane capability, outside the five-layer runtime.
It does not execute tools, change evidence, publish knowledge or authorize training.

## HTTP and identity

`GET/PUT /api/sessions/{session_id}/messages/{message_id}/feedback`

Requires an active interactive session and existing `knowledge.query.execute` capability.
PUT also requires a trusted Origin. A deployment key is insufficient.
The server checks the session owner, message actor, server-authored complete assistant turn,
and the associated runtime QueryLog's actor/session. A client cannot supply a request ID,
question, answer, actor, arbitrary metadata or policy. Missing/unowned targets return the same 404.
Legacy messages without trustworthy request binding are ineligible.

On a successful primary-memory write, the chat SSE `done` event carries the saved
assistant `message_id`. Feedback controls use that ID immediately. History uses
the stored message ID, and older streams can still resolve it by request ID.

GET returns `{ "enabled": true, "feedback": null }` before a first write. PUT body:

```json
{
  "expected_revision": 0,
  "value": "dislike",
  "reason": "incorrect",
  "correction": "Optional correction, up to 1000 characters."
}
```

`value`: `like | dislike | withdrawn`. `reason`: nullable `incorrect | incomplete | outdated | citation | other`.
Only dislike accepts a reason/correction; other actions clear them. Unknown properties are rejected.
The response wrapper contains `enabled` and `feedback`; feedback contains only `feedback_id`, `revision`,
`value`, `reason`, `correction`, `updated_at`. No administrative BadCase detail is returned.
Responses use `Cache-Control: no-store`, `Vary: Cookie`.

## Persistence, races and review

Alembic `20261022_0058` adds one SQLite control-plane table with a unique `(actor_id, message_id)` key.
`BEGIN IMMEDIATE` serializes revision checking, quota checking, BadCase insertion and successful audit.
An identical payload returns the current record without a second mutation/audit/case, including a lost-response retry.
A changed payload must use the current revision, otherwise 409. Each successful mutation increments revision.

First dislike creates one existing pending BadCase from the server-owned user message. Metadata contains
only the source request and feedback IDs. Correction text stays solely in the feedback table and is projected
into the existing administrative BadCase view when read. Repeated dislike, withdrawal and later dislike
never duplicate the case. Withdrawal does not delete or reverse manual review, promotion or frozen evaluation.
The existing human review and train/eval isolation gates remain mandatory.

Each actor may make 10 successful writes in a rolling minute and 100 in a rolling day, counted in existing
durable account audit rows. Rejection is 429 with Retry-After; retries can still be rejected by the daily bound.
Success audit is atomic with the mutation, carries ownership verification and IDs, and contains no correction.
Target/revision/quota rejection records only actor, safe error code and ownership outcome. Audit failure returns 503.

## Retention and rollback

The read-only console at `/admin/answer-feedback` uses
`GET /api/observability/answer-feedback` with the existing feedback and observability
switches and interactive `system.badcase.manage` permission. The `days` window
(default 7, maximum 90) uses the current rating's last update time. Counts include
one current like/dislike per actor/message. Withdrawals are visible only with
`value=withdrawn`. The list supports `offset` and `limit`; totals and unexpired
reason counts cover the full window. Raw question previews additionally require
`system.audit.read`; opening the original answer uses the existing protected
request-detail endpoint. No feedback or conversation text is duplicated.

Unfiled feedback has a 30-day text deadline; feedback attached to a pending case has a 90-day deadline after
the last write. Read projection hides expired reason/correction immediately; the existing 60-second retention
worker physically clears them. No revision/state is changed by cleanup. Minimal identity/action/time audit
and BadCase review history remain under their existing policies. Already-reviewed material follows BadCase policy.

`FF_V2_MESSAGE_FEEDBACK_V1`: code/example default false; current local `.env` and local YAML true.
Prerequisites: existing chat API/session memory, migrated identity/message/BadCase store and runtime request log.
API reload is required after migration/config changes. Disabled GET returns `{enabled:false,feedback:null}`;
PUT is disabled. Frontend then explicitly uses its original page-only marker. Cleanup continues when disabled.
No new memory store, task scheduler, permission or SSE event is introduced.

Rollback is flag-off plus API reload, retaining the table and all audit/history. Migration downgrade is allowed
only when the new table is empty; it refuses to delete existing feedback. Do not restore an old database over
new account revocations. Use the existing backed-up migration entry point before a coordinated service reload.

Frontend consumers: `AnswerFooter`, `MessageBubble`, chat/dialogue history adapters, existing BadCases page.
Contracts: `domain/observability/message_feedback.py` and `packages/shared-types/src/message-feedback.ts`.
Verification: `test_message_feedback_v1.py`, `test_feedback_diagnostic_config.py`,
`AnswerFooter.feedback.test.ts`, and current real HTTP/browser evidence in the integrated execution plan §20.
