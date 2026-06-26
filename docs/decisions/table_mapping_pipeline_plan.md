# Table mapping pipeline — work plan (auto-infer → confidence gate → review-once → registry)

> Supersedes the naive "human writes a TableSchemaMapping per table" assumption
> in P2 dispatch item 1. Source of the design: the owner's engineering brief
> ("企业级 RAG 中海量文档表格抽取与语义映射的可扩展工程方案", 2026-06-26).
> This document grounds that brief in the existing V2 repo, reconciles it with
> what P2 already shipped (commits `2b443aa`/`72ed38e`), and assigns the work.
> It lives inside V2 **P2** (document processing); the three stages below are
> TM-1/TM-2/TM-3 to avoid colliding with the overall V2 phase names P0–P5.

## The core principle (non-negotiable)

**Parse structure first, attach business semantics second.** A parser's job is
to faithfully reconstruct the table (cells, merged ranges, headers, reading
order); only the business layer decides which column is company / model / spec.
Three rules that override any automation target:

1. **Registry stores only human-approved mappings.** It is a reuse cache of
   confirmed table *types*, never a hand-maintained template store and never a
   place an LLM writes to.
2. **Confidence gates the outcome, not a human.** High-confidence → auto-emit
   `TableFact`; mid → review queue; low → keep the table as auditable HTML/text
   (`fallback_text`), never a high-confidence fact.
3. **Never fabricate, and hard-fail loudly.** No model column found → hard
   failure (no product fact). Company unresolved → `company_source="unknown"`,
   never a guessed company. This is the D5 guarantee, now at inference time.

LLM is **offline-only** (review notes / candidate explanations); it never sits
on the live path deciding company/model/specs. Determinism + alias dictionary
first; embedding/small-model is an optional second-layer ranker for *unseen*
headers (TM-2), still funnelled through the same confidence + review gate.

## The 7-layer architecture (mapped to the repo)

```
upload → format router → ParsedTable (unified) → table preprocess →
registry hit? → (hit) approved mapping | (miss) schema inference →
consistency check + confidence score → decision:
  auto_accept → TableFact   |   needs_review → review queue   |   fallback_text
review approve → ApprovedMapping → registry → re-index affected tables
```

| Layer | Repo location | Status |
|---|---|---|
| Format router + parsers | `app/domain/ingestion/parsers/` | router/contract ✅; real openpyxl/python-docx parsers = TM-1/2; PDF/OCR = TM-3 |
| Unified `ParsedTable` | `app/domain/ingestion/parsers/base.py` | exists, **needs enrichment** (matrix/merged_ranges/cells/context) |
| Table preprocess | `app/domain/table_facts/preprocess.py` (new) | TM-1 |
| Schema inference (rules + alias dict) | `app/domain/table_facts/{alias_dict,normalize,schema_inference}.py` (new) | TM-1 |
| Confidence + hard-fail | `app/domain/table_facts/scoring.py` (new) | TM-1 |
| Fact builder | `app/domain/table_facts/fact_builder.py` (new, replaces `indexer.py`) | TM-1 |
| Registry + review store | `app/domain/table_facts/{registry,review_store,signatures}.py` (new) | TM-1 skeleton, TM-2 persistence + API |

## What changes vs the shipped P2 backbone (migration, be explicit)

