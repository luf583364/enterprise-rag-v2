# Progress

2026-10-12: Scope agreed through user request. Read-only API attachment selected; no runtime layer contract or SSE changes. Implementation and live verification pending.

Implementation, flags and mirrors completed. SDK v1.26.0 installed without upgrading existing packages. Codex registered using an absolute launcher path; no credential stored in client config. Four tool allowlist, startup timeout20s, tool timeout40s.

38 MCP tests passed, including explicit protocol cancellation, total HTTP timeout and real API authentication through ASGI. Final combined focused suite:127 passed; frontend:131 files/827 tests passed; affected release-snapshot evaluation:10 passed. Real STDIO and native Codex tools all succeeded:7 KBs, two sampled catalogs9/15 documents, jobs1/0 and one individual succeeded job. Metadata API order preserved, not relabeled as latest-first.

Initial backend full run hit the host's existing system temporary-directory PermissionError. A fresh explicit repository basetemp fixes it; the full suite is now split into four disjoint file groups for completion. Other concurrent goal-routing edits and an availability-audit report were observed and left unchanged.

Final handoff: dedicated MCP38 and the three configuration modules60 combined checks passed on fresh imports; Ruff check/format and pip check passed. Full group0 completed1515 tests with0 failures/3 skips; group1 completed1450 with2 configuration-sync failures; group3 completed1930 with1 configuration-sync failure/1 skip. Their assertions show concurrently added KNOWLEDGE_UNDATED_CONTENT_V1 / KNOWLEDGE_CONTENT_TOPIC_MATCH_V1 entries in the templates while each long-running worker still held its older imported FeatureFlags class. These three configuration modules passed after fresh imports. Group2 did not save a final result after the chat resumed; therefore the backend-wide gate is explicitly NOT claimed green. No business-code edits, merge, phase advance, write operations or traffic cutover were performed for this task.

User follow-up asks how to let Codex operate the system. Recommend next bounded write tools over existing APIs (upload, rename, enable/disable, reprocess), idempotency and status polling, then publish-readiness/controlled publication. Raw ChangeJob retry currently needs worker/lease/fencing semantics; do not fabricate them for an interactive MCP operation. Implementation of write tools is not part of the approved read-only work.
