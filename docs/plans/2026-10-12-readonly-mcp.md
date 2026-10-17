# Read-only MCP implementation plan

**Goal:** Codex can inspect knowledge bases, governed document catalogs and change-job status through existing authenticated GET APIs.

**Architecture:** A local STDIO adapter outside the five-layer runtime uses the official Python MCP SDK. It calls only fixed loopback API paths with the existing deployment API-key compatibility credential; API-owned capability and KB authorization remain authoritative. No query orchestration, storage or indexing is added.

**Tech stack:** Python, MCP SDK v1, HTTPX, existing Pydantic contracts.

## Tasks

1. Add an optional `mcp` dependency group and `FF_V2_MCP_READONLY_V1` default-off flag, local-on `.env` and YAML intent, safe templates and Chinese rollback comments.
2. Add four tools: `list_knowledge_bases`, `list_documents`, `list_ingestion_jobs`, `get_ingestion_status`. Validate IDs, response contracts and KB/job correspondence; enforce bounded timeout, no redirect/proxy, no retries or credential-bearing errors. Use existing document/change-job contracts.
3. Test actual MCP discovery/calls against fake HTTP, flag-off and prerequisite failures, authorization errors, timeout, malformed responses and KB isolation. Run affected API regressions and review gates.
4. Install optional dependencies locally, register the exact absolute launcher with Codex, and smoke-test the real local API using the MCP client. Record actual connectivity and limitations without exposing private data.
5. Document tool contracts, control-plane attachment, prerequisites, restart and rollback in an ADR, API guide and operating guide.

## Decisions

- STDIO uses the local trusted user's process, needs no new public endpoint or server lifecycle.
- Reuse `/api/knowledge-bases` and `/api/admin/knowledge-base-operations/{kb/.../documents,jobs...}`. Do not expose global unscoped legacy document endpoints.
- ChangeJobs are not legacy parser progress percentages; a succeeded job creates a candidate version. Publication status remains the document catalog's active/pending_activation value.
- Existing API_KEY remains an administrative credential. This adapter exposes reads only; it is not a new server-side read-only credential or authentication system.
