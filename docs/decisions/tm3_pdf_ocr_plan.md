# TM-3 — PDF table extraction + scanned-PDF/image OCR (framework + Codex handoff)

> Closes the last ingestion gap vs V1 (`doc_processor._pdf_table_docs_with_pdfplumber`
> + `parsers/scanned_pdf_parser.py` RapidOCR). Claude shipped the **seam +
> skeleton** (gates green, default behavior unchanged); **Codex implements the two
> heavy engines** behind the Protocols. Companion: [table_mapping_pipeline_plan.md](table_mapping_pipeline_plan.md)
> (TM-1/TM-2), [ingestion_textfirst_audit.md](../architecture/ingestion_textfirst_audit.md).

## Design — heavy deps behind a config seam (like embedding/LLM)

Off by default: text-first `PdfTextParser` + the `needs_ocr` terminal state stay
the default. Two optional engines turn on only when a provider is set in Settings
**and** its extra is installed:

```
ocr_provider=rapidocr        + pip install -e .[ocr]          → scanned PDF / image OCR
pdf_table_provider=pdfplumber + pip install -e .[pdf_tables]  → text-PDF table extraction
```

`AdvancedPdfParser` (`domain/ingestion/parsers/advanced.py`) composes the existing
`PdfTextParser` with the optional engines and chooses internally — no new branch
in the chunker/indexer, and tables use the same `ParsedTable.raw_matrix` shape so
the TM-1 mapping/preprocess pipeline maps columns→fields unchanged (D5 discipline):

```
embedded text present → text blocks (+ extractor tables)
no usable text + OCR  → OCR blocks / tables
no usable text + none → NeedsOcrError  (unchanged terminal state)
```

`build_parser_router(settings)` (`infrastructure/ocr/factory.py`) swaps
`AdvancedPdfParser` in for `PdfTextParser` only when an engine is available; the
container uses it. Missing dep with provider set → builder logs + returns None →
text-first stays (test `test_router_degrades_gracefully...`).

## Contracts (frozen — Codex implements against these)

```python
class RawTable(BaseModel):          # engine-neutral table
    page: int | None; caption: str | None
    raw_matrix: list[list[str]]; merged_ranges: list[MergedRange]

class OcrPage(BaseModel): page: int; text: str; tables: list[RawTable]
class OcrResult(BaseModel): pages: list[OcrPage]

class OcrEngine(Protocol):
    name: str
    def recognize(self, path, *, content_type, lang="ch") -> OcrResult: ...

class PdfTableExtractor(Protocol):
    name: str
    def extract(self, path) -> list[RawTable]: ...
```

## Codex tasks

1. **`infrastructure/ocr/rapidocr_engine.py`** — `RapidOcrEngine(OcrEngine)` via
   `rapidocr-onnxruntime` (CN scans): rasterize PDF pages (PyMuPDF) → OCR → text
   per page; map detected tables → `RawTable.raw_matrix` (PP-Structure or a
   line/cell heuristic). `name="rapidocr"`. Wire into `factory.build_ocr_engine`
   (the `rapidocr` branch import is already there).
2. **`infrastructure/ocr/pdfplumber_extractor.py`** — `PdfplumberTableExtractor(PdfTableExtractor)`
   via pdfplumber `page.extract_tables()` → `RawTable.raw_matrix` (+ merged spans
   where detectable). `name="pdfplumber"`. (Docling TableFormer is an alternative
   provider value to add later.)
3. **Multi-page / merged headers** — cross-page table continuation + multi-level
   headers (V1 parity). Keep raw_matrix faithful; let TM-1 preprocess forward-fill.
4. **Real-fixture regression** — 1 text-PDF-with-table + 1 scanned PDF; assert
   tables become `ParsedTable` and flow into the table-fact pipeline (D5: company
   stays correct, no cross-company bleed). Gate these behind the extras (skip if
   not installed) so the default CI stays light.
5. **Verify-prompt parity (iron law #7)** — OCR-noisy headers must still map via
   the alias dict / confidence gate; low-confidence → review queue, never a
   guessed high-confidence fact.

**Acceptance (ledger TM-3):** scanned PDF OCRs to text; PDF-internal tables become
retrievable evidence. **Unacceptable:** claiming V1 superset without OCR / PDF
tables; a heavy dep loaded on the default path; OCR-derived tables bypassing the
TM-1 confidence/review gate.

> Owner business truth unchanged: the alias dict + confidence thresholds + new
> table-type review still gate what becomes a TableFact (TM-1).
