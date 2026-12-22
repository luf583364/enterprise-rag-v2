# Readable Knowledge Base Catalog v1

## Purpose

`GET /api/knowledge-bases/accessible` is the current interactive session's
read-only knowledge-base catalog. It explains which published knowledge spaces
may participate in ordinary knowledge queries without exposing the management
console or allowing the client to choose an authorization scope.

The endpoint is guarded by `FF_V2_KNOWLEDGE_BASE_READ_VIEW` and requires:

- an active authenticated session;
- formal `knowledge.kb.read` and `knowledge.query.execute` capabilities;
- an effective V2 `KNOWLEDGE_BASE/QUERY` Resource Grant; and
- a valid ready Active Release for the granted knowledge base.

These conditions are intersected. Resource ownership, platform-management
status, a KB name, and a client-supplied identifier do not create query scope.

When `FF_V2_PLATFORM_MANAGER_ALL_PUBLISHED_KB_READ=true`, an actor that also
has `system.platform.manage` receives a read-only **published catalog** rather
than the ordinary grant projection. It still requires the same active session
and formal knowledge read/query capabilities. The catalog contains only active
`release_v1` knowledge bases with a valid ready Active Release, and it exposes
no management controls. This exception is only for directory visibility:
ordinary chat retrieval and every `ScopeGrant` continue to use the normal
resource authorization boundary.

## Response

The response schema is `readable-knowledge-base-catalog.v1`:

```json
{
  "schema_version": "readable-knowledge-base-catalog.v1",
  "authorization_revision": 7,
  "evaluated_at": "2026-08-29T09:00:00Z",
  "authorization_revalidate_at": null,
  "catalog_visibility": "granted",
  "knowledge_bases": [
    {
      "kb_id": "quality-kb",
      "name": "质量知识库",
      "description": "已发布的质量标准。",
      "business_domains": ["质量管理"],
      "entity_types": ["检验标准"],
      "active_release_id": "release-7",
      "release_ready_at": "2026-08-29T08:00:00Z",
      "published_document_count": 12,
      "grant_sources": ["organization"]
    }
  ],
  "unavailable_count": 0
}
```

`grant_sources` is deliberately reduced to `organization`, `department`, or
`direct_user`.
Grant IDs, subject IDs, membership IDs, audit reasons, and internal policy data
are not answer-facing fields.

`catalog_visibility` is `granted` for the standard Query Grant projection or
`platform_manager` for the enabled read-only platform-manager catalog. In the
latter case `grant_sources` is always empty and must not be interpreted as an
implicit query authorization.

The catalog must not contain owners, collection names, raw file paths,
candidate content versions, drafts, task history, inactive Releases, or any
management action.

## Failure semantics

- Missing session or formal read capability: `401`/`403` through the standard
  identity dependencies.
- Missing `knowledge.query.execute`: `403`.
- No effective QUERY Grant: `200` with an empty `knowledge_bases` list.
- A granted KB without a usable Active Release: omit it and increment
  `unavailable_count`.
- Both catalog views count enabled documents in the active release after
  excluding archived, emergency-disabled and subsequently disabled documents.
  Omit a KB with no readable documents. Keep the immutable release binding
  and disclose no excluded IDs or deletion details. Explicit document grants
  retain their separate per-document checks. Restoring a file never grants
  access to an unpublished revision.
- Authorization revision mismatch, store failure, Release lineage mismatch, or
  integrity failure: fail closed with `503`; never fall back to a global,
  owner/shared, management, or demonstration list.
- Disabled feature flag: `503 feature disabled` through the standard flag gate.

## Frontend rules

The read-only surface calls only this endpoint. It must not call `/api/admin/*`
or management file/Release endpoints. “进入智能对话” sends no authoritative KB
selection; Query Routing selects only within the server-authorized scope.

Management operations separately require their formal management capability
and resource scope. Exact resource ownership cannot replace
`knowledge.kb.manage` or `knowledge.release.*`.
