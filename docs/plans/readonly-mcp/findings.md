# Findings

Existing KB listing requires knowledge.kb.read; governed document catalogs and ChangeJobs require knowledge.kb.manage and KB-scoped operations authorization. All chosen endpoints accept the existing deployment API-key compatibility seam. The local API uses port 5100. Use the governed catalog rather than legacy global file/job lookup. MCP SDK is not installed; optional dependency installation can add it without upgrading existing runtime packages.
