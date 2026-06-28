# Ingestion current-state audit — for P2.5 "Text-First Ingestion"

> Read-only audit of the **as-built** ingestion path, grounded in the actual
> code (apps/api), written so Codex has accurate ground truth before P2.5.
> P2.5 goal: **every successfully ingested document must yield retrievable text
> evidence first; table structuring is a high-value enhancement, never a
> precondition for the document being usable.** Nothing here is implemented yet —
> this is the audit + the call-chain/file plan P2.5 should follow.

## TL;DR — three structural gaps P2.5 must close

1. **chunk runs BEFORE preprocess → real XLSX/DOCX tables produce zero chunks.**
   `IngestionService.ingest` calls `chunk_document(doc)` on the *raw* parsed doc,
   then `_build_facts` (which runs `preprocess` inside `resolve`). The real
   `XlsxParser`/`DocxParserReal` emit `ParsedTable.raw_matrix` with **`rows=[]`**
   (rows are only filled by `preprocess`). `chunk_document` iterates
   `table.rows`, so a real `.xlsx` (which also has `blocks=[]`) yields **0
   chunks** at chunk time. A table that is `needs_review`/`fallback_text` then
   produces **no facts and no chunks → it vanishes from every index.** This is
   the exact "TableFact 失败 ≠ 表格知识丢失" violation.
2. **PDF default path is a hard failure, not a controlled result.** A `.pdf`
   routes to `DoclingPdfParser.parse()` → `NotImplementedError` → caught by the
   blanket `except Exception` → `job.fail(...)` → status `failed`. There is no
   `PdfTextParser` and no `needs_ocr` state.
3. **The upload API has no file bytes — it is a placeholder.** `UploadRequest`
   carries `{file_name, content_type, doc_company}` only; `ingest(job, path="")`
   passes an empty path. **There is no real file upload path today.** Do NOT
   claim "user can upload a PDF and it works." A real parser reading `path=""`
   would fail; current tests call parsers directly on synthetic temp files.

## §三 audit answers (the 7 questions)

### 1. `ParsedDocument` / `ParsedBlock` / `ParsedTable` fields + consumers
Source: `app/domain/ingestion/parsers/base.py`.
- `ParsedDocument`: `file_id, file_name, content_type, blocks[ParsedBlock], tables[ParsedTable]`.
- `ParsedBlock`: `block_id, kind("paragraph"), text, page`. **No `source_span` field** — P2.5 requires one (minimal add).
- `ParsedTable`: raw view `raw_matrix, merged_ranges, title_candidates, context, preview_html, parser_name/version`; post-preprocess view `header_row_indices, data_row_start, headers, rows[ParsedTableRow]`.
- `ParsedTableRow`: `row_id, cells{header:value}, source_span`.
- `DocumentContext`: `file_id, file_name, source_type(SourceType, **defaults "xlsx"**), sheet_name, page_start/end, document_title, known_company, language`.
- Consumers: `chunk_document` (blocks → prose, tables.rows → table_row), `preprocess_table` (raw_matrix/merged_ranges → headers/rows), `schema_inference`/`scoring`/`fact_builder` (headers/rows/context/title_candidates).

### 2. Do DOCX / XLSX parsers produce valid `blocks`?
- **XLSX** (`xlsx_parser.py`): `blocks=[]` always (spreadsheets have no prose). Tables = one `ParsedTable` per worksheet, `raw_matrix` + `merged_ranges` (1-based→0-based, correct), `rows=[]` (filled later by preprocess).
- **DOCX** (`docx_parser.py`): `blocks` ✅ — paragraphs → `ParsedBlock(kind="heading"|"paragraph")` in document order; tables → `ParsedTable.raw_matrix`, **`merged_ranges=[]`** (conservative). DOCX has no `list_item` kind yet.
- So DOCX body text is searchable; **XLSX has no text evidence at all** unless a table becomes a high-confidence TableFact.

### 3. How does the chunker consume `blocks` vs `tables.rows`?
Source: `app/domain/retrieval/chunker.py`.
- `doc.blocks` → packed into ~600-char `prose` `VectorRecord`s on block boundaries.
- `doc.tables[].rows` → one `table_row` `VectorRecord` per row (`row_text = "; ".join(k=v)`).
- **Trap**: it reads `table.rows`, which is empty on the raw doc (pre-preprocess). Combined with the ingest ordering (chunk before resolve/preprocess), real parser tables never reach the table_row branch. The passing fixtures build `ParsedTable(headers=..., rows=[...])` *directly*, which masks this in tests.

### 4. How is chunk source info persisted?
Source: `app/domain/retrieval/metadata.py` + `app/infrastructure/vector/base.py`.
- `build_chunk_metadata` → `{kb_id, file_id, file_name, chunk_type, page, table_id, row_id, schema_version}` stored on `VectorRecord.metadata`.
- Vector store is **in-memory only** (`InMemoryVectorStore`); chroma/qdrant not wired. So provenance exists on the record but is not durably persisted.
- `ParsedBlock`-derived prose chunks currently carry **no page/block_id/source_span** in metadata (the builder only sets table fields). P2.5's provenance requirement needs prose chunks to carry `page`/`block_id`/`source_span` too.

### 5. PDF stub: registration order, `supports()`, why it's selected
Source: `parsers/router.py` + `parsers/concrete.py`.
- Router default order: `[UnstructuredHiResPdfParser(), XlsxParser(), DocxParserReal(), DoclingPdfParser()]`.
- A `.pdf`: `UnstructuredHiResPdfParser.supports` → `file_name in _HI_RES_WHITELIST` (empty set) → False; `XlsxParser` no; `DocxParserReal` no; `DoclingPdfParser.supports` → pdf type/ext → **True** → `DoclingPdfParser.parse()` → `NotImplementedError`.
- So every PDF hits the NotImplementedError stub today.

