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

## Chat consumption

`POST /api/chat` accepts `attachment_refs: string[]`. The legacy ingress
adapter carries the references through the untrusted QueryEnvelope boundary.
The server then validates every reference against the authenticated actor and
conversation, consumes it as temporary chat context rather than as a KB scope
grant, and gives the bounded extracted text to the existing model analysis
chain.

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
knowledge-base documents or indexed assets. Automatic expiry/cleanup is not
part of v1 and must be added before treating the store as a long-lived upload
archive.
