# ADR: Markdown structural ingestion v1

## Status

Accepted for local verification on 2026-07-22. Production rollout and index
promotion remain subject to retrieval regression and owner approval.

## Context

The legacy Markdown path reuses `TextParser`. It emits the entire file as one
`ParsedBlock(kind="paragraph")`. The legacy chunker only flushes between
blocks, so a 6–25 KB Markdown document stays as one oversized prose record and
is split only by the final 2,000-character embedding guard. This produces two
or three arbitrary chunks, loses heading/list/code/table boundaries, and makes
retrieval results hard to explain.

RAGFlow is a capability reference, not a replacement runtime. Its official
Markdown path provides three useful principles:

1. extract Markdown elements before token-budget merging;
2. protect fenced code and tables from ordinary delimiter splitting;
3. attach short/lone headers to their following body instead of indexing a
   title as an isolated chunk.

References:

- <https://github.com/infiniflow/ragflow/blob/main/deepdoc/parser/markdown_parser.py>
- <https://github.com/infiniflow/ragflow/blob/main/rag/app/naive.py>

## Decision

Add a feature-flagged, deterministic `MarkdownParser` at the existing
ingestion parser extension point. It emits the same normalized
`ParsedDocument` contract used by all other parsers and recognizes:

- ATX and Setext headings;
- paragraphs and block quotes;
- ordered/unordered lists with indented continuation lines;
- fenced code blocks;
- GFM and HTML tables;
- YAML front matter;
- 1-based line provenance for every emitted block.

The existing retrieval chunker gains an opt-in structural mode. It:

- never merges blocks across heading paths;
- repeats the heading breadcrumb in every child chunk;
- keeps code and tables atomic when they fit;
- splits oversized code by lines and oversized tables by rows, repeating table
  headers;
- applies bounded overlap only to ordinary prose/list context;
- preserves the existing `VectorRecord`, metadata and citation contracts.

The runtime boundary is `FF_V2_MARKDOWN_STRUCTURAL_INGESTION`. Disabled mode
selects the original `TextParser` and legacy chunk packer. Target and overlap
budgets are deployment settings rather than document-name special cases.

This is ingestion/retrieval work. It does not add another RAG orchestrator,
read conversation memory, access a customer database, or compose an answer.

## Consequences

### Positive

- Markdown sections become independently retrievable without losing their
  parent heading context.
- Code fences and tables are no longer cut by generic punctuation rules.
- Chunk boundaries are deterministic and line-addressable.
- The same implementation works for project notes, manuals, policies and
  reports; no filename/date special case is introduced.
- Rollback is one flag plus API restart.

### Negative

- Enabling the flag does not rewrite existing vectors. Markdown documents must
  be reprocessed or re-uploaded before retrieval improves.
- More, smaller records increase embedding requests and index size.
- This v1 parser does not fetch remote Markdown images or execute embedded
  HTML/MDX.

### Neutral

- Chunk count is an observation, not the quality target. Acceptance is based
  on structure preservation, provenance, and representative query recall.
- Existing `.txt`, PDF, DOCX and XLSX behavior remains on its current path.

## Alternatives considered

### Reduce the global fixed chunk size

Rejected. The legacy parser still produces one opaque block; a lower character
limit only creates arbitrary cuts and would alter every document type.

### Port RAGFlow's complete parser and indexing stack

Rejected. It would introduce framework-specific dependencies and a second
orchestration/indexing model that conflicts with the repository's typed
four-layer boundaries.

### Parse Markdown directly into answer-facing sections

Rejected. Ingestion must produce governed evidence records. Answer composition
remains in Analysis and cannot own a hidden retrieval path.

## Rollout and rollback

1. Keep `.env.example` and `application.example.yaml` at `false`.
2. Local verification uses `true`, target 800 characters, overlap 80.
3. Reprocess Markdown documents into a non-active index version when available,
   compare retrieval fixtures, then promote with owner approval.
4. Roll back by setting `FF_V2_MARKDOWN_STRUCTURAL_INGESTION=false`, restarting
   the API, and reprocessing documents if the old chunk layout is required.
