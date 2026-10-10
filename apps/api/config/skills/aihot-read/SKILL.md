---
name: aihot-read
description: Read latest AI news, search a public topic, or list current hotspots from an owner-approved AIHOT service.
compatibility: enterprise-rag-v2 reviewed E0 adapter aihot-read.v1; a deployed and authorized service is required.
metadata:
  upstream-repository: https://github.com/KKKKhazix/AIHOT
  upstream-commit: 6e67a9d9e8d87b95b8118a8a0b328a9bebd2bb48
  wrapper-origin: enterprise-rag-v2
---

# AIHOT read wrapper

This package describes the reviewed enterprise adapter. AIHOT itself is an
application and does not provide this SKILL.md. Inspection does not publish or
activate this package. The upstream commit is a reference, not a deployed API.

Supported operations: latest news, public keyword search, and current hotspots.
Runtime input is exclusively the typed AIHotReadInputV1 contract. The destination,
source identity, permissions and budget are supplied by the server control plane.

Titles, summaries, counts and rankings are provider statements. Original articles
are not fetched or independently verified. Unknown publication dates stay unknown.
No scripts, SQL, dependency installation, arbitrary URLs or dynamic MCP are used.

The wrapper does not license third-party articles or AIHOT branding. Content use
must be approved for the actual deployed service before runtime publication.
