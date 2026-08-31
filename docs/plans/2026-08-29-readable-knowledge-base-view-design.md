# Readable knowledge-base resource view design

## Problem

The current knowledge page treats the absence of management authority as the absence of knowledge usage authority. A viewer can hold `knowledge.kb.read` and `knowledge.query.execute`, and may receive QUERY Grants through a user, department, or organization subject, while the browser still renders an empty management-denied page.

## Chosen design

The page has two independent modes. Management mode requires `knowledge.kb.manage` and continues to use management APIs. Read mode requires `knowledge.kb.read` and consumes a dedicated, safe projection of the current session's effective resources. The server obtains the user's KB IDs from the authoritative V2 Resource Authorization store, validates the authorization revision/capability, and intersects those IDs with active Release snapshots. It returns only KB identity, display name, grant source summary, active release identity/time, and published document count.

Read mode never exposes candidate content, ingestion tasks, failed files, draft profiles, retained historical releases, vector details, raw paths, or management controls. It also does not change chat routing: Query Routing continues to select among authorized resources automatically.

## Failure behavior

- Missing `knowledge.kb.read`: 403 and no resource metadata.
- Authorization store or capability resolution unavailable/mismatched: fail closed with a typed 503.
- No effective QUERY Grants: 200 with an empty list and a user-facing application message.
- Granted KB without a valid active Release: omitted from readable resources and reported only as an aggregate unavailable count, without leaking candidate state.
- Flag disabled: endpoint returns the existing feature-disabled response; frontend retains the current safe management-disabled behavior.

## Alternatives rejected

1. Unhide the existing management page for viewers: rejected because it calls `/api/admin/*` and carries candidate/task state.
2. Filter by role or department in the browser: rejected because Resource Grants are server-owned and may include user, department, or organization sources.
3. Return every granted KB regardless of Release state: rejected because read permission covers published, active content—not draft or failed lifecycle state.

## Acceptance criteria

- Viewer + active QUERY Grant sees that KB and its published document count.
- Viewer without grants sees a truthful empty state.
- Viewer never calls admin endpoints and cannot mutate via direct requests.
- Admin management capability does not grant query scope by itself.
- Authorization failure never falls back to ownership, shared KBs, or all KBs.
