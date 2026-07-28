# ADR: PDF layout-noise governance v1

- Status: Accepted
- Date: 2026-07-28
- Owner layer: Ingestion / retrieval preparation
- Runtime switch: `FF_V2_PDF_LAYOUT_NOISE_FILTER`

## Context

The text-first PDF parser previously flattened every positioned text line into
page prose. Repeated page headers, footers and page numbers therefore entered
chunks and embeddings. A query containing the document/company title could
then rank unrelated pages highly and mix project-capacity tables with product
performance tables. Fixing this in answer composition is too late: the
retrieval candidates are already polluted.

RAGFlow DeepDoc treats layout recognition as preprocessing and has explicit
`Header`, `Footer` and `Reference` classes. Its layout recognizer removes those
classes only when they are in the true page margin, which is the safety property
we retain without introducing its model stack:

- <https://github.com/infiniflow/ragflow/blob/main/deepdoc/README.md>
- <https://github.com/infiniflow/ragflow/blob/main/deepdoc/vision/layout_recognizer.py>

## Decision

Introduce a replaceable `PdfLayoutNoiseFilter` protocol at the PDF parser
boundary. Version 1 uses `DeterministicPdfLayoutNoiseFilter`:

1. Preserve each extracted line's page number and bounding box.
2. Treat only the top 10% and bottom 10% as margin candidates.
3. Remove a candidate only when its normalized signature appears on at least
   three pages and at least half of the document pages.
4. Remove standalone page-number markers in a margin.
5. Preserve one-off margin text, all body text, and repeated text outside the
   margin.
6. If filtering would remove every extracted line, log the condition and
   preserve the raw text instead of silently creating an empty index.

The filter runs before chunking for both `PdfTextParser` and the text phase of
`AdvancedPdfParser`. OCR output has no compatible line-coordinate contract yet,
so this version does not claim to filter OCR-only pages.

## Contract and rollout

- The parser still emits the existing `ParsedDocument`/`ParsedBlock` contract.
- Page/source provenance and all downstream citation DTOs remain unchanged.
- `FF_V2_PDF_LAYOUT_NOISE_FILTER=false` is the safe default and exact rollback.
- Local verification must set the flag to `true` in the private `.env`, mirror
  it in the private `application.local.yaml`, and restart the API.
- The change affects ingestion only. Existing PDFs must be reprocessed so old
  chunks/vectors are replaced; merely restarting the API does not clean an
  existing index.

## Consequences

This removes systemic margin noise without document-name rules and leaves a
protocol seam for a future DeepDoc/Docling-style layout classifier. It is
deliberately conservative for documents shorter than three pages and may retain
some non-repeating decorative headers. That is preferable to deleting real
content without model-backed layout evidence.

