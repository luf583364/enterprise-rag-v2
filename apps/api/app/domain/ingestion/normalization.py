"""Single standardization boundary between document parsers and ingestion.

Parsers preserve source structure.  This module owns deterministic cleanup of
that structure before any evidence, table facts, or index records are built.
"""

from __future__ import annotations

import importlib
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from app.domain.ingestion.parsers.base import ParsedDocument, ParsedTable, XlsxWorkbookDiagnostics
from app.domain.ingestion.table_continuation import link_continued_tables
from app.domain.table_facts.preprocess import preprocess_table, preprocess_xlsx_sheet

NORMALIZED_DOCUMENT_SCHEMA_VERSION = "normalized-document.v1"
DETERMINISTIC_NORMALIZER_NAME = "deterministic-document-normalizer"
DETERMINISTIC_NORMALIZER_VERSION = "1.0.0"
PARSER_CONTRACT_VERSION = "document-parser-contract.v1"


class NormalizationMetrics(BaseModel):
    block_count: int = 0
    table_count: int = 0
    table_row_count: int = 0


class NormalizedDocumentV1(BaseModel):
    schema_version: str = NORMALIZED_DOCUMENT_SCHEMA_VERSION
    document: ParsedDocument
    parser_name: str | None = None
    parser_version: str | None = None
    normalizer_name: str = DETERMINISTIC_NORMALIZER_NAME
    normalizer_version: str = DETERMINISTIC_NORMALIZER_VERSION
    metrics: NormalizationMetrics
    xlsx_diagnostics: XlsxWorkbookDiagnostics | None = None
    warnings: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


@runtime_checkable
class DocumentNormalizer(Protocol):
    def normalize(
        self,
        document: ParsedDocument,
        *,
        parser_name: str | None = None,
        parser_version: str | None = None,
    ) -> NormalizedDocumentV1: ...


class DeterministicDocumentNormalizer:
    """Apply the repository's existing table rules exactly once in the chain."""

    def normalize(
        self,
        document: ParsedDocument,
        *,
        parser_name: str | None = None,
        parser_version: str | None = None,
    ) -> NormalizedDocumentV1:
        tables: list[ParsedTable] = []
        for table in document.tables:
            if table.context and table.context.source_type == "xlsx":
                tables.extend(preprocess_xlsx_sheet(table))
            else:
                tables.append(preprocess_table(table))
        tables = link_continued_tables(tables, document.blocks)
        normalized = document.model_copy(update={"tables": tables})
        detected_name, detected_version = _parser_identity(normalized)
        return NormalizedDocumentV1(
            document=normalized,
            parser_name=detected_name or parser_name,
            parser_version=detected_version or parser_version,
            metrics=NormalizationMetrics(
                block_count=len(normalized.blocks),
                table_count=len(tables),
                table_row_count=sum(len(table.rows) for table in tables),
            ),
            xlsx_diagnostics=normalized.xlsx_diagnostics,
            warnings=_xlsx_warnings(normalized.xlsx_diagnostics),
            reason_codes=_xlsx_reason_codes(normalized.xlsx_diagnostics),
        )


def _xlsx_warnings(diagnostics: XlsxWorkbookDiagnostics | None) -> list[str]:
    if diagnostics is None:
        return []
    warnings: list[str] = []
    if diagnostics.macro_present:
        warnings.append("XLSX_MACRO_PRESENT: macro content was not loaded or executed")
    if diagnostics.external_link_count:
        warnings.append(
            "XLSX_EXTERNAL_LINKS_PRESENT: external links were not loaded or followed "
            f"(count={diagnostics.external_link_count})"
        )
    if diagnostics.hidden_sheet_count:
        warnings.append(f"XLSX_HIDDEN_SHEETS_PRESENT: count={diagnostics.hidden_sheet_count}")
    if diagnostics.formula_cached_value_missing_count:
        warnings.append(
            "XLSX_FORMULA_CACHE_MISSING: formulas were not evaluated "
            f"(count={diagnostics.formula_cached_value_missing_count})"
        )
    return warnings


def _xlsx_reason_codes(diagnostics: XlsxWorkbookDiagnostics | None) -> list[str]:
    if diagnostics is None:
        return []
    codes: list[str] = []
    if diagnostics.macro_present:
        codes.append("XLSX_MACRO_PRESENT")
    if diagnostics.external_link_count:
        codes.append("XLSX_EXTERNAL_LINKS_PRESENT")
    if diagnostics.hidden_sheet_count:
        codes.append("XLSX_HIDDEN_SHEETS_PRESENT")
    if diagnostics.formula_cached_value_missing_count:
        codes.append("XLSX_FORMULA_CACHE_MISSING")
    return codes


def resolve_parser_identity(parser: object) -> tuple[str, str]:
    """Return a stable identity even when a parser emits prose without tables.

    Parsers may declare ``parser_name``/``parser_version``. Otherwise we use
    the concrete implementation name, then a module/package version when one
    is explicitly exposed. Repository-local parsers fall back to the versioned
    parser contract rather than a machine-specific path or source hash.
    """
    parser_type = parser.__class__
    declared_name = getattr(parser, "parser_name", None)
    declared_version = getattr(parser, "parser_version", None)
    name = str(declared_name or f"{parser_type.__module__}.{parser_type.__qualname__}")
    if declared_version:
        return name, str(declared_version)

    module = importlib.import_module(parser_type.__module__)
    module_version = getattr(module, "__version__", None)
    if module_version:
        return name, str(module_version)

    root_package = parser_type.__module__.split(".", 1)[0]
    try:
        package = importlib.import_module(root_package)
    except ImportError:
        package = None
    package_version = getattr(package, "__version__", None) if package else None
    return name, str(package_version or PARSER_CONTRACT_VERSION)


def _parser_identity(document: ParsedDocument) -> tuple[str | None, str | None]:
    names = {table.parser_name for table in document.tables if table.parser_name}
    versions = {table.parser_version for table in document.tables if table.parser_version}
    parser_name = next(iter(names)) if len(names) == 1 else ("mixed" if names else None)
    parser_version = next(iter(versions)) if len(versions) == 1 else ("mixed" if versions else None)
    return parser_name, parser_version
