# Demand-driven GLM-OCR ingestion

**Status:** accepted for local verification  
**Owner:** Ingestion / Execution boundary  
**Feature flag:** `FF_V2_GLM_OCR_INGESTION`

## Decision

GLM-OCR is an optional infrastructure implementation of the existing
`OcrEngine` protocol. It does not become a second ingestion pipeline and it
does not decide which documents need OCR.

The existing text-first parser remains the single decision point:

1. Normal PDF with reliable embedded text: parse locally; do not call OCR.
2. Mixed PDF with only some low-quality pages: render and send only those pages
   as PNG images, then replace only the marked blocks.
3. Scanned/image-only PDF: call OCR after `NeedsOcrError`.
4. JPG/PNG upload: use OCR because no embedded text path exists.
5. OCR disabled, missing credentials, timeout, or provider failure: never
   silently pretend parsing succeeded. Preserve the existing `needs_ocr`
   terminal state when no engine is available, or record an explicit job
   failure when an enabled provider call fails.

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
