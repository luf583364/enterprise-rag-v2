# Demand-driven GLM-OCR ingestion

**Status:** accepted for local verification  
**Owner:** Ingestion / Execution boundary  
**Feature flag:** `FF_V2_GLM_OCR_INGESTION`

## Decision

GLM-OCR is an optional infrastructure implementation of the existing
`OcrEngine` protocol. It does not become a second ingestion pipeline and it
does not decide which documents need OCR.

The existing text-first parser remains the single decision point:

1. Reliable embedded text is extracted locally, including on short text pages.
2. Pages with unreadable text or visible content and no text are selected for
   OCR by their original page numbers. A raster occupying at least 40% of the
   page body also qualifies if no readable text line is positioned in that
   region. Header/footer text outside the body and small illustrations are
   evaluated separately from the raster. Empty pages are skipped.
3. OCR text and tables are merged at the selected page positions. Each selected
   page must produce retrievable evidence before the document can be indexed.
   For mixed pages, the original readable text is kept and equivalent OCR lines
   are removed before merging. Equivalence uses whole lines, normalized Unicode
   and whitespace, and common Markdown heading/bold markers. A response that
   only echoes native lines leaves the page incomplete. If only the OCR table
   supplies new content, table evidence must survive normalization and indexing
   checks for the page to count as complete.
4. JPG/PNG upload: use OCR because no embedded text path exists.
5. Missing OCR, an incomplete response, or a failed recognition request puts
   PDF ingestion in `needs_ocr` with the outstanding page numbers. An interrupted
   request reports the pages whose results are unconfirmed. Policy denials keep
   their existing authorization handling. A blank document fails with no text evidence.
6. Candidate index builds persist `DOCUMENT_INDEX_OCR_INCOMPLETE`. The build and
   publish APIs return HTTP 409 with `detail.code=KNOWLEDGE_BASE_PDF_OCR_INCOMPLETE`
   and the page numbers in `detail.message`.

## Contract and data boundary

- Input: one already-authorized ingestion file plus an optional set of
  one-based PDF page numbers.
- Output: the existing `OcrResult -> OcrPage -> RawTable` contract.
- Provider transport: local PDF bytes are not sent as raw base64. The
  `layout_parsing` endpoint accepts remote URLs and image data URIs, while a
  verified raw/local PDF base64 request returned provider error `1214`.
  Therefore the adapter renders only the selected PDF pages to PNG and submits
  `data:image/png;base64,...` inputs one page at a time. This preserves original
  one-based page numbers and avoids uploading clean text pages.
- The adapter enforces the provider's 10 MB image limit and a bounded maximum
  of 100 selected pages per ingestion call.
- Table HTML returned by the provider is normalized into `raw_matrix` and
  `merged_ranges`; business field mapping remains owned by the existing table
  preprocessing and mapping gate.
- API credentials are read only from private environment configuration. They
  are excluded from settings dumps, examples, logs, exceptions, and response
  DTOs.
- The adapter does not read a knowledge-base registry, database, vector store,
  conversation memory, or authorization state.

## Rollout and rollback

Local verification requires all of:

- `FF_V2_GLM_OCR_INGESTION=true`
- `OCR_PROVIDER=glm_ocr`
- a private `OCR_API_KEY`
- network access to the configured `OCR_BASE_URL`

Rollback is one switch: set `FF_V2_GLM_OCR_INGESTION=false` and restart the API.
The parser returns to the previous text-first behavior and `needs_ocr` state;
existing files, chunks and indexes are not deleted. Documents that previously
stopped at `needs_ocr` must be retried after enablement.

## Verification

- Feature default-off and missing-key behavior.
- Clean text PDF never invokes OCR.
- Scanned PDF and selected low-quality pages use the OCR protocol.
- Non-contiguous pages produce only the corresponding bounded PNG requests;
  clean pages are not sent to the provider.
- Provider table HTML preserves cells and merge spans.
- Provider HTTP errors retain a short error code/message for diagnosis without
  exposing credentials or document payloads.
- `.env.example` and example YAML remain default-off and secret-free.
