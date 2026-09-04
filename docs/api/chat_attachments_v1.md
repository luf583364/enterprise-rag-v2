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
