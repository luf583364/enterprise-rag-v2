# Evidence-backed table answer design

## Problem

DOCX, PDF, and XLSX ingestion already normalize table rows into the shared
`table_text` evidence shape:

```text
table_title: ...
headers: column A / column B / ...
row: column A=value; column B=value; ...
```

The final answer path currently recognizes only the carbon-fibre performance
table family. Other valid table evidence is passed to free-form generation, so
the model may turn a multi-column source table into a numbered list and discard
columns.

## Decision

Add a provider-independent `EvidenceTableStrategy` to the Analysis-layer
structured-answer registry. It groups evidence by `(file_id, table_id)`, parses
the canonical `table_text` contract, validates a consistent header schema, and
renders the best query-matching group as a Markdown table.

The strategy is deliberately conservative:

- it runs only for list/table-shaped questions;
- it requires at least two valid rows with the same ordered headers;
- it requires title/query overlap unless the user explicitly requests a table;
- it never combines rows from different files or table IDs;
- it preserves every source column and sorts natural row IDs (`r2` before
  `r10`);
- it returns `None` for incomplete, inconsistent, oversized, or ambiguous
  evidence so the existing answer path remains the rollback behavior.

The existing performance-table strategy remains first in the registry because
it adds domain-specific validation and explanatory constraints. The generic
strategy is a fallback, not a replacement.

## Alternatives rejected

1. Prompt the LLM to use Markdown tables. This cannot guarantee row coverage,
   column correspondence, or deterministic output.
2. Convert numbered lists in the frontend. The frontend no longer has the
   evidence schema needed to distinguish a real table from an ordinary list,
   and a second citation/data mapping would violate the single-source rule.

## Verification

Tests cover a complete DOCX table, natural row order, competing table groups,
delimiter characters inside cells, explicit table requests, non-tabular
questions, inconsistent schemas, single-row evidence, and registry selection.
The existing performance-table and chat regressions must remain green.
