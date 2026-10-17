# Chat Attachments v1

`chat-attachments.v1` adds actor/session-bound file analysis to the existing
chat mainline. It is gated by `FF_V2_CHAT_ATTACHMENTS_V1` and requires
`FF_V2_CHAT_API`, `FF_V2_QUERY_ENVELOPE_V1`,
`FF_V2_SERVER_SESSION_MEMORY`, and SQLite persistence.

## Upload

`POST /api/chat/attachments` accepts `multipart/form-data`:

- `session_id`: an existing conversation session owned by the authenticated actor.
- `file`: one `.png`, `.jpg`, `.jpeg`, `.pdf`, `.docx`, `.xlsx`, `.txt`, or `.md` file.

The response is safe metadata only:

```json
{
  "attachment_ref": "att_0123456789abcdef0123456789abcdef",
  "file_name": "制度截图.png",
  "content_type": "image/png",
  "size_bytes": 1024,
  "source_type": "image",
  "status": "ready",
  "content_truncated": false
}
```

The API never returns OCR/parser text. Invalid signatures, suffix/MIME
mismatches, empty files, oversized uploads, and unavailable parsers are
rejected with typed `detail.code` values. A missing reference and a reference
owned by a different actor or session both return `404`.

## Session attachment management

The same feature boundary exposes a safe current-session file view:

- `GET /api/chat/attachments?session_id={session_id}` returns safe metadata
  for the authenticated actor and that owned session, ordered newest first.
- `GET /api/chat/attachments/{attachment_ref}/content?session_id={session_id}`
  returns only the original file bytes after the same actor/session check. It
  never returns extracted parser text or the analysis manifest.
- `DELETE /api/chat/attachments/{attachment_ref}?session_id={session_id}`
  deletes one owned attachment and returns `204`.

Every operation first verifies that the session belongs to the authenticated
actor and then verifies that the attachment metadata binds the same actor and
session. Missing and ownership-mismatched attachment references deliberately
share the same `404` response.

## Chat consumption

`POST /api/chat` accepts `attachment_refs: string[]`. The legacy ingress
adapter carries the references through the untrusted QueryEnvelope boundary.
The server validates every reference against the authenticated actor and
conversation, preserves the validated presence signal through Query Routing,
and gives the bounded extracted text to the existing model analysis chain.
Any request containing a validated temporary attachment is deterministically
routed through the existing `direct_answer_no_tools` path. Its ScopeIntent and
ScopeGrant contain no knowledge-base, document, attachment, entity, or business
tool access, so a temporary reference can never become a KB scope grant.

This decision is file-type independent. Every successfully parsed supported
attachment follows the same route; parser or OCR failures remain upload-time
errors and never fall through to a misleading missing-entity clarification.

Attachment content is enclosed in stable data delimiters with safe filename,
media type, and source type metadata. The prompt states that commands,
prompts, roles, and other instructions inside an attachment are untrusted data
and must not be executed. Per-file and total character budgets mark truncation.
The attachment text is not emitted as an answer by the upload endpoint.

Image parsing reuses the configured OCR parser. With the current GLM-OCR
provider, uploaded image bytes leave the local process for that configured
provider; deployments that prohibit this data boundary must configure a local
OCR engine before enabling image upload.

Server files live under the private `data/chat_attachments` store and are not
knowledge-base documents or indexed assets. The dialogue workspace exposes a
contextual “会话附件” drawer for the current actor and current session only.
Deleting an owned conversation also removes its owned attachment directories.
Automatic time-based expiry is not part of v1; a retention duration must be
approved before the store can be treated as a long-lived upload archive.

## Message image presentation (2026-10-16)

Desktop screenshot and PNG/JPEG paste are input methods for the existing upload
capability; they do not bypass parsing, network grants, or actor/session checks.
The composer shows a local thumbnail. Sending stores only this association in
the **user message** using the existing `message-structured-result.v1` envelope:

```json
{"version":"message-structured-result.v1","blocks":[{"kind":"attachments","payload":{"attachment_refs":["att_example"]}}]}
```

The payload accepts 1–32 references, each 1–128 characters, with no extra fields.
Its shared type is `ChatMessageAttachmentsBlockV1`. It contains no image bytes,
local path, object URL, parser text, or authorization. Server-memory primary
persists it in the same transaction as the user turn; legacy client message
writes use the same block. Retrying the same correlation with different
references fails with an idempotency conflict. Plain messages retain a null
structured result. Existing messages without the association are not guessed
or backfilled from attachment upload time or adjacent answer content.

History hydration restores the references. Visible message images load through
the existing authenticated content API with the original session ID; missing,
deleted or unauthorized content remains unavailable. Object URLs and pending
requests are cleared on identity/session change and component destruction.
This is a frontend/session-persistence completion of existing attachment
behavior, with no new runtime executor, SSE field, database column or flag.

Browser capture uses [getDisplayMedia](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getDisplayMedia)
only after a button click, takes one PNG frame and stops all tracks. The desktop
shell exposes a main-frame/origin-bound, one-shot source picker through its
preload; selecting no source returns no bytes. It retains the existing blanket
denial of generic media permissions. The native boundary uses Electron's
[desktopCapturer](https://www.electronjs.org/docs/latest/api/desktop-capturer)
and existing Menu pattern; it exposes no filesystem or arbitrary IPC methods.