### 6. IngestionService behavior in the three cases
Source: `app/application/ingestion_service.py`.
- **Parser raises `NotImplementedError`**: blanket `except Exception` → `job.fail(str(exc))` → status `failed`, reason carried. (Not a controlled `needs_ocr`.)
- **Doc has no blocks and no tables**: `chunk_document` → `[]`; `filter_low_quality([])` → stats `{input:0,...}`; `upsert([])`; `_build_facts` → `[]`. Job transitions all the way to **`ready` with 0 chunks / 0 facts** — i.e. the "上传成功→解析无内容→索引无内容→显示正常" anti-pattern **exists today**.
- **Table inference fails but the table exists**: `resolve` returns `needs_review` (enqueued) or `fallback_text` (nothing). Because of gap #1, the table's content is **not** in the text index either → currently lost for real parser output.

### 7. Is there a real file upload path?
**No.** `api/documents.py::upload_document` accepts `UploadRequest` (no bytes), stores a job, and calls `ingest(job, path="")`. It exercises the state machine only. Real `.xlsx`/`.docx` parsing is proven **only in tests** that write synthetic temp files and call the parser/ingest directly. **Do not claim real upload works.**

## Pre-implementation call chain

**Current (raw doc chunked before preprocess):**
```
upload_document(path="")                      # placeholder, no bytes
└─ IngestionService.ingest
   ├─ parser.parse → ParsedDocument(blocks, tables[raw_matrix, rows=[]])
   ├─ chunk_document(doc)                      # blocks→prose; tables.rows EMPTY → 0 table chunks
   ├─ filter_low_quality → upsert
   └─ _build_facts → resolve → preprocess(fills rows) → infer/score → facts|review|fallback
```

**Target (P2.5):**
```
upload_document(real bytes → temp path)        # NOTE: real upload wiring is OUT OF SCOPE; keep placeholder honest
└─ IngestionService.ingest
   ├─ parser.parse → ParsedDocument
   │     · pdf(text)  → PdfTextParser → blocks(page-level, source_span="page:N")
   │     · pdf(scan)  → controlled NEEDS_OCR result (no empty index, no fact)
   │     · docx       → blocks(heading/paragraph[/list_item]) + tables
   │     · xlsx       → tables(raw_matrix)
   ├─ preprocess tables FIRST (or render independently)        # so rows exist for text
   ├─ chunk_document:
   │     · blocks            → prose chunks (with page/block_id/source_span)
   │     · table-to-text     → table text chunks  (ALWAYS, independent of TableFact)
   ├─ filter_low_quality → upsert
   └─ table facts (high-confidence only) as an ADD-ON, never a gate
   └─ invariant: a "ready" job has prose chunks OR table-text chunks OR an explicit needs_ocr/failed reason
```

## File-touch plan for P2.5 (guidance for Codex — not yet done)

| File | Change | Why |
|---|---|---|
| `parsers/pdf_parser.py` (new) | `PdfTextParser` (PyMuPDF/fitz): `supports(pdf mime+ext)`, page-level `ParsedBlock`, `source_span="page:N"`, `context.source_type="pdf"`; empty-text → controlled `needs_ocr` signal | fix gap #2 |
| `parsers/router.py` | register `PdfTextParser` before `DoclingPdfParser`; keep Docling/Unstructured stubs OUT of the default PDF path | stop NotImplementedError selection |
| `parsers/base.py` | add `ParsedBlock.source_span`; make `DocumentContext.source_type` required (or assert every parser sets it) | provenance + the silent-"xlsx" footgun |
| `ingestion/models.py` (or warning field) | a controlled `needs_ocr` status / structured issue (`code=NEEDS_OCR`) | scanned-PDF controlled result |
| `application/ingestion_service.py` | preprocess tables (or call the renderer) BEFORE chunk; assert the "ready ⇒ has evidence or explicit failure" invariant; map `needs_ocr` instead of blanket fail | fix gap #1 + the silent-empty-ready anti-pattern |
| `retrieval/table_text_renderer.py` (new) | `ParsedTable → text evidence` (title/headers/row k=v) carrying `table_id/row_id/source_span`, independent of TableFact | table-to-text fallback |
| `retrieval/chunker.py` | consume preprocessed table rows / renderer output; add `page`/`block_id`/`source_span` to prose chunk metadata | text-first chunks |
| `retrieval/metadata.py` | add `block_id`/`source_span` to chunk metadata | provenance |
| tests | real PDF fixture (text + scanned), DOCX dual-channel, XLSX low-confidence-still-has-text | §五 |

## Hard reminders for P2.5 (from the task)
- **Do NOT** add Docling/Unstructured/PaddleOCR/Camelot/Tabula, implement PDF table structuring, OCR, or runtime-LLM field judgement.
- **Do NOT** change TableFact inference to chase coverage, delete P2 table ability, or flatten tables into one source-less mega-string.
- **Do NOT** keep a NotImplementedError PDF parser in the default chain; **do NOT** silently swallow PDF failures; **do NOT** auto-commit/push.
- Success = "PDF/DOCX/XLSX never lose body/table **text** retrievability just because table structuring failed" — not "all PDF tables recognized."

## Still-not-done after P2.5 (explicit)
PDF table structuring; OCR; scanned-PDF recognition; real frontend upload wiring; P3 answer-layer evidence orchestration; citation rendering; SQLite persistence of registry/review/repo; chroma/qdrant vector backends.