This evolves DTOs already committed in P2 — internal domain models, not the wire
contract, but the ripple must be done in one coherent PR (iron law #10 spirit):

- **`ParsedTable`** (`parsers/base.py`): enrich with `raw_matrix` +
  `normalized_matrix`, `merged_ranges`, `cells` (with optional bbox),
  `title_candidates`, `preview_html`, `parser_name/version`, and a
  `DocumentContext` (`file_id/file_name/source_type/sheet_name/page_start/end/
  document_title/known_company/language`). Keep `headers`/`rows` as the
  *post-preprocess* view so the chunker keeps working.
- **`TableFact`**: `specification: str` → **`specification: dict[str,str]`**
  (+ `normalized_specification`) so 拉伸强度/模量/线密度 stay queryable instead of
  collapsing into one string. Add `company_source`, `confidence`, `mapping_id`,
  `sheet_name`, `cell_bboxes`. `query_by_company` + its tests migrate with it.
- **`TableSchemaMapping`** → **`TableSchemaMappingCandidate`** (per-dimension
  scores + `overall_confidence` + `warnings`/`reasons`) and a separate
  **`ApprovedMapping`** (mapping + `signature_hash` + `parser_family` +
  `reviewer`/`created_at`/`hit_count`/`is_active`). New **`TableInferenceResult`**
  carries the `decision` enum (`auto_accept`/`needs_review`/`fallback_text`/
  `rejected`) + `hard_failures`.
- **`IngestionService`** `mapping_resolver=None` seam → replaced by a
  **`MappingResolutionService`** (registry hit → inference → score → decide →
  enqueue/auto-emit). The "skip + warning" path I shipped becomes the
  `fallback_text`/`needs_review` branch.
- **`indexer.index_table`** → **`fact_builder.build_table_facts`** (consumes a
  decision, emits row-level facts with merged-fill applied).

## Stages

### TM-1 — unified intermediate + deterministic inference + review loop (Claude Code lead)
Goal: stop mis-extracting. Not 100% automation — a clean, auditable pipeline.

Deliverables (all on `ParsedTable`, testable with fixtures, no heavy deps):
- Enriched `ParsedTable` + `DocumentContext` + `MergedRange`/`ParsedCell`.
- `normalize.py` (full/half-width, newline-in-header, unit split
  `拉伸强度\nMPa`→`拉伸强度 MPa`, decoration/序号 strip, keep original).
- `alias_dict.py` — single-source synonym + hard-negative dictionary for
  company / product_model / spec_group / spec_value / note. **Human confirms
  the entries** (business vocab) — Claude Code seeds it, marks for review.
- `preprocess.py` — title/header-row detection, data-row start, **merged
  forward-fill** (the ZT7 inheritance case), multi-row header flatten.
- `schema_inference.py` — `infer_company_source` (priority: column →
  table_title → document_context → unknown), `infer_product_model_column`,
  `infer_specification_columns`.
- `scoring.py` — weighted score (header_match .25 / company_source .20 /
  model_column .20 / row_consistency .20 / merge_resolution .10 / ocr .05) +
  **hard failures** (no model column; company unknown when binding required;
  unresolved merges; one column claimed as both model and spec). Thresholds
  (starting, to calibrate on gold fixtures): ≥0.85 auto, 0.60–0.85 review,
  <0.60 fallback_text.
- `signatures.py` — `signature_hash` = normalized headers + col count + title
  shape + `parser_family`.
- `registry.py` + `review_store.py` — in-memory first, interface ready for
  SQLite; `ApprovedMapping` with audit metadata.
- `fact_builder.py` — `build_table_facts(parsed, result)`.
- `MappingResolutionService` wired into `IngestionService`.
- Fixtures + pytest: 中简科技 (title=company, merged model cells, units) + multi-company /
  missing-company / header-synonym / OCR-noisy-header / DOCX-recursive.

Gate: `pytest` green; 中简科技 row 2 model auto-fills `ZT7`; missing company never
fabricated; no-model-column never emits a high-confidence fact; approve writes
registry and the next same-signature table hits it; `fallback_text` tables keep
`preview_html`/`row_text`/`source_span`.

### TM-2 — real parsers + persistence + review API + unseen-header ranking (Codex + Claude Code)
- Real **openpyxl** XLSX parser (native cells + `MergedCellRange`) and
  **python-docx** DOCX parser (`iter_inner_content` order, grid reconstruction
  with conservative degrade for merged/omitted/recursive). Light deps.
- Text-PDF via Docling or pdfplumber/Camelot → `ParsedTable` (still light-ish;
  evaluate dep weight before adding).
- Registry/review_store → **SQLite** persistence; review **API**
  (`app/api/mappings.py`: list queue / confirm / list approved), gated by
  `FF_V2_TABLE_FACTS`. Re-index affected files on confirm.
- Optional local **embedding** ranker for unseen headers (no online LLM);
  output still a candidate through the same gate.
- Regression set grown to 20–50 table types; mis-extraction rate tracked.

### TM-3 — scanned PDF / image + complex tables (later, heavy deps)
- OCR + layout + table-structure: PaddleOCR/PP-Structure (CN scans),
  DeepDoctection, or Docling OCR. Cross-page continuation, multi-level headers.
- Offline benchmark vs gold set. This is where the heavy footprint lives —
  isolate behind the parser interface so it never touches domain code.

## Division of labor

- **Claude Code** — TM-1 in full (DTOs, normalize, preprocess, inference,
  scoring, signatures, registry/review interfaces + in-memory, fact_builder,
  resolution service, fixtures + tests). The deterministic, reviewable core.
- **Codex** — review API routes, real openpyxl/python-docx parsers, SQLite
  persistence impls, frontend review UI, extra fixtures. Bounded patches on the
  contracts Claude Code defines.
- **Human (owner)** — confirm the **alias dictionary** entries (business vocab)
  and the **company-source rules**; calibrate **thresholds** on the gold set;
  approve new table types in the review queue. The business-semantic calls.

## Decisions already settled by the brief (do not re-litigate)

- Deterministic rules + alias dict first; **LLM never on the live path**;
  embedding/small-model is an optional TM-2 ranker behind the same gate.
- `TableFact.specification` is a **dict**, not a string.
- Confidence thresholds 0.85/0.60 are **starting values**, calibrated on the
  企业 gold set (not the academic PubTables/PubTabNet distributions).
- Hard rule: **no model column ⇒ no high-confidence product fact**, ever.

## Open items needing the human before/inside TM-1
- Confirm/extend the `alias_dict` entries (esp. spec_value vocab + hard
  negatives like 客户名称/使用单位 for company).
- Confirm the company-source priority is right for your documents.
- Provide 1–2 real Excel/Word table samples to harden fixtures beyond 中简科技.
