# ChatAttachmentJob v1

Status: implemented on 2026-09-08 behind `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS`.

This contract exposes bounded background processing for actor/session-owned temporary chat
attachments. It changes upload transport only. The resulting `attachment_ref` keeps the existing
chat attachment ownership, analysis, citation, and lifecycle rules.

## Endpoints

- `GET /api/chat/attachments/capability?session_id=...` returns `sync_v1` or `async_job_v1` after
  authentication and owned-session validation.
- `POST /api/chat/attachments/jobs` accepts multipart `session_id`,
  `client_correlation_id`, and `file`; it returns HTTP 202 with `ChatAttachmentJobV1`.
- `GET /api/chat/attachments/jobs/{job_id}?session_id=...` reads status only.
- `DELETE /api/chat/attachments/jobs/{job_id}?session_id=...` requests cancellation and returns
  the resulting job state.
- `POST /api/chat/attachments` remains the synchronous compatibility endpoint and still returns
  HTTP 201 only after the attachment is ready.

All job routes require the existing chat and attachment flags. The create/read/cancel boundaries
derive the actor from authentication and validate both actor and session. A foreign job is
indistinguishable from a missing job.

## Response

```json
{
  "schema_version": "chat-attachment-job.v1",
  "job_id": "attjob_...",
  "session_id": "...",
  "status": "processing",
  "stage": "parsing",
  "progress": 60,
  "attachment_ref": null,
  "error_code": null,
  "created_at": "2026-09-08T00:00:00Z",
  "updated_at": "2026-09-08T00:00:01Z",
  "expires_at": "2026-09-09T00:00:00Z"
}
```

`status` is `queued`, `processing`, `ready`, or `failed`. The only valid stage/progress sequence is:

| Status | Stage | Progress |
|---|---|---:|
| `queued` | `queued` | 0 |
| `processing` | `validating` | 20 |
| `processing` | `parsing` | 60 |
| `processing` | `persisting` | 90 |
| `ready` | `ready` | 100 |

A failed transition uses stage `failed` and retains the last completed progress value. Only a
ready job exposes `attachment_ref`; only a failed job exposes `error_code`. Terminal jobs cannot
return to processing.

## Idempotency and lifecycle

`client_correlation_id` is unique within `(actor_id, session_id)`. Repeating the same ID with the
same file name, content type, size, and SHA-256 returns the existing job without scheduling a
second worker. Reusing it with different content returns HTTP 409.

The processing deadline is 120 seconds. A queued job past its deadline becomes
`ATTACHMENT_JOB_TIMED_OUT`; a processing job with an expired worker lease becomes
`ATTACHMENT_JOB_INTERRUPTED`. Recovery only changes expired rows, so one process cannot invalidate
another process's active lease. Job status and audit events are retained for 24 hours. Original
bytes are never stored in the job tables.

Expected attachment validation and parsing codes may be projected to `error_code`. Unexpected
exceptions collapse to `ATTACHMENT_JOB_FAILED`. Cancellation uses `ATTACHMENT_JOB_CANCELLED`.
Internal exception messages and stack traces are not part of the contract.

If attachment persistence succeeds but the ready transition loses a cancellation/revision race,
the coordinator deletes that newly stored attachment before returning. A failed job therefore
never exposes a usable reference.

## Flag and rollback

`FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS` requires `FF_V2_CHAT_ATTACHMENTS_V1=true` and SQLite at Alembic
revision `20260908_0036`. It defaults to false in safe examples and is true in the local
verification configuration. Configuration changes require an API restart.

Turning the flag off makes the capability endpoint return `sync_v1`; the web client then uses the
existing synchronous endpoint. Existing ready attachments remain valid. The job tables stay in
place during runtime rollback.
