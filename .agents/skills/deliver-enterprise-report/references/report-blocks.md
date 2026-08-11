# Governed Delivery Sections

Use only the existing `DeliverySectionSpecV1` section kinds. Skip an empty optional section while retaining the relative order below:

1. `summary`
2. `key_findings`
3. `metric_grid`
4. `chart`
5. `data_table`
6. `limitations`
7. `citations`
8. `artifact`
9. `actions`

Use `refusal` only for a non-deliverable/refused surface and never mix it with claim-bearing sections.

## Content binding

Every non-action section must bind at least one existing ID from the resolved Analysis/Evidence artifacts:

```text
claim_ids[]
data_view_ids[]
comparison_matrix_ids[]
calculation_ids[]
limitation_ids[]
evidence_ids[]
```

Do not bind Citation IDs inside Analysis content. Select Citation IDs from `CitationCatalogV1` by Evidence ID after the binding closure succeeds.

## Section constraints

- `summary`: require `max_claims: 1..8` and `show_data_as_of: boolean`; show `data_as_of` only when supplied.
- `key_findings`: require `max_items: 1..12` and `group_by: none | statement_kind | subject`.
- `metric_grid`: require `columns: 1..4` and `show_unit: boolean`; use verified metric-set values and keep units unchanged.
- `data_table`: require `max_inline_rows: 1..200`, `overflow: horizontal_scroll`, `wrap_cells: boolean`, `sticky_header: boolean`, and `progressive_reveal: boolean`; preserve `missing`, `conflicted`, and `masked` display states.
- `chart`: require `chart_type: line | bar | stacked_bar | donut`, `accessible_table_required: true`, and `legend: boolean`.
- `limitations`: require `initially_expanded: boolean`; include every material Analysis limitation and preserve severity and affected IDs.
- `citations`: include only Catalog entries reached by included Evidence IDs.
- `artifact`: require `artifact_kind: report` and `open_mode: drawer | route`; point to a governed report Artifact and do not inline unrestricted payload.
- `actions`: require `allowed_actions` drawn only from `open_artifact | export_pdf | export_xlsx | export_csv | view_evidence` and available in the controlled capability set.

Never emit `{}` or an open option map. If the required discriminated options cannot be derived deterministically from `DeliveryRequestV1`, verified data shape, and controlled configuration, omit the optional section or return an explicit degraded/refused outcome.

## Chart constraints

Allowed chart types are exactly:

- `line`
- `bar`
- `stacked_bar`
- `donut`

Select from verified Data View kind and semantic column types, not from aesthetic preference. Every chart requires an accessible data table.

Use no chart when periods, units, denominators, categories, or ordering are insufficient. Return `planned_degraded`, remove the chart, retain a faithful table when possible, and emit a stable reason code.

Never introduce scatter, waterfall, radar, pie, dual-axis, 3D, truncated-axis, or provider-specific chart semantics without a versioned Delivery contract change and owner approval.

## Export constraints

Allowed `DeliveryRequestV1.format` values are exactly:

- `view_model`
- `html`
- `pdf`
- `xlsx`
- `csv`

Preview/export surfaces and renderer availability come from deterministic request/configuration inputs. Do not invent DOCX, presentation, image, or other formats in this version.
